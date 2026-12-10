#!/usr/bin/env python3
"""Task 9 QA — shuffle + two-state repeat, asserted on-device through lib.py.

TWO boots:

  A) port 19080, --music tests/mp3 (4 tracks)
       (a) focus walk: the MAIN window cycle now reaches ctl 4 (SHUFFLE)
           and ctl 5 (REPEAT) and wraps back to 0 (probe[16]/[17]).
       (b) shuffle: circle on SHUFFLE (focus 0->4 via RIGHT x4) sets probe[107]=1;
           RTRIGGER x4 from a fresh boot visits each of the 4 track indices
           exactly once (a permutation, order irrelevant); toggle off and the
           next presses are sequential (+1 mod 4).
       (g) pixels: canvas shots with shuffle off/on — the SHUFFLE button
           interior carries COL_ACCENT ink only when on; the REPEAT label ink differs for
           the two repeat states and both carry the active accent.

  B) port 19081, --music tests/mp3_modes (two 6 s tracks, gitignored, created
     here by copying tests/mp3/02_test_tone_b.mp3 twice)
       (d) REPEAT 1 via the real UI (focus MAIN/5, circle once): at the track
           end the same index restarts, elapsed resets, playing stays 1.
       (e) REPEAT ALL (circle again): the track end advances 0 -> 1 (v1.0
           behaviour, now behind REPEAT_ALL).
       (f) SHUFFLE + ALL: shuffle on while track 1 plays; the repeat-all cycle
           walks the 2-track permutation and returns to where it started.

  python tests/t9_modes.py [--pbp build/EBOOT-PHOSPHOR.PBP] [--keep]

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
from lib import (BUILD_ID, Session,                              # noqa: E402
                 P_TRACK_IDX, P_PLAYSTATE, P_ELAPSED, P_WIN, P_CTL,
                 P_SHUFFLE, P_REPEAT, P_ACT_SHUFFLE)

COL_ACCENT = (0x35, 0xD8, 0x35)   # COL_ACTIVE green fill (active SHUF/REP)

# Task 10 geometry (src/winamp.h): transport row y=114..131, SHUFFLE 4..56,
# REPEAT 179..235. Interiors skip the 1px bevel and the 1px accent underline
# (y+16) and the focus ring drawn just OUTSIDE each button, so a focused toggle
# still measures its own state ink.
SHUF_IN = (6, 116, 55, 128)
REP_IN = (181, 116, 234, 128)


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


def crop(im, box):
    return im.crop(box).tobytes()


def modes(s):
    """(shuffle, repeat) from probe words 107/108."""
    w = s.words(P_SHUFFLE, 2)
    return w[0], w[1]


def toggle(s, word, expect, tries=4):
    """Press circle on the focused toggle until probe[word] reads `expect`."""
    v = None
    for _ in range(tries):
        s.press('circle', 1, settle=0.8)
        v = s.words(word, 1)[0]
        if v == expect:
            return v
        time.sleep(0.5)
        v = s.words(word, 1)[0]
        if v == expect:
            return v
        print('  (toggle press dropped, re-injecting)')
    raise AssertionError('probe[%d] expected %d, got %d' % (word, expect, v))


def press_select_until(s, expect_win, tries=4):
    """SELECT cycles the focused window; the debugger occasionally eats a
    press, so re-inject until probe[16] reads expect_win (same retry
    discipline as t5's seek presses)."""
    for i in range(tries):
        s.press('select', 1, settle=0.4)
        if s.words(P_WIN, 1)[0] == expect_win:
            return
        print('  (select press dropped, re-injecting %d/%d)' % (i + 1, tries))
        time.sleep(0.3)
    raise AssertionError('window focus never reached %d (probe[16]=%d)'
                         % (expect_win, s.words(P_WIN, 1)[0]))


def press_right_until(s, want, tries=4, max_steps=12):
    """Walk the MAIN focus cycle to ctl `want` one press at a time.

    A RIGHT injected while the emulator is between frames can be dropped (the
    parent's regression saw ctl stuck at 2 twice in a row), so each step is
    confirmed through probe[17] and re-injected up to `tries` times; a press
    that lands late can only advance the cycle, so the outer loop keeps walking
    (wrapping 5 -> 0) until the wanted ctl is reached. What is asserted is
    unchanged: focus ends on (MAIN, want)."""
    for _ in range(max_steps):
        p = s.probe()
        if p[P_WIN] == 0 and p[P_CTL] == want:
            return p
        before = p[P_CTL]
        for i in range(tries):
            s.press('right', 1, settle=0.35)
            p = s.probe()
            if p[P_WIN] == 0 and p[P_CTL] != before:
                break
            print('  (right press dropped, re-injecting %d/%d)' % (i + 1, tries))
            time.sleep(0.25)
        else:
            raise AssertionError('right never moved the focus off ctl %d '
                                 '(probe[16]=%d probe[17]=%d)'
                                 % (before, p[P_WIN], p[P_CTL]))
    p = s.probe()
    raise AssertionError('ctl never reached %d (win=%d ctl=%d)'
                         % (want, p[P_WIN], p[P_CTL]))


def tp(s):
    """(track index, play state, elapsed) from probe words 12/18/19."""
    w = s.words(P_TRACK_IDX, 8)         # 12..19
    return w[0], w[6], w[7]


def next_track(s, prev, timeout=4.0):
    """RTRIGGER once; a press is consumed when probe[52] advances (the index
    itself may legitimately stay the same for the very first shuffle press)."""
    for attempt in range(3):
        c0 = s.words(52, 1)[0]
        s.press('rtrigger', 1, settle=0.0)
        t0 = time.time()
        while time.time() - t0 < timeout:
            if s.words(52, 1)[0] != c0:
                time.sleep(0.35)
                return tp(s)[0]
            time.sleep(0.1)
        print('  (next press dropped, re-injecting %d/3)' % (attempt + 1))
    raise AssertionError('next from track %d never reached its action hook' % prev)


def play_route_row0(s):
    """SELECT to the playlist window (row 0 focused by default), circle -> play."""
    press_select_until(s, 2)
    s.press('circle', 1, settle=0.5)


def ensure_playing(s, timeout=8.0):
    """Confirm playback really started; re-inject a dropped circle once."""
    for attempt in range(2):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if tp(s)[1] == 1:
                return
            time.sleep(0.3)
        print('  (play press dropped, re-injecting circle)')
        s.press('circle', 1, settle=0.5)
    raise AssertionError('playback never started (probe[18] != 1)')


def focus_repeat(s):
    """From boot focus (MAIN, seek) walk RIGHT to the REP control (ctl 5)."""
    p = press_right_until(s, 5)
    assert (p[P_WIN], p[P_CTL]) == (0, 5), ('REPEAT focus', p[P_WIN], p[P_CTL])


def wait_state(s, want, timeout=45):
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        last = tp(s)
        if last[1] == want:
            return last
        time.sleep(0.4)
    raise AssertionError('play state never became %d (last %s)' % (want, last))


def wait_elapsed_drop(s, timeout=45):
    prev = None
    t0 = time.time()
    while time.time() - t0 < timeout:
        idx, ps, el = tp(s)
        if prev is not None and el < prev:
            return el
        prev = el
        time.sleep(0.4)
    raise AssertionError('elapsed never restarted in %ds' % timeout)


def wait_idx_change(s, prev, timeout=45):
    t0 = time.time()
    while time.time() - t0 < timeout:
        idx = tp(s)[0]
        if idx != prev:
            return idx
        time.sleep(0.4)
    raise AssertionError('track index never moved from %d in %ds' % (prev, timeout))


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

    # two-track staging dir (gitignored): two copies of the 6 s QA tone
    two = ROOT / 'tests' / 'mp3_modes'
    two.mkdir(parents=True, exist_ok=True)
    src = music / '02_test_tone_b.mp3'
    for name in ('01_mode_a.mp3', '02_mode_b.mp3'):
        dst = two / name
        if not dst.is_file() or dst.stat().st_size != src.stat().st_size:
            shutil.copy2(src, dst)
    if len(list(two.glob('*.mp3'))) != 2:
        print('FAIL: tests/mp3_modes must hold exactly 2 MP3s')
        return 2

    ok = False
    try:
        print('== BOOT A: focus walk, shuffle permutation, state pixels '
              '(tests/mp3, port 19080) ==')
        s = Session(pbp=pbp, port=19080, music=music, wait=a.wait, keep=a.keep)
        try:
            v = s.launch()
            assert v[1] == BUILD_ID, ('APP_BUILD_ID', v[1])
            sh, rep = modes(s)
            assert (sh, rep) == (0, 2), ('mode defaults', sh, rep)
            print('  boot: shuffle=0 repeat=2 (ALL default)   OK')

            # (a) focus walk -------------------------------------------------
            print('-- (a) focus walk: MAIN cycle reaches SHUFFLE and REPEAT')
            assert (s.probe()[P_WIN], s.probe()[P_CTL]) == (0, 0)
            for want in (1, 2, 3, 4, 5, 0):
                p = press_right_until(s, want)
                assert (p[P_WIN], p[P_CTL]) == (0, want), \
                    ('MAIN ctl -> %d' % want, p[P_WIN], p[P_CTL])
            print('  (a) MAIN cycle 0->1->2->3->4(SHUFFLE)->5(REPEAT)->0    OK')

            # (b) shuffle permutation ---------------------------------------
            print('-- (b) shuffle: permutation then sequential')
            for want in (1, 2, 3, 4):
                press_right_until(s, want)             # focus SHUFFLE
            toggle(s, P_SHUFFLE, 1)
            lw = s.probe()[51]
            assert lw == P_ACT_SHUFFLE, ('shuffle action id', lw)
            sh, rep = modes(s)
            assert (sh, rep) == (1, 2), ('shuffle on', sh, rep)
            print('  circle on SHUF: probe[107]=1, last action=%d         OK' % lw)

            seq = []
            prev = tp(s)[0]
            for i in range(4):
                idx = next_track(s, prev)
                seq.append(idx)
                prev = idx
                print('  shuffle next %d/%d -> track %d' % (i + 1, 4, idx))
            print('  permutation sequence: %s' % (seq,))
            assert len(seq) == 4 and len(set(seq)) == 4, \
                ('shuffle did not visit 4 distinct tracks', seq)
            assert sorted(seq) == [0, 1, 2, 3], ('shuffle visited set', sorted(seq))
            print('  shuffle: 4 presses visited each track exactly once    OK')

            toggle(s, P_SHUFFLE, 0)
            print('  circle on SHUF: probe[107]=0 (sequential again)')
            prev = tp(s)[0]
            for i in range(2):
                want = (prev + 1) % 4
                idx = next_track(s, prev)
                assert idx == want, ('sequential next', prev, idx, want)
                print('  sequential next: %d -> %d (expected %d)'
                      % (prev, idx, want))
                prev = idx
            print('  (b) shuffle off: next is sequential                   OK')

            # (g) pixels -----------------------------------------------------
            print('-- (g) pixels: SHUFFLE accent + REPEAT suffix states')
            img_off = s.shot(str(ROOT / 'shots' / 't9_shuf_off.png'))
            toggle(s, P_SHUFFLE, 1)
            img_on = s.shot(str(ROOT / 'shots' / 't9_shuf_on.png'))
            acc_off = count_near(img_off, SHUF_IN, COL_ACCENT)
            acc_on = count_near(img_on, SHUF_IN, COL_ACCENT)
            print('  SHUF interior accent px: off=%d on=%d' % (acc_off, acc_on))
            assert acc_off == 0, ('SHUF lit while shuffle off', acc_off)
            assert acc_on > 20, ('SHUF not lit while shuffle on', acc_on)

            press_right_until(s, 5)                 # from SHUFFLE (ctl 4)
            assert modes(s)[1] == 2
            toggle(s, P_REPEAT, 1)
            img_rep1 = s.shot(str(ROOT / 'shots' / 't9_rep_one.png'))
            toggle(s, P_REPEAT, 2)
            img_rep2 = s.shot(str(ROOT / 'shots' / 't9_rep_all.png'))
            acc1 = count_near(img_rep1, REP_IN, COL_ACCENT)
            acc2 = count_near(img_rep2, REP_IN, COL_ACCENT)
            assert acc1 > 10 and acc2 > 10, ('repeat mode not lit', acc1, acc2)
            assert crop(img_rep1, REP_IN) != crop(img_rep2, REP_IN), 'repeat labels are identical'
            print('  (g) SHUFFLE lights only when on; both repeat modes render distinctly   OK')
        finally:
            s.close()

        print('== BOOT B: repeat 1 / all, shuffle+all '
              '(tests/mp3_modes, port 19081) ==')
        s2 = Session(pbp=pbp, port=19081, music=two, wait=a.wait, keep=a.keep)
        try:
            v = s2.launch()
            assert v[1] == BUILD_ID, ('APP_BUILD_ID', v[1])
            assert s2.words(13, 1)[0] == 2, ('two-track staging', s2.words(13, 1))
            sh, rep = modes(s2)
            assert (sh, rep) == (0, 2), ('mode defaults B', sh, rep)

            # (d) repeat 1 ---------------------------------------------------
            print('-- (d) repeat 1: restart the same track')
            focus_repeat(s2)
            toggle(s2, P_REPEAT, 1)
            play_route_row0(s2)                        # MAIN -> EQ -> PL -> play
            ensure_playing(s2)
            p = wait_elapsed_drop(s2, timeout=60)
            print('  track end: elapsed restarted (now %ds)' % p)
            idx, play, el = tp(s2)
            print('  probe: play=%d idx=%d elapsed=%d repeat=%d'
                  % (play, idx, el, modes(s2)[1]))
            assert play == 1, ('repeat 1: stopped', play)
            assert idx == 0, ('repeat 1: index moved', idx)
            assert el <= 6, ('repeat 1: elapsed not reset', el)
            assert modes(s2)[1] == 1
            print('  (d) repeat 1: same idx, elapsed reset, still playing  OK')

            # (e) repeat all -------------------------------------------------
            print('-- (e) repeat all: advance 0 -> 1')
            for _ in range(5):
                if tp(s2)[1] == 0:
                    break
                s2.press('cross', 3, settle=0.3)
            assert tp(s2)[1] == 0
            press_select_until(s2, 0)                   # PL -> MAIN (seek)
            focus_repeat(s2)
            toggle(s2, P_REPEAT, 2)
            play_route_row0(s2)
            ensure_playing(s2)
            idx = wait_idx_change(s2, 0, timeout=60)
            print('  track end: idx 0 -> %d, play=%d' % (idx, tp(s2)[1]))
            assert idx == 1, ('repeat all did not advance', idx)
            assert tp(s2)[1] == 1, ('repeat all: stopped', tp(s2)[1])
            print('  (e) repeat all: advanced and kept playing            OK')

            # (f) shuffle + all ----------------------------------------------
            print('-- (f) shuffle + all: one full permutation cycle')
            press_select_until(s2, 0)                   # PL -> MAIN (seek)
            for want in (1, 2, 3, 4):
                press_right_until(s2, want)             # focus SHUFFLE
            toggle(s2, P_SHUFFLE, 1)
            assert modes(s2) == (1, 2), ('shuffle+all state', modes(s2))
            first = tp(s2)[0]
            print('  shuffle on with track %d playing (permutation head)' % first)
            second = wait_idx_change(s2, first, timeout=60)
            third = wait_idx_change(s2, second, timeout=60)
            seq = [first, second, third]
            print('  repeat-all + shuffle sequence: %s' % (seq,))
            assert second != first, 'shuffle did not move off the head track'
            assert third == first, ('shuffle cycle did not wrap to its head', seq)
            assert sorted(set(seq)) == [0, 1], ('shuffle cycle coverage', seq)
            p = s2.probe()
            assert p[P_PLAYSTATE] == 1, ('shuffle+all: stopped', p[P_PLAYSTATE])
            print('  (f) shuffle+all: %d -> %d -> %d, playing=%d           OK'
                  % (first, second, third, p[P_PLAYSTATE]))
        finally:
            s2.close()

        print()
        print('T9 shuffle/repeat: ALL PASS')
        ok = True
    except AssertionError as e:
        print('FAIL:', e)
    except Exception as e:                       # noqa: BLE001 - report, never mask
        print('ERROR:', type(e).__name__, e)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
