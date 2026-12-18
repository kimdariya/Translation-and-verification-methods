#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if ! command -v spin >/dev/null 2>&1; then
    echo "spin не найден в PATH. Установите Spin или используйте NuSMV."
    exit 1
fi

WORK_DIR="$(mktemp -d "$DIR/.spin-run.XXXXXX")"
cleanup() {
    rm -rf "$WORK_DIR"
}
trap cleanup EXIT

mkdir "$WORK_DIR/valid" "$WORK_DIR/invalid"
cp "$DIR/frame_stack.pml" "$WORK_DIR/valid/frame_stack.pml"
cp "$DIR/frame_stack.pml" "$WORK_DIR/invalid/frame_stack.pml"

echo "=== 1. Корректный сценарий (MAX_DEPTH=3, MAX_FRAMES=4) ==="
cd "$WORK_DIR/valid"
spin -a -DMAX_DEPTH=3 -DMAX_FRAMES=4 frame_stack.pml
gcc -O2 -w pan.c -o pan
./pan -a -N stack_bound
./pan -a -N frame_bounds
./pan -a -N return_liveness

echo ""
echo "=== 2. Нарушающий сценарий с контрпримером (MAX_DEPTH=1, MAX_FRAMES=1) ==="
cd "$WORK_DIR/invalid"
spin -a -DMAX_DEPTH=1 -DMAX_FRAMES=1 frame_stack.pml
gcc -O2 -w pan.c -o pan
pan_output="$(./pan -a -N frame_bounds 2>&1)"
printf '%s\n' "$pan_output"
if [[ ! "$pan_output" =~ errors:\ [1-9][0-9]* ]]; then
    echo "ОШИБКА: нарушающий сценарий не обнаружил ожидаемое нарушение frame_bounds." >&2
    exit 1
fi
if [[ ! -f frame_stack.pml.trail ]]; then
    echo "ОШИБКА: Spin сообщил о нарушении, но не создал trail с контрпримером." >&2
    exit 1
fi
echo "--- Контрпример (trail) ---"
spin -t -p -DMAX_DEPTH=1 -DMAX_FRAMES=1 frame_stack.pml