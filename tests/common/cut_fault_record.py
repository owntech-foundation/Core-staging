#!/usr/bin/env python3
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file cut_fault_record.py
## @brief Reads, and with --clear erases, the Safety API's latched fault record on the CUT, over the ST-Link.
##
## The Safety API keeps a latched fault in TAMP_BKP0R..BKP9R (safety_supervision.c). These registers survive a
## reset and a reflash, so a fault latched by one module would reach the modules after it, and the next campaign.
## BKP10R..BKP31R belong to the test firmwares (tests/common/README.md, "CUT backup registers"): left alone.
## bench_restore.sh calls it with --clear after it uploads Core-CUT (Core-staging#157).
## @return 0 when the record reads 0 at the end (after --clear: the write was read back); 1 when it does not, or
##         on an SWD error.
##
## @par Usage
##   python3 tests/common/cut_fault_record.py [--clear]
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from target_harness import openocd, TAMP_BKP0R, PWR_CR1, RCC_APB1ENR1  # noqa: E402

N_WORDS = 10                       # BKP0R..BKP9R
BKP_MAGIC = 0x5AFE0000             # upper half of BKP0R when a record is valid (safety_supervision.c)
PWREN, RTCAPBEN, DBP = 1 << 28, 1 << 10, 1 << 8


def session(clear):
    """@brief One OpenOCD session: CUT halted, TAMP clocked and writable; the record before, and after a clear.
    @return (before, after) as lists of N_WORDS ints (after is None without clear), or None on an SWD error."""
    cmds = ['reset halt', f'mmw {RCC_APB1ENR1:#x} {PWREN | RTCAPBEN:#x} 0', f'mmw {PWR_CR1:#x} {DBP:#x} 0',
            f'echo "BEFORE [read_memory {TAMP_BKP0R:#x} 32 {N_WORDS}]"']
    if clear:
        cmds += [f'mww {TAMP_BKP0R:#x} 0 {N_WORDS}', f'echo "AFTER [read_memory {TAMP_BKP0R:#x} 32 {N_WORDS}]"']
    cmds.append('reset run')
    r = openocd(*cmds, check=False)
    out = r.stdout + r.stderr

    def words(tag):
        m = re.search(rf'^{tag} ((?:0x[0-9a-fA-F]+ ?){{{N_WORDS}}})', out, re.M)
        return [int(w, 16) for w in m.group(1).split()] if m else None
    before, after = words('BEFORE'), words('AFTER') if clear else None
    if r.returncode != 0 or before is None or (clear and after is None):
        print(f'cut_fault_record: SWD error: {out.strip()[-600:]}', file=sys.stderr)
        return None
    return before, after


def describe(words):
    if not any(words):
        return 'no fault record'
    kind = 'fault record' if (words[0] & 0xFFFF0000) == BKP_MAGIC else 'non-zero words, not a valid record'
    return f'{kind}: ' + ' '.join(f'BKP{i}R={w:#010x}' for i, w in enumerate(words) if w)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--clear', action='store_true', help='write 0 to BKP0R..BKP9R and read them back')
    a = ap.parse_args()
    s = session(a.clear)
    if s is None:
        return 1
    before, after = s
    if not a.clear:
        print(f'cut_fault_record: {describe(before)}')
        return 0 if not any(before) else 1
    if any(after):
        print(f'cut_fault_record: clear FAILED, still {describe(after)}', file=sys.stderr)
        return 1
    if any(before):
        print(f'cut_fault_record: fault record cleared (was {describe(before)})')
    else:
        print('cut_fault_record: fault record cleared (it was empty)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
