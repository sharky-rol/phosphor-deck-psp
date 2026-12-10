/* gu2d.h — minimal sceGu 2D sprite layer (rects + vertical gradients). */
#ifndef GU2D_H
#define GU2D_H
#include <stdint.h>
typedef uint32_t u32; typedef uint16_t u16; typedef int16_t s16;
#define SCR_W 480
#define SCR_H 272
void gu2d_init(void);   /* sceGuInit, VRAM draw/disp buffers, 2D state (mirrors FO3 setup_gui) */
void gu2d_begin(void);  /* sceGuStart(GU_DIRECT, list); reset vertex idx */
void gu2d_clear(u32 c); /* full-screen clear (ARGB input) */
void gu2d_rect(int x, int y, int w, int h, u32 c);  /* solid color sprite quad, batched */
void gu2d_grad_v(int x, int y, int w, int h, u32 top, u32 bot); /* vertical gradient as h 1px rects */
void gu2d_canvas_rgba(const u32 *rgba, int tw, int th, int w, int h); /* opaque full-screen texture */
void gu2d_end(void);    /* flush pool in ONE sceGuDrawArray, finish, vblank, swap, reset idx */

/* QA: copy the frame currently being displayed into an internal RAM buffer
 * (512x272 RGBA). PPSSPP's debugger cannot read GE framebuffer contents back
 * (VRAM reads serve a stale snapshot, and the D3D11 backend refuses
 * gpu.buffer.screenshot), so instead the same draw calls are replayed onto a
 * RAM canvas: draw calls switch to software between capture_begin/end.
 * Player rectangles match the GE; the texture replay uses nearest-neighbour
 * instead of the linear filtering used for the live fullscreen visualizer. */
u32  gu2d_shot_addr(void);
void gu2d_capture_begin(void);
int  gu2d_capture_end(u32 *hash);   /* writes back dcache, returns bytes */
#endif
