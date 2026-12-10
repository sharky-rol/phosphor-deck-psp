/* winamp.h — single source of truth for geometry, palette and the build id.
 * All colors are authored 0xAARRGGBB; gu2d swaps them to GU's 0xAABBGGRR. */
#ifndef WINAMP_H
#define WINAMP_H

/* Bump on every task that changes observable behavior QA depends on (monotonic). */
#define APP_BUILD_ID 24
#define APP_VERSION  "1.0"

/* ------------------------------------------------------------------ screen */
#define WINAMP_BG     0xFF050705u   /* screen background (near-black gaps) */

/* ------------------------------------ palette (blue-purple/slate chrome reskin)
 * Hue source: the attached classic-Winamp reference — a blue-purple/slate
 * chrome (medium slate top band #5F5E7E down to a dark navy #2A273A), white
 * title-bar type, green LCD/playlist type on black fields, light-gray square
 * buttons, orange volume/seek, green balance, a gold EQ rail with warm-gray
 * thumbs. Chrome is sampled from the reference; functional hues (green text,
 * cyan focus, white playing row, green active) are carried over from build 12. */
#define COL_BG         WINAMP_BG
#define COL_PANEL_TOP 0xFF5F5E7Eu   /* panel gradient top (blue-purple slate) */
#define COL_PANEL_BOT 0xFF2A273Au   /* panel gradient bottom (dark navy) */
#define COL_BEVEL_HI  0xFF6E6C8Au   /* top/left bevel (lighter slate) */
#define COL_BEVEL_LO  0xFF1A1826u   /* bottom/right bevel (dark navy-black) */
/* Build 15 skeuomorphism: buttons are RAISED with a crisp white 1px line on
 * their top+left edges (COL_BEVEL_LITE) and the dark COL_BEVEL_LO on
 * bottom+right. Panels/title bars keep the slate COL_BEVEL_HI / COL_TITLE_EDGE
 * highlight so the light edge never outshines the chrome. */
#define COL_BEVEL_LITE 0xFFFFFFFFu  /* bright 1px highlight on raised buttons */
#define COL_INSET     0xFF000000u   /* tracks, list bg, spectrum bg: pure black */
#define COL_TEXT      0xFF3CDC3Cu   /* primary green text (fields only) */
#define COL_TEXT_DIM  0xFF1E8C1Eu   /* dimmer green secondary text */
#define COL_THUMB     0xFFB8B8C4u   /* slider thumbs (gray) */
#define COL_TITLEBAR  0xFF2A273Au   /* title bar gradient bottom */
#define COL_TITLE_TEXT     0xFFF5F5FAu /* title-bar type: white */
#define COL_TITLE_TEXT_DIM 0xFFC8C8D8u /* title-bar secondary type: dim white */

/* Supporting shades of the same family. */
#define COL_TITLEBAR_HI 0xFF5F5E7Eu /* title bar gradient top (blue-purple) */
#define COL_BUTTON_TOP  0xFFDCE4ECu /* silver-blue face, top */
#define COL_BUTTON_BOT  0xFF929BAEu /* silver-blue face, bottom */
#define COL_BUTTON_SHEEN 0xFFB7C2D2u
#define COL_BRASS_EDGE  0xFFB49C67u
#define COL_BRASS_SHADE 0xFF6D5D41u
#define COL_SPECTRUM_DOT 0xFF26233Au
#define COL_BUTTON_INK  0xFF0E0E12u /* near-black glyph/text on gray buttons */
#define COL_SPEC_BG     0xFF000000u /* spectrum view bg (pure black) */
#define COL_SPEC_HI     0xFF3A3850u /* spectrum top bevel (slate) */
#define COL_LED_GREEN   0xFF35D835u /* stereo LED / status green */
#define COL_THUMB_HI    0xFFE4E4EAu
#define COL_THUMB_LO    0xFF90909Cu

/* Accent / functional colors — chosen from the reference's available hues and
 * kept distinguishable (see README palette table):
 *   COL_FILL      orange  : seek + volume bar fill (reference's volume bar)
 *   COL_FILL_BAL  green   : balance bar fill (reference's balance bar)
 *   COL_EQ_THUMB  warm gray: EQ slider thumbs (reference's gray knobs)
 *   COL_FOCUS     cyan    : 1 px focus ring around the focused control
 *   COL_ACTIVE    green   : active SHUFFLE/REPEAT fill + menu row highlight
 *   COL_PLAY_ROW  white   : now-playing playlist row band
 *
 * Build 14: every EQ fader track is a full-height solid colour rail whose ONE
 * hue follows the thumb along the classic spectrum ramp (green at -12 dB,
 * yellow at 0 dB, red at +12 dB). The build-13 gold bottom-up fill
 * (COL_EQ_FILL) and the groove notch (COL_TRACK_NOTCH) are retired. */
#define COL_FILL        0xFFE08A28u /* orange slider/seek fill */
#define COL_FILL_BAL    0xFF35D835u /* balance bar fill (green) */
#define COL_EQ_THUMB    0xFF978F7Au /* warm-gray EQ slider thumb body */
#define COL_EQ_THUMB_HI 0xFFC4BCA8u /* warm-gray EQ thumb top highlight */
#define COL_FOCUS       0xFF33DDFFu /* cyan focus ring */
#define COL_ACTIVE      0xFF35D835u /* green fill: active SHUFFLE/REPEAT + menu */
#define COL_ACTIVE_INK  0xFF061006u /* text on the green active fill */
#define COL_PLAY_ROW    0xFFE8F0E8u /* white now-playing row band */
#define COL_PLAY_ROW_INK 0xFF061006u/* text on the playing-row band */
/* Inset grooves / dividers (slate inner edges on the new chrome). */
#define COL_INSET_EDGE  0xFF3A3850u /* inset panel bottom/right light edge */
#define COL_TITLE_EDGE  0xFF8A88A8u /* title bar top highlight line */
#define COL_EQ_GRID     0xFF2E2B42u /* EQ 0 dB line / footer grooves */
#define COL_DIVIDER     0xFF3A3850u /* thin rules inside insets */
#define COL_FOOT_LINE   0xFF201E2Eu /* footer separator line */
#define COL_SCROLL      0xFF211E30u /* playlist scrollbar groove */
#define COL_SPEC_BASE   0xFF0E0C16u /* spectrum baseline groove */
/* Classic spectrum ramp (kept green -> yellow -> red by level, white peaks). */
#define COL_SPEC_GREEN  0xFF00D000u
#define COL_SPEC_YELLOW 0xFFFFD800u
#define COL_SPEC_RED    0xFFFF2800u
#define COL_SPEC_PEAK   0xFFE0E0E0u

/* --------------------------------------------------------------- panel rects
 * The approved split: main top-left, EQ directly under it (the column reaches
 * the screen bottom like the playlist), playlist full height on the right.
 * Task 10: the analyser moved INSIDE the main window, so the old bottom
 * spectrum strip is gone and the extra height went to main + EQ. */
#define MAIN_X   0
#define MAIN_Y   2
#define MAIN_W   240
#define MAIN_H   (126 + MAIN_VIZ_GROW)

#define EQ_X     0
#define EQ_Y     (MAIN_Y + MAIN_H + 1)               /* 153 */
#define EQ_W     240
#define EQ_H     (PL_Y + PL_H - EQ_Y)                /* 117 */

/* SPEC_* (the pre-Task-10 bottom strip) is retired: the band lives in the
 * main window at MAIN_BAND_Y. */

#define PL_X     240
#define PL_Y     2
#define PL_W     240
#define PL_H     268

/* ----------------------------------------------------- main window internals
 * Rows are relative to MAIN_Y in the plan; expose absolute screen y.
 * Task 10 row structure, top to bottom (matches the reference layout):
 *   title 3..14 | time+title 18..30 | spectrum band 33..74 | info 77..84 |
 *   seek 87..92 | ctrl + VOL/BAL 97..110 | transport 114..131 | footer 134..145
 */
#define MAIN_PAD        4
#define MAIN_INNER_W    (MAIN_W - 2 * MAIN_PAD)      /* 232 */
#define MAIN_TITLE_Y    (MAIN_Y + 1)                 /* 3  */
#define MAIN_TITLE_H    12
/* Row 2: big elapsed clock on the left, scrolling title to its right.
 * The divider sits at 52 so a 5-glyph clock ("59:59" = 7+5*9 = 52) still fits;
 * the clock is clipped there, so an hour-long readout can never overrun it. */
#define MAIN_SONG_Y     (MAIN_Y + 16)                /* 18 */
#define MAIN_SONG_H     13
#define MAIN_TIME_X     (MAIN_X + 7)                 /* 7, 8x12 digits */
#define MAIN_TIME_RULE_X (MAIN_X + 52)               /* 1px divider */
#define MAIN_TITLE_X    (MAIN_X + 55)                /* scrolling title clip x0 */
/* Row 3: the 40-bar analyser band, directly under the clock/title row and
 * inside the main window (it used to be a 240x34 strip at the screen bottom). */
#define MAIN_BAND_X     (MAIN_X + MAIN_PAD)          /* 4   */
#define MAIN_BAND_Y     (MAIN_Y + 31)                /* 33  */
#define MAIN_BAND_W     MAIN_INNER_W                 /* 232 */
/* Grow the main panel and everything after the spectrum by this amount. */
#define MAIN_VIZ_GROW   24
#define MAIN_BAND_H     (18 + MAIN_VIZ_GROW)          /* 33..74 */
#define MAIN_INFO_Y     (MAIN_Y + 51 + MAIN_VIZ_GROW)    /* 77 */
#define MAIN_INFO_H     8
#define MAIN_SEEK_Y     (MAIN_Y + 61 + MAIN_VIZ_GROW)    /* 87 */
#define MAIN_SEEK_H     6
#define MAIN_CTRL_Y     (MAIN_Y + 71 + MAIN_VIZ_GROW)    /* 97 */
#define MAIN_CTRL_H     12
#define MAIN_MINI_W     20                           /* EQ / PL / MN button w */
#define MAIN_MINI_GAP   2
#define MAIN_VOL_X      (MAIN_X + 140)               /* 140 */
#define MAIN_VOL_W      (MAIN_X + MAIN_W - 4 - MAIN_VOL_X) /* 96 */
#define MAIN_VOL_Y      (MAIN_Y + 71 + MAIN_VIZ_GROW)    /* 97 */
#define MAIN_BAL_Y      (MAIN_Y + 79 + MAIN_VIZ_GROW)    /* 105 */
#define MAIN_TRAN_Y     (MAIN_Y + 88 + MAIN_VIZ_GROW)    /* 114 */
#define MAIN_TRAN_H     18
#define MAIN_TRAN_W     24
#define MAIN_TRAN_GAP   2
/* Task 9 toggles flanking the centred transport cluster (glyphs 69..171).
 * Task 10: the labels are spelled out — 'SHUFFLE' = 7 glyphs x 7 px = 49,
 * 'REPEAT' + the state glyph = 49, so 53 px each with 2 px padding. Total
 * 53 + 102 + 53 = 208 <= 232 inner width: 4..56, 69..171, 183..235. */
#define MAIN_SHUFFLE_W  53
#define MAIN_REPEAT_W   57
#define MAIN_SHUFFLE_X  (MAIN_X + MAIN_PAD)                              /* 4   */
#define MAIN_SHUFFLE_Y  MAIN_TRAN_Y                                      /* 114 */
#define MAIN_SHUFFLE_H  MAIN_TRAN_H                                      /* 18  */
#define MAIN_REPEAT_X   (MAIN_X + MAIN_W - MAIN_PAD - MAIN_REPEAT_W)     /* 179 */
#define MAIN_REPEAT_Y   MAIN_TRAN_Y                                      /* 114 */
#define MAIN_REPEAT_H   MAIN_TRAN_H                                      /* 18  */
#define MAIN_FOOT_Y     (MAIN_Y + 108 + MAIN_VIZ_GROW)    /* 134 */

/* ------------------------------------------------------- EQ window internals
 * Build 22: title 154..165, buttons 173..184, faders 191..248, labels 255..262.
 * Give 24 rows to the spectrum. Keep the four 6 px gaps and the label baseline. */
#define EQ_GAP          6                            /* equal breathing room */
#define EQ_TITLE_Y      (EQ_Y + 1)                   /* 154 */
#define EQ_TITLE_H      12                           /* 154..165 */
/* Title bar: 'EQUALIZER - <PRESET>' (white) across the full width. */
#define EQ_TITLE_TEXT_X (EQ_X + 5)                   /* 5   */
#define EQ_TITLE_TEXT_Y (EQ_TITLE_Y + 2)             /* 156 */
#define EQ_BAND_X0      2                            /* build 16: 4 -> 2, the
                                                      * band bank slides left to
                                                      * open the preamp gap */
#define EQ_BAND_W       20
#define EQ_BAND_GAP     2
#define EQ_BAND_PITCH   (EQ_BAND_W + EQ_BAND_GAP)    /* 22 */
#define EQ_BANDS        10
#define EQ_TRACK_W      6
/* Button row: PRESETS + RESET side by side, centred, 173..184 — EQ_GAP of panel
 * gradient under the title bar's dark line and before the track tops. Defined
 * before the track block because the track y is chained off it. */
#define EQ_BTN_H        12
#define EQ_BTN_W        64
#define EQ_BTN_GAP      8
#define EQ_BTN_Y        (EQ_TITLE_Y + EQ_TITLE_H + 1 + EQ_GAP)  /* 173 */
#define EQ_BTN_X0       (EQ_X + (EQ_W - (2 * EQ_BTN_W + EQ_BTN_GAP)) / 2)  /* 52 */
#define EQ_PRESETS_X    EQ_BTN_X0                    /* 52..115 */
#define EQ_RESET_X      (EQ_BTN_X0 + EQ_BTN_W + EQ_BTN_GAP)  /* 124..187 */
/* The faders absorb the main panel growth; the four gaps stay equal. */
#define EQ_TRACK_Y      (EQ_BTN_Y + EQ_BTN_H + EQ_GAP)          /* 191 */
#define EQ_TRACK_H      (82 - MAIN_VIZ_GROW)                  /* 191..248 */
#define EQ_LABEL_Y      (EQ_TRACK_Y + EQ_TRACK_H + EQ_GAP)      /* 255, EQ_GAP clear above */
#define EQ_TRACK_MID_Y  (EQ_TRACK_Y + EQ_TRACK_H / 2)           /* 220 */
/* Build 14+: every fader track (10 bands + preamp) is ONE solid-colour rail
 * over the FULL track height. The hue follows the thumb's position on the gain
 * scale — green at -12 dB, yellow at 0 dB, red at +12 dB (the classic spectrum
 * ramp), interpolated in EQ_RAIL_STEPS discrete steps (13, odd so the 0 dB step
 * is the ramp's pure yellow). Moving the thumb re-hues the whole rail; the
 * colour is recomputed in the draw call. */
#define EQ_RAIL_STEPS   13
/* Preamp column stays far right (ctl 0). Build 16 slid the band bank's left
 * edge from 4 to 2; band 9's thumb now ends at 217, so x 218..226 is a 9 px
 * panel-gradient gap before the preamp thumb at 227 (build 15: 7 px). The
 * 240 px panel with a locked 22 px band pitch leaves no more slack than that:
 * 10 cells (218 px) + the 12 px preamp thumb fill 2..238 of the interior. */
#define EQ_PRE_X        (EQ_X + 230)                 /* 230..237 */
#define EQ_PRE_W        8
#define EQ_PRE_THUMB_X  (EQ_X + 227)                 /* 12 wide thumb */
#define EQ_PRE_THUMB_W  12
/* Vertical center line of band k (also its label center). */
#define EQ_BAND_CX(k)   (EQ_X + EQ_BAND_X0 + (k) * EQ_BAND_PITCH + EQ_BAND_W / 2)
#define EQ_BAND_X(k)    (EQ_X + EQ_BAND_X0 + (k) * EQ_BAND_PITCH)

/* ------------------------------------------------- playlist window internals */
#define PL_TITLE_Y      (PL_Y + 1)                   /* 3  */
#define PL_TITLE_H      12
#define PL_PAD          4
#define PL_LIST_Y       (PL_Y + 18)                  /* 20 */
#define PL_LIST_H       (PL_H - 18 - 4)              /* 246 */
#define PL_ROW_H        12
#define PL_ROWS         20

/* ---------------------------------------------------------- START menu overlay
 * Centered 160x70 panel over the whole screen (480x272 -> at 160,101).
 * Items are 14px rows; the focused one is filled with COL_ACTIVE. */
#define MENU_W          160
#define MENU_H          70
#define MENU_X          160
#define MENU_Y          101
#define MENU_ITEM_H     14
#define MENU_ITEM_Y0    (MENU_Y + 7)
#define MENU_ITEM_X     (MENU_X + 5)
#define MENU_ITEM_W     (MENU_W - 10)

#endif
