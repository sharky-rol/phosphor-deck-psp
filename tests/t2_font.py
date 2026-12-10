# tests/t2_font.py — Task 2 on-device font ink assert.
# Usage: python tests/t2_font.py shots/t2_font.png
#
# Counts non-background pixels in the top 85 px text band. A blank or broken
# font renders zero ink, so any real ASCII strip clears the threshold; the
# Task 2 smoke puts all ASCII faces, sample lines and transport glyphs there.
# Background = WINAMP_BG (winamp.h), the color main.c passes to gu2d_clear().
import sys
from PIL import Image

BG = (0x05, 0x07, 0x05)  # WINAMP_BG
BAND_H = 85   # includes the metadata row below the taller spectrum

img = Image.open(sys.argv[1]).convert("RGB")
band = img.crop((0, 0, 480, BAND_H))
raw = band.tobytes()
bg = bytes(BG)
ink = sum(1 for i in range(0, len(raw), 3) if raw[i:i + 3] != bg)
assert ink > 2000, ("font not rendering", ink)
# Stronger Task-8 gate: glyph pixels are exact COL_TEXT/COL_TEXT_DIM rects (body
# text) and COL_TITLE_TEXT (title bars). None of those colors occurs in the panel
# gradients or bevels, so counting them proves the bitmap font itself is drawn
# (title bars: PHOSPHOR DECK / v1.0 / PLAYLIST / N tracks; body: the clock/title row).
text = (0x3C, 0xDC, 0x3C)      # COL_TEXT (primary green)
dim = (0x1E, 0x8C, 0x1E)       # COL_TEXT_DIM (dim green)
title = (0xF5, 0xF5, 0xFA)     # COL_TITLE_TEXT (white title-bar type)
n_text = sum(1 for i in range(0, len(raw), 3) if raw[i:i + 3] == bytes(text))
n_dim = sum(1 for i in range(0, len(raw), 3) if raw[i:i + 3] == bytes(dim))
n_title = sum(1 for i in range(0, len(raw), 3) if raw[i:i + 3] == bytes(title))
assert n_text > 100, ("COL_TEXT glyph ink missing", n_text)
assert n_dim > 20, ("COL_TEXT_DIM glyph ink missing", n_dim)
assert n_title > 60, ("white title-bar glyph ink missing", n_title)
print("T2 font OK, ink =", ink, "text px =", n_text, "dim px =", n_dim,
      "title px =", n_title)
