#!/usr/bin/env python3
"""PPSSPP: browse all tracks, follow shuffle at track end, toggle repeat."""
import argparse
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools' / 'qa'))
from lib import Session, P_WIN, P_CTL, P_PLAYSTATE, P_TRACK_IDX, P_REPEAT, P_SHUFFLE, P_TOTAL, P_PL_TOP

ROWS = 20
COUNT = 30


def value(s, word):
    return s.words(word, 1)[0]


def press_until(s, key, word, want):
    for _ in range(7):
        if value(s, word) == want:
            return
        s.press(key, 3, settle=0.11)
    actual = value(s, word)
    assert actual == want, (key, 'probe', word, 'expected', want, 'got', actual)


def track_end(s, before):
    # The fixture ends within 10 seconds. Seeking forward lets the real
    # decoder EOF drive the automatic shuffle path without a 5-minute run.
    deadline = time.monotonic() + 16
    while time.monotonic() < deadline:
        idx = value(s, P_TRACK_IDX)
        if idx != before:
            return idx
        if value(s, P_TOTAL) > 0:
            s.press('triangle', 3, settle=0.24)
        else:
            time.sleep(0.08)
    raise AssertionError(('automatic track end never advanced', before))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--pbp', default=str(ROOT / 'build' / 'EBOOT-PHOSPHOR.PBP'))
    ap.add_argument('--port', type=int, default=19102)
    ap.add_argument('--keep', action='store_true')
    args = ap.parse_args()
    audio = ROOT / 'tests' / 'mp3' / '01_test_tone_a.mp3'
    with tempfile.TemporaryDirectory(prefix='playlist-qa-', dir=ROOT / 'build') as d:
        for i in range(COUNT):
            shutil.copyfile(audio, Path(d) / ('%02d.mp3' % i))
        s = Session(pbp=args.pbp, port=args.port, music=d, wait=6.0, keep=args.keep)
        try:
            s.launch()
            assert value(s, 13) == COUNT
            press_until(s, 'select', P_WIN, 1)
            press_until(s, 'select', P_WIN, 2)
            for i in range(1, COUNT):
                press_until(s, 'down', P_CTL, i)
            assert value(s, P_PL_TOP) == COUNT - ROWS
            press_until(s, 'circle', P_TRACK_IDX, COUNT - 1)
            press_until(s, 'cross', P_PLAYSTATE, 0)
            for i in reversed(range(COUNT - 1)):
                press_until(s, 'up', P_CTL, i)
            assert value(s, P_PL_TOP) == 0
            print('PASS: Down and Up scroll the entire playlist; Circle plays the absolute index')
            press_until(s, 'select', P_WIN, 0)
            assert value(s, P_REPEAT) == 2, 'repeat should default to ALL'
            press_until(s, 'left', P_CTL, 5)
            for mode in (1, 2, 1, 2):
                press_until(s, 'circle', P_REPEAT, mode)
            print('PASS: Repeat is strictly ALL -> 1 -> ALL')
            press_until(s, 'left', P_CTL, 4)
            press_until(s, 'circle', P_SHUFFLE, 1)
            press_until(s, 'select', P_WIN, 1)
            press_until(s, 'select', P_WIN, 2)
            press_until(s, 'circle', P_TRACK_IDX, 0)
            press_until(s, 'select', P_WIN, 0)
            idx = 0
            for _ in range(ROWS):
                prev = idx
                idx = track_end(s, prev)
                deadline = time.monotonic() + 1.0
                want_top = max(0, idx - ROWS + 1)
                while value(s, P_PL_TOP) != want_top and time.monotonic() < deadline:
                    time.sleep(0.03)
                assert value(s, P_PL_TOP) == want_top, ('shuffle viewport', idx, value(s, P_PL_TOP), want_top)
                if idx >= ROWS:
                    break
            else:
                raise AssertionError('shuffle never started a track outside the first page')
            shot = Path(ROOT / 'shots' / 't12_shuffle_follow.png')
            img = s.shot(str(shot))
            assert img.getpixel((246, 20 + 19 * 12 + 10))[:3] == (232, 240, 232), 'now-playing band is not on the visible last row'
            press_until(s, 'select', P_WIN, 1)
            press_until(s, 'select', P_WIN, 2)
            assert value(s, P_CTL) == idx, ('selection should follow the shuffled track', idx)
            press_until(s, 'up', P_CTL, idx - 1)
            time.sleep(0.3)
            assert value(s, P_CTL) == idx - 1, 'manual browsing must not snap back each frame'
            print('PASS: automatic shuffle advances from %d to %d and scrolls the off-screen track into view' % (prev + 1, idx + 1))
        finally:
            s.close()


if __name__ == '__main__':
    main()
