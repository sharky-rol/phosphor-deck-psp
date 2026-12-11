#!/usr/bin/env python3
"""Winamp-PSP full regression driver — one command, every task's asserts.

Usage:
    python tools/qa/run_all.py [--pbp build/EBOOT-PHOSPHOR.PBP] [--keep]
                               [--log shots/t8_final.log]

What it does, in order:
  [boot]  a no-music boot on its own port: asserts probe magic, APP_BUILD_ID,
          a live frame counter and an empty scan, then saves
          shots/t8_ui_nomusic.png — the shared evidence for T1/T2/T3.
  [T1]    tests/t1_pixels.py   GU foundation (clear/rect/gradient/bevel)
  [T2]    tests/t2_font.py     bitmap-font ink in the title bars
  [T3]    tests/t3_ui.py       four panels, bevels, insets, seam
  [T4]    tests/t4_input.py    focus walk + button map (one boot)
  [T5a]   tests/t5a_scan.py    scan/ID3 + Task 8 scan-time durations (3 boots)
  [T5]    tests/t5_audio.py    playback, decode, elapsed, title hash, wrap
  [T6]    tests/t6_eq.py       EQ self-test, per-band gains, slider probe
  [T7]    tests/t7_viz.py      440 Hz peak bar + motion diff + FFT timing
  [T9]    tests/t9_modes.py    shuffle permutation, repeat off/1/all, mode pixels
  [SMOOTH] tests/t10_smooth.py  26 s playback: 0 underruns, < 150 ms audio gap (build 19)
  [pkg]   PBP parse: icon0 PNG size > 0, PARAM.SFO TITLE/MEMSIZE.

Each test runs as a subprocess and its exit code is recorded. Any non-zero exit
fails the run. Visual gates (T2/T3/T7) are pixel asserts only — open the shots
named in the log for the human/vision pass.

Exit 0 = clean rebuild evidence intact and every check green.
"""
import argparse
import struct
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
from lib import BUILD_ID, Session, MAGIC                    # noqa: E402

DUR_OK, DUR_MIN = 105, 106
RESULTS = []
OUT = []
LOG_PATH = None


def say(line=''):
    print(line, flush=True)
    OUT.append(line)
    if LOG_PATH is not None:
        with open(LOG_PATH, 'a', encoding='utf-8') as f:
            f.write(line + '\n')


def run_test(label, cmd):
    say('== %s: %s' % (label, ' '.join(str(c) for c in cmd)))
    t0 = time.time()
    p = subprocess.run([sys.executable] + [str(c) for c in cmd],
                       cwd=str(ROOT), capture_output=True, text=True)
    dt = time.time() - t0
    for line in (p.stdout or '').splitlines():
        say('   ' + line)
    for line in (p.stderr or '').splitlines():
        say('   [stderr] ' + line)
    say('   -> %s exit=%d (%.1fs)' % (label, p.returncode, dt))
    RESULTS.append((label, p.returncode))
    return p.returncode == 0


def parse_sfo(data):
    magic, _ver, kt, dt, n = struct.unpack_from('<4sIIII', data, 0)
    if magic != b'\0PSF':
        raise AssertionError('bad PARAM.SFO magic')
    out = {}
    for i in range(n):
        koff, fmt, ln, _mx, doff = struct.unpack_from('<HHIII', data, 20 + i * 16)
        key = data[kt + koff:data.index(b'\0', kt + koff)].decode()
        val = data[dt + doff:dt + doff + ln]
        out[key] = val.rstrip(b'\0').decode('latin-1') if fmt == 0x0204 else \
            struct.unpack('<I', val)[0]
    return out


def check_package(pbp):
    say('== PKG: %s' % pbp)
    data = pbp.read_bytes()
    if data[:4] != b'\0PBP':
        say('   -> PKG exit=1 (bad PBP magic)')
        RESULTS.append(('PKG', 1))
        return False
    offs = struct.unpack_from('<8I', data, 8)
    sfo_off, icon_off, icon1_off = offs[0], offs[1], offs[2]
    icon_len = (icon1_off or len(data)) - icon_off
    icon = data[icon_off:icon_off + icon_len]
    sfo = parse_sfo(data[sfo_off:icon_off])
    say('   PBP size=%d  icon0=%d bytes (%s)  TITLE=%r  DISC_ID=%r  MEMSIZE=%d'
        % (len(data), icon_len, 'PNG' if icon[:8] == b'\x89PNG\r\n\x1a\n' else '??',
           sfo.get('TITLE'), sfo.get('DISC_ID'), sfo.get('MEMSIZE', 0)))
    ok = True
    try:
        assert sfo.get('TITLE') == 'Phosphor Deck', ('SFO TITLE', sfo.get('TITLE'))
        assert sfo.get('DISC_ID') == 'PHDK00001', ('SFO DISC_ID', sfo.get('DISC_ID'))
        assert sfo.get('MEMSIZE') == 33554432, ('SFO MEMSIZE', sfo.get('MEMSIZE'))
        assert icon_len > 0 and icon[:8] == b'\x89PNG\r\n\x1a\n', \
            ('icon0 missing/not PNG', icon_len)
        assert icon_len < 0x20000, ('icon0 too big', icon_len)
    except AssertionError as e:
        say('   FAIL: %s' % (e,))
        ok = False
    say('   -> PKG exit=%d' % (0 if ok else 1))
    RESULTS.append(('PKG', 0 if ok else 1))
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pbp', default=str(ROOT / 'build' / 'EBOOT-PHOSPHOR.PBP'))
    ap.add_argument('--keep', action='store_true')
    ap.add_argument('--log', default=str(ROOT / 'shots' / 't8_final.log'))
    a = ap.parse_args()
    pbp = Path(a.pbp).resolve()
    if not pbp.is_file():
        print('FAIL: pbp missing:', pbp)
        return 2
    shots = ROOT / 'shots'
    shots.mkdir(parents=True, exist_ok=True)
    global LOG_PATH
    LOG_PATH = a.log
    Path(a.log).parent.mkdir(parents=True, exist_ok=True)
    Path(a.log).write_text('', encoding='utf-8')

    ok_all = True
    try:
        say('== BOOT: no-music UI shot (port 19030)')
        s = Session(pbp=pbp, port=19030, music=None, wait=6.0, keep=a.keep)
        try:
            v = s.launch()
            low = s.words(0, 14)
            dur = s.words(DUR_OK, 2)
            s.shot(str(shots / 't8_ui_nomusic.png'))
        finally:
            s.close()
        say('   magic=%08X build=%d frame=%d status=%02X count=%d dur=%s'
            % (low[0], low[1], low[2], low[3], low[13], dur))
        try:
            assert low[0] == MAGIC, ('magic', hex(low[0]))
            assert low[1] == BUILD_ID, ('APP_BUILD_ID', low[1])
            assert low[2] > 100, ('frame counter not advancing', low[2])
            assert low[13] == 0, ('no-music scan count', low[13])
            assert dur == (0, 0), ('duration words on empty scan', dur)
            say('   -> BOOT exit=0')
            RESULTS.append(('BOOT', 0))
        except AssertionError as e:
            say('   FAIL: %s' % (e,))
            RESULTS.append(('BOOT', 1))
            ok_all = False

        ui_shot = str(shots / 't8_ui_nomusic.png')
        if not run_test('T1', [ROOT / 'tests' / 't1_pixels.py', ui_shot]):
            ok_all = False
        if not run_test('T2', [ROOT / 'tests' / 't2_font.py', ui_shot]):
            ok_all = False
        if not run_test('T3', [ROOT / 'tests' / 't3_ui.py', ui_shot]):
            ok_all = False
        for label, script in (('T4', 't4_input.py'), ('T5a', 't5a_scan.py'),
                              ('T5', 't5_audio.py'), ('T6', 't6_eq.py'),
                              ('T7', 't7_viz.py'), ('T9', 't9_modes.py'),
                              ('SMOOTH', 't10_smooth.py'), ('PLAYLIST', 't12_playlist.py'),
                              ('FULLSCREEN', 't13_fullscreen.py'), ('SESSION', 't14_session.py'),
                              ('BROWSE', 't15_browser.py')):
            cmd = [ROOT / 'tests' / script, '--pbp', pbp]
            if label == 'T6':  # The suite already runs the T3/T4/T5 regressions.
                cmd.append('--skip-regressions')
            if a.keep:
                cmd.append('--keep')
            if not run_test(label, cmd):
                ok_all = False
        if not check_package(pbp):
            ok_all = False
    finally:
        say()
        say('== SUMMARY')
        for label, rc in RESULTS:
            say('   %-4s %s (exit=%d)' % (label, 'PASS' if rc == 0 else 'FAIL', rc))
        say('   RESULT: %s' % ('ALL PASS' if ok_all else 'FAILURES PRESENT'))
        say('   Log: %s' % a.log)
        if ok_all:
            say('   VISUAL: open shots/t8_ui_nomusic.png, shots/t4_focus_eq.png, '
                'shots/t6_eq.png, shots/t7_viz_a.png')
        Path(a.log).parent.mkdir(parents=True, exist_ok=True)
        Path(a.log).write_text('\n'.join(OUT) + '\n', encoding='utf-8')
    return 0 if ok_all else 1


if __name__ == '__main__':
    sys.exit(main())
