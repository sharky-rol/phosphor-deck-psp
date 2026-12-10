/* probe.c — QA probe block at 0x09E00400 (see probe.h + plan Probe Map). */
#include <psputils.h>   /* sceKernelDcacheWritebackRange */
#include "probe.h"
#include "winamp.h"

void probe_init(void) {
    for (int i = 0; i < P_WORDS; i++) PROBE_BASE[i] = 0xDEADBEEFu;
    PROBE_BASE[P_MAGIC] = 0x57514150u;   /* 'WQAP' */
    PROBE_BASE[P_BUILDID] = APP_BUILD_ID;
    probe_flush();
}
void probe_set(int word, u32 v) { PROBE_BASE[word] = v; }
void probe_flush(void) {
    sceKernelDcacheWritebackRange((void *)PROBE_BASE, P_WORDS * sizeof(u32));
}
