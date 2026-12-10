/* font.c — bitmap font renderer: every set bit becomes one 1x1 gu2d rect, so a
 * whole text screen stays batching-friendly inside a single GU frame. */
#include "font.h"
#include "font_data.h"

static const unsigned char *const transport[GLYPH_COUNT] = {
    (const unsigned char *)glyph_play,
    (const unsigned char *)glyph_pause,
    (const unsigned char *)glyph_stop,
    (const unsigned char *)glyph_prev,
    (const unsigned char *)glyph_next,
    (const unsigned char *)glyph_eq,
    (const unsigned char *)glyph_pl,
    (const unsigned char *)glyph_mn,
};

static int face_w(int face) {
    return (face == FACE_8X12) ? FACE_8X12_W : FACE_6X8_W;
}

int font_glyph(int ch, int face, const unsigned char **bits, int *w, int *h) {
    if (ch >= GLYPH_PLAY && ch < GLYPH_PLAY + GLYPH_COUNT) {
        *bits = transport[ch - GLYPH_PLAY];
        *w = 12;
        *h = 12;
        return 0;
    }
    if (ch < FONT_ASCII_FIRST || ch > FONT_ASCII_LAST) return -1;
    if (face == FACE_8X12) {
        *bits = font_8x12[ch - FONT_ASCII_FIRST];
        *w = FACE_8X12_W;
        *h = FACE_8X12_H;
    } else {
        *bits = font_6x8[ch - FONT_ASCII_FIRST];
        *w = FACE_6X8_W;
        *h = FACE_6X8_H;
    }
    return 0;
}

static void draw_bits(int x, int y, const unsigned char *bits, int w, int h, u32 color) {
    int stride = (w + 7) >> 3;
    for (int row = 0; row < h; row++) {
        const unsigned char *r = bits + row * stride;
        for (int col = 0; col < w; col++) {
            if (r[col >> 3] & (0x80 >> (col & 7)))
                gu2d_rect(x + col, y + row, 1, 1, color);
        }
    }
}

static int char_advance(int ch, int face) {
    if (ch >= GLYPH_PLAY && ch < GLYPH_PLAY + GLYPH_COUNT) return 12 + 1;
    return face_w(face) + 1;
}

int font_draw(int x, int y, const char *s, int face, u32 color) {
    int cx = x;
    for (const unsigned char *p = (const unsigned char *)s; *p; p++) {
        const unsigned char *bits;
        int w, h;
        if (*p != ' ' && font_glyph(*p, face, &bits, &w, &h) == 0)
            draw_bits(cx, y, bits, w, h, color);
        cx += char_advance(*p, face);
    }
    return cx;
}

int font_width(const char *s, int face) {
    int w = 0;
    for (const unsigned char *p = (const unsigned char *)s; *p; p++)
        w += char_advance(*p, face);
    return w;
}

static void draw_bits_clip(int x, int y, const unsigned char *bits, int w, int h,
                           u32 color, int cx0, int cx1) {
    int stride = (w + 7) >> 3;
    int x0 = x < cx0 ? cx0 : x;
    int x1 = x + w > cx1 ? cx1 : x + w;
    if (x1 <= x0) return;
    for (int row = 0; row < h; row++) {
        const unsigned char *r = bits + row * stride;
        for (int col = x0 - x; col < x1 - x; col++) {
            if (r[col >> 3] & (0x80 >> (col & 7)))
                gu2d_rect(x + col, y + row, 1, 1, color);
        }
    }
}

int font_draw_clip(int x, int y, const char *s, int face, u32 color,
                   int clip_x0, int clip_x1) {
    int cx = x;
    for (const unsigned char *p = (const unsigned char *)s; *p; p++) {
        const unsigned char *bits;
        int w, h;
        if (*p != ' ' && font_glyph(*p, face, &bits, &w, &h) == 0)
            draw_bits_clip(cx, y, bits, w, h, color, clip_x0, clip_x1);
        cx += char_advance(*p, face);
    }
    return cx;
}
