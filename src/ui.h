/* ui.h — draws the four Winamp 2 panels (main, EQ, playlist, spectrum strip).
 * Geometry/palette constants live in winamp.h and are re-exported by including it. */
#ifndef UI_H
#define UI_H
#include "winamp.h"

/* Draws the whole static frame. Call between gu2d_begin() and gu2d_end(). */
void ui_draw_all(void);
void ui_display_ascii(const char *src, char *out, int cap);

/* Control rect (screen space) of the focused control, per the input.h enums.
 * Used for the 1px accent focus ring and by QA to locate the highlight. */
void ui_rect_focus(int win, int ctl, int *x, int *y, int *w, int *h);
#endif
