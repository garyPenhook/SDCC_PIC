#!/usr/bin/env bash
# Assemble and link a stand-alone pic-as program (harness tests, probes).
#
# Usage: tools/pic-as-build.sh PART file.S [outdir]
#   outdir defaults to build/harness/<PART>/. Produces <name>.hex, <name>.elf (DWARF, for
#   picsim symbols), <name>.map (symbol addresses, for the mdb runner) and <name>.lst.
# pic-as: $SDCC_PIC_AS, else the newest /opt/microchip/xc8/v*/pic-as/bin/pic-as, else PATH.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/env.sh"

part="${1:?usage: pic-as-build.sh PART file.S [outdir]}"
src="${2:?usage: pic-as-build.sh PART file.S [outdir]}"
part="${part^^}"; part="${part#PIC}"
out="${3:-$SDCC_PIC_BUILD/harness/$part}"

pic_as="${SDCC_PIC_AS:-}"
if [ -z "$pic_as" ]; then
    pic_as="$(ls -d /opt/microchip/xc8/v*/pic-as/bin/pic-as 2>/dev/null | sort -V | tail -n1 || true)"
    [ -n "$pic_as" ] || pic_as="$(command -v pic-as || true)"
fi
[ -x "$pic_as" ] || { echo "pic-as-build: pic-as not found (set SDCC_PIC_AS)" >&2; exit 1; }

dfp="${SDCC_PIC_DFP:-$("$here/find-dfp.sh" "$part")}"

name="$(basename "${src%.*}")"
mkdir -p "$out"
"$pic_as" -mcpu="$part" -mdfp="$dfp/xc8" -gdwarf-3 \
    -Wl,-presetVec=0h -Wl,-Map="$out/$name.map" -Wa,-a="$out/$name.lst" \
    -o "$out/$name.hex" "$src"
echo "$out/$name.hex"
