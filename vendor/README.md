# vendor/ — third-party sources

## minimp3

- Upstream: https://github.com/lieff/minimp3
- Commit: `6f07938df2190ea8b16962af5fae8bdea3a2d5f3` (master as of 2026-12-09)
- Files: `minimp3.h`, `LICENSE-minimp3.txt` (verbatim upstream copies)
- License: CC0-1.0 (public domain dedication — see `LICENSE-minimp3.txt` and the
  header comment inside `minimp3.h`)
- sha256:
  - `minimp3.h` = `eb4b44812cfe77a358aa1820462cc877473a8d97206009ebecd18b60a123875a`
  - `LICENSE-minimp3.txt` = `6a1ee543e5282cd9061881edf462e6fdab181f328da71fc2c9a6950a80e94d01`
  (re-downloaded and byte-compared on 2026-12-09 — the pins are stable)

Included via `src/minimp3.c`, the single translation unit:

```c
#define MINIMP3_IMPLEMENTATION
#include "minimp3.h"
```

`minimp3.h` is a single-header library: the declarations are unconditional, but
the implementation is gated on `MINIMP3_IMPLEMENTATION` (see line 43 of the
header). Defining it in exactly one `.c` file is the upstream-documented usage —
including `minimp3.h` from any other source file only sees the prototypes.
