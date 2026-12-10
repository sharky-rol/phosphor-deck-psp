/* id3.c — ID3v2.3 / ID3v2.4 / ID3v1 reader, UTF-8 normalising.
 *
 * The QA library is written by ffmpeg, which (checked by hexdump, ffmpeg 9.0)
 * emits ID3v2.4: "ID3" 04 00 flags, synchsafe tag size, frames whose sizes are
 * synchsafe too, encoding byte 03 (UTF-8). Real-world PSP music is mostly
 * ID3v2.3 (plain 32-bit frame sizes) and commonly has an ID3v1 block appended,
 * so all three paths live here and the frame walker picks the size flavour by
 * the tag version byte.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "id3.h"

#define TAG_MAX (256u * 1024u)   /* refuse absurd tags (protects the 32 MiB heap) */

/* ------------------------------------------------------------- byte helpers */

static uint32_t be32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

/* ID3v2.4 synchsafe integer: 28 significant bits, top bit of every byte zero. */
static uint32_t synchsafe(const uint8_t *p) {
    return ((uint32_t)(p[0] & 0x7f) << 21) | ((uint32_t)(p[1] & 0x7f) << 14) |
           ((uint32_t)(p[2] & 0x7f) << 7) | (uint32_t)(p[3] & 0x7f);
}

/* ------------------------------------------------------------ UTF-8 emitter */

typedef struct {
    char *buf;
    int   cap;
    int   n;
} out_t;

static void out_init(out_t *o, char *buf, int cap) {
    o->buf = buf;
    o->cap = cap;
    o->n = 0;
    if (cap > 0) buf[0] = 0;
}

static void out_byte(out_t *o, unsigned char c) {
    if (o->n + 1 < o->cap) {
        o->buf[o->n++] = (char)c;
        o->buf[o->n] = 0;
    }
}

/* Append one code point as UTF-8; a character that would not fit is dropped
 * whole so the buffer never ends on a partial sequence. */
static void out_u8(out_t *o, unsigned cp) {
    unsigned char t[4];
    int k;
    if (cp < 0x80) {
        t[0] = (unsigned char)cp;
        k = 1;
    } else if (cp < 0x800) {
        t[0] = (unsigned char)(0xC0 | (cp >> 6));
        t[1] = (unsigned char)(0x80 | (cp & 0x3F));
        k = 2;
    } else if (cp < 0x10000) {
        t[0] = (unsigned char)(0xE0 | (cp >> 12));
        t[1] = (unsigned char)(0x80 | ((cp >> 6) & 0x3F));
        t[2] = (unsigned char)(0x80 | (cp & 0x3F));
        k = 3;
    } else if (cp <= 0x10FFFF) {
        t[0] = (unsigned char)(0xF0 | (cp >> 18));
        t[1] = (unsigned char)(0x80 | ((cp >> 12) & 0x3F));
        t[2] = (unsigned char)(0x80 | ((cp >> 6) & 0x3F));
        t[3] = (unsigned char)(0x80 | (cp & 0x3F));
        k = 4;
    } else {
        return;
    }
    if (o->n + k >= o->cap) return;
    memcpy(o->buf + o->n, t, (size_t)k);
    o->n += k;
    o->buf[o->n] = 0;
}

static void trim_tail(char *s) {
    int n = (int)strlen(s);
    while (n > 0 && (s[n - 1] == ' ' || s[n - 1] == '\0')) s[--n] = 0;
}

/* ------------------------------------------------------------ text decoding */

static void decode_utf16(const uint8_t *d, int n, int le, char *dst, int cap) {
    out_t o;
    int i = 0;
    out_init(&o, dst, cap);
    while (i + 1 < n) {
        unsigned u = le ? ((unsigned)d[i] | ((unsigned)d[i + 1] << 8))
                        : (((unsigned)d[i] << 8) | (unsigned)d[i + 1]);
        i += 2;
        if (u == 0) break;                       /* NUL terminator */
        if (u >= 0xD800 && u <= 0xDBFF && i + 1 < n) {   /* surrogate pair */
            unsigned lo = le ? ((unsigned)d[i] | ((unsigned)d[i + 1] << 8))
                             : (((unsigned)d[i] << 8) | (unsigned)d[i + 1]);
            if (lo >= 0xDC00 && lo <= 0xDFFF) {
                u = 0x10000u + ((u - 0xD800u) << 10) + (lo - 0xDC00u);
                i += 2;
            }
        }
        out_u8(&o, u);
    }
}

static void decode_text(int enc, const uint8_t *d, int n, char *dst, int cap) {
    out_t o;
    if (cap <= 0) return;
    dst[0] = 0;
    if (n <= 0) return;
    switch (enc) {
    case 0: {                                   /* ISO-8859-1 */
        int i;
        out_init(&o, dst, cap);
        for (i = 0; i < n && d[i] != 0; i++) out_u8(&o, d[i]);
        break;
    }
    case 1: {                                   /* UTF-16, BOM decides endianness */
        int le = 1, off = 0;
        if (n >= 2 && d[0] == 0xFF && d[1] == 0xFE)      { le = 1; off = 2; }
        else if (n >= 2 && d[0] == 0xFE && d[1] == 0xFF) { le = 0; off = 2; }
        decode_utf16(d + off, n - off, le, dst, cap);
        break;
    }
    case 2:                                     /* UTF-16BE without BOM */
        decode_utf16(d, n, 0, dst, cap);
        break;
    case 3: {                                   /* UTF-8 (already) */
        int i;
        out_init(&o, dst, cap);
        for (i = 0; i < n && d[i] != 0; i++) out_byte(&o, d[i]);
        break;
    }
    default:                                    /* UTF-16BE legacy alias / unknown */
        break;
    }
    trim_tail(dst);
}

/* -------------------------------------------------------------- ID3v2 walk */

static int frame_id_ok(const uint8_t *p) {
    int i;
    for (i = 0; i < 4; i++) {
        if (!((p[i] >= 'A' && p[i] <= 'Z') || (p[i] >= '0' && p[i] <= '9'))) return 0;
    }
    return 1;
}

static void parse_v2(int ver, int tflags, const uint8_t *b, uint32_t size,
                     id3_info_t *out) {
    uint32_t pos = 0;

    if (tflags & 0x40) {                        /* extended header */
        uint32_t esz;
        if (size < 4) return;
        esz = (ver == 4) ? synchsafe(b) : be32(b);
        pos = (ver == 4) ? esz : esz + 4;       /* v2.3 size excludes itself */
    }

    while (pos + 10 <= size) {
        const uint8_t *fr = b + pos;
        uint32_t fsz, off = 0;
        unsigned fflags;
        const uint8_t *data;
        uint32_t avail;

        if (fr[0] == 0) break;                  /* padding */
        if (!frame_id_ok(fr)) break;
        fsz = (ver == 4) ? synchsafe(fr + 4) : be32(fr + 4);
        fflags = ((unsigned)fr[8] << 8) | fr[9];
        if (pos + 10 + fsz > size) break;       /* truncated frame */
        data = fr + 10;
        avail = fsz;

        if (ver == 4) {
            if (fflags & 0x000C) break;         /* compressed / encrypted: skip rest */
            if (fflags & 0x0001) off += 4;      /* data length indicator */
            if (fflags & 0x0040) off += 1;      /* grouping identity */
        } else {
            if (fflags & 0x00E0) break;         /* v2.3 compressed/encrypted/grouped */
        }

        if (off < avail) {
            int enc = data[off];
            const uint8_t *txt = data + off + 1;
            int len = (int)(avail - off - 1);
            if (!memcmp(fr, "TIT2", 4)) {
                decode_text(enc, txt, len, out->title, (int)sizeof out->title);
            } else if (!memcmp(fr, "TPE1", 4)) {
                decode_text(enc, txt, len, out->artist, (int)sizeof out->artist);
            } else if (!memcmp(fr, "TALB", 4)) {
                decode_text(enc, txt, len, out->album, (int)sizeof out->album);
            }
        }
        pos += 10 + fsz;
    }
}

/* ------------------------------------------------------------- ID3v1 block */

static void copy_v1_field(const uint8_t *p, int n, char *dst, int cap) {
    out_t o;
    int i;
    out_init(&o, dst, cap);
    for (i = 0; i < n && p[i] != 0; i++) out_u8(&o, p[i]);   /* ISO-8859-1 */
    trim_tail(dst);
}

/* ------------------------------------------------------------------- API */

uint32_t id3_v2_size(const char *path) {
    FILE *f = fopen(path, "rb");
    uint8_t h[10];
    uint32_t r = 0;
    if (!f) return 0;
    if (fread(h, 1, 10, f) == 10 && !memcmp(h, "ID3", 3) && h[3] >= 3 && h[3] <= 4) {
        r = 10 + synchsafe(h + 6);
        if (h[3] == 4 && (h[5] & 0x10)) r += 10;   /* footer */
    }
    fclose(f);
    return r;
}

void id3_parse(const char *path, id3_info_t *out) {
    FILE *f;
    memset(out, 0, sizeof *out);
    f = fopen(path, "rb");
    if (!f) return;

    {
        uint8_t h[10];
        if (fread(h, 1, 10, f) == 10 && !memcmp(h, "ID3", 3) &&
            h[3] >= 3 && h[3] <= 4) {
            int ver = h[3], tflags = h[5];
            uint32_t size = synchsafe(h + 6);
            if (size > TAG_MAX) size = TAG_MAX;
            if (size > 0) {
                uint8_t *body = (uint8_t *)malloc(size);
                if (body) {
                    size_t got = fread(body, 1, size, f);
                    if (got >= 10) parse_v2(ver, tflags, body, (uint32_t)got, out);
                    free(body);
                }
            }
        }
    }

    /* ID3v1: only fills fields ID3v2 left empty. */
    if (fseek(f, 0, SEEK_END) == 0) {
        long fsz = ftell(f);
        if (fsz >= 128 && fseek(f, fsz - 128, SEEK_SET) == 0) {
            uint8_t t[128];
            if (fread(t, 1, 128, f) == 128 && !memcmp(t, "TAG", 3)) {
                if (!out->title[0])  copy_v1_field(t + 3, 30, out->title, (int)sizeof out->title);
                if (!out->artist[0]) copy_v1_field(t + 33, 30, out->artist, (int)sizeof out->artist);
                if (!out->album[0])  copy_v1_field(t + 63, 30, out->album, (int)sizeof out->album);
            }
        }
    }
    fclose(f);
    out->ok = (out->title[0] || out->artist[0] || out->album[0]) ? 1 : 0;
}

void id3_display(const id3_info_t *tag, const char *fallback_name,
                 char *buf, int buflen) {
    const char *title = (tag && tag->title[0]) ? tag->title : "";
    const char *artist = (tag && tag->artist[0]) ? tag->artist : "";
    if (buflen <= 0) return;
    if (title[0] && artist[0]) {
        snprintf(buf, (size_t)buflen, "%s \xE2\x80\x93 %s", artist, title);
        return;
    }
    if (title[0]) {
        snprintf(buf, (size_t)buflen, "%s", title);
        return;
    }
    if (artist[0]) {
        snprintf(buf, (size_t)buflen, "%s", artist);
        return;
    }
    /* No tag: file-name stem. */
    {
        const char *s = fallback_name ? fallback_name : "";
        const char *base = s;
        const char *p;
        int n;
        for (p = s; *p; p++) {
            if (*p == '/' || *p == '\\') base = p + 1;
        }
        n = (int)strlen(base);
        for (p = base + n; p > base; p--) {
            if (p[-1] == '.') { n = (int)(p - 1 - base); break; }
        }
        if (n >= buflen) n = buflen - 1;
        memcpy(buf, base, (size_t)n);
        buf[n] = 0;
    }
}
