#!/usr/bin/env bash
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file run.sh
## @brief L0-CMD: the calibration metadata entry and the boot decision (calibration_metadata.c). No hardware.
##
## Builds test_calibration_metadata.cpp with the module's C file on the host (c++ and cc) and runs it; its result
## lines are the L0-CMD rows. Standalone (--run outside a campaign), it writes a campaign of its own.
## @return 0 when every criterion passes.
##
## @par Usage
##   bash tests/l0/calibration_metadata/run.sh      # inside tests/run_all.sh, or a standalone campaign
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
if [ -z "${CORE_TEST_OUT:-}" ]; then
    sha=$(git -C "$repo" rev-parse --short=7 HEAD)
    [ -z "$(git -C "$repo" status --porcelain --untracked-files=no)" ] || sha="$sha-dirty"
    mkdir -p "$repo/tests/out"
    campaign=$(mktemp -d "$repo/tests/out/$(date +%F)_${sha}_$(date +%H%M%S)_XXXXXX")
    CORE_TEST_OUT="$campaign" bash "$0" "$@" 2>&1 | tee "$campaign/l0_calibration_metadata.log"
    rc=${PIPESTATUS[0]}
    python3 "$repo/tests/common/make_record.py" --out "$campaign" --levels L0 "$campaign/l0_calibration_metadata.log" >/dev/null
    py=python3; [ -x "$repo/.venv/bin/python" ] && py="$repo/.venv/bin/python"
    "$py" "$repo/tests/common/review_report.py" "$campaign"
    python3 "$repo/tests/common/control_center.py" --out "$repo/tests/out"
    exit "$rc"
fi
src="$repo/zephyr/modules/owntech_spin_api/zephyr/src/data"
build="$CORE_TEST_OUT/l0_cmd"
mkdir -p "$build"
cc -std=c11 -Wall -Wextra -Werror -I"$src" -c "$src/calibration_metadata.c" -o "$build/calibration_metadata.o" || exit 1
c++ -std=c++17 -Wall -Wextra -Werror -I"$src" -I"$repo/tests/common" \
    "$here/test_calibration_metadata.cpp" "$build/calibration_metadata.o" -o "$build/test_calibration_metadata" || exit 1
"$build/test_calibration_metadata"
