/* Memory Stick session checkpoints. Alternate two checksummed records so a
 * partial write does not truncate the last valid bookmark. Main thread only. */
#include <pspiofilemgr.h>
#include <pspkernel.h>
#include <stddef.h>
#include <string.h>
#include "audio.h"
#include "eq.h"
#include "probe.h"
#include "session.h"
#include "visual.h"

#define SESSION_MAGIC 0x53504D57u   /* WMPS */
#define SESSION_VERSION 1u
#define CHECKPOINT_US 10000000u
#define MIN_WRITE_US 1500000u
#define SESSION_DIR "ms0:/PSP/SYSTEM/WINAMPPSP"
static const char *const paths[2] = {SESSION_DIR "/SESSION0.BIN", SESSION_DIR "/SESSION1.BIN"};

typedef struct {
    u32 magic, version, generation;
    int32_t position, shuffle, repeat, preset, cruise, eq_preset, preamp;
    int32_t bands[EQ_BANDS];
    char path[256];
    u32 checksum;
} Record;

_Static_assert(sizeof(Record) == 340, "unexpected session layout");
static Record last;
static unsigned last_write, last_check, saves;
static int had_save, last_play;

static u32 checksum(const Record *r) {
    const unsigned char *p = (const unsigned char *)r;
    u32 hash = 2166136261u;
    for (size_t i = 0; i < offsetof(Record, checksum); ++i) hash = (hash ^ p[i]) * 16777619u;
    return hash;
}

static int read_record(int slot, Record *r) {
    SceUID fd = sceIoOpen(paths[slot], PSP_O_RDONLY, 0);
    if (fd < 0) return 0;
    int wrote = sceIoRead(fd, r, sizeof *r);
    sceIoClose(fd);
    if (wrote != (int)sizeof *r || r->magic != SESSION_MAGIC || r->version != SESSION_VERSION ||
        (r->generation & 1u) != (u32)slot || checksum(r) != r->checksum ||
        !memchr(r->path, 0, sizeof r->path)) return 0;
    return 1;
}

static void snapshot(Record *r) {
    const track_t *t = audio_track(audio_current());
    memset(r, 0, sizeof *r);
    r->magic = SESSION_MAGIC;
    r->version = SESSION_VERSION;
    r->generation = last.generation + 1u;
    if (t) {
        r->position = audio_elapsed();
        memcpy(r->path, t->path, sizeof r->path);
    } else if (had_save && r != &last) {
        /* A temporarily missing file is not a request to discard a bookmark. */
        r->position = last.position;
        memcpy(r->path, last.path, sizeof r->path);
    }
    r->shuffle = audio_shuffle_on();
    r->repeat = audio_repeat_mode();
    r->preset = visual_preset();
    r->cruise = visual_cruise();
    r->eq_preset = eq_preset_current();
    r->preamp = eq_gain(EQ_PREAMP);
    for (int i = 0; i < EQ_BANDS; ++i) r->bands[i] = eq_gain(i);
}

void session_init(void) {
    probe_set(P_SESSION_RESTORED, 0);
    probe_set(P_SESSION_SAVES, 0);
    Record a, b;
    int ok_a = read_record(0, &a), ok_b = read_record(1, &b);
    if (ok_a || ok_b) {
        last = ok_a && (!ok_b || (int32_t)(a.generation - b.generation) > 0) ? a : b;
        had_save = 1;
        audio_restore_modes(last.shuffle, last.repeat);
        visual_restore(last.preset, last.cruise);
        if (last.eq_preset >= 0 && last.eq_preset < PRESET_COUNT) eq_preset_apply(last.eq_preset);
        else {
            int bands[EQ_BANDS];
            for (int i = 0; i < EQ_BANDS; ++i) bands[i] = last.bands[i];
            eq_restore_custom(last.preamp, bands);
        }
        if (last.path[0]) audio_restore_position(last.path, last.position);
        probe_set(P_SESSION_RESTORED, 1);
    } else {
        /* Compare against a clean default so an idle first boot writes nothing. */
        snapshot(&last);
        last.generation = 0;
        visual_restore(0, 1);
    }
    last_play = audio_state();
    last_check = sceKernelGetSystemTimeLow();
    last_write = last_check - MIN_WRITE_US;
}

void session_save(void) {
    Record latest;
    snapshot(&latest);
    const size_t start = offsetof(Record, position);
    const size_t size = offsetof(Record, checksum) - start;
    if (!memcmp((const char *)&last + start, (const char *)&latest + start, size)) return;
    last_write = sceKernelGetSystemTimeLow();
    if (!had_save) {
        sceIoMkdir("ms0:/PSP", 0777);
        sceIoMkdir("ms0:/PSP/SYSTEM", 0777);
        sceIoMkdir(SESSION_DIR, 0777);
    }
    latest.checksum = checksum(&latest);
    SceUID fd = sceIoOpen(paths[latest.generation & 1u], PSP_O_WRONLY | PSP_O_CREAT | PSP_O_TRUNC, 0666);
    if (fd < 0) return;
    int written = sceIoWrite(fd, &latest, sizeof latest);
    int rc = sceIoClose(fd);
    if (written != (int)sizeof latest || rc < 0) return;
    last = latest;
    had_save = 1;
    probe_set(P_SESSION_SAVES, ++saves);
}

void session_tick(void) {
    unsigned now = sceKernelGetSystemTimeLow();
    int play = audio_state();
    /* Save promptly on Pause/Stop, but don't hammer the stick on rapid toggles. */
    if (now - last_write >= MIN_WRITE_US &&
        (now - last_check >= CHECKPOINT_US || (play != 1 && last_play == 1))) {
        session_save();
        last_check = now;
    }
    last_play = play;
}
