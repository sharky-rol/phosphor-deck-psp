# Phosphor Deck

 [Buy me a coffee](https://buymeacoffee.com/catalinolteanu)

A Winamp-inspired MP3 player for Sony PSP. The classic three-panel layout puts a live spectrum, real 10-band equalizer and scrolling playlist on one screen. Hit **L + R** for a fullscreen, music-driven visualizer.

![Phosphor Deck playing a track with the spectrum, 10-band EQ and playlist visible](docs/screenshots/player.png)

![Kaleidoscope fullscreen visualizer](docs/screenshots/kaleidoscope.png)

## Install on PSP or PPSSPP

1. Download `Phosphor-Deck-v1.0.0.zip` from [Releases](https://github.com/sharky-rol/phosphor-deck-psp/releases).
2. Extract it to the root of your Memory Stick (or your PPSSPP Memory Stick folder). The executable should be at `PSP/GAME/PHOSPHOR/EBOOT.PBP`.
3. Put `.mp3` files directly in the root-level `MUSIC` folder to load them at startup. In builds that include the file browser, add tracks from subfolders or elsewhere via **START → Browse files**. No music is included.
4. On PSP, launch **Phosphor Deck** from **Game → Memory Stick**. In PPSSPP, you can also open the `EBOOT.PBP` directly.

This is user-mode homebrew. The public build was tested in PPSSPP 1.20.4 and targets PSP firmware 6.60; use a PSP setup that can run homebrew.

## Controls

| Control | Action |
| --- | --- |
| **○ / ×** | Play or pause / stop when focused on the main player |
| **L / R** | Previous / next track |
| **□ / △** | Seek back / forward 10 seconds |
| **SELECT** | Switch focus among the player, EQ and playlist |
| **D-pad / ○** | Navigate controls and activate; **↑ / ↓** adjusts a focused EQ band or scrolls the focused playlist |
| **START** | Open the menu; choose **Exit** to save the current position |
| **L + R** | Enter or leave the fullscreen visualizer |
| **← / →** in fullscreen | Switch visualizer presets |
| **↑** in fullscreen | Toggle Cruise, which changes presets during playback |

**Browse files (current source builds):** Open **START → Browse files**. Use **↑ / ↓** to select a folder or MP3, **○** to open or add it, **×** for the parent folder, and **START** to close. Adding a track keeps the current song playing and appends the new track to the current queue. The startup scan still only loads the top level of `MUSIC`.

Use the PSP's hardware volume buttons. The VOL and BAL displays are decorative.

The player supports ID3 tags, shuffle, repeat one/all, EQ presets and session restore. It remembers your settings, track and position and opens paused. For the most reliable bookmark, exit via the in-app menu.

## Build from source

Install [PSPDEV](https://github.com/pspdev/pspdev), including `PrxEncrypter`, and point `PSPDEV` at its installation root. On Windows, run the following in Git Bash or MSYS2 with the Windows PSPDEV tools:

```bash
export PSPDEV=/path/to/pspdev
bash tools/psp/build.sh
```

The output is `build/EBOOT-PHOSPHOR.PBP`. The packaged public build was produced with the Windows PSPDEV toolchain (PSP GCC 15.2.0). If using a different toolchain, make sure all six tools named in `tools/psp/build.sh` are installed.

The glyph tables and icon are checked in. To regenerate them, run `python tools/gen_fonts.py` and `python tools/gen_icon.py` (the icon generator needs Pillow).

### Regression tests

The Windows emulator suite uses Python 3, Pillow, FFmpeg with `libmp3lame`, and a clean, portable PPSSPP 1.20.4 installation. Close other emulator instances before running. The tests stage their own copy and don't write to the source PPSSPP install.

```bash
export PPSSPP_HOME=/path/to/portable/PPSSPP
bash tools/make_tests.sh
python tools/make_viz_test.py
python tools/qa/run_all.py
```

The SRC buffer-lifetime regression can also be run without PPSSPP: `python tests/t11_src_lifetime.py --cc cc`.

## License and support

Project-owned work is [Zero-Clause BSD (0BSD)](LICENSE). You're free to use, modify, share, and redistribute it. Bundled dependencies retain their own [licenses and notices](THIRD_PARTY.md).

Phosphor Deck is an independent homebrew project, not affiliated with Winamp or Sony. It doesn't ship Winamp code, skins or MilkDrop presets.

If you enjoy the player and want to leave a tip: [Buy me a coffee](https://buymeacoffee.com/catalinolteanu). No payment is required to use or share it.
