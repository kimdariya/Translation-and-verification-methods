#!/usr/bin/env bash
set -euo pipefail

MODEL="mutex.pml"
LOGDIR="../logs"
mkdir -p "$LOGDIR"

SAFETY_CLAIMS=("mutex" "sem_safety" "exit_safety")
LIVE_CLAIMS=("live_p1" "live_p2")

# --- очистка мусора от предыдущих прогонов ---
cleanup() {
    rm -f pan pan.c pan.b pan.h pan.m pan.p pan.t _spin_nvr.tmp "$MODEL".trail
}

# --- сохранить trail с осмысленным именем ---
save_ce() {
    local name="$1"
    if [ -f "$MODEL".trail ]; then
        cp "$MODEL".trail "$LOGDIR/ce_${name}_spin.txt"
        echo "  [ce saved] $LOGDIR/ce_${name}_spin.txt"
    fi
}

# --- стартовая очистка ---
cleanup
rm -f "$LOGDIR"/spin_*.log "$LOGDIR"/ce_*_spin.txt

# ============================
echo "=== Spin: safety ==="
# ============================
spin -a "$MODEL"
gcc -o pan pan.c

for claim in "${SAFETY_CLAIMS[@]}"; do
    echo "--- claim: $claim ---"
    ./pan -a -N "$claim" -m10000 | tee -a "$LOGDIR/spin_safety.log"
    save_ce "$claim"
    cleanup
    spin -a "$MODEL"
    gcc -o pan pan.c
done

cleanup

# ============================
echo
echo "=== Spin: liveness (без weak fairness) ==="
# ============================
spin -a "$MODEL"
gcc -o pan pan.c

for claim in "${LIVE_CLAIMS[@]}"; do
    echo "--- claim: $claim ---"
    ./pan -a -N "$claim" -m10000 | tee -a "$LOGDIR/spin_liveness.log"
    save_ce "$claim"
    cleanup
    spin -a "$MODEL"
    gcc -o pan pan.c
done

cleanup
echo
echo "Done. Logs in $LOGDIR/"