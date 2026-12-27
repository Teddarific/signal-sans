#!/usr/bin/env python3
"""
Signal Sans — Optical Reading-Focus Lens for AI Output (Pure OpenType, Zero JS)
Compiles official Geist (350 Filler / 400 Context / 500 Focus) into a single
COLR v0 + CPAL + GSUB (calt) OpenType font (.ttf + .woff2) with a serene 3-step
monochrome tonal ink scale and smooth whole-sentence focus propagation:
  1. Focus (.attn):   Geist 500 Medium + crisp 100% ink (whole sentence)
  2. Context (base):  Geist 400 Regular + calm charcoal (currentColor)
  3. Filler (.fill):  Geist 350 Light + softly feathered gray (whole fluff sentences & leading clauses)
"""

import argparse
import copy
import os
from pathlib import Path
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools.subset import Subsetter, Options
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.colorLib.builder import buildCOLR, buildCPAL
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString

ROOT = Path(__file__).resolve().parent
DEFAULT_BASE_FONT_PATH = ROOT / "sources" / "Geist-VariableFont_wght.ttf"
BASE_FONT_PATH = Path(os.environ.get("GEIST_FONT_PATH", DEFAULT_BASE_FONT_PATH))
# fonts/SignalSans.* is compiled from the trained classifier by
# classifier/build_ml_font.py. This hand-coded build is the baseline
# that classifier/verify_ml_font.py benchmarks it against.
OUT_DIR = ROOT / "baseline"
OUT_TTF = OUT_DIR / "SignalSans-handcoded.ttf"
OUT_WOFF2 = OUT_DIR / "SignalSans-handcoded.woff2"
OUT_FEA = OUT_DIR / "SignalSans-handcoded.fea"

ACTIVE_CHARS = (
    [chr(c) for c in range(0x20, 0x7F)]
    + ["\u2018", "\u2019", "\u201C", "\u201D", "\u2013", "\u2014", "\u2026"]
)

def hex_to_rgba(hex_str: str, alpha: float = 1.0):
    h = hex_str.lstrip("#")
    return (
        int(h[0:2], 16) / 255.0,
        int(h[2:4], 16) / 255.0,
        int(h[4:6], 16) / 255.0,
        alpha,
    )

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
        1: "Signal Sans",
        2: "Regular",
        3: "2.000;SIGN;SignalSans-Regular",
        4: "Signal Sans",
        5: "Version 2.000",
        6: "SignalSans-Regular",
        8: "Portfolio Poseidon",
        9: "Built on Geist (SIL OFL 1.1)",
        10: "Pure-OpenType optical reading-focus font for AI output with zero JavaScript.",
        16: "Signal Sans",
        17: "Regular",
    }
    name_table.names = [n for n in name_table.names if n.nameID not in records]
    for name_id, value in records.items():
        name_table.setName(value, name_id, 3, 1, 0x0409)
        name_table.setName(value, name_id, 1, 0, 0)

def phrase_to_tokens(phrase: str, cmap: dict[int, str], case_insensitive_first: bool = True) -> list[str] | None:
    tokens = []
    for idx, ch in enumerate(phrase):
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
        if idx == 0 and case_insensitive_first and ch.isalpha():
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

def phrase_to_any_tier_tokens(phrase: str, cmap: dict[int, str], case_insensitive_first: bool = True) -> list[str] | None:
    """Match a phrase whether its characters are currently base or .fill (so Focus always wins)."""
    tokens = []
    for idx, ch in enumerate(phrase):
        variants = []
        if ch == "'":
            for c in ("'", "\u2019"):
                g = cmap.get(ord(c))
                if g:
                    variants.extend([g, f"{g}.fill"])
        elif idx == 0 and case_insensitive_first and ch.isalpha():
            for c in (ch.upper(), ch.lower()):
                g = cmap.get(ord(c))
                if g and g not in variants:
                    variants.extend([g, f"{g}.fill"])
        else:
            g = cmap.get(ord(ch))
            if g:
                variants.extend([g, f"{g}.fill"])
        if not variants:
            return None
        tokens.append("[" + " ".join(dict.fromkeys(variants)) + "]")
    return tokens

def make_sub_rule(tokens: list[str], lookup_name: str, word_left: bool = True, word_right: bool = True) -> list[str]:
    lines = []
    marked = " ".join(f"{t}'" for t in tokens)
    if word_left:
        lines.append(f"  ignore sub @WORD {marked};")
    if word_right:
        lines.append(f"  ignore sub {marked} @WORD;")
    applied = " ".join(f"{t}' lookup {lookup_name}" for t in tokens)
    lines.append(f"  sub {applied};")
    return lines

def propagate_kerning(font: TTFont, active_glyphs: list[str]):
    """Copy Geist's kerning from base glyphs onto .attn and .fill variants (incl. cross-tier pairs)."""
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

def build_fea(cmap: dict[int, str], active_glyphs: list[str]) -> str:
    base_all = active_glyphs
    attn_all = [f"{g}.attn" for g in active_glyphs]
    fill_all = [f"{g}.fill" for g in active_glyphs]

    word_chars = (
        [chr(c) for c in range(ord("A"), ord("Z") + 1)]
        + [chr(c) for c in range(ord("a"), ord("z") + 1)]
        + [chr(c) for c in range(ord("0"), ord("9") + 1)]
        + ["_"]
    )
    word_base = [cmap[ord(c)] for c in word_chars if ord(c) in cmap]
    word_attn = [f"{g}.attn" for g in word_base]
    word_all = word_base + word_attn + [f"{g}.fill" for g in word_base]

    # Characters that propagate within a sentence (stop at . ! ?)
    stop_chars = {".", "!", "?"}
    sent_base = [cmap[ord(c)] for c in ACTIVE_CHARS if ord(c) in cmap and c not in stop_chars]
    sent_any = sent_base + [f"{g}.fill" for g in sent_base]

    g_period = cmap[ord(".")]
    g_exclam = cmap[ord("!")]
    g_qmark = cmap[ord("?")]

    lines = [
        "languagesystem DFLT dflt;",
        "languagesystem latn dflt;",
        "",
        f"@BASE_ALL = [{' '.join(base_all)}];",
        f"@ATTN_ALL = [{' '.join(attn_all)}];",
        f"@FILL_ALL = [{' '.join(fill_all)}];",
        f"@WORD = [{' '.join(word_all)}];",
        f"@WORD_ATTN = [{' '.join(word_attn)}];",
        f"@SENT_BASE = [{' '.join(sent_base)}];",
        f"@SENT_ANY = [{' '.join(sent_any)}];",
        "",
        "lookup to_attn {",
        "  sub @BASE_ALL by @ATTN_ALL;",
        "  sub @FILL_ALL by @ATTN_ALL;",
        "} to_attn;",
        "",
        "lookup to_fill {",
        "  sub @BASE_ALL by @FILL_ALL;",
        "} to_fill;",
        "",
    ]

    # ---- PASS 1: WHOLE-SENTENCE AI FILLER ----
    filler_sentences = [
        "Great question", "Good question", "Excellent question", "Fantastic question", "Awesome question",
        "That's a great", "That is a great", "What a great", "You raise a great", "You make a great",
        "You're absolutely right", "You are absolutely right", "That makes total sense",
        "Certainly!", "Certainly,", "Of course!", "Of course,", "Sure thing", "Absolutely!", "Absolutely,",
        "Happy to help", "Glad to help", "I'd be happy to", "I would be happy to",
        "I'm happy to", "I am happy to", "I'd love to", "I would love to",
        "Thanks for asking", "Thank you for asking", "Thanks for reaching out", "Thank you for reaching out",
        "Thanks for sharing", "As an AI", "As a language model",
        "I hope this helps", "Hope this helps", "I hope that helps", "Hope that helps",
        "Please let me know if", "Just let me know if", "Let me know if",
        "Feel free to", "Don't hesitate to", "Do not hesitate to",
        "If you have any", "If you need any", "Happy to dive", "Happy to adjust", "Happy to refine", "Reach out if",
    ]
    lines.append("lookup filler_sentence_openers {")
    for ph in sorted(filler_sentences, key=len, reverse=True):
        toks = phrase_to_tokens(ph, cmap, case_insensitive_first=True)
        if toks:
            lines.extend(make_sub_rule(toks, "to_fill", True, ph[-1].isalnum()))
    lines.append("} filler_sentence_openers;")
    lines.append("")

    # Forward-propagate filler across sentence (crossing internal decimal/filename dots like v2.4)
    lines.append("lookup filler_propagate {")
    lines.append("  sub @FILL_ALL @SENT_BASE' lookup to_fill;")
    lines.append(f"  sub @FILL_ALL {g_period}' lookup to_fill @WORD;")
    lines.append("} filler_propagate;")
    lines.append("")

    lines.append("lookup filler_end_punct {")
    lines.append(f"  sub @FILL_ALL [{g_period} {g_exclam}]' lookup to_fill;")
    lines.append("} filler_end_punct;")
    lines.append("")

    # ---- PASS 2: LEADING THROAT-CLEARING CLAUSES ONLY (NO mid-sentence word plucking!) ----
    filler_leading_clauses = [
        "It's worth noting that", "It is worth noting that",
        "It's important to note that", "It is important to note that",
        "Keep in mind that", "Please note that", "Bear in mind that",
        "Here's a quick overview", "Here's a brief overview",
        "Here's a summary", "Here is a summary",
        "Here's an overview", "Here is an overview",
        "Here's a breakdown", "Here is a breakdown",
        "In summary,", "To summarize,", "In conclusion,", "Overall,", "All in all,",
        "That being said,", "Having said that,", "With that in mind,", "At the end of the day,",
        "I just wanted to", "Just wanted to",
    ]
    lines.append("lookup filler_leading_clauses {")
    for ph in sorted(filler_leading_clauses, key=len, reverse=True):
        toks = phrase_to_tokens(ph, cmap, case_insensitive_first=True)
        if toks:
            lines.extend(make_sub_rule(toks, "to_fill", True, ph[-1].isalnum()))
    lines.append("} filler_leading_clauses;")
    lines.append("")

    # ---- PASS 3: FOCUS / NEEDS ATTENTION SEEDS ----
    attn_triggers = [
        # Explicit markers & prefixes
        "Action required:", "Action required", "ACTION REQUIRED",
        "Warning:", "BLOCKED:", "Important:", "Note:", "CAUTION:", "TODO:", "FIXME:",
        # Multi-word phrases
        "needs your approval", "needs your sign-off", "needs your", "need your",
        "your approval", "your sign-off", "sign-off", "please review", "review needed",
        "waiting on you", "waiting for your", "decision needed", "heads up",
        "before you", "do not merge", "do not deploy", "don't merge", "don't deploy",
        "by EOD", "by Friday", "by Monday", "by tomorrow",
        "breaking changes", "breaking change", "high risk",
        "tests failed", "test failed", "build failed", "timeout error",
        # Question openers
        "Should I", "Should we", "Would you like", "Would you prefer",
        "Do you want", "Do you prefer", "Can you confirm", "Can you approve",
        "Can you review", "Could you confirm", "Could you review", "Want me to", "Shall I",
        # Single high-signal keywords (no bare "don't" so "Don't hesitate to..." stays Filler!)
        "blocked", "blocker", "blockers", "error", "errors",
        "failed", "failing", "failure", "broken", "crash", "crashed",
        "critical", "urgent", "outage", "regression", "timeout",
        "denied", "rejected", "missing", "conflict", "conflicts",
        "vulnerable", "security", "warning", "warnings", "caution",
        "risk", "risks", "caveat", "caveats", "deadline", "overdue",
        "expires", "expiring", "approve", "approval", "confirm", "proceed", "ASAP",
    ]
    lines.append("lookup attn_seeds {")
    lines.append(f"  sub [{g_qmark} {g_qmark}.fill]' lookup to_attn;")
    for ph in sorted(attn_triggers, key=len, reverse=True):
        ci = not ph.isupper()
        toks = phrase_to_any_tier_tokens(ph, cmap, case_insensitive_first=ci)
        if toks:
            lines.extend(make_sub_rule(toks, "to_attn", True, ph[-1].isalnum()))
    lines.append("} attn_seeds;")
    lines.append("")

    # ---- PASS 4: WHOLE-SENTENCE FOCUS PROPAGATION (FORWARD + BACKWARD) ----
    # Forward propagation in 1 O(N) left-to-right pass (crosses internal dots like v2.4 / file.ts)
    lines.append("lookup attn_fwd {")
    lines.append("  sub @ATTN_ALL @SENT_ANY' lookup to_attn;")
    lines.append(f"  sub @ATTN_ALL [{g_period} {g_period}.fill]' lookup to_attn @WORD;")
    lines.append("} attn_fwd;")
    lines.append("")

    # 4-char stride backward propagation: 22 lookups cover 88 chars backward while staying well under Chromium HarfBuzz max_ops
    BACK_STEPS = 22
    for i in range(1, BACK_STEPS + 1):
        lines.append(f"lookup attn_back_{i:02d} {{")
        lines.append("  sub @SENT_ANY' lookup to_attn @SENT_ANY' lookup to_attn @SENT_ANY' lookup to_attn @SENT_ANY' lookup to_attn @ATTN_ALL;")
        lines.append("  sub @SENT_ANY' lookup to_attn @SENT_ANY' lookup to_attn @SENT_ANY' lookup to_attn @ATTN_ALL;")
        lines.append("  sub @SENT_ANY' lookup to_attn @SENT_ANY' lookup to_attn @ATTN_ALL;")
        lines.append("  sub @SENT_ANY' lookup to_attn @ATTN_ALL;")
        lines.append(f"  sub [{g_period} {g_period}.fill]' lookup to_attn @WORD_ATTN;")
        lines.append(f"}} attn_back_{i:02d};")
    lines.append("")

    # Absorb sentence-ending . or ! into the Focus sentence AFTER propagation stops
    lines.append("lookup attn_end_punct {")
    lines.append(f"  sub @ATTN_ALL [{g_period} {g_period}.fill {g_exclam} {g_exclam}.fill]' lookup to_attn;")
    lines.append("} attn_end_punct;")
    lines.append("")

    # ---- FEATURE CALT ----
    lines.append("feature calt {")
    lines.append("  lookup filler_sentence_openers;")
    lines.append("  lookup filler_propagate;")
    lines.append("  lookup filler_end_punct;")
    lines.append("  lookup filler_leading_clauses;")
    lines.append("  lookup attn_seeds;")
    lines.append("  lookup attn_fwd;")
    for i in range(1, BACK_STEPS + 1):
        lines.append(f"  lookup attn_back_{i:02d};")
    lines.append("  lookup attn_end_punct;")
    lines.append("} calt;")
    lines.append("")

    return "\n".join(lines)


ANCHOR_LABELS = [
    "Warning:", "Action required:", "BLOCKED:", "Blocked:", "Important:",
    "Note:", "CAUTION:", "TODO:", "FIXME:",
]

def add_anchor_lookups(fea: str, cmap: dict, accent_names: dict) -> str:
    """Tint only the signal anchors inside an otherwise near-black Focus sentence."""
    lines = ["lookup to_accent {"]
    for src, ng in accent_names.items():
        lines.append(f"  sub {src} by {ng};")
    lines.append("} to_accent;")
    lines.append("")
    lines.append("lookup anchors {")
    q = cmap[ord("?")] + ".attn"
    lines.append(f"  sub {q}' lookup to_accent;")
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
            toks.append("[" + " ".join(vs) + "]")
        if ok:
            lines.append("  sub " + " ".join(t + "' lookup to_accent" for t in toks) + ";")
    lines.append("} anchors;")
    lines.append("")
    idx = fea.index("feature calt {")
    fea = fea[:idx] + "\n".join(lines) + "\n" + fea[idx:]
    end = fea.rindex("} calt;")
    return fea[:end] + "  lookup anchors;\n" + fea[end:]


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)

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
    saved_gdef = f_reg["GDEF"] if "GDEF" in f_reg else None

    if "GSUB" in f_reg:
        del f_reg["GSUB"]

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

    colr_layers = {}
    for g in active_glyphs:
        for suffix, src_font, color_idx in [
            (".attn", f_attn, 0),
            (".fill", f_fill, 1),
        ]:
            new_name = f"{g}{suffix}"
            glyph_order.append(new_name)
            new_glyph = copy_decomposed_glyph(src_font, g)
            glyf[new_name] = new_glyph
            hmtx[new_name] = src_font["hmtx"][g]
            if new_glyph.numberOfContours != 0:
                colr_layers[new_name] = [(new_name, color_idx)]

    # Colored anchors: copies of the Focus glyphs, painted with CPAL index 2.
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

    f_reg.setGlyphOrder(glyph_order)

    # 4 refined CPAL palettes: [0 = Focus (500), 1 = Filler (350)]
    # Context (400) uses native currentColor (#52525B light / #94949E dark)
    # CPAL entries: [0 = Focus (500), 1 = Filler (350)]. Context (400) is currentColor,
    # set by the page CSS so it harmonizes with each palette's temperature.
    # CPAL entries: [0 = Focus (500), 1 = Filler (350), 2 = Anchor]
    # Context (400) is currentColor, set by the page CSS.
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

    fea_code = build_fea(cmap, active_glyphs)
    fea_code = add_anchor_lookups(fea_code, cmap, accent_names)
    OUT_FEA.write_text(fea_code, encoding="utf-8")
    print(f"Compiling GSUB features ({len(fea_code):,} chars)...")
    addOpenTypeFeaturesFromString(f_reg, fea_code)

    # Restore Geist GPOS kerning & GDEF and propagate kerning to .attn and .fill
    if saved_gpos is not None:
        f_reg["GPOS"] = saved_gpos
    if saved_gdef is not None:
        f_reg["GDEF"] = saved_gdef
        cd = f_reg["GDEF"].table.GlyphClassDef
        if cd:
            order_set = set(glyph_order)
            for g in list(cd.classDefs):
                for suffix in (".attn", ".fill", ".attn.accent"):
                    if f"{g}{suffix}" in order_set:
                        cd.classDefs[f"{g}{suffix}"] = cd.classDefs[g]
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
    print(f"  Glyphs:        {len(f_reg.getGlyphOrder())}")
    print(f"  COLR glyphs:   {len(colr_layers)}")
    print(f"  CPAL palettes: {len(palettes)}")
    print(f"  GSUB lookups:  {gsub_lookups}")
    print(f"  TTF size:      {ttf_size:,} bytes ({ttf_size/1024:.1f} KB)")
    print(f"  WOFF2 size:    {woff2_size:,} bytes ({woff2_size/1024:.1f} KB)")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compile the hand-coded Signal Sans baseline from the Geist variable font.")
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
