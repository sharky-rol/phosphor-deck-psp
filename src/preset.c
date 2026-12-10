/* Phosphor Deck equalizer profiles. Each row has ten relative gains in dB. */
#include "preset.h"

static const struct {
    const char *name;
    signed char bands[EQ_BANDS];
} presets[PRESET_COUNT] = {
    { "CLASSICAL",          { 1, 0, 0, 1, 1, 1, 0, -1, -1, -2 } },
    { "CLUB",               { 3, 4, 1, -1, -2, 0, 2, 2, 0, -1 } },
    { "DANCE",              { 5, 3, 1, -1, -2, -1, 1, 3, 4, 3 } },
    { "FLAT",               { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 } },
    { "HEADPHONES",         { 1, 0, -1, -1, 0, 2, 1, -1, -2, -2 } },
    { "LARGE HALL",         { 4, 3, 2, 0, -1, -2, -2, -1, 0, 1 } },
    { "PARTY",              { 4, 3, 1, -1, 0, 1, 2, 3, 3, 2 } },
    { "POP",                { -1, 0, 1, 2, 3, 2, 1, 0, 0, -1 } },
    { "REGGAE",             { 5, 4, 0, -2, -1, 0, 2, 1, 0, -1 } },
    { "ROCK",               { 4, 2, 0, -2, -1, 1, 3, 4, 3, 2 } },
    { "SOFT",               { 2, 1, 0, 0, 0, -1, -2, -3, -4, -5 } },
    { "SKA",                { 0, -1, -2, -1, 1, 3, 4, 3, 2, 1 } },
    { "FULL BASS",          { 8, 7, 5, 3, 0, -1, -2, -3, -3, -4 } },
    { "SOFT ROCK",          { 2, 2, 0, -1, -1, 0, 2, 3, 2, 1 } },
    { "FULL TREBLE",        { -4, -3, -2, -1, 0, 3, 5, 7, 8, 7 } },
    { "FULL BASS & TREBLE", { 6, 5, 2, -1, -2, 0, 2, 4, 5, 4 } },
    { "LIVE",               { -1, 0, 1, 2, 3, 3, 1, 0, -1, -2 } },
    { "TECHNO",             { 6, 4, 1, -2, -3, -1, 1, 3, 5, 4 } },
};

const char *preset_display_name(int index) {
    if (index < 0 || index >= PRESET_COUNT) return "CUSTOM";
    return presets[index].name;
}

int preset_db100(int index, int slot) {
    if (index < 0 || index >= PRESET_COUNT || slot <= 0 || slot > EQ_BANDS) return 0;
    return presets[index].bands[slot - 1] * 100;
}
