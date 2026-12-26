# Signal Sans

A pure-OpenType reading-focus font for AI output. Drop `fonts/SignalSans.woff2` onto a page with `@font-face` and the font itself sorts the text into three calm tiers — no JavaScript touches the text.

- **Filler** — AI fluff (sycophancy, throat-clearing, sign-offs) feathers back into a soft light gray, Geist 350.
- **Context** — ordinary sentences stay in calm charcoal, Geist 400.
- **Focus** — questions, warnings, blockers, and approval asks step the whole sentence into near-black, Geist 500. Only the anchors (`Warning:`, `Action required:`, `Blocked:`, `Note:`, and the `?`) carry a soft, desaturated tint.

Built on [Geist](https://vercel.com/font) (SIL Open Font License 1.1), with Geist's kerning restored across the three weights. Color comes from `COLR`/`CPAL`, so palettes are selectable with CSS `font-palette`.

## Playground

Open `index.html` in a browser, or serve the folder:

```bash
python3 -m http.server 8000
```

The playground is a plain `<textarea>` styled with Signal Sans, plus palette controls and a Plain Geist toggle.

## Files

- `index.html` — playground
- `fonts/SignalSans.woff2`, `fonts/SignalSans.ttf` — the compiled font
- `fonts/SignalSans.fea` — the generated OpenType feature source
- `fonts/Geist-Variable.woff2`, `fonts/Geist-Regular.woff2` — Geist used by the playground UI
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
