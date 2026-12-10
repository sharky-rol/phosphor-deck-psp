#!/usr/bin/env bash
# Usage: PSPDEV=/path/to/pspdev bash tools/psp/build.sh [tag] [extra-flags]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
if [[ -z "${PSPDEV:-}" ]]; then
  echo 'Set PSPDEV to the PSPDEV installation root.' >&2
  exit 2
fi
to_native() { printf '%s\n' "$1"; }
TOOLROOT="$PSPDEV"
EXE=""
case "${OSTYPE:-}" in
  msys*|cygwin*)
    EXE=.exe
    TOOLROOT="$(cygpath -au "$PSPDEV")"
    to_native() { cygpath -am "$1"; }
    ;;
esac
PSPDEV="$(to_native "$PSPDEV")"
K="$PSPDEV/psp/sdk"
TGT="${1:-PHOSPHOR}"
[[ "$TGT" =~ ^[a-zA-Z0-9_-]+$ ]] || { echo 'Invalid output tag' >&2; exit 2; }
read -r -a EXTRA <<< "${2:-}"
SRC="$ROOT/src"
OUT="$ROOT/build"
mkdir -p "$OUT"
O="$(to_native "$OUT")"
V="$(to_native "$ROOT/vendor")"
export PATH="$TOOLROOT/bin:$TOOLROOT/psp/bin:$PATH"
for tool in psp-gcc psp-fixup-imports psp-prxgen PrxEncrypter mksfoex pack-pbp; do
  command -v "$tool$EXE" >/dev/null || { echo "Missing PSPDEV tool: $tool" >&2; exit 2; }
done
OBJS=()
if [[ "${RELINK_ONLY:-0}" == 1 ]]; then
  shopt -s nullglob
  for obj in "$OUT"/"$TGT"-*.o; do
    OBJS+=("$(to_native "$obj")")
  done
  ((${#OBJS[@]})) || { printf 'No relink objects for %s\n' "$TGT" >&2; exit 2; }
else
  for f in "$SRC"/*.c; do
    file="${f##*/}"
    obj="$O/$TGT-${file%.c}.o"
    (cd "$SRC" && "psp-gcc$EXE" -O2 -G0 -Wall -std=gnu11 -D_PSP_FW_VERSION=600 \
      "${EXTRA[@]}" -I. -I"$K/include" -I"$PSPDEV/psp/include" -I"$V" -c "$file" -o "$obj")
    OBJS+=("$obj")
  done
fi
"psp-gcc$EXE" -L"$K/lib" -L"$PSPDEV/psp/lib" -specs="$K/lib/prxspecs" \
  "-Wl,-q,-T$K/lib/linkfile.prx,-zmax-page-size=128,-Map,$O/$TGT.map" \
  "${OBJS[@]}" "$K/lib/prxexports.o" \
  -lpspdebug -lpspdisplay -lpspge -lpspctrl -lpspgum -lpspgu -lpspaudio -lm -o "$O/$TGT.elf"
"psp-fixup-imports$EXE" "$O/$TGT.elf"
"psp-prxgen$EXE" "$O/$TGT.elf" "$O/$TGT.prx"
"PrxEncrypter$EXE" "$O/$TGT.prx" "$O/$TGT-signed.prx"
"mksfoex$EXE" -d MEMSIZE=33554432 -s DISC_ID=PHDK00001 "Phosphor Deck" "$O/$TGT.sfo"
"pack-pbp$EXE" "$O/EBOOT-$TGT.PBP" "$O/$TGT.sfo" "$(to_native "$ROOT/assets/icon0.png")" \
  NULL NULL NULL NULL "$O/$TGT-signed.prx" NULL
printf '\nBuilt %s\n' "$O/EBOOT-$TGT.PBP"
