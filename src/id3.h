/* id3.h — ID3 tag reading for the Winamp-PSP playlist scanner.
 *
 * Supported: ID3v2.3 and ID3v2.4 frames TIT2 (title), TPE1 (artist),
 * TALB (album) with text encodings 0 (ISO-8859-1), 1 (UTF-16 + BOM),
 * 2 (UTF-16BE) and 3 (UTF-8) — everything is normalised to UTF-8 — plus the
 * legacy ID3v1 "TAG" block at the end of the file (30-byte space-padded
 * fields).
 *
 * Everything here is plain stdio; the PSP's newlib maps it onto ms0:.
 */
#ifndef ID3_H
#define ID3_H
#include <stdint.h>

typedef struct {
    char title[64];      /* UTF-8, empty when untagged */
    char artist[64];     /* UTF-8 */
    char album[64];      /* UTF-8 (TALB, parsed but not displayed yet) */
    int  ok;             /* 1 if any of title/artist/album was found */
} id3_info_t;

/* Reads the tags of `path` into `out` (always initialised, even on failure).
 * ID3v2 wins over ID3v1; ID3v1 fills whatever ID3v2 left empty. */
void id3_parse(const char *path, id3_info_t *out);

/* Byte length of the leading ID3v2 tag including its 10-byte header (0 when
 * there is none) — the decoder seeks past this to reach the first MP3 frame. */
uint32_t id3_v2_size(const char *path);

/* "Artist \xE2\x80\x93 Title" (UTF-8 en-dash) when both are tagged, the single
 * field when only one is, otherwise the file-name stem of `fallback_name`
 * (directory and extension stripped). Always NUL-terminates. */
void id3_display(const id3_info_t *tag, const char *fallback_name,
                 char *buf, int buflen);

#endif
