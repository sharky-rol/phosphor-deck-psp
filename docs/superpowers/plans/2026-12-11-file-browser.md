# File Browser Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Browse the Memory Stick and append a selected MP3 during playback.

**Architecture:** `browser.c` owns PSP directory navigation and overlay. `input.c` routes input exclusively to it when open; `audio.c` owns queue appends and metadata. No other transport changes.

**Tech Stack:** C11, PSPSDK, Windows PPSSPP and Python QA harness.

**Spec:** `docs/superpowers/specs/2026-12-11-file-browser-design.md`.

## Global Constraints

- Keep startup's current top-level MUSIC scan and the three-panel player.
- Never modify or delete audio files. Do not scan recursively or spend time reading all file tags on navigation.
- Verify in PPSSPP, commit and push source; no new downloadable release.

### Task 1: Browse and add

**Files:** `tests/t15_browser.py`, `src/browser.{c,h}`, `src/{audio,input,ui,probe,winamp}.*`, `tools/qa/run_all.py`, `README.md`.

- [x] Write `tests/t15_browser.py` using real D-pad and Circle/Cross on an MP3 under `MUSIC/Albums/Mixes`. Require START menu slot 4; append, assert the queue grows and audio output advances without resetting elapsed position. Return via parent to `ms0:/`, then close. Start the appended song with R and check its ID3 title and fresh decode progress. Verify duplicates do not append.
- [x] Run `python tests/t15_browser.py` against the previous PBP. Expect menu slot 4 to be absent.
- [x] Implement the minimal browser: `browser_open(void)`, `browser_active(void)`, `browser_input(int step, u32 pressed)`, `browser_draw(void)`. Keep focus and input separate; use `audio_append(const char *path)` and update the displayed count without resetting the buffered transport. Append probes 124 onward to identify screen state, depth and cursor/count.
- [ ] Rebuild and run `python tests/t15_browser.py` plus the original input, playlist and session checks. Inspect the browser screenshot and integrate the new test into the suite.
- [ ] Update controls docs. Commit only the named files and read back the pushed commit on `origin/main`.
