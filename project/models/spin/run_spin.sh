#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

if ! command -v spin >/dev/null 2>&1; then
    echo "spin не найден в PATH. Установите Spin или используйте NuSMV."
    exit 1
fi

cleanup() {
    rm -f pan.* frame_stack.pml.trail _spin_nvr.tmp
}
trap cleanup EXIT

echo "=== 1. Корректный сценарий (MAX_DEPTH=3, MAX_FRAMES=4) ==="
spin -a -DMAX_DEPTH=3 -DMAX_FRAMES=4 frame_stack.pml
gcc -O2 -w pan.c -o pan
./pan -a -N stack_bound
./pan -a -N frame_bounds
./pan -a -N return_liveness

rm -f pan pan.c pan.h pan.m pan.t pan.b pan.o

echo ""
echo "=== 2. Нарушающий сценарий с контрпримером (MAX_DEPTH=1, MAX_FRAMES=1) ==="
spin -a -DMAX_DEPTH=1 -DMAX_FRAMES=1 frame_stack.pml
gcc -O2 -w pan.c -o pan
if ! ./pan -a -N frame_bounds; then
    echo "--- Контрпример (trail) ---"
    spin -t -p frame_stack.pml || true
fi