#!/usr/bin/env bash
# Configure and build SDCC with only the pic14 and pic16 ports, out of tree.
#
# The source tree sdcc/ is never written to; everything goes to $SDCC_PIC_BUILD (default: build/).
#
# Usage: tools/build.sh [--clean] [--no-libs] [-jN]
#   --clean    remove the build directory first
#   --no-libs  build only the compiler (skip the device libraries, which need an assembler)
#
# The device libraries for pic14/pic16 are assembled with gputils until the pic-as backend lands
# (PLAN.md Phase 2), so run `tools/setup-baseline-tools.sh` once first.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=env.sh
. "$here/env.sh"

clean=0
libs=1
jobs="-j$(nproc)"
for arg in "$@"; do
    case "$arg" in
        --clean) clean=1 ;;
        --no-libs) libs=0 ;;
        -j*) jobs="$arg" ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done

src="$SDCC_PIC_ROOT/sdcc"
build="$SDCC_PIC_BUILD"

if [ "$libs" = 1 ]; then
    for t in gpasm gplink gplib; do
        command -v "$t" >/dev/null || {
            echo "error: $t not found; run tools/setup-baseline-tools.sh (or use --no-libs)" >&2
            exit 1
        }
    done
fi

[ "$clean" = 1 ] && rm -rf "$build"
mkdir -p "$build"

# Every port except pic14/pic16, taken from configure itself so new upstream ports are covered.
mapfile -t disable < <("$src/configure" --help | grep -oE -- '--disable-[a-z0-9]+-port' | grep -vE -- '-pic1[46]-port')

configure_args=(
    "${disable[@]}"
    --disable-ucsim          # simulators for other ports; PIC tests use gpsim / mdb
    --disable-sdcdb
    --prefix="$build/install"
)
[ "$libs" = 0 ] && configure_args+=(--disable-device-lib)

cd "$build"
# Reconfigure when configure changed or the options did (e.g. --no-libs toggled).
args_file=.sdcc-pic-configure-args
printf '%s\n' "${configure_args[@]}" > "$args_file.new"
if [ ! -f config.status ] || [ "$src/configure" -nt config.status ] || ! cmp -s "$args_file" "$args_file.new"; then
    "$src/configure" "${configure_args[@]}"
    mv "$args_file.new" "$args_file"
else
    rm -f "$args_file.new"
fi

make "$jobs"

echo
echo "Built: $build/bin/sdcc"
"$build/bin/sdcc" --version
