/* viz.c — the classic Winamp gravity-fall spectrum: 512-point radix-2 FFT,
 * log-frequency banding into 40 bars, peak-hold dots.
 *
 * The tap is the audio thread's post-EQ block (src/audio.c, right after
 * eq_process(out_buf, OUT_FRAMES) and before the dcache writeback that hands
 * the buffer to the SRC DMA). viz_feed() does integer work only — downmix
 * (L+R)/2 into 512-sample windows and publish each one into a short history
 * ring (build 18: a 4096-frame chunk carries eight windows, so a single publish
 * slot would have capped the display at one update per chunk). The main thread
 * consumes at most one window per tick and drops older ones when it falls
 * behind: the audio thread never waits on the analyser.
 *
 * The main thread runs one FFT per ~33 ms (viz_tick gate), applies the Hann
 * window, takes the max magnitude per log band, maps it to a 0..30 px height
 * over a 42 dB range relative to a decaying running max (auto-gain), and then
 * falls/peaks every frame at 60 Hz. Bands: 40 Hz .. 16 kHz, 40 bars, each bar's
 * bin range from round(f * N / fs) — the exact formula mirrored by
 * tests/t7_viz.py's host reference.
 */
#include <pspkernel.h>
#include <pspthreadman.h>
#include <math.h>
#include <string.h>
#include "viz.h"
#include "probe.h"

#define VIZ_PI          3.14159265358979323846f
#define VIZ_FALL        1.0f     /* px per frame at 60 Hz */
#define VIZ_PEAK_HOLD   30       /* frames the peak dot stays before falling */
#define VIZ_DB_RANGE    42.0f    /* bottom of the scale, relative to running max */
#define VIZ_TICK_US     33000u   /* ~30 FFTs/s */
#define VIZ_STALE_FRAMES 150     /* ~2.5 s without audio -> bars decay to 0 */

/* ------------------------------------------------------------- static tables */
static float win_tab[VIZ_FFT_N];                 /* Hann */
static float tw_re[VIZ_FFT_N / 2], tw_im[VIZ_FFT_N / 2];
static int   bin_lo[VIZ_BARS], bin_hi[VIZ_BARS];
static float fft_re[VIZ_FFT_N], fft_im[VIZ_FFT_N];
static float mag_bin[VIZ_FFT_N / 2];

/* ---------------------------------------------------------- producer window */
/* Build 18: the audio thread hands over a whole 4096-frame chunk (8 analysis
 * windows) in one burst every 93 ms, while the main thread can only run one FFT
 * per ~33 ms tick. A single publish slot therefore throttled the analyser to one
 * update per CHUNK (~11 fps instead of ~26). The producer now writes every
 * window round-robin into a short history ring; the consumer takes one window
 * per tick and, when it is behind, first skips forward to the newest three
 * (older windows are dropped on purpose: a bounded lag beats completeness for a
 * spectrum display). hist_seq is the same seqlock as before — the audio thread
 * never waits, and a torn copy just costs the consumer one tick. */
#define VIZ_HIST 4
static int16_t acc[VIZ_FFT_N];                   /* audio thread only */
static volatile int acc_n;
static int16_t hist[VIZ_HIST][VIZ_FFT_N];
static volatile unsigned hist_wr;                /* windows published */
static volatile unsigned hist_rd;                /* windows consumed */
static volatile unsigned hist_seq;               /* odd while copying in */

/* ------------------------------------------------------------- bar dynamics */
static float target[VIZ_BARS];                   /* px, from the last FFT */
static float cur_h[VIZ_BARS];
static float peak_h[VIZ_BARS];
static int   peak_hold[VIZ_BARS];
static float gain_max = 1.0f;                    /* decayed running max magnitude */

static u32 fft_count, fft_us;
static u32 last_fft_frame;
static int have_fft;

/* ------------------------------------------------------------------- helpers */

static int iround(float v) {
    return (int)(v >= 0.0f ? v + 0.5f : v - 0.5f);
}

static void fft_run(const int16_t *src) {
    const int n = VIZ_FFT_N;
    int i, j, len;

    /* Window into the complex buffer. */
    for (i = 0; i < n; i++) {
        fft_re[i] = (float)src[i] * win_tab[i];
        fft_im[i] = 0.0f;
    }

    /* Bit-reversal permutation. */
    for (i = 1, j = 0; i < n; i++) {
        int bit = n >> 1;
        for (; j & bit; bit >>= 1) j ^= bit;
        j ^= bit;
        if (i < j) {
            float t = fft_re[i]; fft_re[i] = fft_re[j]; fft_re[j] = t;
            t = fft_im[i]; fft_im[i] = fft_im[j]; fft_im[j] = t;
        }
    }

    /* Radix-2 DIT butterflies, twiddles e^{-2*pi*i*k/N}. */
    for (len = 2; len <= n; len <<= 1) {
        int half = len >> 1;
        int step = n / len;
        for (i = 0; i < n; i += len) {
            for (j = 0; j < half; j++) {
                float wr = tw_re[j * step], wi = tw_im[j * step];
                int a = i + j, b = i + j + half;
                float ur = fft_re[a], ui = fft_im[a];
                float vr = fft_re[b] * wr - fft_im[b] * wi;
                float vi = fft_re[b] * wi + fft_im[b] * wr;
                fft_re[a] = ur + vr;
                fft_im[a] = ui + vi;
                fft_re[b] = ur - vr;
                fft_im[b] = ui - vi;
            }
        }
    }

    mag_bin[0] = 0.0f;
    for (i = 1; i < n / 2; i++)
        mag_bin[i] = sqrtf(fft_re[i] * fft_re[i] + fft_im[i] * fft_im[i]);
}

/* Max magnitude per log band -> 0..VIZ_BAR_MAX px target, log scale. */
static void band_levels(void) {
    float pk = 0.0f;
    int k, b;

    for (k = 0; k < VIZ_BARS; k++) {
        float m = 0.0f;
        for (b = bin_lo[k]; b <= bin_hi[k]; b++)
            if (mag_bin[b] > m) m = mag_bin[b];
        target[k] = m;                 /* magnitude for now */
        if (m > pk) pk = m;
    }

    /* Auto-gain: a decaying running max so quiet tracks still fill the strip. */
    gain_max *= 0.99f;
    if (gain_max < 1e-6f) gain_max = 1e-6f;
    if (pk > gain_max) gain_max = pk;

    for (k = 0; k < VIZ_BARS; k++) {
        float ratio = target[k] / gain_max;
        float db = 20.0f * log10f(ratio + 1e-9f);
        float lvl = (db + VIZ_DB_RANGE) * ((float)VIZ_BAR_MAX / VIZ_DB_RANGE);
        if (lvl < 0.0f) lvl = 0.0f;
        if (lvl > (float)VIZ_BAR_MAX) lvl = (float)VIZ_BAR_MAX;
        target[k] = lvl;
    }
}

static void gravity_step(void) {
    int k;
    for (k = 0; k < VIZ_BARS; k++) {
        if (target[k] >= cur_h[k]) {
            cur_h[k] = target[k];                       /* instant attack */
        } else {
            cur_h[k] -= VIZ_FALL;                       /* gravity fall */
            if (cur_h[k] < target[k]) cur_h[k] = target[k];
        }
        if (cur_h[k] >= peak_h[k]) {
            peak_h[k] = cur_h[k];
            peak_hold[k] = VIZ_PEAK_HOLD;
        } else if (peak_hold[k] > 0) {
            peak_hold[k]--;
        } else {
            peak_h[k] -= VIZ_FALL;
            if (peak_h[k] < cur_h[k]) peak_h[k] = cur_h[k];
        }
    }
}

/* Publish the whole visible state: QA reads bar heights as pixels. */
static void publish_probe(void) {
    u32 sum = 0, low = 0;
    int pk_bar = 0, pk_lvl = 0;
    int k;

    for (k = 0; k < VIZ_BARS; k++) {
        int h = iround(cur_h[k]);
        if (h < 0) h = 0;
        if (h > VIZ_BAR_MAX) h = VIZ_BAR_MAX;
        probe_set(P_VIZ_BAR0 + k, (u32)h);
        sum += (u32)h;
        if (k < 8) low += (u32)h;
        if (h > pk_lvl) { pk_lvl = h; pk_bar = k; }
    }
    /* [36]: energy proxy — sum of ALL bar heights << 8. The plan's wording
     * ("low-band energy") would read 0 for the 440 Hz/1 kHz QA tones that the
     * same task step asserts > 0, so the low-8 sum rides in [62] instead. */
    probe_set(P_VIZ_ENERGY, sum << 8);
    probe_set(P_VIZ_PEAK, (u32)pk_bar);
    probe_set(P_VIZ_PEAK_LVL, (u32)pk_lvl);
    probe_set(P_VIZ_LOW, low);
    probe_set(P_VIZ_TICKS, fft_count);
    probe_set(P_VIZ_FFT_US, fft_us);
}

/* -------------------------------------------------------------------- public */

void viz_init(void) {
    int i, k;

    for (i = 0; i < VIZ_FFT_N; i++)
        win_tab[i] = 0.5f - 0.5f * cosf(2.0f * VIZ_PI * (float)i / (float)(VIZ_FFT_N - 1));
    for (k = 0; k < VIZ_FFT_N / 2; k++) {
        tw_re[k] = cosf(2.0f * VIZ_PI * (float)k / (float)VIZ_FFT_N);
        tw_im[k] = -sinf(2.0f * VIZ_PI * (float)k / (float)VIZ_FFT_N);
    }
    for (k = 0; k < VIZ_BARS; k++) {
        float flo = 40.0f * powf(400.0f, (float)k / (float)VIZ_BARS);
        float fhi = 40.0f * powf(400.0f, (float)(k + 1) / (float)VIZ_BARS);
        int lo = (int)(flo * (float)VIZ_FFT_N / (float)VIZ_FS + 0.5f);
        int hi = (int)(fhi * (float)VIZ_FFT_N / (float)VIZ_FS + 0.5f) - 1;
        if (lo < 1) lo = 1;
        if (hi < lo) hi = lo;
        if (hi > VIZ_FFT_N / 2 - 1) hi = VIZ_FFT_N / 2 - 1;
        bin_lo[k] = lo;
        bin_hi[k] = hi;
    }

    memset(acc, 0, sizeof acc);
    memset(hist, 0, sizeof hist);
    acc_n = 0;
    hist_wr = 0;
    hist_rd = 0;
    hist_seq = 0;

    for (k = 0; k < VIZ_BARS; k++) {
        target[k] = 0.0f;
        cur_h[k] = 0.0f;
        peak_h[k] = 0.0f;
        peak_hold[k] = 0;
    }
    gain_max = 1.0f;
    fft_count = 0;
    fft_us = 0;
    last_fft_frame = 0;
    have_fft = 0;

    publish_probe();
}

void viz_feed(const int16_t *stereo, int frames) {
    int i;
    for (i = 0; i < frames; i++) {
        int l = stereo[2 * i], r = stereo[2 * i + 1];
        acc[acc_n++] = (int16_t)((l + r) / 2);
        if (acc_n >= VIZ_FFT_N) {
            /* Publish every window into the history ring. With a 4096-frame
             * chunk this is 8 windows in one ~50 us burst; the consumer takes
             * one per 33 ms tick, so the analyser runs at its tick rate
             * (~22-26 updates/s) no matter how deep the audio chunk is. */
            unsigned slot = hist_wr % VIZ_HIST;
            unsigned s = hist_seq;
            acc_n = 0;
            hist_seq = s + 1;             /* odd: copy in progress */
            memcpy(hist[slot], acc, sizeof hist[0]);
            hist_seq = s + 2;
            hist_wr = hist_wr + 1;
        }
    }
}

/* Main-thread-owned copies: retries never replace the last valid waveform. */
static int16_t wave[VIZ_FFT_N];
static int16_t pending_wave[VIZ_FFT_N];

int viz_wave_sample(int i) { return (unsigned)i < VIZ_FFT_N ? wave[i] : 0; }

void viz_tick(void) {
    u32 frame = PROBE_BASE[P_FRAME];
    u32 now = sceKernelGetSystemTimeLow();
    static u32 last_us;
    int k;

    if (hist_rd != hist_wr && (u32)(now - last_us) >= VIZ_TICK_US) {
        unsigned s1, s2, wr = hist_wr;
        const int16_t *src;
        int tries = 0;

        /* The audio thread delivers a whole chunk's windows in one burst, so a
         * consumer that is behind takes the NEWEST VIZ_HIST-1 windows and drops
         * the rest (they are already > 90 ms old). Bounded backlog = at most
         * ~30 fps of fresh spectrum instead of one update per 93 ms chunk,
         * without ever lagging further behind the audio. */
        if (wr - hist_rd > VIZ_HIST - 1) hist_rd = wr - (VIZ_HIST - 1);
        src = hist[hist_rd % VIZ_HIST];

        do {
            s1 = hist_seq;
            memcpy(pending_wave, src, sizeof pending_wave);
            s2 = hist_seq;
        } while (((s1 & 1u) || s1 != s2) && ++tries < 4);

        if (!(s1 & 1u) && s1 == s2) {
            hist_rd = hist_rd + 1;    /* this window is consumed */
            {
                u32 t0 = sceKernelGetSystemTimeLow();
                memcpy(wave, pending_wave, sizeof wave);
                fft_run(wave);
                band_levels();
                fft_us = sceKernelGetSystemTimeLow() - t0;
            }
            fft_count++;
            last_fft_frame = frame;
            have_fft = 1;
            last_us = now;
        }
    }

    /* No audio for a while (stopped/paused): let the bars fall to silence. */
    if (have_fft && (u32)(frame - last_fft_frame) > VIZ_STALE_FRAMES)
        for (k = 0; k < VIZ_BARS; k++) target[k] = 0.0f;

    gravity_step();
    publish_probe();
}

int viz_bar_height(int bar) {
    if (bar < 0 || bar >= VIZ_BARS) return 0;
    return iround(cur_h[bar]);
}

int viz_peak_height(int bar) {
    if (bar < 0 || bar >= VIZ_BARS) return 0;
    return iround(peak_h[bar]);
}
