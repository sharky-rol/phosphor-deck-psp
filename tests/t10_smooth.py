#!/usr/bin/env python3
"""Build 21 QA — 26 s smooth-playback regression: no underruns, no audio gap.

Why this test exists: the pre-build-18 audio path reserved ONE 1024-frame
(23 ms) SRC chunk and started output after only ~23 ms of ring prebuffer, so any
real Memory Stick stall longer than 23 ms starved the driver and the user heard
a stutter (PPSSPP's host file cache hides it). Build 18 raised the chunk to 4096
frames (93 ms) and prebuffered three chunks (~280 ms); build 19 keeps the chunk,
raises the prebuffer to five chunks (~465 ms), puts the audio + decode threads at
priority 0x1F above the frame-capped (60 fps) main thread at 0x20. src/audio.c
publishes what used to be invisible:

  probe [110]  underruns — every output-gate hit with less than one chunk queued
  probe [111]  minimum ring occupancy in frames seen at that gate (reset on
               play/stop/seek/track change; RING_FRAMES = "no sample yet")
  probe [112]  maximum gap in microseconds between two consecutive
               sceAudioSRCOutputBlocking calls while playing (build 19) — the
               scheduler/ring stall fingerprint; nominal is one chunk = 92.9 ms

The test boots the standard generated library (tests/mp3, four tracks), turns
REPEAT ALL on through the real UI so playback keeps running past the 10 s track,
plays row 0 and watches the probe for 26 s:

  1. probe[110] == 0 at every sample (no starvation)
  2. probe[111] >= OUT_FRAMES (4096): at least one chunk of headroom was always
     queued when the audio thread asked for a block — the margin that a real
     card read has to fit into
  3. probe[111] <= RING_FRAMES (it is an occupancy, never more than the ring)
  4. probe[7] (audio API error) == 0
  5. probe[112] < 150000 us: the audio thread was never more than 150 ms away
     from its next output call, i.e. it never lost the scheduler for longer
     than the driver could cover (build 19 gate)
  6. ring occupancy probe[5] stays > 0: a track end flushes the ring (documented
     < 1 s), so a zero sample is only accepted when it is explained by a track
     change (index moved, or elapsed restarted) next to it, and never twice in a
     row
  7. the output-call rate probe[6] matches the 4096-frame cadence
     (44100 / 4096 = 10.77 blocks/s; accepted band 8.5..14), which also proves
     the deepened chunk really is what the driver is running

Usage: python tests/t10_smooth.py [--pbp build/EBOOT-PHOSPHOR.PBP] [--port 19100]
Exit 0 = every assert passed.
"""
import argparse
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'tools' / 'qa'))
from lib import (BUILD_ID, Session,                                 # noqa: E402
                 P_RINGOCC, P_AUDIO_OK, P_AUDIO_ERR, P_TRACK_IDX, P_PLAYSTATE,
                 P_ELAPSED, P_WIN, P_CTL, P_UNDERRUNS, P_MINOCC, P_AUD_GAP,
                 P_REPEAT, P_SHUFFLE)

WIN_MAIN, WIN_EQ, WIN_PL = 0, 1, 2
CTL_REPEAT = 5                     # MAIN focus order: seek, VOL, BAL, <<, >>, SHUF, REP
OUT_FRAMES = 4096                  # src/audio.c chunk (frames/channel)
RING_FRAMES = 65536                # src/audio.c ring capacity (frames/channel)
BLOCK_RATE = 44100.0 / OUT_FRAMES  # 10.77 output calls per second
MAX_GAP_US = 150000                # build 19: audio-call gap gate (150 ms)
WINDOW_S = 26.0
SAMPLE_S = 0.4


def probe(s):
    return s.probe(0, 113)          # through the build-19 words


def set_repeat_all(s):
    """Real UI: walk MAIN focus to the REP control (ctl 5) and circle twice.

    PPSSPP drops injected presses under load, so every press is confirmed
    through the probe and re-injected (the t5/t6/t9 discipline) — one bare press
    that vanishes is a flake, not a product bug."""
    for _ in range(60):
        p = probe(s)
        if p[P_WIN] == WIN_MAIN and p[P_CTL] == CTL_REPEAT:
            break
        if p[P_WIN] != WIN_MAIN:
            s.press('select', 1, settle=0.3)      # cycle back toward MAIN
        else:
            s.press('right', 1, settle=0.3)       # ctl wraps 5 -> 0
    p = probe(s)
    assert (p[P_WIN], p[P_CTL]) == (WIN_MAIN, CTL_REPEAT), \
        ('repeat control focus', p[P_WIN], p[P_CTL])
    for want in (1, 2):
        for _ in range(4):
            s.press('circle', 1, settle=0.45)
            w = s.words(P_REPEAT, 1)[0]
            if w == want:
                break
            time.sleep(0.3)
        assert s.words(P_REPEAT, 1)[0] == want, \
            ('repeat cycle', want, s.words(P_REPEAT, 1)[0])
    print('  repeat via UI: MAIN/5 confirmed, circle x2 -> probe[108] = 2   OK')


def play_route_row0(s):
    """SELECT to the playlist window (row 0 focused) and circle to play."""
    for _ in range(24):
        if probe(s)[P_WIN] == WIN_PL:
            break
        s.press('select', 1, settle=0.4)
    assert probe(s)[P_WIN] == WIN_PL, ('play route: focus never reached PLAYLIST',
                                       probe(s)[P_WIN])
    for _ in range(3):
        s.press('circle', 1, settle=0.5)
        time.sleep(0.6)
        if probe(s)[P_PLAYSTATE] == 1:
            return
        print('  (play press dropped, re-injecting circle)')
    raise AssertionError('playback never started (probe[18] != 1)')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pbp', default=str(ROOT / 'build' / 'EBOOT-PHOSPHOR.PBP'))
    ap.add_argument('--port', type=int, default=19100)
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

    ok = False
    s = Session(pbp=pbp, port=a.port, music=music, wait=a.wait, keep=a.keep)
    try:
        v = s.launch()
        assert v[1] == BUILD_ID, ('APP_BUILD_ID', v[1])
        print('  build id = %d' % v[1])
        p = probe(s)
        assert p[13] == 4, ('expected the four QA tracks', p[13])
        assert (p[P_SHUFFLE], p[P_REPEAT]) == (0, 2), ('mode defaults',
                                                      p[P_SHUFFLE], p[P_REPEAT])
        assert p[P_UNDERRUNS] == 0, ('underruns before playback', p[P_UNDERRUNS])
        assert p[P_MINOCC] <= RING_FRAMES, ('min occupancy at boot', p[P_MINOCC])

        set_repeat_all(s)
        play_route_row0(s)
        # let the startup prebuffer flush through and confirm the first blocks
        t0 = time.time()
        while time.time() - t0 < 12:
            p = probe(s)
            if p[P_PLAYSTATE] == 1 and p[P_AUDIO_OK] >= 3:
                break
            time.sleep(0.3)
        assert p[P_PLAYSTATE] == 1, ('not playing', p[P_PLAYSTATE])
        assert p[P_AUDIO_OK] >= 3, ('audio thread produced no blocks', p[P_AUDIO_OK])
        print('  playing idx=%d, %d output calls live, starting the 26 s window'
              % (p[P_TRACK_IDX], p[P_AUDIO_OK]))

        samples = []
        t0 = time.time()
        while time.time() - t0 < WINDOW_S:
            p = probe(s)
            samples.append(dict(t=round(time.time() - t0, 1),
                                idx=p[P_TRACK_IDX], play=p[P_PLAYSTATE],
                                ring=p[P_RINGOCC], ok=p[P_AUDIO_OK],
                                err=p[P_AUDIO_ERR], under=p[P_UNDERRUNS],
                                minocc=p[P_MINOCC], gap=p[P_AUD_GAP],
                                el=p[P_ELAPSED]))
            time.sleep(SAMPLE_S)
        for x in samples:
            print('  t=%4.1fs play=%d idx=%d el=%-2d ring=%-5d ok=%-4d err=%d '
                  'underrun=%d minocc=%d gap=%d us'
                  % (x['t'], x['play'], x['idx'], x['el'], x['ring'], x['ok'],
                     x['err'], x['under'], x['minocc'], x['gap']))

        assert len(samples) >= 40, ('too few samples', len(samples))
        # 1. no starvation, anywhere in the window
        bad = [x for x in samples if x['under'] != 0]
        assert not bad, ('underruns during smooth playback', bad[0])
        # 2/3. the gate always had at least a chunk queued, and never more ring
        # than the ring can hold
        low = min(x['minocc'] for x in samples)
        high = max(x['minocc'] for x in samples)
        assert low >= OUT_FRAMES, ('ring headroom fell below one chunk', low)
        assert high <= RING_FRAMES, ('min occupancy above ring capacity', high)
        # 4. no audio API errors
        assert all(x['err'] == 0 for x in samples), \
            ('audio API error', [x for x in samples if x['err']][0])
        # 5. build 19: the audio thread never lost the CPU/ring for longer than
        # the driver queue could cover. Nominal call spacing is one chunk
        # (92.9 ms), so the gate is 150 ms; a starved or descheduled audio
        # thread shows up here even when the ring still had a chunk in it.
        gap_max = max(x['gap'] for x in samples)
        assert gap_max < MAX_GAP_US, \
            ('audio-call gap too long (scheduler/ring stall)', gap_max,
             'us >=', MAX_GAP_US)
        # 6. ring occupancy stays fed; a track-end flush is the only excuse
        zeros = [i for i, x in enumerate(samples) if x['ring'] == 0]
        unexplained = []
        for i in zeros:
            prev = samples[i - 1] if i else None
            nxt = samples[i + 1] if i + 1 < len(samples) else None
            changed = [y for y in (prev, nxt)
                       if y is not None and (y['idx'] != samples[i]['idx']
                                             or y['el'] < samples[i]['el'])]
            if not changed:
                unexplained.append(samples[i])
        assert not unexplained, ('ring drained with no track change', unexplained[0])
        consec = [i for i in zeros if i + 1 < len(samples) and samples[i + 1]['ring'] == 0]
        assert not consec, ('ring empty for >= 2 consecutive samples', consec)
        # 7. the driver really is running the 4096-frame chunk
        span = samples[-1]['t'] - samples[0]['t']
        rate = (samples[-1]['ok'] - samples[0]['ok']) / span if span > 0 else 0.0
        assert 8.5 <= rate <= 14.0, \
            ('output-call rate is not the 4096-frame cadence', round(rate, 2),
             round(BLOCK_RATE, 2))
        assert samples[-1]['play'] == 1, ('playback stopped during the window',
                                          samples[-1]['play'])

        print('  window %.0fs / %d samples: underruns 0, min headroom %d frames '
              '(%.0f ms), max audio gap %d us (< %d), output rate %.2f blocks/s '
              '(chunk cadence %.2f), ring zeros %d (all at track ends), err 0   OK'
              % (WINDOW_S, len(samples), low, low * 1000.0 / 44100.0, gap_max,
                 MAX_GAP_US, rate, BLOCK_RATE, len(zeros)))
        ok = True
    except AssertionError as e:
        print('FAIL:', e)
    except Exception as e:                       # noqa: BLE001 - report, never mask
        print('ERROR:', type(e).__name__, e)
    finally:
        s.close()

    if ok:
        print()
        print('T10 smooth playback: ALL PASS')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
