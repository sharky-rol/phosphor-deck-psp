#!/usr/bin/env python3
"""Exercise cruise, real Memory Stick persistence, and paused cold boot."""
import argparse
import hashlib
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools' / 'qa')]
from lib import Session, P_PLAYSTATE, P_TRACK_IDX, P_ELAPSED, P_AUDIO_OK, P_TOTAL, P_CTL, P_WIN
from t13_fullscreen import MODE, PRESET, buttons, press, val, wait

CRUISE, BLEND, RESTORED, SAVES, TITLE = range(119, 124)
GAIN0, SHUFFLE, REPEAT = 21, 107, 108
CONFIG = 'PSP/SYSTEM/WINAMPPSP'
MUSIC = [ROOT / 'tests/mp3/02_test_tone_b.mp3', ROOT / 'tests/mp3_viz/viz_anim.mp3']


def fullscreen(s, mode):
    buttons(s, ltrigger=True, rtrigger=True)
    try:
        wait(s, MODE, mode)
    finally:
        buttons(s, ltrigger=False, rtrigger=False)
        time.sleep(0.10)


def cold_launch(s, directory=None):
    if directory is None:
        s.launch()
    else:
        s.launch(session_seed=directory)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--pbp', default=str(ROOT / 'build/EBOOT-PHOSPHOR.PBP'))
    ap.add_argument('--port', type=int, default=19105)
    ap.add_argument('--keep', action='store_true')
    a = ap.parse_args()
    snapshot = ROOT / 'build' / 't14-session'
    snapshot.mkdir(parents=True, exist_ok=True)
    for p in snapshot.glob('SESSION*.BIN'):
        p.unlink()
    s = Session(a.pbp, a.port, music_files=MUSIC, keep=a.keep)
    try:
        cold_launch(s)
        assert val(s, CRUISE) == 1, 'Cruise should be on by default'
        assert val(s, RESTORED) == 0
        press(s, 'ltrigger', P_TRACK_IDX, 1)  # wraps to the thirty-second fixture
        wait(s, P_PLAYSTATE, 1)
        fullscreen(s, 1)
        assert val(s, TITLE) > 0, 'no now-playing title at fullscreen entry'
        t = time.monotonic()
        while val(s, PRESET) == 0 and time.monotonic() - t < 26:
            time.sleep(0.12)
        dt = time.monotonic() - t
        assert 14 < dt < 26 and val(s, PRESET) == 1, ('automatic cruise never fired', dt)
        assert val(s, BLEND) > 0, 'cruise cut instead of blending'
        # Observe an intermediate alpha and continuing audio, not just endpoints.
        alphas = []
        until = time.monotonic() + 2.0
        before = val(s, P_AUDIO_OK)
        while time.monotonic() < until:
            blend = val(s, BLEND)
            if not blend:
                break
            alphas.append(blend)
            time.sleep(0.055)
        assert len(set(alphas)) >= 3 and alphas == sorted(alphas, reverse=True), alphas
        assert val(s, P_AUDIO_OK) > before and val(s, 110) == 0
        wait(s, BLEND, 0)
        press(s, 'right', PRESET, 2)
        press(s, 'up', CRUISE, 0)
        fullscreen(s, 0)
        press(s, 'cross', P_PLAYSTATE, 0)
        press(s, 'left', P_CTL, 5)
        press(s, 'circle', REPEAT, 1)
        press(s, 'left', P_CTL, 4)
        press(s, 'circle', SHUFFLE, 1)
        press(s, 'select', P_WIN, 1)
        press(s, 'right', P_CTL, 1)
        press(s, 'up', GAIN0, 100)
        # Return to normal PLAY, start the long track again, seek then pause.
        press(s, 'select', P_WIN, 2)
        press(s, 'select', P_WIN, 0)
        press(s, 'circle', P_PLAYSTATE, 1)
        end = time.monotonic() + 4
        while val(s, P_TOTAL) < 20 and time.monotonic() < end:
            time.sleep(0.06)
        assert val(s, P_TRACK_IDX) == 1 and val(s, P_TOTAL) >= 20
        s.press('triangle', 4, settle=0.25)
        assert 9 <= val(s, P_ELAPSED) <= 15
        press(s, 'circle', P_PLAYSTATE, 2)
        bookmark = val(s, P_ELAPSED)
        end = time.monotonic() + 15
        location = s.run / 'ppsspp/memstick' / CONFIG
        while time.monotonic() < end:
            records = [(p.name, p.read_bytes()) for p in sorted(location.glob('SESSION*.BIN'))]
            if len(records) == 2 and all(len(data) == 340 for _, data in records):
                newest = max((data for _, data in records), key=lambda d: int.from_bytes(d[8:12], 'little'))
                if int.from_bytes(newest[12:16], 'little', signed=True) == bookmark:
                    break
            time.sleep(0.2)
        else:
            raise AssertionError('missing current checkpoint in the Memory Stick save slots')
        for name, data in records:
            (snapshot / name).write_bytes(data)
        print('  cruise switched preset in %.1f s; copied both actual save slots' % dt)
    finally:
        s.close()

    s = Session(a.pbp, a.port + 1, music_files=MUSIC, keep=a.keep)
    try:
        cold_launch(s, snapshot)
        assert val(s, RESTORED) == 1
        assert val(s, P_PLAYSTATE) == 2 and val(s, P_AUDIO_OK) == 0
        assert val(s, P_TRACK_IDX) == 1
        assert abs(val(s, P_ELAPSED) - bookmark) <= 1, (val(s, P_ELAPSED), bookmark)
        assert (val(s, CRUISE), val(s, PRESET), val(s, SHUFFLE), val(s, REPEAT), val(s, GAIN0)) == (0, 2, 1, 1, 100)
        press(s, 'circle', P_PLAYSTATE, 1)
        time.sleep(0.95)
        assert val(s, P_AUDIO_OK) > 0 and val(s, P_ELAPSED) >= bookmark
        fullscreen(s, 1)
        wait(s, TITLE, 0, 5)
        press(s, 'rtrigger', P_TRACK_IDX, 0)
        assert val(s, TITLE) > 0 and val(s, MODE) == 1, 'a new song must show its title again'
        print('  reboot restored custom EQ, shuffle/repeat, visual preset, cruise off and paused bookmark', bookmark)
    finally:
        s.close()

    # Newest slot deliberately damaged in a separate copy; the other survives.
    fallback = snapshot / 'fallback'
    fallback.mkdir(exist_ok=True)
    for p in fallback.glob('SESSION*.BIN'):
        p.unlink()
    records = sorted(snapshot.glob('SESSION*.BIN'), key=lambda p: int.from_bytes(p.read_bytes()[8:12], 'little'))
    assert len(records) == 2 and hashlib.sha256(records[0].read_bytes()).digest() != hashlib.sha256(records[1].read_bytes()).digest()
    shutil.copyfile(records[0], fallback / records[0].name)
    (fallback / records[1].name).write_bytes(b'torn write')
    s = Session(a.pbp, a.port + 2, music_files=[MUSIC[0]], keep=a.keep)
    try:
        cold_launch(s, fallback)
        assert val(s, RESTORED) == 1, 'older valid slot was ignored'
        assert val(s, P_PLAYSTATE) == 0 and val(s, P_AUDIO_OK) == 0, 'missing saved song must not autoplay a replacement'
    finally:
        s.close()
    print('PASS: cruise transition, manual override, paused restore, torn-save recovery and missing song')


if __name__ == '__main__':
    main()
