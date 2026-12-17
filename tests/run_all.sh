#!/usr/bin/env bash
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file run_all.sh
## @brief Runs a test campaign (L0 and/or L1) and writes its test record.
##
## Runs every tests/l0/*/run.sh and, when present, tests/l1/run.sh, logging
## each one to the campaign folder. L0 tests run alphabetically, except that
## those marked "## @flashes-cut" run last (they leave the CUT off Core-CUT). A script that exits non-zero without
## reporting a FAIL itself (build error, crash, sanitizer abort) gets a FAIL
## criterion added, so it cannot go unnoticed. tests/common/make_record.py then
## writes record.md, then report.html (the review page).
##
## On target, the campaign stops after the bench calibration (spoc_cal) when it
## fails or is blocked: nothing measured after it could be trusted.
##
## Record folder: tests/out/<YYYY-MM-DD>_<sha7>[-dirty]/ (git-ignored).
## @return 0 when the campaign passes; 1 on any FAIL or when no criterion was
## reported; 2 on a bad option.
## @see tests/README.md
##
## @par Usage
##   tests/run_all.sh          # L0 then L1
##   tests/run_all.sh --l0     # L0 only
##   tests/run_all.sh --l1     # L1 only
##   tests/run_all.sh --l0 --target   # also the on-target L0 tests: REFLASHES the Spin over the ST-Link
##   tests/run_all.sh --l0 --target --supervised   # also the supervised rows: prompts on the terminal for each
##                                    # manual step (hand-held probes); Luiz's computer only, never the runner
##   tests/run_all.sh --l0 --target --nightly      # also the nightly-tier modules (long: several reflashes, NVS
##                                    # writes); without it they report BLOCKED
##   tests/run_all.sh --l0 --target --nightly --only=target_communication,spoc_trip
##                                    # only these modules (folder names under tests/l0), to iterate on a fix
##                                    # before a full campaign; on target spoc_cal always runs first
set -uo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd)
levels=()
only=""
for arg in "$@"; do
    case "$arg" in
        --l0) levels+=(L0) ;;
        --l1) levels+=(L1) ;;
        --target) export CORE_TARGET=1 ;;
        --supervised) export CORE_SUPERVISED=1 ;;
        --nightly) export CORE_NIGHTLY=1 ;;
        --only=*) only=",${arg#--only=}," ;;
        -h|--help) sed -n '/^## @brief/,/^##   .*--target/s/^## \{0,1\}//p' "$0"; exit 0 ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done
[ ${#levels[@]} -eq 0 ] && levels=(L0 L1)
# On-target campaigns hold the bench (ST-Link, Spins, scope) for their whole run.
if [ "${CORE_TARGET:-0}" = 1 ]; then
    . "$repo/tests/common/bench_lock.sh"
    bench_lock "tests/run_all.sh $*" || exit 1
fi

sha=$(git -C "$repo" rev-parse --short=7 HEAD)
[ -z "$(git -C "$repo" status --porcelain --untracked-files=no)" ] || sha="$sha-dirty"
mkdir -p "$repo/tests/out"
# Keep repeated campaigns/profiles instead of deleting earlier evidence.
out=$(mktemp -d "$repo/tests/out/$(date +%F)_${sha}_$(date +%H%M%S)_XXXXXX")
export CORE_TEST_OUT="$out"

# Object code used when a test binary dies before reporting its own failures.
object_code() {
    case "$1" in
        framework_selftest) echo FWK-00 ;;
        target_smoke) echo TGT-00 ;;
        spoc_cal) echo CAL-01 ;;
        target_critical_task) echo CTK-00 ;;
        target_critical_restart) echo CTR-00 ;;
        target_io) echo IOM-00 ;;
        target_communication) echo COM-00 ;;
        target_data_dispatch) echo ADD-00 ;;
        target_timing) echo TIM-00 ;;
        target_data_pins) echo PAD-00 ;;
        target_hrtim_reinit) echo HRI-00 ;;
        target_interdep) echo IDP-00 ;;
        target_pwm) echo PWM-00 ;;
        target_metadata_nvs) echo NVS-00 ;;
        target_task_data) echo TKD-00 ;;
        target_shield) echo SHD-00 ;;
        safety_allocation) echo ALC-00 ;;
        safety_api) echo API-00 ;;
        safety_supervision) echo SUP-00 ;;
        safety_comparator) echo CMP-00 ;;
        safety_inverted) echo INV-00 ;;
        safety_timing) echo TOV-00 ;;
        spoc_trip) echo TRP-01 ;;
        spoc_dead) echo CPU-01 ;;
        spoc_edge) echo EDG-01 ;;
        spoc_latency) echo LAT-01 ;;
        spoc_adc) echo ADC-00 ;;
        l1) echo INT-00 ;;
        *) echo "$1" | tr '[:lower:]' '[:upper:]' ;;
    esac
}

# Runs one test script, logging its output. If it exits non-zero without
# reporting a FAIL itself (build error, crash, sanitizer abort), a FAIL
# criterion is added so the failure cannot go unnoticed.
run_script() {
    local level=$1 script=$2 name log rc
    name=$(basename "$(dirname "$script")")
    log="$out/${level,,}_$name.log"
    echo "== $level $name"
    bash "$script" >"$log" 2>&1
    rc=$?
    if [ $rc -ne 0 ] && ! grep -q $'^@@\t[^\t]*\tFAIL\t' "$log"; then
        printf '@@\t%s-%s\tFAIL\t%s did not complete\texit code 0\texit code %d, see %s\n' \
            "$level" "$(object_code "$name")" "$name" "$rc" "$(basename "$log")" >>"$log"
    fi
}

# A failed or blocked bench calibration makes every bench result untrustworthy: the campaign stops there, and
# not_run.txt (shown in the record) lists what was left out.
stopped=0
bench_calibration_failed() {
    [ "${CORE_TARGET:-0}" = 1 ] && [ "$(basename "$(dirname "$1")")" = spoc_cal ] &&
        ! python3 "$repo/tests/common/make_record.py" --check-bench "$out/l0_spoc_cal.log"
}

for level in "${levels[@]}"; do
    if [ $stopped = 1 ]; then echo "$level" >>"$out/not_run.txt"; continue; fi
    dir="$repo/tests/${level,,}"
    if [ "$level" = L1 ] && [ -x "$dir/run.sh" ]; then
        run_script L1 "$dir/run.sh"
        continue
    fi
    shopt -s nullglob
    scripts=("$dir"/*/run.sh)
    shopt -u nullglob
    if [ -n "$only" ]; then
        # A targeted run: the named modules, plus the bench calibration on target (nothing measured without it
        # can be trusted), as in a full campaign.
        picked=()
        for script in "${scripts[@]}"; do
            name=$(basename "$(dirname "$script")")
            if [[ "$only" == *",$name,"* ]] || { [ "${CORE_TARGET:-0}" = 1 ] && [ "$name" = spoc_cal ]; }; then
                picked+=("$script")
            fi
        done
        scripts=("${picked[@]}")
        echo "== $level: targeted run (--only): $(for s in "${scripts[@]}"; do basename "$(dirname "$s")"; done | tr '\n' ' ')"
    fi
    if [ ${#scripts[@]} -eq 0 ]; then
        echo "== $level: no test cases yet"
        continue
    fi
    # Tests that reflash the CUT (a "## @flashes-cut" line in their run.sh) run last: the SPOC tests need the
    # CUT on Core-CUT, and only tests/common/bench_restore.sh puts it back.
    rest=() flashing=()
    for script in "${scripts[@]}"; do
        if grep -q '^## @flashes-cut' "$script"; then flashing+=("$script"); else rest+=("$script"); fi
    done
    for script in "${rest[@]}" "${flashing[@]}"; do
        if [ $stopped = 1 ]; then basename "$(dirname "$script")" >>"$out/not_run.txt"; continue; fi
        run_script "$level" "$script"
        if bench_calibration_failed "$script"; then
            stopped=1
            echo "== campaign stopped: bench calibration (L0-CAL) failed or blocked, bench data not trustworthy"
        fi
    done
done

shopt -s nullglob
logs=("$out"/*.log)
shopt -u nullglob
echo
# The API coverage matrix with this campaign's results: picture and Markdown in the campaign folder (job summary,
# graduation report; tests/common/coverage.py, Core-staging#45). Before the record: the record
# puts the matrix before the results and the calls by module at the end.
python3 "$repo/tests/common/coverage.py" render --campaigns "$(dirname "$out")" --write "$out" > /dev/null ||
    echo "Coverage matrix not written (see the error above)."
python3 "$repo/tests/common/make_record.py" --out "$out" \
    --levels "$(IFS=,; echo "${levels[*]}")" "${logs[@]}" && rc=0 || rc=$?
# The review page needs matplotlib, which lives in the test environment.
if [ -x "$repo/.venv/bin/python" ]; then
    "$repo/.venv/bin/python" "$repo/tests/common/review_report.py" "$out" ||
        echo "Review page not written (see the error above); record.md is complete."
else
    echo "Review page skipped: no .venv (python3 -m venv .venv && .venv/bin/pip install -r tests/requirements.txt)."
fi
# Where the whole validation stands, across campaigns (standard library only).
python3 "$repo/tests/common/control_center.py" --out "$(dirname "$out")" ||
    echo "Control center not updated (see the error above)."
exit $rc
