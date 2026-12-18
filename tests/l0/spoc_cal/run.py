#!/usr/bin/env python3
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file run.py
## @brief L0-CAL: SPOC bench calibration at the start of a campaign (first written for luizvilla/Core#26).
##
## The CUT (Core-CUT) drives PA8, PA9 and PB12 at 1 kHz, 0.5. CH1 and CH4 read PA8 through the MUX (Core-MUX, branch
## mux-injector), CH2 and CH3 are direct probes on PA9 and PB12 (Core-staging#16, #74). First the bench state: both TP
## wires in, each probe on its pin, each probe's edge clean (ground spring seated); anything wrong is BLOCKED and
## nothing else is judged. Then per channel: compensation (from the waveform, the trim check), then the scope's own
## FREQuency, PDUTy, VTOP and VBASe (median of 5, with spread: the cable check). CH1 -> CH4:
## the delay between 50 % crossings on stopped single captures at 20 ns/div (skew, information only: the scope's
## RRDelay/FFDelay were not usable on this bench). Gain and skew are recorded in
## calibration.json for the campaign. Prints one result line per criterion (@@ format) and writes the test-case
## folder (target_manifest.json, report.json, calibration.json).
##
## @par Usage
##   .venv/bin/python tests/l0/spoc_cal/run.py --out DIR
import argparse
import json
import os
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, HERE)
import trim  # noqa: E402
from trim import rigol_mho, boards, probes, waveform, MuxController  # noqa: E402
from spoc import CUT_FW, MUX_FW  # noqa: E402
sys.path.insert(0, os.path.join(REPO, 'tests', 'common'))
import cut_stlink  # noqa: E402
import partner_stlink  # noqa: E402
CHANNELS = trim.CHANNELS
F_NOM, D_NOM, V_HIGH = 1000.0, 0.5, 3.3
F_TOL, D_TOL = 0.001, 0.005          # frequency ±0.1 %, duty ±0.005 (median and spread)
AMP_TOL, LEVEL_SPREAD = 0.05, 0.05   # amplitude ±5 % of 3.3 V; VTOP/VBASe spread <= 50 mV
N = 5


REPORTED = set()  # criteria reported so far (L0-CAL-nn)


def line(cid, verdict, what, expected, measured):
    REPORTED.add(cid.split('.')[0])
    print(f'@@\t{cid}\t{verdict}\t{what}\t{expected}\t{measured}', flush=True)


def judge(ok):
    return 'PASS' if ok else 'FAIL'


RETRIES = 3   # an invalid reading is measured again up to 3 times (decision of 2026-12-03, Core-staging#13 and #90)

INVALID = f'invalid after {RETRIES} retries'


def retried(measure, retries=RETRIES):
    """Calls measure() until it gives a value (not None), at most 1 + retries times. @return (value or None, retries
    used). A scope that answers invalid now and then does not fail the calibration; one that stays invalid blocks it."""
    value = measure()
    used = 0
    while value is None and used < retries:
        used += 1
        value = measure()
    return value, used


def verdict(value, ok):
    """PASS or FAIL on a valid value; BLOCKED when the value is still invalid after the retries (the bench cannot be
    trusted, and a BLOCKED L0-CAL stops the campaign as a FAIL does)."""
    return 'BLOCKED' if value is None else judge(ok)


def retries_text(n):
    return f'; retried {n} time{"s" if n > 1 else ""}' if n else ''


class BenchState(Exception):
    """The bench is not wired as L0-CAL needs it: (criterion, what is wrong)."""


def sees(scope, ch):
    """True when the channel shows a switching signal of at least 2.5 V (fresh capture, auto trigger)."""
    scope.set_edge_trigger(ch, 1.65, sweep='AUTO')
    scope.single()
    return waveform.is_switching(scope.waveform(ch)[1], 2.5)


def bench_state(scope, mux, cut):
    """L0-CAL-09..11 (Core-staging#74). @return {wires, probes, ringing}; raises BenchState on the first mismatch."""
    out = {'wires': {}, 'probes': {}, 'ringing': {}}
    scope.display_only(*CHANNELS)
    scope.set_timebase(200e-6)
    trim.cut_pwm_on(cut, ('PA8',))
    for sub, (wire, route, ch) in zip('ab', (('TP1-TP3', 'ch2', 1), ('TP5-TP7', 'ch3', 4))):
        what = f'{wire} wire in: PA8 routed to MUX {route} alone shows on scope CH{ch}, and not with the MUX off'
        mux.route(route, 'PA8')
        time.sleep(1.0)
        on = sees(scope, ch)
        mux.disable_all()
        time.sleep(0.5)
        off = sees(scope, ch)
        out['wires'][wire] = on and not off
        got = f'MUX {route}: {"1 kHz" if on else "nothing"}; MUX off: {"1 kHz" if off else "nothing"} on CH{ch}'
        if not (on and not off):
            raise BenchState(f'L0-CAL-09.{sub}', what, 'shown, then not',
                             f'{got}: check the {wire} wire and the CH{ch} BNC{ch} cable' if not on
                             else f'{got}: CH{ch} is not on BNC{ch}')
        line(f'L0-CAL-09.{sub}', 'PASS', what, 'shown, then not', got)
    for sub, (ch, pin) in zip('ab', probes.PROBES.items()):
        what = f'CH{ch} probe on {pin}: {pin} alone at 1 kHz, MUX off, shows on CH{ch} only'
        trim.cut_pwm_on(cut, (pin,))
        time.sleep(0.5)
        seen = [c for c in CHANNELS if sees(scope, c)]
        out['probes'][pin] = seen == [ch]
        got = f'{pin} shows on ' + (', '.join(f'CH{c}' for c in seen) or 'no channel')
        if seen != [ch]:
            raise BenchState(f'L0-CAL-10.{sub}', what, f'CH{ch} only', f'{got}: check the CH{ch} probe tip')
        line(f'L0-CAL-10.{sub}', 'PASS', what, f'CH{ch} only', got)
    trim.cut_pwm_on(cut)
    time.sleep(0.5)
    bad = []
    for sub, ch in zip(('ab', 'cd'), probes.PROBES):
        out['ringing'][f'ch{ch}'] = rings = probes.ringing(scope, ch)
        for L, edge in zip(sub, ('rising', 'falling')):
            m = rings[edge]
            ok = probes.ringing_ok(ch, m)
            args = (f'L0-CAL-11.{L}', f'CH{ch} probe ({probes.PROBES[ch]}) edge, {edge}: ground spring seated (20 ns/div, '
                    'CH alone, MUX off, median of 8)', probes.ringing_limits(ch), probes.ringing_text(m))
            if ok:
                line(args[0], 'PASS', *args[1:])
            else:
                line(args[0], 'BLOCKED', args[1], args[2], args[3] + ': check the ground spring')
                bad.append(f'CH{ch} {edge}')
    for ch in CHANNELS:
        scope.setup_channel(ch, scale=1.0, offset=-1.65, probe=10)
    if bad:
        raise BenchState(None, None, None, f'probe edge out of limits ({", ".join(bad)}): check the ground spring')
    return out


def blocked_rest(reason):
    """BLOCKED for every criterion the bench state check kept from being judged."""
    for n in range(2, 13):
        cid = f'L0-CAL-{n:02d}'
        if cid not in REPORTED:
            line(cid, 'BLOCKED', 'SPOC bench calibration', 'bench wired as L0-CAL needs it', f'bench state: {reason}')


def channel_case(scope, mux, ch):
    trim.route_alone(mux, ch)
    scope.set_timebase(200e-6)
    scope.set_edge_trigger(ch, 1.65, sweep='AUTO')
    capture = {}

    def compensation():
        scope.single()
        capture['t'], capture['v'] = scope.waveform(ch)
        scope.run()
        return waveform.compensation_pct(capture['t'], capture['v'])
    comp, comp_retries = retried(compensation)
    meas = {}
    for item in ('FREQuency', 'PDUTy', 'VTOP', 'VBASe'):
        stats, used = retried(lambda: scope.measure_series(item, ch, n=N))
        meas[item] = stats and dict(stats, retries=used)
    return {'channel': ch, 'pin': probes.PROBES.get(ch, trim.CUT_PIN), 'compensation_pct': comp,
            'compensation_retries': comp_retries, 'measure': meas, 'wave': {'t': capture['t'], 'v': capture['v']}}


def mid_crossing(t, v, rising):
    """Time where v crosses 50 % of its own swing (1st and 99th percentiles), linearly interpolated."""
    sv = sorted(v)
    lo, hi = sv[len(sv) // 100], sv[-1 - len(sv) // 100]
    mid = (lo + hi) / 2
    for i in range(1, len(v)):
        a, b = v[i - 1], v[i]
        if (rising and a < mid <= b) or (not rising and a > mid >= b):
            return t[i - 1] + (mid - a) / (b - a) * (t[i] - t[i - 1])
    return None


def skew_case(scope, mux, ch, n=N):
    """CH1 -> CHn delay at the 50 % crossing of each channel, from n stopped single captures per edge (20 ns/div).
    From the waveforms: the scope's RRDelay read invalid and FFDelay a constant -0.2 ns (one screen sample) here."""
    mux.route_pair('ch1', trim.CUT_PIN, f'ch{ch}', trim.CUT_PIN)  # route() would disable the other route
    time.sleep(1.0)
    scope.set_timebase(20e-9)
    out = {'channel': ch}
    for slope, key in (('POSitive', 'rising'), ('NEGative', 'falling')):
        scope.set_edge_trigger(1, 1.65, slope=slope, sweep='NORMal')
        vals, used = [], 0
        while len(vals) < n and used < 2 * n:
            used += 1
            scope.single()
            t1, v1 = scope.waveform(1)
            tn, vn = scope.waveform(ch)
            a, b = mid_crossing(t1, v1, key == 'rising'), mid_crossing(tn, vn, key == 'rising')
            if a is not None and b is not None:
                vals.append(b - a)
                if key == 'rising' and 'edge' not in out:
                    out['edge'] = {'ch1': {'t': t1, 'v': v1}, f'ch{ch}': {'t': tn, 'v': vn}}
        out[key] = (statistics.median(vals), min(vals), max(vals), len(vals), used) if len(vals) >= 3 else None
    return out


PARTNER_PIN, PARTNER_ROUTE = 'PB6', 'ch2'   # not driven by Core-CUT; MUX ch2 shows on CH1 (TP1-TP3 wire)
HIGH_MIN, LOW_MAX = 2.8, 0.5               # V, mean level on CH1
HALT_HOLD_S = 3.0


def partner_case(scope, mux, cut_usb):
    """L0-CAL-12 (Core-staging#170): the partner Spin is the partner and stays quiet. @return rows: (sub, verdict,
    what, expected, measured). A bench with no partner gives INFO rows; anything wrong is BLOCKED."""
    from spoc.partner import Partner, PartnerError
    what = {'a': 'Partner ST-Link named (SPOC_PARTNER_STLINK) and its chip is the partner, not the CUT',
            'b': 'Partner answers as Core-Partner, every header pin high-Z (analog)',
            'c': f'Partner drives {PARTNER_PIN} high then low: CH1 through MUX {PARTNER_ROUTE}; then released',
            'd': f'Reset-halt through the partner ST-Link holds {HALT_HOLD_S:g} s after OpenOCD exits; then it runs again'}
    expect = {'a': 'OK (partner_stlink.py)', 'b': f'version {partner_stlink_version()}, rNonAnalog 0',
              'c': f'mean >= {HIGH_MIN} V, then <= {LOW_MAX} V; rNonAnalog 0 after release',
              'd': 'halted, partner off USB; after run: Core-Partner, rNonAnalog 0'}
    ok, text = partner_stlink.check(cut_stlink.stlink_serials(), os.environ.get(partner_stlink.VAR) or None,
                                    partner_stlink.chip_usb_serial,
                                    partner_stlink.usb_serial_of('partner', 'SPOC_PARTNER_USB'), cut_usb,
                                    os.environ.get('SPOC_CUT_STLINK') or None)
    if ok is None:
        return [(k, 'INFO', what[k], expect[k], f'not judged: {text}') for k in 'abcd']
    rows = [('a', 'PASS' if ok else 'BLOCKED', what['a'], expect['a'], text)]
    if not ok:
        return rows + [(k, 'BLOCKED', what[k], expect[k], 'partner ST-Link not right (L0-CAL-12.a)') for k in 'bcd']

    def answers():
        port = boards.find('partner', tries=4)
        if not port:
            return None, 'no Spin answers as the partner'
        try:
            with Partner(port) as p:
                return p, (p.get('Partner/rVersion'), int(p.get('Partner/rNonAnalog')))
        except (PartnerError, OSError) as e:
            return None, str(e)

    p, got = answers()
    if p is None or got[1] != 0:
        m = got if p is None else f'version {got[0]}, rNonAnalog {got[1]}'
        return rows + [('b', 'BLOCKED', what['b'], expect['b'], m)] + \
            [(k, 'BLOCKED', what[k], expect[k], 'partner not quiet (L0-CAL-12.b)') for k in 'cd']
    rows.append(('b', 'PASS', what['b'], expect['b'], f'version {got[0]}, rNonAnalog 0'))

    scope.display_only(1)
    scope.set_timebase(200e-6)
    scope.set_edge_trigger(1, 1.65, sweep='AUTO')
    scope.run()
    mux.route(PARTNER_ROUTE, PARTNER_PIN)
    levels, left = {}, None
    try:
        with Partner(boards.find('partner')) as pp:
            for name, level in (('high', 1), ('low', 0)):
                pp.set_pin(PARTNER_PIN, 'output', level)
                time.sleep(0.5)
                stats, _ = retried(lambda: scope.measure_series('VAVG', 1, n=3))
                levels[name] = stats and stats['median']
            left = pp.release()
    except (PartnerError, OSError) as e:
        levels.setdefault('error', str(e))
    finally:
        mux.disable_all()
    hi, lo = levels.get('high'), levels.get('low')
    ok_c = hi is not None and lo is not None and hi >= HIGH_MIN and lo <= LOW_MAX and left == 0
    m = (f'high {hi if hi is None else f"{hi:.3f} V"}, low {lo if lo is None else f"{lo:.3f} V"}, '
         f'rNonAnalog after release {left}' + (f'; {levels["error"]}' if 'error' in levels else ''))
    rows.append(('c', 'PASS' if ok_c else 'BLOCKED', what['c'], expect['c'], m))

    halted = partner_stlink.halt()
    time.sleep(HALT_HOLD_S)
    later = partner_stlink.state()
    off_usb = boards.find('partner', tries=1) is None
    partner_stlink.run()
    time.sleep(3)
    p, got = answers()
    back = p is not None and got[1] == 0
    ok_d = halted == 'halted' and later == 'halted' and off_usb and back
    m = (f'after reset halt: {halted}; {HALT_HOLD_S:g} s after OpenOCD exited: {later}, '
         f'{"off USB" if off_usb else "still on USB"}; after run: '
         + (f'Core-Partner {got[0]}, rNonAnalog {got[1]}' if p is not None else got))
    rows.append(('d', 'PASS' if ok_d else 'BLOCKED', what['d'], expect['d'], m))
    return rows


def partner_stlink_version():
    from spoc.partner import VERSION
    return VERSION


def target_snapshot(idn):
    sha = subprocess.run(['git', 'rev-parse', '--short=7', 'HEAD'], cwd=REPO, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=REPO, capture_output=True,
                           text=True).stdout.strip()
    return [['Bench', 'SPOC: CUT Spin + MUX Spin soldered on the board; CH1 and CH4 on BNC1 and BNC4 (9 MΩ dividers, trimmed), CH2 and CH3 '
             'direct ×10 probes on CUT PA9 and PB12'],
            ['CUT', f'Spin 1.2.0, USB 2fe3:0100, Core-CUT ({CUT_FW}), port {boards.find("cut")}'],
            ['MUX', f'Spin 1.2.0, USB 2fe3:0100, Core-MUX ({MUX_FW}), port {boards.find("mux")}'],
            ['Scope', idn],
            ['Host code', f'Core {sha}{"-dirty" if dirty else ""}']]


def fmt(s, unit='', scale=1.0, digits=4):
    if s is None:
        return 'invalid'
    skipped = retries = 0
    if isinstance(s, dict):
        skipped, retries = s.get('invalid', 0), s.get('retries', 0)
        s = (s['median'], s['min'], s['max'])
    text = f'{s[0] * scale:.{digits}g} {unit} (min {s[1] * scale:.{digits}g}, max {s[2] * scale:.{digits}g}'
    if len(s) > 3:
        text += f'; {s[3]} valid of {s[4]} captures'
    if skipped:
        text += f'; {skipped} invalid reading{"s" if skipped > 1 else ""} skipped'
    text += retries_text(retries)
    return (text + ')').replace('  ', ' ')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    scope = rigol_mho.RigolScope(rigol_mho.open_transport())
    idn = scope.idn()
    cut = boards.find('cut')
    mux = MuxController(boards.find('mux'))
    mux.connect()
    try:
        trim.setup(scope, mux, cut)
        line('L0-CAL-01', 'PASS', 'Bench answers: CUT, MUX and scope', 'all three', f'{idn}; CUT and MUX over ThingSet')
        try:
            state = bench_state(scope, mux, cut)
        except BenchState as e:
            cid, what, expected, why = e.args
            if cid:
                line(cid, 'BLOCKED', what, expected, why)
            blocked_rest(why)
            return 0
        chans = [channel_case(scope, mux, ch) for ch in CHANNELS]
        scope.display_only(1, 4)
        skews = [skew_case(scope, mux, 4)]
        partner = partner_case(scope, mux, cut_stlink.cut_usb_serial())
    finally:
        mux.disable_all()
        mux.close()
        trim.cut_pwm_on(cut, ('PA8',))
        scope.display_only(*CHANNELS)
        scope.set_edge_trigger(1, 1.65, sweep='AUTO')
        scope.set_timebase(200e-6)
        scope.run()
        scope.close()

    letters = 'abcd'
    amp1 = None
    for i, c in enumerate(chans):
        ch, m, L = c['channel'], c['measure'], letters[i]
        comp = c['compensation_pct']
        cr = c['compensation_retries']
        line(f'L0-CAL-02.{L}', verdict(comp, comp is not None and trim.TRIMMED[0] <= comp <= trim.TRIMMED[1]),
             f'CH{ch} ({c["pin"]}) compensation (trim)', '95-105 %',
             (INVALID if comp is None else f'{comp:.1f} %' + retries_text(cr)))
        f = m['FREQuency']
        ok = f is not None and abs(f['median'] - F_NOM) <= F_TOL * F_NOM and f['max'] - f['min'] <= F_TOL * F_NOM
        line(f'L0-CAL-03.{L}', verdict(f, ok), f'CH{ch} scope FREQuency, median and spread of {N}',
             f'{F_NOM:g} Hz ±{F_TOL:.1%}, spread <= {F_TOL:.1%}', fmt(f, 'Hz') if f else INVALID)
        d = m['PDUTy']
        ok = d is not None and abs(d['median'] - D_NOM) <= D_TOL and d['max'] - d['min'] <= D_TOL
        line(f'L0-CAL-04.{L}', verdict(d, ok), f'CH{ch} scope PDUTy, median and spread of {N}',
             f'{D_NOM} ±{D_TOL}, spread <= {D_TOL}', fmt(d) if d else INVALID)
        top, base = m['VTOP'], m['VBASe']
        amp = None if top is None or base is None else top['median'] - base['median']
        spread = None if amp is None else max(top['max'] - top['min'], base['max'] - base['min'])
        ok = amp is not None and abs(amp - V_HIGH) <= AMP_TOL * V_HIGH and spread <= LEVEL_SPREAD
        line(f'L0-CAL-05.{L}', verdict(amp, ok), f'CH{ch} amplitude VTOP - VBASe (×10 probe setting)',
             f'{V_HIGH} V ±{AMP_TOL:.0%}, level spread <= {LEVEL_SPREAD * 1e3:.0f} mV',
             INVALID if amp is None else f'{amp:.3f} V (VTOP {top["median"]:.3f}, VBASe {base["median"]:.3f}, '
                                           f'spread {spread * 1e3:.0f} mV'
                                           + (f'; {k} invalid skipped' if (k := top.get('invalid', 0)
                                                                            + base.get('invalid', 0)) else '')
                                           + retries_text(top.get('retries', 0) + base.get('retries', 0)) + ')')
        c['amplitude_V'] = amp
        if ch == 1:
            amp1 = amp
        c['gain_vs_ch1'] = None if amp is None or not amp1 else amp / amp1
        line(f'L0-CAL-06.{L}', 'INFO', f'CH{ch} gain against CH1 (recorded for the campaign)', 'recorded',
             'invalid' if c['gain_vs_ch1'] is None else f'{c["gain_vs_ch1"]:.4f}')
    for s in skews:
        ch = s['channel']
        L = letters[ch - 1]
        line(f'L0-CAL-07.{L}', 'INFO', f'Skew CH1 → CH{ch}, rising (50 % crossings from the waveforms, 5 single '
             f'captures, 20 ns/div)', 'recorded; 1 GSa/s, crossings interpolated', fmt(s['rising'], 'ns', 1e9, 3))
        line(f'L0-CAL-08.{L}', 'INFO', f'Skew CH1 → CH{ch}, falling (same method)', 'recorded',
             fmt(s['falling'], 'ns', 1e9, 3))

    for sub, verdict_, what, expected, measured in partner:
        line(f'L0-CAL-12.{sub}', verdict_, what, expected, measured)

    cal = {'channels': {f'ch{c["channel"]}': {'amplitude_V': c['amplitude_V'], 'gain_vs_ch1': c['gain_vs_ch1'],
                                              'compensation_pct': c['compensation_pct']} for c in chans},
           'skew_s': {f'ch1_ch{s["channel"]}': {'rising': s['rising'] and s['rising'][0],
                                                'falling': s['falling'] and s['falling'][0]} for s in skews},
           'bench_state': {'wires': state['wires'], 'probes': state['probes'], 'ringing': {
               ch: {e: m and {k: m[k] for k in ('peak_V', 'rise_s', 'settled_V', 'n')} for e, m in r.items()}
               for ch, r in state['ringing'].items()}},
           'scope': idn, 'cut_firmware': CUT_FW, 'mux_firmware': MUX_FW}
    with open(os.path.join(args.out, 'calibration.json'), 'w') as fh:
        json.dump(cal, fh, indent=1)
    with open(os.path.join(args.out, 'report.json'), 'w') as fh:
        json.dump({'channels': chans, 'skews': skews, 'ringing': state['ringing']}, fh)
    man = {'title': 'L0-CAL · SPOC bench calibration',
           'purpose': 'Checks the SPOC bench before any L0 case is judged on it: both injection wires are in, each direct '
                      'probe is on its pin with its ground spring seated, each scope channel is compensated, the scope\'s '
                      'own timing and level measurements are steady on a known signal (the cable check), and the gains '
                      'and the CH1 to CH4 skew are recorded for the campaign.',
           'criteria': ['L0-CAL-'],
           'conditions': [['Signal', 'CUT PA8, PA9 and PB12, 1 kHz, duty 0.5, 0 to 3.3 V (Core-CUT /Cut/PwmOut, HRTIM)'],
                          ['Channels', 'CH1 = BNC1 and CH4 = BNC4 (PA8 through the MUX), CH2 = direct probe on PA9, CH3 = '
                                       'direct probe on PB12 (Core-staging#16)'],
                          ['Routing', 'PA8 to CH1 or CH4 alone, MUX off for CH2 and CH3; CH1 + CH4 together (route_pair) for '
                                      'the skew. A probed pin is never routed while it is timed'],
                          ['Bench state', 'judged first; a mismatch is BLOCKED with its reason and nothing else is judged'],
                          ['Injection wiring', 'TP1-TP3 and TP5-TP7 soldered in: SPOC CH1 and CH2 share one node, CH3 and CH4 '
                                               'another. Never route two driven CUT outputs to joined channels'],
                          ['Edge limits', 'set between springs seated and lifted, measured by hand on 2026-12-01 '
                                          '(Core-staging#74); tests/common/spoc/probes.py'],
                          ['Scope', 'MHO984, ×10 probe setting, DC, 1 V/div, NORMal; 200 µs/div for 02-06, 09 and 10, '
                                    '20 ns/div and stopped single captures for 07, 08 and 11 (one probe alone, 4 GSa/s)'],
                          ['Skew method', '50 % crossing of each channel\'s own swing, interpolated, from the screen '
                                          'waveforms; the scope\'s RRDelay read invalid and FFDelay a constant -0.2 ns'],
                          ['Compensation', 'level 5-25 µs after each edge against the settled level (Core4 '
                                           'analysis.compensation_pct), from the screen waveform'],
                          ['Cables', '30 cm BNC (1 m cables made the scope miss edges)'],
                          ['Not covered here', 'absolute gain against a reference instrument; skew below the 1 ns '
                                               'sample spacing is interpolated by the scope']],
           'target': target_snapshot(idn), 'report': 'report.json', 'figures': 'spoc_cal'}
    with open(os.path.join(args.out, 'target_manifest.json'), 'w') as fh:
        json.dump(man, fh, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
