/* Host stand-in for the PSP SDK; t11_src_lifetime.py supplies the real loop. */
#include <assert.h>
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "audio_config.inc"

typedef uint32_t u32;
typedef uint32_t SceSize;
enum { ST_AUDIO_RES = 2, ST_AUD_ALIVE = 8, PSP_AUDIO_VOLUME_MAX = 0x8000 };
enum { P_AUD_GAP, P_AUDIO_ERR, P_MINOCC, P_UNDERRUNS };
#define SAMPLES (OUT_FRAMES * 2)
#define ERROR_WAIT (-42)

static uint32_t ring_wr, ring_rd, status_flags, flush_seq, flush_done;
static uint32_t aud_underruns, aud_min_avail, aud_gap_us, audio_err, audio_ok;
static int16_t ring[RING_N];
static int play_state = 1, gen = 1;
static jmp_buf tested;
static const int16_t *pending, *error_pending, *written_back;
static unsigned submitted, played, cache_calls, delays;
static int fail_wait;

static int16_t fixture(unsigned block, unsigned offset) {
    return (int16_t)(block * 700 + offset % 587 - 300);
}

static void check_pcm(const int16_t *samples, unsigned block) {
    for (unsigned i = 0; i < SAMPLES; ++i) {
        if (samples[i] != fixture(block, i)) {
            fprintf(stderr, "FAIL: queued block %u was overwritten before SRC consumed it "
                            "(sample %u: got %d, expected %d)\n",
                    block, i, samples[i], fixture(block, i));
            exit(1);
        }
    }
}

static int sceAudioSRCChReserve(int frames, int rate, int channels) {
    assert(frames == OUT_FRAMES && rate == SRC_RATE && channels == 2);
    return 0;
}

static int sceAudioSRCOutputBlocking(int volume, void *buffer) {
    assert(volume == PSP_AUDIO_VOLUME_MAX);
    assert(buffer == written_back);
    assert((uintptr_t)buffer % 64 == 0);
    check_pcm(buffer, submitted);
    if (fail_wait && submitted == 1) {
        /* A wait can fail AFTER arming the new descriptor. Neither buffer
           can safely be assumed retired on return. */
        error_pending = buffer;
        return ERROR_WAIT;
    }
    if (pending) {
        check_pcm(pending, played++);
    }
    /* The newest descriptor isn't consumed until a later call. */
    pending = buffer;
    ++submitted;
    if (!fail_wait && submitted == 2) play_state = 2;
    if (submitted == 6) longjmp(tested, 1);
    return OUT_FRAMES;
}

static void sceKernelDcacheWritebackRange(const void *buffer, size_t size) {
    assert(size == SAMPLES * sizeof(int16_t));
    if (error_pending) {
        fputs("FAIL: prepared more PCM after an SRC wait error\n", stderr);
        exit(1);
    }
    if (pending) check_pcm(pending, played);
    written_back = buffer;
    ++cache_calls;
}

static uint32_t sceKernelGetSystemTimeLow(void) {
    return (submitted + 1) * 92880;
}

static void sceKernelDelayThread(unsigned us) {
    assert(us > 0);
    assert(++delays < 10);
    if (error_pending) {
        assert(audio_err == (uint32_t)ERROR_WAIT);
        assert(audio_ok == 1 && cache_calls == 2);
        check_pcm(pending, 0);
        check_pcm(error_pending, 1);
        longjmp(tested, 1);
    }
    if (play_state == 2) play_state = 1;
}

static uint32_t ring_avail_samples(void) { return ring_wr - ring_rd; }
static void eq_process(int16_t *pcm, int frames) { (void)pcm; (void)frames; }
static void viz_feed(const int16_t *pcm, int frames) { (void)pcm; (void)frames; }
static void probe_set(unsigned word, uint32_t value) { (void)word; (void)value; }

#include "audio_thread.inc"

int main(int argc, char **argv) {
    assert(argc == 2);
    fail_wait = strcmp(argv[1], "wait-error") == 0;
    for (unsigned i = 0; i < RING_N; ++i) ring[i] = fixture(i / SAMPLES, i % SAMPLES);
    ring_wr = RING_N;
    if (!setjmp(tested)) {
        aud_thread(0, NULL);
        fputs("FAIL: audio loop returned without completing scenario\n", stderr);
        return 1;
    }
    if (!fail_wait) assert(played == 5 && delays == 1 && cache_calls == 6);
    puts(fail_wait ? "PASS: SRC wait error leaves in-flight PCM untouched"
                   : "PASS: SRC reads intact blocks across buffer reuse and pause/resume");
    return 0;
}
