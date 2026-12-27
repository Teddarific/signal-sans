#!/usr/bin/env python3
"""
Signal Sans ML — Pure-OpenType Compiled Quantized Linear Classifier Font
Compiles model_weights.json (learned Lasso quantized weights + thresholds)
directly into OpenType GSUB lookups on top of official Geist (350 / 400 / 500),
preserving:
  - Geist GPOS kerning across all tiers
  - All 7 CPAL color palettes (Muted Clay default .. Dark Slate)
  - Softened Colored Anchors (CPAL index 2)
  - Strict 1:1 character-to-glyph mapping (zero inserted glyphs)
  - True additive/subtractive quantized linear scoring via GDEF + IgnoreBaseGlyphs
  - Unlimited-length single-pass backward propagation via rsub (GSUB Type 8)
"""

import argparse
import copy
import json
import os
from pathlib import Path
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import Glyph
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools.subset import Subsetter, Options
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.colorLib.builder import buildCOLR, buildCPAL
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE_FONT_PATH = ROOT / "sources" / "Geist-VariableFont_wght.ttf"
BASE_FONT_PATH = Path(os.environ.get("GEIST_FONT_PATH", DEFAULT_BASE_FONT_PATH))
MODEL_PATH = ROOT / "classifier" / "model_weights.json"
# The site, the README and the downloads all point at fonts/SignalSans.*, so
# the compiled classifier ships under those names.
OUT_DIR = ROOT / "fonts"
OUT_TTF = OUT_DIR / "SignalSans.ttf"
OUT_WOFF2 = OUT_DIR / "SignalSans.woff2"
OUT_FEA = OUT_DIR / "SignalSans.fea"

ACTIVE_CHARS = (
    [chr(c) for c in range(0x20, 0x7F)]
    + ["\u2018", "\u2019", "\u201C", "\u201D", "\u2013", "\u2014", "\u2026"]
)

ANCHOR_LABELS = [
    "Warning:", "Action required:", "BLOCKED:", "Blocked:", "Important:",
    "Note:", "CAUTION:", "Caution:", "TODO:", "FIXME:", "Urgent:", "Critical:",
]

def hex_to_rgba(hex_str: str, alpha: float = 1.0):
    h = hex_str.lstrip("#")
    return (
        int(h[0:2], 16) / 255.0,
        int(h[2:4], 16) / 255.0,
        int(h[4:6], 16) / 255.0,
        alpha,
    )

def sname(v: int) -> str:
    if v < 0:
        return f"m{abs(v)}"
    if v > 0:
        return f"p{v}"
    return "z0"

def instantiate_and_subset(weight: float, keep_unicodes: set[int]) -> TTFont:
    font = TTFont(BASE_FONT_PATH)
    instantiateVariableFont(font, {"wght": weight}, inplace=True)
    opts = Options()
    opts.layout_features = ["kern"]
    opts.name_IDs = ["*"]
    opts.glyph_names = True
    opts.hinting = False
    opts.desubroutinize = True
    subsetter = Subsetter(options=opts)
    subsetter.populate(unicodes=keep_unicodes)
    subsetter.subset(font)
    return font

def copy_decomposed_glyph(src_font: TTFont, glyph_name: str):
    glyph_set = src_font.getGlyphSet()
    pen = TTGlyphPen(glyph_set)
    glyph_set[glyph_name].draw(pen)
    return pen.glyph()

def set_name_records(font: TTFont):
    name_table = font["name"]
    records = {
        1: "Signal Sans ML",
        2: "Regular",
        3: "3.000;SIGN;SignalSansML-Regular",
        4: "Signal Sans ML",
        5: "Version 3.000",
        6: "SignalSansML-Regular",
        8: "Portfolio Poseidon",
        9: "Built on Geist (SIL OFL 1.1)",
        10: "Pure-OpenType compiled linear classifier font for AI output with zero JavaScript.",
        16: "Signal Sans ML",
        17: "Regular",
    }
    name_table.names = [n for n in name_table.names if n.nameID not in records]
    for name_id, value in records.items():
        name_table.setName(value, name_id, 3, 1, 0x0409)
        name_table.setName(value, name_id, 1, 0, 0)

def propagate_kerning(font: TTFont, active_glyphs: list[str]):
    """Copy Geist's kerning from base glyphs onto .attn, .fill, and .attn.accent variants."""
    if "GPOS" not in font:
        return
    suffixes = ["", ".attn", ".fill", ".attn.accent"]
    gpos = font["GPOS"].table
    order = set(font.getGlyphOrder())
    variants = {g: [g + s for s in suffixes if (g + s) in order] for g in active_glyphs}
    for lookup in gpos.LookupList.Lookup:
        for st in lookup.SubTable:
            st = st.ExtSubTable if lookup.LookupType == 9 else st
            if st.Format == 1:
                new_cov, new_sets = [], []
                for first, ps in zip(st.Coverage.glyphs, st.PairSet):
                    firsts = variants.get(first, [first])
                    recs = []
                    for p in ps.PairValueRecord:
                        for sec in variants.get(p.SecondGlyph, [p.SecondGlyph]):
                            q = copy.deepcopy(p)
                            q.SecondGlyph = sec
                            recs.append(q)
                    for fv in firsts:
                        nps = copy.deepcopy(ps)
                        nps.PairValueRecord = [copy.deepcopy(r) for r in recs]
                        nps.PairValueCount = len(recs)
                        new_cov.append(fv)
                        new_sets.append(nps)
                st.Coverage.glyphs = new_cov
                st.PairSet = new_sets
                st.PairSetCount = len(new_sets)
            elif st.Format == 2:
                cov = list(st.Coverage.glyphs)
                for g in active_glyphs:
                    for v in variants[g][1:]:
                        if g in cov and v not in cov:
                            cov.append(v)
                        for cd in (st.ClassDef1, st.ClassDef2):
                            if g in cd.classDefs and v not in cd.classDefs:
                                cd.classDefs[v] = cd.classDefs[g]
                st.Coverage.glyphs = cov
    gid = {g: i for i, g in enumerate(font.getGlyphOrder())}
    for lookup in gpos.LookupList.Lookup:
        for st in lookup.SubTable:
            st = st.ExtSubTable if lookup.LookupType == 9 else st
            if getattr(st, "Format", None) == 1 and hasattr(st, "PairSet"):
                pairs = sorted(zip(st.Coverage.glyphs, st.PairSet), key=lambda p: gid[p[0]])
                st.Coverage.glyphs = [p[0] for p in pairs]
                st.PairSet = [p[1] for p in pairs]
            elif hasattr(st, "Coverage"):
                st.Coverage.glyphs = sorted(st.Coverage.glyphs, key=lambda g: gid[g])

def feature_to_tokens(feat: str, cmap: dict[int, str]) -> list[str] | None:
    tokens = []
    for idx, ch in enumerate(feat):
        if ch == "'":
            g1 = cmap.get(ord("'"))
            g2 = cmap.get(ord("\u2019"))
            if g1 and g2:
                tokens.append(f"[{g1} {g2}]")
            elif g1:
                tokens.append(g1)
            else:
                return None
            continue
        if idx == 0 and ch.isalpha():
            up = cmap.get(ord(ch.upper()))
            lo = cmap.get(ord(ch.lower()))
            if up and lo and up != lo:
                tokens.append(f"[{up} {lo}]")
            elif up or lo:
                tokens.append(up or lo)
            else:
                return None
            continue
        g = cmap.get(ord(ch))
        if not g:
            return None
        tokens.append(g)
    return tokens

def build_ml_fea(
    cmap: dict[int, str],
    active_glyphs: list[str],
    glyph_order: list[str],
    accent_names: dict[str, str],
    model: dict,
    np_tag_glyphs: list[str],
    punct_feat_weights: dict[str, int],
) -> str:
    feat_weights: dict[str, int] = model["weights"]
    s_min: int = model["state_min"]
    s_max: int = model["state_max"]
    t_focus: int = model["t_focus"]
    t_filler: int = model["t_filler"]
    states = list(range(s_min, s_max + 1))
    used_weights = sorted(set(feat_weights.values()))

    g_period = cmap[ord(".")]
    g_exclam = cmap[ord("!")]
    g_qmark = cmap[ord("?")]
    end_punct_base = [g_period, g_exclam, g_qmark]

    # Word characters for boundary guards
    word_chars = (
        [chr(c) for c in range(ord("A"), ord("Z") + 1)]
        + [chr(c) for c in range(ord("a"), ord("z") + 1)]
        + [chr(c) for c in range(ord("0"), ord("9") + 1)]
        + ["_"]
    )
    word_base = [cmap[ord(c)] for c in word_chars if ord(c) in cmap]
    # Include weight-tagged variants in @WORD so word-right boundary checks still work cleanly
    word_all = list(word_base)
    for g in np_tag_glyphs:
        if g in word_base:
            for w in used_weights:
                word_all.append(f"{g}.w_{sname(w)}")

    # Sentence-propagating glyphs (everything except sentence-end . ! ?, PLUS period.dot!)
    stop_set = set(end_punct_base)
    sent_base = [g for g in active_glyphs if g not in stop_set] + ["period.dot"]
    sent_attn = [f"{g}.attn" for g in active_glyphs if g not in stop_set] + ["period.dot.attn"]
    sent_fill = [f"{g}.fill" for g in active_glyphs if g not in stop_set] + ["period.dot.fill"]

    attn_all = [f"{g}.attn" for g in active_glyphs] + ["period.dot.attn"]
    fill_all = [f"{g}.fill" for g in active_glyphs] + ["period.dot.fill"]

    # GDEF classification:
    # Ligature (class 2) = all weight tags, state tags, and sentence-end punctuation (base/.attn/.fill)
    # Base (class 1) = everything else (including period.dot!)
    lig_glyphs = []
    for g in end_punct_base:
        lig_glyphs.extend([g, f"{g}.attn", f"{g}.fill"])
    for g in np_tag_glyphs:
        for w in used_weights:
            lig_glyphs.append(f"{g}.w_{sname(w)}")
        for s in states:
            lig_glyphs.append(f"{g}.s_{sname(s)}")
    for g_p, w in punct_feat_weights.items():
        lig_glyphs.append(f"{g_p}.w_{sname(w)}")
    lig_glyphs = list(dict.fromkeys(lig_glyphs))
    lig_set = set(lig_glyphs)
    base_gdef = [g for g in glyph_order if g not in lig_set and g != ".notdef"]

    lines = [
        "languagesystem DFLT dflt;",
        "languagesystem latn dflt;",
        "",
        f"@GDEF_BASE = [{' '.join(base_gdef)}];",
        f"@GDEF_LIG = [{' '.join(lig_glyphs)}];",
        "table GDEF {",
        "  GlyphClassDef @GDEF_BASE, @GDEF_LIG, , ;",
        "} GDEF;",
        "",
        f"@WORD = [{' '.join(word_all)}];",
        f"@SENT_BASE = [{' '.join(sent_base)}];",
        f"@SENT_ATTN = [{' '.join(sent_attn)}];",
        f"@SENT_FILL = [{' '.join(sent_fill)}];",
        f"@ATTN_ALL = [{' '.join(attn_all)}];",
        f"@FILL_ALL = [{' '.join(fill_all)}];",
        f"@NP_BASE = [{' '.join(np_tag_glyphs)}];",
        f"@NP_ATTN = [{' '.join(f'{g}.attn' for g in np_tag_glyphs)}];",
        f"@NP_FILL = [{' '.join(f'{g}.fill' for g in np_tag_glyphs)}];",
        f"@END_PUNCT_BASE = [{' '.join(end_punct_base)}];",
        f"@END_PUNCT_ANY = [{' '.join(end_punct_base + [f'{g}.attn' for g in end_punct_base] + [f'{g}.fill' for g in end_punct_base])}];",
        "",
    ]

    for w in used_weights:
        lines.append(f"@W_NP_{sname(w)} = [{' '.join(f'{g}.w_{sname(w)}' for g in np_tag_glyphs)}];")
    for s in states:
        lines.append(f"@S_{sname(s)} = [{' '.join(f'{g}.s_{sname(s)}' for g in np_tag_glyphs)}];")
    all_s = [f"{g}.s_{sname(s)}" for s in states for g in np_tag_glyphs]
    focus_s = [f"{g}.s_{sname(s)}" for s in states if s >= t_focus for g in np_tag_glyphs]
    filler_s = [f"{g}.s_{sname(s)}" for s in states if s <= t_filler for g in np_tag_glyphs]
    lines.append(f"@S_ALL = [{' '.join(all_s)}];")
    lines.append(f"@S_FOCUS = [{' '.join(focus_s)}];")
    lines.append(f"@S_FILLER = [{' '.join(filler_s)}];")
    lines.append("")

    # =========================================================================
    # HELPER SINGLE-SUB LOOKUPS (called only from contextual lookups)
    # =========================================================================
    lines.append("lookup to_dot {")
    lines.append(f"  sub {g_period} by period.dot;")
    lines.append("} to_dot;")
    lines.append("")

    for w in used_weights:
        lines.append(f"lookup to_w_{sname(w)} {{")
        lines.append(f"  sub @NP_BASE by @W_NP_{sname(w)};")
        for g_p, pw in punct_feat_weights.items():
            if pw == w:
                lines.append(f"  sub {g_p} by {g_p}.w_{sname(w)};")
        lines.append(f"}} to_w_{sname(w)};")
    lines.append("")

    for s in states:
        lines.append(f"lookup w_to_s_{sname(s)} {{")
        for w in used_weights:
            lines.append(f"  sub @W_NP_{sname(w)} by @S_{sname(s)};")
        lines.append(f"}} w_to_s_{sname(s)};")
    lines.append("")

    lines.append("lookup punct_to_attn {")
    for g in end_punct_base:
        lines.append(f"  sub {g} by {g}.attn;")
    for g_p, pw in punct_feat_weights.items():
        lines.append(f"  sub {g_p}.w_{sname(pw)} by {g_p}.attn;")
    lines.append("} punct_to_attn;")
    lines.append("")

    lines.append("lookup punct_to_fill {")
    for g in end_punct_base:
        lines.append(f"  sub {g} by {g}.fill;")
    for g_p, pw in punct_feat_weights.items():
        lines.append(f"  sub {g_p}.w_{sname(pw)} by {g_p}.fill;")
    lines.append("} punct_to_fill;")
    lines.append("")

    if punct_feat_weights:
        lines.append("lookup punct_to_base {")
        for g_p, pw in punct_feat_weights.items():
            lines.append(f"  sub {g_p}.w_{sname(pw)} by {g_p};")
        lines.append("} punct_to_base;")
        lines.append("")

    lines.append("lookup s_to_attn {")
    for s in states:
        if s >= t_focus:
            lines.append(f"  sub @S_{sname(s)} by @NP_ATTN;")
    lines.append("} s_to_attn;")
    lines.append("")

    lines.append("lookup s_to_fill {")
    for s in states:
        if s <= t_filler:
            lines.append(f"  sub @S_{sname(s)} by @NP_FILL;")
    lines.append("} s_to_fill;")
    lines.append("")

    lines.append("lookup sent_to_attn {")
    lines.append("  sub @SENT_BASE by @SENT_ATTN;")
    lines.append("} sent_to_attn;")
    lines.append("")

    lines.append("lookup sent_to_fill {")
    lines.append("  sub @SENT_BASE by @SENT_FILL;")
    lines.append("} sent_to_fill;")
    lines.append("")

    lines.append("lookup to_accent {")
    for src, ng in accent_names.items():
        lines.append(f"  sub {src} by {ng};")
    lines.append("} to_accent;")
    lines.append("")

    # =========================================================================
    # MAIN PIPELINE LOOKUPS (defined in EXACT execution order!)
    # =========================================================================

    # 1. Mask internal decimal / filename periods (e.g. v2.4, stripe_webhook.ts)
    lines.append("lookup mask_internal_dots {")
    lines.append(f"  sub {g_period}' lookup to_dot @WORD;")
    lines.append("} mask_internal_dots;")
    lines.append("")

    # 2. Learned Feature Matcher (compiled automatically from model_weights.json, longest first)
    lines.append("lookup feat_match {")
    sorted_feats = sorted(feat_weights.items(), key=lambda kv: (-len(kv[0]), kv[0]))
    for feat, w in sorted_feats:
        toks = feature_to_tokens(feat, cmap)
        if not toks:
            continue
        marked = " ".join(f"{t}'" for t in toks)
        if feat[0].isalnum():
            lines.append(f"  ignore sub @WORD {marked};")
        if feat[-1].isalnum():
            lines.append(f"  ignore sub {marked} @WORD;")
        if len(toks) == 1:
            lines.append(f"  sub {toks[0]}' lookup to_w_{sname(w)};")
        else:
            head = " ".join(f"{t}'" for t in toks[:-1])
            tail = f"{toks[-1]}' lookup to_w_{sname(w)}"
            lines.append(f"  sub {head} {tail};")
    lines.append("} feat_match;")
    lines.append("")

    # 3. Running Quantized Accumulator (single pass with IgnoreBaseGlyphs!)
    lines.append("lookup accumulate {")
    lines.append("  lookupflag IgnoreBaseGlyphs;")
    # 3a. Non-punct weight after existing state @S_s
    for s in states:
        for w in used_weights:
            ns = max(s_min, min(s_max, s + w))
            lines.append(f"  sub @S_{sname(s)} @W_NP_{sname(w)}' lookup w_to_s_{sname(ns)};")
    # 3b. Punct feature (? or !) after existing state @S_s -> finalizes sentence & resets state!
    for s in states:
        for g_p, pw in punct_feat_weights.items():
            ns = max(s_min, min(s_max, s + pw))
            if ns >= t_focus:
                lines.append(f"  sub @S_{sname(s)} {g_p}.w_{sname(pw)}' lookup punct_to_attn;")
            elif ns <= t_filler:
                lines.append(f"  sub @S_{sname(s)} {g_p}.w_{sname(pw)}' lookup punct_to_fill;")
            else:
                lines.append(f"  sub @S_{sname(s)} {g_p}.w_{sname(pw)}' lookup punct_to_base;")
    # 3c. Plain sentence-end punct after existing state @S_s
    for s in states:
        if s >= t_focus:
            lines.append(f"  sub @S_{sname(s)} @END_PUNCT_BASE' lookup punct_to_attn;")
        elif s <= t_filler:
            lines.append(f"  sub @S_{sname(s)} @END_PUNCT_BASE' lookup punct_to_fill;")
    # 3d. Sentence-initial feature (no @S_* before it)
    for w in used_weights:
        lines.append(f"  sub @W_NP_{sname(w)}' lookup w_to_s_{sname(w)};")
    for g_p, pw in punct_feat_weights.items():
        if pw >= t_focus:
            lines.append(f"  sub {g_p}.w_{sname(pw)}' lookup punct_to_attn;")
        elif pw <= t_filler:
            lines.append(f"  sub {g_p}.w_{sname(pw)}' lookup punct_to_fill;")
        else:
            lines.append(f"  sub {g_p}.w_{sname(pw)}' lookup punct_to_base;")
    lines.append("} accumulate;")
    lines.append("")

    # 4. Finalize unpunctuated sentences at EOF (no trailing . ! ?)
    lines.append("lookup finalize_unpunctuated {")
    lines.append("  lookupflag IgnoreBaseGlyphs;")
    lines.append("  ignore sub @S_ALL' [@S_ALL @END_PUNCT_ANY];")
    lines.append("  sub @S_FOCUS' lookup s_to_attn;")
    lines.append("  sub @S_FILLER' lookup s_to_fill;")
    lines.append("} finalize_unpunctuated;")
    lines.append("")

    # 5. Clean up all temporary state glyphs back to base
    lines.append("lookup cleanup_states {")
    for s in states:
        lines.append(f"  sub @S_{sname(s)} by @NP_BASE;")
    for w in used_weights:
        lines.append(f"  sub @W_NP_{sname(w)} by @NP_BASE;")
    lines.append("} cleanup_states;")
    lines.append("")

    # 6. Single-pass unlimited-length backward propagation via rsub (GSUB Type 8)
    lines.append("lookup back_prop {")
    lines.append("  rsub @SENT_BASE' @ATTN_ALL by @SENT_ATTN;")
    lines.append("  rsub @SENT_BASE' @FILL_ALL by @SENT_FILL;")
    lines.append("} back_prop;")
    lines.append("")

    # 7. Single-pass forward propagation for unpunctuated sentences (only from non-stop glyphs!)
    lines.append("lookup fwd_prop {")
    lines.append("  sub @SENT_ATTN @SENT_BASE' lookup sent_to_attn;")
    lines.append("  sub @SENT_FILL @SENT_BASE' lookup sent_to_fill;")
    lines.append("} fwd_prop;")
    lines.append("")

    # 8. Unmask internal decimal / filename periods
    lines.append("lookup unmask_internal_dots {")
    lines.append(f"  sub period.dot by {g_period};")
    lines.append(f"  sub period.dot.attn by {g_period}.attn;")
    lines.append(f"  sub period.dot.fill by {g_period}.fill;")
    lines.append("} unmask_internal_dots;")
    lines.append("")

    # 9. Softened Colored Anchors (CPAL index 2 inside Focus sentences)
    lines.append("lookup anchors {")
    lines.append(f"  sub {g_qmark}.attn' lookup to_accent;")
    for lab in ANCHOR_LABELS:
        toks = []
        ok = True
        for i, ch in enumerate(lab):
            vs = []
            chars = {ch.upper(), ch.lower()} if i == 0 and ch.isalpha() else {ch}
            for c in chars:
                g = cmap.get(ord(c))
                if g and (g + ".attn") in accent_names:
                    vs.append(g + ".attn")
            if not vs:
                ok = False
            toks.append("[" + " ".join(sorted(vs)) + "]")
        if ok:
            lines.append("  sub " + " ".join(t + "' lookup to_accent" for t in toks) + ";")
    lines.append("} anchors;")
    lines.append("")

    # Feature calt
    lines.append("feature calt {")
    lines.append("  lookup mask_internal_dots;")
    lines.append("  lookup feat_match;")
    lines.append("  lookup accumulate;")
    lines.append("  lookup finalize_unpunctuated;")
    lines.append("  lookup cleanup_states;")
    lines.append("  lookup back_prop;")
    lines.append("  lookup fwd_prop;")
    lines.append("  lookup unmask_internal_dots;")
    lines.append("  lookup anchors;")
    lines.append("} calt;")
    lines.append("")

    return "\n".join(lines)

def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    model = json.loads(MODEL_PATH.read_text(encoding="utf-8"))
    feat_weights: dict[str, int] = model["weights"]
    states = list(range(model["state_min"], model["state_max"] + 1))
    used_weights = sorted(set(feat_weights.values()))

    keep_unicodes = set(range(0x0020, 0x007F))
    keep_unicodes.update(range(0x00A0, 0x0100))
    keep_unicodes.update([
        0x2013, 0x2014, 0x2018, 0x2019, 0x201C, 0x201D,
        0x2022, 0x2026, 0x2190, 0x2192, 0x2713, 0x2717, 0x20AC,
    ])

    print("Instantiating 3 Geist weights (350 Filler, 400 Context, 500 Focus)...")
    f_reg = instantiate_and_subset(400, keep_unicodes)
    f_attn = instantiate_and_subset(500, keep_unicodes)
    f_fill = instantiate_and_subset(350, keep_unicodes)

    saved_gpos = f_reg["GPOS"] if "GPOS" in f_reg else None
    if "GSUB" in f_reg:
        del f_reg["GSUB"]
    if "GDEF" in f_reg:
        del f_reg["GDEF"]

    cmap = f_reg.getBestCmap()
    active_glyphs = []
    seen = set()
    for ch in ACTIVE_CHARS:
        cp = ord(ch)
        if cp in cmap:
            g = cmap[cp]
            if g not in seen:
                seen.add(g)
                active_glyphs.append(g)

    glyph_order = list(f_reg.getGlyphOrder())
    glyf = f_reg["glyf"]
    hmtx = f_reg["hmtx"]

    # 1. Visual tier glyphs (.attn, .fill, .attn.accent)
    colr_layers = {}
    for g in active_glyphs:
        for suffix, src_font, color_idx in [(".attn", f_attn, 0), (".fill", f_fill, 1)]:
            new_name = f"{g}{suffix}"
            glyph_order.append(new_name)
            new_glyph = copy_decomposed_glyph(src_font, g)
            glyf[new_name] = new_glyph
            hmtx[new_name] = src_font["hmtx"][g]
            if new_glyph.numberOfContours != 0:
                colr_layers[new_name] = [(new_name, color_idx)]

    accent_names = {}
    for g in active_glyphs:
        src = f"{g}.attn"
        ng = f"{src}.accent"
        glyph_order.append(ng)
        glyf[ng] = copy.deepcopy(glyf[src])
        hmtx[ng] = hmtx[src]
        accent_names[src] = ng
        if glyf[ng].numberOfContours != 0:
            colr_layers[ng] = [(ng, 2)]

    # 2. Internal dot helper glyphs (empty; always unmasked before final output)
    g_period = cmap[ord(".")]
    for nm in ("period.dot", "period.dot.attn", "period.dot.fill"):
        glyph_order.append(nm)
        glyf[nm] = Glyph()
        hmtx[nm] = hmtx[g_period]

    # 3. Minimal set of temporary weight/state glyphs (ONLY chars that end a learned feature!)
    end_punct_chars = {".", "!", "?"}
    np_end_glyphs = []
    punct_feat_weights = {}
    for feat, w in feat_weights.items():
        last_ch = feat[-1]
        if last_ch in end_punct_chars and len(feat) == 1:
            punct_feat_weights[cmap[ord(last_ch)]] = w
        else:
            g = cmap[ord(last_ch)]
            if g not in np_end_glyphs:
                np_end_glyphs.append(g)
            # If 1-char alpha feature, uppercase could also be last char
            if len(feat) == 1 and last_ch.isalpha():
                gu = cmap[ord(last_ch.upper())]
                if gu not in np_end_glyphs:
                    np_end_glyphs.append(gu)
    np_end_glyphs.sort()

    # Create empty temporary glyphs for weight & state tags (never visible after cleanup_states!)
    for g in np_end_glyphs:
        for w in used_weights:
            nm = f"{g}.w_{sname(w)}"
            glyph_order.append(nm)
            glyf[nm] = Glyph()
            hmtx[nm] = hmtx[g]
        for s in states:
            nm = f"{g}.s_{sname(s)}"
            glyph_order.append(nm)
            glyf[nm] = Glyph()
            hmtx[nm] = hmtx[g]

    for g_p, pw in punct_feat_weights.items():
        nm = f"{g_p}.w_{sname(pw)}"
        glyph_order.append(nm)
        glyf[nm] = Glyph()
        hmtx[nm] = hmtx[g_p]

    f_reg.setGlyphOrder(glyph_order)

    # All 7 approved CPAL palettes
    palettes = [
        [hex_to_rgba("#1A1614"), hex_to_rgba("#A8A29E"), hex_to_rgba("#8C5A3C")],  # 0: Muted Clay
        [hex_to_rgba("#121B28"), hex_to_rgba("#A0A8B0"), hex_to_rgba("#3D5F7D")],  # 1: Dusty Slate
        [hex_to_rgba("#141C19"), hex_to_rgba("#A1A8A5"), hex_to_rgba("#3E6355")],  # 2: Quiet Sage
        [hex_to_rgba("#09090B"), hex_to_rgba("#A8A8B2"), hex_to_rgba("#09090B")],  # 3: Pure Ink
        [hex_to_rgba("#1A1614"), hex_to_rgba("#D4D4DC"), hex_to_rgba("#8C5A3C")],  # 4: Whisper
        [hex_to_rgba("#F4F4F5"), hex_to_rgba("#484852"), hex_to_rgba("#C89572")],  # 5: Dark Clay
        [hex_to_rgba("#F4F4F5"), hex_to_rgba("#484852"), hex_to_rgba("#7FA3C2")],  # 6: Dark Slate
    ]
    f_reg["CPAL"] = buildCPAL(palettes)
    f_reg["COLR"] = buildCOLR(colr_layers, version=0)

    fea_code = build_ml_fea(cmap, active_glyphs, glyph_order, accent_names, model, np_end_glyphs, punct_feat_weights)
    OUT_FEA.write_text(fea_code, encoding="utf-8")
    print(f"Compiling GSUB+GDEF features ({len(fea_code):,} chars, {len(np_end_glyphs)} tag chars)...")
    addOpenTypeFeaturesFromString(f_reg, fea_code)

    # Restore Geist GPOS kerning and propagate across .attn, .fill, .attn.accent
    if saved_gpos is not None:
        f_reg["GPOS"] = saved_gpos
    propagate_kerning(f_reg, active_glyphs)
    set_name_records(f_reg)

    f_reg.flavor = None
    f_reg.save(str(OUT_TTF))
    ttf_size = OUT_TTF.stat().st_size

    f_reg.flavor = "woff2"
    f_reg.save(str(OUT_WOFF2))
    woff2_size = OUT_WOFF2.stat().st_size

    gsub_lookups = len(f_reg["GSUB"].table.LookupList.Lookup)
    print("SUCCESS!")
    print(f"  Learned features: {len(feat_weights)}")
    print(f"  Total glyphs:     {len(f_reg.getGlyphOrder())}")
    print(f"  COLR glyphs:      {len(colr_layers)}")
    print(f"  CPAL palettes:    {len(palettes)}")
    print(f"  GSUB lookups:     {gsub_lookups}")
    print(f"  TTF size:         {ttf_size:,} bytes ({ttf_size/1024:.1f} KB)")
    print(f"  WOFF2 size:       {woff2_size:,} bytes ({woff2_size/1024:.1f} KB)")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compile model_weights.json into Signal Sans on top of the Geist variable font.")
    parser.add_argument(
        "--geist",
        type=Path,
        default=BASE_FONT_PATH,
        help="Path to Geist-VariableFont_wght.ttf (default: $GEIST_FONT_PATH or sources/Geist-VariableFont_wght.ttf)",
    )
    args = parser.parse_args()
    if not args.geist.is_file():
        parser.error(f"Geist variable font not found at {args.geist}; pass --geist or set GEIST_FONT_PATH")
    BASE_FONT_PATH = args.geist
    main()
