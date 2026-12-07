#!/usr/bin/env python3
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file run.py
## @brief L0-IDP: spin.pwm.setFrequency() while a critical task with data dispatch runs (Core-staging#100,
##        L0 interdependency scope). Characterization: it records today's behaviour before the maintainers decide
##        what it should be (Core-staging#101).
##
## Env IDP (tests/firmware/interdep) is flashed on the CUT: HRTIM at 200 kHz, PWMA running, ADC2 converting pin 35
## once per PWM period. Per case, one boot: createCritical(period, source) + startCritical(true) (the scheduler
## dispatches the data before each run), measure, then setFrequency(f) while the task runs, measure again.
## Measured on-chip over SWD: the task period (runs against uptime), the values per run (pin 35 values the task
## fetches each run: the conversions dispatched since its last run), the HRTIM master period MPER and repetition
## MREP.
##
## Criteria are the contract "a frequency change never silently changes a running critical task": its period stays
## at what createCritical() was given (L0-IDP-03), and every conversion still reaches it (L0-IDP-04). Options R1
## (refuse) and R2 (recompute when exact, refuse otherwise) of #101 meet it; R3 (period counted in PWM periods)
## would change L0-IDP-03. The criteria follow #101's decision.
##
## Expected values from an independent source: the period passed to createCritical(), and conversions per run =
## period x PWM frequency (one conversion per PWM period, RM0440 ADC trigger on each HRTIM period); MPER =
## 32 x 170 MHz / f (RM0440, CKPSC 0).
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
COMMON = os.path.join(HERE, '..', '..', 'common')
sys.path[:0] = [COMMON]
import target_harness as th  # noqa: E402

ENV = 'IDP'
MAGIC = 0x49445031  # "IDP1"
LAYOUT = 1
FIELDS = ['magic', 'layout', 'req_kind', 'req_source', 'req_period_us', 'req_freq_hz', 'req_seq', 'ack_seq', 'rc',
          'runs', 'fetched', 'empty_runs', 'stamp_runs', 'stamp_fetched', 'stamp_ms']
HRTIM, TIM6 = 0, 1
SRC_NAME = {HRTIM: 'source_hrtim', TIM6: 'source_tim6'}
F0 = 200000
F_HRTIM_X32 = 32 * 170_000_000
HRTIM_BASE = 0x40016800
MPER, MREP = HRTIM_BASE + 0x14, HRTIM_BASE + 0x18
CHANNEL_BUFFER = 32  # CHANNELS_BUFFERS_SIZE: a fetch returns at most this many values
# (case, source, task period us, new PWM frequency Hz, what the case probes)
CASES = [('a', HRTIM, 100, 100000, 'new period divides the task period (20 -> 10 PWM periods)'),
         ('b', HRTIM, 100, 300000, 'new period does not divide the task period (3.33 us)'),
         ('c', HRTIM, 1000, 400000, 'task needs 400 PWM periods, beyond the 256 of the repetition counter'),
         ('d', TIM6, 100, 100000, 'TIM6 task, PWM twice slower'),
         ('e', TIM6, 20, 1000000, 'TIM6 task, PWM 5x faster: more conversions per run than the DMA buffer sized at '
                                  'start (4 runs of 4 conversions)')]
TOL_PERIOD = 0.01
TOL_VALUES = 0.05
MEASURE_S = 3.0
SETTLE_S = 0.5
BOOT_TIMEOUT_S = 30.0


def values_checked(period, freq):
    """Values per run can be judged only while one run's conversions fit a channel buffer."""
    return period * freq / 1e6 <= CHANNEL_BUFFER


def criteria():
    for sub, src, p, f, _ in CASES:
        name = SRC_NAME[src]
        yield (f'L0-IDP-02.{sub}', f'{name} {p} us at 200 kHz, before setFrequency: period and values per run',
               f'{p} us ±{TOL_PERIOD:.0%}' + (f', {p * F0 / 1e6:g} values ±{TOL_VALUES:.0%}'
                                               if values_checked(p, F0) else ''))
        yield (f'L0-IDP-03.{sub}', f'{name} {p} us: period after setFrequency({f // 1000} kHz)',
               f'{p} us ±{TOL_PERIOD:.0%}')
        if values_checked(p, f):
            yield (f'L0-IDP-04.{sub}', f'{name} {p} us: every conversion reaches the task after setFrequency('
                   f'{f // 1000} kHz)', f'values per run = measured period x {f // 1000} kHz ±{TOL_VALUES:.0%}')
        yield (f'L0-IDP-05.{sub}', f'{name} {p} us: HRTIM master after setFrequency({f // 1000} kHz)', 'recorded')


def blocked(reason):
    th.line('L0-IDP-01', 'BLOCKED', 'env IDP builds and flashes over the ST-Link', 'pio upload exit 0', reason)
    for cid, what, expected in criteria():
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


def request(addr, seq, timeout=2.0, **fields):
    th.write_words([(addr + 4 * FIELDS.index(k), v) for k, v in fields.items()])
    th.write_word(addr + 4 * FIELDS.index('req_seq'), seq)
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        rep = report(addr)
        if rep and rep['ack_seq'] == seq:
            return rep
        time.sleep(0.05)
    return None


def measure(addr):
    """@return (period us, values per run, runs) from two stamps MEASURE_S apart, or (None, None, 0)."""
    a = report(addr)
    time.sleep(MEASURE_S)
    b = report(addr)
    if not a or not b or b['stamp_runs'] <= a['stamp_runs']:
        return None, None, 0
    runs = b['stamp_runs'] - a['stamp_runs']
    return ((b['stamp_ms'] - a['stamp_ms']) * 1000.0 / runs, (b['stamp_fetched'] - a['stamp_fetched']) / runs, runs)


def near(x, ref, tol):
    return x is not None and abs(x - ref) <= tol * ref


def text(per, vals, runs):
    if per is None:
        return 'no runs'
    return f'{per:.1f} us, {vals:.2f} values per run ({runs} runs in {MEASURE_S:.0f} s)'


def run_case(addr, sub, src, p, f):
    name = SRC_NAME[src]
    ids = [c for c in criteria() if c[0].endswith(f'.{sub}')]
    rep = wait_boot(addr)
    if rep is None:
        for cid, what, expected in ids:
            th.line(cid, 'FAIL', what, expected, 'firmware did not boot')
        return False
    r = request(addr, 1, req_kind=1, req_source=src, req_period_us=p)
    if r is None or r['rc'] != 0:
        got = 'no acknowledgement' if r is None else f"createCritical returned {r['rc']}"
        for cid, what, expected in ids:
            th.line(cid, 'FAIL', what, expected, got)
        return False
    time.sleep(SETTLE_S)
    per0, vals0, runs0 = measure(addr)
    ok0 = near(per0, p, TOL_PERIOD) and (not values_checked(p, F0) or near(vals0, p * F0 / 1e6, TOL_VALUES))
    cid, what, expected = ids[0]
    th.line(cid, th.judge(ok0), what, expected, text(per0, vals0, runs0))

    r = request(addr, 2, req_kind=2, req_freq_hz=f)
    if r is None:
        for cid, what, expected in ids[1:]:
            th.line(cid, 'FAIL', what, expected, 'setFrequency request not acknowledged')
        return False
    time.sleep(SETTLE_S)
    per1, vals1, runs1 = measure(addr)
    regs = th.read_words(MPER, 2) or [None, None]
    mper, mrep = regs
    good = ok0
    for cid, what, expected in ids[1:]:
        kind = cid.split('-')[2].split('.')[0]
        if kind == '03':
            ok = near(per1, p, TOL_PERIOD)
            th.line(cid, th.judge(ok), what, expected, text(per1, vals1, runs1))
        elif kind == '04':
            ref = None if per1 is None else per1 * f / 1e6
            ok = ref is not None and near(vals1, ref, TOL_VALUES)
            got = 'no runs' if per1 is None else (f'{vals1:.2f} values per run, {ref:.2f} conversions per run '
                                                  f'({per1:.1f} us x {f // 1000} kHz)')
            th.line(cid, th.judge(ok), what, expected, got)
        else:
            ok = True
            got = ('registers unread' if mper is None else
                   f'MPER {mper} (32 x 170 MHz / f = {F_HRTIM_X32 // f}), MREP {mrep} (repetition {mrep + 1}'
                   + (f' x {1e6 / f:.2f} us = {(mrep + 1) * 1e6 / f:.1f} us)' if src == HRTIM else ', unused by TIM6)'))
            th.line(cid, 'INFO', what, expected, got)
        good &= ok
    return good


def main():
    if '--run' not in sys.argv and os.environ.get('CORE_TARGET') != '1':
        return blocked('on-target: run tests/run_all.sh --l0 --target (reflashes the CUT)')
    out = os.environ.get('CORE_TEST_OUT') or tempfile.mkdtemp(prefix='target_idp_')
    flash_log = os.path.join(out, 'target_interdep_flash.log')
    rc = th.flash(ENV, flash_log)
    th.line('L0-IDP-01', th.judge(rc == 0), 'env IDP builds and flashes over the ST-Link', 'pio upload exit 0',
            f'exit {rc}, see {os.path.basename(flash_log)}')
    if rc != 0:
        blocked('flash failed')
        return 1
    addr, size = th.symbol(ENV, 'g_idp_report')
    if size != 4 * len(FIELDS):
        sys.exit(f'g_idp_report is {size} bytes, run.py expects {4 * len(FIELDS)}')
    good = True
    for i, (sub, src, p, f, _) in enumerate(CASES):
        if i > 0:
            th.openocd('reset run', check=False)  # one critical task per boot
        good &= run_case(addr, sub, src, p, f)
    return 0 if good else 1


if __name__ == '__main__':
    sys.exit(main())
