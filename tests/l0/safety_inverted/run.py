#!/usr/bin/env python3
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file run.py
## @brief L0-INV: a sensor whose counts fall as the value rises, on the comparator path of a bare Spin (ADR 0009
##        amended 2026-11-26, issue luizvilla/Core#43). Builds and flashes env SAFETY_INV over the ST-Link, checks
##        the build's allocation, then drives the firmware's cases over SWD.
##
## @par Usage
##   python3 tests/l0/safety_inverted/run.py --out DIR [--no-flash]
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'common'))
import target_harness as th  # noqa: E402

ENV = 'SAFETY_INV'
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
FIELDS = ['magic', 'layout', 'boot_count', 'ack', 'busy', 'latched_at_boot', 'pending'] + [f'r{i}' for i in range(16)]
# TRIP_LOW clears its own fault before it returns; TIGHTEN runs last (it changes I1_LOW's threshold).
CASES = [('CLEAR', 0), ('CONFIG', 1), ('TRIP_LOW', 2), ('TIGHTEN', 3)]
# Expected values, worked by hand from app.overlay (gain -0.005, offset +10; value = counts * gain + offset):
#   low -7 A  -> (10 + 7) / 0.005 = 3400 counts      high 11 A -> (10 - 11) / 0.005 = -200, clamped to 0
#   tighten low to -5 A -> 3000 counts (accepted); then -6 A -> 3200 counts (looser, refused)
DAC_LOW = 3400
BACKUP_TOP = 3441   # the watchdog backs up the 3400 comparator 41 counts looser (#43)
DAC_TIGHT = 3000


def s8(x):
    return x - 256 if x > 127 else x


def manifest_checks(man):
    """L0-INV-01: the build allocated I1_LOW's bounds swapped (from the build's protection manifest)."""
    lim = next((l for l in man.get('limits', []) if l['sensor'] == 'I1_LOW'), None)
    if lim is None:
        th.line('L0-INV-01.a', 'FAIL', 'I1_LOW in the build manifest', 'present', 'absent')
        return
    lo, hi = lim['paths'].get('low') or {}, lim['paths'].get('high') or {}
    th.line('L0-INV-01.a', th.judge(lo.get('kind') == 'comparator' and lo.get('comp') == 1
                                    and lo.get('polarity') == 'non-inverted' and lo.get('dac_code') == DAC_LOW),
            'Low bound (-7 A) on COMP1, non-inverted (counts rise as the value falls), DAC from the negative gain',
            f'comparator COMP1, non-inverted, DAC {DAC_LOW}',
            f"{lo.get('kind')} COMP{lo.get('comp')}, {lo.get('polarity')}, DAC {lo.get('dac_code')}")
    th.line('L0-INV-01.b', th.judge(hi.get('kind') == 'adc_watchdog'
                                    and (hi.get('counts_low'), hi.get('counts_high')) == (0, BACKUP_TOP)),
            'High bound (11 A) on an ADC watchdog: window 0..3441 (11 A clamps to 0; at the top it backs up the -7 A comparator, 41 counts looser)',
            'adc_watchdog, window 0..3441', f"{hi.get('kind')}, window {hi.get('counts_low')}..{hi.get('counts_high')}")
    th.line('L0-INV-01.c', th.judge(lim.get('inverted') is True), 'The manifest marks I1_LOW inverted',
            'inverted', str(lim.get('inverted')))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out', required=True)
    ap.add_argument('--no-flash', action='store_true')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    if not a.no_flash:
        print(f'== build and flash env {ENV}', flush=True)
        rc = th.flash(ENV, os.path.join(a.out, 'build.txt'))
        if rc != 0:
            th.line('L0-INV-00', th.flash_verdict(rc), 'SAFETY_INV build or flash', 'exit 0', th.flash_result(rc, os.path.join(a.out, 'build.txt')))
            return 1
    man_path = os.path.join(REPO, '.pio', 'build', ENV, 'zephyr', 'safety', 'protection-manifest.json')
    man = json.load(open(man_path)) if os.path.exists(man_path) else {}
    manifest_checks(man)

    p = th.Protocol(ENV, 'g_safety_inv_report', 'g_safety_inv_cmd', FIELDS, 0x31564E49)
    th.openocd('reset run', check=False)
    log = {'cases': []}
    rep = None
    for name, code in CASES:
        rep, entry = p.run(name, code)
        log['cases'].append(entry)
        if name == 'TRIP_LOW':
            log['trip'] = rep['r4']
    r = [rep[f'r{i}'] for i in range(16)]
    log['results'] = r
    J, L = th.judge, th.line
    ok = all(c['status'] == 'acknowledged' for c in log['cases'])
    L('L0-INV-00', J(ok), 'Every case acknowledged over SWD', 'all acknowledged',
      ', '.join(f"{c['case']} {c['status']}" for c in log['cases']))

    # L0-INV-02 configuration on the chip (each case writes its own result words)
    armed, fmask, ntrips = r[0] & 1, (r[0] >> 8) & 0x3F, (r[0] >> 16) & 0xFF
    L('L0-INV-02.a', J(armed and (fmask & 0b11000) == 0b11000 and ntrips == 2),
      'Comparator trips armed on FLT4 (I1_LOW low bound) and FLT5 (I2_LOW high bound)', 'armed, FLT4+FLT5, 2 trips',
      f'armed {armed}, mask {fmask:06b}, {ntrips} trips')
    csr, dac = r[1], r[2]
    good = (csr & 1) and (csr >> 31) and ((csr >> 8) & 1) == 0 and ((csr >> 4) & 7) == 4 and not (csr >> 15) & 1 \
        and dac == DAC_LOW
    L('L0-INV-02.b', J(good), 'COMP1 enabled and locked on PA1 against DAC3_CH1, DAC at the -7 A count',
      f'EN, LOCK, INPSEL 0, INMSEL 4, POL 0, DAC {DAC_LOW}', f'CSR {csr:#010x}, DAC {dac}')
    f4 = (r[3] >> 24) & 0xFF
    fld = dict(E=f4 & 1, P=(f4 >> 1) & 1, SRC0=(f4 >> 2) & 1, F=(f4 >> 3) & 0xF, LCK=(f4 >> 7) & 1)
    L('L0-INV-02.c', J(fld == dict(E=1, P=1, SRC0=1, F=8, LCK=1)),
      'FLT4 active high: the low bound of an inverted sensor trips on rising counts', 'E=1 P=1 SRC=01 F=1000 LCK=1',
      str(fld))

    # L0-INV-03 trip on the value falling below the low limit (counts rising past 3400)
    t = log.get('trip', 0)
    L('L0-INV-03', J((t & 0x3F) == 0x3F and (t >> 16) & 0b1000),
      'PA1 stepped to 3.3 V (-10.5 A): FLT4 trips, TRIP latched, PWM refused, clear refused while beyond, '
      'accepted once back, PWM back', 'all six, FLT4 among the tripped inputs',
      f'flags {t & 0x3F:06b}, tripped {(t >> 16) & 0x3F:06b}')

    # L0-INV-04 tighten-only follows the count direction, not the bound
    tg = r[5]
    rc1, rc2, code = s8(tg & 0xFF), s8((tg >> 8) & 0xFF), (tg >> 16) & 0xFFF
    L('L0-INV-04', J(rc1 == 0 and rc2 == -1 and code == DAC_TIGHT),
      'setTripThreshold(I1_LOW, -5, 11) tightens the low bound to DAC 3000 (a lower code); then -6 A (looser, '
      'DAC 3200) is refused', f'rc 0, rc -1, DAC {DAC_TIGHT}', f'rc {rc1}, rc {rc2}, DAC {code}')

    with open(os.path.join(a.out, 'report.json'), 'w') as f:
        json.dump(log, f, indent=1)
    th.write_target_manifest(
        a.out, 'L0-INV · Sensor whose counts fall as the value rises, on the Spin',
        'Checks that a sensor with a negative gain gets its bounds swapped by the build, that its comparator trips '
        'on the right side and that run-time tightening follows the count direction (ADR 0009 amended 2026-11-26, '
        'issue luizvilla/Core#43).',
        ['L0-INV-'],
        [['Board', 'Bare Spin with the Twist 1.4.1 devicetree and tests/firmware/safety_inverted/app.overlay: I1_LOW '
                   'on PA1 at gain -0.005, offset +10; comparator on its low bound (-7 A = DAC 3400, COMP1/DAC3_CH1 '
                   '-> FLT4); high bound 11 A on an ADC watchdog'],
         ['Stimulus', 'the firmware steps the floating PA1 to 3.3 V (4095 counts = -10.5 A); test code only'],
         ['Not covered here', 'the high-bound comparator of an inverted sensor (inverted polarity): a floating pin '
                              'reads the maximum value and would trip at arming. It runs on the SPOC bench, '
                              'L0-TRP with --board=inverted']],
        ENV, 'supervision')
    print('The board now runs the SAFETY_INV test firmware: flash env USB before any bench session.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
