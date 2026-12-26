#!/usr/bin/env python3
from pathlib import Path

import uharfbuzz as hb
from fontTools.ttLib import TTFont

ttf_path = Path(__file__).resolve().parent / "fonts" / "SignalSans.ttf"
tt = TTFont(ttf_path)
glyph_order = tt.getGlyphOrder()

with open(ttf_path, "rb") as f:
    blob = hb.Blob(f.read())
face = hb.Face(blob)
font = hb.Font(face)

samples = [
    "Great question! I'd be happy to help you evaluate the database migration plan.",
    "It's worth noting that moving our session store to Postgres dropped p95 latency by 42% (180ms down to 104ms) and saves roughly $12k/yr in Redis spend. Overall, the rollout is essentially straightforward and leverages `pg_pool` cleanly across all 8 workers.",
    "Warning: there is a breaking change in v2.4 — legacy tokens expire immediately and 3 staging tests failed with a timeout error. Action required: this needs your approval before you deploy to prod by Friday.",
    "Should I proceed with the rollback on staging, or wait for your sign-off?",
    "Hope this helps! Let me know if you have any questions or would like me to dive deeper.",
    "I hope this helps! Don't hesitate to let me know if you have any questions.",
    "Check terror vs brisk vs notebook. The staging build failed on `stripe_webhook.ts`. Next step is fine.",
]

def classify(gname):
    if gname.endswith(".accent"): return "^"
    if gname.endswith(".attn"): return "A"
    if gname.endswith(".fill"): return "F"
    return "."

for s in samples:
    buf = hb.Buffer()
    buf.add_str(s)
    buf.guess_segment_properties()
    hb.shape(font, buf, {"calt": True})
    tags = "".join(classify(glyph_order[info.codepoint]) for info in buf.glyph_infos)
    print("TEXT:", s)
    print("TIER:", tags)
    print()
