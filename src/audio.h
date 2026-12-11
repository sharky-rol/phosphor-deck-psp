/* audio.h — playlist model, scanner and (Task 5b) the playback engine.
 *
 * The full interface is declared here; Task 5a implements the scan side only
 * (init/scan/count/track/tick). The transport functions are implemented by
 * Task 5b — nothing calls them yet, and src/input.c's act_* hooks stay weak.
 */
#ifndef AUDIO_H
#define AUDIO_H
#include <stdint.h>
#include "id3.h"

#define MAX_TRACKS 256
#define AUDIO_PATH_MAX 256

typedef struct {
    char path[AUDIO_PATH_MAX];
    id3_info_t tag;
    char title[96];          /* display string from id3_display() */
    int duration_est;        /* seconds (CBR estimate; 0 until playback) */
} track_t;

/* Scan ms0:/MUSIC for *.mp3 (case-insensitive), sorted by path. Returns the
 * track count, updates probe [13] (count) and sets ST_SCAN_DONE. */
int  audio_scan(void);
int  audio_is_mp3(const char *name);
enum { AUDIO_ADD_INVALID = 0, AUDIO_ADD_OK, AUDIO_ADD_DUPLICATE, AUDIO_ADD_FULL };
/* Append on the UI thread only. Existing slots are not moved or overwritten. */
int  audio_append(const char *path);
int  audio_count(void);
const track_t *audio_track(int i);

/* --- transport (Task 5b) --- */
int  audio_play(int idx);            /* 0 ok; sets P_TRACK_IDX, ST_PLAYING */
void audio_pause(void);              /* toggles; P_PLAYSTATE 1<->2 */
void audio_stop(void);
void audio_next(void);
void audio_prev(void);
void audio_seek_rel(int seconds);    /* triangle/square */
void audio_seek_to(int seconds);     /* seek-bar focus */
void audio_restore_position(const char *path, int seconds); /* boot only; stays paused */
void audio_restore_modes(int shuffle, int repeat);
int  audio_state(void);              /* 0 stop, 1 play, 2 pause */

/* --- playback modes (Task 9): shuffle + repeat -----------------------------
 * Shuffle ON replaces the sequential order with a Fisher-Yates permutation of
 * every track index (seeded from sceKernelGetSystemTimeLow). 'next'/'prev'
 * walk that permutation; the playlist VIEW keeps list order (Winamp). A manual
 * NEXT past the end reshuffles.
 *
 * Repeat starts at ALL and toggles between ONE and ALL. Manual next/prev
 * ignore repeat mode (REPEAT_ONE does not trap the triggers). */
enum { REPEAT_ONE = 1, REPEAT_ALL = 2 };

void audio_toggle_shuffle(void);     /* flip shuffle; probe [107] */
int  audio_shuffle_on(void);         /* 0/1 */
void audio_cycle_repeat(void);       /* ALL <-> ONE; probe [108] */
int  audio_repeat_mode(void);
int  audio_elapsed(void);
int  audio_total(void);

/* --- live data for the UI (Task 5b) --- */
uint32_t audio_play_serial(void);    /* increments on a track start, not a seek */
int  audio_current(void);            /* index being played/selected, -1 = none */
int  audio_bitrate_kbps(void);       /* last decoded frame's bitrate, 0 = unknown */
int  audio_sample_hz(void);          /* last decoded frame's rate, 0 = unknown */

/* --- lifecycle: init once at boot, tick every frame --- */
void audio_init(void);               /* zeroes the playlist */
void audio_tick(void);               /* main-loop: refresh probe 3/13/58/59 */

#endif
