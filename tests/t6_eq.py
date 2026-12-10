#!/usr/bin/env python3
"""Task 6 QA — the REAL 10-band EQ (src/eq.c) on-device, driven by the probe.

One main boot plus the four regression suites:

  (a) sweep all ten bands UP in the EQ window: probe[21+k] == +100 each
      (plus a hold-repeat check: 60 held frames must step several dB at once)
  (b) preamp: DOWN -> probe[33] == -100, UP -> 0
  (c) START > RIGHT x2 > CROSS runs the on-device self-test:
        probe[32] == 1 (pass), probe[50] == 2, probe[40..49] == the gain each
        band's own centre measured, probe[34] == the measured preamp (-12 dB)
      expected values come from tools/eq_ref.py, the bit-exact fixed-point
      reference (same Q18 coefficients, Q10 state, int64 accumulator)
  (d) 30 s stress: all ten bands at +10 dB while eq_1k.mp3 plays --
        probe[6] keeps growing, probe[7] stays 0, probe[5] stays bounded
        (< 32768 samples/ch: no runaway underrun), probe[4] keeps growing
  (e) regressions: tests/t4_input.py, tests/t5a_scan.py, tests/t5_audio.py and
        tests/t3_ui.py (no-music boot + shot) must still exit 0
  (f) build 14 fader rails + factory presets:
        * every fader track (10 bands + preamp) carries a STATIC full-height
          green(bottom) -> yellow(mid) -> red(top) rail, quantised into solid
          bands, at gain 0, at +10 dB and at -10 dB (canvas pixels)
        * only the thumb moves with the gain (its row follows the slider)
        * PRESETS cycles all 18 Phosphor Deck EQ presets: probe[109]
          advances 0..17 and wraps, and probe[21..30]/[33] equal the expected
          gains in hundredths of a dB
        * RESET re-applies FLAT: probe[21..30]/[33] all 0, probe[109] = 3
        * a manual band/preamp edit sets probe[109] = 18 and the EQ title bar
          reads 'EQUALIZER - CUSTOM' (glyph-exact, from src/font_data.h)

Route notes (verified on-device, PPSSPP 1.20.4, 2026-12-09):
  SELECT cycles MAIN -> EQ(preamp) -> PL -> MAIN.
  In EQ, RIGHT walks preamp, band0..band9, PRESETS, RESET and wraps.
  START opens the menu on item 0; menu items move with LEFT/RIGHT (not UP/DOWN);
  item 2 is "EQ self-test (QA)" and CROSS activates it.
  Playlist rows: DOWN moves the focused row; CROSS plays it. Sorted paths put
  eq_1k.mp3 at index 2 (01_test_tone_a, 02_test_tone_b, eq_1k, untagged).

Usage: python tests/t6_eq.py [--pbp build/EBOOT-PHOSPHOR.PBP] [--port 19050]
       [--skip-regressions] [--keep]
Exit 0 = every assert passed.
"""
import argparse
import re
import struct
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'tools' / 'qa'))
sys.path.insert(0, str(ROOT / 'tools'))
from lib import (BUILD_ID, Session, P_WIN, P_CTL, P_PLAYSTATE, P_ELAPSED,      # noqa: E402
                 P_DECODED, P_RINGOCC, P_AUDIO_OK, P_AUDIO_ERR, P_TRACK_IDX,
                 P_EQ_GAIN0, P_EQTEST_STATUS, P_PREAMP, P_EQTEST_PREAMP,
                 P_EQTEST_MS, P_EQTEST0, P_EQTEST_LEGACY, P_PRESET,
                 P_LAST_ACT, P_ACT_PRESET, P_EQ_BLOCKS, P_EQ_PEAK, P_EQ_DBG_RETRY)
import eq_ref                                                        # noqa: E402

WIN_EQ, CTL_PREAMP, CTL_PRESETS, CTL_RESET = 1, 0, 11, 12
EQ_BANDS = 10
EQ_PRESET_FLAT, EQ_PRESET_CUSTOM = 3, 18

# Build 17 geometry (src/winamp.h) — equal-spacing pass: the faders lose 12 px
# (94 -> 82, tracks 167..248, 0 dB still at 208) and the four clear gaps above
# the row, below the row, above the labels and below the labels are all 6 px.
EQ_TRACK_Y, EQ_TRACK_H = 191, 58
EQ_TRACK_MID_Y = EQ_TRACK_Y + EQ_TRACK_H // 2       # 220
EQ_BAND_X0 = 2
EQ_BTN_Y, EQ_BTN_H = 173, 12
EQ_PRESETS_X, EQ_RESET_X, EQ_BTN_W = 52, 124, 64
EQ_TITLE_TEXT = (0xF5, 0xF5, 0xFA)   # COL_TITLE_TEXT
EQ_BUTTON_INK = (0x0E, 0x0E, 0x12)   # COL_BUTTON_INK
EQ_BEVEL_LITE = (0xFF, 0xFF, 0xFF)   # COL_BEVEL_LITE (raised button top/left)
EQ_BEVEL_LO = (0x1A, 0x18, 0x26)     # COL_BEVEL_LO (raised button bottom/right)
EQ_INSET_EDGE = (0x3A, 0x38, 0x50)   # COL_INSET_EDGE (inset light bottom/right)
EQ_THUMB = (0x97, 0x8F, 0x7A)        # COL_EQ_THUMB
EQ_THUMB_HI = (0xC4, 0xBC, 0xA8)     # COL_EQ_THUMB_HI
RAIL_GREEN = (0x00, 0xD0, 0x00)      # COL_SPEC_GREEN
RAIL_YELLOW = (0xFF, 0xD8, 0x00)     # COL_SPEC_YELLOW
RAIL_RED = (0xFF, 0x28, 0x00)        # COL_SPEC_RED
GOLD_OLD = (0xD9, 0xCC, 0x59)        # retired build-13 COL_EQ_FILL

# ---------------------------------------------------------------- presets ---
# 18 built-in curves, checked against the live firmware probe.
PRESET_NAMES = ['CLASSICAL', 'CLUB', 'DANCE', 'FLAT', 'HEADPHONES', 'LARGE HALL', 'PARTY', 'POP', 'REGGAE', 'ROCK', 'SOFT', 'SKA', 'FULL BASS', 'SOFT ROCK', 'FULL TREBLE', 'FULL BASS & TREBLE', 'LIVE', 'TECHNO']
PRESET_GAINS = [
    (1, 0, 0, 1, 1, 1, 0, -1, -1, -2),  # CLASSICAL
    (3, 4, 1, -1, -2, 0, 2, 2, 0, -1),  # CLUB
    (5, 3, 1, -1, -2, -1, 1, 3, 4, 3),  # DANCE
    (0, 0, 0, 0, 0, 0, 0, 0, 0, 0),  # FLAT
    (1, 0, -1, -1, 0, 2, 1, -1, -2, -2),  # HEADPHONES
    (4, 3, 2, 0, -1, -2, -2, -1, 0, 1),  # LARGE HALL
    (4, 3, 1, -1, 0, 1, 2, 3, 3, 2),  # PARTY
    (-1, 0, 1, 2, 3, 2, 1, 0, 0, -1),  # POP
    (5, 4, 0, -2, -1, 0, 2, 1, 0, -1),  # REGGAE
    (4, 2, 0, -2, -1, 1, 3, 4, 3, 2),  # ROCK
    (2, 1, 0, 0, 0, -1, -2, -3, -4, -5),  # SOFT
    (0, -1, -2, -1, 1, 3, 4, 3, 2, 1),  # SKA
    (8, 7, 5, 3, 0, -1, -2, -3, -3, -4),  # FULL BASS
    (2, 2, 0, -1, -1, 0, 2, 3, 2, 1),  # SOFT ROCK
    (-4, -3, -2, -1, 0, 3, 5, 7, 8, 7),  # FULL TREBLE
    (6, 5, 2, -1, -2, 0, 2, 4, 5, 4),  # FULL BASS & TREBLE
    (-1, 0, 1, 2, 3, 3, 1, 0, -1, -2),  # LIVE
    (6, 4, 1, -2, -3, -1, 1, 3, 5, 4),  # TECHNO
]


def preset_expected(i):
    return [gain * 100 for gain in PRESET_GAINS[i]], 0


def near(px, ref, tol=12):
    return all(abs(a - b) <= tol for a, b in zip(px[:3], ref))


def count_near(im, box, ref, tol=12):
    x0, y0, x1, y1 = box
    n = 0
    for y in range(y0, y1):
        for x in range(x0, x1):
            if near(im.getpixel((x, y)), ref, tol):
                n += 1
    return n


def is_rail(p):
    """Rail band pixel: no blue, a strong red or green (the ramp has B == 0)."""
    return p[2] < 40 and max(p[0], p[1]) > 100


def load_font6x8():
    """Parse src/font_data.h's 6x8 cell table (95 cells, ASCII 32..126)."""
    src = (ROOT / 'src' / 'font_data.h').read_text(encoding='utf-8')
    block = src.split('font_6x8[95][8] = {', 1)[1].split('};', 1)[0]
    rows = re.findall(r'\{([0-9A-Fa-fx, ]+)\}', block)
    tab = []
    for r in rows:
        b = [int(t, 16) for t in r.split(',') if t.strip()]
        assert len(b) == 8, ('bad font row', r)
        tab.append(b)
    assert len(tab) == 95, ('font table size', len(tab))
    return tab


FONT68 = load_font6x8()      # the device's own glyph cells, parsed once


def ink_pixels(text, x, y, face=6):
    """The exact pixels font_draw() would set for `text` (6x8, 7 px advance)."""
    tab = FONT68
    out = set()
    cx = x
    for ch in text:
        o = ord(ch)
        if 32 <= o <= 126 and ch != ' ':
            g = tab[o - 32]
            for r in range(8):
                for c in range(face):
                    if g[r] & (0x80 >> c):
                        out.add((cx + c, y + r))
        cx += face + 1
    return out


def assert_title(img, text, x=5, y=156, right=236):
    """The EQ title bar must show `text` glyph for glyph (no more, no less)."""
    want = ink_pixels(text, x, y)
    miss = [p for p in want if not near(img.getpixel(p), EQ_TITLE_TEXT, 40)]
    assert not miss, ('title ink missing for %r' % text, miss[:8])
    region = {(xx, yy) for yy in range(y, y + 8) for xx in range(x, right)}
    extra = [p for p in region - want if near(img.getpixel(p), EQ_TITLE_TEXT, 18)]
    assert len(extra) <= 2, ('unexpected white ink in the EQ title bar', text, len(extra))
    return len(want)


# ------------------------------------------------------------- rail helpers --
# One sample column per track: the 10 bands (rail interior, cell x0 + 9) and the
# preamp track at the far right.
TRACK_XS = [EQ_BAND_X0 + 22 * k + 9 for k in range(EQ_BANDS)] + [233]


def thumb_rows(img, x):
    """Rows of a track column covered by the warm-gray thumb (body + highlight)."""
    return [y for y in range(EQ_TRACK_Y, EQ_TRACK_Y + EQ_TRACK_H)
            if near(img.getpixel((x, y)), EQ_THUMB, 16)
            or near(img.getpixel((x, y)), EQ_THUMB_HI, 16)]


def rail_column(img, x):
    """(colour, row count) of the single solid rail colour in a track column."""
    cols = [img.getpixel((x, y)) for y in range(EQ_TRACK_Y, EQ_TRACK_Y + EQ_TRACK_H)
            if is_rail(img.getpixel((x, y)))]
    return (cols[0] if cols else None), cols


def rail_gaps(img, xs=None):
    """Every row of every track column must be rail ink, thumb, thumb highlight,
    the thumb's dark bottom edge or the rail's own inset bevel rows/columns —
    anything else is a hole in the rail."""
    bad = []
    for x in (xs or TRACK_XS):
        for y in range(EQ_TRACK_Y, EQ_TRACK_Y + EQ_TRACK_H):
            p = img.getpixel((x, y))
            if is_rail(p) or near(p, EQ_THUMB, 16) or near(p, EQ_THUMB_HI, 16) \
                    or near(p, EQ_BEVEL_LO, 6) or near(p, EQ_INSET_EDGE, 6):
                continue
            bad.append((x, y, p))
    return bad


def assert_rails(img, want, tag, skip=(), tol=8):
    """Every track (except `skip` indices) is ONE solid colour, full height, no
    holes, no gradient bands; with `want` set, that colour must match it. The
    two inset bevel rows are not rail ink (build 15), hence the -6 budget."""
    for i, x in enumerate(TRACK_XS):
        if i in skip:
            continue
        first, cols = rail_column(img, x)
        assert first is not None and len(cols) >= EQ_TRACK_H - 6, \
            ('rail not full height', tag, i, len(cols))
        if want is not None:
            assert near(first, want, tol), ('rail hue', tag, i, first, want)
        assert all(near(c, first, 2) for c in cols), \
            ('rail is not a single solid colour', tag, i)
    gaps = rail_gaps(img)
    assert not gaps, ('rail holes', tag, gaps[:5])


def s32(v):
    return struct.unpack('<i', struct.pack('<I', v))[0]


def probe(s):
    """Words 0..109 (through the build-14 preset word) as {index: value}."""
    return s.probe(0, P_PRESET + 1)


def gains(p):
    return [s32(p[P_EQ_GAIN0 + k]) for k in range(EQ_BANDS)]


def focus_eq(s, ctl, tries=20):
    """Walk the EQ focus to ctl (0 = preamp, 1..10 = bands)."""
    for _ in range(tries):
        p = probe(s)
        if p[P_WIN] == WIN_EQ and p[P_CTL] == ctl:
            return p
        if p[P_WIN] != WIN_EQ:
            s.press('select', 1, settle=0.3)
            continue
        s.press('right' if p[P_CTL] < ctl else 'left', 1, settle=0.25)
    raise AssertionError('could not focus EQ ctl %d (win=%d ctl=%d)'
                         % (ctl, p[P_WIN], p[P_CTL]))


def set_repeat(s, mode):
    """Task 9: walk the real UI to the REP toggle (MAIN ctl 5) and circle until
    probe[108] reads `mode`; the stress loop needs repeat all (2)."""
    # Walk to the REP control (MAIN, ctl 5), re-injecting dropped presses: a
    # RIGHT injected between frames can be lost, and ctl cycles 0..5 -> wrap.
    for _ in range(60):
        p = probe(s)
        if p[P_WIN] == 0 and p[P_CTL] == 5:
            break
        if p[P_WIN] != 0:
            s.press('select', 1, settle=0.3)
        else:
            s.press('right', 1, settle=0.3)
    p = probe(s)
    assert (p[P_WIN], p[P_CTL]) == (0, 5), ('REP focus', p[P_WIN], p[P_CTL])
    for _ in range(6):
        if s.words(108, 1)[0] == mode:
            return
        s.press('circle', 1, settle=0.4)
    raise AssertionError('repeat never reached %d (probe[108]=%d)'
                         % (mode, s.words(108, 1)[0]))


def set_gain(s, word, target_db, step_settle=0.40, max_presses=60):
    """Drive one slider to `target_db` dB with single-step presses, verifying by
    probe after each press (robust to a dropped injection). Returns the raw
    probe value (dB*100)."""
    want = target_db * 100
    cur = None
    for _ in range(max_presses):
        cur = s32(probe(s)[word])
        if cur == want:
            return cur
        s.press('down' if cur > want else 'up', 2, settle=step_settle)
    cur = s32(probe(s)[word])
    if cur != want:
        raise AssertionError('slider word %d stuck at %d, wanted %d (dB*100)'
                             % (word, cur, want))
    return cur


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pbp', default=str(ROOT / 'build' / 'EBOOT-PHOSPHOR.PBP'))
    ap.add_argument('--port', type=int, default=19050)
    ap.add_argument('--wait', type=float, default=6.0)
    ap.add_argument('--skip-regressions', action='store_true')
    ap.add_argument('--keep', action='store_true')
    a = ap.parse_args()

    pbp = Path(a.pbp).resolve()
    if not pbp.is_file():
        print('FAIL: pbp missing:', pbp)
        return 2

    music = ROOT / 'tests' / 'mp3'
    if not (music / 'eq_1k.mp3').is_file():
        print('FAIL: tests/mp3/eq_1k.mp3 missing — run bash tools/make_tests.sh')
        return 2

    # ---- structural gate: eq.c is the ONLY owner of the gain state ----------
    ui_src = (ROOT / 'src' / 'ui.c').read_text(encoding='utf-8')
    in_src = (ROOT / 'src' / 'input.c').read_text(encoding='utf-8')
    assert 'input_eq_gain' not in ui_src and 'input_preamp' not in ui_src, \
        'ui.c still reads the retired T4 gain accessors'
    assert 'eq_gain(' in ui_src, 'ui.c does not read eq_gain()'
    assert 'eq_db' not in in_src and 'pre_db' not in in_src, \
        'input.c still keeps a private gain model'
    assert 'eq_set_gain(' in in_src, 'input.c does not call eq_set_gain()'
    print('P2 single source of truth: ui.c/input.c read src/eq.c only   OK')

    # ---- expected self-test numbers from the fixed-point reference ---------
    exp = []
    for k, f0 in enumerate(eq_ref.BANDS_HZ):
        bands = [0.0] * EQ_BANDS
        bands[k] = 6.0
        exp.append(eq_ref.expected_db(float(f0), bands, secs=0.25, skip=0.10))
    exp_pre = eq_ref.expected_db(1000.0, [0.0] * EQ_BANDS, -12.0, secs=0.25, skip=0.10)
    print('reference (tools/eq_ref.py, Q18/Q10 fixed point):')
    print('  band centre gains dB*100: ' + ' '.join('%+d' % round(e * 100) for e in exp))
    print('  preamp -12 dB measured  : %+.0f dB*100' % (exp_pre * 100))

    ok = False
    # ONE track only: eq_1k.mp3 loops forever, so the 1 kHz tone under test never
    # turns into a different track's tone mid-measurement (that trap cost a
    # debugging round: the 12 s track ended and the peak "collapsed").
    s = Session(pbp=pbp, port=a.port, music_files=[music / 'eq_1k.mp3'],
                wait=a.wait, keep=a.keep)
    try:
        v = s.launch()
        assert v[1] == BUILD_ID, ('APP_BUILD_ID', v[1])
        print('  build id = %d                                OK' % v[1])

        p = probe(s)
        assert gains(p) == [0] * EQ_BANDS, ('boot gains not 0', gains(p))
        assert s32(p[P_PREAMP]) == 0, ('boot preamp', s32(p[P_PREAMP]))
        assert p[P_EQTEST_STATUS] == 0, ('boot self-test status', p[P_EQTEST_STATUS])
        assert p[P_PRESET] == EQ_PRESET_FLAT, ('boot preset is not FLAT', p[P_PRESET])
        print('  boot: 10 gains 0 dB, preamp 0, self-test idle, preset %d (FLAT)  OK'
              % p[P_PRESET])
        # build 14: the title bar names the preset and the fader rails are full
        # height at gain 0 (the boot frame is the "rails present at 0 dB" shot).
        img_boot = s.shot(str(ROOT / 'shots' / 't6_eq_boot.png'))
        assert_title(img_boot, 'EQUALIZER - FLAT')
        gaps = rail_gaps(img_boot)
        assert not gaps, ('rail not full height at 0 dB', gaps[:6])
        print('  boot shot: title "EQUALIZER - FLAT", 11 rails full height   OK')

        # Build 17: the PRESETS/RESET row sits ABOVE the sliders (173..184),
        # 6 px clear of the 12 px title bar's dark line above and 6 px clear of
        # the track tops below — raised gray faces with a white top bevel, a
        # dark bottom bevel and near-black labels.
        for bx, label in ((EQ_PRESETS_X, 'PRESETS'), (EQ_RESET_X, 'RESET')):
            assert count_near(img_boot, (bx, EQ_BTN_Y, bx + EQ_BTN_W, EQ_BTN_Y + EQ_BTN_H),
                              EQ_BUTTON_INK, 8) > 40, ('%s label missing' % label,)
            assert near(img_boot.getpixel((bx, EQ_BTN_Y)), EQ_BEVEL_LITE, 0), \
                ('%s top bevel not white' % label, img_boot.getpixel((bx, EQ_BTN_Y)))
            assert near(img_boot.getpixel((bx + 10, EQ_BTN_Y + EQ_BTN_H - 1)),
                        EQ_BEVEL_LO, 6), ('%s bottom bevel not dark' % label,
                                          img_boot.getpixel((bx + 10, EQ_BTN_Y + EQ_BTN_H - 1)))
        assert EQ_BTN_Y + EQ_BTN_H < EQ_TRACK_Y, ('button row not above the tracks',)
        print('  boot shot: PRESETS/RESET raised row above the sliders (y %d..%d)  OK'
              % (EQ_BTN_Y, EQ_BTN_Y + EQ_BTN_H - 1))

        # ---------------------------------------------------------- (b) preamp
        print('== (b) preamp slider ==')
        focus_eq(s, CTL_PREAMP)
        set_gain(s, P_PREAMP, -2)
        assert s32(probe(s)[P_PREAMP]) == -200, 'preamp down did not step'
        set_gain(s, P_PREAMP, -12)                    # clamp check
        assert s32(probe(s)[P_PREAMP]) == -1200, 'preamp did not clamp at -12'
        set_gain(s, P_PREAMP, 12)
        assert s32(probe(s)[P_PREAMP]) == 1200, 'preamp did not clamp at +12'
        set_gain(s, P_PREAMP, 0)
        print('  preamp: -2 -> -12 (clamped) -> +12 (clamped) -> 0    OK   [33]')

        # ------------------------------------------------------- (a) band sweep
        print('== (a) sweep all ten bands UP ==')
        for k in range(EQ_BANDS):
            focus_eq(s, 1 + k)
            assert set_gain(s, P_EQ_GAIN0 + k, 1) == 100
            cur = gains(probe(s))
            assert cur[k] == 100, ('band %d not +1 dB' % k, cur)
        p = probe(s)
        assert gains(p) == [100] * EQ_BANDS, ('sweep result', gains(p))
        assert p[P_CTL] == EQ_BANDS, ('focus should sit on band 9', p[P_CTL])
        print('  probe[21..30] = ' + ' '.join('%+d' % g for g in gains(p))
              + '  dB*100   OK')

        # hold-repeat: one long press must move more than one step
        before = gains(p)[EQ_BANDS - 1]
        s.press('up', 60, settle=1.6)
        after = gains(probe(s))[EQ_BANDS - 1]
        assert after >= before + 200, ('hold-repeat did not accumulate',
                                       before, after)
        print('  hold-repeat: 60 frames -> band9 %+d -> %+d dB             OK'
              % (before // 100, after // 100))

        # ------------------------------------------------------- (c) self-test
        print('== (c) on-device EQ self-test (menu item 2) ==')
        s.press('start', 1, settle=0.5)
        s.press('right', 1, settle=0.35)
        s.press('right', 1, settle=0.35)
        p = probe(s)
        assert (p[P_WIN], p[P_CTL]) == (3, 2), ('menu focus', p[P_WIN], p[P_CTL])
        gains_before = gains(p)
        pre_before = s32(p[P_PREAMP])
        s.press('cross', 1, settle=0.3)
        t0 = time.time()
        while time.time() - t0 < 40:
            p = probe(s)
            if p[P_EQTEST_STATUS] != 0:
                break
            time.sleep(0.4)
        assert p[P_EQTEST_STATUS] == 1, ('self-test status', p[P_EQTEST_STATUS])
        assert p[P_EQTEST_LEGACY] == 2, ('plan-style status mirror', p[P_EQTEST_LEGACY])
        meas = [s32(p[P_EQTEST0 + k]) for k in range(EQ_BANDS)]
        pre_meas = s32(p[P_EQTEST_PREAMP])
        print('  [32] status = 1 (pass), [50] = 2, [35] %d ms' % p[P_EQTEST_MS])
        print('  [40..49] measured: ' + ' '.join('%+d' % g for g in meas))
        print('  [34] measured preamp = %+d dB*100 (ref %+d)'
              % (pre_meas, round(exp_pre * 100)))
        for k in range(EQ_BANDS):
            want = round(exp[k] * 100)
            assert abs(meas[k] - want) <= 40, \
                ('band %d measured %d, reference %d' % (k, meas[k], want))
            assert 500 <= meas[k] <= 700, ('band %d out of the pass band' % k, meas[k])
        assert meas[4] >= 570, ('1 kHz band check too low', meas[4])
        assert abs(pre_meas - round(exp_pre * 100)) <= 45, \
            ('preamp measured', pre_meas, exp_pre)
        print('  every band measured within 0.4 dB of the reference       OK')
        p = probe(s)
        assert gains(p) == gains_before, ('self-test did not restore gains',
                                          gains_before, gains(p))
        assert s32(p[P_PREAMP]) == pre_before, 'self-test left the preamp changed'
        print('  gains restored after the sweep: %s                     OK'
              % (' '.join('%+d' % g for g in gains(p))))

        # ---------------------------------------------------------- (d) stress
        print('== (d) 30 s stress: all bands +10 dB, eq_1k.mp3 ==')

        # play first, while the bands are still at +1 dB, so the EQ's effect on
        # the real audio path can be measured as a before/after output peak
        # (probe [15] is the audio thread's post-EQ block peak).
        set_repeat(s, 2)                          # REPEAT ALL: the stress wraps
        s.press('select', 1, settle=0.35)         # MAIN -> EQ
        s.press('select', 1, settle=0.4)          # EQ -> PL
        p = probe(s)
        assert (p[P_WIN], p[P_CTL]) == (2, 0), ('playlist focus', p[P_WIN], p[P_CTL])
        assert p[13] == 1, ('expected a one-track playlist', p[13])
        s.press('circle', 1, settle=0.5)
        time.sleep(2.5)
        p = probe(s)
        assert p[P_PLAYSTATE] == 1, ('not playing after circle', p[P_PLAYSTATE])
        assert p[P_TRACK_IDX] == 0, ('wrong track', p[P_TRACK_IDX])
        print('  playing track %d (the only one: eq_1k.mp3, max -21.5 dBFS), '
              'state %d   OK' % (p[P_TRACK_IDX], p[P_PLAYSTATE]))
        peak_lo = 0
        for _ in range(5):
            peak_lo = max(peak_lo, probe(s)[P_EQ_PEAK])
            time.sleep(0.35)

        for k in range(EQ_BANDS):
            focus_eq(s, 1 + k)
            set_gain(s, P_EQ_GAIN0 + k, 10)
        p = probe(s)
        assert gains(p) == [1000] * EQ_BANDS, ('stress gains', gains(p))
        print('  probe[21..30] = ' + ' '.join('%+d' % g for g in gains(p))
              + '  dB*100   OK')
        img_up = s.shot(str(ROOT / 'shots' / 't6_eq.png'))

        peak_hi = 0
        for _ in range(5):
            peak_hi = max(peak_hi, probe(s)[P_EQ_PEAK])
            time.sleep(0.35)
        ratio = (peak_hi / float(peak_lo)) if peak_lo else 0.0
        print('  post-EQ block peak: %d at +1 dB -> %d at +10 dB (x%.2f, '
              'ideal x%.2f)' % (peak_lo, peak_hi, ratio, 10 ** (9 / 20.0)))
        assert 2.0 <= ratio <= 3.6, \
            ('the EQ gain did not reach the audio output', peak_lo, peak_hi)
        p = probe(s)
        assert p[P_EQ_DBG_RETRY] == 0, ('torn coefficient snapshots', p[P_EQ_DBG_RETRY])
        print('  coefficient publish: 0 seqlock retries, EQ blocks=%d        OK'
              % p[P_EQ_BLOCKS])

        t_start = time.time()
        samples = []
        while time.time() - t_start < 30.0:
            p = probe(s)
            samples.append((round(time.time() - t_start, 1), p[P_AUDIO_OK],
                            p[P_RINGOCC], p[P_AUDIO_ERR], p[P_DECODED],
                            p[P_PLAYSTATE], p[P_ELAPSED], p[P_EQ_BLOCKS],
                            p[P_EQ_PEAK]))
            time.sleep(2.0)
        for t, aok, occ, err, dec, st, el, blk, pk in samples:
            print('  t=%4.1fs ok=%-5d ring=%-6d err=%d dec=%-5d play=%d el=%ds '
                  'eqblk=%-5d peak=%d'
                  % (t, aok, occ, err, dec, st, el, blk, pk))
        assert len(samples) >= 12, 'stress loop produced too few samples'
        assert all(x[3] == 0 for x in samples), 'audio API error during stress'
        assert all(x[5] == 1 for x in samples), 'playback stopped during stress'
        assert samples[-1][1] > samples[0][1], 'probe[6] did not grow'
        assert samples[-1][4] > samples[0][4], 'probe[4] decoded did not grow'
        assert samples[-1][7] > samples[0][7], 'probe[14] EQ blocks did not grow'
        # starvation would show as an empty ring; the producer is allowed to run
        # ahead (PPSSPP's SRC clock is not wall clock), so "bounded" means
        # 0 < occupancy <= ring capacity (65536 frames) at every sample.
        # A track-end flush legitimately empties the ring for <1 s at each wrap
        # (the stress file wraps inside the 30 s window), so a single empty
        # sample is expected; real starvation is sustained. Fail only on two
        # consecutive empty samples.
        empty_run = 0
        for x in samples:
            empty_run = empty_run + 1 if x[2] == 0 else 0
            assert empty_run < 2, ('ring drained empty during stress (starvation)', x[2])
        min_ring = min(x[2] for x in samples)
        max_ring = max(x[2] for x in samples)
        assert max_ring <= 65536, ('ring occupancy overflowed', max_ring)
        # the audio thread must keep producing blocks at roughly its clock rate.
        # Build 18: the SRC chunk went 1024 -> 4096 frames, so the block rate
        # dropped with it (44100/4096 = 10.77 blocks/s; the old 1024-frame path
        # ran at 43/s). The gate is re-derived from the shipped chunk, not
        # loosened: a thread that stalls or double-processes lands outside it.
        span = samples[-1][0] - samples[0][0]
        rate = (samples[-1][7] - samples[0][7]) / span if span > 0 else 0
        assert 8.5 <= rate <= 14.0, ('EQ blocks per second off the 4096-frame '
                                     'cadence', rate)
        print('  audio_ok %d -> %d, decoded %d -> %d, EQ blocks %d -> %d '
              '(%.1f blocks/s, 4096-frame cadence 10.8), ring %d..%d, err 0  OK'
              % (samples[0][1], samples[-1][1], samples[0][4], samples[-1][4],
                 samples[0][7], samples[-1][7], rate, min_ring, max_ring))

        # ---- build 14: full-height rails, one hue per fader (canvas pixels) --
        print('== (f) build 14: rails, factory presets, RESET ==')
        # 0 dB (the boot frame): every rail is the ramp's 0 dB yellow, one
        # solid colour for the whole column, full height.
        assert_rails(img_boot, RAIL_YELLOW, 'boot 0 dB')
        # +10 dB (the stress frame): the same rails re-hued toward red, still
        # one solid colour each — no gradient bands, no holes.
        assert not rail_gaps(img_up), ('rail holes at +10 dB',)
        up_hue, up_cols = rail_column(img_up, TRACK_XS[0])
        assert up_hue is not None and not near(up_hue, RAIL_YELLOW, 8), \
            ('+10 dB did not re-hue the rail', up_hue)
        assert all(near(c, up_hue, 2) for c in up_cols), ('rail not one colour at +10 dB',)
        assert count_near(img_up, (0, EQ_TRACK_Y, 240, EQ_TRACK_Y + EQ_TRACK_H),
                          GOLD_OLD, 12) == 0, 'the build-13 gold fill came back'
        print('  rails: full height, one solid hue per fader, 0 dB yellow / +10 dB re-hued  OK')

        # ---- per-fader hue follows the thumb: min green, max red, mid yellow --
        focus_eq(s, 1 + 5)
        set_gain(s, P_EQ_GAIN0 + 5, -12)
        img_min = s.shot(str(ROOT / 'shots' / 't6_eq_min.png'))
        # the other bands are still at their +10 dB hue: uniform, not yellow.
        assert_rails(img_min, None, '-12 dB others', skip=(5,))
        hue_min, _ = rail_column(img_min, TRACK_XS[5])
        assert hue_min is not None and near(hue_min, RAIL_GREEN, 8), \
            ('rail at -12 dB is not green', hue_min)
        rows_min = thumb_rows(img_min, TRACK_XS[5])

        set_gain(s, P_EQ_GAIN0 + 5, 12)
        img_max = s.shot(str(ROOT / 'shots' / 't6_eq_max.png'))
        hue_max, _ = rail_column(img_max, TRACK_XS[5])
        assert hue_max is not None and near(hue_max, RAIL_RED, 8), \
            ('rail at +12 dB is not red', hue_max)
        rows_max = thumb_rows(img_max, TRACK_XS[5])

        set_gain(s, P_EQ_GAIN0 + 5, 0)
        img_mid = s.shot(str(ROOT / 'shots' / 't6_eq_mid.png'))
        hue_mid, _ = rail_column(img_mid, TRACK_XS[5])
        assert hue_mid is not None and near(hue_mid, RAIL_YELLOW, 8), \
            ('rail at 0 dB is not yellow', hue_mid)
        rows_mid = thumb_rows(img_mid, TRACK_XS[5])
        # the rail hue really changed between the two shots (re-hue gate)
        assert not near(hue_min, hue_max, 30), ('rail did not re-hue', hue_min, hue_max)
        assert not near(hue_min, hue_mid, 30), ('rail did not re-hue back', hue_min, hue_mid)
        # thumb follows the gain: bottom -> top -> middle, 4 px tall throughout
        for rs, tag in ((rows_min, '-12 dB'), (rows_max, '+12 dB'), (rows_mid, '0 dB')):
            # the thumb is 4 px tall: highlight + 2 body rows here, plus its dark
            # bottom edge row, which is not thumb-coloured
            assert len(rs) == 3, ('thumb not 4 px tall', tag, rs)
        assert max(rows_min) > EQ_TRACK_Y + EQ_TRACK_H - 8, ('thumb not at the bottom', rows_min)
        assert min(rows_max) < EQ_TRACK_Y + 8, ('thumb not at the top', rows_max)
        assert abs(min(rows_mid) - EQ_TRACK_MID_Y) <= 4, ('thumb not at mid', rows_mid)
        print('  hue gates: -12 dB %s, 0 dB %s, +12 dB %s; thumb rows %d/%d/%d   OK'
              % (hue_min, hue_mid, hue_max, min(rows_min), min(rows_mid), min(rows_max)))

        # ---- the 18 factory presets, cycled with the PRESETS button ----------
        # The manual edits above left the EQ at CUSTOM; the button restarts the
        # walk at index 0 and wraps 17 -> 0 (19 presses cover the full cycle).
        p = probe(s)
        assert p[P_PRESET] == EQ_PRESET_CUSTOM, ('manual edits did not set CUSTOM',
                                                 p[P_PRESET])
        focus_eq(s, CTL_PRESETS)
        assert probe(s)[P_CTL] == CTL_PRESETS, ('PRESETS not focused',)
        seen = []
        for n in range(len(PRESET_GAINS) + 1):
            want = n % len(PRESET_GAINS)
            for _ in range(6):
                if probe(s)[P_PRESET] == want:
                    break
                s.press('circle', 1, settle=0.45)
            p = probe(s)
            assert p[P_PRESET] == want, ('preset %d not applied' % want, p[P_PRESET])
            bands, pre = preset_expected(want)
            assert gains(p) == bands, ('preset %r bands' % PRESET_NAMES[want],
                                       gains(p), bands)
            assert s32(p[P_PREAMP]) == pre, ('preset %r preamp' % PRESET_NAMES[want],
                                             s32(p[P_PREAMP]), pre)
            assert p[P_LAST_ACT] == P_ACT_PRESET, ('preset action id', p[P_LAST_ACT])
            seen.append(want)
            if want == 9:            # ROCK: strongly mixed curve -> preset shot
                img_ps = s.shot(str(ROOT / 'shots' / 't6_eq_preset.png'))
                assert_title(img_ps, 'EQUALIZER - ROCK')
                hues = {rail_column(img_ps, x)[0] for x in TRACK_XS}
                assert len(hues) >= 3, ('a preset did not re-hue the rails', hues)
        assert seen == list(range(18)) + [0], ('preset cycle order', seen)
        print('  PRESETS: 18 presets in library order, gains + preamp exact, wraps to 0  OK')

        # ---- a manual edit leaves the preset behind: CUSTOM ------------------
        focus_eq(s, 1 + 4)
        cur = s32(probe(s)[P_EQ_GAIN0 + 4])
        s.press('up', 2, settle=0.5)
        p = probe(s)
        assert s32(p[P_EQ_GAIN0 + 4]) != cur, ('band4 did not move', cur)
        assert p[P_PRESET] == EQ_PRESET_CUSTOM, ('band edit did not set CUSTOM', p[P_PRESET])
        img_cm = s.shot(str(ROOT / 'shots' / 't6_eq_custom.png'))
        assert_title(img_cm, 'EQUALIZER - CUSTOM')
        focus_eq(s, CTL_PREAMP)
        s.press('down', 2, settle=0.5)
        assert probe(s)[P_PRESET] == EQ_PRESET_CUSTOM, ('preamp edit did not set CUSTOM',)
        print('  manual band + preamp edit -> [109]=%d, title "EQUALIZER - CUSTOM"  OK'
              % probe(s)[P_PRESET])

        # ---- RESET re-applies FLAT (no cycling) ------------------------------
        focus_eq(s, CTL_RESET)
        for _ in range(6):
            if probe(s)[P_PRESET] == EQ_PRESET_FLAT:
                break
            s.press('circle', 1, settle=0.45)
        p = probe(s)
        assert p[P_PRESET] == EQ_PRESET_FLAT, ('RESET did not restore FLAT', p[P_PRESET])
        assert gains(p) == [0] * EQ_BANDS, ('RESET left band gains', gains(p))
        assert s32(p[P_PREAMP]) == 0, ('RESET left the preamp', s32(p[P_PREAMP]))
        assert p[P_LAST_ACT] == 14, ('RESET action id', p[P_LAST_ACT])
        img_rs = s.shot(str(ROOT / 'shots' / 't6_eq_reset.png'))
        assert_title(img_rs, 'EQUALIZER - FLAT')
        print('  RESET: [21..30]+[33] all 0, [109]=3, title "EQUALIZER - FLAT"   OK')
    except AssertionError as e:
        print('FAIL:', e)
        return 1
    except Exception as e:                       # noqa: BLE001 - report, never mask
        print('ERROR:', type(e).__name__, e)
        return 1
    finally:
        s.close()

    if not a.skip_regressions:
        print('== (e) regressions ==')
        for script in ('t4_input.py', 't5a_scan.py', 't5_audio.py'):
            cmd = [sys.executable, str(ROOT / 'tests' / script), '--pbp', str(pbp)]
            print('-- python tests/%s' % script)
            r = subprocess.run(cmd, cwd=str(ROOT))
            if r.returncode != 0:
                print('FAIL: regression %s exited %d' % (script, r.returncode))
                return 1
            print('   %s exit 0' % script)

        print('-- t3_ui.py (no-music boot shot)')
        shot = ROOT / 'shots' / 't6_t3_nomusic.png'
        s2 = Session(pbp=pbp, port=a.port + 1, wait=a.wait)
        try:
            v = s2.launch()
            assert v[1] == BUILD_ID, ('APP_BUILD_ID', v[1])
            s2.shot(str(shot))
        finally:
            s2.close()
        r = subprocess.run([sys.executable, str(ROOT / 'tests' / 't3_ui.py'), str(shot)],
                           cwd=str(ROOT))
        if r.returncode != 0:
            print('FAIL: t3_ui.py exited %d' % r.returncode)
            return 1
        print('   t3_ui.py exit 0')

    print()
    print('T6 real 10-band EQ: ALL PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
