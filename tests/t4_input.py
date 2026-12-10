#!/usr/bin/env python3
"""Task 4 QA — input + focus, driven entirely by the PPSSPP debugger.

Rebuilt in Task 5b on tools/qa/lib.py (the shared driver). The assertions are
the Task 4 set, unchanged except where Task 5b made the transport real:

ONE boot, stepped presses, probe reads between steps (no re-boot per case):
  python tests/t4_input.py [--pbp build/EBOOT-PHOSPHOR.PBP] [--port 19040]

Button-name map — the debugger's `input.buttons.press` names, verified
on-device against probe word 16/17/51 (PPSSPP 1.20.4, 2026-12-09):
    cross, circle, triangle, square,
    up, down, left, right,
    start, select,
    ltrigger, rtrigger
(Bare 'l'/'r' and 'l1'/'r1'/'RTRIGGER' are NOT mapped by this build: they are
accepted by the debugger but produce no input, so only 'ltrigger'/'rtrigger'
work.)

Probe words read (src/probe.h): 16 focus window, 17 focus control, 18 play
state, 24 band-0 gain, 51 last action id, 52 action count.

Asserts (the plan's six, in order):
  1. boot focus = (MAIN, seek)            win=0 ctl=0
  2. SELECT: MAIN -> (EQ, preamp) -> (PL, row0) -> MAIN
  3. START opens the menu (win=3), DOWN moves the item, START closes back
  4. LEFT/RIGHT in MAIN cycles seek -> btn_eq -> btn_pl -> btn_mn -> shuffle
    -> repeat -> seek (6 controls since Task 9)
  5. RIGHT in EQ cycles all 13 controls (preamp + 10 bands + PRESETS + RESET)
    and wraps
  6. a shot with an EQ band focused carries COL_ACCENT pixels in that slider's
     rect (and not inside the neighbouring band's rect)
  7. build 14: the PRESETS button cycles factory presets (probe [109] advances,
     action id 13) and the RESET button re-applies FLAT (probe [21..30] + [33]
     all 0, probe [109] == 3, action id 14)

Transport routing without music: this boot stages NO music, so the playlist is
empty. Task 5b makes play/pause/stop real, and a real player does not start
playing an empty playlist — so the play state stays 0 while probe [51]/[52]
still prove the button reached its action. Playback with music is asserted
on-device in tests/t5_audio.py.

Exit 0 = every assert passed. Evidence (per-step probe lines, button map, shot
paths) is printed; shots/t4_focus_eq.png and shots/t4_menu.png are written.
"""
import argparse
import struct
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'tools' / 'qa'))
from lib import BUILD_ID, Session                     # noqa: E402

WIN, CTL, PLAY, GAIN0, LAST_ACT, ACT_CNT = 16, 17, 18, 21, 51, 52
# action ids (src/input.h)
A_PLAY_PAUSE, A_STOP, A_NEXT, A_PREV, A_SEEK_FWD, A_SEEK_BACK = 1, 2, 3, 4, 5, 6


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pbp', default=str(ROOT / 'build' / 'EBOOT-PHOSPHOR.PBP'))
    ap.add_argument('--port', type=int, default=19040)
    ap.add_argument('--wait', type=float, default=6.0)
    ap.add_argument('--keep', action='store_true')
    a = ap.parse_args()

    pbp = Path(a.pbp).resolve()
    if not pbp.is_file():
        print('FAIL: pbp missing:', pbp)
        return 2

    s = Session(pbp=pbp, port=a.port, wait=a.wait, keep=a.keep)
    ok = False
    try:
        v = s.launch()
        assert v[1] == BUILD_ID, ('APP_BUILD_ID', v[1])
        d = s

        print('== PHASE 1: button-name verification + action hooks ==')
        p = d.probe()
        print('  boot        win=%d ctl=%d play=%d last=%d'
              % (p[WIN], p[CTL], p[PLAY], p[LAST_ACT]))
        boot_win, boot_ctl = p[WIN], p[CTL]

        print('-- names')
        d.step('select', {WIN: 1, CTL: 0}, note='select: MAIN -> EQ(preamp)')
        d.step('right', {WIN: 1, CTL: 1}, note='right: preamp -> band0')
        d.step('down', {GAIN0: 0xFFFFFF9C}, note='down: band0 -1 dB (=-100)')
        d.step('up', {GAIN0: 0}, note='up: band0 back to 0 dB')
        d.step('start', {WIN: 3, CTL: 0}, note='start: menu opens on item 0')
        d.shot(str(ROOT / 'shots' / 't4_menu.png'))
        d.step('down', {WIN: 3, CTL: 1}, note='down: menu item 0 -> 1')
        d.step('up', {WIN: 3, CTL: 0}, note='up: menu item 1 -> 0')
        d.step('start', {WIN: 1, CTL: 1}, note='start: menu closes, focus restored')
        d.step('select', {WIN: 2, CTL: 0}, note='select: EQ -> PL(row0)')
        d.step('select', {WIN: 0, CTL: 0}, note='select: PL -> MAIN(seek)')

        # Transport routing, empty playlist: the action fires, the state stays 0.
        p0 = d.probe()
        p = d.step('circle', {PLAY: 0, LAST_ACT: A_PLAY_PAUSE},
                   note='circle: play/pause (empty playlist -> no-op)')
        assert p[ACT_CNT] == p0[ACT_CNT] + 1, ('action count did not advance', p[ACT_CNT])
        d.step('cross', {PLAY: 0, LAST_ACT: A_STOP}, note='cross: stop')
        d.step('rtrigger', {LAST_ACT: A_NEXT}, note='rtrigger: next track')
        d.step('ltrigger', {LAST_ACT: A_PREV}, note='ltrigger: previous track')
        d.step('triangle', {LAST_ACT: A_SEEK_FWD}, note='triangle: seek +10s')
        d.step('square', {LAST_ACT: A_SEEK_BACK}, note='square: seek -10s')
        d.step('left', {WIN: 0, CTL: 5}, note='left: seek -> repeat (wrap back)')
        d.step('right', {WIN: 0, CTL: 0}, note='right: repeat -> seek (wrap)')

        print('== PHASE 2: the six plan assertions ==')
        # 1 ----------------------------------------------------------------
        assert (boot_win, boot_ctl) == (0, 0), ('A1 boot focus', boot_win, boot_ctl)
        print('  A1 boot focus = (MAIN, seek)                OK')

        # 2 ----------------------------------------------------------------
        d.step('select', {WIN: 1, CTL: 0}, note='A2: MAIN->EQ preamp')
        d.step('select', {WIN: 2, CTL: 0}, note='A2: EQ->PL row0')
        d.step('select', {WIN: 0, CTL: 0}, note='A2: PL->MAIN')
        print('  A2 SELECT cycle MAIN->EQ->PL->MAIN           OK')

        # 3 ----------------------------------------------------------------
        d.step('start', {WIN: 3, CTL: 0}, note='A3: menu open')
        d.step('down', {WIN: 3, CTL: 1}, note='A3: item down')
        d.step('down', {WIN: 3, CTL: 2}, note='A3: item down')
        d.step('start', {WIN: 0, CTL: 0}, note='A3: menu closed, focus restored')
        print('  A3 START menu open/DOWN/close                OK')

        # 4 ----------------------------------------------------------------
        for want in (1, 2, 3, 4, 5, 0):
            d.step('right', {WIN: 0, CTL: want}, note='A4: MAIN ctl -> %d' % want)
        print('  A4 MAIN LEFT/RIGHT cycle 6 states, wraps     OK')

        # 5 ----------------------------------------------------------------
        d.step('select', {WIN: 1, CTL: 0}, note='A5: EQ preamp')
        img = None
        for i in range(13):
            p = d.step('right', {WIN: 1, CTL: (i + 1) % 13},
                       note='A5: EQ ctl %d -> %d' % (i, (i + 1) % 13))
            if i == 0:
                img = d.shot(str(ROOT / 'shots' / 't4_focus_eq.png'))  # band0 focused
        assert p[CTL] == 0, ('A5 wrap end', p[CTL])
        print('  A5 EQ RIGHT cycles 13 controls and wraps     OK')

        # 6 ----------------------------------------------------------------
        ACCENT = (0x33, 0xDD, 0xFF)   # COL_FOCUS cyan focus ring

        def accent_count(im, x0, y0, x1, y1, tol=12):
            n = 0
            for y in range(y0, y1):
                for x in range(x0, x1):
                    if all(abs(c - a) <= tol for c, a in zip(im.getpixel((x, y))[:3], ACCENT)):
                        n += 1
            return n

        # band0 slider rect (src/winamp.h, build 17): x=2..21, y=191..248;
        # the 1px cyan ring hugs it just outside (x 1..22, y 190..249)
        n_focus = accent_count(img, 0, 188, 23, 251)
        # band1's own interior (x=24..43) must NOT be ringed
        n_next = accent_count(img, 26, 192, 41, 248)
        assert n_focus > 40, ('A6 no accent ring on the focused EQ band', n_focus)
        assert n_next == 0, ('A6 accent leaked into the neighbour band', n_next)
        print('  A6 focus ring on EQ band0: %d accent px (neighbour band: %d)  OK'
              % (n_focus, n_next))

        # extra: hold-repeat really steps more than once
        d.step('right', {WIN: 1, CTL: 1}, note='hold test: focus band0')
        p = d.step('up', frames=60, settle=1.6, note='hold: up 60 frames')
        raw = struct.unpack('<i', struct.pack('<I', p[GAIN0]))[0]
        assert 200 <= raw <= 1200, ('hold-repeat did not accumulate', raw)
        print('  hold-repeat: 60-frame UP press -> band0 %+d dB    OK' % (raw // 100))

        # 7 ----------------------------------------------------------------
        # build 14: the EQ button row (PRESETS at ctl 11, RESET at ctl 12)
        print('== (7) build 14: PRESETS / RESET buttons ==')

        def walk_eq(ctl, tries=24):
            """RIGHT until probe[17] == ctl (press injection drops buttons)."""
            for _ in range(tries):
                q = d.probe()
                if q[WIN] == 1 and q[CTL] == ctl:
                    return q
                d.press('right', 1)
                time.sleep(0.3)
            raise AssertionError('EQ ctl %d never focused (win=%d ctl=%d)'
                                 % (ctl, q[WIN], q[CTL]))

        def circle_until(word, want, tries=8):
            for _ in range(tries):
                q = d.words(word, 1)[0]
                if q == want:
                    return
                d.press('circle', 1)
                time.sleep(0.45)
            raise AssertionError('probe[%d] never reached %d (now %d)'
                                 % (word, want, d.words(word, 1)[0]))

        walk_eq(11)                              # PRESETS
        assert d.words(109, 1)[0] == 18, ('manual edit did not mark CUSTOM',
                                          d.words(109, 1)[0])
        p0 = d.probe()
        circle_until(109, 0)                     # CUSTOM -> first preset
        p = d.probe()
        assert p[LAST_ACT] == 13, ('PRESETS action id', p[LAST_ACT])
        assert p[ACT_CNT] > p0[ACT_CNT], ('PRESETS action did not count',)
        circle_until(109, 1)                     # -> next preset
        assert d.words(109, 1)[0] == 1, ('preset did not advance', d.words(109, 1)[0])
        print('  PRESETS circle: [109] 18 -> 0 -> 1, last action %d   OK' % p[LAST_ACT])

        walk_eq(12)                              # RESET
        circle_until(109, 3)                     # back to FLAT
        p = d.probe()
        assert p[LAST_ACT] == 14, ('RESET action id', p[LAST_ACT])
        g = [struct.unpack('<i', struct.pack('<I', p[GAIN0 + k]))[0] for k in range(10)]
        pre = struct.unpack('<i', struct.pack('<I', p[33]))[0]
        assert g == [0] * 10, ('RESET left band gains behind', g)
        assert pre == 0, ('RESET left the preamp behind', pre)
        print('  RESET circle: [109]=%d, [21..30] %s, [33] %d   OK'
              % (d.words(109, 1)[0], g, pre))

        print()
        print('BUTTON MAP (verified on-device): cross circle triangle square '
              'up down left right start select ltrigger rtrigger')
        print('T4 input/focus: ALL PASS')
        ok = True
    except AssertionError as e:
        print('FAIL:', e)
    except Exception as e:                       # noqa: BLE001 - report, never mask
        print('ERROR:', type(e).__name__, e)
    finally:
        s.close()
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
