/* viz.h — spectrum analyser: 512-point FFT of the post-EQ audio block,
 * log-frequency banding into 40 bars, gravity-fall drawing state.
 *
 * Threading (same shape as the EQ's coefficient seqlock):
 *   audio thread -> viz_feed()   downmix to mono, accumulate 512 samples,
 *                                publish a window (drop-if-busy, never waits)
 *   main thread  -> viz_tick()   snapshot + FFT at ~30 Hz, gravity every frame,
 *                                publishes probe words 36/37/60/61/62/64..104
 *
 * Numeric choice: software float. The PSP has no FPU, but one 512-point radix-2
 * FFT is only ~23k flops and it runs at 30 Hz (~0.7 Mflop/s). The audio thread
 * never touches a float: it stores raw int16 mono samples and only copies 1 KiB
 * when a window fills. The main thread publishes the measured FFT wall time in
 * probe [104] so the cost is evidence, not a guess.
 */
#ifndef WINAMP_VIZ_H
#define WINAMP_VIZ_H
#include <stdint.h>
#include "winamp.h"

#define VIZ_FFT_N   512
#define VIZ_BARS    40              /* 40 bars x 5 px pitch = 199 px band */
/* Analysis scale: bar heights are published in 0..VIZ_BAR_MAX and the UI
 * scales them into whatever band height the main window gives it (Task 10
 * moved the analyser into the main window, 16 drawable rows). Keeping the
 * scale fixed means the probe words stay in the same units as before. */
#define VIZ_BAR_MAX 30
/* Band drawing: 4 px bar + 1 px gap. 40 x 5 - 1 = 199 px, centred in the
 * 232 px inner width of the main window. */
#define VIZ_PITCH   5
#define VIZ_BAR_W   4
#define VIZ_FS      44100

void viz_init(void);

/* Audio thread, after eq_process(): downmix L+R and accumulate the FFT window.
 * Bounded: one 1 KiB copy per filled window, skipped when the main thread has
 * not consumed the previous one (drop-if-stale). Never blocks. */
void viz_feed(const int16_t *stereo, int frames);

/* Main thread, once per frame: run the FFT at ~30 Hz when a fresh window is
 * pending, then advance gravity/peak-hold and publish the probe words. */
void viz_tick(void);

/* Bar and peak-dot heights in pixels (0..VIZ_BAR_MAX), read by ui.c. */
int viz_bar_height(int bar);
int viz_peak_height(int bar);
int viz_wave_sample(int i);           /* last coherent FFT input, main thread */
#endif
