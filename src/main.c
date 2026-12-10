/* src/main.c — the real UI loop: input edges -> probe, draw, frame, flush.
 * gu2d_begin() -> ui_draw_all() -> gu2d_end(), plus input_tick(), audio_tick()
 * (transport probe refresh + track-end advance) and the probe frame counter.
 * audio_init() starts the decode + SRC output threads before the scan.
 *
 * Build 19 scheduling: this thread is pinned to priority 0x20 (crt0's default
 * for the main thread is also 32 = 0x20 — see `li a2,32` in the SDK's crt0.o —
 * but the pin makes the layout intentional) and the loop is soft-capped at
 * ~60 fps. The audio (0x1F) and decode (0x1F) threads sit one step above it, so
 * as soon as this loop sleeps at the end of a frame they can preempt it. Build
 * 18 spun this loop at 100% CPU with no cap, which is why the audio thread kept
 * missing its chunk deadline on real hardware even with 93 ms buffers. */
#include <pspkernel.h>
#include <pspdisplay.h>
#include <pspthreadman.h>
#include "winamp.h"
#include "gu2d.h"
#include "probe.h"
#include "ui.h"
#include "input.h"
#include "audio.h"
#include "viz.h"
#include "visual.h"
#include "session.h"

PSP_MODULE_INFO("PhosphorDeck", PSP_MODULE_USER, 0, 1);
PSP_MAIN_THREAD_ATTR(PSP_THREAD_ATTR_USER | PSP_THREAD_ATTR_VFPU);
/* Pin the UI thread explicitly (build 19): audio + decode run at 0x1F. */
#define MAIN_THREAD_PRIO 0x20
PSP_MAIN_THREAD_PRIORITY(MAIN_THREAD_PRIO);

/* Soft 60 fps cap: 16600 us instead of 16667 so the cap never lands just under
 * a real 60 Hz frame and quantises to 30 fps. A frame that already took longer
 * (real hardware) sleeps not at all — this is a spin brake, not a limiter. */
#define FRAME_PERIOD_US 16600u

int main(void) {
    unsigned frame = 0;
    u32 frame_start;

    probe_init();
    /* Belt and braces: the newlib default is already 0x20, but pin it at
     * runtime too so a future PSP_MAIN_THREAD_PRIORITY change cannot silently
     * invert the audio/UI layout. */
    sceKernelChangeThreadPriority(sceKernelGetThreadId(), MAIN_THREAD_PRIO);

    gu2d_init();
    input_init();
    viz_init();            /* FFT/twiddle/band tables before the audio thread feeds */
    audio_init();          /* decode (0x1F) + audio out (0x1F) threads up */
    audio_scan();          /* ms0:/MUSIC -> playlist; sets ST_SCAN_DONE */
    session_init();        /* only after audio, EQ and the library exist */
    input_restore_playlist();
    probe_set(P_QA_SHOT_ADDR, gu2d_shot_addr());
    probe_set(P_QA_SHOT_LEN, 0);
    probe_set(P_QA_SHOT_FRAME, 0);
    probe_set(P_QA_SHOT_HASH, 0);
    probe_set(P_QA_CMD, 0);

    frame_start = sceKernelGetSystemTimeLow();
    for (;;) {
        u32 spent;

        input_tick();
        audio_tick();      /* probe [3] status, [13] count, [58]/[59] title-0 */
        session_tick();    /* no file I/O in the audio threads */
        input_sync_playlist();   /* layout follows manual browsing or a new shuffled track */
        viz_tick();        /* FFT @ ~30 Hz + gravity every frame + viz probes */
        visual_tick();     /* lower-priority visual work, after the audio snapshot */
        gu2d_begin();
        gu2d_clear(WINAMP_BG);
        if (visual_active()) visual_draw();
        else ui_draw_all();
        gu2d_end();
        probe_set(P_FRAME, ++frame);
        /* QA: replay this frame into the RAM canvas on request (see probe.h). */
        if (PROBE_BASE[P_QA_CMD] == QA_SHOT_MAGIC) {
            u32 hash = 0;
            probe_set(P_QA_CMD, 0);
            gu2d_capture_begin();
            gu2d_clear(WINAMP_BG);
            if (visual_active()) visual_draw();
            else ui_draw_all();
            int n = gu2d_capture_end(&hash);
            if (n > 0) {
                probe_set(P_QA_SHOT_LEN, (u32)n);
                probe_set(P_QA_SHOT_FRAME, frame);
                probe_set(P_QA_SHOT_HASH, hash);
            }
        }
        probe_flush();
        /* Build 19 frame cap: give the rest of the frame back to the audio and
         * decode threads instead of burning it redrawing. The probe frame
         * counter therefore advances at ~60 Hz in the emulator (it used to
         * free-run at several hundred fps); everything frame-timed in the app
         * (title scroll, gravity, viz staleness) is defined at 60 Hz, so this
         * makes PPSSPP match hardware instead of drifting away from it. */
        spent = sceKernelGetSystemTimeLow() - frame_start;
        if (spent < FRAME_PERIOD_US) sceKernelDelayThread(FRAME_PERIOD_US - spent);
        frame_start = sceKernelGetSystemTimeLow();
    }
    return 0;
}
