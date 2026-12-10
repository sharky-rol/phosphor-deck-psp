#!/usr/bin/env python3
"""Task 7 QA — the spectrum analyser (src/viz.c) on-device, plus a host mirror.

One main boot stages two tracks:

  eq_1k.mp3   1 kHz tone -> CONTENT: the bar covering 1 kHz is the peak and its
              neighbours are far below (probe [37] + bar heights [64..103])
  viz_anim.mp3 440 Hz + 2 kHz with 3/5 Hz tremolo (tools/make_viz_test.py)
              -> MOTION: bar heights swing between probes and two canvas shots
              ~0.3 s apart differ inside the main-window analyser band (pixels)

Also asserted:
  * silence before playback: every bar 0, FFT counter [60] == 0, energy [36] == 0
  * 440 Hz lands in bar 13..18 (plan Task 7 step 3)
  * probe [61] == the tallest bar; [104] reports the measured FFT wall time
  * after STOP (cross) the bars fall back to 0 (stale-audio decay)
  * the host-side radix-2 reference (same window/banding formulas as viz.c)
    predicts the measured peak bars before the emulator runs

Regressions (unless --skip-regressions): t4_input, t5a_scan, t5_audio,
t6_eq --skip-regressions, and a t3_ui no-music boot shot.

Usage: python tests/t7_viz.py [--pbp build/EBOOT-PHOSPHOR.PBP] [--port 19060]
       [--skip-regressions] [--keep]
Exit 0 = every assert passed.
"""
import argparse
import math
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'tools' / 'qa'))
sys.path.insert(0, str(ROOT / 'tools'))
from lib import (BUILD_ID, Session, P_PLAYSTATE, P_TRACK_IDX, P_VIZ_ENERGY,     # noqa: E402
                 P_VIZ_PEAK, P_VIZ_TICKS, P_VIZ_PEAK_LVL, P_VIZ_LOW,
                 P_VIZ_BAR0, P_VIZ_FFT_US, VIZ_BARS, VIZ_BAR_MAX, P_WIN)

# Task 10: the analyser is a band inside the main window (MAIN_BAND_X/Y/W/H).
STRIP_BOX = (4, 33, 236, 75)            # 232 x 42 inner band, bars 20..218
# Build 16 replaces the old "nothing in the retired bottom strip" gate: the EQ
# faders now own y 191..248 (build 22) and are *legitimately* bar-coloured (the
# rail hue ramp reuses green/yellow/red), so instead the whole rest of the
# canvas is asserted bar-free. Every region except the band rect and the rail
# rows:
NON_BAR_BOXES = (
    (0, 0, 480, 33),             # above the band (titles, clock, playlist rows)
    (0, 75, 240, 153),           # main window below the band
    (240, 0, 480, 272),          # the whole playlist window
    (0, 153, 240, 191),          # EQ title bar + clear gap + PRESETS/RESET row
    (0, 249, 240, 272),          # EQ label gap + frequency labels + margin
)
COLORS = ((0x00, 0xD0, 0x00), (0xFF, 0xD8, 0x00), (0xFF, 0x28, 0x00))


# --------------------------------------------------------------- host reference
# Port of src/viz.c's window + radix-2 FFT + log banding. Pure Python (no numpy
# on this host guarantee); one 512-point FFT takes ~0.1 s, fine for a QA gate.

def _fft(a):
    n = len(a)
    a = [complex(x) for x in a]
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j ^= bit
        if i < j:
            a[i], a[j] = a[j], a[i]
    length = 2
    while length <= n:
        wl = complex(math.cos(-2 * math.pi / length), math.sin(-2 * math.pi / length))
        half = length // 2
        for i in range(0, n, length):
            w = 1 + 0j
            for k in range(i, i + half):
                u, v = a[k], a[k + half] * w
                a[k], a[k + half] = u + v, u - v
                w *= wl
        length <<= 1
    return a


def band_ranges(n=512, fs=44100, bars=40):
    out = []
    for k in range(bars):
        flo = 40.0 * (400.0 ** (k / bars))
        fhi = 40.0 * (400.0 ** ((k + 1) / bars))
        lo = int(flo * n / fs + 0.5)
        hi = int(fhi * n / fs + 0.5) - 1
        lo = max(lo, 1)
        hi = max(hi, lo)
        hi = min(hi, n // 2 - 1)
        out.append((lo, hi))
    return out


BAND_RANGES = band_ranges()


def ref_levels(freq, amp=1.0):
    n = 512
    xs = [amp * math.sin(2 * math.pi * freq * i / 44100)
          * (0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1))) for i in range(n)]
    sp = _fft(xs)
    mags = [0.0] + [abs(sp[b]) for b in range(1, n // 2)]
    return [max(mags[lo:hi + 1]) for lo, hi in BAND_RANGES]


def ref_peak_bar(freq):
    lv = ref_levels(freq)
    return max(range(VIZ_BARS), key=lambda k: lv[k])


# ------------------------------------------------------------------- helpers

def probe(s):
    return s.probe(0, 105)


def bars(p):
    return [p[P_VIZ_BAR0 + k] for k in range(VIZ_BARS)]


def strip_bytes(img):
    return img.crop(STRIP_BOX).tobytes()


def count_strip_colors(img, box=STRIP_BOX):
    data = img.crop(box).tobytes()
    n = 0
    for i in range(0, len(data), 3):
        for c in COLORS:
            if (abs(data[i] - c[0]) <= 6 and abs(data[i + 1] - c[1]) <= 6
                    and abs(data[i + 2] - c[2]) <= 6):
                n += 1
                break
    return n


def strip_diff(a, b):
    ba, bb = strip_bytes(a), strip_bytes(b)
    return sum(1 for i in range(0, len(ba), 3) if ba[i:i + 3] != bb[i:i + 3])


def play_route(s):
    """SELECT cycles the focus to the PLAYLIST (win 2), re-injecting dropped
    presses; circle then activates the focused row 0 to play it."""
    for _ in range(24):
        if s.probe()[P_WIN] == 2:
            break
        s.press('select', 1, settle=0.4)
    assert s.probe()[P_WIN] == 2, ('play route: focus never reached PLAYLIST',
                                   s.probe()[P_WIN])
    s.press('circle', 1, settle=0.4)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pbp', default=str(ROOT / 'build' / 'EBOOT-PHOSPHOR.PBP'))
    ap.add_argument('--port', type=int, default=19060)
    ap.add_argument('--wait', type=float, default=6.0)
    ap.add_argument('--skip-regressions', action='store_true')
    ap.add_argument('--keep', action='store_true')
    a = ap.parse_args()

    pbp = Path(a.pbp).resolve()
    if not pbp.is_file():
        print('FAIL: pbp missing:', pbp)
        return 2

    tone = ROOT / 'tests' / 'mp3' / 'eq_1k.mp3'
    anim = ROOT / 'tests' / 'mp3_viz' / 'viz_anim.mp3'
    if not tone.is_file():
        print('FAIL: tests/mp3/eq_1k.mp3 missing — run bash tools/make_tests.sh')
        return 2
    if not anim.is_file():
        print('FAIL: tests/mp3_viz/viz_anim.mp3 missing — run python tools/make_viz_test.py')
        return 2

    # ---- host mirror: predict both peak bars before touching the emulator ----
    exp_1k = ref_peak_bar(1000.0)
    exp_440 = ref_peak_bar(440.0)
    lv1k = ref_levels(1000.0)
    top = lv1k[exp_1k]
    rel = [20 * math.log10(lv1k[k] / top + 1e-12) for k in range(VIZ_BARS)]
    print('host reference (same Hann/FFT/banding code as src/viz.c):')
    print('  1 kHz -> bar %d, 440 Hz -> bar %d; 1 kHz neighbours rel dB: '
          '[%d]=%.1f [%d]=%.1f [%d]=%.1f'
          % (exp_1k, exp_440, exp_1k - 1, rel[exp_1k - 1],
             exp_1k, rel[exp_1k], exp_1k + 1, rel[exp_1k + 1]))
    assert 19 <= exp_1k <= 23, ('host reference disagrees with the plan', exp_1k)
    assert 14 <= exp_440 <= 17, ('host 440 Hz bar out of the plan window', exp_440)

    ok = False
    s = Session(pbp=pbp, port=a.port, music_files=[tone, anim],
                wait=a.wait, keep=a.keep)
    try:
        v = s.launch()
        assert v[1] == BUILD_ID, ('APP_BUILD_ID', v[1])
        print('  build id = %d                                OK' % v[1])
        assert probe(s)[13] == 2, 'expected the two staged tracks'

        # ---------------------------------------------------------- silence
        p = probe(s)
        assert p[P_VIZ_TICKS] == 0, ('FFT ran before any audio', p[P_VIZ_TICKS])
        assert p[P_VIZ_ENERGY] == 0, ('energy before playback', p[P_VIZ_ENERGY])
        assert bars(p) == [0] * VIZ_BARS, ('bars before playback', bars(p))
        print('  silence: [36]=0, [60]=0, all 40 bars 0            OK')

        # -------------------------------------------------- content: 1 kHz
        play_route(s)                    # track 0 = eq_1k.mp3
        time.sleep(2.0)
        p = probe(s)
        assert p[P_PLAYSTATE] == 1, ('not playing', p[P_PLAYSTATE])
        assert p[P_TRACK_IDX] == 0, ('not on eq_1k.mp3', p[P_TRACK_IDX])
        lv = bars(p)
        got = p[P_VIZ_PEAK]
        print('  1 kHz: [60] FFTs=%d, [104] last FFT=%d us, [37] peak bar=%d, '
              '[61] level=%d' % (p[P_VIZ_TICKS], p[P_VIZ_FFT_US], got, p[P_VIZ_PEAK_LVL]))
        print('  bar heights [%d..%d]: %s' % (got - 3, got + 3,
                                              lv[max(0, got - 3):got + 4]))
        assert p[P_VIZ_TICKS] >= 5, ('FFT never ran', p[P_VIZ_TICKS])
        assert p[P_VIZ_ENERGY] > 0, ('energy is 0 while playing', p[P_VIZ_ENERGY])
        assert abs(got - exp_1k) <= 1, ('1 kHz peak bar', got, exp_1k)
        assert lv[got] == p[P_VIZ_PEAK_LVL], ('[61] is not the tallest bar',
                                              p[P_VIZ_PEAK_LVL], lv[got])
        assert lv[got] >= 24, ('1 kHz bar not near full scale', lv[got])
        assert lv[got] - lv[got - 1] >= 6, ('left neighbour too tall', lv)
        assert lv[got] - lv[got + 1] >= 5, ('right neighbour too tall', lv)
        assert lv[got - 2] <= lv[got] - 10 and lv[got + 2] <= lv[got] - 8, \
            ('two-bar neighbours too tall', lv[got - 2:got + 3])
        assert 5 <= p[P_VIZ_FFT_US] <= 40000, ('FFT wall time implausible',
                                               p[P_VIZ_FFT_US])
        print('  CONTENT: bar %d (covers %d..%d Hz) dominates its neighbours  OK'
              % (got, BAND_RANGES[got][0] * 86, (BAND_RANGES[got][1] + 1) * 86))
        img_tone = s.shot(str(ROOT / 'shots' / 't7_eq1k.png'))
        assert count_strip_colors(img_tone) > 100, 'no coloured bars in the band'
        # Task 10 / build 17: the bars must live in the main-window band rect
        # and nowhere else on the canvas. The EQ rail rows (191..248) are the
        # one exception — their hue ramp is deliberately green/yellow/red — so
        # they are the only region left out of NON_BAR_BOXES.
        for box in NON_BAR_BOXES:
            n = count_strip_colors(img_tone, box)
            assert n == 0, ('bar-coloured pixels outside the analyser band', box, n)
        print('  shot: bar pixels exist only inside the band rect (checked %d '
              'non-band regions)' % len(NON_BAR_BOXES))
        print('  shot: %d coloured bar pixels in the band (y 33..74)  OK'
              % count_strip_colors(img_tone))

        # -------------------------------------------- motion: tremolo track
        for _ in range(5):             # PL focus row 0 -> 1 (viz_anim.mp3)
            if probe(s)[17] == 1:
                break
            s.press('down', 1, settle=0.5)
        p = probe(s)
        assert p[17] == 1, ('playlist focus did not move', p[17])
        for _ in range(5):
            p = probe(s)
            if p[P_PLAYSTATE] == 1 and p[P_TRACK_IDX] == 1:
                break
            s.press('circle', 1, settle=0.5)
        time.sleep(2.5)
        p = probe(s)
        assert p[P_PLAYSTATE] == 1 and p[P_TRACK_IDX] == 1, \
            ('motion track not playing', p[P_PLAYSTATE], p[P_TRACK_IDX])
        assert 13 <= p[P_VIZ_PEAK] <= 18, ('440 Hz bar', p[P_VIZ_PEAK])

        peak_bar = p[P_VIZ_PEAK]
        # Build 19 retarget (threshold unchanged): the UI is soft-capped at 60 fps
        # (src/main.c), so bar gravity (1 px/frame) and the 30-frame peak hold are
        # now wall-clock-correct instead of running 4-5x too fast on PPSSPP's
        # uncapped frame loop. The same tremolo therefore needs a longer
        # observation window to show its full swing: 10 samples x 0.20 s = 2 s
        # (was 7 x 0.15 s = ~1 s). The gate is still >= 6 px of movement.
        samples = []
        for _ in range(10):
            samples.append(bars(probe(s)))
            time.sleep(0.20)
        swings = [max(v[k] for v in samples) - min(v[k] for v in samples)
                  for k in range(VIZ_BARS)]
        best = max(range(VIZ_BARS), key=lambda k: swings[k])
        print('  MOTION: largest per-bar swing over ~2 s = %d px at bar %d '
              '(bar %d heights %s)'
              % (swings[best], best, peak_bar, [v[peak_bar] for v in samples]))
        assert swings[best] >= 6, ('bars barely move on the motion track', swings)

        ticks_a = probe(s)[P_VIZ_TICKS]
        img_a = s.shot(str(ROOT / 'shots' / 't7_viz_a.png'))
        time.sleep(0.30)
        img_b = s.shot(str(ROOT / 'shots' / 't7_viz_b.png'))
        ticks_b = probe(s)[P_VIZ_TICKS]
        diff = strip_diff(img_a, img_b)
        print('  MOTION: band pixel diff = %d px, FFTs %d -> %d' % (diff, ticks_a, ticks_b))
        assert ticks_b > ticks_a, ('FFT stopped updating between shots', ticks_a, ticks_b)
        assert diff > 200, ('analyser band did not animate', diff)
        assert count_strip_colors(img_a) > 300, 'bars missing in the motion shot'
        print('  MOTION: two frames differ inside the strip              OK')

        # -------------------------------------------------- stop -> silence
        # Build 19 retarget: cross (STOP) is re-injected until the probe confirms
        # it, like every other state-transition press in the suite. The main loop
        # now sleeps out each frame (60 fps cap), so a single 1-frame injected
        # press can land between two input reads and vanish; one dropped press is
        # a harness flake, not a product bug.
        for _ in range(4):
            s.press('cross', 1, settle=0.4)      # STOP action (global)
            time.sleep(0.4)
            if probe(s)[P_PLAYSTATE] == 0:
                break
            print('  (stop press dropped, re-injecting cross)')
        p = probe(s)
        assert p[P_PLAYSTATE] == 0, ('stop did not stop', p[P_PLAYSTATE])
        time.sleep(4.0)                          # stale-window decay + gravity
        p = probe(s)
        assert p[P_PLAYSTATE] == 0, ('stop did not stay stopped', p[P_PLAYSTATE])
        assert p[P_VIZ_ENERGY] == 0 and bars(p) == [0] * VIZ_BARS, \
            ('bars did not decay after STOP', bars(p))
        print('  STOP: every bar back to 0 after the stale-window decay  OK')

        print('  shots: shots/t7_eq1k.png, shots/t7_viz_a.png, shots/t7_viz_b.png')
        ok = True
    except AssertionError as e:
        print('FAIL:', e)
    except Exception as e:                       # noqa: BLE001 - report, never mask
        print('ERROR:', type(e).__name__, e)
    finally:
        s.close()

    if not ok:
        return 1

    if not a.skip_regressions:
        print('== regressions ==')
        for script, extra in (('t4_input.py', []), ('t5a_scan.py', []),
                              ('t5_audio.py', []), ('t6_eq.py', ['--skip-regressions'])):
            cmd = [sys.executable, str(ROOT / 'tests' / script), '--pbp', str(pbp)] + extra
            print('-- python tests/%s' % script)
            r = subprocess.run(cmd, cwd=str(ROOT))
            if r.returncode != 0:
                print('FAIL: regression %s exited %d' % (script, r.returncode))
                return 1
            print('   %s exit 0' % script)

        print('-- t3_ui.py (no-music boot shot)')
        shot = ROOT / 'shots' / 't7_t3_nomusic.png'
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
    print('T7 spectrum analyser: ALL PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
