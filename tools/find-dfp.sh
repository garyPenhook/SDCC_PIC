#!/usr/bin/env bash
# Print the device-pack directory (the one holding xc8/ and edc/) for a PIC part, newest pack
# version first. pic-as wants "<this>/xc8" as its -mdfp argument.
#
# Usage: tools/find-dfp.sh 18F16Q41     (case-insensitive, with or without the PIC prefix)
# Search roots: $SDCC_PIC_DFP_ROOTS (colon-separated) or ~/.mchp_packs/Microchip and
# /opt/microchip/mplabx/*/packs/Microchip.
set -euo pipefail

part="${1:?usage: find-dfp.sh PART}"
part="${part^^}"
part="${part#PIC}"

if [ -n "${SDCC_PIC_DFP_ROOTS:-}" ]; then
    IFS=: read -r -a roots <<< "$SDCC_PIC_DFP_ROOTS"
else
    roots=("$HOME/.mchp_packs/Microchip")
    for d in /opt/microchip/mplabx/*/packs/Microchip; do roots+=("$d"); done
fi

# Every pack version that has an EDC file for the part, newest version first.
for root in "${roots[@]}"; do
    [ -d "$root" ] || continue
    for edc in "$root"/*/*/edc/PIC"$part".PIC; do
        [ -f "$edc" ] || continue
        pack="$(dirname "$(dirname "$edc")")"
        printf '%s\t%s\n' "$(basename "$pack")" "$pack"
    done
done | sort -t$'\t' -k1,1Vr | head -n1 | cut -f2 | grep . || {
    echo "find-dfp: no device pack with PIC$part found" >&2
    exit 1
}
