#!/usr/bin/env bash
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file run.sh
## @brief L0-SCL: the answer to a clear request over ThingSet (safety_clear_text.c, Core-staging#173). No hardware.
##
## Builds test_safety_clear_text.cpp with the module's C file on the host (c++ and cc) and runs it; its result
## lines are the L0-SCL rows. Standalone (--run outside a campaign), it writes a campaign of its own.
## @return 0 when every criterion passes.
##
## @par Usage
##   bash tests/l0/safety_clear_text/run.sh      # inside tests/run_all.sh, or a standalone campaign
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
if [ -z "${CORE_TEST_OUT:-}" ]; then
    sha=$(git -C "$repo" rev-parse --short=7 HEAD)
    [ -z "$(git -C "$repo" status --porcelain --untracked-files=no)" ] || sha="$sha-dirty"
    mkdir -p "$repo/tests/out"
    campaign=$(mktemp -d "$repo/tests/out/$(date +%F)_${sha}_$(date +%H%M%S)_XXXXXX")
    CORE_TEST_OUT="$campaign" bash "$0" "$@" 2>&1 | tee "$campaign/l0_safety_clear_text.log"
    rc=${PIPESTATUS[0]}
    python3 "$repo/tests/common/make_record.py" --out "$campaign" --levels L0 "$campaign/l0_safety_clear_text.log" >/dev/null
    py=python3; [ -x "$repo/.venv/bin/python" ] && py="$repo/.venv/bin/python"
    "$py" "$repo/tests/common/review_report.py" "$campaign"
    python3 "$repo/tests/common/control_center.py" --out "$repo/tests/out"
    exit "$rc"
fi
src="$repo/zephyr/modules/owntech_safety_api/zephyr"
build="$CORE_TEST_OUT/l0_scl"
mkdir -p "$build"
cc -std=c11 -Wall -Wextra -Werror -I"$src/public_api" -c "$src/src/safety_clear_text.c" -o "$build/safety_clear_text.o" || exit 1
c++ -std=c++17 -Wall -Wextra -Werror -I"$src/public_api" -I"$repo/tests/common" \
    "$here/test_safety_clear_text.cpp" "$build/safety_clear_text.o" -o "$build/test_safety_clear_text" || exit 1
"$build/test_safety_clear_text"
