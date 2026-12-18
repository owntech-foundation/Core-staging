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


# L0-FWK-10: a build that fails on a library clone is retried once, then reported BLOCKED, not FAIL
# (target_harness.flash, Core-staging#131). A stand-in for pio prints PlatformIO's clone error, then succeeds or not.
fwk10=$(cd "$repo/tests/common" && python3 - <<'PY'
import contextlib, io, os, stat, tempfile
import target_harness as th
th.clear_safety_record = lambda: None
th.NETWORK_RETRY_S = 0
clone = "VCSBaseException: VCS: Could not process command ['git', 'clone', '--recursive', 'https://github.com/x.git']"
got = []
with tempfile.TemporaryDirectory() as d:
    for case, script in (('clone once', f'[ -e {d}/n ] && exit 0; touch {d}/n; echo "{clone}"; exit 1'),
                         ('clone twice', f'echo "{clone}"; exit 1'),
                         ('compile error', 'echo "error: x undeclared"; exit 1')):
        for f in os.listdir(d):
            os.remove(os.path.join(d, f))
        th.PIO = os.path.join(d, 'pio')
        open(th.PIO, 'w').write('#!/bin/sh\n' + script + '\n')
        os.chmod(th.PIO, stat.S_IRWXU)
        log = os.path.join(d, 'build.txt')
        with contextlib.redirect_stdout(io.StringIO()):
            rc = th.flash('NONE', log)
        got.append((case, th.flash_verdict(rc), os.path.exists(log + '.try1')))
want = [('clone once', 'PASS', True), ('clone twice', 'BLOCKED', True), ('compile error', 'FAIL', False)]
print('ok' if got == want else str(got))
PY
)
if [ "$fwk10" = ok ]; then
    line L0-FWK-10 PASS "a build that fails on a library clone is retried, then BLOCKED" "clone fails once: PASS; twice: BLOCKED; compile error: FAIL, no retry" "as expected"
else
    line L0-FWK-10 FAIL "a build that fails on a library clone is retried, then BLOCKED" "clone fails once: PASS; twice: BLOCKED; compile error: FAIL, no retry" "$fwk10"
    rc=1
fi

# L0-FWK-09: the build refuses an image MCUboot would refuse (owntech/scripts/mcuboot_size.py, Core-staging#130).
# Two signed images of the sizes measured on the CUT (Core-staging#125): 221,040 B booted, 221,324 B was refused.
fwk09=$(python3 - "$repo/owntech/scripts" <<'PY'
import os, struct, sys, tempfile
sys.path.insert(0, sys.argv[1])
import mcuboot_size as m
def image(path, total, tlv=336):
    hdr = struct.pack('<IIHHI', m.IMAGE_MAGIC, 0, 0x200, 0, total - 0x200 - tlv).ljust(0x200, b'\0')
    body = bytes(total - 0x200 - tlv)
    open(path, 'wb').write(hdr + body + struct.pack('<HH', m.TLV_INFO_MAGIC, tlv) + bytes(tlv - 4) + b'\xff' * 1024)
got = []
with tempfile.TemporaryDirectory() as d:
    for size in (221040, 221324):
        image(os.path.join(d, 'i.bin'), size)
        got.append(m.check(os.path.join(d, 'i.bin'), 0x37800)[0])
print('ok' if got == [True, False] and m.usable_size(0x37800) == 221184 else f'fits {got}, limit {m.usable_size(0x37800)}')
PY
)
if [ "$fwk09" = ok ]; then
    line L0-FWK-09 PASS "the build refuses an image MCUboot would refuse" "221,040 B fits, 221,324 B refused (limit 221,184 B)" "as expected"
else
    line L0-FWK-09 FAIL "the build refuses an image MCUboot would refuse" "221,040 B fits, 221,324 B refused (limit 221,184 B)" "$fwk09"
    rc=1
fi

# L0-FWK-11: an invalid L0-CAL scope reading is measured again up to 3 times, then BLOCKED (tests/l0/spoc_cal,
# decision of Core-staging#13, Core-staging#90). A stand-in measurement answers invalid (None) 2 or 4 times.
fwk11=$(cd "$repo/tests/l0/spoc_cal" && python3 - <<'PY'
import run as cal
good = {'median': 1000.0, 'min': 1000.0, 'max': 1000.0, 'n': 5, 'invalid': 0}
got = []
for invalid in (2, 4):
    calls = []
    def measure():
        calls.append(1)
        return None if len(calls) <= invalid else good
    value, used = cal.retried(measure)
    got.append((cal.verdict(value, value is not None), used, len(calls)))
text = cal.fmt(dict(good, retries=2), 'Hz')
print('ok' if got == [('PASS', 2, 3), ('BLOCKED', 3, 4)] and 'retried 2 times' in text else f'{got} {text}')
PY
)
if [ "$fwk11" = ok ]; then
    line L0-FWK-11 PASS "an invalid L0-CAL reading is retried up to 3 times, then BLOCKED" "invalid twice then valid: PASS, retried 2 times; invalid 4 times: BLOCKED" "as expected"
else
    line L0-FWK-11 FAIL "an invalid L0-CAL reading is retried up to 3 times, then BLOCKED" "invalid twice then valid: PASS, retried 2 times; invalid 4 times: BLOCKED" "$fwk11"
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
# L0-FWK-13: the record's layout, on the result lines of PR #182's campaign: the coverage matrix before the results,
# one section per catalogue tab (plain paragraph, criteria count, log files), the calls by module last.
fx="$repo/tests/l0/framework_selftest/fixtures/record_pr182"
work=$(mktemp -d)
camp="$work/out/2026-12-16_3f795ef_082051_jvHDuJ"
mkdir -p "$camp" && cp "$fx"/*.log "$camp/"
python3 "$repo/tests/common/coverage.py" render --campaigns "$work/out" --write "$camp" >/dev/null 2>&1
python3 "$repo/tests/common/make_record.py" --out "$camp" --levels L0 "$camp"/*.log >/dev/null 2>&1
fwk13=$(python3 "$repo/tests/l0/framework_selftest/check_record_layout.py" "$camp/record.md" "$repo/tests/catalogue.json" "$fx" 2>&1 | tail -1)
rm -rf "$work"
if [ "$fwk13" = ok ]; then
    line L0-FWK-13 PASS "the record's layout (PR #182's campaign)" "matrix, results by tab (paragraph, count, logs), calls by module last" "as expected"
else
    line L0-FWK-13 FAIL "the record's layout (PR #182's campaign)" "matrix, results by tab (paragraph, count, logs), calls by module last" "$fwk13"
    rc=1
fi
# L0-FWK-14: with two ST-Links on the bench (the partner Spin's and the CUT's), OpenOCD with no `adapter serial`
# takes the first it finds, and the campaign flashed the partner (Core-staging#189). cut_stlink.check on stand-in
# probes: two plugged and SPOC_CUT_STLINK unset -> MISSING; set to the partner's -> its chip is not the CUT;
# set to the CUT's -> OK; one probe, unset -> OK; a serial not plugged -> MISSING.
fwk14=$(cd "$repo/tests/common" && python3 - <<'PY'
import cut_stlink as c
CUT, PARTNER = '001E00234D4B500D20373831', '002100323331510D34333834'
chips = {CUT: '5843500300470041', PARTNER: '3435510500220030', None: '5843500300470041'}
cut_usb = '5843500300470041'
cases = [((CUT, PARTNER), None, False, 'SPOC_CUT_STLINK'),
         ((CUT, PARTNER), PARTNER, False, '3435510500220030'),
         ((CUT, PARTNER), CUT, True, CUT),
         ((CUT,), None, True, ''),
         ((CUT,), PARTNER, False, 'not plugged')]
bad = []
for serials, setting, want_ok, want_text in cases:
    ok, text = c.check(list(serials), setting, chips.get, cut_usb)
    if ok != want_ok or want_text not in text:
        bad.append(f'{len(serials)} probe(s), setting {setting}: {ok} {text}')
w = c.usb_serial([0x00470041, 0x58435003])
if w != cut_usb:
    bad.append(f'usb_serial gave {w}')
print('ok' if not bad else '; '.join(bad))
PY
)
if [ "$fwk14" = ok ]; then
    line L0-FWK-14 PASS "the harness names the CUT's ST-Link when two are plugged" "unset or partner's -> MISSING; CUT's -> OK; one probe -> OK" "as expected"
else
    line L0-FWK-14 FAIL "the harness names the CUT's ST-Link when two are plugged" "unset or partner's -> MISSING; CUT's -> OK; one probe -> OK" "$fwk14"
    rc=1
fi

# L0-FWK-15: the partner Spin's ST-Link (#170). Nothing may flash or halt the partner through the CUT's probe, or
# the CUT through the partner's: partner_stlink.check on stand-in probes. No partner on the bench and the setting
# unset -> no partner (ok, None); partner Spin plugged and SPOC_PARTNER_STLINK unset -> MISSING; set to the CUT's
# probe or to a probe that reaches the CUT -> MISSING; set to the partner's -> OK; not plugged -> MISSING.
fwk15=$(cd "$repo/tests/common" && python3 - <<'PY'
import partner_stlink as p
CUT, PARTNER = '001E00234D4B500D20373831', '002100323331510D34333834'
chips = {CUT: '5843500300470041', PARTNER: '3435510500220030'}
cut_usb, partner_usb = '5843500300470041', '3435510500220030'
cases = [((CUT,), None, None, None, 'no partner'),
         ((CUT, PARTNER), None, partner_usb, False, 'SPOC_PARTNER_STLINK unset'),
         ((CUT, PARTNER), CUT, partner_usb, False, 'CUT'),
         ((CUT, PARTNER), PARTNER, partner_usb, True, PARTNER),
         ((CUT, PARTNER), PARTNER, None, True, 'pairing not checked'),
         ((CUT,), PARTNER, None, False, 'not plugged')]
bad = []
for serials, setting, pusb, want_ok, want_text in cases:
    ok, text = p.check(list(serials), setting, chips.get, pusb, cut_usb, CUT)
    if ok != want_ok or want_text not in text:
        bad.append(f'{len(serials)} probe(s), setting {setting}, partner USB {pusb}: {ok} {text}')
# a probe that is not the CUT's serial but reaches the CUT's chip (CUT's probe moved, setting stale)
ok, text = p.check([CUT, PARTNER], PARTNER, {PARTNER: cut_usb}.get, None, cut_usb, None)
if ok is not False or 'reaches the CUT' not in text:
    bad.append(f'probe reaching the CUT: {ok} {text}')
print('ok' if not bad else '; '.join(bad))
PY
)
if [ "$fwk15" = ok ]; then
    line L0-FWK-15 PASS "the harness names the partner's ST-Link and never reaches the CUT through it" "no partner -> none; unset, CUT's or CUT-reaching probe, not plugged -> MISSING; partner's -> OK" "as expected"
else
    line L0-FWK-15 FAIL "the harness names the partner's ST-Link and never reaches the CUT through it" "no partner -> none; unset, CUT's or CUT-reaching probe, not plugged -> MISSING; partner's -> OK" "$fwk15"
    rc=1
fi

exit $rc
