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
# L0-FWK-07: the graduation report script reproduces the pilot's report (Core#176) from its records (#93).
fx="$repo/tests/l0/framework_selftest/fixtures/graduation_pilot"
work=$(mktemp -d)
if python3 "$repo/tests/common/graduation_report.py" --facts "$fx/facts.json" --out "$work/report.md" >"$work/err" 2>&1; then
    miss=
    for want in "## 1. Header" "## 2. Gate applied" "## 3. Own tests: before and after" "## 4. Coverage and timing" \
                "## 5. Departures" "## 6. Sign-off" "Fixes #174." "small fix" "(+30 −3)" "run 45773042775" \
                "**FAIL** 25 / 8" "**PASS** 33 / 0" "119 covered, 76 gaps"; do
        grep -qF -- "$want" "$work/report.md" || miss="$miss [$want]"
    done
    rows=$(grep -c '^| L0-CTK-0[2-5]\..* \*\*FAIL\*\* | .* PASS |$' "$work/report.md")
    [ "$rows" = 8 ] || miss="$miss [8 before-FAIL/after-PASS rows: $rows]"
    if [ -z "$miss" ]; then
        line L0-FWK-07 PASS "graduation report reproduces the pilot (Core#176)" "six sections, the pilot's facts, 8 FAIL→PASS rows" "as expected"
    else
        line L0-FWK-07 FAIL "graduation report reproduces the pilot (Core#176)" "six sections, the pilot's facts, 8 FAIL→PASS rows" "missing:$miss"
        rc=1
    fi
else
    line L0-FWK-07 FAIL "graduation report reproduces the pilot (Core#176)" "exit 0" "$(tail -1 "$work/err")"
    rc=1
fi
# L0-FWK-08: the script refuses a report when the gate is not met (exit 2, reason on stderr).
bad=
refuse() {  # <reason expected on stderr> <python edit of the facts dict f>
    python3 - "$fx/facts.json" "$work/facts.json" "$2" <<'PY'
import json, sys
f = json.load(open(sys.argv[1])); exec(sys.argv[3]); json.dump(f, open(sys.argv[2], "w"))
PY
    for d in before after run-45773042775 catalogue.json; do ln -sfn "$fx/$d" "$work/$d"; done
    python3 "$repo/tests/common/graduation_report.py" --facts "$work/facts.json" >/dev/null 2>"$work/err"
    got=$?
    [ "$got" = 2 ] && grep -qF -- "$1" "$work/err" || bad="$bad [$1: exit $got]"
}
refuse "no matrix row" 'f["coverage"].update(ok=False, missing=["spin.x.y"])'
refuse "does not fail before" 'f["before"] = "after"'
refuse "is not a PASS" 'f["labelled_runs"][0]["conclusion"] = "failure"'
refuse "no labelled SPOC run" 'f["labelled_runs"] = []'
refuse "no nightly PASS" 'f["change_class"] = "feature"'
refuse "pass→fail" 'f.update(change_class="platform", before="after", after="before")'
refuse "production-data" 'f.update(change_class="calibration")'
refuse "is not merged" 'f["staging_prs"][0]["state"] = "OPEN"'
rm -rf "$work"
if [ -z "$bad" ]; then
    line L0-FWK-08 PASS "graduation report refused when the gate is not met" "exit 2 with the reason, 8 cases" "as expected"
else
    line L0-FWK-08 FAIL "graduation report refused when the gate is not met" "exit 2 with the reason, 8 cases" "$bad"
    rc=1
fi


# L0-FWK-12: the harness runs OpenOCD 3.1200.0 wherever PlatformIO put it (tests/common/openocd_dir.py): with
# 3.1200.7 its first SWD write to the running CUT fails (L0-NVS-01 on the SPOC bench, 2026-12-10).
fwk12=$(cd "$repo/tests/common" && python3 - <<'PY'
import contextlib, io, json, os, tempfile
import openocd_dir as o
os.environ.pop('SPOC_OPENOCD_DIR', None)
def pkg(d, layout):
    for name, ver in layout.items():
        os.makedirs(os.path.join(d, name))
        json.dump({'version': ver}, open(os.path.join(d, name, 'package.json'), 'w'))
got = []
for layout, want in (({'tool-openocd': '3.1200.7', 'tool-openocd@3.1200.0': '3.1200.0'}, 'tool-openocd@3.1200.0'),
                     ({'tool-openocd': '3.1200.0', 'tool-openocd@3.1200.7': '3.1200.7'}, 'tool-openocd'),
                     ({'tool-openocd': '3.1200.7'}, 'tool-openocd')):
    with tempfile.TemporaryDirectory() as d:
        pkg(d, layout)
        with contextlib.redirect_stderr(io.StringIO()):
            got.append(os.path.basename(o.openocd_dir(d)) == want)
os.environ['SPOC_OPENOCD_DIR'] = '/x/openocd'
got.append(o.openocd_dir('/nowhere') == '/x/openocd')
print('ok' if all(got) else str(got))
PY
)
if [ "$fwk12" = ok ]; then
    line L0-FWK-12 PASS "the harness picks OpenOCD 3.1200.0 by its version" "3.1200.0 found as tool-openocd or tool-openocd@3.1200.0; SPOC_OPENOCD_DIR wins" "as expected"
else
    line L0-FWK-12 FAIL "the harness picks OpenOCD 3.1200.0 by its version" "3.1200.0 found as tool-openocd or tool-openocd@3.1200.0; SPOC_OPENOCD_DIR wins" "$fwk12"
    rc=1
fi
exit $rc
