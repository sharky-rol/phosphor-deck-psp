#!/usr/bin/env python3
"""Task 5b QA — real MP3 playback on-device, asserted through the probe + pixels.

TWO boots, both driven by tools/qa/lib.py:

  A/B) port 19071, --music tests/mp3 (4 tracks, 10+6+12+4 s)
       Task 9: repeat defaults to OFF and a seek past the end counts as a
       track end, so this boot first switches REPEAT ALL on through the real UI
       (RIGHT x5 to REP, circle x2). Then: SELECT x2 -> playlist row0 focused,
       circle -> audio_play(0), wait 6 s -> probe
       asserts (plan Task 5 Step 6):
         1. probe[3] has scan_done|audio_res|playing|dec_alive (+aud_alive)
         2. probe[13] == 4
         3. probe[4]  > 100 decoded MP3 frames after 6 s
         4. probe[19] elapsed advances between two probes 3 s apart and
            probe[6] (successful SRC output calls) grows
         5. probe[8]/[9] = FNV-32/len of 'QA Singer \\u2013 Test Tone A'
         6. canvas shot: song-title ink in the main window, a non-zero time
            readout that keeps changing, 4 playlist rows with row 0 filled
            with COL_ACCENT
         7. probe[7] == 0 (no audio API error) and probe[12] == 0

  C) port 19072, --music tests/mp3_short (ONLY 02_test_tone_b.mp3, 6 s)
       Task 9: the default repeat is now OFF (stop at the track end), so this
       boot first walks the real UI to the REP control (MAIN ctl 0 -> 5 via
       RIGHT x5) and presses circle twice: repeat off -> 1 -> all (probe [108]
       == 2). Then playback is routed the same, wait 9 s (track ends at ~6 s).
       TRACK-END BEHAVIOUR with REPEAT ALL: wrap-around. src/audio.c's
       audio_tick() advances and wraps at the last track, so a one-track
       playlist loops forever. Asserted here: still playing (probe[18] == 1),
       index wrapped to 0 (probe[12] == 0) and elapsed restarted near the
       beginning (1..6 s with 9 s of wall clock since the press).

  python tests/t5_audio.py [--pbp build/EBOOT-PHOSPHOR.PBP] [--keep]

Exit 0 = every assertion on both boots passed.
"""
import argparse
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'tools' / 'qa'))
from lib import (BUILD_ID, Session, fnv32,                       # noqa: E402
                 P_STATUS, P_DECODED, P_RINGOCC, P_AUDIO_OK, P_AUDIO_ERR,
                 P_TITLE_HASH, P_TITLE_LEN, P_TRACK_IDX, P_TRACK_CNT,
                 P_PLAYSTATE, P_ELAPSED, P_TOTAL, P_SHUFFLE, P_REPEAT,
                 P_WIN, P_CTL,
                 ST_SCAN_DONE, ST_AUDIO_RES, ST_PLAYING, ST_DEC_ALIVE, ST_AUD_ALIVE)

COL_TEXT = (0x3C, 0xDC, 0x3C)
COL_ACCENT = (0xE8, 0xF0, 0xE8)   # COL_PLAY_ROW white now-playing band
COL_BG = (0x05, 0x07, 0x05)

# Task 10 row geometry (src/winamp.h): clock 7..51, divider 52, title from 55.
ROW_Y0, ROW_Y1 = 19, 31
TIME_X1 = 52
TITLE_X0 = 55
TITLE_X1 = 234

T0_TITLE = 'QA Singer \u2013 Test Tone A'      # sorted first track
T0_HASH = 0x32A688B1                          # FNV-32 of its UTF-8 display title
T0_LEN = 25


def near(px, ref, tol=18):
    return all(abs(a - b) <= tol for a, b in zip(px[:3], ref))


def count_near(im, box, ref, tol=18):
    x0, y0, x1, y1 = box
    n = 0
    for y in range(y0, y1):
        for x in range(x0, x1):
            if near(im.getpixel((x, y)), ref, tol):
                n += 1
    return n


def crop_bytes(im, box):
    return im.crop(box).tobytes()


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


def modes(s):
    """(shuffle, repeat) from probe words 107/108."""
    w = s.words(P_SHUFFLE, 2)
    return w[0], w[1]


def set_repeat_all(s):
    """Real UI path: walk the MAIN focus to REP (ctl 5), re-injecting a dropped
    RIGHT press until probe[17] confirms it (PPSSPP eats injections while
    warming up; ctl cycles 0..5 and wraps), then check both repeat states."""
    for _ in range(60):
        p = s.probe()
        if p[P_WIN] == 0 and p[P_CTL] == 5:
            break
        if p[P_WIN] != 0:
            s.press('select', 1, settle=0.3)   # cycle back toward MAIN
        else:
            s.press('right', 1, settle=0.3)    # focus moves, ctl wraps 5 -> 0
    p = s.probe()
    assert (p[P_WIN], p[P_CTL]) == (0, 5), ('repeat control focus', p[P_WIN], p[P_CTL])
    for want in (1, 2):
        for _ in range(6):
            sh, rep = modes(s)
            if (sh, rep) == (0, want):
                break
            s.press('circle', 3, settle=0.2)
        assert modes(s) == (0, want), ('repeat cycle', want, modes(s))
    print('  repeat via UI: confirmed MAIN/5, circle x2 -> probe[108] = 2   OK')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pbp', default=str(ROOT / 'build' / 'EBOOT-PHOSPHOR.PBP'))
    ap.add_argument('--wait', type=float, default=6.0)
    ap.add_argument('--keep', action='store_true')
    a = ap.parse_args()

    pbp = Path(a.pbp).resolve()
    if not pbp.is_file():
        print('FAIL: pbp missing:', pbp)
        return 2

    music = ROOT / 'tests' / 'mp3'
    if len(list(music.glob('*.mp3'))) != 4:
        print('FAIL: tests/mp3 must hold 4 MP3s — run bash tools/make_tests.sh')
        return 2

    # single-track staging dir for the track-end boot
    short = ROOT / 'tests' / 'mp3_short'
    short.mkdir(parents=True, exist_ok=True)
    src = music / '02_test_tone_b.mp3'
    dst = short / '02_test_tone_b.mp3'
    if not dst.is_file() or dst.stat().st_size != src.stat().st_size:
        shutil.copy2(src, dst)

    want = T0_TITLE.encode('utf-8')
    assert fnv32(want) == T0_HASH, ('FNV self-check', '%08X' % fnv32(want))
    print('expected track-0 title %r -> fnv32=%08X len=%d'
          % (T0_TITLE, T0_HASH, len(want)))

    ok = False
    try:
        print('== BOOT 1: playback, tests/mp3 (port 19071) ==')
        s = Session(pbp=pbp, port=19071, music=music, wait=a.wait, keep=a.keep)
        try:
            v = s.launch()
            assert v[1] == BUILD_ID, ('APP_BUILD_ID', v[1])
            # Task 9: repeat now defaults to OFF, and seeking past the end of a
            # track counts as a track end (it would stop the player). This boot
            # is about the v1.0 transport, so switch REPEAT ALL on through the
            # real UI (focus walk + circle x2) first.
            set_repeat_all(s)
            img_idle = s.shot(str(ROOT / 'shots' / 't5_idle.png'))
            play_route(s)
            time.sleep(5.0)
            p1 = s.probe(0, 24)
            print('  probe[0..23]: ' + ' '.join('%08X' % w for w in s.words(0, 24)))

            st = p1[P_STATUS]
            assert st & ST_SCAN_DONE, ('scan_done', hex(st))
            assert st & ST_AUDIO_RES, ('audio_reserved', hex(st))
            assert st & ST_PLAYING, ('playing', hex(st))
            assert st & ST_DEC_ALIVE, ('decode_alive', hex(st))
            assert st & ST_AUD_ALIVE, ('audio_alive', hex(st))
            print('  status=%#04x: scan|audio_res|playing|dec_alive|aud_alive  OK' % st)

            assert p1[P_TRACK_CNT] == 4, ('track count', p1[P_TRACK_CNT])
            print('  [13] track count = 4                            OK')

            assert p1[P_DECODED] > 100, ('decoded frames after 6 s', p1[P_DECODED])
            print('  [4] decoded frames = %d (>100)                  OK' % p1[P_DECODED])

            assert p1[P_AUDIO_ERR] == 0, ('audio api error', hex(p1[P_AUDIO_ERR]))
            print('  [7] audio API error = 0                         OK')
            assert p1[P_TRACK_IDX] == 0, ('track index', p1[P_TRACK_IDX])
            print('  [12] track index = 0                            OK')

            assert p1[P_TITLE_HASH] == T0_HASH, ('title hash', '%08X' % p1[P_TITLE_HASH])
            assert p1[P_TITLE_LEN] == T0_LEN, ('title len', p1[P_TITLE_LEN])
            print('  [8]/[9] title hash=%08X len=%d            OK'
                  % (p1[P_TITLE_HASH], p1[P_TITLE_LEN]))

            assert p1[P_TOTAL] >= 9, ('total estimate', p1[P_TOTAL])
            print('  [20] total = %ds (10 s file, 128 kbps)          OK' % p1[P_TOTAL])

            img_a = s.shot(str(ROOT / 'shots' / 't5_playing.png'))
            time.sleep(2.0)
            p2 = s.probe(0, 24)
            print('  elapsed: [19] %d -> %d   audio_ok: [6] %d -> %d'
                  % (p1[P_ELAPSED], p2[P_ELAPSED], p1[P_AUDIO_OK], p2[P_AUDIO_OK]))
            assert p2[P_ELAPSED] > p1[P_ELAPSED], ('elapsed did not advance',
                                                   p1[P_ELAPSED], p2[P_ELAPSED])
            assert p2[P_AUDIO_OK] > p1[P_AUDIO_OK], ('SRC output count did not grow',
                                                     p1[P_AUDIO_OK], p2[P_AUDIO_OK])
            print('  [19] elapsed advances and [6] output calls grow  OK')

            # ---- pixels on the playing frame -----------------------------
            # Task 10: row 2 is the big elapsed clock plus a scrolling title.
            # The title area is 179 px, so the 25-char QA titles scroll and a
            # single frame may catch the blank pause of the scroll loop; the
            # title-specific pixel gate lives in BOOT 2 (see below), where the
            # 6 s track loops forever. Here the always-present clock is checked.
            ink_clock = count_near(img_a, (6, ROW_Y0, TIME_X1, ROW_Y1), COL_TEXT, 40)
            assert ink_clock > 40, ('elapsed clock missing', ink_clock)
            print('  shot: elapsed clock ink = %d px                 OK' % ink_clock)

            time_box = (150, 77, 238, 85)
            ink_time = count_near(img_a, time_box, COL_TEXT, 40)
            assert ink_time > 20, ('time readout missing', ink_time)
            assert p1[P_ELAPSED] > 0, ('elapsed readout is zero', p1[P_ELAPSED])
            # the same box on the pre-playback frame reads 00:00/00:00, so a
            # pixel difference proves the readout follows the transport
            changed = crop_bytes(img_a, time_box) != crop_bytes(img_idle, time_box)
            assert changed, 'time readout is identical to the idle 00:00 frame'
            print('  shot: time readout ink=%d px, differs from the idle frame  OK'
                  % ink_time)

            accent = count_near(img_a, (245, 20, 468, 32), COL_ACCENT, 12)
            assert accent > 1000, ('playing row highlight missing', accent)
            rows_ink = count_near(img_a, (247, 33, 430, 68), COL_TEXT, 40)
            assert rows_ink > 60, ('playlist rows 1..3 missing', rows_ink)
            print('  shot: row0 accent=%d px, rows 1..3 ink=%d px     OK'
                  % (accent, rows_ink))

            # ---- seek (P4): clamp past the end, and reposition backwards ----
            print('-- seek')
            s.press('rtrigger', 1, settle=0.6)          # next -> track 1 (6 s)
            time.sleep(2.5)
            p = s.probe(0, 24)
            assert p[P_TRACK_IDX] == 1, ('next track index', p[P_TRACK_IDX])
            assert p[P_PLAYSTATE] == 1, ('next track not playing', p[P_PLAYSTATE])
            assert p[P_ELAPSED] >= 1, ('next track elapsed', p[P_ELAPSED])
            print('  next: idx=1 elapsed=%ds                          OK' % p[P_ELAPSED])

            s.press('triangle', 1, settle=0.6)          # seek +10 s on a 6 s track
            t0 = time.time()
            idx = 1
            while time.time() - t0 < 8:
                p = s.probe(0, 24)
                idx = p[P_TRACK_IDX]
                if idx == 2:
                    break
                time.sleep(0.4)
            assert idx == 2, ('seek past the end did not clamp + advance', idx)
            print('  seek +10s on a 6s track: clamped to the end, advanced to idx=2  OK')

            time.sleep(3.5)
            p = s.probe(0, 24)
            assert p[P_TRACK_IDX] == 2 and p[P_ELAPSED] >= 1, ('track 2 not rolling', p)
            before = p[P_ELAPSED]
            # PPSSPP occasionally drops an injected press. Re-inject up to two
            # times until the seek is observed, then assert the real behaviour
            # (position rewinds on the same track, still playing).
            for attempt in range(3):
                s.press('square', 1, settle=0.5)        # seek -10 s -> clamps to 0
                time.sleep(0.6)
                p = s.probe(0, 24)
                if p[P_ELAPSED] < before:
                    break
                print('  (backward seek press dropped, re-injecting %d/3)'
                      % (attempt + 1))
            assert p[P_TRACK_IDX] == 2, ('backward seek changed the track', p[P_TRACK_IDX])
            assert p[P_PLAYSTATE] == 1, ('backward seek stopped playback', p[P_PLAYSTATE])
            assert p[P_ELAPSED] < before, ('backward seek did not reposition',
                                           before, p[P_ELAPSED])
            print('  seek -10s: elapsed %ds -> %ds on the same track      OK'
                  % (before, p[P_ELAPSED]))

            print('  shot: %s (idle: %s)' % (ROOT / 'shots' / 't5_playing.png',
                                               ROOT / 'shots' / 't5_idle.png'))
        finally:
            s.close()

        print('== BOOT 2: track end, only 02_test_tone_b.mp3 (6 s) - port 19072 ==')
        s2 = Session(pbp=pbp, port=19072, music=short, wait=a.wait, keep=a.keep)
        try:
            s2.launch()
            set_repeat_all(s2)
            play_route(s2)
            # PPSSPP's audio clock here runs slower than wall time, so poll for
            # the wrap instead of trusting a fixed sleep: the elapsed readout
            # falling is the wrap (6 s track -> 0 s on the restarted track).
            prev = None
            wrapped = False
            t0 = time.time()
            while time.time() - t0 < 35:
                p = s2.probe(0, 24)
                el = p[P_ELAPSED]
                if prev is not None and el < prev:
                    wrapped = True
                    break
                prev = el
                time.sleep(0.5)
            assert wrapped, 'track never wrapped (elapsed never restarted in 35 s)'
            time.sleep(1.5)
            p3 = s2.probe(0, 24)
            print('  probe[0..23]: ' + ' '.join('%08X' % w for w in s2.words(0, 24)))
            assert p3[P_TRACK_CNT] == 1, ('short playlist count', p3[P_TRACK_CNT])
            assert p3[P_PLAYSTATE] == 1, ('track end: expected still playing (wrap)',
                                          p3[P_PLAYSTATE])
            assert p3[P_TRACK_IDX] == 0, ('track end: index did not wrap to 0',
                                          p3[P_TRACK_IDX])
            assert p3[P_ELAPSED] <= 6, ('track end: elapsed did not restart',
                                        p3[P_ELAPSED])
            assert p3[P_AUDIO_ERR] == 0, ('track end: audio api error',
                                          hex(p3[P_AUDIO_ERR]))
            assert p3[P_DECODED] > 232, ('track end: too few frames decoded',
                                         p3[P_DECODED])
            print('  wrap-around: still playing=%d idx=%d elapsed=%ds decoded=%d  OK'
                  % (p3[P_PLAYSTATE], p3[P_TRACK_IDX], p3[P_ELAPSED], p3[P_DECODED]))

            # ---- title row pixels (Task 10) -----------------------------
            # The 25-char QA titles are wider than the 179 px title area, so
            # they scroll (src/ui.c: 1 px per 2 frames + a 60-frame pause at the
            # loop end). A single frame can land in the blank pause, so this
            # boot - which loops the 6 s track forever - samples the row until
            # the title is on screen. Threshold unchanged: >150 px of COL_TEXT
            # ink in the title area alone (the clock is outside this box).
            box = (TITLE_X0, ROW_Y0, TITLE_X1, ROW_Y1)
            best, samples = 0, 0
            for samples in range(1, 21):
                im = s2.shot(str(ROOT / 'shots' / 't5_title_row.png'))
                best = max(best, count_near(im, box, COL_TEXT, 40))
                if best > 150:
                    break
                time.sleep(0.25)
            assert best > 150, ('song title row has no text ink', best)
            print('  shot: song title ink = %d px (%d sample%s)          OK'
                  % (best, samples, '' if samples == 1 else 's'))
            try:
                s2.shot(str(ROOT / 'shots' / 't5_trackend.png'))
            except Exception as e:              # evidence only, never an assert
                print('  (track-end shot unavailable: %s)' % e)
        finally:
            s2.close()

        print()
        print('T5b playback: ALL PASS')
        ok = True
    except AssertionError as e:
        print('FAIL:', e)
    except Exception as e:                       # noqa: BLE001 - report, never mask
        print('ERROR:', type(e).__name__, e)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
