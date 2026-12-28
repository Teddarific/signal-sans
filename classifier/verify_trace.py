#!/usr/bin/env python3
"""Check the demo page's hover note against the compiled font.

index.html carries a copy of the model's weights and a short script, the
scorer, that repeats the arithmetic of the font's GSUB lookups so the page can
show the sum behind the sentence under the pointer. This script checks that the page tells the
truth:

1. The weights in the page equal classifier/model_weights.json.
   Run with --sync to copy them into the page after retraining.
2. The scorer agrees with HarfBuzz shaping fonts/SignalSans.ttf, character for
   character, on the dataset and on generated edge cases:
   - which characters come out in Focus and Filler glyphs, and that the sum
     the page would show for each of them selects that tier,
   - which offsets HarfBuzz flags as unsafe to break before,
   - what is on screen once a browser has wrapped the text. Firefox keeps the
     first shaping. Chromium shapes a line again from its start to the next
     safe offset. WebKit shapes every line of a wrapped paragraph on its own.

The scorer models the unsafe-to-break flags that the GSUB lookups set, not the
ones kerning adds. Kerning can make a stretch that Chromium shapes again reach
a few glyphs further, into the punctuation or word attached to its first or
last learned word, and those glyphs then take the stretch's tier. The
stretch's sum and tier, which are what the page shows, are unaffected. The
check allows that difference and nothing else, and counts it.

Needs fonttools and uharfbuzz, and node on the PATH to run the scorer.
"""
import argparse
import io
import json
import random
import re
import subprocess
import sys
from pathlib import Path

import uharfbuzz as hb
from fontTools.ttLib import TTFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PAGE = ROOT / "index.html"
FONT = ROOT / "fonts" / "SignalSans.ttf"
MODEL = HERE / "model_weights.json"
DATASET = HERE / "dataset.jsonl"

MODEL_BLOCK = re.compile(r'(<script type="application/json" id="model">\n)(.*?)(\n</script>)', re.S)
SCORER_BLOCK = re.compile(r'<script id="scorer">\n(.*?)</script>', re.S)
PAGE_KEYS = ("state_min", "state_max", "t_focus", "t_filler", "weights")

# Runs the page's scorer over [text, wraps, lines] cases read from stdin.
HARNESS = """
const { model, scorer, cases } = JSON.parse(require("fs").readFileSync(0, "utf8"));
const score = new Function(scorer + "; return createScorer;")()(model);
const out = cases.map(([text, wraps, lines]) => {
  const { parts, unsafe, shown, by } = score(text, wraps, lines);
  // The tier the hover names for each character, and the sum it gives as
  // the reason: a tier must come from a sum on its side of the thresholds.
  const paint = Array.from(shown, (tier, k) => {
    const sum = by[k] ? by[k].sum : 0;
    if (tier > 0 ? sum < model.t_focus : tier < 0 && sum > model.t_filler) throw new Error("tier without its sum: " + JSON.stringify(text));
    return tier > 0 ? "A" : tier < 0 ? "F" : ".";
  });
  return [paint.join(""), Array.from(unsafe.subarray(0, text.length), (u) => (u ? "u" : ".")).join(""), parts.map((part) => [part.start, part.end])];
});
process.stdout.write(JSON.stringify(out));
"""


def page_model(model):
    return {key: model[key] for key in PAGE_KEYS}


def format_model(model):
    head = ", ".join(f'"{key}": {json.dumps(model[key])}' for key in PAGE_KEYS[:-1])
    lines = [""]
    for name, weight in model["weights"].items():
        item = f"{json.dumps(name)}: {weight}"
        if len(lines[-1]) + len(item) > 96:
            lines.append("")
        lines[-1] += (", " if lines[-1] else "") + item
    return "{" + head + ', "weights": {\n  ' + ",\n  ".join(lines) + "\n}}"


class Shaper:
    def __init__(self, path):
        font = TTFont(path)
        self.order = font.getGlyphOrder()
        self.cmap = font.getBestCmap()
        self.font = hb.Font(hb.Face(hb.Blob(path.read_bytes())))
        # Kerning flags offsets inside words too. Without GPOS, what is left
        # is what the scorer models: the flags the GSUB lookups set.
        del font["GPOS"]
        data = io.BytesIO()
        font.save(data)
        self.gsub_only = hb.Font(hb.Face(hb.Blob(data.getvalue())))

    def shape(self, text, kerning=True):
        """Tier and unsafe-to-break flag of each character of a run."""
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(self.font if kerning else self.gsub_only, buf, {})
        infos = buf.glyph_infos
        assert len(infos) == len(text), "the font maps every character to one glyph"
        tiers = ["."] * len(text)
        unsafe = [False] * (len(text) + 1)
        for info in infos:
            name = self.order[info.codepoint]
            if ".w_" in name or ".s_" in name or ".dot" in name:
                tiers[info.cluster] = "!"  # a working glyph that should never reach the screen
            elif ".attn" in name:
                tiers[info.cluster] = "A"
            elif name.endswith(".fill"):
                tiers[info.cluster] = "F"
            unsafe[info.cluster] = bool(info.flags & 1)
        unsafe[0] = False
        return tiers, unsafe

    def runs(self, text):
        """The text's length in UTF-16 code units, as the page counts it, and
        its runs: the stretches in which every character is in the font."""
        units = []
        for ch in text:
            code = ord(ch)
            units += [None, None] if code > 0xFFFF else [ch if code in self.cmap else None]
        runs = []
        start = None
        for i, unit in enumerate(units + [None]):
            if unit is None:
                if start is not None:
                    runs.append((start, "".join(units[start:i])))
                start = None
            elif start is None:
                start = i
        return len(units), runs

    def flags(self, text):
        length, runs = self.runs(text)
        out = []
        for start, run in runs:
            out += ["."] * (start - len(out))
            out += ["u" if u else "." for u in self.shape(run, kerning=False)[1][:-1]]
        return "".join(out + ["."] * (length - len(out)))

    def paint(self, text, wraps=(), lines=False, kerning=True):
        """What a browser shows: each run shaped whole, then wrapped lines
        shaped again the way Chromium (or, with lines, WebKit) does it.
        kerning=False leaves kerning's unsafe-to-break flags out."""
        length, runs = self.runs(text)
        out = []
        for i, run in runs:
            out += ["."] * (i - len(out))
            tiers, unsafe = self.shape(run, kerning)
            j = i + len(run)
            cuts = [i] + [w for w in wraps if i < w < j] + [j]
            for a, b in zip(cuts, cuts[1:]):
                if lines:
                    if len(cuts) > 2:
                        tiers[a - i:b - i] = self.shape(run[a - i:b - i])[0]
                    continue
                first_safe = a
                while first_safe < b and unsafe[first_safe - i]:
                    first_safe += 1
                if first_safe > a:
                    tiers[a - i:first_safe - i] = self.shape(run[a - i:first_safe - i])[0]
                if b < j and run[b - 1 - i] != " ":
                    last_safe = b
                    while last_safe > first_safe and unsafe[last_safe - i]:
                        last_safe -= 1
                    if last_safe < b:
                        tiers[last_safe - i:b - i] = self.shape(run[last_safe - i:b - i])[0]
            out += tiers
        return "".join(out + ["."] * (length - len(out)))


def corpus(model, rng):
    rows = [json.loads(line)["text"] for line in DATASET.read_text(encoding="utf-8").splitlines() if line.strip()]
    texts = list(rows)
    features = list(model["weights"])
    # Near misses of the features, and words that contain them.
    words = """the cache stores a we set to next week staging I you it id ID Id _id id_ id2 on can i if you'd
        you\u2019re you\u2018re happy needy needs needed unhappy warnings WARNING wArning out out: alert headset
        pleased confirm let knows justice wanted rights don\u2019t hesitate that\u2019s any of offer freedom problems
        required here\u2019s lets thankful I\u2019d note risky lovely gladly hopes reached picks willing quickly
        errors questions Critical: Note: Blocked: TODO:""".split()
    glue = [" "] * 6 + [", ", ": ", "; ", " \u2014 ", " - ", ". ", ". ", "! ", "? ", "... ", "?! ", "!! ", ".", "!", "?",
                        "\u2026 ", " (", ") ", ' "', '" ', "'", "/", "-", "_", " v2.4 ", " stripe_webhook.ts ", " e.g. ",
                        " 3.5% ", " caf\u00e9 ", " \u2192 ", "\u00a0", " \u2022 ", "\n", "\n\n", "\t", " \u0142 ",
                        " \U0001F680 ", " \u2713 ", "\u201c", "\u201d ", " \u2018", "\u2019 ", "  ", "`", " 12 ", "x", "s"]
    for _ in range(6000):
        text = ""
        for _ in range(rng.randint(1, 14)):
            word = rng.choice(features) if rng.random() < 0.67 else rng.choice(words)
            if rng.random() < 0.2:
                word = word[0].upper() + word[1:]
            if rng.random() < 0.03:
                word = word.upper()
            text += word + rng.choice(glue)
        texts.append(text)
    # Several sentences in one run, as in a real reply.
    for _ in range(1500):
        texts.append(rng.choice([" ", " ", "\n", "  "]).join(rng.choice(rows) for _ in range(rng.randint(2, 6))))
    return texts


def random_wraps(text, rng):
    units = "".join(ch if ord(ch) <= 0xFFFF else "\0\0" for ch in text)
    wraps = []
    for k in range(1, len(units)):
        before, here = units[k - 1], units[k]
        if before == " " and here != " ":
            chance = 0.18
        elif before in "-/?!" and here.isalnum():
            chance = 0.3
        else:
            chance = 0.004
        if here != "\0" and rng.random() < chance:
            wraps.append(k)
    return wraps


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sync", action="store_true", help="copy classifier/model_weights.json into index.html first")
    args = parser.parse_args()

    model = page_model(json.loads(MODEL.read_text(encoding="utf-8")))
    page = PAGE.read_text(encoding="utf-8")
    block = MODEL_BLOCK.search(page)
    if not block:
        sys.exit('index.html has no <script type="application/json" id="model"> block')
    if args.sync and block.group(2) != format_model(model):
        page = page[:block.start(2)] + format_model(model) + page[block.end(2):]
        PAGE.write_text(page, encoding="utf-8")
        print("Copied model_weights.json into index.html")
    elif json.loads(block.group(2)) != model:
        sys.exit("The weights in index.html differ from classifier/model_weights.json. Run with --sync.")
    print(f"Weights in the page match model_weights.json ({len(model['weights'])} features)")

    rng = random.Random(7)
    shaper = Shaper(FONT)
    texts = corpus(model, rng)
    cases = [[text, [], False] for text in texts]
    for text in texts:
        wraps = random_wraps(text, rng)
        if wraps:
            cases += [[text, wraps, False], [text, wraps, True]]
    result = subprocess.run(
        ["node", "-e", HARNESS],
        input=json.dumps({"model": model, "scorer": SCORER_BLOCK.search(page).group(1), "cases": cases}),
        capture_output=True, text=True, check=True,
    )
    checks = {"tiers": [0, 0], "unsafe-to-break flags": [0, 0], "Chromium wraps": [0, 0], "WebKit wraps": [0, 0]}
    tails = 0
    shown = 0
    for (text, wraps, lines), (paint, unsafe, parts) in zip(cases, json.loads(result.stdout)):
        if not wraps:
            compare = [("tiers", paint, shaper.paint(text)), ("unsafe-to-break flags", unsafe, shaper.flags(text))]
        elif lines:
            compare = [("WebKit wraps", paint, shaper.paint(text, wraps, lines=True))]
        else:
            compare = [("Chromium wraps", paint, shaper.paint(text, wraps, kerning=False))]
            # With kerning's flags too, a stretch may only reach further.
            kerned = shaper.paint(text, wraps)
            if kerned != paint:
                tails += 1
                for k in (k for k in range(len(paint)) if paint[k] != kerned[k]):
                    end = max((end for _, end in parts if end <= k), default=0)
                    start = min((start for start, _ in parts if start > k), default=len(paint))
                    after = end and kerned[k] == kerned[end - 1]
                    before = start < len(paint) and kerned[k] == kerned[start]
                    if paint[k] != "." or not (after or before):
                        compare.append(("Chromium wraps", paint, kerned))
                        break
        for name, mine, want in compare:
            checks[name][1] += 1
            if mine == want:
                checks[name][0] += 1
            elif shown < 10:
                shown += 1
                print(f"MISMATCH in {name}: {text!r} wraps={wraps}\n  page {mine}\n  font {want}")
    for name, (good, total) in checks.items():
        print(f"{name}: {good}/{total} texts match HarfBuzz")
    print(f"Chromium wraps: in {tails} of those texts kerning carried a stretch's tier a few glyphs further")
    if any(good != total for good, total in checks.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
