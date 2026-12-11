/* input.c — one edge-detected input pump per frame: buttons -> focus/actions.
 *
 * Edge detection: pressed = pad.Buttons & ~last.Buttons (one action per press,
 * never repeated while held) with an explicit hold-repeat for the vertical
 * D-pad (slider adjust): first step on the press edge, then once after 30 held
 * frames and every 6 frames afterwards.
 *
 * Analog is strictly additive: when PSP_CTRL_MODE_ANALOG is available the
 * stick's Y axis nudges a focused slider; every D-pad path works identically
 * when it is not, and D-pad input always wins for the frame it fires.
 *
 * Action hooks are real as of Task 5b: every one of them drives the audio
 * transport and still bumps probe [51]/[52], so QA can prove a button reached
 * its action even when the transport has nothing to do.
 */
#include <pspkernel.h>
#include <pspctrl.h>
#include <string.h>
#include "input.h"
#include "audio.h"
#include "browser.h"
#include "eq.h"
#include "probe.h"
#include "visual.h"
#include "session.h"

#define REPEAT_DELAY 30     /* held frames before auto-repeat starts */
#define REPEAT_RATE  6      /* frames between repeats */
#define ANA_DEADZONE 96      /* analog sticks below this deflection are ignored */
#define ANA_RATE     8       /* frames between analog steps */

static SceCtrlData pad, pad_last;
static int focus_win = WIN_MAIN, focus_ctl = MAIN_CTL_SEEK;
static int menu_prev_win = WIN_MAIN, menu_prev_ctl = MAIN_CTL_SEEK;
static int menu_open;
static int hold_frames, hold_acc;   /* D-pad vertical hold-repeat */
static int ana_acc;                 /* analog stick step pacing */
static int analog_ok;
static int act_cnt;
static u32 shoulder_pending, shoulder_time;
static int shoulder_chord;
#define CHORD_US 90000u
static int pl_cursor, pl_top;            /* absolute selected index and viewport start */
static uint32_t pl_seen_start;

/* ------------------------------------------------------------ probe helpers */

static void probe_focus(void) {
    probe_set(P_FOCUS_WIN, (u32)focus_win);
    probe_set(P_FOCUS_CTL, (u32)focus_ctl);
}

static void focus_set(int win, int ctl) {
    if (win == WIN_PL) pl_cursor = ctl;
    if (win == focus_win && ctl == focus_ctl) return;
    focus_win = win;
    focus_ctl = ctl;
    probe_focus();
}

static void act_fire(int id) {
    act_cnt++;
    probe_set(P_LAST_ACT, (u32)id);
    probe_set(P_LAST_ACT_CNT, (u32)act_cnt);
}

/* ------------------------------------------------- real action hooks (T5b) */

/* Task 5b links the player behind the same hooks. The [51]/[52] action log
 * stays: QA still proves a button reached its action even when the transport
 * has nothing to do (e.g. play with an empty playlist is a no-op). */

void act_play_pause(void) {
    act_fire(ACT_PLAY_PAUSE);
    if (audio_state() == 0) {
        int idx = audio_current();
        audio_play(idx >= 0 ? idx : 0);
    } else {
        audio_pause();
    }
}

void act_stop(void) {
    act_fire(ACT_STOP);
    audio_stop();
}

void act_next(void) { act_fire(ACT_NEXT); audio_next(); }
void act_prev(void) { act_fire(ACT_PREV); audio_prev(); }

/* Task 9: the two MAIN-window toggles. Circle on a focused SHUF/REP button
 * calls these instead of play/pause. */
void act_toggle_shuffle(void) { act_fire(ACT_SHUFFLE); audio_toggle_shuffle(); }
void act_cycle_repeat(void) { act_fire(ACT_REPEAT); audio_cycle_repeat(); }

/* Build 14: circle on the focused EQ PRESETS button applies the next factory
 * preset (src/eq.c owns the table walk and the wrap); circle on RESET
 * re-applies the FLAT preset (all bands + preamp 0 dB, probe [109] = 3). */
void act_preset_next(void) { act_fire(ACT_PRESET); eq_preset_next(); }
void act_reset(void) { act_fire(ACT_RESET); eq_preset_apply(PRESET_FLAT); }

void act_seek_rel(int seconds) {
    act_fire(seconds >= 0 ? ACT_SEEK_FWD : ACT_SEEK_BACK);
    audio_seek_rel(seconds);
}

void act_track_activate(void) {
    int win, ctl;
    act_fire(ACT_TRACK_ACTIVATE);
    input_focus(&win, &ctl);
    if (win == WIN_PL) audio_play(ctl);
}

void act_menu_rescan(void) {
    act_fire(ACT_MENU_RESCAN);
    audio_scan();
}

void act_menu_remove(void) { act_fire(ACT_MENU_REMOVE); }   /* T6+ */

void act_menu_eqtest(void) {
    act_fire(ACT_MENU_EQTEST);
    probe_set(P_EQTEST_LEGACY, 1);   /* eq_selftest() overwrites with the result */
    eq_selftest();                   /* real sweep on the DSP, ~0.2 s of maths */
}

void act_exit(void) {
    act_fire(ACT_EXIT);
    session_save();
    sceKernelExitGame();
}

/* --------------------------------------------------------------- navigation */

/* Delay a solo shoulder briefly so one frame of skew does not skip a track
 * when the player meant L+R. After a chord both shoulders must be released. */
static void shoulder_tick(u32 cur, u32 pressed) {
    const u32 mask = PSP_CTRL_LTRIGGER | PSP_CTRL_RTRIGGER;
    u32 held = cur & mask;
    if (shoulder_chord) {
        if (held == 0) shoulder_chord = 0;
        return;
    }
    if (!(held || shoulder_pending)) return;
    u32 now = sceKernelGetSystemTimeLow();
    if (held == mask && (shoulder_pending || (pressed & mask) == mask)) {
        shoulder_pending = 0;
        shoulder_chord = 1;
        visual_toggle();
        return;
    }
    if (shoulder_pending && (!(held & shoulder_pending) || now - shoulder_time >= CHORD_US)) {
        if (shoulder_pending == PSP_CTRL_LTRIGGER) act_prev();
        else act_next();
        shoulder_pending = 0;
    }
    if (!shoulder_pending && (pressed & mask)) {
        shoulder_pending = pressed & mask;
        shoulder_time = now;
    }
}

static void menu_activate(void) {
    int item = focus_ctl;
    menu_open = 0;                       /* close first: act_exit never returns */
    focus_set(menu_prev_win, menu_prev_win == WIN_PL ? pl_cursor : menu_prev_ctl);
    switch (item) {
    case MENU_ITEM_RESCAN: act_menu_rescan(); break;
    case MENU_ITEM_REMOVE: act_menu_remove(); break;
    case MENU_ITEM_EQTEST: act_menu_eqtest(); break;
    case MENU_ITEM_EXIT:   act_exit(); break;
    case MENU_ITEM_BROWSE: browser_open(); break;
    default: break;
    }
}

static void menu_toggle(void) {
    if (menu_open) {
        menu_open = 0;
        focus_set(menu_prev_win, menu_prev_win == WIN_PL ? pl_cursor : menu_prev_ctl);
    } else {
        menu_prev_win = focus_win;
        menu_prev_ctl = focus_ctl;
        menu_open = 1;
        focus_set(WIN_MENU, MENU_ITEM_RESCAN);
    }
}

static void window_cycle(void) {
    if (menu_open) {
        menu_open = 0;
        focus_set(menu_prev_win, menu_prev_win == WIN_PL ? pl_cursor : menu_prev_ctl);
        return;
    }
    int win = (focus_win == WIN_MAIN) ? WIN_EQ : (focus_win == WIN_EQ) ? WIN_PL : WIN_MAIN;
    int ctl = (win == WIN_PL) ? pl_cursor : 0;      /* preserve playlist selection */
    focus_set(win, ctl);
}

static void cycle_x(int dir) {
    if (focus_win == WIN_MAIN) {
        focus_set(WIN_MAIN, (focus_ctl + dir + MAIN_CTL_COUNT) % MAIN_CTL_COUNT);
    } else if (focus_win == WIN_EQ) {
        focus_set(WIN_EQ, (focus_ctl + dir + EQ_CTL_COUNT) % EQ_CTL_COUNT);
    }
    /* Playlist and menu selection use the vertical D-pad. */
}

/* Slider step: eq.c is the single source of truth — it clamps to +/-12 dB,
 * rebuilds the coefficients and publishes the probe word (21+k / 33). One
 * D-pad step is one whole dB (100 centidB), added to whatever the current
 * value is — a factory preset may leave a fractional dB behind. */
static void gain_set(int which, int db100) {
    eq_set_gain(which, db100);
}

/* Vertical step source: +1 = up (gain up / item up), -1 = down. */
static int vertical_step(u32 cur, u32 pressed) {
    const u32 M = PSP_CTRL_UP | PSP_CTRL_DOWN;
    int dir;
    if (!(cur & M)) { hold_frames = 0; hold_acc = 0; return 0; }
    dir = (cur & PSP_CTRL_UP) ? 1 : -1;
    if (pressed & M) { hold_frames = 1; hold_acc = 0; return dir; }
    if (++hold_frames > REPEAT_DELAY && ++hold_acc >= REPEAT_RATE) {
        hold_acc = 0;
        return dir;
    }
    return 0;
}

static int analog_step(u32 cur) {
    if (!analog_ok || (cur & (PSP_CTRL_UP | PSP_CTRL_DOWN))) {
        ana_acc = 0;
        return 0;
    }
    if (pad.Ly < 128 - ANA_DEADZONE) { if (++ana_acc >= ANA_RATE) { ana_acc = 0; return 1; } return 0; }
    if (pad.Ly > 128 + ANA_DEADZONE) { if (++ana_acc >= ANA_RATE) { ana_acc = 0; return -1; } return 0; }
    ana_acc = 0;
    return 0;
}

/* --------------------------------------------------------------------- API */

void input_init(void) {
    memset(&pad, 0, sizeof pad);
    memset(&pad_last, 0, sizeof pad_last);
    focus_win = WIN_MAIN;
    focus_ctl = MAIN_CTL_SEEK;
    menu_open = 0;
    act_cnt = 0;
    shoulder_pending = shoulder_time = 0;
    shoulder_chord = 0;
    pl_cursor = pl_top = 0;
    pl_seen_start = 0;
    probe_set(P_PL_TOP, 0);

    analog_ok = (sceCtrlSetSamplingMode(PSP_CTRL_MODE_ANALOG) >= 0);
    if (!analog_ok) sceCtrlSetSamplingMode(PSP_CTRL_MODE_DIGITAL);

    probe_focus();
    probe_set(P_PLAYSTATE, 0);
    probe_set(P_LAST_ACT, 0);
    probe_set(P_LAST_ACT_CNT, 0);
    browser_init();
    /* EQ gains + self-test words belong to src/eq.c (eq_init) — no duplicate
     * state here any more. */
}

void input_tick(void) {
    u32 cur, pressed;
    int step, menu_hit = 0;

    sceCtrlReadBufferPositive(&pad, 1);
    cur = pad.Buttons;
    pressed = cur & ~pad_last.Buttons;
    pad_last = pad;
    if (browser_active()) {
        shoulder_pending = 0;
        browser_input(vertical_step(cur, pressed), pressed);
        return;
    }
    int was_visual = visual_active();
    shoulder_tick(cur, pressed);
    if (was_visual != visual_active()) return;
    if (visual_active()) {
        if (pressed & PSP_CTRL_LEFT) visual_preset_step(-1);
        else if (pressed & PSP_CTRL_RIGHT) visual_preset_step(1);
        if (pressed & PSP_CTRL_UP) visual_cruise_toggle();
        if (pressed & PSP_CTRL_CIRCLE) act_play_pause();
        if (pressed & PSP_CTRL_CROSS) act_stop();
        if (pressed & PSP_CTRL_TRIANGLE) act_seek_rel(+10);
        if (pressed & PSP_CTRL_SQUARE) act_seek_rel(-10);
        return;
    }

    /* --- window / menu --- */
    if (pressed & PSP_CTRL_SELECT) window_cycle();
    if (pressed & PSP_CTRL_START) menu_toggle();

    if (focus_win == WIN_MENU) {
        if (pressed & PSP_CTRL_LEFT)  focus_set(WIN_MENU, (focus_ctl + MENU_ITEM_COUNT - 1) % MENU_ITEM_COUNT);
        if (pressed & PSP_CTRL_RIGHT) focus_set(WIN_MENU, (focus_ctl + 1) % MENU_ITEM_COUNT);
        if (pressed & (PSP_CTRL_CIRCLE | PSP_CTRL_CROSS)) {
            menu_activate();      /* restores the previous window's focus */
            menu_hit = 1;
        }
    }

    /* --- horizontal focus walk (edge only) --- */
    if (focus_win != WIN_MENU) {
        if (pressed & PSP_CTRL_LEFT)  cycle_x(-1);
        if (pressed & PSP_CTRL_RIGHT) cycle_x(+1);
    }

    /* --- vertical: adjust the focused slider / move menu item --- */
    step = vertical_step(cur, pressed);
    if (!step) step = analog_step(cur);
    if (step) {
        if (focus_win == WIN_EQ) {
            /* EQ_CTL_PRESETS is a button: no vertical action. */
            if (focus_ctl == EQ_CTL_PREAMP) {
                gain_set(EQ_PREAMP, eq_gain(EQ_PREAMP) + step * 100);
            } else if (focus_ctl >= EQ_CTL_BAND0 && focus_ctl < EQ_CTL_BAND0 + EQ_BANDS) {
                int k = focus_ctl - EQ_CTL_BAND0;
                gain_set(k, eq_gain(k) + step * 100);
            }
        } else if (focus_win == WIN_MENU) {
            focus_set(WIN_MENU, (focus_ctl - step + MENU_ITEM_COUNT) % MENU_ITEM_COUNT);
        } else if (focus_win == WIN_PL) {
            int rows = audio_count();
            if (rows > 0) {
                int r = focus_ctl - step;
                if (r < 0) r = 0;
                if (r >= rows) r = rows - 1;
                focus_set(WIN_PL, r);
            }
        }
        /* MAIN has no vertical controls. */
    }

    /* --- transport / actions (edge only, never while the menu consumed it) --- */
    if (!menu_hit && (pressed & PSP_CTRL_CIRCLE)) {
        if (focus_win == WIN_PL) act_track_activate();
        else if (focus_win == WIN_EQ && focus_ctl == EQ_CTL_PRESETS) act_preset_next();
        else if (focus_win == WIN_EQ && focus_ctl == EQ_CTL_RESET) act_reset();
        else if (focus_win == WIN_MAIN && focus_ctl == MAIN_CTL_SHUFFLE) act_toggle_shuffle();
        else if (focus_win == WIN_MAIN && focus_ctl == MAIN_CTL_REPEAT) act_cycle_repeat();
        else if (focus_win != WIN_MENU) act_play_pause();
    }
    if (!menu_hit && (pressed & PSP_CTRL_CROSS) && focus_win != WIN_MENU) act_stop();
    if (pressed & PSP_CTRL_TRIANGLE) act_seek_rel(+10);
    if (pressed & PSP_CTRL_SQUARE) act_seek_rel(-10);
}

/* Called after audio_tick: catch track-end advances as well as manual starts.
 * Do not snap back on every frame: the user can browse during playback. */
void input_sync_playlist(void) {
    int n = audio_count();
    int max_top = n > PL_ROWS ? n - PL_ROWS : 0;
    int top = pl_top;
    uint32_t start = audio_play_serial();
    if (start != pl_seen_start) {
        pl_seen_start = start;
        if (audio_shuffle_on() && audio_current() >= 0) pl_cursor = audio_current();
    }
    if (pl_cursor >= n) pl_cursor = n > 0 ? n - 1 : 0;
    if (top > max_top) top = max_top;
    if (pl_cursor < top) top = pl_cursor;
    if (pl_cursor >= top + PL_ROWS) top = pl_cursor - PL_ROWS + 1;
    if (top != pl_top) {
        pl_top = top;
        probe_set(P_PL_TOP, (u32)pl_top);
    }
    if (focus_win == WIN_PL) focus_set(WIN_PL, pl_cursor);
}

void input_restore_playlist(void) {
    int idx = audio_current();
    if (idx >= 0) pl_cursor = idx;
    input_sync_playlist();
}

int input_playlist_top(void) { return pl_top; }

void input_focus(int *win, int *ctl) {
    if (win) *win = focus_win;
    if (ctl) *ctl = focus_ctl;
}

int input_menu_is_open(void) { return menu_open; }

