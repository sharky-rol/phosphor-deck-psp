/* font.h — bitmap font rendering over the gu2d sprite layer.
 *
 * Faces (index into the generated tables in font_data.h):
 *   FACE_6X8  = 0   6x8 cells, ASCII 32..126
 *   FACE_8X12 = 1   8x12 cells, ASCII 32..126
 *
 * Transport glyph ids are >= 128 and always render as 12x12 hand-drawn art.
 * Glyph rows are bit-packed with stride (w+7)/8 and bit7 = leftmost pixel;
 * font_draw() and font_glyph() hide that from callers.
 */
#ifndef FONT_H
#define FONT_H
#include "gu2d.h"

#define FACE_6X8  0
#define FACE_8X12 1

enum {
    GLYPH_PLAY = 128,
    GLYPH_PAUSE,
    GLYPH_STOP,
    GLYPH_PREV,
    GLYPH_NEXT,
    GLYPH_EQ,
    GLYPH_PL,
    GLYPH_MN,
    GLYPH_COUNT
};

/* Draw s at (x,y); returns the x just past the last glyph (advance includes 1px spacing). */
int font_draw(int x, int y, const char *s, int face, u32 color);

/* Pixel width of s on the given face (including inter-glyph spacing). */
int font_width(const char *s, int face);

/* Like font_draw(), but pixels outside [clip_x0, clip_x1) are dropped and
 * every advance is kept — the scrolling song title needs hard clipping without
 * a scissor change (the GE scissor is already used for the frame). */
int font_draw_clip(int x, int y, const char *s, int face, u32 color,
                   int clip_x0, int clip_x1);

/* Raw glyph access for transport/icon code.
 * Returns 0 on success, -1 for an unknown character. *bits is a row-major
 * bit-packed bitmap, stride = (*w + 7) / 8; the w and h out-params describe the cell.
 * Blank glyphs (space) return a valid pointer to zero rows. */
int font_glyph(int ch, int face, const unsigned char **bits, int *w, int *h);
#endif
