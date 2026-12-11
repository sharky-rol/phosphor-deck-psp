/* src/ui.c — the Winamp 2 panels. Every pixel here is procedural:
 * gradients, 1px bevels and 1x1 rects from the bitmap font. No Nullsoft art.
 *
 * Layout (Task 10, 480x272):
 *   main 240x126 top-left | EQ 240x141 under it (left column reaches the
 *   screen bottom like the playlist) | playlist 240x268 on the right.
 *   The spectrum analyser is a band INSIDE the main window, right under the
 *   elapsed-clock/song-title row; the old 240x34 bottom strip is gone.
 *
 * Placeholder content only in Task 3; Task 5b wires it to the audio engine:
 * live song title (scrolling), bitrate/sample-rate, elapsed/total, the seek
 * thumb position and the real playlist rows with the playing row highlighted.
 */
#include <stdio.h>
#include "ui.h"
#include "gu2d.h"
#include "font.h"
#include "input.h"
#include "audio.h"
#include "browser.h"
#include "eq.h"
#include "preset.h"
#include "viz.h"
#include "probe.h"

/* ------------------------------------------------------------- primitives */

/* Centered 6x8/8x12 text around cx. */
static void text_c(int cx, int y, const char *s, int face, u32 col) {
    font_draw(cx - font_width(s, face) / 2, y, s, face, col);
}

/* The bitmap font covers ASCII 32..126; the ID3 display string uses a UTF-8
 * en-dash (E2 80 93). Map it to '-' and drop any other multi-byte sequence so
 * a tagged title never renders as a run of blank cells. */
void ui_display_ascii(const char *in, char *out, int n) {
    const unsigned char *p = (const unsigned char *)in;
    int o = 0;
    while (*p && o < n - 1) {
        unsigned c = *p;
        if (c < 0x80) {
            out[o++] = (char)c;
            p++;
        } else if (c == 0xE2 && p[1] == 0x80 && p[2] == 0x93) {
            out[o++] = '-';
            p += 3;
        } else if (c >= 0xC0) {
            p += (c >= 0xF0) ? 4 : (c >= 0xE0) ? 3 : 2;
        } else {
            p++;
        }
    }
    out[o] = 0;
}

/* Draw s but stop at the last glyph that still fits in max_w pixels. */
static void text_trunc(int x, int y, const char *s, int face, u32 col, int max_w) {
    int cx = x;
    const int adv = (face == FACE_8X12) ? 9 : 7;
    for (const unsigned char *p = (const unsigned char *)s; *p; p++) {
        char one[2] = { (char)*p, 0 };
        if (cx - x + adv > max_w) break;
        font_draw(cx, y, one, face, col);
        cx += adv;
    }
}

static void fmt_time(char *buf, int n, int sec) {
    if (sec < 0) sec = 0;
    snprintf(buf, (size_t)n, "%d:%02d", sec / 60, sec % 60);
}

/* Panel: vertical gradient fill + raised 1px frame (light slate COL_BEVEL_HI on
 * top/left, dark COL_BEVEL_LO on bottom/right) — the outer frame of every
 * window pops against the near-black screen gap. */
static void panel_frame(int x, int y, int w, int h) {
    gu2d_grad_v(x, y, w, h, COL_PANEL_TOP, COL_PANEL_BOT);
    gu2d_rect(x, y, w, 1, COL_BEVEL_HI);
    gu2d_rect(x, y, 1, h, COL_BEVEL_HI);
    gu2d_rect(x, y + h - 1, w, 1, COL_BEVEL_LO);
    gu2d_rect(x + w - 1, y, 1, h, COL_BEVEL_LO);
}

/* Sunken area (LCD rows, list background): reverse bevel — 1px dark on
 * top/left, 1px light (COL_INSET_EDGE) on bottom/right, so the field reads as
 * recessed into the slate chrome. */
static void inset_panel(int x, int y, int w, int h, u32 fill) {
    gu2d_rect(x, y, w, h, fill);
    gu2d_rect(x, y, w, 1, COL_BEVEL_LO);
    gu2d_rect(x, y, 1, h, COL_BEVEL_LO);
    gu2d_rect(x, y + h - 1, w, 1, COL_INSET_EDGE);
    gu2d_rect(x + w - 1, y, 1, h, COL_INSET_EDGE);
}

/* Title bar: lighter slate gradient strip, raised like a plaque — bright
 * COL_TITLE_EDGE line on top+left, dark COL_BEVEL_LO on bottom+right (the
 * bottom line lands on the row under the bar, y+h). */
static void title_bar(int x, int y, int w, int h) {
    gu2d_grad_v(x, y, w, h, COL_TITLEBAR_HI, COL_TITLEBAR);
    gu2d_rect(x, y, w, 1, COL_TITLE_EDGE);
    gu2d_rect(x, y, 1, h, COL_TITLE_EDGE);
    gu2d_rect(x + w - 1, y, 1, h, COL_BEVEL_LO);
    gu2d_rect(x, y + h, w, 1, COL_BEVEL_LO);
}

/* Classic title trim: brass hairline and dark return, clipped by labels. */
static void title_rule(int left, int right, int y) {
    if (right - left < 6) return;
    gu2d_rect(left, y + 4, right - left, 1, COL_BRASS_SHADE);
    gu2d_rect(left, y + 5, right - left, 1, COL_BRASS_EDGE);
    gu2d_rect(left, y + 6, right - left, 1, COL_BEVEL_LO);
}

/* Raised thumb block (slider / seek knobs). */
static void thumb_block(int x, int y, int w, int h) {
    gu2d_grad_v(x, y, w, h, COL_THUMB_HI, COL_THUMB_LO);
    gu2d_rect(x, y, w, 1, 0xFFF4F4F8u);
    gu2d_rect(x, y + h - 1, w, 1, COL_BEVEL_LO);
    gu2d_rect(x + w - 1, y, 1, h, COL_BEVEL_LO);
}

/* Raised button; glyph_id >= 0 draws a 12x12 transport glyph, else the label.
 * Build 15 skeuomorphism: 1px crisp white COL_BEVEL_LITE on top+left, 1px dark
 * COL_BEVEL_LO on bottom+right over the gray face gradient. */
static void button_draw(int x, int y, int w, int h, int glyph_id, const char *label) {
    gu2d_grad_v(x, y, w, h, COL_BUTTON_TOP, COL_BUTTON_BOT);
    gu2d_rect(x, y, w, 1, COL_BEVEL_LITE);
    gu2d_rect(x, y, 1, h, COL_BEVEL_LITE);
    gu2d_rect(x, y + h - 1, w, 1, COL_BEVEL_LO);
    gu2d_rect(x + w - 1, y, 1, h, COL_BEVEL_LO);
    gu2d_rect(x + 2, y + h / 2, w - 4, 1, COL_BUTTON_SHEEN);
    if (glyph_id >= 0) {
        char g[2] = { (char)glyph_id, 0 };
        font_draw(x + (w - 12) / 2, y + (h - 12) / 2, g, FACE_6X8, COL_BUTTON_INK);
    } else if (label) {
        text_c(x + w / 2, y + (h - 8) / 2, label, FACE_6X8, COL_BUTTON_INK);
    }
}

/* Raised toggle button (Task 9, reskin): same raised bevel as button_draw when
 * off (white top/left, dark bottom/right); when active the whole face is filled
 * with the green COL_ACTIVE and the label is near-black, plus the state
 * underline. The bevel stays raised in both states — the green fill is the
 * accent language, the 3D edge is constant. Solid unblended rects only. */
static void toggle_button(int x, int y, int w, int h, const char *label, int active) {
    if (active) gu2d_rect(x, y, w, h, COL_ACTIVE);
    else        gu2d_grad_v(x, y, w, h, COL_BUTTON_TOP, COL_BUTTON_BOT);
    gu2d_rect(x, y, w, 1, COL_BEVEL_LITE);
    gu2d_rect(x, y, 1, h, COL_BEVEL_LITE);
    gu2d_rect(x, y + h - 1, w, 1, COL_BEVEL_LO);
    gu2d_rect(x + w - 1, y, 1, h, COL_BEVEL_LO);
    /* Keep spaces narrow enough to center the full "REP - ALL" label. */
    int text_w = 0;
    for (const char *p = label; *p; ++p) text_w += *p == ' ' ? 3 : 7;
    int tx = x + (w - text_w) / 2;
    for (const char *p = label; *p; ++p) {
        char glyph[2] = {*p, 0};
        if (*p != ' ') font_draw(tx, y + (h - 8) / 2, glyph, FACE_6X8,
                                 active ? COL_ACTIVE_INK : COL_BUTTON_INK);
        tx += *p == ' ' ? 3 : 7;
    }
    if (active) gu2d_rect(x + 1, y + h - 2, w - 2, 1, COL_ACTIVE_INK);
}

/* Build 14 EQ fader rails: a per-channel integer lerp (alpha forced opaque,
 * same shape as gu2d's) and the rail hue for a gain. */
static u32 rail_mix(u32 a, u32 b, int num, int den) {
    u32 out = 0xFF000000u;
    for (int sh = 0; sh < 24; sh += 8) {
        int av = (int)((a >> sh) & 0xFF), bv = (int)((b >> sh) & 0xFF);
        out |= (u32)(av + (bv - av) * num / den) << sh;
    }
    return out;
}

/* ONE uniform rail colour per fader, re-hued from the thumb's position: green
 * at -12 dB, yellow at 0 dB, red at +12 dB, using the classic spectrum ramp.
 * The interpolation is quantised into EQ_RAIL_STEPS (13) discrete hues — an odd
 * count so the 0 dB step is exactly the ramp's pure yellow — and the whole rail
 * is a single solid rect in that colour, so the canvas replay stays exact. */
static u32 rail_color(int db100) {
    int t, lvl;
    if (db100 < -1200) db100 = -1200;
    if (db100 > 1200) db100 = 1200;
    t = (db100 + 1200) * (EQ_RAIL_STEPS - 1) / 2400;      /* 0 bottom .. 12 top */
    lvl = t * 100 / (EQ_RAIL_STEPS - 1);                  /* 0 .. 100 */
    if (lvl <= 50) return rail_mix(COL_SPEC_GREEN, COL_SPEC_YELLOW, lvl, 50);
    return rail_mix(COL_SPEC_YELLOW, COL_SPEC_RED, lvl - 50, 50);
}

/* Build 14: FULL-HEIGHT solid-colour rail on an EQ fader track. The colour
 * follows the thumb (one hue for the whole column, never a gradient). Build 15
 * gives the rail the INSET treatment: 1 px dark top+left, 1 px light
 * COL_INSET_EDGE bottom+right, so the column reads as a recessed groove cut
 * into the slate chrome rather than a painted stripe. */
static void slider_rail_v(int x, int y, int w, int h, int db100) {
    gu2d_rect(x, y, w, h, rail_color(db100));
    gu2d_rect(x, y, w, 1, COL_BEVEL_LO);
    gu2d_rect(x, y, 1, h, COL_BEVEL_LO);
    gu2d_rect(x, y + h - 1, w, 1, COL_INSET_EDGE);
    gu2d_rect(x + w - 1, y, 1, h, COL_INSET_EDGE);
}

/* Thumb on a rail column (x,y,w,h) at frac 0..1024 of the column; 4 px tall,
 * warm gray with a bright top edge. Build 14 replaced the gold bottom-up fill
 * with the static rail, so the thumb is the only thing the gain moves. */
static void slider_thumb_v(int x, int y, int w, int h, int frac) {
    if (frac < 0) frac = 0;
    if (frac > 1024) frac = 1024;
    int ty = y + (h - 4) * frac / 1024;
    gu2d_rect(x, ty, w, 4, COL_EQ_THUMB);
    gu2d_rect(x, ty, w, 1, COL_EQ_THUMB_HI);
    gu2d_rect(x, ty + 3, w, 1, COL_BEVEL_LO);
    gu2d_rect(x + w - 1, ty, 1, 4, COL_BEVEL_LO);
}

/* Horizontal bar (seek / volume / balance): inset groove (dark top/left, light
 * bottom/right), fill, thumb. */
static void bar_h(int x, int y, int w, int h, int frac, u32 fill) {
    if (frac < 0) frac = 0;
    if (frac > 1024) frac = 1024;
    gu2d_rect(x, y, w, h, COL_INSET);
    gu2d_rect(x, y, w, 1, COL_BEVEL_LO);
    gu2d_rect(x, y, 1, h, COL_BEVEL_LO);
    int fw = (w - 2) * frac / 1024;
    if (fw > 0) gu2d_rect(x + 1, y + 1, fw, h - 2, fill);
    gu2d_rect(x, y + h - 1, w, 1, COL_INSET_EDGE);       /* inset: light bottom */
    gu2d_rect(x + w - 1, y, 1, h, COL_INSET_EDGE);       /* inset: light right */
    int tx = x + 1 + fw - 2;
    if (tx < x + 1) tx = x + 1;
    if (tx > x + w - 5) tx = x + w - 5;
    thumb_block(tx, y, 4, h);
    gu2d_rect(tx + 1, y + 2, 1, h - 4, COL_BEVEL_LO);
}

/* --------------------------------------------------------- spectrum band */

/* Task 10: the analyser lives INSIDE the main window, directly under the
 * clock/title row. Heights come from viz.c in the fixed 0..VIZ_BAR_MAX scale
 * and are mapped onto the 40 drawable rows of the band interior.
 * Solid unblended rects at integer coords — the QA canvas replays exactly
 * these pixels. */
static void spectrum_band(void) {
    const int x = MAIN_BAND_X, y = MAIN_BAND_Y, w = MAIN_BAND_W, h = MAIN_BAND_H;
    const int base = y + h - 2;              /* last row inside the bevels */
    const int ih = h - 2;                    /* interior excludes bevels */
    const int bars_w = VIZ_BARS * VIZ_PITCH - 1;      /* 199 */
    const int x0 = x + (w - bars_w) / 2;     /* centred: 4 + 16 = 20 */

    gu2d_rect(x, y, w, h, COL_SPEC_BG);
    /* Inset field (build 15): dark on top+left, light on bottom+right — the
     * analyser band reads as a recessed window in the main panel. */
    gu2d_rect(x, y, w, 1, COL_BEVEL_LO);
    gu2d_rect(x, y, 1, h, COL_BEVEL_LO);
    gu2d_rect(x, y + h - 1, w, 1, COL_INSET_EDGE);
    gu2d_rect(x + w - 1, y, 1, h, COL_INSET_EDGE);
    /* faint baseline groove under the bars */
    gu2d_rect(x + 1, base, w - 2, 1, COL_SPEC_BASE);

    for (int gy = y + 4; gy < base; gy += 5)
        for (int gx = x + 5; gx < x + w - 2; gx += 12)
            gu2d_rect(gx, gy, 1, 1, COL_SPECTRUM_DOT);

    /* 40 log-spaced bars: 4 px wide on a 5 px pitch, green -> yellow -> red by
     * level, 1 px white peak caps. */
    for (int k = 0; k < VIZ_BARS; k++) {
        int bh = viz_bar_height(k);
        int ph = viz_peak_height(k);
        int bx = x0 + k * VIZ_PITCH;
        int bpx, ppx;

        if (bh < 0) bh = 0;
        if (bh > VIZ_BAR_MAX) bh = VIZ_BAR_MAX;
        if (ph < 0) ph = 0;
        if (ph > VIZ_BAR_MAX) ph = VIZ_BAR_MAX;
        bpx = (bh * ih + VIZ_BAR_MAX / 2) / VIZ_BAR_MAX;
        ppx = (ph * ih + VIZ_BAR_MAX / 2) / VIZ_BAR_MAX;
        if (bpx > ih) bpx = ih;
        if (ppx > ih) ppx = ih;

        if (bpx > 0) {
            u32 col = (bh * 100 < VIZ_BAR_MAX * 60) ? COL_SPEC_GREEN
                    : (bh * 100 < VIZ_BAR_MAX * 85) ? COL_SPEC_YELLOW : COL_SPEC_RED;
            gu2d_rect(bx, base - bpx + 1, VIZ_BAR_W, bpx, col);
        }
        if (ppx > 0) gu2d_rect(bx, base - ppx + 1, VIZ_BAR_W, 1, COL_SPEC_PEAK);
    }
}

/* ------------------------------------------------------------- main window */

static void main_window(void) {
    const int x = MAIN_X, y = MAIN_Y, w = MAIN_W;
    const int stride = 7;   /* 6px glyph + 1px spacing */

    panel_frame(x, y, w, MAIN_H);

    /* --- title bar: text only (Task 10 removed the orange monogram) --- */
    title_bar(x + 1, MAIN_TITLE_Y, w - 2, MAIN_TITLE_H);
    title_rule(x + 6 + font_width("PHOSPHOR DECK", FACE_6X8) + 6,
               x + w - 10 - 4 * stride, MAIN_TITLE_Y);
    font_draw(x + 6, MAIN_TITLE_Y + 2, "PHOSPHOR DECK", FACE_6X8, COL_TITLE_TEXT);
    font_draw(x + w - 5 - 4 * stride, MAIN_TITLE_Y + 2, "v" APP_VERSION, FACE_6X8, COL_TITLE_TEXT_DIM);

    /* --- row 2: big elapsed clock left, live title to its right. The title
     * scrolls 1 px / 2 frames with a 60-frame pause at the loop end (classic
     * Winamp); titles that fit the reduced window are drawn at rest. --- */
    inset_panel(x + MAIN_PAD, MAIN_SONG_Y, MAIN_INNER_W, MAIN_SONG_H, COL_INSET);
    {
        char clk[16];
        fmt_time(clk, (int)sizeof clk, audio_elapsed());
        font_draw_clip(MAIN_TIME_X, MAIN_SONG_Y + 1, clk, FACE_8X12, COL_TEXT,
                       MAIN_TIME_X, MAIN_TIME_RULE_X - 2);
        gu2d_rect(MAIN_TIME_RULE_X, MAIN_SONG_Y + 2, 1, MAIN_SONG_H - 4, COL_DIVIDER);
    }
    {
        const int clip_x0 = MAIN_TITLE_X;
        const int clip_x1 = x + MAIN_PAD + MAIN_INNER_W - 2;
        const int avail = clip_x1 - clip_x0;
        const int cur = audio_current();
        char raw[128], a[128];
        int tw, off = 0;

        if (cur >= 0 && audio_track(cur)) snprintf(raw, sizeof raw, "%s", audio_track(cur)->title);
        else snprintf(raw, sizeof raw, "%s", "No track loaded");
        ui_display_ascii(raw, a, (int)sizeof a);
        tw = font_width(a, FACE_8X12);
        if (tw > avail) {
            int span = tw + 12;
            int total = span + 60;
            int t = (int)((PROBE_BASE[P_FRAME] & 0x3FFFFFFFu) / 2 % (u32)total);
            off = (t < span) ? t : span;
        }
        font_draw_clip(clip_x0 - off, MAIN_SONG_Y + 1, a, FACE_8X12,
                       COL_TEXT, clip_x0, clip_x1);
    }

    /* --- spectrum band, directly under the clock/title row --- */
    spectrum_band();

    /* --- info row: real bitrate / sample rate, elapsed / total --- */
    {
        char info[40];
        int kb = audio_bitrate_kbps(), hz = audio_sample_hz();
        int el = audio_elapsed(), tot = audio_total();
        char t[32];
        int em = el / 60, tm2 = tot / 60;

        if (kb > 0 && hz > 0) snprintf(info, sizeof info, "%d kbps  %d kHz", kb, hz / 1000);
        else snprintf(info, sizeof info, "--- kbps  -- kHz");
        font_draw(x + MAIN_PAD, MAIN_INFO_Y, info, FACE_6X8, COL_TEXT_DIM);

        if (em > 999) em = 999;
        if (tm2 > 999) tm2 = 999;
        snprintf(t, sizeof t, "%02d:%02d/%02d:%02d", em, el % 60, tm2, tot % 60);
        font_draw(x + w - MAIN_PAD - font_width(t, FACE_6X8), MAIN_INFO_Y, t,
                  FACE_6X8, COL_TEXT);
    }

    /* --- seek bar: thumb at elapsed*1024/total --- */
    {
        int el = audio_elapsed(), tot = audio_total();
        int frac = (tot > 0) ? el * 1024 / tot : 0;
        bar_h(x + MAIN_PAD, MAIN_SEEK_Y, MAIN_INNER_W, MAIN_SEEK_H, frac, COL_FILL);
    }

    /* --- EQ / PL / MN mini buttons --- */
    {
        int bx = x + MAIN_PAD;
        button_draw(bx, MAIN_CTRL_Y, MAIN_MINI_W, MAIN_CTRL_H, -1, "EQ");
        bx += MAIN_MINI_W + MAIN_MINI_GAP;
        button_draw(bx, MAIN_CTRL_Y, MAIN_MINI_W, MAIN_CTRL_H, -1, "PL");
        bx += MAIN_MINI_W + MAIN_MINI_GAP;
        button_draw(bx, MAIN_CTRL_Y, MAIN_MINI_W, MAIN_CTRL_H, -1, "MN");
    }

    /* --- volume / balance --- */
    font_draw(112, MAIN_VOL_Y - 1, "VOL", FACE_6X8, COL_TEXT_DIM);
    bar_h(MAIN_VOL_X, MAIN_VOL_Y, MAIN_VOL_W, 6, 700, COL_FILL);
    font_draw(112, MAIN_BAL_Y - 1, "BAL", FACE_6X8, COL_TEXT_DIM);
    bar_h(MAIN_VOL_X, MAIN_BAL_Y, MAIN_VOL_W, 6, 512, COL_FILL_BAL);

    /* --- transport row: PREV PLAY STOP NEXT, centered, flanked by the
     * SHUFFLE / REPEAT mode toggles (Task 9, spelled out in Task 10) --- */
    {
        const int total = 4 * MAIN_TRAN_W + 3 * MAIN_TRAN_GAP;
        int bx = x + (w - total) / 2;
        static const int ids[4] = { GLYPH_PREV, GLYPH_PLAY, GLYPH_STOP, GLYPH_NEXT };
        for (int i = 0; i < 4; i++) {
            button_draw(bx, MAIN_TRAN_Y, MAIN_TRAN_W, MAIN_TRAN_H, ids[i], 0);
            bx += MAIN_TRAN_W + MAIN_TRAN_GAP;
        }
    }

    /* The repeat button has two active modes; show the full mode name. */
    {
        const char *rpt = audio_repeat_mode() == REPEAT_ONE ? "REP - 1" : "REP - ALL";
        toggle_button(MAIN_SHUFFLE_X, MAIN_SHUFFLE_Y, MAIN_SHUFFLE_W, MAIN_SHUFFLE_H,
                      "SHUFFLE", audio_shuffle_on());
        toggle_button(MAIN_REPEAT_X, MAIN_REPEAT_Y, MAIN_REPEAT_W, MAIN_REPEAT_H,
                      rpt, 1);
    }

    /* --- bottom status area (mono/stereo + format, static in T3) --- */
    gu2d_rect(x + 1, MAIN_FOOT_Y - 1, w - 2, 1, COL_BEVEL_LO);
    gu2d_rect(x + 1, MAIN_FOOT_Y, w - 2, 1, COL_FOOT_LINE);
    gu2d_rect(x + 6, MAIN_FOOT_Y + 7, 3, 3, COL_LED_GREEN);
    font_draw(x + 12, MAIN_FOOT_Y + 4, "STEREO", FACE_6X8, COL_TEXT_DIM);
    font_draw(x + w - 5 - 3 * stride, MAIN_FOOT_Y + 4, "MP3", FACE_6X8, COL_TEXT_DIM);
}

/* Slider thumb position for a gain in dB*100 (-1200..+1200 -> frac 0..1024,
 * 0 dB = 512). */
static int db_frac(int db100) {
    if (db100 < -1200) db100 = -1200;
    if (db100 > 1200) db100 = 1200;
    return (1200 - db100) * 1024 / 2400;
}

/* --------------------------------------------------------------- EQ window */

static const char *const eq_band_label[EQ_BANDS] = {
    "60", "170", "310", "600", "1K", "3K", "6K", "12K", "14K", "16K"
};

static void eq_window(void) {
    const int x = EQ_X, y = EQ_Y, w = EQ_W;

    panel_frame(x, y, w, EQ_H);

    /* --- title bar: 'EQUALIZER - <PRESET>' across the full width ----------- */
    title_bar(x + 1, EQ_TITLE_Y, w - 2, EQ_TITLE_H);
    {
        const char *nm = preset_display_name(eq_preset_current());
        char ttl[48];
        snprintf(ttl, sizeof ttl, "EQUALIZER - %s", nm);
        /* belt and braces: if a future name ever overruns the bar, show the
         * bare name instead of cutting the word in half. */
        if (font_width(ttl, FACE_6X8) > EQ_X + EQ_W - 4 - EQ_TITLE_TEXT_X)
            snprintf(ttl, sizeof ttl, "%s", nm);
        title_rule(EQ_TITLE_TEXT_X + font_width(ttl, FACE_6X8) + 5,
                   x + w - 5, EQ_TITLE_Y);
        font_draw(EQ_TITLE_TEXT_X, EQ_TITLE_TEXT_Y, ttl, FACE_6X8, COL_TITLE_TEXT);
    }

    /* --- button row, clear of the title bar and ABOVE the sliders: EQ_GAP of
     * panel gradient above and below (build 17 equal-spacing pass) ---------- */
    button_draw(EQ_PRESETS_X, EQ_BTN_Y, EQ_BTN_W, EQ_BTN_H, -1, "PRESETS");
    button_draw(EQ_RESET_X, EQ_BTN_Y, EQ_BTN_W, EQ_BTN_H, -1, "RESET");

    /* --- 0 dB line across the whole slider bank (classic Winamp) --- */
    gu2d_rect(x + EQ_BAND_X0, EQ_TRACK_MID_Y, EQ_PRE_X + EQ_PRE_W - EQ_BAND_X0 - 2, 1,
              COL_EQ_GRID);

    /* --- 10 band faders: static colour rail + warm-gray thumb over it ------ */
    for (int k = 0; k < EQ_BANDS; k++) {
        int bx = EQ_BAND_X(k);
        int tx = bx + (EQ_BAND_W - EQ_TRACK_W) / 2;
        slider_rail_v(tx, EQ_TRACK_Y, EQ_TRACK_W, EQ_TRACK_H, eq_gain(k));
        slider_thumb_v(bx + 2, EQ_TRACK_Y, EQ_BAND_W - 4, EQ_TRACK_H,
                       db_frac(eq_gain(k)));
        text_c(EQ_BAND_CX(k), EQ_LABEL_Y, eq_band_label[k], FACE_6X8, COL_TEXT_DIM);
    }

    /* --- preamp fader (far right, per the locked geometry): same rail ------ */
    slider_rail_v(EQ_PRE_X, EQ_TRACK_Y, EQ_PRE_W, EQ_TRACK_H, eq_gain(EQ_PREAMP));
    slider_thumb_v(EQ_PRE_THUMB_X, EQ_TRACK_Y, EQ_PRE_THUMB_W, EQ_TRACK_H,
                   db_frac(eq_gain(EQ_PREAMP)));
}

/* --------------------------------------------------------- playlist window */

static void playlist_window(void) {
    const int x = PL_X, y = PL_Y, w = PL_W;

    panel_frame(x, y, w, PL_H);

    /* --- title bar: name left, live count right --- */
    title_bar(x + 1, PL_TITLE_Y, w - 2, PL_TITLE_H);
    font_draw(x + 6, PL_TITLE_Y + 2, "PLAYLIST", FACE_6X8, COL_TITLE_TEXT);
    {
        char n[16];
        snprintf(n, sizeof n, "%d tracks", audio_count());
        int nx = x + w - 5 - font_width(n, FACE_6X8);
        title_rule(x + 6 + font_width("PLAYLIST", FACE_6X8) + 5, nx - 5, PL_TITLE_Y);
        font_draw(nx, PL_TITLE_Y + 2, n, FACE_6X8, COL_TITLE_TEXT_DIM);
    }

    /* --- track list: real rows, playing row filled with the white band --- */
    {
        const int list_x = x + PL_PAD;
        const int list_w = w - 2 * PL_PAD - 8;
        int n = audio_count();
        int cur = audio_current();
        int live = audio_state() != 0 && cur >= 0;
        int top = input_playlist_top();
        int rows = n - top < PL_ROWS ? n - top : PL_ROWS;

        inset_panel(list_x, PL_LIST_Y, list_w, PL_LIST_H, COL_INSET);

        /* Classic brass scrollbar, sized and positioned from the viewport. */
        int sb_x = list_x + list_w + 2;
        int sb_w = (x + w - PL_PAD) - sb_x;      /* right gutter, 6px */
        gu2d_rect(sb_x, PL_LIST_Y, sb_w, PL_LIST_H, COL_SCROLL);
        gu2d_rect(sb_x, PL_LIST_Y, sb_w, 1, COL_BEVEL_LO);
        gu2d_rect(sb_x, PL_LIST_Y, 1, PL_LIST_H, COL_BEVEL_LO);
        if (n > PL_ROWS) {
            int rail_h = PL_LIST_H - 2;
            int thumb_h = rail_h * PL_ROWS / n;
            if (thumb_h < 14) thumb_h = 14;
            int sy = PL_LIST_Y + 1 + (rail_h - thumb_h) * top / (n - PL_ROWS);
            thumb_block(sb_x + 1, sy, sb_w - 2, thumb_h);
            gu2d_rect(sb_x + 2, sy + 2, sb_w - 4, thumb_h - 4, COL_BRASS_EDGE);
            gu2d_rect(sb_x + 2, sy + thumb_h / 2, sb_w - 4, 1, COL_BRASS_SHADE);
        } else {
            thumb_block(sb_x + 1, PL_LIST_Y + 1, sb_w - 2, 18);
        }

        for (int i = 0; i < rows; i++) {
            int idx = top + i;
            const track_t *t = audio_track(idx);
            int ry = PL_LIST_Y + i * PL_ROW_H;
            int hilite;
            char line[128], ttl[112], dur[16];
            int dw;

            if (!t) break;
            hilite = live && idx == cur;
            ui_display_ascii(t->title, ttl, (int)sizeof ttl);
            snprintf(line, sizeof line, "%02d. %s", idx + 1, ttl);
            if (t->duration_est > 0) {
                fmt_time(dur, (int)sizeof dur, t->duration_est);
            } else {
                snprintf(dur, sizeof dur, "--:--");
            }
            dw = font_width(dur, FACE_6X8);
            if (hilite) gu2d_rect(list_x + 1, ry, list_w - 2, PL_ROW_H, COL_PLAY_ROW);
            text_trunc(list_x + 3, ry + 2, line, FACE_6X8,
                       hilite ? COL_PLAY_ROW_INK : COL_TEXT, list_w - 10 - dw);
            font_draw(list_x + list_w - 3 - dw, ry + 2, dur, FACE_6X8,
                      hilite ? COL_PLAY_ROW_INK : COL_TEXT_DIM);
        }

        if (n == 0) {
            int cx = list_x + list_w / 2;
            int cy = PL_LIST_Y + 96;
            text_c(cx, cy, "No music found", FACE_8X12, COL_TEXT_DIM);
            text_c(cx, cy + 18, "put MP3s in ms0:/MUSIC", FACE_6X8, COL_TEXT_DIM);
            gu2d_rect(cx - 40, cy + 36, 80, 1, COL_EQ_GRID);
            text_c(cx, cy + 42, "scanning is automatic", FACE_6X8, COL_TEXT_DIM);
        }
    }
}

/* ------------------------------------------------------ focus ring + menu */

/* Control rect in screen space for the focus ring (win/ctl per input.h). */
void ui_rect_focus(int win, int ctl, int *ox, int *oy, int *ow, int *oh) {
    int x = 0, y = 0, w = 0, h = 0;

    switch (win) {
    case WIN_EQ:
        if (ctl < EQ_CTL_PREAMP || ctl >= EQ_CTL_COUNT) ctl = EQ_CTL_PREAMP;
        if (ctl == EQ_CTL_PRESETS) {
            x = EQ_PRESETS_X; y = EQ_BTN_Y; w = EQ_BTN_W; h = EQ_BTN_H;
        } else if (ctl == EQ_CTL_RESET) {
            x = EQ_RESET_X; y = EQ_BTN_Y; w = EQ_BTN_W; h = EQ_BTN_H;
        } else if (ctl == EQ_CTL_PREAMP) {
            x = EQ_PRE_X - 1; y = EQ_TRACK_Y; w = EQ_PRE_W; h = EQ_TRACK_H;
        } else {
            x = EQ_BAND_X(ctl - EQ_CTL_BAND0); y = EQ_TRACK_Y;
            w = EQ_BAND_W; h = EQ_TRACK_H;
        }
        break;
    case WIN_PL:
        ctl -= input_playlist_top();
        if (ctl < 0) ctl = 0;
        if (ctl >= PL_ROWS) ctl = PL_ROWS - 1;
        x = PL_X + PL_PAD; y = PL_LIST_Y + ctl * PL_ROW_H;
        w = PL_W - 2 * PL_PAD - 8; h = PL_ROW_H;
        break;
    case WIN_MENU:
        if (ctl < 0 || ctl >= MENU_ITEM_COUNT) ctl = MENU_ITEM_RESCAN;
        x = MENU_ITEM_X; y = MENU_ITEM_Y0 + ctl * MENU_ITEM_H;
        w = MENU_ITEM_W; h = MENU_ITEM_H;
        break;
    case WIN_MAIN:
    default:
        if (ctl == MAIN_CTL_SEEK) {
            x = MAIN_X + MAIN_PAD; y = MAIN_SEEK_Y; w = MAIN_INNER_W; h = MAIN_SEEK_H;
        } else if (ctl == MAIN_CTL_SHUFFLE) {
            x = MAIN_SHUFFLE_X; y = MAIN_SHUFFLE_Y; w = MAIN_SHUFFLE_W; h = MAIN_SHUFFLE_H;
        } else if (ctl == MAIN_CTL_REPEAT) {
            x = MAIN_REPEAT_X; y = MAIN_REPEAT_Y; w = MAIN_REPEAT_W; h = MAIN_REPEAT_H;
        } else {
            if (ctl < MAIN_CTL_EQ || ctl > MAIN_CTL_MN) ctl = MAIN_CTL_SEEK;
            x = MAIN_X + MAIN_PAD + (ctl - MAIN_CTL_EQ) * (MAIN_MINI_W + MAIN_MINI_GAP);
            y = MAIN_CTRL_Y; w = MAIN_MINI_W; h = MAIN_CTRL_H;
        }
        break;
    }

    if (ox) *ox = x;
    if (oy) *oy = y;
    if (ow) *ow = w;
    if (oh) *oh = h;
}

/* 1px cyan focus ring just OUTSIDE the control rect — the control's own art
 * (thumb, glyph, bevel) is never overdrawn, which keeps the T3 pixel asserts
 * meaningful. Cyan is distinct from the green type and the gold EQ thumbs. */
static void focus_ring(int x, int y, int w, int h) {
    x -= 1; y -= 1; w += 2; h += 2;
    if (x < 0) { x = 0; }
    if (y < 0) { y = 0; }
    if (x + w > SCR_W) w = SCR_W - x;
    if (y + h > SCR_H) h = SCR_H - y;
    gu2d_rect(x, y, w, 1, COL_FOCUS);
    gu2d_rect(x, y + h - 1, w, 1, COL_FOCUS);
    if (h > 2) {
        gu2d_rect(x, y + 1, 1, h - 2, COL_FOCUS);
        gu2d_rect(x + w - 1, y + 1, 1, h - 2, COL_FOCUS);
    }
}

static const char *const menu_label[MENU_ITEM_COUNT] = {
    "Rescan music", "Remove track", "EQ self-test (QA)", "Exit", "Browse files"
};

/* START menu: centered 160x70 panel, focused item filled with green COL_ACTIVE.
 * Every item is a raised button row (white top / dark bottom edge, build 15);
 * the focused one keeps its green accent fill. */
static void menu_overlay(int ctl) {
    panel_frame(MENU_X, MENU_Y, MENU_W, MENU_H);
    gu2d_rect(MENU_X, MENU_Y, MENU_W, 1, COL_ACTIVE);
    if (ctl < 0 || ctl >= MENU_ITEM_COUNT) ctl = MENU_ITEM_RESCAN;
    for (int i = 0; i < MENU_ITEM_COUNT; i++) {
        int iy = MENU_ITEM_Y0 + i * MENU_ITEM_H;
        if (i == ctl) {
            gu2d_rect(MENU_ITEM_X, iy, MENU_ITEM_W, MENU_ITEM_H, COL_ACTIVE);
            font_draw(MENU_ITEM_X + 3, iy + 3, menu_label[i], FACE_6X8, COL_ACTIVE_INK);
        } else {
            gu2d_rect(MENU_ITEM_X, iy, MENU_ITEM_W, 1, COL_BEVEL_LITE);
            gu2d_rect(MENU_ITEM_X, iy + MENU_ITEM_H - 1, MENU_ITEM_W, 1, COL_BEVEL_LO);
            font_draw(MENU_ITEM_X + 3, iy + 3, menu_label[i], FACE_6X8, COL_TEXT);
        }
    }
}

/* ------------------------------------------------------------------ public */

void ui_draw_all(void) {
    int win, ctl;

    main_window();
    eq_window();
    playlist_window();

    input_focus(&win, &ctl);
    if (browser_active()) {
        browser_draw();
    } else if (input_menu_is_open()) {
        menu_overlay(ctl);          /* drawn last — covers every panel */
    } else {
        int x, y, w, h;
        ui_rect_focus(win, ctl, &x, &y, &w, &h);
        focus_ring(x, y, w, h);
    }
}
