#ifndef WINAMP_PRESET_H
#define WINAMP_PRESET_H
#include "winamp.h"

#define PRESET_COUNT   18
#define PRESET_FLAT    3
#define PRESET_CUSTOM  PRESET_COUNT

const char *preset_display_name(int index);
/* Gain in dB*100; slot 0 is preamp, slots 1..10 are the EQ bands. */
int preset_db100(int index, int slot);
#endif
