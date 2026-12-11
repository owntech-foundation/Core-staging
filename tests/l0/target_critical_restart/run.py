#!/usr/bin/env python3
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file run.py
## @brief L0-CTR: env CTR (tests/firmware/critical_restart) is flashed on the CUT; a critical task that is stopped,
##        defined again with another period and restarted must run at the new period, and the board must keep
##        running, on TIM6 and on HRTIM.
##
## TIM6's interrupt line is connected with irq_connect_dynamic() each time the task is defined. stopCritical() stops
## the timer but leaves the line enabled, and Zephyr asserts that a line is disabled before it is connected: the
## second createCritical() on TIM6 ended in a kernel panic (CONFIG_ASSERT=y), and the board halted. HRTIM connects
## its interrupt statically and is the control case. One boot per source; every measurement is on-chip (run
## counter and uptime read over SWD), so the test needs only the ST-Link.
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
COMMON = os.path.join(HERE, '..', '..', 'common')
sys.path[:0] = [COMMON]
import target_harness as th  # noqa: E402

ENV = 'CTR'
MAGIC = 0x43545231  # "CTR1"
LAYOUT = 1
FIELDS = ['magic', 'layout', 'req_cmd', 'req_source', 'req_period_us', 'req_seq', 'ack_seq', 'rc', 'runs',
          'stamp_runs', 'stamp_ms']
CREATE, START, STOP = 1, 2, 3
HRTIM, TIM6 = 0, 1
# (case, source, name, first period, period after the restart); HRTIM periods are multiples of 5 us (200 kHz).
CASES = [('a', TIM6, 'source_tim6', 1000, 500),
         ('b', HRTIM, 'source_hrtim', 100, 200)]
TOL = 0.01
MEASURE_S = 2.0
STOPPED_S = 1.0
BOOT_TIMEOUT_S = 30.0


def criteria(sub, name, p1, p2):
    yield f'L0-CTR-02.{sub}', f'createCritical({p1} us, {name}) is accepted', 'returns 0'
    yield f'L0-CTR-03.{sub}', f'{name} task period on-chip, first definition ({p1} us)', f'{p1} us ±{TOL:.0%}'
    yield f'L0-CTR-04.{sub}', f'{name} task does not run after stopCritical()', f'0 runs in {STOPPED_S:.0f} s'
    yield (f'L0-CTR-05.{sub}', f'createCritical({p2} us, {name}) after stopCritical() is accepted',
           'acknowledged, returns 0')
    yield f'L0-CTR-06.{sub}', f'{name} task period on-chip after the restart ({p2} us)', f'{p2} us ±{TOL:.0%}'
    yield f'L0-CTR-07.{sub}', f'board still running after the {name} restart', 'uptime stamp advances'


def all_criteria():
    for sub, _, name, p1, p2 in CASES:
        yield from criteria(sub, name, p1, p2)


def blocked(reason):
    th.line('L0-CTR-01', 'BLOCKED', 'env CTR builds and flashes over the ST-Link', 'pio upload exit 0', reason)
    for cid, what, expected in all_criteria():
        th.line(cid, 'BLOCKED', what, expected, reason)
    return 0


def report(addr):
    words = th.read_words(addr, len(FIELDS))
    rep = dict(zip(FIELDS, words)) if words else None
    if rep is not None and rep['rc'] >= 1 << 31:
        rep['rc'] -= 1 << 32
    return rep


def wait_boot(addr):
    t0 = time.monotonic()
    while time.monotonic() - t0 < BOOT_TIMEOUT_S:
        rep = report(addr)
        # After a reset RAM still holds the previous boot until startup clears it: a fresh boot has both
        # sequence counters at 0.
        if rep and rep['magic'] == MAGIC and rep['layout'] == LAYOUT and rep['req_seq'] == 0 and rep['ack_seq'] == 0:
            return rep
        time.sleep(0.5)
    return None


def request(addr, cmd, source, period, seq, timeout=2.0):
    th.write_word(addr + 4 * FIELDS.index('req_cmd'), cmd)
    th.write_word(addr + 4 * FIELDS.index('req_source'), source)
    th.write_word(addr + 4 * FIELDS.index('req_period_us'), period)
    th.write_word(addr + 4 * FIELDS.index('req_seq'), seq)
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        rep = report(addr)
        if rep and rep['ack_seq'] == seq:
            return rep
        time.sleep(0.05)
    return None


def on_chip(addr, seconds):
    """@return (period in us or None, runs, uptime advance in ms) between two reads `seconds` apart."""
    a = report(addr)
    time.sleep(seconds)
    b = report(addr)
    if not a or not b:
        return None, 0, 0
    runs = (b['stamp_runs'] - a['stamp_runs']) & 0xFFFFFFFF
    ms = (b['stamp_ms'] - a['stamp_ms']) & 0xFFFFFFFF
    return (ms * 1000.0 / runs if runs and ms else None), runs, ms


def emit(c, verdict, measured):
    th.line(c[0], verdict, c[1], c[2], measured)


def period_line(c, addr, p):
    per, runs, ms = on_chip(addr, MEASURE_S)
    ok = per is not None and abs(per - p) <= TOL * p
    emit(c, th.judge(ok), 'no runs' if per is None else f'{per:.1f} us ({runs} runs in {ms} ms)')
    return ok


def run_case(addr, sub, source, name, p1, p2):
    crit = list(criteria(sub, name, p1, p2))
    if wait_boot(addr) is None:
        for cid, what, expected in crit:
            th.line(cid, 'FAIL', what, expected, 'firmware did not boot')
        return False
    good = True

    r = request(addr, CREATE, source, p1, 1)
    ok = r is not None and r['rc'] == 0
    emit(crit[0], th.judge(ok), 'no acknowledgement' if r is None else f"returns {r['rc']}")
    good &= ok
    request(addr, START, source, 0, 2)
    good &= period_line(crit[1], addr, p1)

    request(addr, STOP, source, 0, 3)
    _, runs, _ = on_chip(addr, STOPPED_S)
    ok = runs == 0
    emit(crit[2], th.judge(ok), f'{runs} runs')
    good &= ok

    r = request(addr, CREATE, source, p2, 4)
    ok = r is not None and r['rc'] == 0
    emit(crit[3], th.judge(ok),
         'no acknowledgement (background task stopped: fatal error?)' if r is None else f"returns {r['rc']}")
    good &= ok
    if ok:
        request(addr, START, source, 0, 5)
        good &= period_line(crit[4], addr, p2)
    else:
        emit(crit[4], 'FAIL', 'not restarted')
        good = False

    _, _, ms = on_chip(addr, 1.5)
    ok = ms >= 1000
    emit(crit[5], th.judge(ok),
         f'+{ms} ms in 1.5 s' if ok else f'+{ms} ms in 1.5 s: the board halted')
    good &= ok
    request(addr, STOP, source, 0, 6, timeout=0.5)
    return good


def main():
    if '--run' not in sys.argv and os.environ.get('CORE_TARGET') != '1':
        return blocked('on-target: run tests/run_all.sh --l0 --target (reflashes the CUT)')
    out = os.environ.get('CORE_TEST_OUT') or tempfile.mkdtemp(prefix='target_ctr_')
    flash_log = os.path.join(out, 'target_critical_restart_flash.log')
    rc = th.flash(ENV, flash_log)
    th.line('L0-CTR-01', th.judge(rc == 0), 'env CTR builds and flashes over the ST-Link', 'pio upload exit 0',
            f'exit {rc}, see {os.path.basename(flash_log)}')
    if rc != 0:
        blocked('flash failed')
        return 1
    addr, size = th.symbol(ENV, 'g_ctr_report')
    if size != 4 * len(FIELDS):
        sys.exit(f'g_ctr_report is {size} bytes, run.py expects {4 * len(FIELDS)}')
    good = True
    for i, (sub, source, name, p1, p2) in enumerate(CASES):
        if i > 0:
            th.openocd('reset run', check=False)  # one source per boot
        good &= run_case(addr, sub, source, name, p1, p2)
    return 0 if good else 1


if __name__ == '__main__':
    sys.exit(main())
