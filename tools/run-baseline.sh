#!/usr/bin/env bash
# Run SDCC's stock regression suite for the pic14/pic16 ports on gputils + gpsim and record the
# results under tests/baseline/<port>/ (PLAN.md Phase 0.3). This is the reference the pic-as
# backend must match on the old devices in Phase 2.
#
# Usage: tools/run-baseline.sh [pic16|pic14 ...]   (default: pic16 pic14)
# Needs: tools/build.sh done, tools/setup-baseline-tools.sh done.
set -uo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/env.sh"

ports=("$@")
[ ${#ports[@]} -gt 0 ] || ports=(pic16 pic14)

reg="$SDCC_PIC_BUILD/support/regression"
[ -f "$reg/Makefile" ] || { echo "run-baseline: no $reg/Makefile; run tools/build.sh first" >&2; exit 1; }
command -v gpsim >/dev/null || { echo "run-baseline: gpsim not on PATH; run tools/setup-baseline-tools.sh" >&2; exit 1; }

status=0
for port in "${ports[@]}"; do
    out="$SDCC_PIC_ROOT/tests/baseline/$port"
    rm -rf "$out"; mkdir -p "$out"
    start=$(date +%s)
    # Fresh results for this port; the suite reuses stale ones otherwise.
    rm -rf "$reg/results/$port" "$reg/results/$port.sum" "$reg/gen/$port"
    make -C "$reg" -j"$(nproc)" "test-$port" > "$out/run.log" 2>&1 || status=1
    end=$(date +%s)

    cp "$reg/results/$port.sum" "$out/summary.txt" 2>/dev/null || echo "(no summary produced)" > "$out/summary.txt"
    # One line per test group: "<group> <compact-results.py line, with any Failure: lines>".
    if compgen -G "$reg/results/$port/*.log" >/dev/null; then
        for f in "$reg"/results/"$port"/*.log; do
            printf '%s\t%s\n' "$(basename "${f%.log}")" "$(tr '\n' ' ' < "$f")"
        done | sort > "$out/cases.tsv"
    fi
    # One row per compiled test program: the reference for later parity checks
    # (tools/regression-results.py compare OLD NEW).
    "$here/regression-results.py" collect "$reg/results/$port" > "$out/subcases.tsv"
    {
        echo "port:      $port"
        echo "date:      $(date -u +%Y-%m-%dT%H:%M:%SZ)"
        echo "duration:  $((end - start)) s"
        echo "sdcc:      $("$SDCC_PIC_BUILD/bin/sdcc" --version 2>&1 | head -n1)"
        echo "gputils:   $(gpasm -v 2>&1 | head -n1)"
        echo "gpsim:     $(gpsim -v 2>&1 | head -n1)"
        echo "host cc:   $(cc --version | head -n1)"
        echo "snapshot:  $(git -C "$SDCC_PIC_ROOT" log -1 --format=%h -- sdcc)"
    } > "$out/environment.txt"
    echo "== $port: $(cat "$out/summary.txt")"
done
exit $status
