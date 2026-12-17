#!/usr/bin/env bash
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file bench_restore.sh
## @brief Puts the SPOC bench back in its rest state: the CUT runs Core-CUT again.
##
## On-target tests (those marked "## @flashes-cut") leave their own firmware on the CUT, and the SPOC tests
## need Core-CUT. Core-CUT lives in the private SPOC_Software repository (branch Core-CUT), so the bench host
## keeps a checkout of it and names it in $SPOC_CUT_DIR. This script builds it (PlatformIO env
## STLink), uploads it over the CUT's ST-Link (spoc_cut.cfg, $SPOC_CUT_STLINK), clears the Safety API's latched fault record (TAMP_BKP0R..BKP9R, cut_fault_record.py: these
## registers survive the reflash), then checks that the CUT's ThingSet shell answers as Core-CUT. The SPOC bench
## runner calls it before and after every campaign; run it by hand after a session that reflashed the CUT.
## @return 0 when the record is clear and the CUT answers as Core-CUT; 1 otherwise; 2 when $SPOC_CUT_DIR is not
##         set up.
##
## @par Usage
##   SPOC_CUT_DIR=~/code/SPOC_Software bash tests/common/bench_restore.sh
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
PIO=${PIO:-$HOME/.platformio/penv/bin/pio}
cut=${SPOC_CUT_DIR:-}
if [ -z "$cut" ] || [ ! -f "$cut/platformio.ini" ]; then
    echo "bench_restore: SPOC_CUT_DIR must name a checkout of SPOC_Software, branch Core-CUT (now '${cut}')" >&2
    exit 2
fi
. "$here/bench_lock.sh"
bench_lock "tests/common/bench_restore.sh" || exit 1
echo "bench_restore: uploading Core-CUT ($(git -C "$cut" rev-parse --short HEAD 2>/dev/null || echo '?')) over the ST-Link"
# Core-CUT's env STLink builds the image; the upload goes through spoc_cut.cfg, not `pio -t upload`, so that it
# reaches the probe named by $SPOC_CUT_STLINK when the partner Spin's ST-Link is plugged too (Core-staging#189).
ocd=$(python3 "$here/openocd_dir.py")
upload() {
    mkdir -p "$cut/.pio/build/STLink/Kconfig"
    "$PIO" run -d "$cut" -e STLink &&
        "$ocd/bin/openocd" -d1 -s "$ocd/openocd/scripts" -f "$here/spoc_cut.cfg" \
            -c "program $cut/.pio/build/STLink/firmware.mcuboot.bin 0x8047800 verify reset exit"
}
if ! upload; then
    # An interrupted build (a full disk, a killed job) leaves the incremental build inconsistent, and every later
    # restore then fails the same way: retry once from a clean build.
    echo "bench_restore: upload failed; retrying from a clean build of Core-CUT" >&2
    rm -rf "$cut/.pio/build/STLink"
    if ! upload; then
        echo "bench_restore: upload failed again" >&2
        exit 1
    fi
fi
py=python3; [ -x "$here/../../.venv/bin/python" ] && py="$here/../../.venv/bin/python"
# A fault latched by the last test firmware stays in the backup registers through the upload (Core-staging#157).
if ! "$py" "$here/cut_fault_record.py" --clear; then
    echo "bench_restore: the Safety API fault record on the CUT is not clear" >&2
    exit 1
fi
# After the upload the CUT resets and its USB enumerates again: give it up to ~30 s.
port=
for _ in 1 2 3 4 5 6; do
    sleep 3
    port=$(cd "$here" && "$py" -c "from spoc.boards import find; print(find('cut') or '')")
    [ -n "$port" ] && break
done
if [ -z "$port" ]; then
    echo "bench_restore: the CUT does not answer as Core-CUT after the upload" >&2
    exit 1
fi
echo "bench_restore: CUT on Core-CUT, shell on $port"
