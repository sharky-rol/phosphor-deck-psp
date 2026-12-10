#!/usr/bin/env bash
# Synthesizes the QA music library into tests/mp3/ (generated — gitignored).
# Requires ffmpeg with libmp3lame (verify: ffmpeg -encoders | grep -i mp3).
#   bash tools/make_tests.sh
set -euo pipefail
cd "$(dirname "$0")/.." && mkdir -p tests/mp3

if ! ffmpeg -hide_banner -encoders 2>/dev/null | grep -q 'libmp3lame'; then
  echo "make_tests.sh: ffmpeg has no libmp3lame encoder" >&2
  exit 1
fi

mk() { # mk out freq dur title artist
  ffmpeg -y -loglevel error -f lavfi -i "sine=frequency=$2:sample_rate=44100:duration=$3" \
    -ac 2 -c:a libmp3lame -b:a 128k \
    -metadata title="$4" -metadata artist="$5" "tests/mp3/$1"
}
mk 01_test_tone_a.mp3   440 10 "Test Tone A" "QA Singer"
mk 02_test_tone_b.mp3   880  6 "Test Tone B" "QA Singer"
mk eq_1k.mp3           1000 12 "EQ Test 1k"  "QA Lab"

# No-tag file -> exercises the filename-stem fallback in id3_display().
ffmpeg -y -loglevel error -f lavfi -i "sine=frequency=220:sample_rate=44100:duration=4" \
  -ac 2 -c:a libmp3lame -b:a 128k tests/mp3/untagged_track.mp3

ls -la tests/mp3/
