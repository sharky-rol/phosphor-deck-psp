#!/usr/bin/env python3
"""Generate assets/icon0.png — the PBP / XMB icon (115x64, deterministic).

Original procedural art, NO Nullsoft assets: a Winamp-family near-black panel
with the same GREEN waveform-bar monogram as the reskinned title theme in
src/ui.c (four bars of different heights rising from a baseline), scaled up 4x.

Usage: python tools/gen_icon.py [out.png]
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

W, H = 115, 64
PANEL_TOP = (0x10, 0x14, 0x0F)   # COL_PANEL_TOP
PANEL_BOT = (0x06, 0x08, 0x06)   # COL_PANEL_BOT
BEVEL_HI = (0x3A, 0x4A, 0x38)    # COL_BEVEL_HI
BEVEL_LO = (0x02, 0x04, 0x02)    # COL_BEVEL_LO
INSET = (0x00, 0x00, 0x00)       # COL_SPEC_BG (pure black)
ACCENT = (0x3C, 0xDC, 0x3C)      # COL_TEXT (primary green waveform)
BARS = (3, 6, 10, 5)             # src/ui.c logo_draw(), 12x12 monogram


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else \
        Path(__file__).resolve().parent.parent / 'assets' / 'icon0.png'
    out.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new('RGB', (W, H))
    d = ImageDraw.Draw(img)

    # vertical gradient, integer lerp (the same shape gu2d_grad_v draws)
    for y in range(H):
        t = y * 255 // (H - 1)
        c = tuple(a + (b - a) * t // 255 for a, b in zip(PANEL_TOP, PANEL_BOT))
        d.line([(0, y), (W - 1, y)], fill=c)
    d.line([(0, 0), (W - 1, 0)], fill=BEVEL_HI)
    d.line([(0, 0), (0, H - 1)], fill=BEVEL_HI)
    d.line([(0, H - 1), (W - 1, H - 1)], fill=BEVEL_LO)
    d.line([(W - 1, 0), (W - 1, H - 1)], fill=BEVEL_LO)

    # logo plate + 4x-scaled monogram, centred
    scale = 4
    lw, lh = 12 * scale, 12 * scale
    x0 = (W - lw) // 2
    y0 = (H - lh) // 2
    d.rectangle([x0, y0, x0 + lw - 1, y0 + lh - 1], fill=INSET)
    d.rectangle([x0, y0 + lh - scale, x0 + lw - 1, y0 + lh - 1], fill=ACCENT)
    for i, bh in enumerate(BARS):
        bx = x0 + (1 + i * 3) * scale
        by = y0 + (11 - bh) * scale
        d.rectangle([bx, by, bx + 2 * scale - 1, y0 + lh - 1], fill=ACCENT)

    img.save(out, 'PNG')
    print('icon:', out, img.size, out.stat().st_size, 'bytes')


if __name__ == '__main__':
    main()
