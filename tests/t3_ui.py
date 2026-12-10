#!/usr/bin/env python3
# tests/t3_ui.py — Task 3 layout assert (retargeted by Task 10's restructure).
# Usage: python tests/t3_ui.py shots/t3_ui.png
#
# Asserts the panel split (main over EQ on the left, reaching the screen bottom,
# playlist full height on the right), the panel bevels/gradients, every inset
# control groove, the seam between the two columns, the in-main-window spectrum
# band position, and (font gate) that the bitmap font still renders.
#
# Task 10 changes reflected here:
#   * main window is 240x150 (2..151); EQ is 240x117 (153..269) — the old
#     240x34 bottom spectrum strip at y=235 is gone and the left column now
#     ends on the same row as the playlist (269).
#   * row 2 is the big elapsed clock + scrolling title (18..30); the analyser
#     band sits directly under it (33..74), INSIDE the main window.
#   * the title bar carries text only: the orange monogram is gone.
#
# Palette values mirror src/winamp.h (COL_*), authored 0xAARRGGBB.
# Gradient rows are recomputed with the same integer lerp gu2d_grad_v() uses.
import sys
from PIL import Image

BG          = (0x05, 0x07, 0x05)  # COL_BG / WINAMP_BG
PANEL_TOP   = 0x5F5E7E            # COL_PANEL_TOP (blue-purple slate)
PANEL_BOT   = 0x2A273A            # COL_PANEL_BOT (dark navy)
BEVEL_HI    = (0x6E, 0x6C, 0x8A)  # COL_BEVEL_HI (lighter slate)
BEVEL_LO    = (0x1A, 0x18, 0x26)  # COL_BEVEL_LO (dark navy-black)
BEVEL_LITE  = (0xFF, 0xFF, 0xFF)  # COL_BEVEL_LITE (build 15 raised-button highlight)
INSET_EDGE  = (0x3A, 0x38, 0x50)  # COL_INSET_EDGE (inset bottom/right light edge)
INSET       = (0x00, 0x00, 0x00)  # COL_INSET (pure black field)
TEXT        = (0x3C, 0xDC, 0x3C)  # COL_TEXT (primary green)
DIM         = (0x1E, 0x8C, 0x1E)  # COL_TEXT_DIM (dim green)
TITLE_TEXT  = (0xF5, 0xF5, 0xFA)  # COL_TITLE_TEXT (white title-bar type)
THUMB       = (0x97, 0x8F, 0x7A)  # COL_EQ_THUMB (warm-gray EQ thumb body)
THUMB_HI    = (0xC4, 0xBC, 0xA8)  # COL_EQ_THUMB_HI
# Build 14: every EQ fader track is ONE solid colour, full height, re-hued from
# the thumb position along the spectrum ramp (green -12 dB, yellow 0 dB, red
# +12 dB) in EQ_RAIL_STEPS = 13 discrete steps.
RAIL_GREEN  = (0x00, 0xD0, 0x00)  # COL_SPEC_GREEN
RAIL_YELLOW = (0xFF, 0xD8, 0x00)  # COL_SPEC_YELLOW
RAIL_RED    = (0xFF, 0x28, 0x00)  # COL_SPEC_RED
GOLD_OLD    = (0xD9, 0xCC, 0x59)  # retired build-13 COL_EQ_FILL (absence check)
BUTTON_INK  = (0x0E, 0x0E, 0x12)  # COL_BUTTON_INK (near-black on gray faces)
SPEC_BG     = (0x00, 0x00, 0x00)  # COL_SPEC_BG (pure black)
SPEC_HI     = (0x3A, 0x38, 0x50)  # COL_SPEC_HI
ACCENT      = (0xE0, 0x8A, 0x28)  # COL_FILL orange (absence check only)
BAR_COLORS  = ((0x00, 0xD0, 0x00), (0xFF, 0xD8, 0x00), (0xFF, 0x28, 0x00))
TITLEBAR_HI = 0x5F5E7E            # COL_TITLEBAR_HI
TITLEBAR    = 0x2A273A            # COL_TITLEBAR
SCROLL      = (0x21, 0x1E, 0x30)  # COL_SCROLL groove

# Panel rects (src/winamp.h)
MAIN_Y, MAIN_H = 2, 150
EQ_Y, EQ_H = 153, 117
PL_X, PL_Y = 240, 2
PL_TITLE_Y, PL_TITLE_H = 3, 12
PL_LIST_Y, PL_LIST_H = 20, 246          # playlist field (PL_Y+18, PL_H-18-4)
# Main-window rows (Task 10)
TITLE_Y, TITLE_H = 3, 12
SONG_Y, SONG_H = 18, 13
BAND_Y, BAND_H = 33, 42           # MAIN_BAND_Y, MAIN_BAND_H
INFO_Y = 77
SEEK_Y, SEEK_H = 87, 6
CTRL_Y, CTRL_H = 97, 12
TRAN_Y, TRAN_H = 114, 18
FOOT_Y = 134
# Build 17 EQ stack (equal-spacing pass): the faders lose 12 px (94 -> 82) and
# the freed space goes into FOUR equal 6 px panel-gradient gaps.
#   title 130..141 | line 142 | gap 143..148 | row 149..160 | gap 161..166
#   tracks 167..248 (82 px, 0 dB at 208) | gap 249..254 | labels 255..262
#   | gap 263..268 | bottom bevel 269
EQ_TRACK_Y, EQ_TRACK_H = 191, 58
EQ_TRACK_MID_Y = EQ_TRACK_Y + EQ_TRACK_H // 2       # 220
EQ_LABEL_Y = 255
EQ_TITLE_Y, EQ_TITLE_H = 154, 12
EQ_BTN_Y, EQ_BTN_H = 173, 12
EQ_PRESETS_X, EQ_RESET_X = 52, 124
EQ_BTN_W = 64
EQ_BAND_X0, EQ_BAND_PITCH, EQ_BAND_W = 2, 22, 20   # build 16: x0 4 -> 2
EQ_PRE_THUMB_X, EQ_PRE_THUMB_W = 227, 12
EQ_GAP = 6                       # build 17: every vertical gap is the same
EQ_GAP_TOP = (167, 173)          # title-line -> button row
EQ_GAP_BTN = (185, 191)          # button row -> track tops
EQ_GAP_LAB = (249, 255)          # track bottoms -> frequency labels
EQ_GAP_BOT = (263, 269)          # labels -> panel bottom bevel

img = Image.open(sys.argv[1]).convert("RGB")
raw = img.tobytes()


def px(x, y):
    return img.getpixel((x, y))


def near(a, b, tol=10):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def cdiv(a, b):
    """C-style integer division (truncates toward zero)."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def grad_row(rel, h, top, bot):
    """Replicates gu2d_grad_v()/lerp32() for row `rel` of an h-row gradient."""
    out = []
    for sh in (16, 8, 0):  # R, G, B of the 0xRRGGBB value
        av, bv = (top >> sh) & 0xFF, (bot >> sh) & 0xFF
        out.append(av + cdiv((bv - av) * rel, h - 1))
    return tuple(out)


def count_near(box, color, tol=18):
    x0, y0, x1, y1 = box
    n = 0
    for y in range(y0, y1):
        for x in range(x0, x1):
            if near(px(x, y), color, tol):
                n += 1
    return n


def count_bars(box):
    """Bar-coloured pixels (green/yellow/red) in a box."""
    x0, y0, x1, y1 = box
    n = 0
    for y in range(y0, y1):
        for x in range(x0, x1):
            p = px(x, y)
            if any(near(p, c, 6) for c in BAR_COLORS):
                n += 1
    return n


# ---------------------------------------------------------------- screen gaps
assert px(120, 0) == BG, ("top gap not bg", px(120, 0))
# the only gap left in the left column is main/EQ (row 128); the column then
# runs to the screen bottom like the playlist
assert px(120, MAIN_Y + MAIN_H) == BG, ("main/EQ gap not bg", px(120, 152))
assert near(px(120, 269), BEVEL_LO, 3), ("EQ does not reach the bottom edge", px(120, 269))

# ------------------------------------------------------------ main window
# panel gradient (nothing drawn on these pixels: the row above the band and the
# footer strip under the STEREO/MP3 text)
assert near(px(90, 31), grad_row(29, MAIN_H, PANEL_TOP, PANEL_BOT), 3), \
    ("main panel gradient missing", px(90, 31), grad_row(29, MAIN_H, PANEL_TOP, PANEL_BOT))
assert near(px(150, 146), grad_row(144, MAIN_H, PANEL_TOP, PANEL_BOT), 3), \
    ("main footer filler missing", px(150, 146))
# top bevel brighter than the panel body
assert near(px(120, 2), BEVEL_HI, 3), ("main top bevel missing", px(120, 2))
# Sample below the brass title rule, not on its metallic highlight.
assert px(120, 2)[0] > px(120, 10)[0], ("top bevel not brighter than panel",)
# seek bar groove (inside y=63..68) darker than the panel gap above it
assert near(px(120, SEEK_Y + 1), INSET, 3), ("seek bar groove missing", px(120, SEEK_Y + 1))
assert px(120, SEEK_Y + 1)[0] < px(120, SEEK_Y - 1)[0], \
    ("seek bar not darker than the row above",)
# seek thumb at the left end (frac 0)
assert near(px(6, SEEK_Y), (0xF4, 0xF4, 0xF8), 6), ("seek thumb missing", px(6, SEEK_Y))
# transport row: four raised gray buttons with near-black glyph ink in x=69..171
assert count_near((69, TRAN_Y, 171, TRAN_Y + TRAN_H), BUTTON_INK, 5) > 60, \
    ("transport glyphs missing",)
# mini buttons EQ/PL/MN have near-black labels on gray faces
assert count_near((4, CTRL_Y, 68, CTRL_Y + CTRL_H), BUTTON_INK, 5) > 40, \
    ("EQ/PL/MN labels missing",)
# Build 21: gray inactive SHUFFLE and active REP - ALL at boot.
assert count_near((4, TRAN_Y, 56, TRAN_Y + TRAN_H), BUTTON_INK, 5) > 60, \
    ("SHUFFLE label missing",)
assert count_near((179, TRAN_Y + 2, 235, TRAN_Y + TRAN_H - 3), (6, 16, 6), 5) > 60, \
    ("REP - ALL label missing",)
assert near(px(120, TITLE_Y + 5), (180, 156, 103), 2), ("brass title trim missing",)
assert near(px(9, BAND_Y + 4), (38, 35, 58), 2), ("spectrum grid missing",)
# White glyph ink where "PHOSPHOR DECK" starts, no monogram.
assert count_near((6, TITLE_Y, 80, TITLE_Y + TITLE_H), TITLE_TEXT, 26) > 40, \
    ("title-bar text missing",)
assert count_near((2, TITLE_Y, 6, TITLE_Y + TITLE_H), ACCENT, 30) == 0, \
    ("orange monogram came back in the title bar",)

# ------------------------------------------- spectrum band (Task 10: in-main)
# ------------------------- inset fields (build 15: dark top/left, light bottom)
# the band is an INSET panel INSIDE the main window, directly under the
# clock/title row, and stops above the info row
assert near(px(120, BAND_Y), BEVEL_LO, 3), ("band top edge not dark", px(120, BAND_Y))
assert near(px(4, BAND_Y + 9), BEVEL_LO, 3), ("band left edge not dark", px(4, BAND_Y + 9))
assert near(px(120, BAND_Y + 9), SPEC_BG, 3), ("band bg missing", px(120, BAND_Y + 9))
assert near(px(120, BAND_Y + BAND_H - 1), INSET_EDGE, 3), \
    ("band bottom edge not light", px(120, BAND_Y + BAND_H - 1))
assert near(px(235, BAND_Y + 9), INSET_EDGE, 3), \
    ("band right edge not light", px(235, BAND_Y + 9))
assert BAND_Y > SONG_Y + SONG_H - 1, ("band not under the clock/title row",)
assert BAND_Y + BAND_H - 1 < INFO_Y, ("band overlaps the info row", BAND_Y + BAND_H, INFO_Y)
assert MAIN_Y < BAND_Y and BAND_Y + BAND_H - 1 < MAIN_Y + MAIN_H - 1, \
    ("band outside the main window",)
# no-music boot: every bar is 0, so no bar-coloured pixel exists anywhere
assert count_bars((0, BAND_Y, 240, BAND_Y + BAND_H)) == 0, ("bars drawn with no audio",)
# the OLD bottom strip area is EQ panel now. Build 17: the fader *rails* fill
# y 167..248 by design, so the "no analyser pixels" checks cover the EQ title /
# button rows, the clear gaps and the label rows — everything in the retired
# strip that is not a rail.
assert count_bars((0, EQ_Y, 240, EQ_TRACK_Y)) == 0, \
    ("spectrum pixels in the EQ title/button rows",)
assert count_bars((0, EQ_TRACK_Y + EQ_TRACK_H, 240, 270)) == 0, \
    ("spectrum pixels under the EQ tracks",)
# nothing bar-coloured in the main window outside its band, nor in the playlist
assert count_bars((0, 0, 240, BAND_Y)) == 0, ("spectrum pixels above the band",)
assert count_bars((0, BAND_Y + BAND_H, 240, MAIN_Y + MAIN_H)) == 0, \
    ("spectrum pixels below the band in the main window",)
assert count_bars((240, 0, 480, 272)) == 0, ("spectrum pixels in the playlist",)
# ------------------------------------------- build 16: EQ breathing-room gaps
# Every clear row between the EQ stack pieces must be PANEL GRADIENT across the
# whole panel interior: no button bevel, no rail ink, no label pixel. This is
# the gate the build-16 pass exists for — it fails on the build-15 stack (the
# button row touched the title bar at 143 and the tracks started at 157).
def eq_grad(y):
    """The EQ panel's own gradient colour on screen row y (gu2d_grad_v lerp)."""
    return grad_row(y - EQ_Y, EQ_H, PANEL_TOP, PANEL_BOT)


def assert_clear_gap(y0, y1, tag):
    for y in range(y0, y1):
        want = eq_grad(y)
        for x in range(1, 239):          # inside the panel frame
            p = px(x, y)
            assert near(p, want, 2), \
                ("EQ clear gap row carries ink", tag, x, y, p, want)


for tag, (gy0, gy1) in (("title->buttons", EQ_GAP_TOP),
                        ("buttons->tracks", EQ_GAP_BTN),
                        ("tracks->labels", EQ_GAP_LAB),
                        ("labels->bottom", EQ_GAP_BOT)):
    assert gy1 - gy0 >= 2, ("clear gap under 2 px", tag, gy1 - gy0)
    assert_clear_gap(gy0, gy1, tag)
# the gaps sit exactly between the stack pieces they separate
assert EQ_GAP_TOP[1] == EQ_BTN_Y, ("button row not after the top gap",)
assert EQ_GAP_BTN[0] == EQ_BTN_Y + EQ_BTN_H, ("button gap not under the row",)
assert EQ_GAP_BTN[1] == EQ_TRACK_Y, ("tracks not after the button gap",)
assert EQ_GAP_LAB[0] == EQ_TRACK_Y + EQ_TRACK_H, ("label gap not under the tracks",)
assert EQ_GAP_LAB[1] == EQ_LABEL_Y, ("labels not after the track gap",)
assert EQ_GAP_BOT[0] == EQ_LABEL_Y + 8, ("bottom margin not under the labels",)
# no dead band at the bottom: the labels keep equal clear margins above/below
assert EQ_LABEL_Y - (EQ_TRACK_Y + EQ_TRACK_H) == EQ_GAP_BOT[1] - (EQ_LABEL_Y + 8), \
    ("label margins above/below are not balanced",)

# ---- build 16: horizontal gap between the band bank and the preamp column ---
# band 9's thumb right edge is at EQ_BAND_X0 + 9*22 + 2 + 16 - 1 = 217; the
# preamp thumb starts at 227, so x 218..226 is 9 px of panel gradient (build 15:
# 7 px). Measured on the 0 dB thumb row so the band/preamp thumbs are present on
# both sides of the gap (y 208 itself carries the 0 dB line, hence y 207).
BAND9_THUMB_X1 = EQ_BAND_X0 + 9 * EQ_BAND_PITCH + 2 + (EQ_BAND_W - 4) - 1   # 217
PRE_GAP_X = (BAND9_THUMB_X1 + 1, EQ_PRE_THUMB_X)                            # 218..226
assert EQ_PRE_THUMB_X - BAND9_THUMB_X1 - 1 >= 6, \
    ("band->preamp gap narrower than 6 px", EQ_PRE_THUMB_X - BAND9_THUMB_X1 - 1)
# the gap itself, sampled one row above the 0 dB line (row 208 carries the line)
want = eq_grad(EQ_TRACK_MID_Y - 1)
for x in range(PRE_GAP_X[0], PRE_GAP_X[1]):
    assert near(px(x, EQ_TRACK_MID_Y - 1), want, 2), \
        ("band/preamp gap is not panel gradient", x, px(x, EQ_TRACK_MID_Y - 1), want)
# the faders on both sides of the gap are real: band 9's thumb ends at 217 and
# the preamp thumb (unmoved, far right) starts at 227; both body rows
for y in (EQ_TRACK_MID_Y - 1, EQ_TRACK_MID_Y):
    assert near(px(BAND9_THUMB_X1, y), BEVEL_LO, 6), \
        ("band9 thumb does not end at x=%d" % BAND9_THUMB_X1, y, px(BAND9_THUMB_X1, y))
    assert near(px(EQ_PRE_THUMB_X, y), THUMB, 16), \
        ("preamp thumb not at x=%d" % EQ_PRE_THUMB_X, y, px(EQ_PRE_THUMB_X, y))

# ------------------------------------------------------- EQ window
assert near(px(200, 267), eq_grad(267), 2), \
    ("EQ panel gradient missing", px(200, 267), eq_grad(267))

def is_rail_ink(p):
    """A rail pixel: no blue at all and a strong red or green channel (the ramp
    interpolates green<->yellow<->red, so B stays 0). The slate panel gradient,
    the warm-gray thumb and the cyan focus ring all fail this."""
    return p[2] < 40 and max(p[0], p[1]) > 100


# Build 14 rails: every band track AND the preamp track is ONE solid-colour
# full-height column re-hued from the thumb position (green -12 dB, yellow
# 0 dB, red +12 dB). The boot frame is FLAT: every gain is 0 dB, so every rail
# must be the ramp's exact 0 dB yellow, top to bottom, with no gradient bands.
B5_TRACK_X = EQ_BAND_X0 + 5 * EQ_BAND_PITCH + 9      # band 5 rail interior: 121
assert near(px(B5_TRACK_X, EQ_TRACK_Y), BEVEL_LO, 6), \
    ("rail top row is not the dark inset edge", px(B5_TRACK_X, EQ_TRACK_Y))
assert near(px(B5_TRACK_X, EQ_TRACK_Y + 1), RAIL_YELLOW, 8), \
    ("rail top is not the 0 dB yellow", px(B5_TRACK_X, EQ_TRACK_Y + 1))
assert near(px(B5_TRACK_X, EQ_TRACK_MID_Y - 4), RAIL_YELLOW, 8), \
    ("rail middle is not the 0 dB yellow", px(B5_TRACK_X, EQ_TRACK_MID_Y - 4))
assert near(px(B5_TRACK_X, EQ_TRACK_Y + EQ_TRACK_H - 2), RAIL_YELLOW, 8), \
    ("rail bottom is not the 0 dB yellow", px(B5_TRACK_X, EQ_TRACK_Y + EQ_TRACK_H - 2))
assert near(px(B5_TRACK_X, EQ_TRACK_Y + EQ_TRACK_H - 1), INSET_EDGE, 6), \
    ("rail bottom row is not the light inset edge",
     px(B5_TRACK_X, EQ_TRACK_Y + EQ_TRACK_H - 1))
assert near(px(124, EQ_TRACK_MID_Y), THUMB, 12), ("EQ thumb missing", px(124, EQ_TRACK_MID_Y))

# every row of all 11 tracks is rail ink (one single hue) except the 2 inset
# edge rows and the 4 rows the thumb covers; no black groove, no gold column,
# no gradient bands
TRACK_XS = [EQ_BAND_X0 + EQ_BAND_PITCH * k + 9 for k in range(10)] + [233]   # 10 bands + preamp
for tx in TRACK_XS:
    cols = [px(tx, yy) for yy in range(EQ_TRACK_Y, EQ_TRACK_Y + EQ_TRACK_H)
            if is_rail_ink(px(tx, yy))]
    assert len(cols) >= EQ_TRACK_H - 6, \
        ("rail is not full height at x=%d" % tx, len(cols))
    assert all(near(c, RAIL_YELLOW, 8) for c in cols), \
        ("rail hue at 0 dB is not one solid yellow", tx, cols[:4])
    assert all(near(c, cols[0], 2) for c in cols), \
        ("rail is not a single solid colour", tx)
# the retired gold fill is gone everywhere in the fader bank
assert count_near((4, EQ_TRACK_Y, 240, EQ_TRACK_Y + EQ_TRACK_H), GOLD_OLD, 12) == 0, \
    ("build-13 gold fill is still drawn",)
# band labels row carries text ink
assert count_near((0, EQ_LABEL_Y, 240, EQ_LABEL_Y + 8), DIM, 24) > 150, \
    ("EQ band labels missing",)

# Build 15 title bar: 'EQUALIZER - FLAT' in white, 12 px bar (130..141); the old
# static 'PREAMP' label is gone (the preset name took its place).
assert count_near((5, 156, 150, 164), TITLE_TEXT, 26) > 60, \
    ("EQ preset title text missing",)
# Build 15 button row ABOVE the sliders: two raised gray buttons, white 1px
# bevel on top+left, dark 1px bevel on bottom+right, near-black labels.
for bx, label in ((EQ_PRESETS_X, "PRESETS"), (EQ_RESET_X, "RESET")):
    assert count_near((bx, EQ_BTN_Y, bx + EQ_BTN_W, EQ_BTN_Y + 1),
                      BEVEL_LITE, 0) == EQ_BTN_W - 1, \
        ("%s button top bevel not a light line" % label,
         count_near((bx, EQ_BTN_Y, bx + EQ_BTN_W, EQ_BTN_Y + 1), BEVEL_LITE, 0))
    assert near(px(bx, EQ_BTN_Y), BEVEL_LITE, 0), \
        ("%s left bevel not light" % label, px(bx, EQ_BTN_Y))
    assert count_near((bx, EQ_BTN_Y + EQ_BTN_H - 1, bx + EQ_BTN_W,
                       EQ_BTN_Y + EQ_BTN_H), BEVEL_LO, 6) == EQ_BTN_W, \
        ("%s button bottom bevel not a dark line" % label,)
    assert count_near((bx, EQ_BTN_Y, bx + EQ_BTN_W, EQ_BTN_Y + EQ_BTN_H),
                      BUTTON_INK, 8) > 40, ("%s label missing" % label,)
    assert near(px(bx + EQ_BTN_W // 2, EQ_BTN_Y + 4), (0xC8, 0xC8, 0xD0), 40), \
        ("%s button face is not gray" % label, px(bx + EQ_BTN_W // 2, EQ_BTN_Y + 4))
# the two rects are disjoint, the row sits directly under the title bar and
# ABOVE the track tops, and the label row fills the panel bottom
assert EQ_PRESETS_X + EQ_BTN_W < EQ_RESET_X, ("button row rects overlap",)
assert EQ_BTN_Y >= EQ_TITLE_Y + EQ_TITLE_H, ("button row overlaps the title bar",)
assert EQ_BTN_Y + EQ_BTN_H < EQ_TRACK_Y, ("button row is not above the sliders",)
assert EQ_LABEL_Y > EQ_TRACK_Y + EQ_TRACK_H, ("labels not under the tracks",)
assert EQ_LABEL_Y + 8 <= 269, ("label row does not reach the panel bottom bevel",)
# build 17: equal-spacing pass — the row is separated from the title bar's dark
# line and from the track tops by the same EQ_GAP as the labels and the bottom
# margin (assert_clear_gap() above verifies the pixels; row 142 is the title
# bar's own bottom line)
EQ_GAPS = (EQ_GAP_TOP, EQ_GAP_BTN, EQ_GAP_LAB, EQ_GAP_BOT)
assert len({g[1] - g[0] for g in EQ_GAPS}) == 1, ("EQ vertical gaps are not equal", EQ_GAPS)
assert all(g[1] - g[0] == EQ_GAP for g in EQ_GAPS), ("EQ clear gap is not 6 px", EQ_GAPS)
assert EQ_BTN_Y - (EQ_TITLE_Y + EQ_TITLE_H) == 1 + EQ_GAP, \
    ("title-line/button gap is not 1 px line + 6 px",)
assert EQ_GAP_TOP[1] - EQ_GAP_TOP[0] == EQ_GAP, ("title/button clear gap is not 6 px",)
assert EQ_GAP_BTN[1] - EQ_GAP_BTN[0] == EQ_GAP, ("button/track clear gap is not 6 px",)
assert EQ_GAP_LAB[1] - EQ_GAP_LAB[0] == EQ_GAP, ("track/label clear gap is not 6 px",)
assert EQ_GAP_BOT[1] - EQ_GAP_BOT[0] == EQ_GAP, ("label/bottom clear gap is not 6 px",)
# and the stack fills the 130..268 interior with nothing left over
assert (12 + 1 + EQ_GAP) + 12 + EQ_GAP + EQ_TRACK_H + EQ_GAP + 8 + EQ_GAP == 269 - EQ_TITLE_Y, \
    ("EQ stack does not fill the panel interior",)

# --------------------- raised button bevels (build 15, transport + mini row)
# 1px white top rows and 1px dark bottom rows on the transport cluster
assert count_near((69, TRAN_Y, 171, TRAN_Y + 1), BEVEL_LITE, 0) >= 80, \
    ("transport buttons have no white top bevel",
     count_near((69, TRAN_Y, 171, TRAN_Y + 1), BEVEL_LITE, 0))
assert count_near((69, TRAN_Y + TRAN_H - 1, 171, TRAN_Y + TRAN_H), BEVEL_LO, 6) >= 80, \
    ("transport buttons have no dark bottom bevel",)
assert count_near((4, CTRL_Y, 68, CTRL_Y + 1), BEVEL_LITE, 0) >= 50, \
    ("EQ/PL/MN buttons have no white top bevel",)
assert count_near((4, TRAN_Y, 56, TRAN_Y + 1), BEVEL_LITE, 0) >= 45, \
    ("SHUFFLE lost its raised top bevel",)

# ------------------------------- raised panel frames (outer edge of each window)
assert near(px(0, 60), BEVEL_HI, 3), ("main left frame not light", px(0, 60))
assert near(px(120, 2), BEVEL_HI, 3), ("main top frame not light",)
assert near(px(239, 60), BEVEL_LO, 3), ("main right frame not dark", px(239, 60))
assert near(px(120, 151), BEVEL_LO, 3), ("main bottom frame not dark", px(120, 151))
assert near(px(240, 60), BEVEL_HI, 3), ("playlist left frame not light", px(240, 60))
assert near(px(479, 60), BEVEL_LO, 3), ("playlist right frame not dark", px(479, 60))
assert near(px(0, 200), BEVEL_HI, 3), ("EQ left frame not light", px(0, 200))
assert near(px(239, 200), BEVEL_LO, 3), ("EQ right frame not dark", px(239, 200))

# --------------------------- inset fields (main clock row, seek, list grooves)
assert near(px(60, SONG_Y), BEVEL_LO, 6), ("clock field top not dark", px(60, SONG_Y))
assert near(px(60, SONG_Y + SONG_H - 1), INSET_EDGE, 6), \
    ("clock field bottom not light", px(60, SONG_Y + SONG_H - 1))
assert near(px(120, SEEK_Y), BEVEL_LO, 6), ("seek groove top not dark",)
assert near(px(120, SEEK_Y + SEEK_H - 1), INSET_EDGE, 6), \
    ("seek groove bottom not light", px(120, SEEK_Y + SEEK_H - 1))
assert near(px(300, PL_LIST_Y), BEVEL_LO, 6), ("playlist field top not dark",)
assert near(px(300, PL_LIST_Y + PL_LIST_H - 1), INSET_EDGE, 6), \
    ("playlist field bottom not light", px(300, PL_LIST_Y + PL_LIST_H - 1))

# --------------------------------------------------------- playlist window
assert near(px(479, 135), BEVEL_LO, 3), ("playlist right bevel missing", px(479, 135))
assert near(px(300, 269), BEVEL_LO, 3), ("playlist bottom bevel missing", px(300, 269))
assert near(px(478, 135), grad_row(133, 268, PANEL_TOP, PANEL_BOT), 3), \
    ("playlist panel gradient missing", px(478, 135), grad_row(133, 268, PANEL_TOP, PANEL_BOT))
assert near(px(300, PL_TITLE_Y + 1), grad_row(1, PL_TITLE_H, TITLEBAR_HI, TITLEBAR), 3), \
    ("playlist title bar gradient missing", px(300, PL_TITLE_Y + 1))
assert near(px(360, 135), INSET, 3), ("playlist list bg missing", px(360, 135))
assert near(px(473, 135), SCROLL, 3), ("playlist scroll gutter missing", px(470, 135))

# FONT GATE: the title bar has to carry real glyph ink ("PLAYLIST" in white).
ink = count_near((244, 4, 320, 16), TITLE_TEXT, 26)
assert ink > 40, ("playlist title-bar font ink missing", ink)
# and the 8x12 empty-state headline must render too
assert count_near((280, 110, 440, 130), DIM, 26) > 150, ("empty-state text missing",)

# ------------------------------------------------------------- column seam
# x=239 is the right bevel of the left column, x=240 the playlist's left bevel:
# a dark-then-bright panel edge, never background bleed.
for y in (60, 175, 250):
    assert near(px(239, y), BEVEL_LO, 6), ("left column right edge wrong", y, px(239, y))
    assert near(px(240, y), BEVEL_HI, 6), ("playlist left edge wrong", y, px(240, y))
    assert px(239, y) != BG and px(240, y) != BG, ("seam bleeds background", y)

print("T3 pixels OK")
