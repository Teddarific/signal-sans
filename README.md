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

The demo is a plain `<textarea>` set in Signal Sans. A Signal Sans / Plain Geist toggle turns the substitutions off with `font-feature-settings: "calt" 0`, the palette chips switch `font-palette` (the two dark palettes also switch the page to dark), and Custom overrides the anchor tint (CPAL entry 2) with `@font-palette-values`. The text is styled by CSS alone; the page's small script only fills in presets, the Custom tint, and the copyable CSS snippet.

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
}
```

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
