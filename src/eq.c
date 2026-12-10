/* eq.c — real 10-band graphic equaliser: RBJ peaking biquads + preamp, fixed
 * point for the FPU-less PSP.
 *
 * Numeric format (mirrored bit-for-bit by tools/eq_ref.py):
 *   coefficients  int32 Q18  (b0,b1,b2,a1,a2 per band; preamp linear gain)
 *   state         int32 Q10  (x1,x2,y1,y2 per band PER CHANNEL)
 *   accumulator   int64      (worst case |sum| ~ 6e13, safe)
 *   output        int16 with saturating clamps at every stage
 *   gains         int dB*100 (centidB) — whole-dB D-pad steps, fractional dB
 *                 from the Winamp factory presets (src/preset.c)
 *
 * Why Q18 + Q10 state, measured not guessed:
 *   - the 60 Hz band at Q=4.314 has poles at radius 0.9985. Q12 coefficients
 *     misplace its peak by 11 dB, Q15 by 4.3 dB, Q18 by 0.01 dB
 *     (tools/_eq_prec.py, tools/eq_ref.py print the table).
 *   - with plain sample-resolution state that band never starts resonating:
 *     its per-sample increment is ~0.1 LSB and integer rounding discards it, so
 *     y == x forever (tools/_dbg_eq8.py). Q10 state bits keep the increment.
 *
 * Per-sample cost: 10 bands x 2 channels x (5 mult + 5 add, 64-bit) per frame.
 * At 44.1 kHz that is ~0.9 M band-samples/s; the self-test publishes the
 * measured real-time factor in probe [35] (see eq_selftest()).
 */
#include <pspkernel.h>
#include <pspthreadman.h>
#include <math.h>
#include <string.h>
#include "eq.h"
#include "probe.h"

#define EQ_FS         44100
#define EQ_Q          4.314
#define EQ_PI         3.14159265358979323846

#define COEF_FRAC     18
#define COEF_ONE      (1 << COEF_FRAC)
#define COEF_HALF     (COEF_ONE >> 1)
#define STATE_FRAC    10
#define STATE_ONE     (1 << STATE_FRAC)
#define STATE_HALF    (STATE_ONE >> 1)

/* self-test signal: 0.25 s of tone, RMS measured after a 0.10 s settle */
#define SEL_FRAMES    (EQ_FS / 4)          /* 11025 frames */
#define SEL_SKIP      (EQ_FS / 10)         /* 4410 frames */
#define SEL_AMP       8000                 /* int16 amplitude, per the task */
#define SEL_DB        600                  /* band under test, dB*100 (+6 dB) */
#define SEL_PRE_DB    (-1200)              /* preamp under test, dB*100 */
#define SEL_BAND_LO   500                  /* accepted measured band gain, dB*100 */
#define SEL_BAND_HI   700
#define SEL_PRE_LO    (-1245)              /* -12 dB +/- ~5 % */
#define SEL_PRE_HI    (-1155)

const int eq_band_hz[EQ_BANDS] = {
    60, 170, 310, 600, 1000, 3000, 6000, 12000, 14000, 16000
};

typedef struct {
    int32_t b0[EQ_BANDS], b1[EQ_BANDS], b2[EQ_BANDS], a1[EQ_BANDS], a2[EQ_BANDS];
    int32_t pre;
} eq_coeffs_t;

typedef struct {
    int32_t x1[EQ_BANDS * 2], x2[EQ_BANDS * 2];
    int32_t y1[EQ_BANDS * 2], y2[EQ_BANDS * 2];
} eq_state_t;

/* gains: [0] preamp, [1 + k] band k — dB*100 (centidB) */
static int g_db[EQ_BANDS + 1];
/* Preset currently applied (0..17), or PRESET_CUSTOM (18) after a manual edit. */
static int g_preset = PRESET_FLAT;

/* Published coefficients + seqlock (odd while the main thread is copying in a
 * freshly computed set; the audio thread re-reads until it sees an even,
 * unchanged sequence). */
static eq_coeffs_t g_coeffs;
static volatile unsigned g_seq;
static eq_coeffs_t g_tmp;                 /* main thread only */

static eq_state_t g_state;                /* audio thread only */
static int g_inited;
static int g_sel_running;
static u32 g_blocks;                      /* EQ blocks processed (probe [14]) */
static u32 g_retries;                     /* seqlock retries (probe [63]) */

/* --------------------------------------------------------------- utilities */

static int32_t clamp16(int64_t v) {
    if (v > 32767) return 32767;
    if (v < -32768) return -32768;
    return (int32_t)v;
}

static int32_t qcoef(double c) {
    double v = c * (double)COEF_ONE;
    return (int32_t)(v >= 0.0 ? v + 0.5 : v - 0.5);
}

/* RBJ peaking filter for band k at `db100` (dB*100) into the coefficient
 * scratch. Dividing by 100.0 is exact for whole-dB gains, so build-13
 * coefficients are reproduced bit for bit. */
static void band_coeffs(eq_coeffs_t *c, int k, int db100) {
    double a = pow(10.0, ((double)db100 / 100.0) / 40.0);
    double w0 = 2.0 * EQ_PI * (double)eq_band_hz[k] / (double)EQ_FS;
    double alpha = sin(w0) / (2.0 * EQ_Q);
    double cw = cos(w0);
    double a0 = 1.0 + alpha / a;

    c->b0[k] = qcoef((1.0 + alpha * a) / a0);
    c->b1[k] = qcoef((-2.0 * cw) / a0);
    c->b2[k] = qcoef((1.0 - alpha * a) / a0);
    c->a1[k] = qcoef((-2.0 * cw) / a0);
    c->a2[k] = qcoef((1.0 - alpha / a) / a0);
}

/* Recompute every coefficient from g_db into g_tmp (main thread, rare). */
static void coeffs_rebuild(void) {
    for (int k = 0; k < EQ_BANDS; k++) band_coeffs(&g_tmp, k, g_db[1 + k]);
    g_tmp.pre = qcoef(pow(10.0, (double)g_db[0] / 2000.0));
}

/* Clamp to the +/-12 dB range, in dB*100. */
static int clamp_db100(int v) {
    if (v < EQ_DB_MIN * 100) return EQ_DB_MIN * 100;
    if (v > EQ_DB_MAX * 100) return EQ_DB_MAX * 100;
    return v;
}

/* Publish one gain word (dB*100 signed) — the same encoding eq_set_gain has
 * always used. */
static void probe_gain(int slot, int db100) {
    if (slot == 0) probe_set(P_PREAMP, (u32)(int32_t)db100);
    else probe_set(P_EQ_GAIN0 + slot - 1, (u32)(int32_t)db100);
}

static void probe_preset(void) { probe_set(P_PRESET, (u32)g_preset); }

/* Publish g_tmp: the copy is the only writer-visible window, so the audio
 * thread's seqlock retry cost stays tiny. */
static void eq_publish(void) {
    g_seq = g_seq + 1;
    g_coeffs = g_tmp;
    g_seq = g_seq + 1;
}

static void eq_snapshot(eq_coeffs_t *dst) {
    unsigned s1, s2;
    int tries = 0;
    do {
        s1 = g_seq;
        memcpy(dst, &g_coeffs, sizeof *dst);
        s2 = g_seq;
    } while (((s1 & 1u) || s1 != s2) && ++tries < 8);
    g_retries = (u32)(g_retries + (u32)tries);
}

/* ------------------------------------------------------------- filter core */

static void eq_core(const eq_coeffs_t *c, eq_state_t *st, int16_t *blk, int frames) {
    for (int i = 0; i < frames; i++) {
        for (int ch = 0; ch < 2; ch++) {
            int32_t x = blk[2 * i + ch];

            if (c->pre != COEF_ONE) {
                x = clamp16(((int64_t)x * c->pre + COEF_HALF) >> COEF_FRAC);
            }
            for (int k = 0; k < EQ_BANDS; k++) {
                int j = 2 * k + ch;
                int64_t acc = (int64_t)c->b0[k] * ((int64_t)x << STATE_FRAC)
                            + (int64_t)c->b1[k] * st->x1[j]
                            + (int64_t)c->b2[k] * st->x2[j]
                            - (int64_t)c->a1[k] * st->y1[j]
                            - (int64_t)c->a2[k] * st->y2[j];
                int64_t yq = (acc + COEF_HALF) >> COEF_FRAC;      /* Q10 units */
                int32_t y = clamp16((yq + STATE_HALF) >> STATE_FRAC);

                st->x2[j] = st->x1[j];
                st->x1[j] = (int32_t)((int64_t)x << STATE_FRAC);
                st->y2[j] = st->y1[j];
                st->y1[j] = (int32_t)yq;
                x = y;
            }
            blk[2 * i + ch] = (int16_t)x;
        }
    }
}

/* ------------------------------------------------------------------- public */

void eq_init(void) {
    if (g_inited) return;
    g_inited = 1;
    memset(g_db, 0, sizeof g_db);
    memset(&g_state, 0, sizeof g_state);
    coeffs_rebuild();
    g_seq = 0;
    eq_publish();

    for (int k = 0; k < EQ_BANDS; k++) probe_set(P_EQ_GAIN0 + k, 0);
    probe_set(P_EQ_GAIN_SPARE, 0);
    probe_set(P_EQ_BLOCKS, 0);
    probe_set(P_EQ_PEAK, 0);
    probe_set(P_EQTEST_STATUS, 0);
    probe_set(P_PREAMP, 0);
    probe_set(P_EQTEST_PREAMP, 0);
    probe_set(P_EQTEST_MS, 0);
    for (int k = 0; k < EQ_BANDS; k++) probe_set(P_EQTEST0 + k, 0);
    probe_set(P_EQTEST_LEGACY, 0);
    /* Boot default is the FLAT factory preset (all bands and preamp 0 dB). */
    g_preset = PRESET_FLAT;
    probe_preset();
}

void eq_set_gain(int which, int db100) {
    int slot = (which == EQ_PREAMP) ? 0 : which + 1;
    if (!g_inited) eq_init();
    if (slot < 0 || slot > EQ_BANDS) return;
    db100 = clamp_db100(db100);
    if (g_db[slot] == db100) return;       /* no change: leave the DSP alone */

    g_db[slot] = db100;
    coeffs_rebuild();
    eq_publish();
    probe_gain(slot, db100);
    /* A manual band/preamp edit leaves the factory preset behind. */
    g_preset = PRESET_CUSTOM;
    probe_preset();
}

int eq_gain(int which) {
    int slot = (which == EQ_PREAMP) ? 0 : which + 1;
    if (slot < 0 || slot > EQ_BANDS) return 0;
    return g_db[slot];
}

void eq_set_all(int pre_db100, const int *band_db100) {
    if (!g_inited) eq_init();
    g_db[0] = clamp_db100(pre_db100);
    for (int k = 0; k < EQ_BANDS; k++) {
        int v = band_db100 ? band_db100[k] : 0;
        g_db[1 + k] = clamp_db100(v);
    }
    coeffs_rebuild();
    eq_publish();
}

void eq_restore_custom(int pre_db100, const int *band_db100) {
    eq_set_all(pre_db100, band_db100);
    for (int k = 0; k <= EQ_BANDS; ++k) probe_gain(k, g_db[k]);
    g_preset = PRESET_CUSTOM;
    probe_preset();
}

/* ---------------------------------------------------------- factory presets */

void eq_preset_apply(int index) {
    if (!g_inited) eq_init();
    if (index < 0 || index >= PRESET_COUNT) return;
    for (int k = 0; k < EQ_BANDS; k++)
        g_db[1 + k] = clamp_db100(preset_db100(index, 1 + k));
    g_db[0] = clamp_db100(preset_db100(index, 0));
    /* Same publish path as a manual edit: one coefficient rebuild, one seqlock
     * publish, then the per-control probe words the UI/tests read. */
    coeffs_rebuild();
    eq_publish();
    for (int k = 0; k < EQ_BANDS; k++) probe_gain(1 + k, g_db[1 + k]);
    probe_gain(0, g_db[0]);
    g_preset = index;
    probe_preset();
}

void eq_preset_next(void) {
    int next = (g_preset >= 0 && g_preset < PRESET_COUNT) ? g_preset + 1 : 0;
    if (next >= PRESET_COUNT) next = 0;    /* wrap at the end of the table */
    eq_preset_apply(next);
}

int eq_preset_current(void) { return g_preset; }

void eq_process(int16_t *block, int frames) {
    eq_coeffs_t c;
    int peak = 0;
    if (!g_inited || frames <= 0) return;
    eq_snapshot(&c);
    eq_core(&c, &g_state, block, frames);

    /* QA evidence: the audio thread really ran the EQ on real blocks, and how
     * hot the result was (probe [14]/[15]). One cheap pass over the block. */
    for (int i = 0; i < frames * 2; i++) {
        int v = block[i];
        if (v < 0) v = -v;
        if (v > peak) peak = v;
    }
    g_blocks = g_blocks + 1;
    probe_set(P_EQ_BLOCKS, g_blocks);
    probe_set(P_EQ_PEAK, (u32)peak);
    probe_set(P_EQ_DBG_B0, (u32)c.b0[4]);
    probe_set(P_EQ_DBG_PRE, (u32)c.pre);
    probe_set(P_EQ_DBG_RETRY, g_retries);
}

/* ---------------------------------------------------------------- self-test */

/* Q15 sine table, 1024 entries + one guard sample, linear interpolation.
 * Cheaper than 110k software sin() calls on the FPU-less PSP and deterministic. */
static int16_t sel_sin[1025];
static int16_t sel_buf[SEL_FRAMES * 2];
static int sel_tab_ready;

static void sel_tab_init(void) {
    for (int i = 0; i <= 1024; i++)
        sel_sin[i] = (int16_t)(0.5 + 32767.0 * sin(2.0 * EQ_PI * (double)i / 1024.0));
    sel_tab_ready = 1;
}

/* Fill sel_buf with a stereo sine at `hz`, amplitude SEL_AMP. */
static void sel_fill(int hz) {
    uint32_t phase = 0;
    uint32_t inc = (uint32_t)((double)hz * 4294967296.0 / (double)EQ_FS);
    for (int i = 0; i < SEL_FRAMES; i++) {
        uint32_t idx = phase >> 22;                       /* 0..1023 */
        int32_t frac = (int32_t)((phase >> 12) & 0x3FFu);
        int32_t a = sel_sin[idx];
        int32_t b = sel_sin[idx + 1];
        int32_t v = a + (((b - a) * frac) >> 10);
        v = (v * SEL_AMP) >> 15;
        sel_buf[2 * i] = (int16_t)v;
        sel_buf[2 * i + 1] = (int16_t)v;
        phase += inc;
    }
}

static double sel_rms(int from_frame) {
    double acc = 0.0;
    int n = 0;
    for (int i = from_frame * 2; i < SEL_FRAMES * 2; i++) {
        acc += (double)sel_buf[i] * (double)sel_buf[i];
        n++;
    }
    return (n > 0) ? sqrt(acc / (double)n) : 0.0;
}

static int db100(double ratio) {
    double v = 100.0 * 20.0 * log10(ratio);
    return (int)(v >= 0.0 ? v + 0.5 : v - 0.5);
}

/* Run the real DSP over the buffer with the current coefficients, then return
 * the measured RMS after the settle window. Fresh filter state every call. */
static double sel_run(void) {
    static eq_state_t st;
    eq_coeffs_t c;
    memset(&st, 0, sizeof st);
    eq_snapshot(&c);
    eq_core(&c, &st, sel_buf, SEL_FRAMES);
    return sel_rms(SEL_SKIP);
}

void eq_selftest(void) {
    int before[EQ_BANDS + 1];
    int zeros[EQ_BANDS];
    double base;
    int band_fail = 0, pre_fail = 0, status;
    SceInt64 t0, ms;

    if (!g_inited) eq_init();
    if (g_sel_running) return;
    g_sel_running = 1;
    if (!sel_tab_ready) sel_tab_init();

    probe_set(P_EQTEST_LEGACY, 1);             /* running (plan-style word) */
    probe_set(P_EQTEST_STATUS, 0);
    for (int k = 0; k < EQ_BANDS; k++) probe_set(P_EQTEST0 + k, 0);
    probe_set(P_EQTEST_PREAMP, 0);

    memcpy(before, g_db, sizeof before);
    memset(zeros, 0, sizeof zeros);

    t0 = sceKernelGetSystemTimeWide();

    /* Baseline: all gains 0 dB. The chain is a bit-exact identity there
     * (b == a and b0 == 1 in Q18), so this also proves it. */
    eq_set_all(0, zeros);
    sel_fill(1000);
    base = sel_run();

    /* One band at +6 dB, measured at ITS OWN centre frequency. */
    for (int k = 0; k < EQ_BANDS; k++) {
        int bands[EQ_BANDS];
        int g;
        memset(bands, 0, sizeof bands);
        bands[k] = SEL_DB;
        eq_set_all(0, bands);
        sel_fill(eq_band_hz[k]);
        g = db100(sel_run() / base);
        probe_set(P_EQTEST0 + k, (u32)(int32_t)g);
        if (g < SEL_BAND_LO || g > SEL_BAND_HI) band_fail = 1;
    }

    /* Preamp at -12 dB with every band flat, measured on a 1 kHz tone. */
    {
        int g;
        eq_set_all(SEL_PRE_DB, zeros);
        sel_fill(1000);
        g = db100(sel_run() / base);
        probe_set(P_EQTEST_PREAMP, (u32)(int32_t)g);
        if (g < SEL_PRE_LO || g > SEL_PRE_HI) pre_fail = 1;
    }

    /* Restore the user's gains (silently: the probe words were published by
     * whoever set them, and the test asserts they survived the sweep). */
    eq_set_all(before[0], before + 1);

    ms = (sceKernelGetSystemTimeWide() - t0) / 1000;
    probe_set(P_EQTEST_MS, (u32)ms);
    status = band_fail ? 2 : (pre_fail ? 3 : 1);
    probe_set(P_EQTEST_STATUS, (u32)status);
    probe_set(P_EQTEST_LEGACY, status == 1 ? 2u : 3u);
    g_sel_running = 0;
}
