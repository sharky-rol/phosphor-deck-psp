/* src/minimp3.c — the ONE translation unit that instantiates minimp3.
 *
 * vendor/minimp3.h is a single-header library: the declarations are always
 * visible, the implementation is gated on MINIMP3_IMPLEMENTATION (header line
 * 43). Upstream's documented usage is to define that macro in exactly one .c
 * file and include the header once there — exactly what this file does. Every
 * other TU includes "minimp3.h" for the prototypes only.
 */
#define MINIMP3_IMPLEMENTATION
#include "minimp3.h"
