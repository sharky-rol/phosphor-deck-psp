/* gu2d.c — two-vertex sprites and textured rectangles on the PSP GU. */
#include <pspgu.h>
#include <pspdisplay.h>
#include <psputils.h>
#include <stdlib.h>
#include <malloc.h>
#include <string.h>
#include "gu2d.h"

/* Vertex layout for GU_COLOR_8888|GU_VERTEX_16BIT|GU_TRANSFORM_2D.
 * The GE wants color first, then 16-bit x,y and a 16-bit z + pad.
 * Getting this stride wrong is the classic silent-blank-screen bug. */
typedef struct { u32 color; s16 x, y, z, pad; } gu2d_v_t;

#define VPOOL_N 65536   /* verts; 2 verts per rect => 32768 rects per frame. A full
                         * 480x272 screen of 6x8 text is ~8k rects, so this holds
                         * several text-heavy panels; overflow guard below still
                         * flushes mid-frame if anything ever exceeds it. */
#define BUF_W   512

static gu2d_v_t vpool[VPOOL_N];
static int vidx;
static u32 *list_buf;
static u32 *shot_buf;   /* QA software frame canvas (RAM, stride BUF_W) */
static int soft;        /* 1 = rects are rasterised into shot_buf, not the GE */
static int started;

/* Scene colors are authored 0xAARRGGBB; GU wants 0xAABBGGRR. */
static u32 gu_rgb(u32 argb) {
    return (argb & 0xFF00FF00u) | ((argb & 0x000000FFu) << 16) | ((argb >> 16) & 0x000000FFu);
}

static void flush_pool(void) {
    if (vidx <= 0 || !started) return;
    gu2d_v_t *p = sceGuGetMemory(vidx * sizeof(gu2d_v_t));
    memcpy(p, vpool, vidx * sizeof(gu2d_v_t));
    sceGuDrawArray(GU_SPRITES, GU_COLOR_8888 | GU_VERTEX_16BIT | GU_TRANSFORM_2D,
                   vidx, NULL, p);
    vidx = 0;
}

/* One solid quad = two sprite vertices (upper-left, lower-right). */
static void vrect(int x, int y, int w, int h, u32 argb) {
    if (vidx + 2 > VPOOL_N) flush_pool();   /* mid-frame overflow guard */
    u32 c = gu_rgb(argb);
    vpool[vidx++] = (gu2d_v_t){ c, (s16)x, (s16)y, 0, 0 };
    vpool[vidx++] = (gu2d_v_t){ c, (s16)(x + w), (s16)(y + h), 0, 0 };
}

/* Software fill of the QA canvas (same 512-px stride as the GE buffers, so a
 * 512x272 read back with a (0,0,480,272) crop decodes identically). */
static void soft_fill(int x, int y, int w, int h, u32 argb) {
    u32 c = gu_rgb(argb);
    if (!shot_buf) return;
    if (x < 0) { w += x; x = 0; }
    if (y < 0) { h += y; y = 0; }
    if (x + w > SCR_W) w = SCR_W - x;
    if (y + h > SCR_H) h = SCR_H - y;
    if (w <= 0 || h <= 0) return;
    for (int r = y; r < y + h; r++) {
        u32 *p = &shot_buf[r * BUF_W + x];
        for (int i = 0; i < w; i++) p[i] = c;
    }
}

static u32 lerp32(u32 a, u32 b, int num, int den) {  /* per-channel, alpha ignored */
    u32 r = 0;
    for (int sh = 0; sh < 24; sh += 8) {
        int av = (int)((a >> sh) & 0xff), bv = (int)((b >> sh) & 0xff);
        r |= (u32)(av + (bv - av) * num / den) << sh;
    }
    return r;
}

void gu2d_init(void) {
    list_buf = memalign(16, 0x100000);
    memset(list_buf, 0, 0x100000);
    shot_buf = memalign(16, (size_t)BUF_W * SCR_H * 4);
    if (shot_buf) memset(shot_buf, 0, (size_t)BUF_W * SCR_H * 4);
    sceGuInit();
    sceGuStart(GU_DIRECT, list_buf);
    sceGuDrawBuffer(GU_PSM_8888, (void *)0, BUF_W);
    sceGuDispBuffer(SCR_W, SCR_H, (void *)0x88000, BUF_W);
    sceGuOffset(2048 - SCR_W / 2, 2048 - SCR_H / 2);
    sceGuViewport(2048, 2048, SCR_W, SCR_H);
    sceGuScissor(0, 0, SCR_W, SCR_H);
    sceGuEnable(GU_SCISSOR_TEST);
    sceGuDisable(GU_DEPTH_TEST);
    sceGuDisable(GU_CULL_FACE);
    sceGuDisable(GU_CLIP_PLANES);
    sceGuShadeModel(GU_FLAT);
    sceGuDisable(GU_LIGHTING);
    sceGuDisable(GU_TEXTURE_2D);
    sceGuDisable(GU_FOG);
    sceGuDisable(GU_BLEND);
    sceGuDisable(GU_ALPHA_TEST);
    sceGuFinish();
    sceGuSync(GU_SYNC_FINISH, GU_SYNC_WHAT_DONE);
    sceDisplayWaitVblankStart();
    sceGuDisplay(GU_TRUE);
    vidx = 0;
    started = 0;
}

void gu2d_begin(void) {
    sceGuStart(GU_DIRECT, list_buf);
    vidx = 0;
    started = 1;
}

void gu2d_clear(u32 c) {
    if (soft) { soft_fill(0, 0, SCR_W, SCR_H, c); return; }
    sceGuClearColor(gu_rgb(c));
    sceGuClear(GU_COLOR_BUFFER_BIT);
}

void gu2d_rect(int x, int y, int w, int h, u32 c) {
    if (w <= 0 || h <= 0) return;
    if (soft) { soft_fill(x, y, w, h, c); return; }
    vrect(x, y, w, h, c);
}

void gu2d_grad_v(int x, int y, int w, int h, u32 top, u32 bot) {
    for (int i = 0; i < h; i++) {
        u32 c = (h > 1) ? lerp32(top, bot, i, h - 1) : top;
        gu2d_rect(x, y + i, w, 1, c);   /* keeps the QA software canvas in sync */
    }
}

/* Fullscreen effect: one cached RGBA texture, with a matching CPU replay for QA.
 * These vertices contain texcoords then position: five packed 16-bit values. */
void gu2d_canvas_rgba(const u32 *rgba, int tw, int th, int w, int h) {
    if (soft) {
        if (!shot_buf) return;
        for (int y = 0; y < SCR_H; ++y) {
            const u32 *row = rgba + (y * h / SCR_H) * tw;
            u32 *out = shot_buf + y * BUF_W;
            for (int x = 0; x < SCR_W; ++x) out[x] = row[x * w / SCR_W] | 0xFF000000u;
        }
        return;
    }
    flush_pool();
    typedef struct { s16 u, v, x, y, z; } canvas_vertex;
    canvas_vertex *q = sceGuGetMemory(2 * sizeof(*q));
    q[0] = (canvas_vertex){0, 0, 0, 0, 0};
    q[1] = (canvas_vertex){w, h, SCR_W, SCR_H, 0};
    sceKernelDcacheWritebackRange(rgba, (unsigned)(tw * h) * sizeof(*rgba));
    sceGuTexMode(GU_PSM_8888, 0, 0, GU_FALSE);
    sceGuTexImage(0, tw, th, tw, rgba);
    sceGuTexWrap(GU_CLAMP, GU_CLAMP);
    sceGuTexFilter(GU_LINEAR, GU_LINEAR);
    sceGuTexFunc(GU_TFX_REPLACE, GU_TCC_RGB);
    sceGuTexFlush();
    sceGuEnable(GU_TEXTURE_2D);
    sceGuDrawArray(GU_SPRITES, GU_TEXTURE_16BIT | GU_VERTEX_16BIT | GU_TRANSFORM_2D, 2, NULL, q);
    sceGuDisable(GU_TEXTURE_2D);
}

void gu2d_end(void) {
    flush_pool();
    started = 0;
    sceGuFinish();
    sceGuSync(GU_SYNC_FINISH, GU_SYNC_WHAT_DONE);
    sceDisplayWaitVblankStart();
    sceGuSwapBuffers();
    vidx = 0;
}

/* ------------------------------------------------------------ QA frame grab */

u32 gu2d_shot_addr(void) { return (u32)(uintptr_t)shot_buf; }

/* Switch gu2d_rect()/gu2d_clear() to rasterise into the RAM canvas. Callers
 * replay the frame (clear + whole UI) between begin and end; the FNV-32 lets QA
 * prove two captures really differ. */
void gu2d_capture_begin(void) {
    soft = 1;
    if (shot_buf) memset(shot_buf, 0, (size_t)BUF_W * SCR_H * 4);
}

int gu2d_capture_end(u32 *hash) {
    const int words = BUF_W * SCR_H;
    const int bytes = words * 4;
    u32 h = 2166136261u;

    soft = 0;
    if (!shot_buf) return 0;
    for (int i = 0; i < words; i++) h = (h ^ shot_buf[i]) * 16777619u;
    sceKernelDcacheWritebackRange(shot_buf, bytes);
    if (hash) *hash = h;
    return bytes;
}
