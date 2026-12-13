#!/usr/bin/env bash
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file run.sh
## @brief L0-INV: a sensor whose counts fall as the value rises, on a bare Spin (ADR 0009, issue luizvilla/Core#43).
##
## Reflashes the Spin on the ST-Link with env SAFETY_INV: runs only with --run (or CORE_TARGET=1, as
## tests/run_all.sh --target sets). Standalone (--run outside a campaign), it writes a campaign of its own.
## Afterwards the board holds the test firmware: flash env USB before a bench session.
##
## @par Usage
##   bash tests/l0/safety_inverted/run.sh --run [--no-flash]
## @flashes-cut
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
run=${CORE_TARGET:-0}
args=()
for arg in "$@"; do
    case "$arg" in
        --run) run=1; asked=1 ;;
        --no-flash) args+=(--no-flash) ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done
blocked() {
    for n in 01 02 03 04; do
        printf '@@\tL0-INV-%s\tBLOCKED\tInverted sensor on the Spin\ton target\t%s\n' "$n" "$1"
    done
}
if [ "$run" != 1 ]; then
    blocked "not requested: reflashes the board; run tests/run_all.sh --l0 --target or $0 --run"
    exit 0
fi
if [ -z "${CORE_TEST_OUT:-}" ]; then
    . "$repo/tests/common/bench_lock.sh"
    bench_lock "tests/l0/safety_inverted/run.sh $*" || exit 1
    # Standalone: a campaign of its own, so the record, the review page and the control center show it.
    sha=$(git -C "$repo" rev-parse --short=7 HEAD)
    [ -z "$(git -C "$repo" status --porcelain --untracked-files=no)" ] || sha="$sha-dirty"
    mkdir -p "$repo/tests/out"
    campaign=$(mktemp -d "$repo/tests/out/$(date +%F)_${sha}_$(date +%H%M%S)_XXXXXX")
    CORE_TEST_OUT="$campaign" CORE_TARGET=1 bash "$0" "$@" 2>&1 | tee "$campaign/l0_safety_inverted.log"
    rc=${PIPESTATUS[0]}
    python3 "$repo/tests/common/make_record.py" --out "$campaign" --levels L0 "$campaign/l0_safety_inverted.log" >/dev/null
    py=python3; [ -x "$repo/.venv/bin/python" ] && py="$repo/.venv/bin/python"
    "$py" "$repo/tests/common/review_report.py" "$campaign"
    python3 "$repo/tests/common/control_center.py" --out "$repo/tests/out"
    exit "$rc"
fi
if ! bash "$repo/tests/common/target_preflight.sh" --env=SAFETY_INV; then
    blocked "preflight failed, see the MISSING lines above (bash tests/common/target_preflight.sh --install)"
    exit 0
fi
python3 "$here/run.py" --out "$CORE_TEST_OUT/l0_inv" "${args[@]}"
