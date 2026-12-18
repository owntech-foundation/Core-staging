#!/usr/bin/env bash
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file partner_restore.sh
## @brief Puts the partner Spin in its rest state: it runs Core-Partner, every header pin high-Z.
##
## Core-Partner lives in this repository (tests/firmware/partner, env PARTNER, ADR 0018), unlike Core-CUT. This
## script builds it, programs it over the partner's own ST-Link (spoc_partner.cfg, $SPOC_PARTNER_STLINK; it never
## falls back to another probe), checks first that this probe reaches the partner and not the CUT
## (partner_stlink.py), then checks that the partner answers as Core-Partner with no header pin out of analog mode.
## Run it after a session that left the partner halted or on another firmware (Core-staging#170).
## @return 0 when the partner answers as Core-Partner, released; 1 otherwise; 2 when the bench has no partner.
##
## @par Usage
##   SPOC_PARTNER_STLINK=002100323331510D34333834 SPOC_CUT_STLINK=001E00234D4B500D20373831 \
##       bash tests/common/partner_restore.sh
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
PIO=${PIO:-$HOME/.platformio/penv/bin/pio}
py=python3; [ -x "$repo/.venv/bin/python" ] && py="$repo/.venv/bin/python"
. "$here/bench_lock.sh"
bench_lock "tests/common/partner_restore.sh" || exit 1
line=$(cd "$here" && "$py" partner_stlink.py | tail -1)
echo "partner_restore: $line"
case "$line" in
    OK*) ;;
    NONE*) exit 2 ;;
    *) exit 1 ;;
esac
# The envs' pre-scripts rewrite tracked files (the board lines of zephyr/CMakeLists.txt, the console line of
# spin.dts): put them back after the build, as target_harness.flash does.
dts="$repo/zephyr/boards/owntech/spin/spin.dts"
dts_before=$(mktemp)
cp "$dts" "$dts_before"
mkdir -p "$repo/.pio/build/PARTNER/Kconfig"
(cd "$repo" && "$PIO" run -e PARTNER)
rc=$?
(cd "$repo" && python3 tools/restore_board_lines.py)
cmp -s "$dts" "$dts_before" || cp "$dts_before" "$dts"
rm -f "$dts_before"
if [ $rc -ne 0 ]; then
    echo "partner_restore: the build of env PARTNER failed" >&2
    exit 1
fi
ocd=$(python3 "$here/openocd_dir.py")
if ! "$ocd/bin/openocd" -d1 -s "$ocd/openocd/scripts" -f "$here/spoc_partner.cfg" \
        -c "program $repo/.pio/build/PARTNER/firmware.mcuboot.bin 0x8047800 verify reset exit"; then
    echo "partner_restore: programming the partner failed" >&2
    exit 1
fi
# After the upload the partner resets and its USB enumerates again: give it up to ~30 s, then release every pin.
for _ in 1 2 3 4 5 6 7 8 9 10; do
    sleep 3
    out=$(cd "$here" && "$py" -c "
from spoc.boards import find
from spoc.partner import Partner
port = find('partner', tries=1)
if port:
    with Partner(port) as p:
        print('released', p.release())
" 2>&1 | tail -1)
    case "$out" in released*) break ;; esac
done
if [ "$out" != "released 0" ]; then
    echo "partner_restore: the partner does not answer as Core-Partner with every pin high-Z ($out)" >&2
    exit 1
fi
echo "partner_restore: partner on Core-Partner, every header pin high-Z"
