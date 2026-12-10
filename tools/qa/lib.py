#!/usr/bin/env python3
r"""Winamp-PSP QA driver library — one place for every PPSSPP-on-device test.

Proven pieces lifted out of tests/t4_input.py (Task 4) and tests/t5a_scan.py
(Task 5a): staged run dir, debugger connect, ticket-safe memory reads, button
injection and the RAM-canvas frame grab. tests/t4_input.py, tests/t5a_scan.py,
tests/t5_audio.py and tools/qa/boot_qa.py all ride on this module.

Why a RAM canvas instead of a framebuffer read: PPSSPP 1.20.4's debugger hands
back a stale VRAM snapshot, and gpu.buffer.screenshot answers "Could not
download output" on the D3D11 backend. So src/main.c replays the same
ui_draw_all() draw list into a RAM canvas on request (probe words 53..57);
every UI primitive is an unblended solid rect at integer coords, so that canvas
is pixel-identical to the rendered frame. shot_vram() keeps the old direct VRAM
read available as a fallback (boot_qa.py --shot-vram).

Usage:
    from lib import Session
    s = Session(pbp='build/EBOOT-PHOSPHOR.PBP', port=19070, music='tests/mp3')
    words = s.launch()                # -> probe words 0..15 after the loop is live
    s.press('select', 1)
    p = s.probe()                     # {16: ..., 17: ...} by word index
    s.shot('shots/x.png')
    s.close()
"""
import base64
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
BUILD_ID = int(re.search(r"^#define APP_BUILD_ID (\d+)$",
                         (ROOT / "src" / "winamp.h").read_text(encoding="utf-8"), re.M)[1])
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))         # wsdbg.py lives next to this file
SRC_PPSSPP = os.environ.get('PPSSPP_HOME', '')
PROBE_BASE = 0x09E00400
MAGIC = 0x57514150

# probe words used by every test (src/probe.h)
P_STATUS, P_DECODED, P_RINGOCC, P_AUDIO_OK, P_AUDIO_ERR = 3, 4, 5, 6, 7
P_TITLE_HASH, P_TITLE_LEN, P_ARTIST_HASH, P_ARTIST_LEN = 8, 9, 10, 11
P_TRACK_IDX, P_TRACK_CNT = 12, 13
P_WIN, P_CTL, P_PLAYSTATE, P_ELAPSED, P_TOTAL = 16, 17, 18, 19, 20
P_EQ_GAIN0, P_EQTEST_STATUS, P_PREAMP = 21, 32, 33      # Task 6 (src/eq.c)
P_EQTEST_PREAMP, P_EQTEST_MS = 34, 35
P_EQ_BLOCKS, P_EQ_PEAK = 14, 15                        # audio-thread proof (T6)
P_EQ_DBG_B0, P_EQ_DBG_PRE, P_EQ_DBG_RETRY = 38, 39, 63  # live coeffs (T6)
P_EQTEST0, P_EQTEST_LEGACY = 40, 50
P_FIRST_HASH, P_FIRST_LEN = 58, 59
P_VIZ_ENERGY, P_VIZ_PEAK = 36, 37                     # Task 7 (src/viz.c)
P_VIZ_TICKS, P_VIZ_PEAK_LVL, P_VIZ_LOW = 60, 61, 62
P_VIZ_BAR0, P_VIZ_FFT_US = 64, 104
P_DUR_OK, P_DUR_MIN = 105, 106                         # Task 8 scan-time durations
P_SHUFFLE, P_REPEAT = 107, 108                        # Task 9 playback modes
P_PRESET = 109                                        # build 14 factory presets
P_UNDERRUNS, P_MINOCC = 110, 111                      # build 18 audio smoothness
P_PL_TOP = 113                                        # first visible playlist index
P_AUD_GAP = 112                                       # build 19 max audio-call gap, us
P_ACT_SHUFFLE, P_ACT_REPEAT = 11, 12                  # action ids (src/input.h)
P_ACT_PRESET = 13                                     # build 14 PRESETS action
P_ACT_RESET = 14                                      # build 14 RESET action
P_LAST_ACT, P_ACT_CNT = 51, 52                        # last action id fired, count
VIZ_BARS, VIZ_BAR_MAX = 40, 30
SHOT_ADDR, SHOT_LEN, SHOT_FRAME, SHOT_CMD, SHOT_HASH = 53, 54, 55, 56, 57
SHOT_MAGIC = 0x53484F54
ST_SCAN_DONE, ST_AUDIO_RES, ST_PLAYING, ST_DEC_ALIVE, ST_AUD_ALIVE = 1, 2, 4, 8, 16


def fnv32(data):
    """FNV-32 exactly as src/audio.c computes it (accepts bytes or str)."""
    if isinstance(data, str):
        data = data.encode('utf-8')
    h = 0x811C9DC5
    for b in data:
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def wait_port(port, timeout=40):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            s = socket.create_connection(('127.0.0.1', port), timeout=1)
            s.close()
            return True
        except OSError:
            time.sleep(0.3)
    return False


class Session:
    """One booted emulator + a debugger connection to it."""

    def __init__(self, pbp, port, music=None, music_files=None, wait=6.0,
                 keep=False, frames_min=40, frame_timeout=25):
        self.pbp = Path(pbp).resolve()
        self.port = int(port)
        self.music = music
        self.music_files = music_files          # optional explicit list of mp3s
        self.wait = float(wait)
        self.keep = keep
        self.frames_min = frames_min
        self.frame_timeout = frame_timeout
        self.s = None
        self.proc = None
        self.run = ROOT / 'tools' / 'qa' / ('run-%d' % self.port)
        self._ticket = 900
        self.log = []

    # ---------------------------------------------------------------- launch
    def launch(self, session_seed=None):
        """Stage a private emulator copy, boot the PBP, wait for a live frame
        loop and return probe words 0..15."""
        if not self.pbp.is_file():
            raise RuntimeError('pbp missing: %s' % self.pbp)
        if self.run.exists():
            shutil.rmtree(self.run, ignore_errors=True)
        self.run.mkdir(parents=True)
        source = Path(SRC_PPSSPP)
        if not SRC_PPSSPP or not (source / 'PPSSPPWindows64.exe').is_file():
            raise RuntimeError('Set PPSSPP_HOME to a clean portable Windows PPSSPP install')
        shutil.copytree(source, self.run / 'ppsspp',
                        ignore=shutil.ignore_patterns('memstick', 'portable.txt', 'ppsspp.ini'))
        emu = self.run / 'ppsspp' / 'PPSSPPWindows64.exe'
        game = self.run / 'ppsspp' / 'memstick' / 'PSP' / 'GAME' / 'WINAMP'
        game.mkdir(parents=True)
        shutil.copy2(self.pbp, game / 'EBOOT.PBP')

        files = []
        if self.music:
            mdir = Path(self.music)
            files = [f for f in sorted(mdir.iterdir()) if f.suffix.lower() == '.mp3']
        if self.music_files:
            files = [Path(f) for f in self.music_files]
        if files:
            mus = self.run / 'ppsspp' / 'memstick' / 'MUSIC'
            mus.mkdir(parents=True, exist_ok=True)
            for f in files:
                shutil.copy2(f, mus / f.name)

        if session_seed is not None:
            config = game.parents[1] / 'SYSTEM' / 'WINAMPPSP'
            config.mkdir(parents=True, exist_ok=True)
            for name in ('SESSION0.BIN', 'SESSION1.BIN'):
                src = Path(session_seed) / name
                if src.is_file():
                    shutil.copyfile(src, config / name)

        ini = self.run / 'ppsspp.ini'
        ini.write_text(
            '[General]\nRemoteISOPort = %d\nRemoteDebuggerOnStartup = True\n'
            'RemoteDebuggerLocal = True\nAutoRun = True\nAutoLoadSaveState = 0\n'
            'PauseOnLostFocus = False\nPauseWhenMinimized = False\n\n'
            '[SystemParam]\nPSPModel = 0\n' % self.port, encoding='utf-8')

        self.proc = subprocess.Popen([str(emu), '--config=%s' % ini,
                                      str(game / 'EBOOT.PBP')], cwd=str(emu.parent))
        if not wait_port(self.port):
            raise RuntimeError('debugger port %d never opened (boot crash?)' % self.port)
        from wsdbg import connect, send, recv
        # The version handshake right after boot is the one place a heavily
        # loaded host can make PPSSPP answer slower than a single 2 s read
        # (observed as 'TimeoutError timed out' after a long run of boots —
        # present before build 19 too). Retry with a fresh socket instead of
        # failing the whole test: a socket read that times out mid-frame
        # desyncs the stream, so reconnecting is the only safe retry.
        last_err = None
        for attempt in range(4):
            try:
                self.s = connect(self.port)
                send(self.s, {'event': 'version', 'ticket': 0})
                recv(self.s, 5)
                last_err = None
                break
            except Exception as e:                # noqa: BLE001 - retried below
                last_err = e
                try:
                    if self.s is not None:
                        self.s.close()
                except Exception:
                    pass
                print('  (boot handshake retry %d: %s)' % (attempt + 1, e))
                time.sleep(0.5)
        if last_err is not None:
            raise RuntimeError('debugger handshake failed: %s' % last_err)
        time.sleep(self.wait)
        v = self.wait_running()
        print('  boot probe: magic=%08X build=%d frame=%d' % (v[0], v[1], v[2]))
        if v[0] != MAGIC:
            raise AssertionError('probe magic %08X != %08X' % (v[0], MAGIC))
        return v

    # ------------------------------------------------------------ memory I/O
    def _read_once(self, addr, size, timeout):
        """memory.read with its own ticket: stale complete replies are dropped,
        the (fragmented) reply for THIS request is accumulated until it parses."""
        from wsdbg import send, recv
        self._ticket += 1
        t = self._ticket
        send(self.s, {'event': 'memory.read', 'address': addr, 'size': size, 'ticket': t})
        acc = ''
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                chunk = recv(self.s, 1.0)
            except Exception:
                continue
            if not acc:
                try:
                    j = json.loads(chunk)
                except Exception:
                    pass
                else:
                    if j.get('ticket') == t and 'base64' in j:
                        return j
                    continue
            acc += chunk
            try:
                j = json.loads(acc)
            except Exception:
                continue
            if j.get('ticket') == t:
                return j
            if 'base64' in j:
                return j
            acc = ''
        raise RuntimeError('memory.read timeout addr=0x%X size=%d' % (addr, size))

    def _reconnect(self):
        """Rebuild the debugger socket after a stalled/fragmented read.

        A recv() timeout in the middle of a WebSocket frame desyncs the stream
        permanently, so retrying on the same socket only burns 30 s per try.
        Reconnecting is cheap and the app keeps running."""
        from wsdbg import connect, send, recv
        try:
            self.s.close()
        except Exception:
            pass
        self.s = connect(self.port)
        send(self.s, {'event': 'version', 'ticket': 0})
        recv(self.s, 2)
        print('  (debugger socket reconnected)')

    def read_mem(self, addr, size, timeout=20.0, tries=3):
        for attempt in range(tries):
            try:
                return self._read_once(addr, size, timeout)
            except RuntimeError:
                if attempt == tries - 1:
                    raise
                self._reconnect()
                time.sleep(0.3)

    def read_bytes(self, addr, size):
        j = self.read_mem(addr, size)
        return base64.b64decode(j['base64'])

    def words(self, off=0, n=64):
        """Raw u32 tuple of probe words [off .. off+n)."""
        data = self.read_bytes(PROBE_BASE + off * 4, n * 4)
        return struct.unpack('<%dI' % n, data)

    def probe(self, off=16, n=44):
        """Probe words as {word_index: value} (default 16..59)."""
        return {off + i: w for i, w in enumerate(self.words(off, n))}

    def write_u32(self, addr, value):
        from wsdbg import send
        self._ticket += 1
        send(self.s, {'event': 'memory.write_u32', 'address': addr, 'value': value,
                      'ticket': self._ticket + 2000})
        time.sleep(0.05)

    def wait_running(self, frames=None, timeout=None):
        """Block until the app's frame counter advanced (main loop is live).
        PPSSPP drops injected presses while warming up, so never press earlier."""
        frames = self.frames_min if frames is None else frames
        timeout = self.frame_timeout if timeout is None else timeout
        t0 = time.time()
        first = None
        while time.time() - t0 < timeout:
            try:
                v = self.words(0, 4)
            except RuntimeError:
                time.sleep(0.4)
                continue
            if v[0] == MAGIC:
                if first is None:
                    first = v[2]
                if v[2] - first >= frames:
                    return v
            time.sleep(0.3)
        raise RuntimeError('app never reached %d frames' % frames)

    # ----------------------------------------------------------------- input
    def press(self, name, duration=1, settle=0.0):
        from wsdbg import send
        self._ticket += 1000
        send(self.s, {'event': 'input.buttons.press', 'button': name,
                      'duration': int(duration), 'ticket': self._ticket})
        time.sleep(0.05)
        if settle:
            time.sleep(settle)

    def step(self, name, expect=None, frames=1, settle=0.45, note='', retry=True):
        """Press, settle, probe and assert the expected {word: value} pairs."""
        before = self.probe()
        self.press(name, frames)
        time.sleep(settle)
        p = self.probe()
        raw = struct.unpack('<i', struct.pack('<I', p[P_EQ_GAIN0]))[0]
        g0 = raw // 100 if raw >= 0 else -((-raw) // 100)   # probe stores dB*100
        pre = struct.unpack('<i', struct.pack('<I', p[P_PREAMP]))[0]
        line = ('  %-9s win=%d ctl=%-2d play=%d last=%-2d cnt=%-2d g0=%+d pre=%+d'
                % (name + ('x%d' % frames if frames > 1 else ''), p[P_WIN], p[P_CTL],
                   p[P_PLAYSTATE], p[51], p[52], g0, pre))
        if note:
            line += '   # ' + note
        print(line)
        self.log.append(line)
        bad = [(k, v, p[k]) for k, v in (expect or {}).items() if p[k] != v]
        if bad and retry and p == before:
            print('  (press produced no probe change — re-injecting once)')
            return self.step(name, expect, frames, settle, note, retry=False)
        if bad:
            k, want, got = bad[0]
            raise AssertionError('%s: probe[%d] expected %d, got %d' % (name, k, want, got))
        return p

    # ------------------------------------------------------------------ shots
    def shot(self, path):
        """Canvas handshake: ask the app to replay the current frame into its
        RAM canvas (probe [53..57]) and save it as a 480x272 PNG."""
        from PIL import Image
        before = self.probe()[SHOT_FRAME]
        self.write_u32(PROBE_BASE + SHOT_CMD * 4, SHOT_MAGIC)
        p = None
        t0 = time.time()
        while time.time() - t0 < 10:
            p = self.probe()
            if p[SHOT_CMD] == 0 and p[SHOT_LEN] > 0 and p[SHOT_FRAME] != before:
                break
            time.sleep(0.15)
        else:
            raise RuntimeError('frame capture not answered (cmd=%#x len=%d)'
                               % (p[SHOT_CMD], p[SHOT_LEN]))
        data = bytearray()
        addr, total = p[SHOT_ADDR], p[SHOT_LEN]
        # Read the 512x272x4 canvas in 64 KiB requests. One 557 KB debugger
        # message occasionally stalls mid-frame; a socket timeout inside
        # wsdbg.recv() then desyncs the stream and the read never recovers.
        # Chunked reads keep every reply small and each chunk retries cleanly.
        chunk = 65536
        for off in range(0, total, chunk):
            n = min(chunk, total - off)
            j = self.read_mem(addr + off, n, timeout=12.0, tries=4)
            data += base64.b64decode(j['base64'])
        img = Image.frombytes('RGBA', (512, 272), bytes(data), 'raw').crop((0, 0, 480, 272))
        img = img.convert('RGB')
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        img.save(path)
        print('  shot: %s (frame %d, hash %08X)' % (path, p[SHOT_FRAME], p[SHOT_HASH]))
        return img

    def shot_vram(self, path):
        """Fallback: direct VRAM read (stale on PPSSPP 1.20.4's D3D11 backend)."""
        from PIL import Image
        data = self.read_bytes(0x04000000 + 0x88000, 512 * 272 * 4)
        img = Image.frombytes('RGBA', (512, 272), data, 'raw').crop((0, 0, 480, 272))
        img = img.convert('RGB')
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        img.save(path)
        print('  shot (vram): %s' % path)
        return img

    # ------------------------------------------------------------------ close
    def close(self):
        if self.s:
            try:
                self.s.close()
            except Exception:
                pass
            self.s = None
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None
        time.sleep(0.8)
        if not self.keep:
            shutil.rmtree(self.run, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False
