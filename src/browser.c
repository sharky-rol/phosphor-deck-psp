/* Memory Stick browser. Kept off the audio threads; only an explicit add
 * reads MP3 metadata. A directory change never changes the playback queue. */
#include <pspctrl.h>
#include <pspiofilemgr.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include "audio.h"
#include "browser.h"
#include "font.h"
#include "gu2d.h"
#include "probe.h"
#include "winamp.h"

#define ROOT "ms0:/"
#define INITIAL ROOT "MUSIC"
#define ROOT_LEN (sizeof(ROOT) - 1)
#define MAX_ENTRIES 512
#define ROWS 15
#define ROW_H 12
#define LIST_Y 52

typedef struct {
    char name[AUDIO_PATH_MAX];
    int directory;
} entry_t;

static char folder[AUDIO_PATH_MAX];
static entry_t entries[MAX_ENTRIES];
static int active, depth, count, cursor, top;
static const char *status;
static int result;

static void publish(void) {
    probe_set(P_BROWSER_ACTIVE, active);
    probe_set(P_BROWSER_DEPTH, depth);
    probe_set(P_BROWSER_CURSOR, cursor);
    probe_set(P_BROWSER_COUNT, count);
    probe_set(P_BROWSER_RESULT, result);
}

static int cmp_entry(const void *pa, const void *pb) {
    const entry_t *a = pa, *b = pb;
    if (a->directory != b->directory) return b->directory - a->directory;
    int c = strcasecmp(a->name, b->name);
    return c ? c : strcmp(a->name, b->name);
}

static void reveal(void) {
    if (cursor < top) top = cursor;
    if (cursor >= top + ROWS) top = cursor - ROWS + 1;
}

/* Commit the new folder only after opening it, so failed opens leave the
 * previous folder available. Ignore the SDK's '.'/'..' entries. */
static int show_folder(const char *path, int level, const char *selected) {
    SceUID d = sceIoDopen(path);
    if (d < 0) {
        status = "Can't open this folder";
        return 0;
    }
    strcpy(folder, path);
    depth = level;
    count = cursor = top = 0;
    status = 0;
    SceIoDirent e;
    int rc;
    memset(&e, 0, sizeof e);
    while ((rc = sceIoDread(d, &e)) > 0) {
        int dir = FIO_S_ISDIR(e.d_stat.st_mode);
        size_t n = strnlen(e.d_name, sizeof e.d_name);
        if (n && n < sizeof e.d_name && n < sizeof entries[0].name &&
            e.d_name[0] != '.' && (dir || audio_is_mp3(e.d_name))) {
            if (count == MAX_ENTRIES) {
                status = "Large folder: showing the first 512 entries";
                break;
            }
            memcpy(entries[count].name, e.d_name, n + 1);
            entries[count++].directory = dir;
        }
        memset(&e, 0, sizeof e);
    }
    sceIoDclose(d);
    if (rc < 0) status = "Folder could not be fully read";
    qsort(entries, count, sizeof(entries[0]), cmp_entry);
    if (selected) {
        for (int i = 0; i < count; ++i) {
            if (strcmp(entries[i].name, selected) == 0) { cursor = i; break; }
        }
        reveal();
    }
    return 1;
}

void browser_init(void) { publish(); }

void browser_open(void) {
    active = 1;
    result = depth = cursor = top = count = 0;
    strcpy(folder, ROOT);
    if (!show_folder(INITIAL, 1, 0)) show_folder(ROOT, 0, 0);
    publish();
}

int browser_active(void) { return active; }

void browser_input(int step, uint32_t pressed) {
    if (pressed & PSP_CTRL_START) {
        active = 0;
    } else if (pressed & PSP_CTRL_CROSS) {
        if (!depth) active = 0;
        else {
            char parent[AUDIO_PATH_MAX], selected[AUDIO_PATH_MAX];
            strcpy(parent, folder);
            char *slash = strrchr(parent, '/');
            strcpy(selected, slash + 1);
            if (slash == parent + ROOT_LEN - 1) slash[1] = '\0';
            else *slash = '\0';
            show_folder(parent, depth - 1, selected);
        }
    } else if ((pressed & PSP_CTRL_CIRCLE) && count) {
        result = 0;
        char path[AUDIO_PATH_MAX];
        entry_t *entry = &entries[cursor];
        int len = snprintf(path, sizeof path, "%s%s%s", folder, depth ? "/" : "", entry->name);
        if (len < 0 || (size_t)len >= sizeof path) {
            status = "Path too long for the player";
        } else if (entry->directory) {
            show_folder(path, depth + 1, 0);
        } else {
            result = audio_append(path);
            switch (result) {
            case AUDIO_ADD_OK: status = "Added to playlist"; break;
            case AUDIO_ADD_DUPLICATE: status = "Already in playlist"; break;
            case AUDIO_ADD_FULL: status = "Playlist is full"; break;
            default: status = "Can't read this MP3"; break;
            }
        }
    } else if (step && count) {
        cursor -= step;
        if (cursor < 0) cursor = 0;
        if (cursor >= count) cursor = count - 1;
        reveal();
    }
    publish();
}

static void label(int x, int y, const char *text, uint32_t color) {
    font_draw_clip(x, y, text, FACE_6X8, color, x, 431);
}

void browser_draw(void) {
    char summary[32];
    gu2d_rect(34, 8, 412, 257, COL_PANEL_BOT);
    gu2d_rect(34, 8, 412, 1, COL_ACTIVE);
    gu2d_rect(35, 9, 410, 19, COL_TITLEBAR);
    label(44, 15, "BROWSE MEMORY STICK", COL_TITLE_TEXT);
    snprintf(summary, sizeof summary, "%d / %d", count ? cursor + 1 : 0, count);
    label(429 - font_width(summary, FACE_6X8), 15, summary, COL_TITLE_TEXT);
    label(44, 35, folder, COL_TEXT);
    gu2d_rect(42, LIST_Y - 2, 396, ROWS * ROW_H + 4, COL_INSET);
    if (!count) label(48, LIST_Y + 4, "No folders or MP3s", COL_TEXT);
    for (int i = 0; i < ROWS && top + i < count; ++i) {
        const entry_t *entry = &entries[top + i];
        int y = LIST_Y + i * ROW_H;
        int selected = top + i == cursor;
        uint32_t ink = selected ? COL_ACTIVE_INK : COL_TEXT;
        if (selected) gu2d_rect(43, y, 394, ROW_H, COL_ACTIVE);
        label(49, y + 2, entry->directory ? "DIR" : "MP3", ink);
        label(83, y + 2, entry->name, ink);
    }
    if (status) label(44, 235, status, COL_TITLE_TEXT);
    label(44, 251, "O OPEN / ADD     X BACK     START CLOSE", COL_TEXT);
}
