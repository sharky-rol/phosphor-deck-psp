/* audio.c — playlist scan (Task 5a) + the playback engine (Task 5b).
 *
 * Pipeline, all in this one translation unit (the ring layout is part of the
 * contract for T6/T7, see docs/superpowers/plans/2026-12-09-winamp-psp.md):
 *
 *   decode thread (0x1F)            audio thread (0x1F)
 *   fopen/fseek past ID3v2   ->  SPSC ring  ->  sceAudioSRCChReserve(4096,44100,2)
 *   minimp3 -> staging 4096      int16 stereo   4096 frames -> sceAudioSRCOutputBlocking
 *
 * Build 18 (audio smoothness): the output chunk is 4096 frames (93 ms) and the
 * audio thread prebuffers three chunks (~280 ms) before its first output call.
 * With the old 1024-frame chunk (23 ms), a Memory Stick read or a decode
 * preemption could leave the audio thread without PCM for its next submission. The decode thread now runs at the same priority as the audio
 * thread (0x20) and reads 32 KiB at a time (one read covers ~2 s of 128 kbps
 * audio), so refills are single large card transactions instead of a stream of
 * small ones.
 *
 * Build 19 (scheduling residual): build 18's deeper buffers cut the stutter but
 * did not remove it on real hardware, because a 93 ms chunk only helps if the
 * audio thread is scheduled when it asks. All three threads used to sit at the
 * same priority (main 0x20 by crt0 default, audio 0x20, decode 0x20) while the
 * main loop spun drawing frames at 100% CPU, so the audio thread waited for a
 * round-robin slice at every chunk boundary. Now the layout is explicit
 * (lower number = higher priority on the PSP):
 *
 *   audio thread   0x1F   must preempt a spinning main thread instantly
 *   decode thread  0x1F   feeds the ring; must not queue behind UI draws
 *   main thread    0x20   frame-capped at ~60 fps (src/main.c), so it is idle
 *                         most of each frame instead of spinning
 *
 * and the startup prebuffer is five chunks (~465 ms) so the driver starts
 * several chunks deep instead of exactly three.
 * OUT_FRAMES / PREBUF_CHUNKS are overridable (build.sh takes extra -D flags) so
 * the pre-build-18 low-latency path can be rebuilt for an A/B measurement:
 *   bash tools/psp/build.sh OLD "-DOUT_FRAMES=1024 -DPREBUF_CHUNKS=1"
 *
 * Concurrency rules (no locks, no kernel semaphores):
 *   - ring_wr is written ONLY by the decode thread, ring_rd ONLY by the audio
 *     thread. avail = wr - rd works across the u32 wrap; indices are masked.
 *   - The main thread signals a flush with flush_seq; the producer stops while
 *     `dec_run == 0`, the consumer drains and only when it observes avail == 0
 *     resets rd to wr (the plan's "reset wr=rd only when avail==0" rule) and
 *     acks with flush_done. ring_flush() waits for that ack (2 s cap).
 *   - Every other shared scalar is a volatile word written by one side and read
 *     by the others: play_state, cur_idx, gen, start_byte, seek_frames,
 *     frames_written, track_ended, total_sec, cur_kbps, cur_hz, dec_frames.
 *
 * Probe contract (src/probe.h, plan Probe Map):
 *   [3]  status bits: scan_done|audio_res|playing|dec_alive|aud_alive
 *   [4]  MP3 frames decoded since boot      [5]  ring occupancy (frames)
 *   [6]  successful SRC output calls        [7]  last audio API rc (!= 0)
 *   [8..11] current title/artist FNV-32 + byte length
 *   [12] current track index                [13] playlist count
 *   [18] play state 0/1/2   [19] elapsed s  [20] total s (CBR estimate)
 *   [58]/[59] track 0 display-title FNV-32/len (Task 5a)
 *   [110] underruns: times the audio thread found < 1 chunk in the ring while
 *         playing (build 18) — 0 across a whole track is the smooth-play gate
 *   [111] min ring occupancy, frames (per channel) observed at the output gate
 *         since play/seek/track change; RING_FRAMES means "no sample yet"
 *   [112] max gap between consecutive OutputBlocking calls while playing,
 *         microseconds (build 19) — the scheduler/ring stall fingerprint
 *
 * Track-end behaviour: the main loop (audio_tick) consumes `track_ended` and
 * applies the repeat mode — ONE restarts the same track, ALL advances
 * (permutation when shuffle is on) and wraps at the end.
 * Shuffle replaces the sequential order with a Fisher-Yates permutation of all
 * indices (src/probe.h [107]/[108]).
 */
#include <pspkernel.h>
#include <pspthreadman.h>
#include <pspaudio.h>
#include <psputils.h>
#include <pspiofilemgr.h>
#include <stdio.h>
#include <stdlib.h>
#include <limits.h>
#include <string.h>
#include <strings.h>
#include "minimp3.h"
#include "audio.h"
#include "eq.h"
#include "viz.h"
#include "probe.h"

#define MUSIC_DIR   "ms0:/MUSIC"
#define SRC_RATE    44100
/* Build 18: 1024 -> 4096 frames (93.0 ms at 44.1 kHz). The reserve below books
 * this many frames per SRC descriptor. Overridable for the A/B build documented
 * in the file header. */
#ifndef OUT_FRAMES
#define OUT_FRAMES  4096                 /* SRC block, frames per channel */
#endif
#ifndef PREBUF_CHUNKS
#define PREBUF_CHUNKS 5                  /* build 19: ~465 ms of startup prebuffer */
#endif
#define CHUNK       4096                 /* interleaved samples per ring write */
#define RING_FRAMES 65536                /* 1.5 s at 44.1 kHz */
#define RING_N      (RING_FRAMES * 2)    /* interleaved int16 samples */
#define DEC_STACK   0xC000
#define AUD_STACK   0x8000
#define INBUF_BYTES 32768                /* decode read block: one big card read */
/* Build 19 thread priorities (lower number = higher priority on the PSP).
 * The main/UI thread is pinned to 0x20 in src/main.c; both worker threads sit
 * one step above it so neither ever waits behind a UI draw. */
#define AUD_THREAD_PRIO  0x1F
#define DEC_THREAD_PRIO  0x1F

/* ------------------------------------------------------------------- model */

static track_t tracks[MAX_TRACKS];
static volatile int n_tracks;
static uint32_t status_flags;
static uint32_t first_title_hash, first_title_len;

/* ------------------------------------------------------------------- ring */

static int16_t ring[RING_N];
static volatile uint32_t ring_wr, ring_rd;

/* ------------------------------------------------------------ thread state */

static volatile int play_state;          /* 0 stop, 1 play, 2 pause */
static volatile int cur_idx = -1;        /* track the consumer wants */
static volatile int gen;                 /* bumps on play/seek/track change */
static volatile int dec_run = 1;         /* producer gate (0 while flushing) */
static volatile int track_ended;
static volatile uint32_t flush_seq, flush_done;
static volatile uint32_t frames_written; /* frames produced since the last gen */
static volatile int seek_frames;         /* frames skipped by the last seek */
static volatile long start_byte;         /* where the decoder must seek on open */
static volatile int total_sec;
static volatile int cur_kbps, cur_hz;
static volatile uint32_t dec_frames;     /* MP3 frames decoded since boot */
static volatile u32 audio_ok, audio_err;

/* Build 18 smoothness stats, written by the audio thread, reset by the main
 * thread on play/stop/seek/track change (same places gen bumps). */
static volatile u32 aud_underruns;       /* output-gate hits while playing */
static volatile u32 aud_min_avail;       /* min ring frames seen at that gate */
/* Build 19: longest gap between two consecutive OutputBlocking calls, us. */
static volatile u32 aud_gap_us;

/* Written by the decode thread on open, read by the transport (seek maths). */
static volatile long file_size;
static volatile long tag_v2;
static volatile int has_v1;

static SceUID dec_thid = -1, aud_thid = -1;

/* ------------------------------------------------- playback modes (Task 9) */
static int shuffle_on;                  /* 0 sequential, 1 permutation order */
static int repeat_mode;                 /* REPEAT_ONE / REPEAT_ALL */
static uint32_t play_serial;            /* main-thread track starts, not seeks */
static int perm[MAX_TRACKS];            /* shuffle order (track indices) */
static int perm_n;                      /* tracks covered by perm (0 = stale) */
static int perm_pos;                    /* slot of cur_idx inside perm */
static uint32_t rng_state;

/* --------------------------------------------------------------- utilities */

/* FNV-32 (device and tests share this exact spec):
 * h = 0x811c9dc5; per byte: h ^= b; h *= 0x01000193 (mod 2^32). */
static uint32_t fnv32(const char *s) {
    const unsigned char *p = (const unsigned char *)s;
    uint32_t h = 0x811c9dc5u;
    while (*p) {
        h ^= (uint32_t)*p++;
        h *= 0x01000193u;
    }
    return h;
}

int audio_is_mp3(const char *name) {
    size_t n = strlen(name);
    const char *e;
    if (n < 4) return 0;
    e = name + n - 4;
    return e[0] == '.' &&
           (e[1] == 'm' || e[1] == 'M') &&
           (e[2] == 'p' || e[2] == 'P') &&
           (e[3] == '3');
}

static int cmp_track(const void *a, const void *b) {
    return strcmp(((const track_t *)a)->path, ((const track_t *)b)->path);
}

/* Scan-time duration estimate, independent of playback (Task 8).
 *
 * Opens the file, skips the ID3v2 tag and any ID3v1 trailer, decodes the first
 * real MP3 frame for its bitrate, then derives the length from the audio byte
 * span: sec = (size - v2 - v1) * 8 / (kbps * 1000). Deterministic for every
 * track (tagged or filename-fallback), so the playlist column is filled from
 * the first frame after boot instead of only after a track has played.
 * Returns 0 for unreadable/undecodable files (UI then shows '--:--'). */
static int estimate_duration(const char *path) {
    static mp3dec_t dec;
    static uint8_t buf[16384];
    static int16_t pcm[MINIMP3_MAX_SAMPLES_PER_FRAME];
    mp3dec_frame_info_t info;
    FILE *f;
    long size, span;
    uint32_t v2;
    int have, boff = 0, sec = 0;

    f = fopen(path, "rb");
    if (!f) return 0;
    if (fseek(f, 0, SEEK_END) != 0) { fclose(f); return 0; }
    size = ftell(f);
    v2 = id3_v2_size(path);
    if (size <= 0 || size <= (long)v2) { fclose(f); return 0; }
    span = size - (long)v2;
    if (size >= 128) {                     /* ID3v1 block is not audio */
        unsigned char tail[3];
        if (fseek(f, size - 128, SEEK_SET) == 0 &&
            fread(tail, 1, sizeof tail, f) == sizeof tail &&
            memcmp(tail, "TAG", 3) == 0)
            span -= 128;
    }
    if (span <= 0) { fclose(f); return 0; }
    if (fseek(f, (long)v2, SEEK_SET) != 0) { fclose(f); return 0; }
    have = (int)fread(buf, 1, sizeof buf, f);
    fclose(f);
    if (have <= 0) return 0;

    mp3dec_init(&dec);
    while (boff < have) {
        int samples = mp3dec_decode_frame(&dec, buf + boff, have - boff, pcm, &info);
        if (info.frame_bytes <= 0) break;          /* no header in the buffer */
        boff += info.frame_bytes;
        if (samples > 0 && info.bitrate_kbps > 0) {
            sec = (int)(span * 8 / ((long)info.bitrate_kbps * 1000));
            break;
        }
    }
    return sec > 0 ? sec : 0;
}

static void publish_first(void) {
    if (n_tracks > 0) {
        first_title_hash = fnv32(tracks[0].title);
        first_title_len = (uint32_t)strlen(tracks[0].title);
    } else {
        first_title_hash = 0;
        first_title_len = 0;
    }
}

static uint32_t ring_avail_samples(void) { return ring_wr - ring_rd; }
static uint32_t ring_free_samples(void)  { return RING_N - ring_avail_samples(); }

static void ring_reset(void) {
    ring_wr = 0;
    ring_rd = 0;
}

/* Drain the ring and reset both indices. The producer is stopped by dec_run=0;
 * the consumer acks only after it observed avail == 0. 2 s hard timeout. */
static void ring_flush(void) {
    int spin = 0;
    flush_seq = flush_seq + 1;
    flush_done = 0;
    dec_run = 0;
    while (flush_done != flush_seq && spin < 400) {   /* 400 * 5 ms = 2 s */
        sceKernelDelayThread(5000);
        spin++;
    }
    dec_run = 1;
}

/* Fresh underrun / min-occupancy statistics for a new playback position. The
 * audio thread also resets on the gen bump it observes; doing it from the main
 * thread as well means probe [110]/[111] read the new value the instant the
 * user presses play/seek instead of one block later. */
static void aud_stats_reset(void) {
    aud_underruns = 0;
    aud_min_avail = RING_FRAMES;          /* capacity = "no sample yet" */
    aud_gap_us = 0;
    probe_set(P_UNDERRUNS, 0);
    probe_set(P_MINOCC, RING_FRAMES);
    probe_set(P_AUD_GAP, 0);
}

/* -------------------------------------------------------------- decode side */

/* Open track cur_idx at byte `start`, publish the file geometry for seeks. */
static int dec_open(FILE **fp, long start) {
    FILE *f;
    long size;
    uint32_t v2;
    int v1 = 0;

    f = fopen(tracks[cur_idx].path, "rb");
    if (!f) return -1;
    fseek(f, 0, SEEK_END);
    size = ftell(f);
    v2 = id3_v2_size(tracks[cur_idx].path);
    if (size >= 128) {
        unsigned char tail[128];
        fseek(f, size - 128, SEEK_SET);
        if (fread(tail, 1, sizeof tail, f) == sizeof tail && memcmp(tail, "TAG", 3) == 0)
            v1 = 1;
    }
    if (start < (long)v2) start = (long)v2;
    if (size > 0 && start > size) start = size;
    fseek(f, start, SEEK_SET);

    file_size = size;
    tag_v2 = (long)v2;
    has_v1 = v1;
    total_sec = 0;          /* recomputed from the first decoded frame */
    *fp = f;
    return 0;
}

static int dec_thread(SceSize args, void *argp) {
    static mp3dec_t dec;
    static uint8_t inbuf[INBUF_BYTES];
    static int16_t pcm[MINIMP3_MAX_SAMPLES_PER_FRAME];
    static int16_t stg[2 * CHUNK];       /* staging: interleaved samples */

    FILE *f = 0;
    int seen_gen = -1;
    int have = 0, boff = 0, eof = 0, ended = 0, got_frames = 0;
    int stg_n = 0;
    uint32_t produced = 0;

    (void)args; (void)argp;
    status_flags |= ST_DEC_ALIVE;
    mp3dec_init(&dec);

    for (;;) {
        mp3dec_frame_info_t info;

        if (play_state != 1 || cur_idx < 0 || cur_idx >= n_tracks || !dec_run) {
            sceKernelDelayThread(10000);
            continue;
        }

        /* ---- (re)open on a new generation: play, seek or track change ---- */
        if (seen_gen != gen) {
            if (f) { fclose(f); f = 0; }
            seen_gen = gen;
            ended = 0;
            have = boff = 0;
            eof = 0;
            got_frames = 0;
            stg_n = 0;
            produced = 0;
            mp3dec_init(&dec);
            if (dec_open(&f, start_byte) != 0) {
                play_state = 0;            /* unreadable file: stop honestly */
                probe_set(P_PLAYSTATE, 0);
                continue;
            }
            frames_written = 0;
            continue;
        }

        if (!f || ended) { sceKernelDelayThread(10000); continue; }

        /* ---- drain staging into the ring, a CHUNK at a time ---- */
        if (stg_n >= CHUNK) {
            if (ring_free_samples() < CHUNK) {
                sceKernelDelayThread(2000);
                continue;
            }
            {
                uint32_t w = ring_wr;
                for (int i = 0; i < CHUNK; i++) ring[(w + (uint32_t)i) & (RING_N - 1)] = stg[i];
                ring_wr = w + CHUNK;
            }
            produced += CHUNK / 2;
            frames_written = produced;
            stg_n -= CHUNK;
            if (stg_n > 0) memmove(stg, stg + CHUNK, (size_t)stg_n * sizeof(int16_t));
            continue;
        }

        /* ---- refill the byte buffer when it runs short ----
         * Build 18: the buffer is 32 KiB, so a refill is one large card read
         * (~28 KiB typical) instead of four 8 KiB-served reads. Fewer, bigger
         * transactions mean shorter worst-case stalls on real Memory Stick
         * hardware; the 4 KiB floor keeps a frame or two of lookahead. */
        if (have - boff < 4096 && !eof) {
            int rem = have - boff;
            int got;
            if (rem > 0) memmove(inbuf, inbuf + boff, (size_t)rem);
            have = rem;
            boff = 0;
            got = (int)fread(inbuf + have, 1, sizeof inbuf - (size_t)have, f);
            if (got > 0) have += got;
            else eof = 1;
        }

        /* ---- one MP3 frame ---- */
        {
            int samples = mp3dec_decode_frame(&dec, inbuf + boff, have - boff,
                                              pcm, &info);
            if (info.frame_bytes > 0) boff += info.frame_bytes;

            if (samples > 0) {
                if (!got_frames && info.bitrate_kbps > 0 && file_size > 0) {
                    long span = file_size - tag_v2;
                    total_sec = (int)(span * 8 / ((long)info.bitrate_kbps * 1000));
                    if (total_sec < 1) total_sec = 1;
                    if (cur_idx >= 0 && cur_idx < n_tracks)
                        tracks[cur_idx].duration_est = total_sec;
                }
                cur_kbps = info.bitrate_kbps;
                cur_hz = info.hz;
                got_frames = 1;
                dec_frames = dec_frames + 1;

                /* append to staging, duplicating mono into our stereo ring */
                if (info.channels == 2) {
                    for (int i = 0; i < samples * 2 && stg_n < 2 * CHUNK; i++)
                        stg[stg_n++] = pcm[i];
                } else {
                    for (int i = 0; i < samples && stg_n + 2 <= 2 * CHUNK; i++) {
                        stg[stg_n++] = pcm[i];
                        stg[stg_n++] = pcm[i];
                    }
                }
                continue;
            }

            if (info.frame_bytes > 0) continue;      /* header-only frame: skip */

            /* nothing decodable in the buffer */
            if (!eof) {                              /* buffer too small: refill */
                have = 0;
                boff = 0;
                continue;
            }
            if (!ended) {                            /* real end of track */
                ended = 1;
                track_ended = 1;
            }
            sceKernelDelayThread(10000);
        }
    }
    return 0;
}

/* --------------------------------------------------------------- audio side */

/* SRC arms a descriptor pointing at our PCM, not a copy. A successful call
 * can return while its own block is playing; it is the NEXT successful call
 * that guarantees this block can be overwritten. See PPSSPP docs/sceAudio.md.
 * Align each slot independently, including with an overridden OUT_FRAMES. */
typedef struct __attribute__((aligned(64))) {
    int16_t pcm[OUT_FRAMES * 2];
} SrcBlock;
static SrcBlock out_blocks[2];

static int aud_thread(SceSize args, void *argp) {
    int rc = sceAudioSRCChReserve(OUT_FRAMES, SRC_RATE, 2);
    unsigned next_out = 0;           /* only advance on a successful submission */
    uint32_t seen_flush = 0;
    int seen_gen = -1;
    int started = 0;             /* 0 = still filling the startup prebuffer */
    uint32_t last_out_us = 0;    /* build 19: entry time of the last output call */

    (void)args; (void)argp;
    if (rc < 0) {
        audio_err = (u32)rc;
        probe_set(P_AUDIO_ERR, (u32)rc);
    } else {
        status_flags |= ST_AUDIO_RES;
    }
    status_flags |= ST_AUD_ALIVE;

    for (;;) {
        /* Play / stop / seek / track change: fresh smoothness statistics. The
         * ring starts empty, so the next output waits for the prebuffer. */
        if (seen_gen != gen) {
            seen_gen = gen;
            started = 0;
            last_out_us = 0;                  /* build 19: new gap window */
            aud_underruns = 0;
            aud_min_avail = RING_FRAMES;      /* "no sample yet" = capacity */
            aud_gap_us = 0;
            probe_set(P_UNDERRUNS, 0);
            probe_set(P_MINOCC, RING_FRAMES);
            probe_set(P_AUD_GAP, 0);
        }
        if (seen_flush != flush_seq) {
            /* Flush request: drop audio without output until avail == 0, then
             * (and only then) reset rd to wr and ack. */
            uint32_t a = ring_avail_samples();
            if (a == 0) {
                ring_rd = ring_wr;
                seen_flush = flush_seq;
                flush_done = flush_seq;
            } else {
                uint32_t drop = (a > (uint32_t)(OUT_FRAMES * 2)) ? (uint32_t)(OUT_FRAMES * 2) : a;
                ring_rd = ring_rd + drop;
            }
            started = 0;                      /* prebuffer again after a flush */
            last_out_us = 0;                  /* build 19: no gap across a flush */
            sceKernelDelayThread(2000);
            continue;
        }
        if (rc < 0 || play_state != 1) {
            started = 0;                      /* pause/resume re-prebuffers */
            last_out_us = 0;                  /* build 19: not an intra-play gap */
            sceKernelDelayThread(5000);
            continue;
        }
        {
            uint32_t avail = ring_avail_samples();

            if (!started) {
                /* Startup gate (build 19): ~465 ms (five chunks) of audio
                 * queued before the first blocking output, so the driver never
                 * starts on a half-empty ring and the first few chunk boundaries
                 * have slack while the decode thread fills the rest. Not counted
                 * as an underrun: the ring is supposed to be filling here. */
                if (avail < (uint32_t)(OUT_FRAMES * 2 * PREBUF_CHUNKS)) {
                    sceKernelDelayThread(5000);
                    continue;
                }
                started = 1;
                last_out_us = 0;              /* build 19: gap window starts here */
            } else if (avail < (uint32_t)(OUT_FRAMES * 2)) {
                /* The driver wanted a chunk and the ring had less than one:
                 * this is the stutter the user heard. Count every hit. */
                aud_underruns = aud_underruns + 1;
                probe_set(P_UNDERRUNS, aud_underruns);
                sceKernelDelayThread(2000);
                continue;
            }
            /* Headroom actually observed at the output gate (frames/ch). */
            if (avail / 2 < aud_min_avail) {
                aud_min_avail = avail / 2;
                probe_set(P_MINOCC, aud_min_avail);
            }
        }
        /* A transport change flushes the software ring, not an SRC descriptor.
         * Keep next_out across pause, seek and track changes. */
        int16_t *out_buf = out_blocks[next_out].pcm;
        {
            uint32_t r = ring_rd;
            for (int i = 0; i < OUT_FRAMES * 2; i++)
                out_buf[i] = ring[(r + (uint32_t)i) & (RING_N - 1)];
            ring_rd = r + (uint32_t)(OUT_FRAMES * 2);
        }

        /* Task 6: the real 10-band EQ. Runs on the block just read out of the
         * ring, in place, before the dcache writeback that hands it to the SRC
         * DMA. Coefficients are snapshotted inside eq_process() (seqlock), so a
         * slider move on the main thread can never tear a block. */
        eq_process(out_buf, OUT_FRAMES);

        /* Task 7 tap point: the post-EQ block, pre-DMA. Integer-only downmix
         * into the FFT window; never blocks (drops a window if the main thread
         * is behind). */
        viz_feed(out_buf, OUT_FRAMES);

        sceKernelDcacheWritebackRange(out_buf, sizeof out_blocks[0].pcm);
        {
            /* pspaudio.h: sceAudioSRCOutputBlocking returns the number of
             * queued samples on success (PPSSPP 1.20.4 returns the block size,
             * 4096 since build 18) and a negative code on failure — so success
             * is >= 0, not == 0. */
            int orc;
            /* Build 19 diagnostic: how long the audio thread was away from this
             * call since the previous one. The nominal period is one chunk
             * (92.9 ms); anything well past it means the thread lost the CPU to
             * the scheduler or the ring ran out. Measured entry to entry; it
             * includes the normal time spent in the previous blocking call. */
            uint32_t now_us = sceKernelGetSystemTimeLow();
            if (last_out_us != 0) {
                uint32_t d = now_us - last_out_us;
                if (d > aud_gap_us) {
                    aud_gap_us = d;
                    probe_set(P_AUD_GAP, aud_gap_us);
                }
            }
            last_out_us = now_us;
            orc = sceAudioSRCOutputBlocking(PSP_AUDIO_VOLUME_MAX, out_buf);
            if (orc >= 0) {
                audio_ok = audio_ok + 1;
                next_out ^= 1u;
            } else {
                /* A failed wait may still leave both descriptors armed. Stop
                 * submitting rather than risk writing either buffer. */
                rc = orc;
                audio_err = (u32)orc;
                probe_set(P_AUDIO_ERR, (u32)orc);
            }
        }
    }
    return 0;
}

/* --------------------------------------------------------------- lifecycle */

void audio_init(void) {
    memset(tracks, 0, sizeof tracks);
    n_tracks = 0;
    status_flags = 0;
    first_title_hash = 0;
    first_title_len = 0;
    play_state = 0;
    cur_idx = -1;
    gen = 1;
    dec_run = 1;
    track_ended = 0;
    flush_seq = 0;
    flush_done = 0;
    frames_written = 0;
    seek_frames = 0;
    start_byte = 0;
    total_sec = 0;
    cur_kbps = 0;
    cur_hz = 0;
    dec_frames = 0;
    audio_ok = 0;
    audio_err = 0;
    file_size = 0;
    tag_v2 = 0;
    has_v1 = 0;
    aud_underruns = 0;
    aud_min_avail = RING_FRAMES;
    aud_gap_us = 0;
    ring_reset();

    /* Start with shuffle off and repeat all. The
     * xorshift seed comes from the system clock so shuffles differ per boot. */
    shuffle_on = 0;
    repeat_mode = REPEAT_ALL;
    play_serial = 0;
    perm_n = 0;
    perm_pos = 0;
    rng_state = (uint32_t)sceKernelGetSystemTimeLow() | 1u;

    probe_set(P_SHUFFLE, 0);
    probe_set(P_REPEAT, (u32)repeat_mode);

    probe_set(P_TRACK_CNT, 0);
    probe_set(P_TRACK_IDX, 0);
    probe_set(P_TITLE_HASH, 0);
    probe_set(P_TITLE_LEN, 0);
    probe_set(P_ARTIST_HASH, 0);
    probe_set(P_ARTIST_LEN, 0);
    probe_set(P_FIRST_TITLE_HASH, 0);
    probe_set(P_FIRST_TITLE_LEN, 0);
    probe_set(P_DECODED, 0);
    probe_set(P_RINGOCC, 0);
    probe_set(P_AUDIO_OK, 0);
    probe_set(P_AUDIO_ERR, 0);
    probe_set(P_PLAYSTATE, 0);
    probe_set(P_ELAPSED, 0);
    probe_set(P_TOTAL, 0);
    probe_set(P_UNDERRUNS, 0);
    probe_set(P_MINOCC, RING_FRAMES);
    probe_set(P_AUD_GAP, 0);

    /* Task 6: the EQ engine owns its own state + probe words 21..35/40..50 and
     * must be live before the audio thread starts calling eq_process(). */
    eq_init();

    /* Build 19 priority layout (lower number = higher priority):
     *   audio 0x1F > decode 0x1F > main 0x20 (pinned in src/main.c).
     * Build 18 had all three at 0x20, so a main thread that spun drawing
     * frames kept the audio thread waiting a full round-robin slice at every
     * chunk boundary — the residual stutter the user still heard. The audio
     * thread must preempt the UI immediately (it needs only ~5-10% CPU); the
     * decode thread must not queue behind UI draws either. Both are created
     * below their final value and then changed explicitly, so the layout is
     * stated in one place instead of riding on the create argument. */
    if (dec_thid < 0) {
        dec_thid = sceKernelCreateThread("wmp-dec", dec_thread, DEC_THREAD_PRIO,
                                         DEC_STACK, 0, NULL);
        if (dec_thid >= 0) {
            sceKernelChangeThreadPriority(dec_thid, DEC_THREAD_PRIO);
            sceKernelStartThread(dec_thid, 0, NULL);
        }
    }
    if (aud_thid < 0) {
        aud_thid = sceKernelCreateThread("wmp-aud", aud_thread, AUD_THREAD_PRIO,
                                         AUD_STACK, 0, NULL);
        if (aud_thid >= 0) {
            sceKernelChangeThreadPriority(aud_thid, AUD_THREAD_PRIO);
            sceKernelStartThread(aud_thid, 0, NULL);
        }
    }
}

static void publish_playlist(void) {
    int ok = 0, min = 0;
    for (int i = 0; i < n_tracks; ++i) {
        if (tracks[i].duration_est > 0) {
            ++ok;
            if (!min || tracks[i].duration_est < min) min = tracks[i].duration_est;
        }
    }
    probe_set(P_DUR_OK, (u32)ok);
    probe_set(P_DUR_MIN, (u32)min);
    publish_first();
}

int audio_scan(void) {
    SceUID dir;
    SceIoDirent ent;

    n_tracks = 0;
    memset(tracks, 0, sizeof tracks);

    dir = sceIoDopen(MUSIC_DIR);
    if (dir >= 0) {
        memset(&ent, 0, sizeof ent);
        while (n_tracks < MAX_TRACKS && sceIoDread(dir, &ent) > 0) {
            track_t *t;
            if (FIO_S_ISDIR(ent.d_stat.st_mode)) {
                memset(&ent, 0, sizeof ent);
                continue;
            }
            if (ent.d_name[0] == '.' || !audio_is_mp3(ent.d_name)) {
                memset(&ent, 0, sizeof ent);
                continue;
            }
            t = &tracks[n_tracks];
            int len = snprintf(t->path, sizeof t->path, MUSIC_DIR "/%s", ent.d_name);
            if (len < 0 || (size_t)len >= sizeof t->path) {
                memset(&ent, 0, sizeof ent);
                continue;
            }
            id3_parse(t->path, &t->tag);
            id3_display(&t->tag, ent.d_name, t->title, (int)sizeof t->title);
            t->duration_est = estimate_duration(t->path);
            n_tracks++;
            memset(&ent, 0, sizeof ent);
        }
        sceIoDclose(dir);
    }

    if (n_tracks > 1) qsort(tracks, (size_t)n_tracks, sizeof(track_t), cmp_track);
    perm_n = 0;                       /* playlist changed: drop any shuffle order */

    publish_playlist();
    status_flags |= ST_SCAN_DONE;
    probe_set(P_TRACK_CNT, (uint32_t)n_tracks);
    probe_set(P_TRACK_IDX, cur_idx < 0 ? 0u : (u32)cur_idx);
    probe_set(P_FIRST_TITLE_HASH, first_title_hash);
    probe_set(P_FIRST_TITLE_LEN, first_title_len);
    return n_tracks;
}

int audio_append(const char *path) {
    SceIoStat stat;
    if (!path || strncmp(path, "ms0:/", 5) != 0 || strlen(path) >= AUDIO_PATH_MAX ||
        !audio_is_mp3(path)) return AUDIO_ADD_INVALID;
    for (int i = 0; i < n_tracks; ++i)
        if (strcasecmp(tracks[i].path, path) == 0) return AUDIO_ADD_DUPLICATE;
    if (n_tracks == MAX_TRACKS) return AUDIO_ADD_FULL;
    if (sceIoGetstat(path, &stat) < 0 || !FIO_S_ISREG(stat.st_mode) || stat.st_size <= 0)
        return AUDIO_ADD_INVALID;
    FILE *f = fopen(path, "rb");
    if (!f) return AUDIO_ADD_INVALID;
    fclose(f);

    track_t *t = &tracks[n_tracks];
    memset(t, 0, sizeof *t);
    strcpy(t->path, path);
    id3_parse(path, &t->tag);
    id3_display(&t->tag, strrchr(path, '/') + 1, t->title, (int)sizeof t->title);
    t->duration_est = estimate_duration(path);
    /* The decoder cannot read the new slot until a transport action selects
     * it. Publish the initialized slot, then invalidate our shuffle order. */
    ++n_tracks;
    perm_n = 0;
    publish_playlist();
    return AUDIO_ADD_OK;
}

int audio_count(void) { return n_tracks; }

const track_t *audio_track(int i) {
    if (i < 0 || i >= n_tracks) return 0;
    return &tracks[i];
}

/* ---------------------------------------------------------------- transport */

/* Byte offset of `sec` into the current track: v2 + sec/total * the audio span
 * (everything but the ID3v2 header and a trailing ID3v1 block). */
static long seek_byte_for(int sec) {
    long span = file_size - tag_v2 - (has_v1 ? 128 : 0);
    long long off;

    if (span < 0) span = 0;
    if (total_sec <= 0) return tag_v2;
    if (sec < 0) sec = 0;
    if (sec > total_sec) sec = total_sec;
    off = (long long)tag_v2 + (long long)sec * span / total_sec;
    if (off < tag_v2) off = tag_v2;
    if (file_size > 0 && off > file_size) off = file_size;
    return (long)off;
}

static void publish_current(void) {
    const track_t *t = audio_track(cur_idx);
    uint32_t th = t ? fnv32(t->title) : 0;
    uint32_t tl = t ? (uint32_t)strlen(t->title) : 0;
    uint32_t ah = t ? fnv32(t->tag.artist) : 0;
    uint32_t al = t ? (uint32_t)strlen(t->tag.artist) : 0;

    probe_set(P_TITLE_HASH, th);
    probe_set(P_TITLE_LEN, tl);
    probe_set(P_ARTIST_HASH, ah);
    probe_set(P_ARTIST_LEN, al);
    probe_set(P_TRACK_IDX, cur_idx < 0 ? 0u : (u32)cur_idx);
}

/* ------------------------------------------------------- shuffle + repeat */

/* xorshift32 — cheap, integer-only, and seeded from the system clock so two
 * boots do not shuffle identically. */
static uint32_t rng_next(void) {
    uint32_t x = rng_state ? rng_state : 0x2545F491u;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    rng_state = x;
    return x;
}

static void perm_swap(int a, int b) { int t = perm[a]; perm[a] = perm[b]; perm[b] = t; }

/* Fisher-Yates over all track indices. `head` (when valid) is moved to slot 0
 * so 'next' continues from the track that is playing right now. */
static void perm_build(int head) {
    int n = n_tracks;

    if (n <= 0) { perm_n = 0; perm_pos = 0; return; }
    for (int i = 0; i < n; i++) perm[i] = i;
    for (int i = n - 1; i > 0; i--) {
        int j = (int)(rng_next() % (uint32_t)(i + 1));
        perm_swap(i, j);
    }
    if (head >= 0 && head < n) {
        int p = 0;
        for (int i = 0; i < n; i++) if (perm[i] == head) { p = i; break; }
        perm_swap(0, p);
    }
    perm_n = n;
    perm_pos = 0;
}

static int perm_find(int idx) {
    for (int i = 0; i < perm_n; i++) if (perm[i] == idx) return i;
    return -1;
}

static int next_sequential(void) {
    return (cur_idx < 0) ? 0 : (cur_idx + 1) % n_tracks;
}

/* One slot forward in the permutation. At the end of the order, `wrap` cycles
 * back to slot 0 (REPEAT_ALL keeps one order per cycle); without it the order
 * is reshuffled before continuing (manual NEXT, spec: reshuffle when
 * exhausted). */
static int next_shuffled(int wrap) {
    if (cur_idx < 0) {                       /* nothing playing yet: start the order */
        perm_build(-1);
        return perm[0];
    }
    if (perm_n != n_tracks || perm_find(cur_idx) < 0)
        perm_build(cur_idx);
    perm_pos++;
    if (perm_pos >= perm_n) {
        if (wrap) {
            perm_pos = 0;
        } else {
            perm_build(cur_idx);                 /* current track heads slot 0 */
            perm_pos = (perm_n > 1) ? 1 : 0;
        }
    }
    return perm[perm_pos];
}

void audio_toggle_shuffle(void) {
    shuffle_on = !shuffle_on;
    if (shuffle_on) perm_build(cur_idx);
    else perm_n = 0;
    probe_set(P_SHUFFLE, (u32)shuffle_on);
}

int audio_shuffle_on(void) { return shuffle_on; }

void audio_cycle_repeat(void) {
    repeat_mode = repeat_mode == REPEAT_ONE ? REPEAT_ALL : REPEAT_ONE;
    probe_set(P_REPEAT, (u32)repeat_mode);
}

int audio_repeat_mode(void) { return repeat_mode; }

void audio_restore_modes(int shuffle, int repeat) {
    shuffle_on = shuffle != 0;
    perm_n = 0;
    repeat_mode = (repeat == REPEAT_ONE) ? REPEAT_ONE : REPEAT_ALL;
}

/* Called at cold boot, while the decoder is idle. Match by path, not row or
 * title: the list may have been reordered or another song may share a title. */
void audio_restore_position(const char *path, int seconds) {
    for (int idx = 0; idx < n_tracks; ++idx) {
        if (strcmp(tracks[idx].path, path) != 0) continue;
        SceIoStat st;
        if (sceIoGetstat(path, &st) < 0) return;
        cur_idx = idx;
        file_size = st.st_size > LONG_MAX ? LONG_MAX : (long)st.st_size;
        tag_v2 = (long)id3_v2_size(path);
        has_v1 = 0;                   /* at most 128 bytes of scan-estimate error */
        total_sec = tracks[idx].duration_est;
        if (seconds >= total_sec) seconds = total_sec - 1;
        if (seconds > INT_MAX / SRC_RATE) seconds = INT_MAX / SRC_RATE;
        if (seconds < 0) seconds = 0;
        seek_frames = seconds * SRC_RATE;
        start_byte = seek_byte_for(seconds);
        play_state = 2;               /* no decode or audio submission until Circle */
        if (shuffle_on) perm_build(idx);
        publish_current();
        return;
    }
}

int audio_play(int idx) {
    if (n_tracks <= 0) return -1;
    if (idx < 0 || idx >= n_tracks) idx = 0;

    if (shuffle_on) {                 /* keep the permutation slot in sync */
        int p;
        if (perm_n != n_tracks) perm_build(idx);
        p = perm_find(idx);
        if (p < 0) { perm_build(idx); p = 0; }
        perm_pos = p;
    }

    cur_idx = idx;
    play_state = 0;               /* stop the producer while the ring is flushed */
    gen = gen + 1;
    aud_stats_reset();
    seek_frames = 0;
    start_byte = (long)id3_v2_size(tracks[idx].path);
    total_sec = 0;
    track_ended = 0;
    frames_written = 0;
    ring_flush();
    play_state = 1;
    ++play_serial;
    probe_set(P_PLAYSTATE, 1);
    publish_current();
    return 0;
}

void audio_pause(void) {
    if (play_state == 1) play_state = 2;
    else if (play_state == 2) play_state = 1;
    else return;                   /* stopped: nothing to pause */
    probe_set(P_PLAYSTATE, (u32)play_state);
}

void audio_stop(void) {
    play_state = 0;
    gen = gen + 1;                 /* tell the producer to drop its position */
    aud_stats_reset();
    seek_frames = 0;
    frames_written = 0;
    ring_flush();
    track_ended = 0;
    probe_set(P_PLAYSTATE, 0);
    probe_set(P_ELAPSED, 0);
}

/* Manual transport ignores the repeat state (only the automatic track end
 * consults it). NEXT past the end of a shuffle order reshuffles; on the last
 * sequential track it wraps — that is the manual-intent rule from the spec. */
void audio_next(void) {
    if (n_tracks <= 0) return;
    audio_play(shuffle_on ? next_shuffled(0) : next_sequential());
}

void audio_prev(void) {
    int idx;
    if (n_tracks <= 0) return;
    if (shuffle_on) {
        if (cur_idx < 0 || perm_n != n_tracks || perm_find(cur_idx) < 0)
            perm_build(cur_idx);
        perm_pos = (perm_pos + perm_n - 1) % perm_n;
        idx = perm[perm_pos];
    } else {
        idx = (cur_idx < 0) ? n_tracks - 1 : (cur_idx + n_tracks - 1) % n_tracks;
    }
    audio_play(idx);
}

void audio_seek_to(int sec) {
    if (n_tracks <= 0 || cur_idx < 0 || total_sec <= 0) return;
    if (sec < 0) sec = 0;
    if (sec > total_sec) sec = total_sec;

    start_byte = seek_byte_for(sec);
    seek_frames = sec * SRC_RATE;
    frames_written = 0;
    gen = gen + 1;
    aud_stats_reset();
    ring_flush();                  /* play_state untouched: pause stays paused */
}

void audio_seek_rel(int seconds) {
    int target;
    if (n_tracks <= 0 || total_sec <= 0) return;
    target = audio_elapsed() + seconds;
    audio_seek_to(target);
}

uint32_t audio_play_serial(void) { return play_serial; }
int audio_state(void) { return play_state; }

int audio_current(void) { return (n_tracks > 0) ? cur_idx : -1; }

int audio_bitrate_kbps(void) { return cur_kbps; }
int audio_sample_hz(void) { return cur_hz; }

int audio_total(void) { return total_sec; }

int audio_elapsed(void) {
    uint32_t avail_frames;
    long played;
    int e;

    if (n_tracks <= 0 || cur_idx < 0) return 0;
    avail_frames = ring_avail_samples() / 2;
    played = (long)frames_written - (long)avail_frames;
    if (played < 0) played = 0;
    e = seek_frames / SRC_RATE + (int)(played / SRC_RATE);
    if (total_sec > 0 && e > total_sec) e = total_sec;
    return e;
}

/* ------------------------------------------------------------- frame pump */

void audio_tick(void) {
    if (track_ended) {
        track_ended = 0;
        if (repeat_mode == REPEAT_ONE) {
            /* restart the same track: flush the ring, gen bump, elapsed 0 */
            if (cur_idx >= 0 && cur_idx < n_tracks) audio_play(cur_idx);
        } else if (n_tracks > 0) {
            /* Advance and wrap at the last track (sequential or shuffled). */
            audio_play(shuffle_on ? next_shuffled(1) : next_sequential());
        }
    }

    if (play_state == 1 && cur_idx >= 0 && cur_idx < n_tracks) status_flags |= ST_PLAYING;
    else status_flags &= ~(uint32_t)ST_PLAYING;

    probe_set(P_SHUFFLE, (u32)shuffle_on);
    probe_set(P_REPEAT, (u32)repeat_mode);
    probe_set(P_STATUS, status_flags);
    probe_set(P_TRACK_CNT, (uint32_t)n_tracks);
    probe_set(P_FIRST_TITLE_HASH, first_title_hash);
    probe_set(P_FIRST_TITLE_LEN, first_title_len);
    probe_set(P_DECODED, dec_frames);
    probe_set(P_RINGOCC, ring_avail_samples() / 2);
    probe_set(P_AUDIO_OK, audio_ok);
    probe_set(P_AUDIO_ERR, audio_err);
    probe_set(P_PLAYSTATE, (u32)play_state);
    probe_set(P_ELAPSED, (u32)audio_elapsed());
    probe_set(P_TOTAL, (u32)total_sec);
    publish_current();
}
