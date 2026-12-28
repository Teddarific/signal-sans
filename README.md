# Signal Sans

A pure-OpenType reading-focus font for AI output. Drop `fonts/SignalSans.woff2` onto a page with `@font-face` and the font itself sorts the text into three calm tiers — no JavaScript touches the text.

- **Filler** — AI fluff (sycophancy, throat-clearing, sign-offs) feathers back into a soft light gray, Geist 350.
- **Context** — ordinary sentences stay in calm charcoal, Geist 400.
- **Focus** — questions, warnings, blockers, and approval asks step the whole sentence into near-black, Geist 500. Only the anchors (`Warning:`, `Action required:`, `Blocked:`, `Important:`, `Note:`, and the `?`) carry a soft, desaturated tint.

Built on [Geist](https://vercel.com/font) (SIL Open Font License 1.1), with Geist's kerning restored across the three weights. Color comes from `COLR`/`CPAL`, so palettes are selectable with CSS `font-palette`.

## The classifier in the font

The tiers are not picked by a hand-written phrase list. A small linear classifier is trained on labelled sentences, and its weights are compiled into the font's `GSUB` table, so the text shaper runs the model while it lays out the text.

1. **Dataset.** `classifier/dataset.jsonl` holds 918 sentences of AI output from nine domains, labelled Filler, Context or Focus (306 each), split 648 / 135 / 135 into train, validation and test.
2. **Training.** `classifier/train_classifier.py` fits a `Lasso(alpha=0.002)` regression on the train split over words, two-word phrases, `word:` labels, `?` and `!`. Lasso keeps the model sparse: 71 features survive.
3. **Quantizing.** Each weight is rounded to a whole number from −3 to +3, and the two thresholds are tuned on the validation split: a sentence whose weights sum to **+2 or more is Focus**, **−2 or less is Filler**, anything between is Context. The running sum is clamped to −5..+5. The result is `classifier/model_weights.json`.
4. **Compiling.** `classifier/build_ml_font.py` turns that file into 35 `GSUB` lookups, run in this order under `calt`:
   - `mask_internal_dots` hides the `.` in `v2.4` and `webhook.ts`, so only real sentence ends count.
   - `feat_match` finds the learned words and phrases, longest first and on word boundaries, and tags the last glyph of each with its weight.
   - `accumulate` adds the tags up. The lookup ignores base glyphs (`GDEF` marks the tags and the sentence-ending punctuation as the only glyphs it sees), so each tag sits next to the previous running sum no matter how many words lie between them. One contextual substitution per tag is then a real, clamped addition.
   - `finalize_unpunctuated` closes a sentence that stops without punctuation, as streamed text does.
   - `back_prop` carries the verdict from the end of the sentence back to its start in one pass, with a reverse chaining substitution (`rsub`, GSUB type 8). `fwd_prop` covers the tail of an unpunctuated sentence.
   - `cleanup_states`, `unmask_internal_dots` and `anchors` put the working glyphs back and tint the anchors.

   Every substitution is one glyph for one glyph, so carets, selection and copy and paste behave as in any other font.

### Benchmark

On the 135 held-out test sentences, as shaped by HarfBuzz from the compiled fonts (`classifier/verify_ml_font.py`, results in `classifier/benchmark_report.json`):

| | Trained classifier | Hand-coded rules (before) |
| --- | --- | --- |
| Accuracy | **88.9%** | 75.6% |
| Macro-F1 | **0.892** | 0.752 |
| `.woff2` | **27.2 KB** (27,900 bytes) | 33.3 KB |
| `.ttf` | 79.1 KB (80,964 bytes) | 88.8 KB |
| GSUB lookups | 35 | 33 |
| Shaping a 1 KB reply | **0.95 ms** | 8.53 ms (9x slower) |

The quantized model scores 90.4% on the same split when simulated in Python (`classifier/eval_report.json`). The font agrees with that simulation on 133 of the 135 sentences; the other two hold two sentences each, which the font scores separately.

It is still a bag of words. `not` is worth +2 on its own, and two weak cues such as `will` and `on the` add up to Focus in a sentence that does not need you.

## Demo site

`index.html` is the whole site: one static page, no build step and no dependencies. Open it in a browser, or serve the folder:

```bash
python3 -m http.server 8000
```

The demo is a plain `<textarea>` set in Signal Sans, framed as a chat: a one-line question, then a reply that streams in, so you can watch the font fade the filler and snap a question into focus as its `?` arrives. The newest words come out of a soft blur into focus as they arrive, with no cursor or dot. Replay, in the strip at the foot of the card, streams another of the six sample replies, picked at random and never the same one twice in a row, and scrolls the question back into view if the card is taller than the screen. The samples read like a coding agent reporting back at the end of a task: a failed deploy, a flaky CI test, a schema migration, a production webhook error, a route refactor and a pull request review. Each is 110 to 155 words: what it found, the files it changed, the checks it ran, and then the warning, request or question that needs the reader. The box is live: clicking or tapping into it stops the stream so you can type or paste your own text, and Clear, beside Replay, empties it. Only focus stops the stream. A touch that lands on the reply and becomes a scroll does not, because on a phone the reply fills most of the screen. The sun and moon button in the page header, beside Download, turns the whole page light or dark and sets `font-palette` to Muted Clay or Dark Clay to match. It starts on what your system asks for and remembers your choice. The other five palettes are still in the font. The Download button opens a menu with the `.woff2` (web) and `.ttf` (desktop) files.

Point at a sentence in the reply and a small note shows what the classifier made of it: the tier, the sum, and the learned words the font found with their weights, for example `Focus +3`, `need +1`, `approval +1`, `deadline +1`. A soft backing marks the sentence. The note works on whatever the box holds, while it streams and after you type or paste, and it goes away when the pointer leaves, on a press, and while you type. On a touch screen, a tap that puts the caret in a sentence shows the note for it; a scroll never does.

Below the demo, the page has a short guide: the CSS to load the font and pick a palette for light and dark, with a Copy button, and the three commands that retrain the classifier and recompile the font.

The text is styled by CSS alone. The note floats over the page and the backing sits on a layer behind the textarea, so neither touches the text. The same goes for the streaming reveal, described below. The page's script streams the sample text, shows the note, runs the theme button, the download menu and the Copy button, and asks Chromium to re-shape the reply after each keystroke (see the notes under "Use it").

### How the reply streams in

The reply is never split into elements. A `<span>` around each word would cut the text into separate runs, and the font can only score a sentence it shapes as one run. So the textarea holds the reply as one string, and the reveal is made of three layers that each show that string whole:

- The textarea, with a CSS mask while the reply streams. Each line that is still arriving has one gradient in the mask, which fades the line's text out towards the writing. One more mask layer keeps the finished lines whole.
- Two copies of the reply on top of it, one with `filter: blur(1px)` and one with `blur(3px)`. Each copy is a single text node in the same font, size and palette, so the font shapes and colours it exactly as it does the textarea. Each has its own mask gradients: the softer copy shows nearest the writing, the other behind it, and the textarea's sharp text takes over from there back.

The gradients are `--fade` ems long (44, about a third of a second of writing), so a word goes from blurred and faint to sharp and full over that distance, with no edge anywhere. The script only moves the gradients: it sets `--at` (their positions) and `--done` (how far down the finished lines go) on the reply each frame. A gradient follows the head of the writing along its line, and when the head moves on, the gradient keeps going until the line is sharp to its last word. The copies are clipped to the lines that are still arriving, so the blur works on a few lines and not the whole reply. Every layer is text on a clear background. Nothing in the card's colour is laid over the text, which keeps the dark card free of banding. The copies take no pointer events, so hovering, clicking and scrolling reach the textarea as before.

Sample tokens arrive in small uneven bursts, and the head runs after them at an even pace. The textarea is given the reply up to the end of the word the head is in, as one new value each time, and the copies get the same string, so the font shapes each word whole before any of it shows. When the reply ends, or as soon as the textarea takes focus, the mask comes off and the copies are emptied in the same frame, and what is left is the plain textarea. The textarea keeps a compositing layer of its own at all times (`will-change: transform`), so the browser draws its text the same way with the mask as without. With `prefers-reduced-motion`, there is no mask and there are no copies: the words just arrive.

The card is as tall as the reply. Before a reply starts, the script counts the lines the whole reply runs to at the current width and sets `--rows` on the card, so the card does not change height while the reply streams in and there is no empty space under the last line. It counts again when the width changes.

### How the note stays honest

The note cannot ask the font what it did, so the page carries a copy of the weights (the `model` block) and a short script (the `scorer` block) that repeats the arithmetic of the `GSUB` lookups, quirks included. It also has to know what the browser does with a sentence that wraps, because the three engines differ (see "Use it"). The page measures which way its browser behaves. Where a wrapped line came out in a different tier from its sentence, that line gets a note of its own, with the sum the browser worked out for it. The same goes for text after a glyph that has no Focus or Filler form, such as an `é`, which stays Context whatever the sum.

A textarea does not say where its text is either. The page keeps a hidden copy of the reply in the same font, at the same width and line height, and reads the position of each sentence from the copy.

`classifier/verify_trace.py` checks the page against the font. It compares the weights in the page with `model_weights.json`, then runs the scorer and HarfBuzz over the dataset and 7,500 generated edge cases and requires the same tier for every character, with a sum behind it that selects that tier, the same unsafe-to-break flags, and the same result after wrapping the way Chromium and WebKit do. It needs `node` on the path.

```bash
python3 classifier/verify_trace.py
```

The sample replies live in a JSON block near the end of `index.html`. The reply's text runs the full width of the card inside one inset (`--pad`: 30px, or 20px on phones), which the question, the reply and the strip under it all share. It is set at 15px, and at 16px on touch screens, because iOS zooms the page when a field with smaller text takes focus. So the column can be any width from about 286px up, and the samples are written so that no sentence changes tier at a soft wrap at any of them. A sentence that is in Focus or Filler starts a line of its own and is short enough to fit on one line of a 360px phone (under about 278px at 16px). A sentence whose strong cues cancel does the same, or keeps the cues together in one unbreakable word at its end, as in `nothing failed!`. Text with no learned words can follow it on the same line and wrap freely. Each sample has sentences in all three tiers, at least one where weak cues add up, and at least one where strong cues cancel. All six run to 22 lines on desktop, so the page holds still between replies there. If you edit them, load the page in Chrome and Safari at a few widths between 360px and 1280px and hover the sentences that wrap: a note that says "After a line wrap, this browser scored this part on its own." marks one that changes tier.

To deploy, point any static host at the repo root. On Vercel, import the repo with the "Other" preset and no build command. The canonical, `og:url` and `og:image` URLs in `index.html` are absolute and point at `https://signalsans.com/`; update those four lines if the domain changes.

## Use it

```css
@font-face {
  font-family: "Signal Sans";
  src: url("/fonts/SignalSans.woff2") format("woff2");
}

@font-palette-values --signal {
  font-family: "Signal Sans";
  base-palette: 0; /* 0 Muted Clay, 1 Dusty Slate, 2 Quiet Sage, 3 Pure Ink,
                      4 Whisper, 5 Dark Clay, 6 Dark Slate */
}

.ai-output {
  font-family: "Signal Sans", sans-serif;
  font-palette: --signal;
  color: #57534E; /* Context tier */
  letter-spacing: 0; /* see below */
}
```

Things to know:

- In Chromium-based browsers, any `letter-spacing` other than `0` turns contextual alternates off, and the tiers with them. Set it to `0` on the element, including when a parent sets tracking.
- Browsers shape a sentence that wraps in different ways, so its later lines can come out in a different tier. Firefox keeps the tier of the whole sentence on every line. Chromium keeps it on the first line and scores each later line by the learned words on that line alone. WebKit scores every line of a wrapped paragraph alone. (Measured by reading pixels in Chrome 157, Firefox 162 and Playwright's WebKit 27.2 build.) In all three, a question is in Focus on the line that holds its `?`.
- In Chromium, when text changes one piece at a time (typing in a field, or `appendData()` on a text node), only the text around the edit is shaped again, so a phrase that the edit completes can be missed. Replacing the whole string (`textContent`, `nodeValue`, `value`) or appending new nodes is shaped correctly, so streamed output rendered that way is fine.
- Focus and Filler forms exist for Basic Latin and common punctuation. Other glyphs in the font, such as `é` or `→`, always render in Context and end the run of a tier.
- The desktop `.ttf` installs under the family name "Signal Sans ML".

## Files

- `index.html` — the demo site
- `fonts/SignalSans.woff2`, `fonts/SignalSans.ttf` — the compiled font
- `fonts/SignalSans.fea` — the generated OpenType feature source
- `fonts/Geist-Variable.woff2` — Geist, used by the site UI
- `fonts/Geist-Regular.woff2` — static Geist Regular (not loaded by the site)
- `fonts/GeistMono-Regular.woff2` — Geist Mono (Basic Latin subset), used for the site's code and labels
- `favicon.svg`, `apple-touch-icon.png`, `og.png` — icons and the link-preview image
- `classifier/build_dataset.py`, `classifier/dataset.jsonl` — the labelled sentences and the script that writes them
- `classifier/train_classifier.py` — trains and quantizes the model; writes `model_weights.json` and `eval_report.json`
- `classifier/build_ml_font.py` — compiles `model_weights.json` and Geist into `fonts/SignalSans.*`
- `classifier/verify_ml_font.py` — shapes the test split with HarfBuzz and benchmarks the font against the hand-coded one; writes `benchmark_report.json`
- `classifier/verify_trace.py` — checks the demo page's hover note against the font
- `build_font.py` — compiles the earlier hand-coded font into `baseline/`, for the benchmark
- `test_shape.py` — shapes sample AI messages with HarfBuzz and prints the tier of each glyph

## Retraining and recompiling

The font compiles from the Geist variable font (`Geist-VariableFont_wght.ttf`, available from [vercel/geist-font](https://github.com/vercel/geist-font)).

```bash
pip install fonttools brotli uharfbuzz scikit-learn numpy
```

Point the build scripts at Geist in one of three ways, in order of precedence:

1. `--geist` flag: `python3 classifier/build_ml_font.py --geist path/to/Geist-VariableFont_wght.ttf`
2. `GEIST_FONT_PATH` environment variable
3. A local copy at `sources/Geist-VariableFont_wght.ttf` (ignored by git)

Then run the pipeline from the repo root. Each step reads what the one before it wrote:

```bash
python3 classifier/build_dataset.py      # writes classifier/dataset.jsonl
python3 classifier/train_classifier.py   # writes model_weights.json, eval_report.json
python3 classifier/build_ml_font.py      # writes fonts/SignalSans.{ttf,woff2,fea}
python3 build_font.py                    # writes the hand-coded baseline into baseline/
python3 classifier/verify_ml_font.py     # benchmarks both; writes benchmark_report.json
python3 classifier/verify_trace.py --sync  # copies the weights into index.html and checks the hover note
```

To change what the font learns, edit the sentences in `classifier/build_dataset.py` and run the pipeline again. The split is seeded, so the same dataset gives the same weights and the same `.fea`. After a rebuild, update the file sizes and the glyph and lookup counts quoted in `index.html` and in this file, and check the sample replies as described under "Demo site".

`baseline/` is ignored by git. `build_font.py` rebuilds the hand-coded font from source; to benchmark against the exact binary that shipped before, take it from history instead:

```bash
mkdir -p baseline
git show 5f2a89d:fonts/SignalSans.ttf > baseline/SignalSans-handcoded.ttf
git show 5f2a89d:fonts/SignalSans.woff2 > baseline/SignalSans-handcoded.woff2
```
