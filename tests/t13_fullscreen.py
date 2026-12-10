#!/usr/bin/env python3
"""Verify taller spectrum, real L+R gestures and fullscreen audio reactivity."""
import argparse
import sys
import time
from pathlib import Path
from PIL import ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools' / 'qa'))
from lib import Session, P_TRACK_IDX, P_PLAYSTATE, P_AUDIO_OK, P_AUDIO_ERR
from wsdbg import send

MODE, PRESET, STEPS, ENERGY, RENDER_US = range(114, 119)


def val(s, word):
    return s.words(word, 1)[0]


def wait(s, word, want, seconds=4):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if val(s, word) == want:
            return
        time.sleep(0.055)
    raise AssertionError((word, val(s, word), want))


def buttons(s, **state):
    send(s.s, {'event': 'input.buttons.send', 'buttons': state})


def press(s, key, word, want):
    for _ in range(6):
        if val(s, word) == want:
            return
        s.press(key, 3, settle=0.15)
    wait(s, word, want, 0.3)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pbp', default=str(ROOT / 'build' / 'EBOOT-PHOSPHOR.PBP'))
    p.add_argument('--port', type=int, default=19103)
    p.add_argument('--keep', action='store_true')
    a = p.parse_args()
    s = Session(pbp=a.pbp, music_files=[ROOT / 'tests' / 'mp3_viz' / 'viz_anim.mp3',
                                         ROOT / 'tests' / 'mp3' / '02_test_tone_b.mp3'],
                port=a.port, keep=a.keep)
    try:
        s.launch()
        shots = ROOT / 'shots'
        still = s.shot(str(shots / 't13_player.png'))
        assert still.getpixel((4, 74))[:3] == (58, 56, 80), 'missing 42 px spectrum bottom bevel'
        assert still.getpixel((120, 152))[:3] == (5, 7, 5), 'main/EQ seam was not moved'
        press(s, 'ltrigger', P_TRACK_IDX, 1)  # previous from stopped wraps to the long fixture
        wait(s, P_PLAYSTATE, 1)
        idx = val(s, P_TRACK_IDX)
        before = val(s, P_AUDIO_OK)
        # Simultaneous hold, then re-press only one side while the other stays held.
        buttons(s, ltrigger=True, rtrigger=True)
        wait(s, MODE, 1)
        time.sleep(0.30)
        assert val(s, MODE) == 1 and val(s, P_TRACK_IDX) == idx
        buttons(s, rtrigger=False)
        time.sleep(0.10)
        buttons(s, rtrigger=True)
        time.sleep(0.10)
        assert val(s, MODE) == 1 and val(s, P_TRACK_IDX) == idx
        buttons(s, ltrigger=False, rtrigger=False)
        first = s.shot(str(shots / 't13_vortex.png'))
        time.sleep(0.25)
        assert val(s, ENERGY) > 0, 'fullscreen is not reacting to playback'
        steps = val(s, STEPS)
        second = s.shot(str(shots / 't13_vortex_b.png'))
        assert val(s, STEPS) > steps
        assert first.getpixel((120, 152))[:3] != (5, 7, 5), 'fullscreen still shows player'
        diff = ImageChops.difference(first.convert('RGB'), second.convert('RGB'))
        assert sum(sum(c.histogram()[19:]) for c in diff.split()) > 400, 'fullscreen did not animate'
        for mode, name in ((1, 'mirror'), (2, 'kaleidoscope')):
            press(s, 'right', PRESET, mode)
            time.sleep(0.36)
            s.shot(str(shots / ('t13_' + name + '.png')))
        press(s, 'circle', P_PLAYSTATE, 2)
        wait(s, ENERGY, 0)
        press(s, 'circle', P_PLAYSTATE, 1)
        assert val(s, P_AUDIO_OK) > before and val(s, P_AUDIO_ERR) == 0
        # A peak can include PSP audio thread preemption. Measure sustained
        # visual progress and continuity instead of assuming every step is on time.
        start = val(s, STEPS)
        audio = val(s, P_AUDIO_OK)
        time.sleep(1.05)
        made = val(s, STEPS) - start
        queued = val(s, P_AUDIO_OK) - audio
        assert 10 <= made <= 37, ('fullscreen sustained updates', made)
        assert queued >= 7 and val(s, 110) == 0, ('audio starvation in fullscreen', queued, val(s, 110))
        print('  fullscreen sample: %d visual updates, %d audio blocks; peak render %d us' % (made, queued, val(s, RENDER_US)))
        # Exit from a staggered chord (L first); no previous/next side effect.
        idx = val(s, P_TRACK_IDX)
        buttons(s, ltrigger=True)
        time.sleep(0.038)
        buttons(s, rtrigger=True)
        wait(s, MODE, 0)
        buttons(s, ltrigger=False, rtrigger=False)
        assert val(s, P_TRACK_IDX) == idx
        press(s, 'rtrigger', P_TRACK_IDX, (idx + 1) % 2)
        assert val(s, MODE) == 0
        print('PASS: 42px spectrum, simultaneous/staggered chord, held lockout, solo next, all presets, reactive pause, continuing audio')
    finally:
        s.close()


if __name__ == '__main__':
    main()
