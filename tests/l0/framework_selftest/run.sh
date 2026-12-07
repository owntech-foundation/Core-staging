#!/usr/bin/env bash
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file run.sh
## @brief L0-FWK: the test framework checks itself, without hardware.
##
## Prints one result line per criterion (tests/common/README.md) so that a
## campaign exercises every verdict the record, review page and control center
## render: PASS or FAIL, INFO, and PASS or BLOCKED.
## @return 0 unless a criterion fails.
set -uo pipefail
repo=$(cd "$(dirname "$0")/../../.." && pwd)
tab=$'\t'
line() { echo "@@${tab}$1${tab}$2${tab}$3${tab}$4${tab}$5"; }
rc=0

# L0-FWK-01: the catalogue loads and is consistent.
if msg=$(python3 "$repo/tests/common/catalogue.py" 2>&1); then
    line L0-FWK-01 PASS "catalogue.json loads and is consistent" "catalogue.py exit 0" "$(echo "$msg" | head -1 | tr -s ' ')"
else
    line L0-FWK-01 FAIL "catalogue.json loads and is consistent" "catalogue.py exit 0" "$(echo "$msg" | head -1)"
    rc=1
fi

# L0-FWK-02: host Python, for the record.
line L0-FWK-02 INFO "host Python" "-" "$(python3 -c 'import platform; print(platform.python_version())')"

# L0-FWK-03: the review page can be written (.venv with tests/requirements.txt).
if [ -x "$repo/.venv/bin/python" ] && "$repo/.venv/bin/python" -c 'import numpy, matplotlib' 2>/dev/null; then
    line L0-FWK-03 PASS "review page dependencies" "numpy and matplotlib in .venv" "$("$repo/.venv/bin/python" -c 'import numpy, matplotlib; print("numpy", numpy.__version__, "matplotlib", matplotlib.__version__)')"
else
    line L0-FWK-03 BLOCKED "review page dependencies" "numpy and matplotlib in .venv" "no .venv: python3 -m venv .venv && .venv/bin/pip install -r tests/requirements.txt"
fi
# L0-FWK-04: a campaign whose bench calibration failed or was blocked fails; one that did not ask for the bench does not.
work=$(mktemp -d)
bad=
cal() {  # <expected exit code> <L0-CAL verdict> <measured>
    printf '@@\tL0-CAL-09.a\t%s\twire\tin\t%s\n@@\tL0-FWK-02\tPASS\tx\t-\t-\n' "$2" "$3" >"$work/cal.log"
    python3 "$repo/tests/common/make_record.py" --out "$work/out" --levels L0 "$work/cal.log" >/dev/null 2>&1
    got=$?
    [ "$got" = "$1" ] || bad="$bad $2 ($3): exit $got;"
}
cal 0 PASS ok
cal 1 BLOCKED "wire missing"
cal 1 FAIL "out of limits"
cal 1 BLOCKED "preflight failed"
cal 0 BLOCKED "not requested: needs the SPOC bench"
rm -rf "$work"
if [ -z "$bad" ]; then
    line L0-FWK-04 PASS "a failed or blocked L0-CAL fails the campaign" "exit 0, 1, 1, 1, 0" "as expected"
else
    line L0-FWK-04 FAIL "a failed or blocked L0-CAL fails the campaign" "exit 0, 1, 1, 1, 0" "$bad"
    rc=1
fi
# L0-FWK-05: an on-target campaign stops after a failed or blocked L0-CAL. Stub tests in a scratch tree; no hardware
# (the bench lock is marked as held, so the stub never waits for it or takes it).
work=$(mktemp -d)
mkdir -p "$work/tests/l0/a_host" "$work/tests/l0/spoc_cal" "$work/tests/l0/target_x"
cp -r "$repo/tests/common" "$repo/tests/run_all.sh" "$repo/tests/catalogue.json" "$work/tests/"
stub() {  # <test> <header> <id> <verdict> <measured>
    printf '#!/bin/bash\n%s\nprintf "@@\\t%s\\t%s\\tstub\\t-\\t%s\\n"\ntouch "%s/ran_%s"\n' "$2" "$3" "$4" "$5" "$work" "$1" \
        >"$work/tests/l0/$1/run.sh"
}
bad=
campaign() {  # <expected exit> <target 0/1> <target_x runs 0/1> <L0-CAL verdict> <measured>
    rm -f "$work"/ran_*
    stub a_host "" L0-FWK-02 PASS ok
    stub spoc_cal "" L0-CAL-01 "$4" "$5"
    stub target_x "## @flashes-cut" L0-TGT-01 PASS ok
    CORE_TARGET=$2 CORE_NIGHTLY=0 SPOC_BENCH_LOCKED=1 bash "$work/tests/run_all.sh" --l0 >"$work/log" 2>&1
    got=$?
    [ -e "$work/ran_target_x" ] && ran=1 || ran=0
    [ "$got $ran" = "$1 $3" ] || bad="$bad $4 ($5), target $2: exit $got, target_x ran $ran;"
}
campaign 0 1 1 PASS ok
campaign 1 1 0 BLOCKED "wire missing"
grep -qs "Not run: target_x" "$work"/tests/out/*/record.md || bad="$bad record does not list target_x;"
campaign 1 1 0 FAIL "out of limits"
campaign 0 0 1 BLOCKED "not requested: needs the SPOC bench"
rm -rf "$work"
if [ -z "$bad" ]; then
    line L0-FWK-05 PASS "a campaign stops after a failed or blocked L0-CAL" "later tests not run and listed in the record" "as expected"
else
    line L0-FWK-05 FAIL "a campaign stops after a failed or blocked L0-CAL" "later tests not run and listed in the record" "$bad"
    rc=1
fi
# L0-FWK-06: a test ID is named by its test level (L0, L1, L2): another prefix fails the catalogue check.
work=$(mktemp -d)
mkdir -p "$work/tests"
cp -r "$repo/tests/common" "$work/tests/"
bad=
idrule() {  # <expected: ok|refused> <ID> <level>
    python3 - "$repo/tests/catalogue.json" "$work/tests/catalogue.json" "$2" "$3" <<'PY'
import json, sys
cat = json.load(open(sys.argv[1]))
row = dict(cat['tests'][0], id=sys.argv[3], level=sys.argv[4])
row.pop('known_failure', None)
cat['tests'].append(row)
json.dump(cat, open(sys.argv[2], 'w'))
PY
    if python3 "$work/tests/common/catalogue.py" >"$work/log" 2>&1; then got=ok; else got=refused; fi
    [ "$got" = "$1" ] || bad="$bad $2: $got;"
}
idrule ok L1-FWK-90 L1
idrule ok L2-FWK-91 L2
idrule refused D-FWK-92 D
idrule refused L3-FWK-93 L3
rm -rf "$work"
if [ -z "$bad" ]; then
    line L0-FWK-06 PASS "test IDs are named by their level" "L1-, L2- accepted; D-, L3- refused" "as expected"
else
    line L0-FWK-06 FAIL "test IDs are named by their level" "L1-, L2- accepted; D-, L3- refused" "$bad"
    rc=1
fi
exit $rc
