/* probe.h — QA probe block at PROBE_BASE. Layout: docs/superpowers/plans/2026-12-09-winamp-psp.md (Probe Map). */
#ifndef PROBE_H
#define PROBE_H
#include <stdint.h>
typedef uint32_t u32;
#define PROBE_BASE ((volatile u32 *)0x09E00400)
enum {
    P_MAGIC = 0, P_BUILDID, P_FRAME, P_STATUS,
    P_DECODED, P_RINGOCC, P_AUDIO_OK, P_AUDIO_ERR,
    P_TITLE_HASH, P_TITLE_LEN, P_ARTIST_HASH, P_ARTIST_LEN,
    P_TRACK_IDX, P_TRACK_CNT,
    P_FOCUS_WIN = 16, P_FOCUS_CTL, P_PLAYSTATE, P_ELAPSED, P_TOTAL,
    /* Task 6 EQ — the single source of truth for gains (src/eq.c publishes).
     * The plan's drafted rows [24..34]/[40..50] were never written by shipped
     * code except T4's provisional UI-local gains on [24..33], which Task 6
     * retired; the EQ now lives on the free band the Task 6 brief assigned:
     *   [21..30] band gains, dB*100 signed (band 0..9)
     *   [31]     reserved (0) — keeps the 21..31 run contiguous
     *   [32]     self-test result: 0 not run, 1 pass, 2 band check failed,
     *            3 preamp check failed
     *   [33]     preamp gain, dB*100 signed
     *   [34]     last self-test's MEASURED preamp gain, dB*100 (plan row 34
     *            is the preamp gain; the measured value rides one word up)
     *   [35]     last self-test duration, ms
     *   [40..49] last self-test's measured gain at each band centre, dB*100
     *   [50]     plan-style status mirror: 0 idle, 1 running, 2 pass, 3 fail */
    P_EQ_GAIN0 = 21, P_EQ_GAIN_SPARE = 31, P_EQTEST_STATUS = 32,
    P_PREAMP = 33, P_EQTEST_PREAMP = 34, P_EQTEST_MS = 35,
    /* [14]/[15] were unassigned; Task 6 uses them to prove the EQ really runs
     * on the audio thread (not just in the self-test): [14] blocks processed
     * since boot, [15] peak |sample| of the last processed block. */
    P_EQ_BLOCKS = 14, P_EQ_PEAK = 15,
    P_VIZ_ENERGY = 36, P_VIZ_PEAK,
    /* Task 7 spectrum analyser (src/viz.c). The plan's drafted rows [36]/[37]
     * are taken as: [36] energy proxy (sum of all 40 bar heights << 8),
     * [37] peak bar index 0..39 — the plan's own T7 step reads [37] as a BAR
     * index and asserts the band covering 440 Hz, so it ships as a bar index,
     * not a raw FFT bin. Appended after Task 4's words; nothing renumbered:
     *   [60] FFTs run since boot           [61] peak bar height, px
     *   [62] low-8 bar-height sum (px)     [64..103] bar heights 0..39, px
     *   [104] wall time of the last FFT+banding, microseconds */
    P_VIZ_TICKS = 60, P_VIZ_PEAK_LVL, P_VIZ_LOW,
    /* Task 6 debug/QA: the coefficients the AUDIO THREAD is actually using
     * (snapshotted in eq_process): [38] band-4 b0 in Q18, [39] preamp gain Q18,
     * [63] seqlock retries — a lost/stale coefficient publish is visible here. */
    P_EQ_DBG_B0 = 38, P_EQ_DBG_PRE,
    P_EQ_DBG_RETRY = 63,
    P_EQTEST0 = 40, P_EQTEST_LEGACY = 50,
    /* Task 4 QA hooks (additive — nothing above is renumbered):
     * [51] last action id fired by a button (ACT_* in input.h), [52] action count. */
    P_LAST_ACT = 51, P_LAST_ACT_CNT,
    /* Task 4 QA: live-frame capture. The debugger's VRAM read serves a stale
     * snapshot, so the app copies the frame it is displaying into RAM on request:
     * [53] RAM shot buffer (512x272 RGBA, stride 512), [54] bytes captured
     * (0 = none yet), [55] frame counter at capture, [56] command word —
     * write QA_SHOT_MAGIC to request a capture, the app clears it. */
    P_QA_SHOT_ADDR = 53, P_QA_SHOT_LEN, P_QA_SHOT_FRAME, P_QA_CMD = 56,
    P_QA_SHOT_HASH = 57,
    /* Task 5a QA: first playlist entry's display title (sorted order).
     * [58] FNV-32 of tracks[0].title, [59] its byte length — both 0 when the
     * playlist is empty. Appended after Task 4's words; nothing renumbered. */
    P_FIRST_TITLE_HASH = 58, P_FIRST_TITLE_LEN,
    /* Task 7: 40 live bar heights (px, 0..30), then the last FFT duration. */
    P_VIZ_BAR0 = 64, P_VIZ_FFT_US = 104,
    /* Task 8 scan-time duration estimation (src/audio.c): every scanned track
     * gets a deterministic length from its own first frame, so the playlist
     * column never shows '--:--'.
     *   [105] number of tracks with duration_est > 0
     *   [106] smallest duration_est across the playlist, seconds (0 = empty) */
    P_DUR_OK = 105, P_DUR_MIN = 106,
    /* Task 9 playback modes (src/audio.c):
     *   [107] shuffle: 0 off (sequential), 1 on (Fisher-Yates permutation)
     *   [108] repeat: 1 restart the same track, 2 all (advance + wrap, default) */
    P_SHUFFLE = 107, P_REPEAT = 108,
    /* Build 14 factory presets (src/eq.c): [109] the preset currently applied,
     * 0..17 in the Winamp EQ library order, 18 = CUSTOM (a manual band/preamp
     * edit happened after the last preset). Appended after [108]; nothing
     * above is renumbered. */
    P_PRESET = 109,
    /* Build 18 audio smoothness (src/audio.c). Appended after [109]; nothing
     * above is renumbered, P_WORDS 110 -> 112.
     *   [110] underrun count: every time the audio thread reached its output
     *         gate while playing and the ring held less than one chunk. Reset
     *         by play / stop / seek / track change (the same places gen bumps).
     *         0 over a whole track is the smooth-playback gate (tests/t10).
     *   [111] minimum ring occupancy in FRAMES (per channel) seen at that gate
     *         since the same reset. Starts at RING_FRAMES (65536 = ring
     *         capacity) meaning "no sample yet"; a healthy run stays >= one
     *         chunk (OUT_FRAMES = 4096). */
    P_UNDERRUNS = 110, P_MINOCC,
    /* Build 19 audio scheduling (src/audio.c). Appended after [111]; nothing
     * above is renumbered, P_WORDS 112 -> 113.
     *   [112] max gap between two consecutive sceAudioSRCOutputBlocking calls
     *         while playing, MICROSECONDS. The nominal cadence is one chunk
     *         (OUT_FRAMES / 44100 = 92.9 ms); a gap well past that is the
     *         audio thread waiting on the scheduler or on the ring, i.e. the
     *         residual stutter's fingerprint. Reset by play / stop / seek /
     *         track change (the same places [110]/[111] reset); 0 = no second
     *         call yet. tests/t10_smooth.py gates it at < 150000 us. */
    P_AUD_GAP,
    P_PL_TOP = 113,  /* first visible absolute playlist index */
    P_VIS_MODE = 114, P_VIS_PRESET, P_VIS_STEPS, P_VIS_ENERGY, P_VIS_RENDER_US,
    P_VIS_CRUISE = 119, P_VIS_BLEND, P_SESSION_RESTORED, P_SESSION_SAVES, P_VIS_TITLE,
    P_BROWSER_ACTIVE = 124, P_BROWSER_DEPTH, P_BROWSER_CURSOR, P_BROWSER_COUNT,
    P_BROWSER_RESULT,
    P_WORDS = 129
};
#define QA_SHOT_MAGIC 0x53484F54u   /* 'SHOT' */
enum { ST_SCAN_DONE = 1, ST_AUDIO_RES = 2, ST_PLAYING = 4, ST_DEC_ALIVE = 8, ST_AUD_ALIVE = 16 };
void probe_init(void);      /* writes magic + build id, dcache flushes */
void probe_set(int word, u32 v);
void probe_flush(void);     /* dcache writeback of the block */
#endif
