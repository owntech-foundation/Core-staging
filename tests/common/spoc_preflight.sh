#!/usr/bin/env bash
# What the SPOC bench (tests/l0/spoc_cal/README.md) needs, one OK/MISSING line each.
# SPOC_ROLES="mux" skips the CUT, for a test that flashes it itself (its ST-Link: target_preflight.sh).
cd "$(dirname "$0")"
py=python3; [ -x ../../.venv/bin/python ] && py=../../.venv/bin/python
ok() { echo "OK       $1"; }
miss() { echo "MISSING  $1  -> $2"; fail=1; }
$py -c "import serial" 2>/dev/null && ok "pyserial" || miss "pyserial" "pip install pyserial"
for role in ${SPOC_ROLES:-mux cut}; do
  p=$($py -c "from spoc.boards import find; print(find('$role') or '')")
  [ -n "$p" ] && ok "$role Spin shell on $p" || miss "$role Spin (2fe3:0100)" "plug its USB, check it runs Core-${role^^}"
done
# The CUT's ST-Link: with the partner Spin's plugged too, SPOC_CUT_STLINK names it and its chip is the CUT
# (cut_stlink.py, Core-staging#189). Here, in L0-CAL, a MISSING stops the campaign before any test flashes.
line=$($py cut_stlink.py 2>&1 | tail -1)
case "$line" in OK*) ok "${line#OK }" ;; *) rest=${line#MISSING CUT ST-Link: }; miss "CUT ST-Link" "$rest" ;; esac
# The partner Spin's ST-Link (ADR 0018, Core-staging#170): named by SPOC_PARTNER_STLINK, and its chip is the partner,
# not the CUT. A bench with no partner gives a NONE line: pair tests are then BLOCKED, the other tests run.
line=$($py partner_stlink.py 2>&1 | tail -1)
case "$line" in OK*|NONE*) ok "${line#* }" ;; *) rest=${line#MISSING partner ST-Link: }; miss "partner ST-Link" "$rest" ;; esac
tmc=$($py -c "import rigol_mho as r; print(r.scope_path())")
if [ ! -e "$tmc" ]; then miss "scope $tmc" "plug the MHO984 USB"
elif [ ! -w "$tmc" ]; then miss "scope write access" "sudo cp tests/common/udev/99-rigol-usbtmc.rules /etc/udev/rules.d/ && sudo udevadm control --reload, then replug"
else
  idn=$(timeout 40 $py -c "import rigol_mho as r; s=r.RigolScope(r.open_transport()); print(s.idn())" 2>/dev/null)
  [ -n "$idn" ] && ok "scope on $tmc: $idn" || miss "scope answers *IDN?" "replug the scope's USB cable (usbtmc out of step)"
fi
exit ${fail:-0}
