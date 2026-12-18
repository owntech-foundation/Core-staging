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
sys.path[:0] = [COMMON, os.path.join(COMMON, 'spoc')]
import target_harness as th  # noqa: E402

ENV = 'IDP'
MAGIC = 0x49445031  # "IDP1"
LAYOUT = 2
FIELDS = ['magic', 'layout', 'req_kind', 'req_source', 'req_period_us', 'req_freq_hz', 'req_seq', 'ack_seq', 'rc',
          'runs', 'fetched', 'empty_runs', 'stamp_runs', 'stamp_fetched', 'stamp_ms', 'freq_rc', 'period_ns']
SIGNED = ('rc', 'freq_rc')
FREQ_RC_VOID = 127          # setFrequency() returns void (Core before ADR 0019)
NO_GETTER = 0xFFFFFFFF      # no task.getCriticalPeriodUs() (Core before ADR 0019)

HRTIM, TIM6 = 0, 1
SRC_NAME = {HRTIM: 'source_hrtim', TIM6: 'source_tim6'}
F0 = 200000
F_HRTIM_X32 = 32 * 170_000_000  # HRTIM counter clock, CKPSC 0 (RM0440): every frequency here is above its minimum
HRTIM_BASE = 0x40016800
MPER, MREP = HRTIM_BASE + 0x14, HRTIM_BASE + 0x18
CHANNEL_BUFFER = 32  # CHANNELS_BUFFERS_SIZE: a fetch returns at most this many values

# setFrequency() return codes (ADR 0019, PwmHAL.h)
RC_OK, RC_BELOW_MIN, RC_TOLERANCE, RC_REPETITION, RC_BUFFER, RC_CURRENT = 0, -1, -2, -3, -4, -5
RC_NAME = {RC_OK: '0 (done)', RC_BELOW_MIN: '-1 (below the minimum frequency)',
           RC_TOLERANCE: '-2 (task period beyond the tolerance)', RC_REPETITION: '-3 (more than 256 PWM periods)',
           RC_BUFFER: '-4 (a run does not fit the dispatch buffer)', RC_CURRENT: '-5 (a unit in current mode)'}

# One boot each: createCritical(period) at 200 kHz, then setFrequency(f) while the task runs.
# (case, source, task period us, new PWM frequency Hz, expected setFrequency() code, what the case probes)
CASES = [('a', HRTIM, 100, 100000, RC_OK, '10 PWM periods, exact'),
         ('b', HRTIM, 100, 300000, RC_OK, '30 periods of 3.33 us, exact in clock ticks (#175)'),
         ('c', HRTIM, 1000, 400000, RC_REPETITION, '400 PWM periods, beyond the 256 of the repetition counter'),
         ('d', TIM6, 100, 100000, RC_OK, 'TIM6 task, PWM twice slower'),
         ('e', TIM6, 20, 1000000, RC_BUFFER, 'TIM6 task, PWM 5x faster: 20 conversions per run, the DMA buffer '
                                             'sized at start holds 17'),
         ('f', HRTIM, 100, 50000, RC_BELOW_MIN, 'below the timer minimum frequency (about 83 kHz at CKPSC 0)'),
         ('g', HRTIM, 100, 100100, RC_OK, 'a sweep step: 10.01 periods, nearest 10 = 99.9 us'),
         ('h', HRTIM, 10, 130000, RC_TOLERANCE, '1.3 periods: nearest 1 = 7.7 us, 23 % off'),
         ('i', HRTIM, 100, 100000, RC_CURRENT, 'PWMB initialised in current mode (#177)')]
CURRENT_MODE_CASES = {'i'}  # the firmware puts PWMB in current mode before setFrequency
TIMA = HRTIM_BASE + 0x80
PERA, CMP3A = TIMA + 0x14, TIMA + 0x28  # RM0440: timer A period and compare 3 (the ADC trigger)
# One boot each: setFrequency(f), then createCritical(period, source_hrtim) (#175).
# (case, PWM frequency Hz, task period us, createCritical accepts, what the case probes)
CREATE_CASES = [('a', 250000, 100, True, '25 periods of 4 us, exact'),
                ('b', 300000, 100, True, '30 periods of 3.33 us, exact in clock ticks'),
                ('c', 300000, 99, True, '29.7 periods: nearest 30 = 100 us, 1 % off'),
                ('d', 200000, 7, False, '1.4 periods: nearest 1 = 5 us, 29 % off')]
TOL_PERIOD = 0.01
TOL_VALUES = 0.05
MEASURE_S = 3.0
SETTLE_S = 0.5
BOOT_TIMEOUT_S = 30.0


# Scope rows (Core-staging#195): one boot each, task 100 us, setFrequency(200 -> 100 kHz) while the task runs. PWMA's
# PA9 on the direct probe (CH2), the task's PA6 marker (toggled every run) through MUX ch1 to CH1. A pulse trigger
# on CH2 fires on the first high pulse wider than the old ones (2.5 us at 200 kHz, 5 us at 100 kHz).
SCOPE_CASES = [('a', HRTIM, 100, 100000), ('b', TIM6, 100, 100000)]
SCOPE_PIN, SCOPE_WIDTH_S, SCOPE_DIV_S = 'PA6', 3.75e-6, 20e-6
TOL_SCOPE = 0.05             # a period is old or new within 5 %; anything else is mixed
BOUNDARY_LATENCY_S = 20e-6   # the first new period starts at most this long before a marker edge, and not after it:
                             # the task's first instruction toggles PA6 after the scheduler's dispatch (Core-staging#195)


def crossings(t, v, level=1.65, rising=True):
    """Interpolated times where v crosses level (rising, falling or both when rising is None)."""
    out = []
    for i in range(1, len(v)):
        a, b = v[i - 1], v[i]
        up, down = a < level <= b, a >= level > b
        if (rising is None and (up or down)) or (rising is True and up) or (rising is False and down):
            out.append(t[i - 1] + (level - a) * (t[i] - t[i - 1]) / (b - a))
    return out


def scope_verdict(t2, v2, t1, v1, f_old, f_new, start_rising=False):
    """L0-IDP-12/13 from the two screen waveforms. Periods are measured between the edges that start a period: PA9 is
    PWMA's low-side output, so it falls when a period starts (start_rising=False). Between two mid-period edges, the
    interval across a clean change would be half an old period plus half a new one. @return (no_mix_ok,
    boundary_ok, text)."""
    edges = crossings(t2, v2, rising=start_rising)
    T0, T1 = 1.0 / f_old, 1.0 / f_new
    kinds, periods = [], []
    for a, b in zip(edges, edges[1:]):
        p = b - a
        periods.append(p)
        kinds.append('o' if abs(p - T0) <= TOL_SCOPE * T0 else 'n' if abs(p - T1) <= TOL_SCOPE * T1 else 'x')
    seq = ''.join(kinds)
    no_mix = 'x' not in seq and seq.count('o') >= 2 and seq.count('n') >= 2 and 'no' not in seq
    mixed = [f'{p * 1e6:.2f}' for p, k in zip(periods, kinds) if k == 'x']
    text = (f'{seq.count("o")} periods of {T0 * 1e6:.2f} us, then {seq.count("n")} of {T1 * 1e6:.2f} us'
            + (f'; mixed: {", ".join(mixed)} us' if mixed else '') + f' (sequence {seq or "none"})')
    first_new = edges[seq.index('n')] if 'n' in seq else None
    marks = crossings(t1, v1, rising=None)
    if first_new is None or not marks:
        return no_mix, False, text + ('; no marker edge on CH1' if not marks else '')
    d = min(marks, key=lambda m: abs(m - first_new)) - first_new
    boundary = 0.0 <= d <= BOUNDARY_LATENCY_S
    return no_mix, boundary, text + f'; first new period starts {d * 1e6:.2f} us before the nearest task marker edge'


def run_scope_case(addr, scope, sub, src, p, f):
    name = 'HRTIM' if src == HRTIM else 'TIM6'
    w12 = f'{name} task {p} us: every PWM period at the old or the new setting across setFrequency({f // 1000} kHz)'
    e12 = f'periods {pwm_us(F0):.1f} us then {pwm_us(f):.1f} us (±{TOL_SCOPE:.0%}), none between, none old after new'
    w13 = f'{name} task {p} us: the first new PWM period starts at a critical task boundary'
    e13 = f'0 to {BOUNDARY_LATENCY_S * 1e6:g} us before a PA6 marker edge (the task\'s first instruction; runs every {p} us)'

    def both(verdict, got):
        th.line(f'L0-IDP-12.{sub}', verdict, w12, e12, got)
        th.line(f'L0-IDP-13.{sub}', verdict, w13, e13, got)
        return verdict != 'FAIL'

    if wait_boot(addr) is None:
        return both('FAIL', 'firmware did not boot')
    r = request(addr, 1, req_kind=1, req_source=src, req_period_us=p)
    if r is None or r['rc'] != 0:
        return both('FAIL', 'no acknowledgement' if r is None else f"createCritical returned {r['rc']}")
    time.sleep(SETTLE_S)
    scope.set_timebase(SCOPE_DIV_S)
    scope.set_pulse_trigger(2, 1.65, SCOPE_WIDTH_S)
    scope.arm_single()
    time.sleep(1.0)
    early = scope.trigger_status()
    r = request(addr, 2, req_kind=2, req_freq_hz=f)
    status = early
    for _ in range(30):
        status = scope.trigger_status()
        if status.upper().startswith('STOP'):
            break
        time.sleep(0.1)
    if r is None or r['freq_rc'] != 0:
        scope.run()
        return both('FAIL', 'no acknowledgement' if r is None else f"setFrequency returned {r['freq_rc']}")
    if not status.upper().startswith('STOP') or early.upper().startswith('STOP'):
        scope.run()
        return both('BLOCKED', f'scope did not catch the change: status {early!r} before, {status!r} after')
    t2, v2 = scope.waveform(2)
    t1, v1 = scope.waveform(1)
    no_mix, boundary, text = scope_verdict(t2, v2, t1, v1, F0, f)
    scope.run()
    th.line(f'L0-IDP-12.{sub}', th.judge(no_mix), w12, e12, text)
    th.line(f'L0-IDP-13.{sub}', th.judge(boundary), w13, e13, text)
    return no_mix and boundary


def scope_cases(addr):
    """L0-IDP-12/13 on the SPOC scope; BLOCKED without the MUX or the scope. @return False on a FAIL."""
    import rigol_mho
    from spoc import boards
    from mux_controller import MuxController

    def blocked_scope(why):
        for sub, *_ in SCOPE_CASES:
            for n in (12, 13):
                th.line(f'L0-IDP-{n}.{sub}', 'BLOCKED', 'setFrequency on the scope', 'SPOC MUX and scope', why)
        return True

    mux_port = boards.find('mux')
    if not mux_port:
        return blocked_scope('MUX Spin not found (bash tests/common/spoc_preflight.sh)')
    try:
        scope = rigol_mho.RigolScope(rigol_mho.open_transport())
    except Exception as e:  # noqa: BLE001  (no scope on this bench)
        return blocked_scope(f'scope not reachable: {e}')
    for ch in (1, 2):
        scope.setup_channel(ch, scale=1.0, offset=-1.65, probe=10)
    scope.display_only(1, 2)
    scope.set_acquire('NORMal')
    mux = MuxController(mux_port)
    mux.connect()
    good = True
    try:
        mux.disable_all()
        mux.route('ch1', SCOPE_PIN)
        for sub, src, p, f in SCOPE_CASES:
            th.openocd('reset run', check=False)  # one critical task per boot
            good &= run_scope_case(addr, scope, sub, src, p, f)
    finally:
        mux.disable_all()
        mux.close()
        scope.set_edge_trigger(1, 1.65, sweep='AUTO')
        scope.run()
        scope.close()
    return good


def pwm_us(f):
    return 1e6 / f


def mper_expected(f):
    """Master period in counts: 32 x 170 MHz / f, rounded to the nearest (#178)."""
    return (F_HRTIM_X32 + f // 2) // f


def values_checked(period, freq):
    """Values per run can be judged only while one run's conversions fit a channel buffer."""
    return period * freq / 1e6 <= CHANNEL_BUFFER


def keeps_period(p, f):
    return f'within half a PWM period ({pwm_us(f) / 2:.2f} us) of {p} us, +{TOL_PERIOD:.0%} measurement'


def criteria():
    for sub, src, p, f, rc, _ in CASES:
        name = SRC_NAME[src]
        fk = f'{f / 1000:g} kHz'
        yield (f'L0-IDP-02.{sub}', f'{name} {p} us at 200 kHz, before setFrequency: period and values per run',
               f'{p} us ±{TOL_PERIOD:.0%}' + (f', {p * F0 / 1e6:g} values ±{TOL_VALUES:.0%}'
                                               if values_checked(p, F0) else ''))
        yield (f'L0-IDP-03.{sub}', f'{name} {p} us: period after setFrequency({fk})',
               keeps_period(p, f) if rc == RC_OK else f'unchanged: {p} us ±{TOL_PERIOD:.0%} (refused)')
        if values_checked(p, f if rc == RC_OK else F0):
            yield (f'L0-IDP-04.{sub}', f'{name} {p} us: every conversion reaches the task after setFrequency({fk})',
                   f'values per run = measured period x the PWM frequency ±{TOL_VALUES:.0%}')
        yield (f'L0-IDP-05.{sub}', f'{name} {p} us: HRTIM master after setFrequency({fk})', 'recorded')
        yield (f'L0-IDP-06.{sub}', f'{name} {p} us: setFrequency({fk}) return code', RC_NAME[rc])
        if rc != RC_OK:
            yield (f'L0-IDP-07.{sub}', f'{name} {p} us: a refused setFrequency({fk}) changes nothing',
                   f'MPER {mper_expected(F0)} and MREP as before')
        else:
            yield (f'L0-IDP-11.{sub}', f'{name} {p} us: ADC trigger point after setFrequency({fk})',
                   'CMP3 / PER of PWMA as before, ±1 count')
        if rc == RC_OK and src == HRTIM:
            yield (f'L0-IDP-09.{sub}', f'{name}: HRTIM master period after setFrequency({fk})',
                   f'MPER = 32 x 170 MHz / f = {mper_expected(f)} ±1')
        yield (f'L0-IDP-10.{sub}', f'{name} {p} us: task.getCriticalPeriodUs() after setFrequency({fk})',
               f'= measured period ±{TOL_PERIOD:.0%}')
    for sub, f, p, ok, _ in CREATE_CASES:
        fk = f'{f / 1000:g} kHz'
        yield (f'L0-IDP-08.{sub}', f'createCritical({p} us, source_hrtim) at {fk}',
               (f'0, and the period {keeps_period(p, f)}' if ok else 'refused (-1): the task does not start'))
        if ok:
            yield (f'L0-IDP-09.c{sub}', f'HRTIM master period after setFrequency({fk})',
                   f'MPER = 32 x 170 MHz / f = {mper_expected(f)} ±1')


def blocked(reason):
    th.line('L0-IDP-01', 'BLOCKED', 'env IDP builds and flashes over the ST-Link', 'pio upload exit 0', reason)
    for cid, what, expected in criteria():
        th.line(cid, 'BLOCKED', what, expected, reason)
    for sub, *_ in SCOPE_CASES:
        for n in (12, 13):
            th.line(f'L0-IDP-{n}.{sub}', 'BLOCKED', 'setFrequency on the scope', 'SPOC MUX and scope', reason)
    return 0


def report(addr):
    words = th.read_words(addr, len(FIELDS))
    rep = dict(zip(FIELDS, words)) if words else None
    if rep is not None:
        for k in SIGNED:
            if rep[k] >= 1 << 31:
                rep[k] -= 1 << 32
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


def within(per, p, f):
    return per is not None and abs(per - p) <= pwm_us(f) / 2 + TOL_PERIOD * p


def getter_line(cid, what, expected, per, rep):
    g = None if rep is None else rep['period_ns']
    if g is None or g == NO_GETTER:
        th.line(cid, 'FAIL', what, expected, 'no task.getCriticalPeriodUs() in this Core')
        return False
    ok = per is not None and near(per, g / 1000.0, TOL_PERIOD)
    th.line(cid, th.judge(ok), what, expected, f'getter {g / 1000.0:.2f} us, measured ' +
            ('no runs' if per is None else f'{per:.2f} us'))
    return ok


def rc_text(rc):
    return 'returns void' if rc == FREQ_RC_VOID else RC_NAME.get(rc, str(rc))


def run_case(addr, sub, src, p, f, rc_exp):
    ids = {c[0]: c for c in criteria() if c[0].split('.')[-1] == sub and c[0].split('-')[2][:2] != '08'}

    def line(cid_prefix, verdict, got):
        cid = f'{cid_prefix}.{sub}'
        if cid in ids:
            _, what, expected = ids[cid]
            th.line(cid, verdict, what, expected, got)

    def fail_all(got):
        for cid, what, expected in ids.values():
            th.line(cid, 'FAIL', what, expected, got)
        return False

    if wait_boot(addr) is None:
        return fail_all('firmware did not boot')
    r = request(addr, 1, req_kind=1, req_source=src, req_period_us=p)
    if r is None or r['rc'] != 0:
        return fail_all('no acknowledgement' if r is None else f"createCritical returned {r['rc']}")
    time.sleep(SETTLE_S)
    per0, vals0, runs0 = measure(addr)
    ok0 = near(per0, p, TOL_PERIOD) and (not values_checked(p, F0) or near(vals0, p * F0 / 1e6, TOL_VALUES))
    line('L0-IDP-02', th.judge(ok0), text(per0, vals0, runs0))
    regs0 = th.read_words(MPER, 2) or [None, None]
    if sub in CURRENT_MODE_CASES:
        request(addr, 2, req_kind=3)
    trig0 = th.read_words(PERA, 1), th.read_words(CMP3A, 1)
    r = request(addr, 3 if sub in CURRENT_MODE_CASES else 2, req_kind=2, req_freq_hz=f)
    if r is None:
        for cid, what, expected in ids.values():
            if not cid.startswith('L0-IDP-02'):
                th.line(cid, 'FAIL', what, expected, 'setFrequency request not acknowledged')
        return False
    time.sleep(SETTLE_S)
    per1, vals1, runs1 = measure(addr)
    rep1 = report(addr)
    mper, mrep = th.read_words(MPER, 2) or [None, None]
    good = ok0
    # the frequency the PWM runs at: the new one when accepted, 200 kHz when refused
    f_run = f if rc_exp == RC_OK else F0

    ok = within(per1, p, f) if rc_exp == RC_OK else near(per1, p, TOL_PERIOD)
    line('L0-IDP-03', th.judge(ok), text(per1, vals1, runs1))
    good &= ok
    if f'L0-IDP-04.{sub}' in ids:
        ref = None if per1 is None else per1 * f_run / 1e6
        # the PWM really runs at the master period read back (#178), not at f exactly
        if mper:
            ref = None if per1 is None else per1 * F_HRTIM_X32 / mper / 1e6
        ok = ref is not None and near(vals1, ref, TOL_VALUES)
        line('L0-IDP-04', th.judge(ok), 'no runs' if per1 is None else
             f'{vals1:.2f} values per run, {ref:.2f} conversions per run')
        good &= ok
    line('L0-IDP-05', 'INFO', 'registers unread' if mper is None else
         f'MPER {mper}, MREP {mrep} (repetition {mrep + 1}' +
         (f' x {mper / F_HRTIM_X32 * 1e6:.3f} us = {(mrep + 1) * mper / F_HRTIM_X32 * 1e6:.2f} us)'
          if src == HRTIM else ', unused by TIM6)'))
    frc = None if rep1 is None else rep1['freq_rc']
    ok = frc == rc_exp
    line('L0-IDP-06', th.judge(ok), 'report unread' if frc is None else rc_text(frc))
    good &= ok
    if f'L0-IDP-07.{sub}' in ids:
        ok = mper is not None and [mper, mrep] == list(regs0)
        line('L0-IDP-07', th.judge(ok), f'MPER {regs0[0]} -> {mper}, MREP {regs0[1]} -> {mrep}')
        good &= ok
    if f'L0-IDP-11.{sub}' in ids:
        per_a = (th.read_words(PERA, 1) or [None])[0]
        cmp_a = (th.read_words(CMP3A, 1) or [None])[0]
        p0 = (trig0[0] or [None])[0]
        c0 = (trig0[1] or [None])[0]
        if None in (per_a, cmp_a, p0, c0) or p0 == 0:
            line('L0-IDP-11', 'FAIL', 'registers unread')
            good = False
        else:
            want = c0 * per_a / p0
            ok = abs(cmp_a - want) <= 1
            line('L0-IDP-11', th.judge(ok), f'PER {p0} -> {per_a}, CMP3 {c0} -> {cmp_a} (same place: {want:.1f})')
            good &= ok
    if f'L0-IDP-09.{sub}' in ids:
        ok = mper is not None and abs(mper - mper_expected(f)) <= 1
        line('L0-IDP-09', th.judge(ok), f'MPER {mper}')
        good &= ok
    cid = f'L0-IDP-10.{sub}'
    good &= getter_line(cid, ids[cid][1], ids[cid][2], per1, rep1)
    return good


def run_create_case(addr, sub, f, p, accept):
    cid = f'L0-IDP-08.{sub}'
    _, what, expected = next(c for c in criteria() if c[0] == cid)
    mcid = f'L0-IDP-09.c{sub}'
    mc = next((c for c in criteria() if c[0] == mcid), None)
    if wait_boot(addr) is None:
        th.line(cid, 'FAIL', what, expected, 'firmware did not boot')
        return False
    request(addr, 1, req_kind=2, req_freq_hz=f)
    mper = (th.read_words(MPER, 1) or [None])[0]
    good = True
    if mc:
        ok = mper is not None and abs(mper - mper_expected(f)) <= 1
        th.line(mcid, th.judge(ok), mc[1], mc[2], f'MPER {mper}')
        good &= ok
    r = request(addr, 2, req_kind=1, req_source=HRTIM, req_period_us=p)
    if r is None:
        th.line(cid, 'FAIL', what, expected, 'no acknowledgement')
        return False
    rc = r['rc']
    if not accept:
        ok = rc != 0
        th.line(cid, th.judge(ok), what, expected, f'createCritical returned {rc}')
        return good and ok
    per = None
    if rc == 0:
        time.sleep(SETTLE_S)
        per, vals, runs = measure(addr)
    ok = rc == 0 and within(per, p, f)
    got = f'createCritical returned {rc}' + ('' if rc != 0 else f', {text(per, vals, runs)}')
    th.line(cid, th.judge(ok), what, expected, got)
    return good and ok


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
    first = True
    for sub, src, p, f, rc, _ in CASES:
        if not first:
            th.openocd('reset run', check=False)  # one critical task per boot
        first = False
        good &= run_case(addr, sub, src, p, f, rc)
    for sub, f, p, accept, _ in CREATE_CASES:
        th.openocd('reset run', check=False)
        good &= run_create_case(addr, sub, f, p, accept)
    good &= scope_cases(addr)
    return 0 if good else 1


if __name__ == '__main__':
    sys.exit(main())
