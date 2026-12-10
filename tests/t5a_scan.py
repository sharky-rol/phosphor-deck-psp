#!/usr/bin/env python3
"""Task 5a QA — playlist scan + ID3 titles, proven on-device through the probe.

Rebuilt in Task 5b on tools/qa/lib.py (shared driver); the assertions are
unchanged.

ONE driver, THREE boots:
  (a) port 19060, no MUSIC dir  -> probe[13] == 0, status bit0 (scan_done) set,
      probe[58]/[59] (track-0 title hash/length) == 0.
  (b) port 19061, --music tests/mp3 -> probe[13] == 4 and probe[58] equals the
      FNV-32 of 'QA Singer \\u2013 Test Tone A' (UTF-8, en-dash E2 80 93) computed
      HERE, with probe[59] == its byte length. Task 8: probe[105] (tracks with a
      scan-time duration) == 4 and probe[106] (shortest duration) > 0.
  (c) port 19062, --music tests/mp3_viz -> count 1, duration ok 1, min > 0
      (viz_anim.mp3 is the Task 7 motion track; it must get a length too).

Probe words (src/probe.h): 3 status, 13 track count, 58/59 track-0 title
hash/length, 105/106 scan-time duration coverage. FNV-32 spec (identical in
src/audio.c and here):
    h = 0x811c9dc5; per byte: h ^= b; h = h * 0x01000193 (mod 2^32)

Probe-only: no screenshots and no canvas handshake — the scan is fully visible
in RAM, which is exactly the evidence this task needs.

  python tests/t5a_scan.py [--pbp build/EBOOT-PHOSPHOR.PBP]

Exit 0 = all three boots asserted green.
"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'tools' / 'qa'))
from lib import BUILD_ID, Session, fnv32, P_STATUS, P_TRACK_CNT, P_FIRST_HASH, P_FIRST_LEN, \
    P_DUR_OK, P_DUR_MIN  # noqa: E402

ST_SCAN_DONE = 1
EXPECTED_T0 = 'QA Singer \u2013 Test Tone A'   # sorted first track (01_test_tone_a.mp3)


def boot_and_probe(pbp, port, music, wait, keep):
    """Boot one emulator instance, wait for a live loop, read the probe words.

    Returns (probe[0..13], (probe[58], probe[59]), (probe[105], probe[106])) —
    read after the frame counter advanced, so 'scan done' is observed in a live
    loop.
    """
    s = Session(pbp=pbp, port=port, music=music, wait=wait, keep=keep)
    try:
        s.launch()
        low = s.words(0, 14)                       # words 0..13
        tail = (s.words(P_FIRST_HASH, 2))          # words 58..59
        dur = (s.words(P_DUR_OK, 2))               # words 105..106
        print('  magic=%08X build=%d frame=%d status=%02X count=%d t0hash=%08X t0len=%d'
              % (low[0], low[1], low[2], low[P_STATUS], low[P_TRACK_CNT],
                 tail[0], tail[1]))
        print('  duration: ok=%d min=%ds' % dur)
        return low, tail, dur
    finally:
        s.close()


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
    music_dir = ROOT / 'tests' / 'mp3'
    tracks = sorted(music_dir.glob('*.mp3'))
    if len(tracks) != 4:
        print('FAIL: tests/mp3 must hold 4 MP3s (found %d) — run bash tools/make_tests.sh'
              % len(tracks))
        return 2

    expected = EXPECTED_T0.encode('utf-8')
    want_hash = fnv32(expected)
    want_len = len(expected)
    print('expected track 0 title: %r  utf8=%s  fnv32=%08X  len=%d'
          % (EXPECTED_T0, expected.hex(), want_hash, want_len))

    ok = False
    try:
        print('== BOOT A: no MUSIC dir (port 19060) ==')
        low, tail, dur = boot_and_probe(pbp, 19060, None, a.wait, a.keep)
        print('  probe[0..13]: ' + ' '.join('%08X' % w for w in low))
        print('  probe[58..59]: %08X %08X' % tail)
        assert low[0] == 0x57514150, ('magic', hex(low[0]))
        assert low[1] == BUILD_ID, ('APP_BUILD_ID', low[1])
        assert low[P_STATUS] & ST_SCAN_DONE, ('scan_done bit clear on empty scan',
                                              hex(low[P_STATUS]))
        assert low[P_TRACK_CNT] == 0, ('empty playlist count', low[P_TRACK_CNT])
        assert tail == (0, 0), ('track-0 title hash/len should be 0', tail)
        assert dur == (0, 0), ('duration words should be 0 on an empty scan', dur)
        print('  A: count=0, scan_done=1, title hash/len=0, dur=0   OK')

        print('== BOOT B: --music tests/mp3 (port 19061) ==')
        low, tail, dur = boot_and_probe(pbp, 19061, music_dir, a.wait, a.keep)
        print('  probe[0..13]: ' + ' '.join('%08X' % w for w in low))
        print('  probe[58..59]: %08X %08X' % tail)
        print('  probe[105..106]: %08X %08X' % dur)
        assert low[0] == 0x57514150, ('magic', hex(low[0]))
        assert low[P_STATUS] & ST_SCAN_DONE, ('scan_done bit clear', hex(low[P_STATUS]))
        assert low[P_TRACK_CNT] == 4, ('playlist count', low[P_TRACK_CNT])
        assert tail[0] == want_hash, ('track-0 title FNV-32', '%08X != %08X'
                                      % (tail[0], want_hash))
        assert tail[1] == want_len, ('track-0 title byte length', tail[1])
        assert dur[0] == 4, ('tracks with a scan-time duration', dur[0])
        assert dur[1] > 0, ('shortest scan-time duration (s)', dur[1])
        print('  B: count=4, t0 hash=%08X len=%d, dur ok=4 min=%ds   OK'
              % (tail[0], tail[1], dur[1]))

        viz_dir = ROOT / 'tests' / 'mp3_viz'
        viz = sorted(viz_dir.glob('*.mp3'))
        if not viz:
            print('FAIL: tests/mp3_viz must hold viz_anim.mp3 — run '
                  'python tools/make_viz_test.py')
            return 2
        print('== BOOT C: --music tests/mp3_viz (port 19062) ==')
        low, tail, dur = boot_and_probe(pbp, 19062, viz_dir, a.wait, a.keep)
        print('  probe[105..106]: %08X %08X' % dur)
        assert low[0] == 0x57514150, ('magic', hex(low[0]))
        assert low[P_TRACK_CNT] == 1, ('viz playlist count', low[P_TRACK_CNT])
        assert dur[0] == 1, ('viz_anim.mp3 must get a scan-time duration', dur[0])
        assert dur[1] > 0, ('viz_anim.mp3 shortest duration (s)', dur[1])
        print('  C: count=1, dur ok=1 min=%ds   OK' % dur[1])

        print()
        print('T5a scan/id3: ALL PASS')
        ok = True
    except AssertionError as e:
        print('FAIL:', e)
    except Exception as e:                       # noqa: BLE001 - report, never mask
        print('ERROR:', type(e).__name__, e)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
