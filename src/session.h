#ifndef WINAMP_SESSION_H
#define WINAMP_SESSION_H
void session_init(void);            /* restore after the library scan */
void session_tick(void);            /* low-frequency checkpoint, main thread */
void session_save(void);            /* final checkpoint at app-menu Exit */
#endif
