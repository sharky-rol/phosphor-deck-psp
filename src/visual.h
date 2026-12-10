#ifndef WINAMP_VISUAL_H
#define WINAMP_VISUAL_H
int visual_active(void);
void visual_toggle(void);          /* main thread only */
void visual_preset_step(int dir);
int visual_preset(void);
int visual_cruise(void);
void visual_restore(int preset, int cruise);
void visual_cruise_toggle(void);
void visual_tick(void);
void visual_draw(void);            /* side-effect free, also used by QA replay */
#endif
