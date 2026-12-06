#!/usr/bin/env bash
# Unpack the distro gputils + gpsim packages into a private prefix (no root needed).
#
# These tools are used ONLY for the Phase 0 baseline: the unmodified SDCC PIC ports call
# gpasm/gplink/gplib, and the stock regression suite runs on gpsim (PLAN.md §7 Phase 0.3).
# Nothing else in the project depends on them.
#
# Usage: tools/setup-baseline-tools.sh [prefix]
#   default prefix: ~/.local/opt/sdcc-pic-baseline
# Then: source tools/env.sh
set -euo pipefail

PREFIX="${1:-$HOME/.local/opt/sdcc-pic-baseline}"
PKGS=(gputils gputils-common gpsim)

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

(cd "$work" && apt-get download "${PKGS[@]}")
mkdir -p "$PREFIX"
for deb in "$work"/*.deb; do
    dpkg-deb -x "$deb" "$PREFIX"
    printf '%s %s\n' "$(dpkg-deb -f "$deb" Package)" "$(dpkg-deb -f "$deb" Version)"
done > "$PREFIX/VERSIONS"

# Wrappers: the packages expect /usr/share/gputils and /usr/lib; point them at the prefix instead.
mkdir -p "$PREFIX/bin"
for tool in gpasm gplink gplib gpdasm gpvc gpvo gpstrip; do
    cat > "$PREFIX/bin/$tool" <<EOF
#!/bin/sh
export GPUTILS_HEADER_PATH="$PREFIX/usr/share/gputils/header"
export GPUTILS_LKR_PATH="$PREFIX/usr/share/gputils/lkr"
export GPUTILS_LIB_PATH="$PREFIX/usr/share/gputils/lib"
exec "$PREFIX/usr/bin/$tool" "\$@"
EOF
    chmod +x "$PREFIX/bin/$tool"
done
cat > "$PREFIX/bin/gpsim" <<EOF
#!/bin/sh
export LD_LIBRARY_PATH="$PREFIX/usr/lib\${LD_LIBRARY_PATH:+:\$LD_LIBRARY_PATH}"
exec "$PREFIX/usr/bin/gpsim" "\$@"
EOF
chmod +x "$PREFIX/bin/gpsim"

echo "Installed into $PREFIX:"
cat "$PREFIX/VERSIONS"
