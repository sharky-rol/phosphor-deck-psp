#ifndef PHOSPHOR_BROWSER_H
#define PHOSPHOR_BROWSER_H

#include <stdint.h>

void browser_init(void);
void browser_open(void);
int browser_active(void);
void browser_input(int step, uint32_t pressed);
void browser_draw(void);

#endif
