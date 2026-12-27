# Signal Sans

A pure-OpenType reading-focus font for AI output. Drop `fonts/SignalSans.woff2` onto a page with `@font-face` and the font itself sorts the text into three calm tiers — no JavaScript touches the text.

- **Filler** — AI fluff (sycophancy, throat-clearing, sign-offs) feathers back into a soft light gray, Geist 350.
- **Context** — ordinary sentences stay in calm charcoal, Geist 400.
- **Focus** — questions, warnings, blockers, and approval asks step the whole sentence into near-black, Geist 500. Only the anchors (`Warning:`, `Action required:`, `Blocked:`, `Note:`, and the `?`) carry a soft, desaturated tint.

Built on [Geist](https://vercel.com/font) (SIL Open Font License 1.1), with Geist's kerning restored across the three weights. Color comes from `COLR`/`CPAL`, so palettes are selectable with CSS `font-palette`.

## Demo site

`index.html` is the whole site: one static page, no build step and no dependencies. Open it in a browser, or serve the folder:

```bash
python3 -m http.server 8000
```

The demo is a plain `<textarea>` set in Signal Sans, framed as a chat: a one-line question, then a reply that streams in piece by piece, so you can watch the font fade the filler and snap a question into focus as its `?` arrives. Replay streams another of the six sample replies, picked at random and never the same one twice in a row. Clicking into the reply stops the stream so you can edit it or paste your own. Four dots under the reply switch `font-palette` between Muted Clay, Dusty Slate, Quiet Sage and Dark Clay (which also turns the page dark). The Download button at the top opens a menu with the `.woff2` (web) and `.ttf` (desktop) files.

The text is styled by CSS alone. The page's script streams the sample text, runs the download menu, keeps the copyable CSS snippet in step with the palette, and asks Chromium to re-shape the reply after each keystroke (see the notes under "Use it").

The sample replies live in a JSON block near the end of `index.html`. They are written so that no sentence loses its tier at a soft wrap, which is why the reply's text column has a fixed measure on phones and on desktop. If you edit them, check both widths in Chrome.

To deploy, point any static host at the repo root. On Vercel, import the repo with the "Other" preset and no build command. The canonical, `og:url` and `og:image` URLs in `index.html` are absolute and point at `https://signal-sans-beta.vercel.app/`; update those four lines when the site moves to its own domain.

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

Three things to know in Chromium-based browsers:

- Any `letter-spacing` other than `0` turns contextual alternates off, and the tiers with them. Set it to `0` on the element, including when a parent sets tracking.
- Text is re-shaped around a soft wrap, so a long Focus or Filler sentence can drop back to Context on its second line.
- When text changes one piece at a time (typing in a field, or `appendData()` on a text node), only the text around the edit is shaped again, so a phrase that the edit completes can be missed. Replacing the whole string (`textContent`, `nodeValue`, `value`) or appending new nodes is shaped correctly, so streamed output rendered that way is fine.

## Files

- `index.html` — the demo site
- `fonts/SignalSans.woff2`, `fonts/SignalSans.ttf` — the compiled font
- `fonts/SignalSans.fea` — the generated OpenType feature source
- `fonts/Geist-Variable.woff2` — Geist, used by the site UI
- `fonts/Geist-Regular.woff2` — static Geist Regular (not loaded by the site)
- `fonts/GeistMono-Regular.woff2` — Geist Mono (Basic Latin subset), used for the site's code and labels
- `favicon.svg`, `apple-touch-icon.png`, `og.png` — icons and the link-preview image
- `build_font.py` — compiles the font
- `test_shape.py` — shapes sample AI messages with HarfBuzz to check the substitutions

## Rebuilding

The build compiles from the Geist variable font (`Geist-VariableFont_wght.ttf`, available from [vercel/geist-font](https://github.com/vercel/geist-font)) and writes into `fonts/`. It needs `fonttools` (with `brotli` for woff2); the shaping test also needs `uharfbuzz`.

```bash
pip install fonttools brotli uharfbuzz
```

Point the build at Geist in one of three ways, in order of precedence:

1. `--geist` flag: `python3 build_font.py --geist path/to/Geist-VariableFont_wght.ttf`
2. `GEIST_FONT_PATH` environment variable: `GEIST_FONT_PATH=path/to/Geist-VariableFont_wght.ttf python3 build_font.py`
3. A local copy at `sources/Geist-VariableFont_wght.ttf` (ignored by git), then just `python3 build_font.py`

Then check the shaping:

```bash
python3 test_shape.py
```
