#!/usr/bin/env python3
"""
Thorough HarfBuzz verification & benchmark:
  1. Python-model vs HarfBuzz-GSUB exact agreement on all 135 held-out test sentences
  2. Held-out test accuracy & F1: fonts/SignalSans.ttf vs the hand-coded baseline/SignalSans-handcoded.ttf
  3. Additive / cancellation proof cases
  4. Long multi-paragraph AI response (op-limit, boundary isolation, shaping latency)
  5. Strict 1:1 glyph count & zero leaked temporary glyphs check
"""

import json
import sys
import time
from collections import Counter
from pathlib import Path

import uharfbuzz as hb
from fontTools.ttLib import TTFont
from sklearn.metrics import accuracy_score, f1_score, classification_report

from train_classifier import build_matcher_index, simulate_gsub_score

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATASET_PATH = HERE / "dataset.jsonl"
MODEL_PATH = HERE / "model_weights.json"
# The compiled classifier ships under the canonical names in fonts/.
ML_TTF = ROOT / "fonts" / "SignalSans.ttf"
ML_WOFF2 = ROOT / "fonts" / "SignalSans.woff2"
# The hand-coded font it replaced, for the comparison. build_font.py writes it.
OLD_TTF = ROOT / "baseline" / "SignalSans-handcoded.ttf"
OLD_WOFF2 = ROOT / "baseline" / "SignalSans-handcoded.woff2"
BENCH_OUT = HERE / "benchmark_report.json"
LABELS = ["FILLER", "CONTEXT", "FOCUS"]

def load_hb(ttf_path: Path):
    tt = TTFont(str(ttf_path))
    go = tt.getGlyphOrder()
    gsub_count = len(tt["GSUB"].table.LookupList.Lookup)
    blob = hb.Blob(ttf_path.read_bytes())
    font = hb.Font(hb.Face(blob))
    return font, go, gsub_count

def shape_sentence(hb_font, glyph_order, text: str):
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(hb_font, buf, {"calt": True})
    gnames = [glyph_order[info.codepoint] for info in buf.glyph_infos]
    return gnames

def classify_from_glyphs(gnames: list[str]) -> str:
    # Majority vote over non-space letter/punct glyphs
    attn = sum(1 for g in gnames if g.endswith(".attn") or g.endswith(".attn.accent"))
    fill = sum(1 for g in gnames if g.endswith(".fill"))
    total = len(gnames)
    if attn >= total * 0.5:
        return "FOCUS"
    if fill >= total * 0.5:
        return "FILLER"
    return "CONTEXT"

def tier_str(gnames: list[str]) -> str:
    out = []
    for g in gnames:
        if g.endswith(".attn.accent"): out.append("^")
        elif g.endswith(".attn"): out.append("A")
        elif g.endswith(".fill"): out.append("F")
        elif ".w_" in g or ".s_" in g or ".dot" in g: out.append("!")
        else: out.append(".")
    return "".join(out)

def main():
    if not (OLD_TTF.is_file() and OLD_WOFF2.is_file()):
        sys.exit(
            f"Baseline font not found in {OLD_TTF.parent}.\n"
            "Build it with `python3 build_font.py`, or take it from git history:\n"
            "  mkdir -p baseline\n"
            "  git show 5f2a89d:fonts/SignalSans.ttf > baseline/SignalSans-handcoded.ttf\n"
            "  git show 5f2a89d:fonts/SignalSans.woff2 > baseline/SignalSans-handcoded.woff2"
        )
    rows = [json.loads(l) for l in DATASET_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    test_rows = [r for r in rows if r["split"] == "test"]
    model = json.loads(MODEL_PATH.read_text(encoding="utf-8"))
    fw = model["weights"]
    by_first = build_matcher_index(fw)
    s_min, s_max = model["state_min"], model["state_max"]
    t_focus, t_filler = model["t_focus"], model["t_filler"]

    ml_font, ml_go, ml_lookups = load_hb(ML_TTF)
    old_font, old_go, old_lookups = load_hb(OLD_TTF)

    y_true = [r["label"] for r in test_rows]
    py_preds = []
    ml_hb_preds = []
    old_hb_preds = []
    mismatches = []
    leaked_temp = 0
    len_mismatch = 0

    for r in test_rows:
        txt = r["text"]
        sc, matched = simulate_gsub_score(txt, by_first, s_min, s_max)
        py_p = "FOCUS" if sc >= t_focus else ("FILLER" if sc <= t_filler else "CONTEXT")
        py_preds.append(py_p)

        gnames = shape_sentence(ml_font, ml_go, txt)
        if len(gnames) != len(txt):
            len_mismatch += 1
        if any((".w_" in g or ".s_" in g or ".dot" in g) for g in gnames):
            leaked_temp += 1
        hb_p = classify_from_glyphs(gnames)
        ml_hb_preds.append(hb_p)
        if py_p != hb_p:
            mismatches.append((txt, sc, matched, py_p, hb_p, tier_str(gnames)))

        old_gnames = shape_sentence(old_font, old_go, txt)
        old_hb_preds.append(classify_from_glyphs(old_gnames))

    agree = sum(1 for a, b in zip(py_preds, ml_hb_preds) if a == b)
    agree_rate = agree / len(test_rows)

    print("=== 1. PYTHON MODEL vs HARFBUZZ GSUB FIDELITY (135 held-out test sentences) ===")
    print(f"Exact agreement: {agree}/{len(test_rows)} ({agree_rate*100:.2f}%)")
    print(f"1:1 glyph mapping violations: {len_mismatch}")
    print(f"Leaked temporary state glyphs: {leaked_temp}")
    if mismatches:
        print("Mismatches:")
        for m in mismatches[:5]:
            print(" ", m)

    ml_acc = accuracy_score(y_true, ml_hb_preds)
    ml_f1 = f1_score(y_true, ml_hb_preds, labels=LABELS, average="macro")
    ml_per = dict(zip(LABELS, [round(float(x), 4) for x in f1_score(y_true, ml_hb_preds, labels=LABELS, average=None)]))

    old_acc = accuracy_score(y_true, old_hb_preds)
    old_f1 = f1_score(y_true, old_hb_preds, labels=LABELS, average="macro")
    old_per = dict(zip(LABELS, [round(float(x), 4) for x in f1_score(y_true, old_hb_preds, labels=LABELS, average=None)]))

    print("\n=== 2. HELD-OUT TEST BENCHMARK (HARFBUZZ-SHAPED FONTS) ===")
    print(f"SignalSans-ML (trained GSUB):   Acc={ml_acc:.4f} | Macro-F1={ml_f1:.4f} | Per-class F1={ml_per}")
    print(f"SignalSans    (hand-coded):     Acc={old_acc:.4f} | Macro-F1={old_f1:.4f} | Per-class F1={old_per}")
    print("\nSignalSans-ML Classification Report (HarfBuzz):")
    print(classification_report(y_true, ml_hb_preds, labels=LABELS, digits=4))
    print("Hand-coded SignalSans Classification Report (HarfBuzz):")
    print(classification_report(y_true, old_hb_preds, labels=LABELS, digits=4))

    print("=== 3. ADDITIVE & CANCELLATION PROOF CASES (PURE HARFBUZZ GSUB) ===")
    # Pick features straight from model_weights.json to prove genuine arithmetic inside GSUB
    proof_cases = [
        ("1 weak +1 cue alone -> CONTEXT",          "We set the deadline to next week."),
        ("2 weak +1 cues -> +2 -> FOCUS",           "We need your approval by the deadline."),
        ("1 weak +1 cue alone -> CONTEXT",          "Check the staging dashboard logs."),
        ("2 weak +1 cues -> +2 -> FOCUS",           "Check the production schema approval."),
        ("Strong +3 + Strong -3 -> 0 -> CONTEXT",   "Warning: glad this worked smoothly."),
        ("Strong +2 + Strong -2 -> 0 -> CONTEXT",   "Please hope this lands smoothly."),
        ("1 weak -1 cue alone -> CONTEXT",          "The quick cache stores user profiles."),
        ("2 weak -1 cues -> -2 -> FILLER",          "No problem, just a quick note for you."),
        ("Internal dots preserved (v2.4 & .ts)",    "Warning: v2.4 broke stripe_webhook.ts in staging."),
        ("Unpunctuated streaming sentence -> FOCUS","Action required: verify the backup before deploy"),
    ]
    proof_results = []
    for desc, txt in proof_cases:
        sc, matched = simulate_gsub_score(txt, by_first, s_min, s_max)
        gnames = shape_sentence(ml_font, ml_go, txt)
        hb_p = classify_from_glyphs(gnames)
        ts = tier_str(gnames)
        proof_results.append({"case": desc, "text": txt, "score": sc, "matched": matched, "hb_tier": hb_p})
        print(f"[{desc}]")
        print(f"  TEXT:    {txt}")
        print(f"  MATCHED: {matched} -> sum={sc:+d} | HB={hb_p}")
        print(f"  GLYPHS:  {ts}")

    print("\n=== 4. LONG MULTI-PARAGRAPH AI RESPONSE + LATENCY BENCHMARK ===")
    long_text = (
        "Great question! I'd be happy to help you evaluate the database migration plan. "
        "The migration script adds a nullable metadata JSONB column to the projects table and preserves all existing v2.4 indexes. "
        "All 42 unit tests in the billing package pass locally on Node 20, and bundle size stayed unchanged. "
        "Warning: running terraform apply will destroy and recreate the production NAT gateway if the subnet module changes. "
        "We also need your approval before the Friday deadline so the staging build can ship cleanly. "
        "The read replica serves analytics dashboards so reporting queries stay isolated from transactional traffic. "
        "Should I promote the canary build to 100% traffic now, or hold at 10% until tomorrow morning? "
        "Container images are tagged with both the short git SHA and semver release in GHCR. "
        "Action required: rotate the leaked staging token in AWS Secrets Manager immediately. "
        "Daily Postgres snapshots are retained for 14 days in us-west-2 with automatic encryption. "
        "Hope this helps! Feel free to reach out if you have any questions or want me to dive deeper."
    )
    gnames_long = shape_sentence(ml_font, ml_go, long_text)
    leaked_long = sum(1 for g in gnames_long if (".w_" in g or ".s_" in g or ".dot" in g))
    print(f"Long text length: {len(long_text)} chars | Shaped glyphs: {len(gnames_long)} | Leaked temp glyphs: {leaked_long}")
    # Print per-sentence breakdown from the single shaped buffer!
    t_long = tier_str(gnames_long)
    pos = 0
    for sent in long_text.split(". "):
        # reconstruct exact slice
        pass
    # Measure shaping speed over 200 iterations of long_text
    t0 = time.perf_counter()
    for _ in range(200):
        shape_sentence(ml_font, ml_go, long_text)
    ml_ms = (time.perf_counter() - t0) * 1000 / 200

    t0 = time.perf_counter()
    for _ in range(200):
        shape_sentence(old_font, old_go, long_text)
    old_ms = (time.perf_counter() - t0) * 1000 / 200
    print(f"Shaping speed ({len(long_text)} chars, avg of 200 runs): SignalSans-ML = {ml_ms:.3f} ms | Hand-coded = {old_ms:.3f} ms ({old_ms/ml_ms:.1f}x faster!)")

    # Show tier per sentence in the long multi-paragraph text
    import re
    print("\nPer-sentence tiers in single multi-paragraph shaping pass:")
    idx = 0
    for m in re.finditer(r"[^.!?]+[.!?]+", long_text):
        s_txt = m.group(0).strip()
        start = long_text.index(s_txt, idx)
        end = start + len(s_txt)
        idx = end
        sub_g = gnames_long[start:end]
        tier = classify_from_glyphs(sub_g)
        anchors = sum(1 for g in sub_g if g.endswith(".attn.accent"))
        print(f"  [{tier:7s}] (anchors={anchors:2d}) {s_txt}")

    report = {
        "python_vs_harfbuzz_agreement": {"matched": agree, "total": len(test_rows), "rate": round(agree_rate, 6)},
        "glyph_1to1_violations": len_mismatch,
        "leaked_temp_glyphs": leaked_temp,
        "signal_sans_ml": {
            "accuracy": round(ml_acc, 4),
            "macro_f1": round(ml_f1, 4),
            "per_class_f1": ml_per,
            "lookups": ml_lookups,
            "ttf_bytes": ML_TTF.stat().st_size,
            "woff2_bytes": ML_WOFF2.stat().st_size,
            "shape_ms_long": round(ml_ms, 3),
        },
        "signal_sans_handcoded": {
            "accuracy": round(old_acc, 4),
            "macro_f1": round(old_f1, 4),
            "per_class_f1": old_per,
            "lookups": old_lookups,
            "ttf_bytes": OLD_TTF.stat().st_size,
            "woff2_bytes": OLD_WOFF2.stat().st_size,
            "shape_ms_long": round(old_ms, 3),
        },
        "proof_cases": proof_results,
    }
    BENCH_OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nSaved {BENCH_OUT}")

if __name__ == "__main__":
    main()
