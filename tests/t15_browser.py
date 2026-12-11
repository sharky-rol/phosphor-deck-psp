#!/usr/bin/env python3
"""Browse real subdirectories, add a track, and keep decoding the current song."""
import argparse
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools' / 'qa'))
from lib import (Session, P_WIN, P_CTL, P_PLAYSTATE, P_TRACK_IDX, P_AUDIO_OK,
                 P_TRACK_CNT, P_ELAPSED, P_TOTAL, P_TITLE_HASH, P_DECODED, fnv32)
from t12_playlist import press_until, value

ACTIVE, DEPTH, CURSOR, COUNT, RESULT = range(124, 129)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pbp', default=str(ROOT / 'build' / 'EBOOT-PHOSPHOR.PBP'))
    p.add_argument('--port', type=int, default=19129)
    p.add_argument('--keep', action='store_true')
    args = p.parse_args()
    s = Session(pbp=args.pbp, port=args.port, keep=args.keep,
                music_files=[ROOT / 'tests' / 'mp3_viz' / 'viz_anim.mp3'])
    try:
        s.launch()
        stick = s.run / 'ppsspp' / 'memstick'
        deep = stick / 'MUSIC' / 'Albums' / 'Mixes'
        deep.mkdir(parents=True)
        tone = ROOT / 'tests' / 'mp3' / '02_test_tone_b.mp3'
        song = deep / 'Nested Track.MP3'
        shutil.copyfile(tone, song)
        (deep / 'readme.txt').write_text('not a track', encoding='ascii')
        assert value(s, P_TRACK_CNT) == 1
        press_until(s, 'circle', P_PLAYSTATE, 1)
        deadline = time.monotonic() + 8
        while value(s, P_ELAPSED) < 2 and time.monotonic() < deadline:
            time.sleep(.15)
        before_time = value(s, P_ELAPSED)
        before_audio = value(s, P_AUDIO_OK)
        assert before_time >= 2 and before_audio > 0
        press_until(s, 'start', P_WIN, 3)
        # A first Right goes to Remove; keep old menu slots stable.
        for i in range(1, 5):
            press_until(s, 'right', P_CTL, i)
        press_until(s, 'circle', ACTIVE, 1)
        assert (value(s, DEPTH), value(s, COUNT), value(s, CURSOR)) == (1, 2, 0)
        press_until(s, 'circle', DEPTH, 2)
        press_until(s, 'circle', DEPTH, 3)
        assert value(s, COUNT) == 1, 'non-audio files must be hidden'
        s.shot(str(ROOT / 'shots' / 't15_browser.png'))
        press_until(s, 'circle', P_TRACK_CNT, 2)
        assert value(s, RESULT) == 1, 'append success'
        press_until(s, 'circle', RESULT, 2)
        assert value(s, P_TRACK_CNT) == 2, 'duplicate was appended'
        assert (value(s, P_PLAYSTATE), value(s, P_TRACK_IDX)) == (1, 0)
        assert value(s, P_ELAPSED) >= before_time and value(s, P_AUDIO_OK) > before_audio
        for i in (2, 1, 0):
            press_until(s, 'cross', DEPTH, i)
        press_until(s, 'cross', ACTIVE, 0)
        assert value(s, P_PLAYSTATE) == 1 and value(s, P_WIN) == 0
        # R starts the appended track. Prove a decoder opened it, not just a list row.
        before_frames = value(s, P_DECODED)
        press_until(s, 'rtrigger', P_TRACK_IDX, 1)
        assert value(s, P_TITLE_HASH) == fnv32('QA Singer – Test Tone B'.encode())
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            if value(s, P_TOTAL) > 0 and value(s, P_DECODED) > before_frames + 5:
                break
            time.sleep(.12)
        else:
            raise AssertionError(('nested file never decoded', value(s, P_PLAYSTATE),
                                  value(s, P_TOTAL), value(s, P_DECODED), before_frames))
        assert value(s, P_PLAYSTATE) == 1
        assert song.read_bytes() == tone.read_bytes()
        print('T15: nested browse, MP3 filter, append and duplicate handling, back navigation and uninterrupted playback PASS')
    finally:
        s.close()


if __name__ == '__main__':
    main()
