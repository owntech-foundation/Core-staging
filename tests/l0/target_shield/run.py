#!/usr/bin/env python3
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file run.py
## @brief L0-SHD: tracer bullet of the L0 Shield module (Core-staging#106, spec Core-staging#103): the Shield API
##        with a shield overlay on the SPOC bare CUT. It checks the chain, not the values: what the overlay declares
##        is what the API drives and converts with.
##
## Env SHD (tests/firmware/shield) is a step executor built with the shield of platformio.ini (Twist 1.4.2). The host
## writes a step over SWD and judges it from:
##  - the GPIO registers of the pins the overlay names (driver pin level, pin modes);
##  - HRTIM OENR, the output enable of each timer output (RM0440);
##  - the direct probes, CH2 = PA9 (Spin 14) and CH3 = PB12 (Spin 2), MUX off: the frequency of a running leg;
##  - the values the API returns (enableSensor, convertRawValue).
## Expected values come from the compiled devicetree of the build (.pio/build/SHD/zephyr/zephyr.dts), the Spin pinout
## and the STM32G474 datasheet (pin -> HRTIM output, AF13); never from the driver's own arithmetic.
##
## Steps: boot (nothing driven), initBuck(ALL), setDutyCycle(ALL, 0.5), then per leg start / stop; every sensor
## enabled and one raw value converted; the NGND switch when the overlay declares one.
import math
import os
import struct
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
COMMON = os.path.join(HERE, '..', '..', 'common')
sys.path[:0] = [COMMON, os.path.join(COMMON, 'spoc')]
import target_harness as th  # noqa: E402

ENV = 'SHD'
MAGIC = 0x53484431  # "SHD1", tests/firmware/shield/main.cpp
LAYOUT = 2
FIELDS = ['magic', 'layout', 'sensor_count', 'has_ngnd', 'step'] + [f'arg{i}' for i in range(5)] + ['req_seq', 'ack_seq'] + \
    [f'ret{i}' for i in range(5)] + [f'name{i}' for i in range(6)]
STEP = dict(POWER_INIT_BUCK=1, POWER_START=2, POWER_STOP=3, SENSOR=4, NGND=5, POWER_DUTY=6, SET_LINEAR=7, CONVERT=8,
            PARAMS=9, SET_NTC=10, DEFAULT_SENSORS=11, DATA_START=12, NAME=13)
BOOT_TIMEOUT_S = 30.0
DTS = os.path.join(th.REPO, '.pio', 'build', ENV, 'zephyr', 'zephyr.dts')
CMAKE_CACHE = os.path.join(th.REPO, '.pio', 'build', ENV, 'CMakeCache.txt')
DTLIB = os.path.join(th.PKG, 'framework-zephyr', 'scripts', 'dts', 'python-devicetree', 'src')

# Spin pin -> MCU pin (Spin 1.0.0 / 1.1.0 pinouts; the table of L0-PAD and L0-IOM), pins on a GPIO only.
SPIN_TO_MCU = {
    1: 'PB11', 2: 'PB12', 4: 'PB13', 5: 'PB14', 6: 'PB15', 7: 'PC6', 9: 'PC7', 10: 'PC8', 11: 'PC9', 12: 'PA8',
    14: 'PA9', 15: 'PA10', 16: 'PC10', 17: 'PC11', 19: 'PC12', 20: 'PB4', 21: 'PB9', 22: 'PC13', 24: 'PC0',
    25: 'PC1', 26: 'PC2', 27: 'PC3', 29: 'PA0', 30: 'PA1', 31: 'PB0', 32: 'PA5', 34: 'PA6', 35: 'PC4', 37: 'PB1',
    41: 'PB10', 42: 'PB2', 43: 'PC5', 44: 'PA7', 45: 'PA4', 46: 'PA13', 47: 'PA14', 48: 'PA15', 49: 'PD2',
    50: 'PB3', 51: 'PA2', 52: 'PA3', 53: 'PB5', 55: 'PB6', 56: 'PB7', 58: 'PB8'}
GPIO_BASE = {p: 0x48000000 + 0x400 * i for i, p in enumerate('ABCD')}
MODER, IDR, ODR = 0x00, 0x10, 0x14
MODE = {0: 'input', 1: 'output', 2: 'alternate', 3: 'analog'}
# STM32G474 datasheet, alternate function AF13: MCU pin -> HRTIM output, and its bit in HRTIM_OENR (RM0440:
# TA1OEN = bit 0, TA2OEN = bit 1, ... TF2OEN = bit 11).
HRTIM_OUT = {'PA8': 'TA1', 'PA9': 'TA2', 'PA10': 'TB1', 'PA11': 'TB2', 'PB12': 'TC1', 'PB13': 'TC2', 'PB14': 'TD1',
             'PB15': 'TD2', 'PC8': 'TE1', 'PC9': 'TE2', 'PC6': 'TF1', 'PC7': 'TF2'}
OENR = 0x40016800 + 0x380 + 0x14


def oen_bit(out):
    return 2 * 'ABCDEF'.index(out[1]) + int(out[2]) - 1


PROBE_CH = {'PA9': 2, 'PB12': 3}  # tests/common/spoc/probes.py
ADC = {'ADC_1': 1, 'ADC_2': 2, 'ADC_3': 3, 'ADC_4': 4, 'ADC_5': 5}
RAW = 1234  # not a power of two: a shifted or truncated raw value shows
RAWS = {'LINEAR': (100, RAW, 4000), 'THERMISTANCE': (1000, 2048, 3000)}
# User override (L0-SHD-10): values no overlay uses, exact in float32.
OVERRIDE = {'LINEAR': (0.25, 3.5), 'THERMISTANCE': (4700.0, 3435.0, 4700.0, 300.0)}
PARAMS = {'LINEAR': ('gain', 'offset'), 'THERMISTANCE': ('r0', 'b', 'rdiv', 't0')}
CONV_TYPE = {'LINEAR': 0, 'THERMISTANCE': 1}  # conversion_type_t (data_conversion.h)
TOL_NTC_C = 0.01
# STM32G474RE: ADC regular inputs on GPIO pins, {MCU pin: {ADC: channel}} (DS12288; the table of L0-PAD).
MCU_ADC = {
    'PA0': {1: 1, 2: 1}, 'PA1': {1: 2, 2: 2}, 'PA2': {1: 3}, 'PA3': {1: 4}, 'PA4': {2: 17}, 'PA5': {2: 13},
    'PA6': {2: 3}, 'PA7': {2: 4}, 'PA8': {5: 1}, 'PA9': {5: 2}, 'PB0': {1: 15, 3: 12}, 'PB1': {1: 12, 3: 1},
    'PB2': {2: 12}, 'PB11': {1: 14, 2: 14}, 'PB12': {1: 11, 4: 3}, 'PB13': {3: 5}, 'PB14': {1: 5, 4: 4},
    'PB15': {2: 15, 4: 5}, 'PC0': {1: 6, 2: 6}, 'PC1': {1: 7, 2: 7}, 'PC2': {1: 8, 2: 8}, 'PC3': {1: 9, 2: 9},
    'PC4': {2: 5}, 'PC5': {2: 11}}
# RM0440 ADC registers: SQR1 (L[3:0], SQ1..SQ4 at bits 6, 12, 18, 24) and SQR2 (SQ5..SQ9 at bits 0, 6, ...).
ADC_BASE = {1: 0x50000000, 2: 0x50000100, 3: 0x50000400, 4: 0x50000500, 5: 0x50000600}
SQR1 = 0x30
TOL_FREQ = 0.005
DUTY = 0.5


def f32(x):
    return struct.unpack('<f', struct.pack('<f', x))[0]


def bits_f32(u):
    return struct.unpack('<f', struct.pack('<I', u & 0xFFFFFFFF))[0]


def s32(u):
    return u - (1 << 32) if u >= 1 << 31 else u


# ----------------------------------------------------------------------------------------------- the overlay


def shield_name():
    """The SHIELD of the build (CMakeCache), e.g. twist_v1_4_2: every result line carries it."""
    try:
        for ln in open(CMAKE_CACHE):
            if ln.startswith('SHIELD:'):
                return ln.split('=', 1)[1].strip()
    except OSError:
        pass
    return 'unknown-shield'


def overlay():
    """What the compiled devicetree declares: legs (pins, frequency) and sensors (name, ADC, conversion, defaults),
    in the order the Shield API's enums use (leg_t: okay children of powershield; sensor_t: okay shield-sensors
    nodes; the firmware reports each sensor's name, so the host never relies on that order alone)."""
    sys.path.insert(0, DTLIB)
    from devicetree import dtlib
    dt = dtlib.DT(DTS)

    def okay(n):
        return 'status' not in n.props or n.props['status'].to_string() in ('okay', 'ok')

    def f(n, prop, default=None):
        return bits_f32(n.props[prop].to_num()) if prop in n.props else default

    shield = dt.get_node('/power-shield')
    legs = []
    for n in shield.nodes.values():
        if not okay(n):
            continue
        pins = n.props['pwm-pin-num'].to_nums()
        legs.append({'name': n.props['leg-name'].to_string(), 'pins': pins,
                     'driver': n.props['driver-pin-num'].to_num() if 'driver-pin-num' in n.props else 0,
                     'capa': n.props['capa-pin-num'].to_num() if 'capa-pin-num' in n.props else 0,
                     'active': [i for i in (0, 1) if f'output{i + 1}-inactive' not in n.props]})
    sensors = []
    for n in dt.node_iter():
        if 'compatible' not in n.props or 'shield-sensors' not in n.props['compatible'].to_strings() or not okay(n):
            continue
        chans = []
        for c in n.nodes.values():
            if 'io-channels' in c.props:
                v = c.props['io-channels'].value
                adc_node = dt.phandle2node[int.from_bytes(v[0:4], 'big')]
                label = next(lb for lb in adc_node.labels if lb.startswith('adc'))
                chans.append({'adc': int(label[3:]), 'channel': int.from_bytes(v[4:8], 'big'),
                              'pin': c.props['spin-pin'].to_num()})
        default_adc = n.props['default-adc'].to_string() if 'default-adc' in n.props else 'UNKNOWN_ADC'
        adc = ADC.get(default_adc) or (chans[0]['adc'] if chans else 0)
        sensors.append({'name': n.props['sensor-name'].to_string(), 'adc': adc, 'default_adc': default_adc,
                        'order': n.props['default-order'].to_num() if 'default-order' in n.props else 255,
                        'conv': n.props['sensor-conv-type'].to_string(),
                        'gain': f(n, 'default-gain', 0.0), 'offset': f(n, 'default-offset', 0.0),
                        'r0': f(n, 'default-r0', 0.0), 'b': f(n, 'default-b', 0.0),
                        'rdiv': f(n, 'default-rdiv', 0.0), 't0': f(n, 'default-t0', 0.0), 'chans': chans})
    return {'frequency': shield.props['default-frequency'].to_num(), 'legs': legs, 'sensors': sensors,
            'ngnd': dt.has_node('/ngnd-switch')}


# ------------------------------------------------------------------------------------------------ the target


class Target:
    def __init__(self):
        self.addr, size = th.symbol(ENV, 'g_shd_report')
        if size != 4 * len(FIELDS):
            sys.exit(f'g_shd_report is {size} bytes, run.py expects {4 * len(FIELDS)}')
        self.seq = 0

    def read(self):
        w = th.read_words(self.addr, len(FIELDS))
        return dict(zip(FIELDS, w)) if w else None

    def wait_boot(self):
        t0 = time.monotonic()
        while time.monotonic() - t0 < BOOT_TIMEOUT_S:
            rep = self.read()
            if rep and rep['magic'] == MAGIC and rep['layout'] == LAYOUT and rep['req_seq'] == 0 and \
                    rep['ack_seq'] == 0:
                self.seq = 0
                return rep
            time.sleep(0.5)
        return None

    def step(self, name, *args, timeout=3.0):
        self.seq += 1
        args = list(args) + [0] * (5 - len(args))
        th.write_words([(self.addr + 4 * FIELDS.index('step'), STEP[name])] +
                       [(self.addr + 4 * FIELDS.index(f'arg{i}'), a) for i, a in enumerate(args)] +
                       [(self.addr + 4 * FIELDS.index('req_seq'), self.seq)])
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            rep = self.read()
            if rep and rep['ack_seq'] == self.seq:
                return rep
            time.sleep(0.05)
        raise RuntimeError(f'step {name} not acknowledged in {timeout} s')


def pins_state(spin_pins):
    """{spin pin: (mode, output level, input level)} for the given Spin pins, from MODER / ODR / IDR."""
    ports = sorted({SPIN_TO_MCU[p][1] for p in spin_pins})
    blocks = th.read_blocks([(GPIO_BASE[p], 6) for p in ports])
    if blocks is None:
        return None
    regs = dict(zip(ports, blocks))
    out = {}
    for p in spin_pins:
        mcu = SPIN_TO_MCU[p]
        r, n = regs[mcu[1]], int(mcu[2:])
        out[p] = (MODE[(r[MODER // 4] >> (2 * n)) & 3], (r[ODR // 4] >> n) & 1, (r[IDR // 4] >> n) & 1)
    return out


def oenr():
    w = th.read_words(OENR, 1)
    return None if w is None else w[0]


def outputs(leg):
    """[(Spin pin, MCU pin, HRTIM output)] of a leg's active outputs."""
    res = []
    for i in leg['active']:
        mcu = SPIN_TO_MCU[leg['pins'][i]]
        res.append((leg['pins'][i], mcu, HRTIM_OUT.get(mcu)))
    return res


# ---------------------------------------------------------------------------------------------- the criteria


class Run:
    def __init__(self, ov, tag):
        self.ov, self.tag, self.good = ov, tag, True

    def line(self, cid, ok, text, expected, measured, verdict=None):
        th.line(cid, verdict or th.judge(ok), f'[{self.tag}] {text}', expected, measured)
        if verdict is None:
            self.good &= bool(ok)


def criteria(ov):
    """(id, text) of every criterion this overlay gives, for BLOCKED lines."""
    ids = [('L0-SHD-01', 'env SHD builds, flashes and answers over SWD'),
           ('L0-SHD-02', 'at boot the firmware drives none of the pins the overlay names')]
    for j, lg in enumerate(ov['legs'] if ov else []):
        s = 'abcdefgh'[j]
        ids += [(f'L0-SHD-03.{s}', f'initBuck(ALL): {lg["name"]} pins configured, outputs off'),
                (f'L0-SHD-04.{s}', f'start({lg["name"]}): driver pin high, its outputs on, at the overlay frequency'),
                (f'L0-SHD-05.{s}', f'stop({lg["name"]}): driver pin low, its outputs off')]
    for k, sn in enumerate(ov['sensors'] if ov else []):
        ids += [(f'L0-SHD-06.{k + 1:02d}', f'enableSensor({sn["name"]}), parameters and conversions')]
    for k, sn in enumerate(ov['sensors'] if ov else []):
        ids += [(f'L0-SHD-10.{k + 1:02d}', f'setConversionParameters*({sn["name"]}): read back and used')]
    if ov:
        ids += [('L0-SHD-09.a', 'enableDefaultTwistSensors() + spin.data.start(): ADC sequences'),
                ('L0-SHD-09.b', 'enableDefaultSensors() + spin.data.start(): ADC sequences')]
    if not ov:  # not built yet: one line per criterion, without its legs and sensors
        ids += [('L0-SHD-03', 'initBuck(ALL): each leg\'s pins configured, outputs off'),
                ('L0-SHD-04', 'start(leg): driver pin high, its outputs on, at the overlay frequency'),
                ('L0-SHD-05', 'stop(leg): driver pin low, its outputs off'),
                ('L0-SHD-06', 'enableSensor of each sensor; parameters and conversions are the overlay\'s'),
                ('L0-SHD-09', 'enableDefault*Sensors() + spin.data.start(): ADC sequences'),
                ('L0-SHD-10', 'setConversionParameters* of each sensor: read back and used')]
    ids += [('L0-SHD-07', 'shield.ngnd turnOn / turnOff on the declared pin')]
    return ids


def blocked(reason, ov=None, tag=None):
    for cid, text in criteria(ov):
        th.line(cid, 'BLOCKED', f'[{tag or shield_name()}] {text}', 'on the SPOC bench', reason)
    return 0


def check_boot(r, tgt):
    rep = tgt.wait_boot()
    r.line('L0-SHD-01', rep is not None, 'env SHD builds, flashes and answers over SWD',
           f'pio upload exit 0, magic {MAGIC:#010x}',
           'no report' if rep is None else f"magic {rep['magic']:#010x}, {rep['sensor_count']} sensors, "
           f"NGND {'declared' if rep['has_ngnd'] else 'not declared'}")
    return rep


def check_boot_pins(r):
    pins = sorted({p for lg in r.ov['legs'] for p in lg['pins'] + [lg['driver'], lg['capa']] if p in SPIN_TO_MCU})
    st = pins_state(pins)
    oe = oenr()
    driven = [] if st is None else [f'{p} ({SPIN_TO_MCU[p]}) {st[p][0]}' for p in pins if st[p][0] in
                                    ('output', 'alternate')]
    r.line('L0-SHD-02', st is not None and not driven and oe == 0,
           'at boot the firmware drives none of the pins the overlay names (MUX off)',
           f'Spin pins {", ".join(map(str, pins))}: none output or alternate; HRTIM OENR 0',
           'SWD read failed' if st is None else (f'driven: {", ".join(driven)}' if driven else 'none driven') +
           f'; OENR {oe if oe is None else hex(oe)}')


def check_init(r, tgt):
    tgt.step('POWER_INIT_BUCK')
    tgt.step('POWER_DUTY', len(r.ov['legs']), struct.unpack('<I', struct.pack('<f', DUTY))[0])  # ALL
    oe = oenr()
    for j, lg in enumerate(r.ov['legs']):
        s = 'abcdefgh'[j]
        aux = [p for p in (lg['driver'], lg['capa']) if p]
        st = pins_state([p for p, _, _ in outputs(lg)] + aux)
        bad = []
        if st is None or oe is None:
            r.line(f'L0-SHD-03.{s}', False, f'initBuck(ALL): {lg["name"]}', '', 'SWD read failed')
            continue
        for p in aux:
            if st[p][0] != 'output' or st[p][1] != 0:
                bad.append(f'pin {p} {st[p][0]} level {st[p][1]}')
        for p, mcu, out in outputs(lg):
            if st[p][0] != 'alternate':
                bad.append(f'pin {p} ({mcu}) {st[p][0]}')
            if out is None or (oe >> oen_bit(out)) & 1:
                bad.append(f'{out or mcu + " has no HRTIM output"} enabled')
        r.line(f'L0-SHD-03.{s}', not bad, f'initBuck(ALL): {lg["name"]} pins configured, outputs off',
               f'driver pin {lg["driver"]} and capacitor pin {lg["capa"]} outputs at 0; PWM pins '
               f'{"/".join(str(p) for p, _, _ in outputs(lg))} alternate; '
               f'{"/".join(o or "?" for _, _, o in outputs(lg))} off in OENR',
               '; '.join(bad) or f'as expected (OENR {oe:#05x})')


class Probes:
    """The two direct probes, MUX off (L0-CAL checks them first in every campaign)."""

    def __init__(self, scope):
        self.s = scope
        for ch in PROBE_CH.values():
            scope.setup_channel(ch, scale=1.0, offset=-1.65, probe=10)
        scope.display_only(*PROBE_CH.values())
        scope.set_acquire('NORMal')

    def frequency(self, ch, f):
        self.s.set_timebase(4 / f / 10)  # four periods on screen
        self.s.set_edge_trigger(ch, 1.65, sweep='AUTO')
        self.s.run()
        return self.s.measure_series('FREQuency', ch, n=3)

    def switching(self, ch):
        import waveform as wf
        self.s.set_timebase(2e-6)
        self.s.set_edge_trigger(ch, 1.65, sweep='AUTO')
        self.s.single()
        return wf.is_switching(self.s.waveform(ch)[1], 2.5)


def check_legs(r, tgt, probes):
    f = r.ov['frequency']
    for j, lg in enumerate(r.ov['legs']):
        s = 'abcdefgh'[j]
        others = [o for k, other in enumerate(r.ov['legs']) if k != j for o in outputs(other)]
        probe = next(((p, mcu) for p, mcu, _ in outputs(lg) if mcu in PROBE_CH), None)
        tgt.step('POWER_START', j)
        time.sleep(0.2)
        st, oe = pins_state([lg['driver']] if lg['driver'] else []), oenr()
        bad = []
        if st is None or oe is None:
            bad.append('SWD read failed')
        else:
            if lg['driver'] and st[lg['driver']][1] != 1:
                bad.append(f'driver pin {lg["driver"]} at 0')
            bad += [f'{o} off' for _, _, o in outputs(lg) if not (oe >> oen_bit(o)) & 1]
            bad += [f'{o} of another leg on' for _, _, o in others if (oe >> oen_bit(o)) & 1]
        meas = ''
        if probe and probes:
            m = probes.frequency(PROBE_CH[probe[1]], f)
            if m is None or abs(m['median'] - f) > TOL_FREQ * f or m['max'] - m['min'] > TOL_FREQ * f:
                got = 'no frequency' if m is None else f'{m["median"]:.0f} Hz'
                bad.append(f'{probe[1]} (CH{PROBE_CH[probe[1]]}) {got}')
            if m is not None:
                meas = f'; CH{PROBE_CH[probe[1]]} ({probe[1]}) {m["median"]:.0f} Hz (min {m["min"]:.0f}, max {m["max"]:.0f})'
        r.line(f'L0-SHD-04.{s}', not bad,
               f'start({lg["name"]}): driver pin high, its outputs on, at the overlay frequency',
               f'driver pin {lg["driver"]} at 1; {"/".join(o for _, _, o in outputs(lg))} on, other legs off'
               + (f'; {probe[1]} at default-frequency {f} Hz ±{TOL_FREQ:.1%} on the direct probe' if probe else
                  '; no direct probe on this leg'),
               ('; '.join(bad) or 'as expected') + (f' (OENR {oe:#05x})' if oe is not None else '') + meas)

        tgt.step('POWER_STOP', j)
        time.sleep(0.2)
        st, oe = pins_state([lg['driver']] if lg['driver'] else []), oenr()
        bad = []
        if st is None or oe is None:
            bad.append('SWD read failed')
        else:
            if lg['driver'] and st[lg['driver']][1] != 0:
                bad.append(f'driver pin {lg["driver"]} at 1')
            bad += [f'{o} on' for _, _, o in outputs(lg) if (oe >> oen_bit(o)) & 1]
        flat = ''
        if probe and probes:
            sw = probes.switching(PROBE_CH[probe[1]])
            if sw:
                bad.append(f'{probe[1]} still switching')
            flat = f'; CH{PROBE_CH[probe[1]]} ({probe[1]}) {"switching" if sw else "flat"}'
        r.line(f'L0-SHD-05.{s}', not bad, f'stop({lg["name"]}): driver pin low, its outputs off',
               f'driver pin {lg["driver"]} at 0; {"/".join(o for _, _, o in outputs(lg))} off'
               + (f'; {probe[1]} flat on the direct probe' if probe else ''),
               ('; '.join(bad) or 'as expected') + (f' (OENR {oe:#05x})' if oe is not None else '') + flat)


def ntc_celsius(raw, r0, b, rdiv, t0):
    """Beta model of an NTC in a divider (the thermistor's datasheet equation; the same as L0-TKD): V = raw / 4096 x
    2.048 V (Spin ADC reference, VREFBUF), R = rdiv V / (3.3 V - V), 1/T = 1/T0 + ln(R/R0)/B."""
    v = raw / 4096.0 * 2.048
    r = rdiv * v / (3.3 - v)
    return 1.0 / (1.0 / t0 + math.log(r / r0) / b) - 273.15


def expected_value(conv, params, raw):
    if conv == 'LINEAR':
        g, o = (f32(x) for x in params)
        return f32(f32(raw * g) + o)
    return ntc_celsius(raw, *params)


def value_ok(conv, value, exp):
    if conv == 'LINEAR':
        return abs(value - exp) <= 1e-5 * max(1.0, abs(exp))
    return abs(value - exp) <= TOL_NTC_C


def sensor_values(tgt, count):
    """{sensor name: sensor_t value}: the firmware names each value it is given (NAME step, nothing called)."""
    found = {}
    for v in range(1, count + 1):
        rp = tgt.step('NAME', v)
        name = b''.join(struct.pack('<I', rp[f'name{i}']) for i in range(6)).split(b'\0')[0].decode()
        found[name] = v
    return found


def convert_all(tgt, index, conv, params):
    """[(raw, value, expected)] at each raw value of RAWS[conv]."""
    res = []
    for raw in RAWS[conv]:
        rp = tgt.step('CONVERT', index, raw)
        res.append((raw, bits_f32(rp['ret0']), expected_value(conv, params, raw)))
    return res


def text_values(conv, res):
    fmt = '{:.6g}' if conv == 'LINEAR' else '{:.3f} °C'
    return ', '.join(f'{raw} -> {fmt.format(v)}' for raw, v, _ in res)


def check_sensors(r, tgt, values):
    """L0-SHD-06: every sensor enabled on its ADC; parameters in use and conversions are the overlay's."""
    for k, sn in enumerate(r.ov['sensors']):
        cid = f'L0-SHD-06.{k + 1:02d}'
        conv = sn['conv']
        names = PARAMS[conv]
        text = f'enableSensor({sn["name"]}, ADC_{sn["adc"]}), parameters and convertRawValue with the overlay\'s'
        index = values.get(sn['name'])
        if index is None:
            r.line(cid, False, text, 'the firmware knows the sensor', f'no sensor_t value is named {sn["name"]}')
            continue
        rc = s32(tgt.step('SENSOR', index, sn['adc'], RAW)['ret0'])
        p = tgt.step('PARAMS', index)
        ctype = s32(p['ret4'])
        got = [bits_f32(p[f'ret{i}']) for i in range(len(names))]
        want = [f32(sn[n]) for n in names]
        res = convert_all(tgt, index, conv, want)
        bad = []
        if rc != 0:
            bad.append(f'enableSensor returned {rc}')
        if ctype != CONV_TYPE[conv]:
            bad.append(f'conversion type {ctype}')
        if got != want:
            bad.append('parameters in use ' + ', '.join(f'{n} {g:.6g}' for n, g in zip(names, got)) +
                       ' differ from the overlay (NVS?)')
        bad += [f'{raw} -> {v:.6g} where {e:.6g}' for raw, v, e in res if not value_ok(conv, v, e)]
        r.line(cid, not bad, text,
               f'rc 0; type {conv.lower()}; ' + ', '.join(f'{n} {w:.6g}' for n, w in zip(names, want)) +
               ' (default-* of the overlay); ' +
               ('raw x gain + offset (float32, rel. 1e-5)' if conv == 'LINEAR' else
                f'Beta model, ±{TOL_NTC_C} °C') + ': ' +
               ', '.join(f'{raw} -> {e:.6g}' for raw, _, e in res),
               '; '.join(bad) or f'as expected: {text_values(conv, res)} (sensor_t {index})')


def check_override(r, tgt, values):
    """L0-SHD-10: setConversionParameters* override the overlay's values; retrieveStoredParameterValue returns
    them; convertRawValue uses them."""
    for k, sn in enumerate(r.ov['sensors']):
        cid = f'L0-SHD-10.{k + 1:02d}'
        conv, index = sn['conv'], values.get(sn['name'])
        call = 'setConversionParametersLinear' if conv == 'LINEAR' else 'setConversionParametersNtcThermistor'
        new = OVERRIDE[conv]
        text = f'{call}({sn["name"]}, {", ".join(f"{x:g}" for x in new)}): read back and used'
        if index is None:
            r.line(cid, False, text, 'the firmware knows the sensor', f'no sensor_t value is named {sn["name"]}')
            continue
        bits = [struct.unpack('<I', struct.pack('<f', x))[0] for x in new]
        tgt.step('SET_LINEAR' if conv == 'LINEAR' else 'SET_NTC', index, *bits)
        p = tgt.step('PARAMS', index)
        got = [bits_f32(p[f'ret{i}']) for i in range(len(new))]
        res = convert_all(tgt, index, conv, new)
        bad = []
        if got != [f32(x) for x in new]:
            bad.append('read back ' + ', '.join(f'{n} {g:.6g}' for n, g in zip(PARAMS[conv], got)))
        bad += [f'{raw} -> {v:.6g} where {e:.6g}' for raw, v, e in res if not value_ok(conv, v, e)]
        r.line(cid, not bad, text,
               'retrieveStoredParameterValue: ' + ', '.join(f'{n} {x:g}' for n, x in zip(PARAMS[conv], new)) +
               '; convertRawValue: ' + ', '.join(f'{raw} -> {e:.6g}' for raw, _, e in res),
               '; '.join(bad) or f'as expected: {text_values(conv, res)}')


def adc_sequences():
    """{ADC: [channels in regular sequence order]} from SQR1 / SQR2 over SWD, or None."""
    blocks = th.read_blocks([(ADC_BASE[a] + SQR1, 2) for a in ADC_BASE])
    if blocks is None:
        return None
    seqs = {}
    for a, (sqr1, sqr2) in zip(ADC_BASE, blocks):
        n = (sqr1 & 0xF) + 1
        chans = [(sqr1 >> (6 * (i + 1))) & 0x1F for i in range(4)] + [(sqr2 >> (6 * i)) & 0x1F for i in range(5)]
        seqs[a] = chans[:n]
    return seqs


def expected_sequences(ov):
    """{ADC: [(sensor, channel, Spin pin)]}: sensors with that default-adc, in default-order (shield-sensors binding:
    the acquisition order; 255 = not ordered, not enabled by default)."""
    exp = {}
    for sn in sorted(ov['sensors'], key=lambda s: s['order']):
        adc = ADC.get(sn['default_adc'])
        if adc is None or sn['order'] == 255:
            continue
        ch = next((c for c in sn['chans'] if c['adc'] == adc), None)
        exp.setdefault(adc, []).append((sn['name'], ch['channel'] if ch else None, ch['pin'] if ch else None))
    return exp


def check_mapping(r, tgt, sub, which):
    """L0-SHD-09: after enableDefault*Sensors() and spin.data.start(), each ADC converts the overlay's default
    sensors, in their order, on the channel of their declared pin (datasheet)."""
    call = 'enableDefaultTwistSensors' if which == 1 else 'enableDefaultSensors'
    cid, text = f'L0-SHD-09.{sub}', f'{call}() + spin.data.start(): each ADC converts the overlay\'s default sensors'
    th.openocd('reset run', check=False)
    if tgt.wait_boot() is None:
        r.line(cid, False, text, '', 'firmware did not boot again')
        return
    tgt.step('DEFAULT_SENSORS', which)
    rc = s32(tgt.step('DATA_START')['ret0'])
    seqs = adc_sequences()
    exp = expected_sequences(r.ov)
    bad = [] if rc == 0 else [f'start() returned {rc}']
    if seqs is None:
        bad.append('SWD read failed')
    else:
        for adc, items in sorted(exp.items()):
            want = [ch for _, ch, _ in items]
            if seqs[adc][:len(want)] != want or len(seqs[adc]) != len(want):
                bad.append(f'ADC{adc} sequence {seqs[adc]}')
            for name, ch, pin in items:
                ds = MCU_ADC.get(SPIN_TO_MCU.get(pin), {}).get(adc)
                if ds != ch:
                    bad.append(f'{name}: pin {pin} ({SPIN_TO_MCU.get(pin)}) is ADC{adc} channel {ds} in the '
                               f'datasheet, the overlay says {ch}')
    r.line(cid, not bad, text,
           '; '.join(f'ADC{a} [' + ', '.join(f'{n} ch{c} pin {p}' for n, c, p in it) + ']'
                     for a, it in sorted(exp.items())) + ' (default-adc, default-order, io-channels, spin-pin; '
           'pin -> channel per DS12288)',
           '; '.join(bad) or 'as expected: ' + ', '.join(f'ADC{a} {seqs[a]}' for a in sorted(exp)))


def check_ngnd(r, tgt, rep):
    if not r.ov['ngnd'] and not rep['has_ngnd']:
        r.line('L0-SHD-07', True, 'shield.ngnd turnOn / turnOff on the declared pin',
               'the overlay declares an NGND switch', 'not declared by this overlay: shield.ngnd not run (Twist '
               '1.2.0 and 1.3.0 declare it: nightly, #111)', verdict='INFO')
        return
    r.line('L0-SHD-07', False, 'shield.ngnd turnOn / turnOff on the declared pin', 'the declared pin follows',
           'NGND declared but not checked yet in this tracer bullet (#108)')


def main():
    t0 = time.monotonic()
    tag = shield_name()
    if '--run' not in sys.argv and os.environ.get('CORE_TARGET') != '1':
        return blocked('on-target: run tests/run_all.sh --l0 --target (reflashes the CUT, needs the SPOC bench)')
    import rigol_mho
    from spoc import boards
    from mux_controller import MuxController
    mux_port = boards.find('mux')
    if not mux_port:
        return blocked('MUX Spin not found (bash tests/common/spoc_preflight.sh)')
    out = os.environ.get('CORE_TEST_OUT') or tempfile.mkdtemp(prefix='target_shield_')
    flash_log = os.path.join(out, 'target_shield_flash.log')
    mux = MuxController(mux_port)
    mux.connect()
    mux.disable_all()  # before the Twist firmware boots: no MUX route joins two of its pins
    try:
        rc = th.flash(ENV, flash_log)
        tag = shield_name()
        if rc != 0:
            th.line('L0-SHD-01', 'FAIL', f'[{tag}] env SHD builds, flashes and answers over SWD', 'pio upload exit 0',
                    f'exit {rc}, see {os.path.basename(flash_log)}')
            return 1
        ov = overlay()
        r = Run(ov, tag)
        tgt = Target()
        rep = check_boot(r, tgt)
        if rep is None:
            blocked('firmware did not answer', ov, tag)
            return 1
        check_boot_pins(r)
        scope = rigol_mho.RigolScope(rigol_mho.open_transport())
        try:
            check_init(r, tgt)
            check_legs(r, tgt, Probes(scope))
            values = sensor_values(tgt, rep['sensor_count'])
            check_sensors(r, tgt, values)
            check_override(r, tgt, values)  # before spin.data.start(): Sensors.h forbids it after
            check_ngnd(r, tgt, rep)
            check_mapping(r, tgt, 'a', 1)  # one boot each: enabling twice would enable every sensor twice
            check_mapping(r, tgt, 'b', 0)
        finally:
            th.openocd('reset run', check=False)  # leave the CUT with no output running
            scope.display_only(1, 2, 3, 4)
            scope.close()
    finally:
        mux.disable_all()
        mux.close()
    th.line('L0-SHD-08', 'INFO', f'[{tag}] module duration (flash, steps, scope)', 'recorded',
            f'{time.monotonic() - t0:.0f} s')
    return 0 if r.good else 1


if __name__ == '__main__':
    sys.exit(main())
