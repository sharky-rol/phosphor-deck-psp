# Third-party notices

- **minimp3** (MP3 decoder): CC0-1.0, [license](vendor/LICENSE-minimp3.txt) and [upstream pin](vendor/README.md).
- **Spleen** (bitmap type): BSD-2-Clause, [license](vendor/spleen/LICENSE). The bundled BDF sources are from [fcambus/spleen](https://github.com/fcambus/spleen) at `64aa9c9e106206d4b37d132d1dc6ee4336bf917e`. `tools/gen_fonts.py` adapts its 5x8 and 8x16 ASCII glyphs to the app's fixed cells.
- The downloadable EBOOT links **PSPSDK**, **newlib**, and **GCC runtime** code. It also statically links **pthread-embedded** (LGPL, see [license](licenses/pthread-embedded-LGPL.txt) and [copyright notices](licenses/pthread-embedded-notices.txt) and [MIT port notice](licenses/pthread-embedded-MIT.txt)). The exact LGPL library source and relinkable application objects are provided with the GitHub release. See `RELINKING.txt` in the release archive for instructions.
- Toolchain notices and exact PSPDEV component revisions are in [licenses/](licenses/). The EBOOT is packaged using **PrxEncrypter**; its notice is included there as well.

The 0BSD license applies to the project's own work, not to third-party material.
