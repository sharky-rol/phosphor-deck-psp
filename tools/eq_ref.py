#!/usr/bin/env python3
"""RBJ peaking-EQ reference + a bit-exact mirror of src/eq.c's fixed-point path.

Why this file exists: the PSP has no FPU, so src/eq.c runs fixed-point biquads.
Coefficients are computed in software float once per gain change and quantised
to Q18 (int32 storage); the per-sample recursion accumulates in int64 and
shifts by 18. This reference computes the SAME numbers in Python so the
coefficient formulas, the quantisation and the per-sample recursion can be
checked on the host — no host C compiler exists on this machine, and the
on-device self-test can only assert aggregate values.

The Q18/state-Q10 choice is evidence-based (main() prints the table): the 60 Hz
band at Q=4.314 has poles at radius 0.9985, so Q12 coefficients misplace its peak
by 11 dB and Q15 by 4.3 dB while Q18 lands within 0.01 dB of the ideal float
filter. Q18 needs an int64 accumulator (worst-case |sum| = 6.0e10), which the
MIPS mult/madd pair makes cheap.

Ground truth for tests/t6_eq.py: expected_db() = the measured gain the device
must report for a tone, computed through the exact fixed-point path.

Run: python tools/eq_ref.py   -> prints the table and the self-checks.
"""
import math

FS = 44100
BANDS_HZ = [60, 170, 310, 600, 1000, 3000, 6000, 12000, 14000, 16000]
Q = 4.314            # classic Winamp-ish bandwidth (plan Task 6)
FRAC = 18            # coefficient fractional bits (src/eq.c: Q18, int32)
QSTATE = 10          # extra fractional bits carried in the biquad state
ONE = 1 << FRAC
HALF = ONE >> 1      # rounding term inside the per-sample shift
DB_MIN, DB_MAX = -12, 12


# --------------------------------------------------------------- coefficients
def peaking(f0, db, fs=FS, q=Q):
    """RBJ audio-EQ-cookbook peaking filter, normalised by a0 (float)."""
    a = 10.0 ** (db / 40.0)
    w0 = 2.0 * math.pi * f0 / fs
    alpha = math.sin(w0) / (2.0 * q)
    cw = math.cos(w0)
    a0 = 1.0 + alpha / a
    return ((1.0 + alpha * a) / a0, (-2.0 * cw) / a0, (1.0 - alpha * a) / a0,
            (-2.0 * cw) / a0, (1.0 - alpha / a) / a0)


def quant(c, frac=FRAC):
    """Quantise to the device's fixed-point format (symmetric rounding)."""
    v = c * (1 << frac)
    return int(math.floor(v + 0.5)) if v >= 0 else -int(math.floor(-v + 0.5))


def coeffs_q(f0, db, frac=FRAC):
    return tuple(quant(c, frac) for c in peaking(f0, db))


def preamp_q(db, frac=FRAC):
    return quant(10.0 ** (db / 20.0), frac)


def gain_at(coeffs, f, fs=FS):
    """Analytic gain (dB) of a biquad at frequency f (coeffs may be floats)."""
    b0, b1, b2, a1, a2 = coeffs
    w = 2.0 * math.pi * f / fs
    z = complex(math.cos(w), -math.sin(w))          # e^{-jw}
    num = b0 + b1 * z + b2 * z * z
    den = 1 + a1 * z + a2 * z * z
    return 20.0 * math.log10(abs(num / den))


# ------------------------------------------------------- fixed-point processor
def process(samples, band_db, pre_db, frac=FRAC):
    """Run interleaved stereo int16 through preamp + 10 biquads, exactly like
    src/eq.c: Q<frac> coefficients, int64 accumulator, floor-shift, saturating
    int16 output at every stage (keeps the state bounded under clipping).

    Each band keeps SEPARATE state per channel (st[k*2+ch]) — sharing one state
    across the interleaved pair would run the filters at 88.2 kHz.

    The filter state carries QSTATE extra fractional bits. Without them the
    narrow 60 Hz band (poles at radius 0.9985, peak gain +6 dB) never starts
    resonating: its per-sample increment is ~0.1 LSB of a sample and integer
    rounding throws it away, so y == x forever (observed on-device before the
    Q10 state bits were added)."""
    one, half = 1 << frac, 1 << (frac - 1)
    co = [coeffs_q(f, d, frac) for f, d in zip(BANDS_HZ, band_db)]
    pre = preamp_q(pre_db, frac)
    st = [[0, 0, 0, 0] for _ in range(2 * len(BANDS_HZ))]   # x1,x2,y1,y2 per band/ch
    out = []
    for i in range(0, len(samples) - 1, 2):
        for ch in (0, 1):
            x = samples[i + ch]
            if pre != one:
                x = (x * pre + half) >> frac
                x = -32768 if x < -32768 else (32767 if x > 32767 else x)
            for k in range(len(BANDS_HZ)):
                b0, b1, b2, a1, a2 = co[k]
                s = st[k * 2 + ch]
                acc = (b0 * (x << QSTATE) + b1 * s[0] + b2 * s[1]
                       - a1 * s[2] - a2 * s[3])
                yq = (acc + half) >> frac                    # QSTATE sample units
                y = (yq + (1 << (QSTATE - 1))) >> QSTATE
                y = -32768 if y < -32768 else (32767 if y > 32767 else y)
                s[1] = s[0]
                s[0] = x << QSTATE
                s[3] = s[2]
                s[2] = yq
                x = y
            out.append(x)
    return out


def sine(f0, n, amp=8000.0, fs=FS):
    return [int(round(amp * math.sin(2.0 * math.pi * f0 * i / fs))) for i in range(n)]


def stereo(mono):
    out = []
    for v in mono:
        out += [v, v]
    return out


def rms(v):
    return math.sqrt(sum(float(x) * x for x in v) / len(v)) if v else 0.0


def expected_db(f0=1000.0, band_db=None, pre_db=0.0, secs=0.5, skip=0.2, frac=FRAC):
    """Measured gain (dB) the device's eq_selftest() reports for a tone at f0."""
    band_db = band_db if band_db is not None else [0.0] * 10
    n = int(secs * FS)
    sig = stereo(sine(f0, n))
    base = process(sig, [0.0] * 10, 0.0, frac)
    out = process(sig, band_db, pre_db, frac)
    s = int(skip * FS) * 2
    return 20.0 * math.log10(max(rms(out[s:]), 1e-9) / max(rms(base[s:]), 1e-9))


# ------------------------------------------------------------------ self-test
def main():
    print('band   f0       ideal      Q12      Q15      Q18    off-band')
    worst = 0.0
    for k, f0 in enumerate(BANDS_HZ):
        ideal = gain_at(peaking(f0, 12), f0)
        q12 = gain_at(tuple(c / (1 << 12) for c in coeffs_q(f0, 12, 12)), f0)
        q15 = gain_at(tuple(c / (1 << 15) for c in coeffs_q(f0, 12, 15)), f0)
        q18 = gain_at(tuple(c / ONE for c in coeffs_q(f0, 12)), f0)
        other = max(abs(gain_at(peaking(f0, 12), f0 / 2.0)),
                    abs(gain_at(peaking(f0, 12), min(f0 * 2.0, 20000.0))))
        worst = max(worst, abs(q18 - 12))
        print('%2d %6d Hz  %+7.2f  %+7.2f  %+7.2f  %+7.2f  %8.3f'
              % (k, f0, ideal, q12, q15, q18, other))
        assert abs(ideal - 12) < 0.1, ('float centre gain', f0, ideal)
        assert abs(q18 - 12) < 0.1, ('Q18 centre gain', f0, q18)
        assert abs(other) < 0.5, ('off-band gain', f0, other)
    print('Q18 centre error max %.3f dB' % worst)

    # the per-sample recursion must agree with the analytic response
    print()
    for k in (0, 4, 9):
        f0 = BANDS_HZ[k]
        bands = [0.0] * 10
        bands[k] = 6.0
        meas = expected_db(float(f0), bands, secs=0.2, skip=0.12)
        ana = gain_at(tuple(c / ONE for c in coeffs_q(f0, 6)), f0)
        print('  band %d @ %5d Hz  +6 dB: analytic %+6.3f dB, fixed-point %+6.3f dB'
              % (k, f0, ana, meas))
        assert abs(meas - ana) < 0.3, ('recursion vs analytic', f0, ana, meas)
    assert abs(gain_at(tuple(c / ONE for c in coeffs_q(1000, 6)), 1000) - 6) < 0.05

    # what the on-device self-test will publish
    print()
    print('self-test expectations (fixed point, 1 kHz tone, amp 8000, 0.5 s):')
    for k in range(10):
        bands = [0.0] * 10
        bands[k] = 6.0
        d = expected_db(1000.0, bands)
        print('  band %d (%5d Hz) +6 dB at 1 kHz -> %+7.3f dB  (probe[%d] = %+d)'
              % (k, BANDS_HZ[k], d, 40 + k, int(round(d * 100))))
    pre = expected_db(1000.0, [0.0] * 10, -12.0)
    print('  preamp -12 dB, all bands 0     -> %+7.3f dB  (linear %.4f)'
          % (pre, 10 ** (pre / 20.0)))
    assert abs(pre - 20 * math.log10(0.2512)) < 0.1, pre

    print()
    print('per-band centre measurement through the real fixed-point path:')
    for k, f0 in enumerate(BANDS_HZ):
        b = [0.0] * 10
        b[k] = 6.0
        d = expected_db(float(f0), b)          # 0.5 s, skip 0.2 s
        print('  band %d @ %5d Hz +6 dB -> %+6.3f dB' % (k, f0, d))
        assert 5.5 < d < 6.5, ('fixed-point centre gain', f0, d)
    print('eq_ref OK')


if __name__ == '__main__':
    main()
