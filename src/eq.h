/* eq.h — the real 10-band graphic EQ (single source of truth for EQ state).
 *
 * One global engine instance, because three modules need to agree on it:
 *   src/audio.c  calls eq_process() on every 1024-frame block (audio thread)
 *   src/ui.c     reads eq_gain() for every slider thumb
 *   src/input.c  writes eq_set_gain() on D-pad/analog steps
 *
 * DSP: RBJ audio-EQ-cookbook peaking biquads, one per band, cascaded after a
 * preamp gain. The PSP has no FPU, so the per-sample path is fixed point
 * (Q18 coefficients computed in software double on gain change, Q10 state,
 * int64 accumulator). tools/eq_ref.py mirrors the arithmetic bit for bit and
 * is the ground truth for tests/t6_eq.py.
 *
 * Threading: gains/coefficients are written by the main thread and read by the
 * audio thread. Coefficients are published through a seqlock (src/eq.c
 * eq_publish) and snapshotted once per block, so a gain change can never tear
 * a running block. Gain changes are rare (user input), so the trig cost on the
 * main thread is irrelevant next to the per-sample path.
 *
 * Bands are fixed: 60 170 310 600 1000 3000 6000 12000 14000 16000 Hz, Q 4.314
 * (classic Winamp-ish bandwidth). Gains are integer dB*100 (centidB) in
 * [-1200, +1200]: the D-pad steps in whole dB, the factory presets land on
 * fractional dB (v=48 -> 5.81 dB) and probe words [21..30]/[33] carry the exact
 * converted value.
 */
#ifndef WINAMP_EQ_H
#define WINAMP_EQ_H
#include <stdint.h>
#include "winamp.h"
#include "preset.h"

#define EQ_BANDS     10
#define EQ_PREAMP    (-1)          /* eq_set_gain/eq_gain selector for preamp */
#define EQ_DB_MIN    (-12)
#define EQ_DB_MAX    12

extern const int eq_band_hz[EQ_BANDS];

/* Reset gains to 0 dB (the FLAT preset), coefficients to passthrough, DSP state
 * to silence and publish probe words 21..35/40..50/109. Call once, before the
 * audio thread runs. */
void eq_init(void);

/* Set one control's gain in dB*100: which = EQ_PREAMP or 0..EQ_BANDS-1. Clamps
 * to +/-12 dB, rebuilds the coefficients, publishes the probe word and marks
 * the preset CUSTOM (probe [109] = 18) — a manual edit. */
void eq_set_gain(int which, int db100);

/* Current gain in dB*100 (clamped value as stored). */
int  eq_gain(int which);

/* Set all gains in dB*100; the caller owns probe updates and preset state. */
void eq_set_all(int pre_db100, const int *band_db100);
/* Restore custom gains and publish their labels and probe values. */
void eq_restore_custom(int pre_db100, const int *band_db100);

/* Factory presets (src/preset.c). eq_preset_apply() writes the converted gains,
 * their probe words and probe [109] through the same coefficient/seqlock path a
 * manual edit uses; eq_preset_next() advances one preset and wraps at the end
 * (from CUSTOM it starts again at index 0). eq_preset_current() returns 0..17
 * or PRESET_CUSTOM (18). */
void eq_preset_apply(int index);
void eq_preset_next(void);
int  eq_preset_current(void);

/* In-place EQ for one interleaved stereo int16 block (frames frames per
 * channel). Audio thread only. */
void eq_process(int16_t *block, int frames);

/* On-device self-test (main thread): synthesises tones in RAM, runs the real
 * DSP, and publishes the measured per-band gain. Probe words:
 *   [32] 1 pass, 2 band check failed, 3 preamp check failed, 0 not run
 *   [40..49] measured gain at each band centre (band k at +6 dB), dB*100
 *   [34] measured preamp gain (all bands 0 dB, preamp -12 dB), dB*100
 *   [35] self-test duration in ms
 *   [50] plan-style mirror: 1 running, 2 pass, 3 fail
 * Gains are restored to whatever they were before the run. */
void eq_selftest(void);
#endif
