/* input.h — button edges, the focus state machine and the START menu.
 *
 * Focus is a (window, control) pair mirrored into probe words 16/17:
 *   WIN_MAIN=0  ctl 0..5   0 seek, 1 btn_eq, 2 btn_pl, 3 btn_mn,
 *                          4 shuffle, 5 repeat (Task 9)
 *   WIN_EQ=1    ctl 0..12  0 preamp, 1..10 = band 0..9 (EQ_CTL_BAND(k)),
 *                          11 = the PRESETS button, 12 = the RESET button
 *                          (build 14; both appended, the existing ids are
 *                          unchanged)
 *   WIN_PL=2    ctl = absolute playlist selection (retained across windows)
 *   WIN_MENU=3  ctl = menu item index (MENU_ITEM_*)
 *
 * Circle on the MAIN-window shuffle/repeat controls toggles shuffle / cycles
 * repeat instead of play/pause; circle on the EQ PRESETS / RESET buttons
 * applies the next factory preset / re-applies FLAT (the same "circle
 * activates a button-like control" convention SHUFFLE/REPEAT and the menu use).
 *
 * Button map (locked by the plan, spec §4):
 *   circle play/pause (MENU: activate, PL: activate row)   cross stop (MENU: activate)
 *   L prev, R next, triangle seek +10s, square seek -10s
 *   SELECT cycle MAIN -> EQ -> PL (menu open: close menu)
 *   START  toggle the menu overlay
 *   D-pad  LEFT/RIGHT cycle the window's controls; UP/DOWN adjust the focused
 *          slider (hold repeats: once after 30 frames, then every 6 frames) or
 *          move the playlist row / menu item.
 * Analog (optional, PSP_CTRL_MODE_ANALOG): stick Y nudges a focused slider;
 * the D-pad stays fully functional with or without the analog stick.
 *
 * Action hooks live in input.c (transport) and call into src/eq.c for the
 * self-test; every hook bumps probe [51]/[52] so QA can prove a button reached
 * its action even when the action itself is a no-op (e.g. play on an empty list).
 */
#ifndef INPUT_H
#define INPUT_H
#include "winamp.h"

enum { WIN_MAIN = 0, WIN_EQ = 1, WIN_PL = 2, WIN_MENU = 3 };

/* Control ids per window. */
enum { MAIN_CTL_SEEK = 0, MAIN_CTL_EQ, MAIN_CTL_PL, MAIN_CTL_MN,
       MAIN_CTL_SHUFFLE, MAIN_CTL_REPEAT, MAIN_CTL_COUNT };
enum { EQ_CTL_PREAMP = 0, EQ_CTL_BAND0, EQ_CTL_PRESETS = 1 + EQ_BANDS,
       EQ_CTL_RESET, EQ_CTL_COUNT };
#define EQ_CTL_BAND(k) (EQ_CTL_BAND0 + (k))
enum { MENU_ITEM_RESCAN = 0, MENU_ITEM_REMOVE, MENU_ITEM_EQTEST, MENU_ITEM_EXIT, MENU_ITEM_BROWSE,
       MENU_ITEM_COUNT };

/* Action ids written to probe [51] (QA evidence; stable, do not renumber). */
enum {
    ACT_PLAY_PAUSE = 1, ACT_STOP, ACT_NEXT, ACT_PREV,
    ACT_SEEK_FWD, ACT_SEEK_BACK, ACT_MENU_RESCAN, ACT_MENU_REMOVE,
    ACT_MENU_EQTEST, ACT_TRACK_ACTIVATE, ACT_EXIT,
    ACT_SHUFFLE = 11, ACT_REPEAT = 12,       /* Task 9 MAIN toggles */
    ACT_PRESET = 13, ACT_RESET = 14          /* build 14 EQ PRESETS / RESET */
};

void input_init(void);   /* fills the probe focus/action words, enables ctrl sampling */
void input_tick(void);   /* once per frame, before drawing */
void input_restore_playlist(void);
void input_sync_playlist(void); /* clamp/scroll after transport and input */
int  input_playlist_top(void);
void input_focus(int *win, int *ctl);
int  input_menu_is_open(void);
/* EQ gains are owned by src/eq.c (eq_gain/eq_set_gain) — no local model here. */

/* Action hooks — implemented here (transport) / src/eq.c (self-test). */
void act_play_pause(void);
void act_stop(void);
void act_next(void);
void act_prev(void);
void act_seek_rel(int seconds);
void act_track_activate(void);
void act_menu_rescan(void);
void act_menu_remove(void);
void act_menu_eqtest(void);
void act_exit(void);
void act_toggle_shuffle(void);
void act_cycle_repeat(void);
void act_preset_next(void);
void act_reset(void);
#endif
