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
# Per-PR: the latest overlay of each family still made (spec #103). Each env builds tests/firmware/shield with its
# shield (tests/firmware/pio_tests.ini).
ENVS = ['SHD', 'SHD_OWN']
SFX = {'SHD': '', 'SHD_OWN': 'own'}  # criterion ID suffix per env (sid)
SHIELD_OF = {'SHD': 'twist_v1_4_2', 'SHD_OWN': 'ownverter_v1_1_0'}  # tests/firmware/pio_tests.ini
MAGIC = 0x53484431  # "SHD1", tests/firmware/shield/main.cpp
LAYOUT = 3
FIELDS = ['magic', 'layout', 'sensor_count', 'has_ngnd', 'step'] + [f'arg{i}' for i in range(5)] + ['req_seq', 'ack_seq'] + \
    [f'ret{i}' for i in range(5)] + [f'name{i}' for i in range(6)] + ['x0', 'x1']
STEP = dict(POWER_INIT_BUCK=1, POWER_START=2, POWER_STOP=3, SENSOR=4, NGND=5, POWER_DUTY=6, SET_LINEAR=7, CONVERT=8,
            PARAMS=9, SET_NTC=10, DEFAULT_SENSORS=11, DATA_START=12, NAME=13, POWER_CALL=14, DAC=15, READ=16,
            TRIGGER_TEMP=17, ADC_CONFIG=18, OWN_TEMP=19)
BOOT_TIMEOUT_S = 30.0
DTS = CMAKE_CACHE = None


def set_env(env):
    """Point the module at one env's build (firmware, devicetree, CMake cache)."""
    global ENV, DTS, CMAKE_CACHE
    ENV = env
    DTS = os.path.join(th.REPO, '.pio', 'build', env, 'zephyr', 'zephyr.dts')
    CMAKE_CACHE = os.path.join(th.REPO, '.pio', 'build', env, 'CMakeCache.txt')


set_env(ENV)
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


def shield_name_of(env):
    """The SHIELD of an env's build, or the one pio_tests.ini gives it when not built yet."""
    path = os.path.join(th.REPO, '.pio', 'build', env, 'CMakeCache.txt')
    try:
        for ln in open(path):
            if ln.startswith('SHIELD:'):
                return ln.split('=', 1)[1].strip()
    except OSError:
        pass
    return SHIELD_OF.get(env, 'unknown-shield')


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
                     'modulation': n.props['default-modulation'].to_string() if 'default-modulation' in n.props
                     else 'UpDwn',
                     'dead_time': n.props['default-dead-time'].to_nums() if 'default-dead-time' in n.props
                     else [100, 100],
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
                        'mux_pins': [n.props[k].to_num() for k in ('mux-spin-pin-1', 'mux-spin-pin-2')
                                     if k in n.props],
                        'order': n.props['default-order'].to_num() if 'default-order' in n.props else 255,
                        'conv': n.props['sensor-conv-type'].to_string(),
                        'gain': f(n, 'default-gain', 0.0), 'offset': f(n, 'default-offset', 0.0),
                        'r0': f(n, 'default-r0', 0.0), 'b': f(n, 'default-b', 0.0),
                        'rdiv': f(n, 'default-rdiv', 0.0), 't0': f(n, 'default-t0', 0.0), 'chans': chans})
    pcb = dt.get_node('/pcb') if dt.has_node('/pcb') else None
    family = pcb.props['shield-name'].to_string().upper() if pcb and 'shield-name' in pcb.props else ''
    return {'family': family, 'frequency': shield.props['default-frequency'].to_num(),
            'min_frequency': shield.props['min-frequency'].to_num() if 'min-frequency' in shield.props else 0,
            'legs': legs, 'sensors': sensors,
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
    def __init__(self, ov, tag, sfx=''):
        self.ov, self.tag, self.sfx, self.good = ov, tag, sfx, True

    def cid(self, cid):
        return sid(cid, self.sfx)

    def line(self, cid, ok, text, expected, measured, verdict=None):
        th.line(self.cid(cid), verdict or th.judge(ok), f'[{self.tag}] {text}', expected, measured)
        if verdict is None:
            self.good &= bool(ok)

    def info(self, cid, text, expected, measured):
        self.line(cid, True, text, expected, measured, verdict='INFO')


def sid(cid, sfx):
    """Criterion ID for an overlay: the first overlay keeps the plain ID; the others add their suffix
    (L0-SHD-03.a -> L0-SHD-03.own-a, L0-SHD-11 -> L0-SHD-11.own), so no ID repeats in a campaign."""
    if not sfx:
        return cid
    base, _, sub = cid.partition('.')
    return f'{base}.{sfx}-{sub}' if sub else f'{base}.{sfx}'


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
        ids += [('L0-SHD-09.a', 'enableDefault<Shield>Sensors() + spin.data.start(): ADC sequences'),
                ('L0-SHD-09.b', 'enableDefaultSensors() + spin.data.start(): ADC sequences')]
    if not ov:  # not built yet: one line per criterion, without its legs and sensors
        ids += [('L0-SHD-03', 'initBuck(ALL): each leg\'s pins configured, outputs off'),
                ('L0-SHD-04', 'start(leg): driver pin high, its outputs on, at the overlay frequency'),
                ('L0-SHD-05', 'stop(leg): driver pin low, its outputs off'),
                ('L0-SHD-06', 'enableSensor of each sensor; parameters and conversions are the overlay\'s'),
                ('L0-SHD-09', 'enableDefault*Sensors() + spin.data.start(): ADC sequences'),
                ('L0-SHD-10', 'setConversionParameters* of each sensor: read back and used')]
    ids += [('L0-SHD-07', 'shield.ngnd turnOn / turnOff on the declared pin'),
            ('L0-SHD-11', 'getters after initBuck(ALL): frequency, minimum frequency, period, duty limits'),
            ('L0-SHD-12', 'setDutyCycle(leg, 0.3) and setDutyCycleRaw: compare register and duty on the pins'),
            ('L0-SHD-13', 'duty limits: set, read back, clamp'),
            ('L0-SHD-14', 'setTriggerValue(leg, 0.25): the ADC trigger compare'),
            ('L0-SHD-15', 'setAdcDecim(leg, 4): ADC trigger post-scaler'),
            ('L0-SHD-16', 'setPhaseShift(leg, 180): reset on the master compare'),
            ('L0-SHD-17', 'setFrequency: getter, period, duty kept, pins'),
            ('L0-SHD-18', 'capacitor switch: connect / disconnect on the declared pin'),
            ('L0-SHD-19', 'driver switch: connect / disconnect on the declared pin'),
            ('L0-SHD-20', 'initBoost / initMode / initBuck: switch convention'),
            ('L0-SHD-21', 'setDeadTime: dead-time register'),
            ('L0-SHD-22', 'injected reads: getRawValues / getValues / peekLatestValue / getLatestValue'),
            ('L0-SHD-23', 'setOwnverterTempMeas: the temperature mux pins')]
    return ids


def blocked(reason, ov=None, tag=None, sfx=None):
    """BLOCKED lines: for one overlay (sfx given), or for every env of the tier."""
    runs = [(sfx, tag)] if sfx is not None else [(SFX[e], shield_name_of(e)) for e in ENVS]
    for sx, tg in runs:
        for cid, text in criteria(ov):
            th.line(sid(cid, sx), 'BLOCKED', f'[{tg}] {text}', 'on the SPOC bench', reason)
    return 0


def check_boot(r, tgt):
    rep = tgt.wait_boot()
    r.line('L0-SHD-01', rep is not None, f'env {ENV} builds, flashes and answers over SWD',
           f'pio upload exit 0, magic {MAGIC:#010x}',
           'no report' if rep is None else f"magic {rep['magic']:#010x}, {rep['sensor_count']} sensors, "
           f"NGND {'declared' if rep['has_ngnd'] else 'not declared'}")
    return rep


def check_boot_pins(r):
    mux_pins = [p for sn in r.ov['sensors'] for p in sn['mux_pins']]
    pins = sorted({p for lg in r.ov['legs'] for p in lg['pins'] + [lg['driver'], lg['capa']] if p in SPIN_TO_MCU} |
                  {p for p in mux_pins if p in SPIN_TO_MCU})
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
    call = {1: 'enableDefaultTwistSensors', 2: 'enableDefaultOwnverterSensors'}.get(which, 'enableDefaultSensors')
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


# ------------------------------------------------------------------------------------------- shield.power (#107)

PC = dict(SET_DUTY=1, SET_DUTY_RAW=2, CONNECT_CAPACITOR=3, DISCONNECT_CAPACITOR=4, CONNECT_DRIVER=5,
          DISCONNECT_DRIVER=6, SET_TRIGGER=7, SET_PHASE=8, SET_FREQUENCY=9, GET_FREQUENCY=10, GET_FREQUENCY_MIN=11,
          SET_DUTY_MIN=12, SET_DUTY_MIN_RAW=13, SET_DUTY_MAX_RAW=14, SET_DUTY_MAX=15, GET_DUTY_MAX=16,
          GET_DUTY_MAX_RAW=17, GET_DUTY_MIN=18, GET_DUTY_MIN_RAW=19, GET_PERIOD=20, SET_ADC_DECIM=21, INIT_BOOST=22,
          INIT_MODE=23, INIT_BUCK=24, SET_DEAD_TIME=25)
PWMX1, PWMX2, VOLTAGE_MODE = 0, 1, 0  # hrtim_enum.h
F_HRTIM = 170_000_000
# RM0440 HRTIM: timer X registers at 0x80 + 0x80 x index; master at 0x00; common at 0x380.
TIMER_BASE = {u: 0x40016880 + 0x80 * 'ABCDEF'.index(u) for u in 'ABCDEF'}
T_REG = dict(CR=0x00, PER=0x14, CMP1=0x1C, CMP3=0x28, DT=0x38, RST=0x54)
MASTER_BASE = 0x40016800
M_REG = dict(MPER=0x14, MCMP2=0x24)
ADCPS1 = 0x40016800 + 0x380 + 0x80
ADC1R = 0x40016800 + 0x380 + 0x3C
DUTY_DOC = (0.1, 0.9)  # PowerAPI::setDutyCycle docs: "between 0.1 and 0.9"
TOL_DUTY = 0.01
F_TEST = 100000  # L0-SHD-17, or 2 x default-frequency when min-frequency is above it (Ownverter: 200 kHz)


def fbits(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


def med(m):
    return 'none' if m is None else f'{m["median"]:.4f}'


def pcall(tgt, name, leg=0, *args):
    return tgt.step('POWER_CALL', PC[name], leg, *args)['ret0']


def leg_timer(leg):
    """The HRTIM timer of a leg: the timer its first PWM pin's output belongs to (datasheet AF13)."""
    return HRTIM_OUT[SPIN_TO_MCU[leg['pins'][0]]][1]


def treg(unit, name):
    w = th.read_words(TIMER_BASE[unit] + T_REG[name], 1)
    return None if w is None else w[0]


def mreg(name):
    w = th.read_words(MASTER_BASE + M_REG[name], 1)
    return None if w is None else w[0]


def period_expected(unit, f, updown):
    """RM0440: f = fHRTIM x 32 / 2^CKPSC / PER, halved in up-down counting (CKPSC from TIMxCR[2:0])."""
    ckpsc = treg(unit, 'CR') & 7
    return round(F_HRTIM * 32 / (1 << ckpsc) / f / (2 if updown else 1)), ckpsc


def probe_duty(probes, ch, f):
    probes.s.set_timebase(4 / f / 10)
    probes.s.set_edge_trigger(ch, 1.65, sweep='AUTO')
    probes.s.run()
    return probes.s.measure_series('PDUTy', ch, n=3)


def check_power(r, tgt, probes):
    """L0-SHD-11..21: every shield.power call at effect depth on a fresh boot (Twist 1.4.2)."""
    th.openocd('reset run', check=False)
    if tgt.wait_boot() is None:
        r.line('L0-SHD-11', False, 'shield.power getters', '', 'firmware did not boot again')
        return
    legs = r.ov['legs']
    f0, fmin = r.ov['frequency'], r.ov['min_frequency']
    updown = [lg['modulation'] == 'UpDwn' for lg in legs]
    dt_frac = [lg['dead_time'][0] * 1e-9 * f0 for lg in legs]
    pcall(tgt, 'INIT_BUCK', len(legs))
    units = [leg_timer(lg) for lg in legs]

    # L0-SHD-11 getters after initBuck(ALL)
    gf, gfmin = pcall(tgt, 'GET_FREQUENCY'), pcall(tgt, 'GET_FREQUENCY_MIN')
    bad, got = [], [f'getFrequency {gf}, getFrequencyMin {gfmin}']
    if gf != f0 or gfmin != fmin:
        bad.append(got[0])
    pers = []
    for j, (lg, u) in enumerate(zip(legs, units)):
        per, perx = pcall(tgt, 'GET_PERIOD', j), treg(u, 'PER')
        exp, ckpsc = period_expected(u, f0, updown[j])
        pers.append(perx)
        dmax, dmin = bits_f32(pcall(tgt, 'GET_DUTY_MAX', j)), bits_f32(pcall(tgt, 'GET_DUTY_MIN', j))
        rmax, rmin = pcall(tgt, 'GET_DUTY_MAX_RAW', j), pcall(tgt, 'GET_DUTY_MIN_RAW', j)
        got.append(f'{lg["name"]} (timer {u}): getPeriod {per}, PER{u}R {perx} (CKPSC {ckpsc}), duty max {dmax:.4g} '
                   f'({rmax}), min {dmin:.4g} ({rmin})')
        if per != exp or perx != exp:
            bad.append(f'{lg["name"]} period {per} / PER {perx}, expected {exp}')
        if abs(dmax - DUTY_DOC[1]) > 1e-6 or abs(dmin - DUTY_DOC[0]) > 1e-6 or \
                rmax != round(DUTY_DOC[1] * exp) or rmin != round(DUTY_DOC[0] * exp):
            bad.append(f'{lg["name"]} duty limits {dmin:.4g}..{dmax:.4g} ({rmin}..{rmax})')
    r.line('L0-SHD-11', not bad, 'getters after initBuck(ALL): frequency, minimum frequency, period, duty limits',
           f'getFrequency {f0} (default-frequency), getFrequencyMin {fmin} (min-frequency); getPeriod = PERxR = '
           f'fHRTIM x 32 / 2^CKPSC / f{" / 2 (UpDwn)" if any(updown) else ""} (RM0440); duty limits 0.1..0.9 '
           '(setDutyCycle docs), raw = limit x period',
           ('; '.join(bad) + ' | ' if bad else 'as expected: ') + '; '.join(got))

    # L0-SHD-12 setDutyCycle / setDutyCycleRaw, outputs on the probes (buck convention)
    bad, got = [], []
    for j, (lg, u) in enumerate(zip(legs, units)):
        pcall(tgt, 'SET_DUTY', j, fbits(0.3))
        c1 = treg(u, 'CMP1')
        got.append(f'{lg["name"]} CMP1{u}R {c1}')
        if c1 != round(0.3 * pers[j]):
            bad.append(f'{lg["name"]} CMP1 {c1}, expected {round(0.3 * pers[j])}')
        tgt.step('POWER_START', j)
    for j, lg in enumerate(legs):
        for k, (p, mcu, out) in enumerate(outputs(lg)):
            if mcu not in PROBE_CH:
                continue
            # PWMx1 (buck, pwm-x1-high default 1): the duty is output 1's; output 2 is its complement; both lose
            # the dead time (overlay default-dead-time).
            exp = (0.3 if out.endswith('1') else 0.7) - dt_frac[j]
            m = probe_duty(probes, PROBE_CH[mcu], f0)
            got.append(f'{mcu} ({out}) duty {med(m)}')
            if m is None or abs(m['median'] - exp) > TOL_DUTY:
                bad.append(f'{mcu} duty, expected {exp:.3f}')
    pcall(tgt, 'SET_DUTY_RAW', 0, round(0.25 * pers[0]))
    c1 = treg(units[0], 'CMP1')
    got.append(f'setDutyCycleRaw({legs[0]["name"]}, {round(0.25 * pers[0])}): CMP1 {c1}')
    if c1 != round(0.25 * pers[0]):
        bad.append(f'raw duty CMP1 {c1}')
    pcall(tgt, 'SET_DUTY', 0, fbits(0.3))
    r.line('L0-SHD-12', not bad, 'setDutyCycle(leg, 0.3) and setDutyCycleRaw: compare register and duty on the pins',
           'CMP1xR = 0.3 x period; on the probes, output 1 duty 0.3 and output 2 duty 0.7, each minus the overlay dead '
           f'time ({legs[0]["dead_time"][0]} ns x {f0} Hz) ±{TOL_DUTY}; setDutyCycleRaw(0.25 x period) writes CMP1',
           ('; '.join(bad) + ' | ' if bad else 'as expected: ') + '; '.join(got))

    # L0-SHD-13 duty limits on LEG1
    u, per, lg = units[0], pers[0], legs[0]
    steps = []
    pcall(tgt, 'SET_DUTY_MAX', 0, fbits(0.8))
    gmax, gmaxr = bits_f32(pcall(tgt, 'GET_DUTY_MAX', 0)), pcall(tgt, 'GET_DUTY_MAX_RAW', 0)
    pcall(tgt, 'SET_DUTY', 0, fbits(0.95))
    steps.append(('setDutyCycleMax(0.8), setDutyCycle(0.95)', abs(gmax - 0.8) < 1e-6 and gmaxr == round(0.8 * per)
                  and treg(u, 'CMP1') == round(0.8 * per), f'max {gmax:.4g} ({gmaxr}), CMP1 {treg(u, "CMP1")}'))
    pcall(tgt, 'SET_DUTY_MIN', 0, fbits(0.2))
    gmin, gminr = bits_f32(pcall(tgt, 'GET_DUTY_MIN', 0)), pcall(tgt, 'GET_DUTY_MIN_RAW', 0)
    pcall(tgt, 'SET_DUTY', 0, fbits(0.05))
    steps.append(('setDutyCycleMin(0.2), setDutyCycle(0.05)', abs(gmin - 0.2) < 1e-6 and gminr == round(0.2 * per)
                  and treg(u, 'CMP1') == round(0.2 * per), f'min {gmin:.4g} ({gminr}), CMP1 {treg(u, "CMP1")}'))
    hi, lo = round(0.7 * per), round(0.4 * per)
    pcall(tgt, 'SET_DUTY_MAX_RAW', 0, hi)
    gmaxr, gmax = pcall(tgt, 'GET_DUTY_MAX_RAW', 0), bits_f32(pcall(tgt, 'GET_DUTY_MAX', 0))
    pcall(tgt, 'SET_DUTY_RAW', 0, round(0.85 * per))
    steps.append((f'setDutyCycleMaxRaw({hi}), setDutyCycleRaw({round(0.85 * per)})',
                  gmaxr == hi and abs(gmax - hi / per) < 1e-4 and treg(u, 'CMP1') == hi,
                  f'max raw {gmaxr} ({gmax:.4g}), CMP1 {treg(u, "CMP1")}'))
    pcall(tgt, 'SET_DUTY_MIN_RAW', 0, lo)
    gminr, gmin = pcall(tgt, 'GET_DUTY_MIN_RAW', 0), bits_f32(pcall(tgt, 'GET_DUTY_MIN', 0))
    pcall(tgt, 'SET_DUTY_RAW', 0, round(0.15 * per))
    steps.append((f'setDutyCycleMinRaw({lo}), setDutyCycleRaw({round(0.15 * per)})',
                  gminr == lo and abs(gmin - lo / per) < 1e-4 and treg(u, 'CMP1') == lo,
                  f'min raw {gminr} ({gmin:.4g}), CMP1 {treg(u, "CMP1")}'))
    pcall(tgt, 'SET_DUTY_MAX', 0, fbits(DUTY_DOC[1]))
    pcall(tgt, 'SET_DUTY_MIN', 0, fbits(DUTY_DOC[0]))
    pcall(tgt, 'SET_DUTY', 0, fbits(0.3))
    r.line('L0-SHD-13', all(ok for _, ok, _ in steps), f'duty limits on {lg["name"]}: set, read back, clamp',
           'each limit read back (float and raw = limit x period); a duty beyond it writes the limit to CMP1',
           '; '.join(f'{t}: {g}' + ('' if ok else ' (wrong)') for t, ok, g in steps))

    # L0-SHD-14 setTriggerValue
    bad, got = [], []
    for j, (lg, u) in enumerate(zip(legs, units)):
        pcall(tgt, 'SET_TRIGGER', j, fbits(0.25))
        c3 = treg(u, 'CMP3')
        got.append(f'{lg["name"]} CMP3{u}R {c3}')
        if c3 != round(0.25 * pers[j]):
            bad.append(f'{lg["name"]} CMP3 {c3}')
    r.line('L0-SHD-14', not bad, 'setTriggerValue(leg, 0.25): the ADC trigger compare',
           'CMP3xR = 0.25 x period (the leg ADC trigger compare)', ('; '.join(bad) + ' | ' if bad else
                                                                    'as expected: ') + '; '.join(got))

    # L0-SHD-15 setAdcDecim (LEG1: ADC trigger 1, AD1TAC3 in ADC1R; AD1PSC = ADCPS1[4:0])
    pcall(tgt, 'SET_ADC_DECIM', 0, 4)
    w = th.read_words(ADCPS1, 1)
    a1 = th.read_words(ADC1R, 1)
    psc, src = (None, None) if w is None or a1 is None else (w[0] & 0x1F, a1[0] >> 11 & 1)
    r.line('L0-SHD-15', psc == 3 and src == 1, f'setAdcDecim({legs[0]["name"]}, 4): ADC trigger post-scaler',
           'ADC1R.AD1TAC3 1 (timer A CMP3 drives ADC trigger 1) and ADCPS1.AD1PSC 3 (one trigger in 4, RM0440)',
           f'AD1TAC3 {src}, AD1PSC {psc}')
    pcall(tgt, 'SET_ADC_DECIM', 0, 1)

    # L0-SHD-16 setPhaseShift on the second leg (the first is the reference)
    j = 1 if len(legs) > 1 else 0
    pcall(tgt, 'SET_PHASE', j, 180)
    mper, mcmp2, rst = mreg('MPER'), mreg('MCMP2'), treg(units[j], 'RST')
    ok = mcmp2 == round(mper * 180 / 360) and rst is not None and rst >> 6 & 1 and not rst >> 4 & 1
    r.line('L0-SHD-16', ok, f'setPhaseShift({legs[j]["name"]}, 180): reset on the master compare',
           f'timer {units[j]} reset by MSTCMP2 (RST{units[j]}R bit 6), not MSTPER (bit 4); MCMP2R = 180/360 x MPER '
           '(RM0440)', f'RST{units[j]}R {rst if rst is None else hex(rst)}, MCMP2R {mcmp2}, MPER {mper}')

    # L0-SHD-17 setFrequency, within the overlay's range (setFrequency clamps below min-frequency)
    f_test = F_TEST if F_TEST >= fmin else 2 * f0
    pcall(tgt, 'SET_FREQUENCY', 0, f_test)
    gf = pcall(tgt, 'GET_FREQUENCY')
    bad, got = [], [f'getFrequency {gf}']
    if gf != f_test:
        bad.append(f'getFrequency {gf}')
    for j, (lg, u) in enumerate(zip(legs, units)):
        exp, _ = period_expected(u, f_test, updown[j])
        per, c1 = treg(u, 'PER'), treg(u, 'CMP1')
        got.append(f'{lg["name"]} PER {per}, CMP1 {c1}')
        if per != exp or pcall(tgt, 'GET_PERIOD', j) != exp:
            bad.append(f'{lg["name"]} period {per}, expected {exp}')
        if j > 0 and c1 != round(0.3 * exp):  # LEG1 went through the limit steps; its duty is 0.3 again
            bad.append(f'{lg["name"]} CMP1 {c1}: duty not kept')
    for j, lg in enumerate(legs):
        probe = next((mcu for _, mcu, _ in outputs(lg) if mcu in PROBE_CH), None)
        if probe:
            m = probes.frequency(PROBE_CH[probe], f_test)
            got.append(f'{probe} {"none" if m is None else round(m["median"])} Hz')
            if m is None or abs(m['median'] - f_test) > TOL_FREQ * f_test:
                bad.append(f'{probe} frequency')
    pcall(tgt, 'SET_FREQUENCY', 0, f0)
    r.line('L0-SHD-17', not bad, f'setFrequency({f_test}): getter, period, duty kept, pins',
           f'getFrequency {f_test}; PERxR = getPeriod per the RM0440 formula; CMP1 = 0.3 x the new period; '
           f'{f_test} Hz ±{TOL_FREQ:.1%} on the probes', ('; '.join(bad) + ' | ' if bad else 'as expected: ') +
           '; '.join(got))

    # L0-SHD-18 capacitor switch, L0-SHD-19 driver switch (pin levels)
    for cid, pin_key, off_name, on_name, off_lvl, on_lvl, what in (
            ('L0-SHD-18', 'capa', 'DISCONNECT_CAPACITOR', 'CONNECT_CAPACITOR', 1, 0, 'capacitor'),
            ('L0-SHD-19', 'driver', 'DISCONNECT_DRIVER', 'CONNECT_DRIVER', 0, 1, 'driver')):
        res, bad = [], []
        for j, lg in enumerate(legs):
            pin = lg[pin_key]
            if not pin:
                continue
            for name, lvl in ((off_name, off_lvl), (on_name, on_lvl), (off_name, off_lvl)):
                pcall(tgt, name, j)
                st = pins_state([pin])
                got_lvl = None if st is None else st[pin][1]
                res.append(f'{lg["name"]} {name.lower()}: pin {pin} at {got_lvl}')
                if got_lvl != lvl:
                    bad.append(f'{lg["name"]} {name.lower()} left pin {pin} at {got_lvl}')
        if not res:
            r.info(cid, f'{what} switch: connect / disconnect on the declared pin', f'a {what} pin',
                   f'the overlay declares no {what} pin: not run')
            continue
        if what == 'capacitor':
            exp = ('connectCapacitor drives the capacitor pin low, disconnectCapacitor high (the level initBuck leaves '
                   'is connected)')
        else:
            exp = 'connectDriver drives the driver pin high ("turns the driver ON"), disconnectDriver low ("OFF", docs)'
        r.line(cid, not bad, f'{what} switch: connect / disconnect on the declared pin', exp,
               ('; '.join(bad) + ' | ' if bad else 'as expected: ') + '; '.join(res))

    # L0-SHD-20 initBoost / initMode: the switch convention on the PA9 probe (LEG1 output 2)
    lg = legs[0]
    probe = next(((mcu, out) for _, mcu, out in outputs(lg) if mcu in PROBE_CH), None)
    res, bad = [], []
    for j in range(len(legs)):
        tgt.step('POWER_STOP', j)
    for label, name, args, x1 in (('initBoost', 'INIT_BOOST', (), False),
                                  ('initMode(PWMx1, VOLTAGE_MODE)', 'INIT_MODE', (PWMX1, VOLTAGE_MODE), True),
                                  ('initMode(PWMx2, VOLTAGE_MODE)', 'INIT_MODE', (PWMX2, VOLTAGE_MODE), False),
                                  ('initBuck', 'INIT_BUCK', (), True)):
        pcall(tgt, name, 0, *args)
        pcall(tgt, 'SET_DUTY', 0, fbits(0.3))
        tgt.step('POWER_START', 0)
        if probe:
            on_out1 = probe[1].endswith('1')
            exp = (0.3 if on_out1 == x1 else 0.7) - dt_frac[0]
            m = probe_duty(probes, PROBE_CH[probe[0]], f0)
            res.append(f'{label}: {probe[0]} {med(m)}')
            if m is None or abs(m['median'] - exp) > TOL_DUTY:
                bad.append(f'{label}: {probe[0]} duty, expected {exp:.3f}')
        tgt.step('POWER_STOP', 0)
    r.line('L0-SHD-20', bool(probe) and not bad, f'initBoost / initMode / initBuck on {lg["name"]}: switch convention',
           f'duty 0.3: PWMx1 (buck, pwm-x1-high default) puts it on output 1, PWMx2 (boost) on output 2 (PwmHAL.h); '
           f'on {probe[0] if probe else "a probe"} ({probe[1] if probe else "?"}) 0.3 or 0.7 minus the dead time, '
           f'±{TOL_DUTY}', ('; '.join(bad) + ' | ' if bad else 'as expected: ') + '; '.join(res))

    # L0-SHD-21 setDeadTime: register (the probes check it nightly, L0-PWM-20)
    u = units[0]
    pcall(tgt, 'SET_DEAD_TIME', 0, 200, 300)
    dt = treg(u, 'DT')
    if dt is None:
        r.line('L0-SHD-21', False, 'setDeadTime', '', 'SWD read failed')
        return
    prsc = dt >> 10 & 7
    tick = (1 << prsc) / (F_HRTIM * 8)  # RM0440: tDTG = tHRTIM / 8 x 2^DTPRSC
    rise, fall = dt & 0x1FF, dt >> 16 & 0x1FF
    er, ef = round(200e-9 / tick), round(300e-9 / tick)
    r.line('L0-SHD-21', rise == er and fall == ef, f'setDeadTime({lg["name"]}, 200, 300): dead-time register',
           f'DT{u}R rising {er}, falling {ef} ticks of tHRTIM / 8 x 2^DTPRSC (RM0440)',
           f'DT{u}R {dt:#x}: DTPRSC {prsc}, rising {rise}, falling {fall}')


# ------------------------------------------------------------------------------------ injected reads (#109)

INJECT_DAC_PIN = 'PA4'  # CUT DAC1 channel 1 (DacHAL.h); routed to MUX ch1, joined to ch2 by the TP1-TP3 wire
DAC_CODES = (1024, 3072)  # 0.512 V and 1.536 V: DAC and ADC share the 2.048 V VREFBUF, so code in = code out
INJ_TOL_V, INJ_TOL_REL = 0.030, 0.03  # L0-DAC / L0-IOM tolerance (DAC buffer offset), here through two MUX switches
SETTLE_INJ_S = 0.1
INJ_DECIM = 10
SOFT_ADCS = {3, 4}
  # enableDefaultSensors: ADC_3..ADC_5 software-triggered (triggerTwistTempMeas)


def inj_tol(code):
    return (INJ_TOL_V + INJ_TOL_REL * code / 4096 * 2.048) / 2.048 * 4096


def read_path(tgt, index, path, adc):
    if adc in SOFT_ADCS:
        for _ in range(4):
            tgt.step('TRIGGER_TEMP', index, adc)
            time.sleep(0.01)
    return tgt.step('READ', index, path)


def inject_one(r, tgt, mux, sn, index, adc, pin):
    """@return (bad, got) for one sensor: DAC codes injected on its pin, read through the four read paths."""
    mcu = SPIN_TO_MCU[pin]
    mux.route_many({'ch1': INJECT_DAC_PIN, 'ch2': mcu})
    bad, got = [], []
    for code in DAC_CODES:
        tgt.step('DAC', 1, code)
        time.sleep(SETTLE_INJ_S)
        read_path(tgt, index, 0, adc)  # drop what was acquired before the new level
        time.sleep(SETTLE_INJ_S)
        raw = read_path(tgt, index, 0, adc)
        n, mean = raw['ret0'], bits_f32(raw['ret1'])
        time.sleep(SETTLE_INJ_S)
        vals = read_path(tgt, index, 1, adc)
        nv, vmean = vals['ret0'], bits_f32(vals['ret2'])
        lat = read_path(tgt, index, 2, adc)
        peek, latest, valid = bits_f32(lat['ret3']), bits_f32(lat['ret4']), lat['x1']
        tol = inj_tol(code)
        got.append(f'{code}: raw {mean:.1f} (n {n}), values {vmean:.4g} (n {nv}), peek {peek:.4g}, latest '
                   f'{latest:.4g} (valid {valid})')
        if n == 0 or abs(mean - code) > tol:
            bad.append(f'{code}: getRawValues mean {mean:.1f} (n {n})')
        if nv == 0:
            bad.append(f'{code}: getValues returned nothing')
        if valid != 0:
            bad.append(f'{code}: getLatestValue dataValid {valid}')
        if sn['conv'] == 'LINEAR':
            g, o = f32(sn['gain']), f32(sn['offset'])
            lo_, hi_ = sorted(((code - tol) * g + o, (code + tol) * g + o))
        else:
            lo_, hi_ = sorted(ntc_celsius(c, sn['r0'], sn['b'], sn['rdiv'], sn['t0']) for c in (code - tol, code + tol))
        for label, v in (('getValues', vmean), ('peekLatestValue', peek), ('getLatestValue', latest)):
            if (label != 'getValues' or nv) and not lo_ <= v <= hi_:
                bad.append(f'{code}: {label} {v:.4g}')
    mux.disable_all()
    return bad, got


def check_injection(r, tgt, mux, values):
    """L0-SHD-22: a DAC voltage injected on each sensor's pin comes back through the four read paths. One sensor
    per ADC per boot: through the MUX path a multi-channel sequence does not settle (README)."""
    from mux_controller import PIN_TO_ROUTE  # the CUT pins the MUX reaches
    legs = r.ov['legs']
    groups = {}  # boot k: {ADC: sensor}, the k-th sensor of each ADC
    for k, sn in enumerate(r.ov['sensors']):
        adc = ADC.get(sn['default_adc'])
        if adc is None:
            r.info(f'L0-SHD-22.{k + 1:02d}', f'injected reads of {sn["name"]}', 'a default ADC',
                    'no default-adc: not read (its pin is read through the Spin API by L0-TKD)')
            continue
        slot = sum(1 for g in groups.values() if adc in g)
        groups.setdefault(slot, {})[adc] = (k, sn)
    for slot in sorted(groups):
        th.openocd('reset run', check=False)
        if tgt.wait_boot() is None:
            for adc, (k, sn) in groups[slot].items():
                r.line(f'L0-SHD-22.{k + 1:02d}', False, f'injected reads of {sn["name"]}', '', 'no boot')
            continue
        pcall(tgt, 'INIT_BUCK', len(legs))  # the legs' ADC triggers: ADC_1, ADC_2 on TRIG_PWM
        for j in range(len(legs)):
            pcall(tgt, 'SET_DUTY', j, fbits(0.5))
            # One channel on ADC_1 and one on ADC_2, both triggered every PWM period (200 kHz), keep the CUT in the
            # DMA interrupt (measured 2026-12-08: dma_stm32_is_ht_active); one trigger in INJ_DECIM leaves it time.
            pcall(tgt, 'SET_ADC_DECIM', j, INJ_DECIM)
            tgt.step('POWER_START', j)
        for adc in groups[slot]:  # as enableDefaultSensors(): ADC_1/2 on the PWM, one channel per trigger
            tgt.step('ADC_CONFIG', adc, 0 if adc in SOFT_ADCS else 1)
        rcs = {adc: s32(tgt.step('SENSOR', values[sn['name']], adc, RAW)['ret0'])
               for adc, (k, sn) in groups[slot].items()}
        rc = s32(tgt.step('DATA_START')['ret0'])
        for adc, (k, sn) in sorted(groups[slot].items()):
            ch = next(c for c in sn['chans'] if c['adc'] == adc)
            pin = ch['pin']
            text = (f'{sn["name"]} (pin {pin}, {SPIN_TO_MCU[pin]}, ADC{adc} alone): {INJECT_DAC_PIN} DAC through MUX '
                    'ch1-ch2, read by getRawValues / getValues / peekLatestValue / getLatestValue')
            exp_txt = (f'raw mean = DAC code ±({INJ_TOL_V * 1000:.0f} mV + {INJ_TOL_REL:.0%}) at '
                       f'{", ".join(map(str, DAC_CODES))}; values within that band converted with the overlay\'s '
                       'parameters; dataValid DATA_IS_OK')
            if SPIN_TO_MCU[pin] == INJECT_DAC_PIN:
                r.info(f'L0-SHD-22.{k + 1:02d}', text, 'an injection path',
                        f'no-injection-path: the sensor pin is the injecting DAC output ({INJECT_DAC_PIN})')
                continue
            if SPIN_TO_MCU[pin] not in PIN_TO_ROUTE:
                r.info(f'L0-SHD-22.{k + 1:02d}', text, 'an injection path',
                        'no-injection-path: the MUX does not reach this pin')
                continue
            bad, got = inject_one(r, tgt, mux, sn, values[sn['name']], adc, pin)
            if rcs[adc] != 0 or rc != 0:
                bad.insert(0, f'enableSensor {rcs[adc]}, start() {rc}')
            r.line(f'L0-SHD-22.{k + 1:02d}', not bad, text, exp_txt,
                   ('; '.join(bad) + ' | ' if bad else 'as expected: ') + '; '.join(got))
        tgt.step('DAC', 1, 0)
        for j in range(len(legs)):
            tgt.step('POWER_STOP', j)


def check_own_temp(r, tgt):
    """L0-SHD-23: setOwnverterTempMeas selects the thermistor on the two mux pins the overlay declares (Sensors.h:
    TEMP_1 IN1 = T IN2 = F, TEMP_2 IN1 = F IN2 = T, TEMP_3 IN1 = T IN2 = T)."""
    sn = next((x for x in r.ov['sensors'] if len(x['mux_pins']) == 2), None)
    text = 'setOwnverterTempMeas(TEMP_1 / TEMP_2 / TEMP_3): the temperature mux pins'
    if r.ov['family'] != 'OWNVERTER' or sn is None:
        r.info('L0-SHD-23', text, 'an Ownverter overlay with mux-spin-pin-1/2',
                'not an Ownverter temperature mux: not run')
        return
    th.openocd('reset run', check=False)
    if tgt.wait_boot() is None:
        r.line('L0-SHD-23', False, text, '', 'firmware did not boot again')
        return
    tgt.step('DEFAULT_SENSORS', 2)  # configures the mux pins as outputs
    p1, p2 = sn['mux_pins']
    res, bad = [], []
    for t, (l1, l2) in enumerate(((1, 0), (0, 1), (1, 1))):
        tgt.step('OWN_TEMP', t)
        st = pins_state([p1, p2])
        got = None if st is None else (st[p1][1], st[p2][1])
        res.append(f'TEMP_{t + 1}: pins {p1}/{p2} at {got}')
        if got != (l1, l2):
            bad.append(f'TEMP_{t + 1} {got}')
    r.line('L0-SHD-23', not bad, text + f' ({sn["name"]})',
           f'pins {p1} ({SPIN_TO_MCU[p1]}) / {p2} ({SPIN_TO_MCU[p2]}) (mux-spin-pin-1/2): TEMP_1 (1, 0), TEMP_2 (0, 1), '
           'TEMP_3 (1, 1)', ('; '.join(bad) + ' | ' if bad else 'as expected: ') + '; '.join(res))


def check_ngnd(r, tgt, rep):
    if not r.ov['ngnd'] and not rep['has_ngnd']:
        r.line('L0-SHD-07', True, 'shield.ngnd turnOn / turnOff on the declared pin',
               'the overlay declares an NGND switch', 'not declared by this overlay: shield.ngnd not run (Twist '
               '1.2.0 and 1.3.0 declare it: nightly, #111)', verdict='INFO')
        return
    r.line('L0-SHD-07', False, 'shield.ngnd turnOn / turnOff on the declared pin', 'the declared pin follows',
           'NGND declared but not checked yet in this tracer bullet (#108)')


def run_env(env, mux, out, rigol_mho):
    """One overlay: flash its build, then every check. @return True when every judged criterion passes."""
    set_env(env)
    sfx = SFX[env]
    tag = shield_name_of(env)
    flash_log = os.path.join(out, f'target_shield_{env}_flash.log')
    mux.disable_all()  # before the shield firmware boots: no MUX route joins two of its pins
    rc = th.flash(env, flash_log)
    tag = shield_name_of(env)
    if rc != 0:
        th.line(sid('L0-SHD-01', sfx), 'FAIL', f'[{tag}] env {env} builds, flashes and answers over SWD',
                'pio upload exit 0', f'exit {rc}, see {os.path.basename(flash_log)}')
        blocked('flash failed', None, tag, sfx)
        return False
    ov = overlay()
    r = Run(ov, tag, sfx)
    tgt = Target()
    rep = check_boot(r, tgt)
    if rep is None:
        blocked('firmware did not answer', ov, tag, sfx)
        return False
    check_boot_pins(r)
    scope = rigol_mho.RigolScope(rigol_mho.open_transport())
    try:
        check_init(r, tgt)
        probes = Probes(scope)
        check_legs(r, tgt, probes)
        values = sensor_values(tgt, rep['sensor_count'])
        check_sensors(r, tgt, values)
        check_override(r, tgt, values)  # before spin.data.start(): Sensors.h forbids it after
        check_ngnd(r, tgt, rep)
        # one boot each: enabling twice would enable every sensor twice
        check_mapping(r, tgt, 'a', 2 if ov['family'] == 'OWNVERTER' else 1)
        check_mapping(r, tgt, 'b', 0)
        check_power(r, tgt, probes)  # a fresh boot again: every shield.power call
        check_injection(r, tgt, mux, values)  # and again: DAC through the MUX, then the MUX off
        check_own_temp(r, tgt)
    finally:
        th.openocd('reset run', check=False)  # leave the CUT with no output running
        mux.disable_all()
        scope.display_only(1, 2, 3, 4)
        scope.close()
    return r.good


def main():
    t0 = time.monotonic()
    if '--run' not in sys.argv and os.environ.get('CORE_TARGET') != '1':
        return blocked('on-target: run tests/run_all.sh --l0 --target (reflashes the CUT, needs the SPOC bench)')
    import rigol_mho
    from spoc import boards
    from mux_controller import MuxController
    mux_port = boards.find('mux')
    if not mux_port:
        return blocked('MUX Spin not found (bash tests/common/spoc_preflight.sh)')
    out = os.environ.get('CORE_TEST_OUT') or tempfile.mkdtemp(prefix='target_shield_')
    envs = [e for e in ENVS if not os.environ.get('SHD_ENVS') or e in os.environ['SHD_ENVS'].split(',')]
    mux = MuxController(mux_port)
    mux.connect()
    good = True
    try:
        for env in envs:
            good &= run_env(env, mux, out, rigol_mho)
    finally:
        mux.disable_all()
        mux.close()
    th.line('L0-SHD-08', 'INFO', f'[{", ".join(shield_name_of(e) for e in envs)}] module duration (flashes, steps, '
            'scope)', 'recorded', f'{time.monotonic() - t0:.0f} s')
    return 0 if good else 1


if __name__ == '__main__':
    sys.exit(main())
