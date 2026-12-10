/* PSP-native MilkDrop-style feedback. Fixed-point, two small RGBA buffers,
 * no rendering or allocation on the audio thread, no desktop shaders. */
#include <pspkernel.h>
#include <string.h>
#include "audio.h"
#include "font.h"
#include "gu2d.h"
#include "probe.h"
#include "visual.h"
#include "viz.h"
#include "ui.h"

#define W 160
#define H 90
#define TEX_W 256
#define TEX_H 128
#define PERIOD_US 33333u
#define CRUISE_US 20000000u
#define BLEND_US 744000u
#define BLEND_LEVELS 32u
#define TITLE_FRAMES 82u
#define BACKGROUND 0xFF080509u

static u32 images[2][TEX_H][TEX_W] __attribute__((aligned(64)));
/* Only touched on the main thread. During a crossfade, keep the outgoing
 * frame intact; the incoming preset continues to render, not just dissolve. */
static u32 outgoing[H][W];
static u32 mixed[TEX_H][TEX_W] __attribute__((aligned(64)));
static unsigned front, phase, frames, last_tick, help_until, render_max;
static unsigned cruise_time, blend_started, show_title_until, last_start;
static int active, preset, cruise = 1, blending;
static char title[112];
static const char *const names[] = {"VORTEX", "MIRROR WAVE", "KALEIDOSCOPE"};
static const s16 sin_table[256] = {
    0, 6, 13, 19, 25, 31, 38, 44, 50, 56, 62, 68, 74, 80, 86, 92,
    98, 104, 109, 115, 121, 126, 132, 137, 142, 147, 152, 157, 162, 167, 172, 177,
    181, 185, 190, 194, 198, 202, 206, 209, 213, 216, 220, 223, 226, 229, 231, 234,
    237, 239, 241, 243, 245, 247, 248, 250, 251, 252, 253, 254, 255, 255, 256, 256,
    256, 256, 256, 255, 255, 254, 253, 252, 251, 250, 248, 247, 245, 243, 241, 239,
    237, 234, 231, 229, 226, 223, 220, 216, 213, 209, 206, 202, 198, 194, 190, 185,
    181, 177, 172, 167, 162, 157, 152, 147, 142, 137, 132, 126, 121, 115, 109, 104,
    98, 92, 86, 80, 74, 68, 62, 56, 50, 44, 38, 31, 25, 19, 13, 6,
    0, -6, -13, -19, -25, -31, -38, -44, -50, -56, -62, -68, -74, -80, -86, -92,
    -98, -104, -109, -115, -121, -126, -132, -137, -142, -147, -152, -157, -162, -167, -172, -177,
    -181, -185, -190, -194, -198, -202, -206, -209, -213, -216, -220, -223, -226, -229, -231, -234,
    -237, -239, -241, -243, -245, -247, -248, -250, -251, -252, -253, -254, -255, -255, -256, -256,
    -256, -256, -256, -255, -255, -254, -253, -252, -251, -250, -248, -247, -245, -243, -241, -239,
    -237, -234, -231, -229, -226, -223, -220, -216, -213, -209, -206, -202, -198, -194, -190, -185,
    -181, -177, -172, -167, -162, -157, -152, -147, -142, -137, -132, -126, -121, -115, -109, -104,
    -98, -92, -86, -80, -74, -68, -62, -56, -50, -44, -38, -31, -25, -19, -13, -6
};

static int sn(unsigned phase) { return sin_table[phase & 255u]; }
static int cs(unsigned phase) { return sn(phase + 64u); }
static int min_i(int a, int b) { return a < b ? a : b; }
static int abs_i(int a) { return a < 0 ? -a : a; }

/* Packed RGB decay clears every channel independently. Use a dark background
 * only on display; the feedback pixels themselves decay to black. */
static void feedback(u32 dst[TEX_H][TEX_W], const u32 old[TEX_H][TEX_W], int bass, int treble) {
    int turn = preset == 1 ? 0 : preset == 2 ? -7 : 6 + bass / 4;
    int zoom = preset == 1 ? 250 : 246 - bass / 4;
    int ca = cs(turn) * zoom / 256, sa = sn(turn) * zoom / 256;
    int wy = preset == 1 ? 4 : 2;
    int folded = preset == 2;
    int rows = folded ? H / 2 : H, cols = folded ? W / 2 : W;
    for (int y = 0; y < rows; ++y) {
        int dy = y - H / 2;
        int sway = sn(phase + y * (folded ? 11 : 6)) * (1 + treble / 15);
        int u = (W / 2 << 8) - (W / 2) * ca + dy * sa + sway;
        int v = (H / 2 << 8) - (W / 2) * sa + dy * ca + cs(phase * 2 + y * 4) * wy;
        for (int x = 0; x < cols; ++x, u += ca, v += sa) {
            int sx = u >> 8, sy = v >> 8;
            u32 rgb = 0;
            if ((unsigned)sx < W && (unsigned)sy < H) rgb = old[sy][sx];
            u32 trail = rgb - ((rgb & 0x00F8F8F8u) >> 3);
            dst[y][x] = trail;
            if (folded) {
                dst[y][W - 1 - x] = trail;
                dst[H - 1 - y][x] = trail;
                dst[H - 1 - y][W - 1 - x] = trail;
            }
        }
    }
}

static u32 tint(unsigned t, int light) {
    unsigned r = 30 + (sn(t + 6) + 256) * light / 512;
    unsigned g = 23 + (sn(t + 87) + 256) * light / 512;
    unsigned b = 52 + (sn(t + 171) + 256) * light / 512;
    return r | (g << 8) | (b << 16);
}

static void ink(u32 dst[TEX_H][TEX_W], int x, int y, u32 rgb) {
    if ((unsigned)x >= W || (unsigned)y >= H) return;
    u32 p = dst[y][x], v = 0;
    for (int i = 0; i < 24; i += 8) {
        unsigned a = ((p >> i) & 255) + ((rgb >> i) & 255);
        v |= (a < 255 ? a : 255) << i;
    }
    dst[y][x] = v;
}

static void line(u32 dst[TEX_H][TEX_W], int x, int y, int ex, int ey, u32 rgb) {
    int dx = abs_i(ex - x), sx = x < ex ? 1 : -1;
    int dy = -abs_i(ey - y), sy = y < ey ? 1 : -1, err = dx + dy;
    u32 glow = (rgb & 0x00FCFCFCu) >> 2;
    for (;;) {
        ink(dst, x, y, rgb);
        /* Offset the glow along the minor axis; two neighbours are enough. */
        if (dx >= -dy) { ink(dst, x, y - 1, glow); ink(dst, x, y + 1, glow); }
        else           { ink(dst, x - 1, y, glow); ink(dst, x + 1, y, glow); }
        if (x == ex && y == ey) break;
        int e = err * 2;
        if (e >= dy) { err += dy; x += sx; }
        if (e <= dx) { err += dx; y += sy; }
    }
}

static void draw_waves(u32 dst[TEX_H][TEX_W], int bass, int mid, int high) {
    for (int wave = 0; wave < (preset == 1 ? 2 : preset == 2 ? 6 : 3); ++wave) {
        int px = 0, py = 0;
        for (int i = 0; i <= 76; ++i) {
            int sample = viz_wave_sample(i * (VIZ_FFT_N - 1) / 76);
            int kick = sample * (11 + bass / 2) / 15000;
            int x, y;
            if (preset == 1) {
                x = 5 + i * (W - 11) / 76;
                y = H / 2 + (wave ? -1 : 1) * (8 + kick + sn(i * 5 + phase * 2) * (4 + mid / 3) / 256);
            } else if (preset == 2) {
                int a = (int)phase + wave * 256 / 6 + sn(i * 3 + phase) / 10;
                int radius = 4 + i * 36 / 76 + kick / 2;
                x = W / 2 + cs(a) * radius / 256;
                y = H / 2 + sn(a) * radius / 256;
            } else {
                int a = i * 256 / 29 + (int)phase * 2 + wave * 85;
                int radius = 4 + i * 33 / 76 + kick / 2;
                x = W / 2 + cs(a) * radius / 192;
                y = H / 2 + sn(a) * radius / 270;
            }
            if (i) line(dst, px, py, x, y, tint(phase * 2 + i * 2 + wave * 32 + preset * 58, 81 + min_i(74, high * 3 + mid)));
            px = x; py = y;
        }
    }
}

static void reset_feedback(void) {
    memset(images, 0, sizeof images);
    front = 0;
    last_tick = sceKernelGetSystemTimeLow() - PERIOD_US;
    help_until = frames + 66u;
}

static void track_title(void) {
    const track_t *t = audio_track(audio_current());
    show_title_until = frames;
    if (t) {
        ui_display_ascii(t->title, title, sizeof title);
        show_title_until = frames + TITLE_FRAMES;
        probe_set(P_VIS_TITLE, TITLE_FRAMES);
    }
}

int visual_active(void) { return active; }
int visual_preset(void) { return preset; }
int visual_cruise(void) { return cruise; }

void visual_restore(int p, int c) {
    preset = (unsigned)p < 3u ? p : 0;
    cruise = c != 0;
    probe_set(P_VIS_MODE, 0);
    probe_set(P_VIS_STEPS, 0);
    probe_set(P_VIS_ENERGY, 0);
    probe_set(P_VIS_RENDER_US, 0);
    probe_set(P_VIS_BLEND, 0);
    probe_set(P_VIS_TITLE, 0);
    probe_set(P_VIS_PRESET, preset);
    probe_set(P_VIS_CRUISE, cruise);
}

void visual_cruise_toggle(void) {
    cruise = !cruise;
    cruise_time = 0;
    help_until = frames + 66u;
    probe_set(P_VIS_CRUISE, cruise);
}

void visual_toggle(void) {
    active = !active;
    cruise_time = 0;
    blending = 0;
    probe_set(P_VIS_MODE, active);
    probe_set(P_VIS_BLEND, 0);
    if (active) {
        reset_feedback();
        last_start = audio_play_serial();
        track_title();
    } else {
        probe_set(P_VIS_ENERGY, 0);
        probe_set(P_VIS_TITLE, 0);
    }
}

static void start_preset(int dir, unsigned now, int manual) {
    const u32 (*shown)[TEX_W] = blending ? mixed : images[front];
    for (int y = 0; y < H; ++y) memcpy(outgoing[y], shown[y], sizeof outgoing[y]);
    for (int y = 0; y < H; ++y) memcpy(mixed[y], outgoing[y], sizeof outgoing[y]);
    preset = (preset + dir + 3) % 3;
    memset(images, 0, sizeof images);
    front = 0;
    cruise_time = 0;
    blend_started = now;
    blending = 1;
    if (manual) help_until = frames + 66u;
    probe_set(P_VIS_PRESET, preset);
    probe_set(P_VIS_BLEND, BLEND_LEVELS);
}

void visual_preset_step(int dir) { start_preset(dir, sceKernelGetSystemTimeLow(), 1); }

static void crossfade(unsigned now) {
    if (!blending) return;
    unsigned t = (now - blend_started) / (BLEND_US / BLEND_LEVELS);
    if (t >= BLEND_LEVELS) {
        blending = 0;
        probe_set(P_VIS_BLEND, 0);
        return;
    }
    unsigned inv = BLEND_LEVELS - t;
    for (int y = 0; y < H; ++y) {
        for (int x = 0; x < W; ++x) {
            u32 a = outgoing[y][x], b = images[front][y][x];
            u32 rb = (((a & 0x00FF00FFu) * inv + (b & 0x00FF00FFu) * t) >> 5) & 0x00FF00FFu;
            u32 g  = (((a & 0x0000FF00u) * inv + (b & 0x0000FF00u) * t) >> 5) & 0x0000FF00u;
            mixed[y][x] = rb | g;
        }
    }
    probe_set(P_VIS_BLEND, inv);
}

static int strongest(int lo, int hi) {
    int best = 0;
    for (int i = lo; i < hi; ++i) {
        int v = viz_bar_height(i);
        if (v > best) best = v;
    }
    return best;
}

void visual_tick(void) {
    if (!active) return;
    unsigned now = sceKernelGetSystemTimeLow();
    unsigned dt = now - last_tick;
    if (dt < PERIOD_US) return;
    /* At most one visual step: no attempt to catch up if a frame was late. */
    last_tick = now;
    int playing = audio_state() == 1;
    unsigned serial = audio_play_serial();
    if (serial != last_start) {
        last_start = serial;
        track_title();
    }
    if (cruise && playing) {
        cruise_time += dt > 100000u ? 100000u : dt;
        if (cruise_time >= CRUISE_US) start_preset(1, now, 0);
    }
    int bass = playing ? strongest(0, 14) : 0;
    int mid = playing ? strongest(14, 29) : 0;
    int high = playing ? strongest(29, VIZ_BARS) : 0;
    phase += 2 + bass / 5;
    unsigned next = front ^ 1u;
    feedback(images[next], images[front], bass, high);
    if (bass + mid + high) draw_waves(images[next], bass, mid, high);
    front = next;
    crossfade(now);
    probe_set(P_VIS_STEPS, ++frames);
    probe_set(P_VIS_TITLE, frames < show_title_until ? show_title_until - frames : 0);
    probe_set(P_VIS_ENERGY, bass + mid + high);
    unsigned elapsed_us = sceKernelGetSystemTimeLow() - now;
    if (elapsed_us > render_max) {
        render_max = elapsed_us;
        probe_set(P_VIS_RENDER_US, render_max);
    }
}

void visual_draw(void) {
    gu2d_canvas_rgba(blending ? &mixed[0][0] : &images[front][0][0], TEX_W, TEX_H, W, H);
    if (frames < show_title_until) {
        gu2d_rect(0, 0, SCR_W, 23, BACKGROUND);
        font_draw(9, 8, "NOW PLAYING", FACE_6X8, 0xFFA398C3u);
        font_draw_clip(98, 8, title, FACE_6X8, 0xFFE1D9FFu, 98, SCR_W - 7);
    }
    if (frames < help_until || audio_state() != 1) {
        gu2d_rect(0, 247, SCR_W, 25, BACKGROUND);
        font_draw(9, 255, names[preset], FACE_6X8, 0xFFCFC5EEu);
        const char *hint = cruise ? "UP CRUISE ON   D-PAD PRESET   L+R EXIT" : "UP CRUISE OFF   D-PAD PRESET   L+R EXIT";
        if (audio_state() != 1) hint = "CIRCLE PLAY   UP CRUISE   L+R EXIT";
        font_draw(SCR_W - font_width(hint, FACE_6X8) - 9, 255, hint, FACE_6X8, 0xFFA398C3u);
    }
}
