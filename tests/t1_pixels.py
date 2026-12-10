# tests/t1_pixels.py — Task 1 GU foundation regression, retargeted by Task 8.
#
# The original T1 smoke scene (test plate at 40,40 / blue gradient at 300,40)
# was replaced by the real Winamp UI in Task 3, so those exact pixels cannot
# come back. The foundation they proved — clear color, batched solid rects and
# the integer vertical-gradient fill — is still exercised by every frame; this
# file asserts it against a no-music boot shot of the shipped UI.
#
# Usage: python tests/t1_pixels.py shots/t8_ui_nomusic.png
#   (tools/qa/run_all.py boots once, saves that shot, then runs T1/T2/T3 on it)
#
# The live probe half of T1 (magic 57514150, frame counter advancing) is
# asserted by every tools/qa/lib.py Session.launch() + wait_running(), and
# printed by run_all.py's boot step.
import sys
from PIL import Image

BG = (0x05, 0x07, 0x05)          # WINAMP_BG / COL_BG
BEVEL_HI = (0x6E, 0x6C, 0x8A)    # COL_BEVEL_HI
SPEC_BG = (0x00, 0x00, 0x00)     # COL_SPEC_BG (pure black field)

img = Image.open(sys.argv[1]).convert('RGB')


def px(x, y):
    return img.getpixel((x, y))


def lum(p):
    return p[0] + p[1] + p[2]


# clear color survives in the 2 px gap above the panels (clear runs first)
assert px(5, 0) == BG, ('screen clear color wrong at top edge', px(5, 0))
assert px(475, 0) == BG, ('screen clear color wrong at top-right', px(475, 0))

# batched solid rects: the in-main-window spectrum band is a plain COL_SPEC_BG
# quad (the no-music boot has all bars at 0, so its interior is pure bg)
BAND_Y0, BAND_Y1 = 33, 74            # MAIN_BAND_Y .. +MAIN_BAND_H-1
assert px(120, BAND_Y0 + 9) == SPEC_BG, ('spectrum band inset rect wrong', px(120, BAND_Y0 + 9))
assert px(10, BAND_Y0 + 9) == SPEC_BG, ('spectrum band inset rect wrong at left', px(10, BAND_Y0 + 9))

# vertical gradient: the main window's empty strip above the band gets brighter
# toward the top (COL_PANEL_TOP -> COL_PANEL_BOT, integer lerp). A missing or
# reversed gradient fill fails here.
assert lum(px(120, 31)) > lum(px(120, 124)), \
    ('panel gradient not top-bright', px(120, 31), px(120, 124))

# 1 px bevel: the main window's top edge is the highlight color
assert px(120, 2) == BEVEL_HI, ('top bevel wrong', px(120, 2))

# the frame is a real UI, not an uninitialised/black canvas: the white title-bar
# type is the brightest ink in each header (the slate chrome alone is dim).
def box_max(x0, y0, x1, y1):
    return max(lum(px(x, y)) for y in range(y0, y1) for x in range(x0, x1))


assert box_max(6, 5, 80, 13) > 200, 'main title-bar text missing (screen looks black)'
assert box_max(246, 5, 330, 13) > 200, 'playlist title-bar text missing (screen looks black)'

print('T1 pixels OK (clear + solid rect + gradient + bevel on the shipped UI)')
