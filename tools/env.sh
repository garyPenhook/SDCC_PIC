# Source this file: puts the project's tools on PATH.
#   . tools/env.sh
#
# SDCC_PIC_BASELINE  prefix made by tools/setup-baseline-tools.sh (gputils + gpsim, baseline only)
# SDCC_PIC_BUILD     out-of-tree SDCC build directory (tools/build.sh)

_sdcc_pic_root="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"

export SDCC_PIC_ROOT="$_sdcc_pic_root"
export SDCC_PIC_BASELINE="${SDCC_PIC_BASELINE:-$HOME/.local/opt/sdcc-pic-baseline}"
export SDCC_PIC_BUILD="${SDCC_PIC_BUILD:-$_sdcc_pic_root/build}"

case ":$PATH:" in
    *":$SDCC_PIC_BASELINE/bin:"*) ;;
    *) export PATH="$SDCC_PIC_BASELINE/bin:$PATH" ;;
esac

unset _sdcc_pic_root
