#!/usr/bin/env python3
r"""Winamp-PSP QA boot. Launches PPSSPP 1.20.4 with the debugger on, stages a
memstick (PSP/GAME/WINAMP/EBOOT.PBP + optional MUSIC/*.mp3), waits for the app
loop to be live, then injects presses, waits, grabs a frame and/or reads probe
words — in that order.

Usage:
  python tools/qa/boot_qa.py --pbp build/EBOOT-PHOSPHOR.PBP [--port 19000]
      [--music tests/mp3] [--wait 6]
      [--press circle:3] [--press select:1]...   # injected in order
      [--wait2 6]                                # sleep AFTER the presses
      [--shot shots/t1.png]                      # RAM-canvas frame grab
      [--shot-vram shots/t1_vram.png]            # legacy direct VRAM read
      [--probe 0x0 8] [--keep]

ORDER (Task 5b): press -> sleep(--wait2) -> shot -> probe. The old order ran the
shot before the presses, which made "play, wait 6 s, capture" impossible.

--shot uses the canvas handshake (probe words 53..57, same protocol as
lib.Session.shot); --shot-vram keeps the old direct VRAM read as a fallback
(PPSSPP 1.20.4's D3D11 backend serves a stale snapshot there).

Exit code 0 = all requested checks ran; asserts live in the CALLER (the task's
test script) — this tool only gathers evidence and prints it.
"""
import argparse
import struct
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from lib import Session, PROBE_BASE               # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pbp', required=True)
    ap.add_argument('--port', type=int, default=19000)
    ap.add_argument('--music', default=None)
    ap.add_argument('--wait', type=float, default=6.0)
    ap.add_argument('--press', action='append', default=[])
    ap.add_argument('--wait2', type=float, default=0.0)
    ap.add_argument('--shot', default=None)
    ap.add_argument('--shot-vram', default=None)
    ap.add_argument('--probe', nargs=2, metavar=('OFF', 'NWORDS'), default=None)
    ap.add_argument('--keep', action='store_true')
    a = ap.parse_args()

    pbp = Path(a.pbp).resolve()
    if not pbp.is_file():
        print('FAIL: pbp missing:', pbp)
        return 2

    s = Session(pbp=pbp, port=a.port, music=a.music, wait=a.wait, keep=a.keep)
    rc = 0
    try:
        s.launch()
        for p in a.press:
            name, n = p.split(':')
            s.press(name, int(n))
            time.sleep(0.4)
            print('pressed:', p)
        if a.wait2 > 0:
            print('wait2: %.1fs after the last press' % a.wait2)
            time.sleep(a.wait2)
        if a.shot:
            s.shot(a.shot)
        if a.shot_vram:
            s.shot_vram(a.shot_vram)
        if a.probe:
            # OFF is a BYTE offset from PROBE_BASE (so 0x24 4 = words 36,37,
            # the plan's convention). Session.words() takes word indices.
            off, n = int(a.probe[0], 0), int(a.probe[1])
            data = s.read_bytes(PROBE_BASE + off, n * 4)
            words = struct.unpack('<%dI' % n, data)
            print('probe[off=%s n=%d]:' % (a.probe[0], n),
                  ' '.join('%08X' % w for w in words))
    except AssertionError as e:
        print('FAIL:', e)
        rc = 1
    except Exception as e:                       # noqa: BLE001 - report, never mask
        print('ERROR:', type(e).__name__, e)
        rc = 1
    finally:
        s.close()
    return rc


if __name__ == '__main__':
    sys.exit(main())
