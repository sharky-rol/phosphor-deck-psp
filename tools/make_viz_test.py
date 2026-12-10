#!/usr/bin/env python3
"""Generate the Task 7 spectrum motion track: tests/mp3_viz/viz_anim.mp3.

A steady sine would freeze the bars once the auto-gain settles, and a sine
tremolo can alias against the QA shot cadence (two shots one period apart look
identical). So the amplitude of both tones is re-rolled every 100 ms from a
deterministic LCG (5 ms ramps, no clicks): any two instants a few frames apart
show different bar heights. 440 Hz stays the dominant band (bar 16), the 2 kHz
component exercises a second region (bar ~26).

Usage: python tools/make_viz_test.py
"""
import math
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / 'tests' / 'mp3_viz'
WAV = OUT_DIR / 'viz_anim.wav'
MP3 = OUT_DIR / 'viz_anim.mp3'
FS = 44100
SECS = 30
STEP = 0.100          # amplitude re-roll interval, s
RAMP = 0.005          # crossfade, s

# 440 Hz stays dominant (bar 16, the plan's 440 Hz window); the other seven
# tones sit in distinct log bands so a frame-to-frame diff lights up the whole
# strip instead of two bars. Amplitudes are re-rolled independently.
FREQS = (440.0, 220.0, 880.0, 1500.0, 3000.0, 5000.0, 8000.0, 12000.0)
RANGES = ((0.15, 0.35), (0.01, 0.06), (0.01, 0.06), (0.01, 0.06),
          (0.01, 0.06), (0.01, 0.06), (0.01, 0.06), (0.01, 0.06))


def amp_seq(n, lo, hi, seed):
    """Deterministic pseudo-random amplitudes in [lo, hi]."""
    out = []
    x = seed
    for _ in range(n + 1):
        x = (1103515245 * x + 12345) & 0x7FFFFFFF
        out.append(lo + (hi - lo) * (x / 0x7FFFFFFF))
    return out


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    n = FS * SECS
    nsteps = int(SECS / STEP) + 2
    seqs = [amp_seq(nsteps, lo, hi, 1234 + j * 7919)
            for j, (lo, hi) in enumerate(RANGES)]

    data = bytearray()
    for i in range(n):
        t = i / FS
        ph = t / STEP
        s = int(ph)
        frac = ph - s
        blend = min(1.0, frac * STEP / RAMP)
        v = 0.0
        for j, f in enumerate(FREQS):
            a = seqs[j][s] + (seqs[j][s + 1] - seqs[j][s]) * blend
            v += a * math.sin(2 * math.pi * f * t)
        smp = int(max(-1.0, min(1.0, v)) * 32767)
        data += struct.pack('<hh', smp, smp)
    hdr = (b'RIFF' + struct.pack('<I', 36 + len(data)) + b'WAVEfmt '
           + struct.pack('<IHHIIHH', 16, 1, 2, FS, FS * 4, 4, 16)
           + b'data' + struct.pack('<I', len(data)))
    WAV.write_bytes(hdr + bytes(data))

    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', str(WAV),
                    '-ac', '2', '-c:a', 'libmp3lame', '-b:a', '128k',
                    '-metadata', 'title=Viz Anim', '-metadata', 'artist=QA Lab',
                    str(MP3)], check=True)
    WAV.unlink()
    print('wrote %s (%d bytes)' % (MP3, MP3.stat().st_size))
    return 0


if __name__ == '__main__':
    sys.exit(main())
