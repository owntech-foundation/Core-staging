#!/usr/bin/env python3
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file run.py
## @brief L0-COM: the Communication module of the API regression suite (Core-staging#43; tiers and depth: #35).
##        communication.rs485, analog and sync at effect depth (registers read over SWD, return values); the RS485
##        frame and the sync pulse at signal depth on the MHO984 through the SPOC MUX; loopbacks through the MUX and the
##        TP wires (nightly). communication.can and the sync slave's behaviour need a second Spin: gaps.
##
## env COM (tests/firmware/communication) is a step executor: the host writes a step and its arguments over SWD and the
## firmware calls the API and acknowledges. Expected values come from RM0440 (USART BRR = f_CK / baud at 170 MHz, DEAT/
## DEDT in 1/16 bit, HRTIM MCR sync fields, SCOUT pulse of 16 f_HRTIM periods, DMAMUX requests 28/29) and from the
## headers (speeds, oversampling, buffers), never from the driver's own arithmetic. Profiles, each on a fresh boot:
##  P1 rs485.configure.   P2 configureCustom, on/off, frame on the scope.   P3 analog bus.   P4 sync master.
##  P5 sync slave.   P6 loopbacks (nightly: tests/run_all.sh --nightly, or run.sh --run).
import os
import random
import statistics
import struct
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
COMMON = os.path.join(HERE, '..', '..', 'common')
sys.path[:0] = [COMMON, os.path.join(COMMON, 'spoc')]
import target_harness as th  # noqa: E402
import waveform as wf  # noqa: E402

ENV = 'COM'
MAGIC = 0x434F4D31  # "COM1", tests/firmware/communication/main.cpp
LAYOUT = 1
FIELDS = ['magic', 'layout', 'boot_count', 'ack', 'busy', 'step', 'err', 'cycles'] + [f'ret{i}' for i in range(8)] + \
         ['stamp_ms']
STEP = dict(RS_CONFIG=1, RS_CUSTOM=2, RS_FILL=3, RS_TX=4, RS_ON=5, RS_OFF=6, RS_READ=7, AN_INIT=20, AN_SET=21,
            AN_START=22, AN_GET=23, SY_PWM=30, SY_MASTER=31, SY_PIN=32, SY_SLAVE=33, NOP=40)
BOOT_TIMEOUT_S = 30.0
N_BUF = 8
F_CK = 170e6        # spin.dts: SYSCLK 170 MHz, APB1 prescaler 1 (USART3 kernel clock)
F_HRTIM = 170e6
# Rs485Communication.h: 2, 5, 10 and 20 Mbit/s; the dividers of 170 MHz nearest to them (docs: 10.625 Mbit/s)
SPEEDS = [(0, 'SPEED_2M', 64, 0), (1, 'SPEED_5M', 32, 0), (2, 'SPEED_10M', 16, 0), (3, 'SPEED_20M', 16, 1)]
FRAME = 0x55555555  # alternating bits: the line is a square wave at half the baud rate
LOOP_BAUD = 1000000
LOOP_FRAMES = 20
AN_LEVELS = [512, 1024, 2048, 3072, 3584]
AN_TOL = 40         # counts, DAC2 (PA6) to ADC2 (PC4) on the same 2.048 V reference; both have an offset
F_SYNC = 200000
SUB = 'abcdefghijklmnopqrstuvwxyz'

GPIO = {p: 0x48000000 + 0x400 * i for i, p in enumerate('ABCD')}
USART3, DMA1, DMAMUX, HRTIM, DAC2 = 0x40004800, 0x40020000, 0x40020800, 0x40016800, 0x50000C00
RX_REQ, TX_REQ = 28, 29  # RM0440 DMAMUX: USART3_RX, USART3_TX

CASES = [
    ('L0-COM-01', 'env COM builds, flashes and answers its steps'),
    ('L0-COM-02', 'rs485.configure: USART3, driver enable, DMA channels'),
    ('L0-COM-03', 'rs485.configure: the speed argument sets the baud rate'),
    ('L0-COM-04', 'rs485.configureCustom: baud rate and oversampling'),
    ('L0-COM-05', 'rs485.turnOffCommunication / turnOnCommunication'),
    ('L0-COM-06', 'rs485.startTransmission: frame on PC10, driver enable on PB14'),
    ('L0-COM-07', 'analog.init: PC4 analog, DAC2 at 0; getAnalogCommValue before start'),
    ('L0-COM-08', 'sync.initMaster: SCOUT registers, PB1'),
    ('L0-COM-09', 'sync.initMaster: pulse on PB1 at the switching frequency'),
    ('L0-COM-10', 'sync.initSlave: SCIN registers'),
    ('L0-COM-20', 'loopback: rs485 frame received, callback once per frame'),
    ('L0-COM-21', 'loopback: rs485 off sends nothing, on again works'),
    ('L0-COM-22', 'loopback: getAnalogCommValue follows setAnalogCommValue'),
]
NIGHTLY = {'L0-COM-20', 'L0-COM-21', 'L0-COM-22'}


class Regs:
    """GPIO A-D, USART3, DMA1 (channels 1-7), DMAMUX1, HRTIM master and DAC2, read over SWD in one session."""
    REGIONS = [(GPIO[p], 10) for p in 'ABCD'] + [(USART3, 8), (DMA1, 37), (DMAMUX, 7), (HRTIM, 8), (DAC2, 25)]

    def __init__(self, blocks):
        self.b = blocks

    def mode(self, pin):
        return self.b['ABCD'.index(pin[1])][0] >> 2 * int(pin[2:]) & 3

    def af(self, pin):
        n = int(pin[2:])
        return self.b['ABCD'.index(pin[1])][8 + n // 8] >> 4 * (n % 8) & 15

    def usart(self, off):
        return self.b[4][off // 4]

    def dma(self, ch, off):  # off 0 CCR, 4 CNDTR, 8 CPAR, 12 CMAR
        return self.b[5][(0x08 + 20 * (ch - 1) + off) // 4]

    def dmamux(self, ch):
        return self.b[6][ch - 1] & 0x7F

    def mcr(self):
        return self.b[7][0]

    def dac_dor(self):
        return self.b[8][0x2C // 4] & 0xFFF

    def brr(self):
        return self.usart(0x0C)

    def over8(self):
        return self.usart(0x00) >> 15 & 1

    def ue(self):
        return self.usart(0x00) & 1


class Bench:
    def __init__(self):
        self.rep_addr, size = th.symbol(ENV, 'g_com_report')
        if size != 4 * len(FIELDS):
            sys.exit(f'g_com_report is {size} bytes, run.py expects {4 * len(FIELDS)}')
        self.cmd_addr, _ = th.symbol(ENV, 'g_com_cmd')
        self.args_addr, _ = th.symbol(ENV, 'g_com_args')
        self.tx_addr, _ = th.symbol(ENV, 'g_com_tx')
        self.rx_addr, _ = th.symbol(ENV, 'g_com_rx')
        self.seq = 0
        self.log = []

    def report(self):
        w = th.read_words(self.rep_addr, len(FIELDS))
        return dict(zip(FIELDS, w)) if w else None

    def wait_boot(self):
        t0 = time.monotonic()
        while time.monotonic() - t0 < BOOT_TIMEOUT_S:
            r = self.report()
            if r and r['magic'] == MAGIC and r['layout'] == LAYOUT and r['ack'] == 0 and r['busy'] == 0:
                self.seq = 0
                return r
            time.sleep(0.3)
        return None

    def reset(self):
        th.openocd('reset run', check=False)
        time.sleep(0.5)
        return self.wait_boot()

    def step(self, name, *args, timeout=5.0):
        """Runs one step; @return the report and the registers after it."""
        self.seq += 1
        a = list(args) + [0] * (4 - len(args))
        pairs = [(self.args_addr + 4 * i, a[i]) for i in range(4)]
        pairs.append((self.cmd_addr, (self.seq << 8) | STEP[name]))
        th.write_words(pairs)
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            time.sleep(0.05)
            blocks = th.read_blocks([(self.rep_addr, len(FIELDS))] + Regs.REGIONS)
            if not blocks:
                continue
            rep = dict(zip(FIELDS, blocks[0]))
            if rep['ack'] == self.seq and rep['busy'] == 0:
                if rep['err']:
                    raise RuntimeError(f'step {name}{tuple(args)} refused by the firmware (err)')
                self.log.append((name, args, round(time.monotonic() - t0, 2)))
                return rep, Regs(blocks[1:])
        raise TimeoutError(f'step {name}{tuple(args)} not acknowledged in {timeout} s')


class Scope:
    """MHO984 through the SPOC MUX, CH1 and CH4 (CH2 and CH3 are the direct probes, #16)."""

    def __init__(self, scope, mux):
        self.s, self.mux = scope, mux
        scope.display_only(1, 4)
        for ch in (1, 4):
            scope.setup_channel(ch, scale=1.0, offset=-1.65, probe=10)
        scope.set_acquire('NORMal')


def line(cid, ok, what, expected, measured):
    verdict = ok if isinstance(ok, str) else th.judge(bool(ok))
    th.line(cid, verdict, what, expected, measured)
    return verdict in ('PASS', 'INFO')


# ----------------------------------------------------------------------------------------------------------- P1, P2


def p1_rs485(b, sc):
    good = True
    cid = 'L0-COM-02'
    _, r = b.step('RS_CONFIG', 255)
    cr1, cr3 = r.usart(0x00), r.usart(0x08)
    good &= line(f'{cid}.a', r.brr() == 16 and r.over8() == 0 and r.ue() == 1 and cr1 >> 2 & 3 == 3,
                 'configure() with the default speed: USART3 on, receiver and transmitter on, 10.625 Mbit/s',
                 'UE, RE, TE 1; BRR 16 (170 MHz / 10.625 MHz), OVER8 0',
                 f'CR1 {cr1:#x} (UE {cr1 & 1}, RE {cr1 >> 2 & 1}, TE {cr1 >> 3 & 1}), BRR {r.brr()}, OVER8 {r.over8()}')
    good &= line(f'{cid}.b', cr3 >> 14 & 1 == 1 and cr3 >> 15 & 1 == 0 and cr1 >> 21 & 31 == 31 and cr1 >> 16 & 31 == 31
                 and r.mode('PB14') == 2 and r.af('PB14') == 7,
                 'configure(): driver enable on PB14, active high, longest assertion and deassertion',
                 'DEM 1, DEP 0, DEAT 31, DEDT 31; PB14 alternate function 7',
                 f'DEM {cr3 >> 14 & 1}, DEP {cr3 >> 15 & 1}, DEAT {cr1 >> 21 & 31}, DEDT {cr1 >> 16 & 31}; PB14 mode '
                 f'{r.mode("PB14")}, AF {r.af("PB14")}')
    tx, rx = r.dma(6, 0), r.dma(7, 0)
    good &= line(f'{cid}.c', tx & 1 == 0 and tx >> 4 & 1 == 1 and tx >> 5 & 1 == 0 and tx >> 7 & 1 == 1
                 and r.dmamux(6) == TX_REQ and r.dma(6, 4) == N_BUF and r.dma(6, 12) == b.tx_addr,
                 'configure(): DMA1 channel 6 set up for transmission, not started',
                 f'EN 0, DIR 1, CIRC 0, MINC 1, request {TX_REQ}, {N_BUF} bytes from the user buffer',
                 f'CCR {tx:#x}, request {r.dmamux(6)}, CNDTR {r.dma(6, 4)}, CMAR {r.dma(6, 12):#x} (buffer {b.tx_addr:#x})')
    good &= line(f'{cid}.d', rx & 1 == 1 and rx >> 1 & 1 == 1 and rx >> 4 & 1 == 0 and rx >> 5 & 1 == 1
                 and rx >> 7 & 1 == 1 and r.dmamux(7) == RX_REQ and r.dma(7, 12) == b.rx_addr and cr3 >> 6 & 3 == 3,
                 'configure(): DMA1 channel 7 receiving in circles into the user buffer, USART3 DMA requests on',
                 f'EN 1, TCIE 1, DIR 0, CIRC 1, MINC 1, request {RX_REQ}; DMAR, DMAT 1',
                 f'CCR {rx:#x}, request {r.dmamux(7)}, CMAR {r.dma(7, 12):#x} (buffer {b.rx_addr:#x}), CR3 {cr3:#x}')
    for k, (arg, name, brr, over8) in enumerate(SPEEDS):
        b.reset()
        _, r = b.step('RS_CONFIG', arg)
        baud = F_CK * (2 if r.over8() else 1) / max(1, r.brr())
        good &= line(f'L0-COM-03.{SUB[k]}', r.brr() == brr and r.over8() == over8, f'configure(..., {name})',
                     f'BRR {brr}, OVER8 {over8} ({F_CK * (2 if over8 else 1) / brr / 1e6:.3f} Mbit/s)',
                     f'BRR {r.brr()}, OVER8 {r.over8()} ({baud / 1e6:.3f} Mbit/s)')
    return good


def p2_custom(b, sc):
    good = True
    cid = 'L0-COM-04'
    _, r = b.step('RS_CUSTOM', LOOP_BAUD, 0)
    good &= line(f'{cid}.a', r.brr() == 170 and r.over8() == 0 and r.ue() == 1, 'configureCustom(..., 1000000, false)',
                 'BRR 170, OVER8 0, UE 1', f'BRR {r.brr()}, OVER8 {r.over8()}, UE {r.ue()}')
    cid = 'L0-COM-05'
    _, r = b.step('RS_OFF')
    good &= line(f'{cid}.a', r.ue() == 0, 'turnOffCommunication()', 'USART3 UE 0', f'UE {r.ue()}')
    _, r = b.step('RS_ON')
    good &= line(f'{cid}.b', r.ue() == 1, 'turnOnCommunication()', 'USART3 UE 1', f'UE {r.ue()}')
    good &= frame_on_scope(b, sc)
    b.reset()
    _, r = b.step('RS_CUSTOM', LOOP_BAUD, 1)
    good &= line('L0-COM-04.b', r.over8() == 1 and r.brr() == 170, 'configureCustom(..., 1000000, true)',
                 'OVER8 1, BRR 170 as without (Rs485Communication.h: "multiply communication speed by 2")',
                 f'OVER8 {r.over8()}, BRR {r.brr()}')
    return good


def frame_on_scope(b, sc):
    """One frame of 8 bytes 0x55 at 1 Mbit/s: PC10 (TX) on CH1, PB14 (DE) on CH4, trigger on DE rising."""
    cid = 'L0-COM-06'
    b.step('RS_FILL', FRAME, FRAME)
    sc.mux.route_pair('ch1', 'PC10', 'ch4', 'PB14')
    time.sleep(0.5)
    sc.s.set_timebase(20e-6, 60e-6)
    sc.s.set_edge_trigger(4, 1.65, sweep='NORMal')
    sc.s.run()
    time.sleep(0.5)
    b.step('RS_TX')
    time.sleep(0.3)
    sc.s.write(':STOP')
    time.sleep(0.15)
    t, tx = sc.s.waveform(1)
    _, de = sc.s.waveform(4)
    sc.mux.disable_all()
    bit = 1.0 / LOOP_BAUD
    if not (wf.is_switching(tx, 1.0) and wf.is_switching(de, 1.0)):
        return line(cid, False, 'one frame of 8 bytes 0x55 at 1 Mbit/s', 'PC10 and PB14 switch',
                    f'PC10 {min(tx):.2f}-{max(tx):.2f} V, PB14 {min(de):.2f}-{max(de):.2f} V')
    f = wf.frequency(t, tx)
    _, tf = wf.edges(t, tx)
    dr, df = wf.edges(t, de)
    good = line(f'{cid}.a', f is not None and abs(f - LOOP_BAUD / 2) <= 0.01 * LOOP_BAUD / 2 and len(tf) == 5 * N_BUF,
                'PC10 during the frame: 8 bytes 0x55 back to back', f'{LOOP_BAUD / 2e3:.0f} kHz ±1 %, {5 * N_BUF} falling edges',
                f'{"-" if f is None else f"{f / 1e3:.1f}"} kHz, {len(tf)} falling edges')
    want = (10 * N_BUF + 2 * 31 / 16) * bit  # RM0440: DEAT and DEDT count sample times, 1/16 bit
    ok = len(dr) == 1 and len(df) == 1 and tf and abs(df[0] - dr[0] - want) <= 2e-6 and dr[0] < tf[0]
    good &= line(f'{cid}.b', ok, 'PB14 (driver enable) around the frame: rises before the first start bit, one pulse',
                 f'{want * 1e6:.1f} us ±2 us (80 bits + 2 x 31/16 bit)',
                 f'{len(dr)} rise, {len(df)} fall' + (f', high {(df[0] - dr[0]) * 1e6:.1f} us, first start bit '
                                                      f'{(tf[0] - dr[0]) * 1e6:+.2f} us' if dr and df and tf else ''))
    return good


# ----------------------------------------------------------------------------------------------------------- P3


def p3_analog(b, sc):
    cid = 'L0-COM-07'
    _, r = b.step('AN_INIT')
    good = line(f'{cid}.a', r.mode('PC4') == 3 and r.dac_dor() == 0 and r.mode('PA6') == 3,
                'analog.init(): PC4 (reads the bus) and PA6 (drives it) analog, DAC2 at 0',
                'PC4 and PA6 mode 3, DAC2 DOR1 0 (DAC levels on PA6: L0-DAC-03/04)',
                f'PC4 mode {r.mode("PC4")}, PA6 mode {r.mode("PA6")}, DOR1 {r.dac_dor()}')
    rep, _ = b.step('AN_GET', 0)
    v = struct.unpack('<f', struct.pack('<I', rep['ret0']))[0]
    good &= line(f'{cid}.b', v == -10000.0, 'getAnalogCommValue() before spin.data.start()', 'NO_VALUE (-10000)', f'{v:g}')
    return good


# ----------------------------------------------------------------------------------------------------------- P4, P5


def p4_master(b, sc):
    good = True
    cid = 'L0-COM-08'
    b.step('SY_PWM', F_SYNC)
    _, r = b.step('SY_MASTER')
    mcr = r.mcr()
    good &= line(f'{cid}.a', mcr >> 12 & 3 == 2 and mcr >> 14 & 3 == 2 and mcr >> 17 & 1 == 1,
                 'initMaster(): positive pulse on SCOUT at each start of timer A, timer A counting',
                 'MCR SYNC_OUT 2, SYNC_SRC 2, TACEN 1', f'MCR {mcr:#x}: SYNC_OUT {mcr >> 12 & 3}, SYNC_SRC {mcr >> 14 & 3}, '
                 f'TACEN {mcr >> 17 & 1}')
    good &= line(f'{cid}.b', r.af('PB1') == 13, 'initMaster(): PB1 set for HRTIM SCOUT', 'alternate function 13 (RM0440)',
                 f'AF {r.af("PB1")}, mode {r.mode("PB1")} (2 is alternate: the user\'s task enables the pin)')
    b.step('SY_PIN')
    sc.mux.route('ch1', 'PB1')
    time.sleep(0.5)
    sc.s.set_timebase(2e-6)
    sc.s.set_edge_trigger(1, 1.65, sweep='AUTO')
    sc.s.single()
    t, v = sc.s.waveform(1)
    f = wf.frequency(t, v) if wf.is_switching(v, 1.0) else None
    sc.s.set_timebase(50e-9)
    sc.s.single()
    t, v = sc.s.waveform(1)
    sc.mux.disable_all()
    rise, fall = wf.edges(t, v)
    w = next((y - x for x in rise for y in fall if y > x), None)
    want = 16 / F_HRTIM
    good &= line('L0-COM-09', f is not None and abs(f - F_SYNC) <= 0.005 * F_SYNC and w is not None
                 and abs(w - want) <= 30e-9, 'SCOUT pulse on PB1 (MUX CH1) with the pin enabled',
                 f'{F_SYNC / 1e3:.0f} kHz ±0.5 %, {want * 1e9:.0f} ns ±30 ns (16 HRTIM clock periods; MUX edges 6-21 ns)',
                 'flat' if f is None else f'{f / 1e3:.2f} kHz, ' + ('no pulse in the window' if w is None else f'{w * 1e9:.0f} ns'))
    return good


def p5_slave(b, sc):
    b.step('SY_PWM', F_SYNC)
    _, r = b.step('SY_SLAVE')
    mcr = r.mcr()
    good = line('L0-COM-10.a', mcr >> 8 & 3 == 3 and mcr >> 10 & 1 == 1 and mcr >> 16 & 1 == 1,
                'initSlave(): master timer reset by an external event on SCIN, master timer counting',
                'MCR SYNC_IN 3, SYNCRSTM 1, MCEN 1',
                f'MCR {mcr:#x}: SYNC_IN {mcr >> 8 & 3}, SYNCRSTM {mcr >> 10 & 1}, MCEN {mcr >> 16 & 1}')
    good &= line('L0-COM-10.b', r.mode('PB6') == 2 and r.af('PB6') == 12, 'initSlave(): PB6 as HRTIM SCIN (Twist 1.4.2)',
                 'mode 2, alternate function 12', f'mode {r.mode("PB6")}, AF {r.af("PB6")}')
    return good


# ----------------------------------------------------------------------------------------------------------- P6


def p6_loops(b, sc):
    """Through two MUX channels joined by TP1-TP3 (ch1-ch2), the injector off."""
    return loop_rs485(b, sc.mux) & loop_analog(b, sc.mux)


def frame(b, rnd):
    """Sends one random frame; @return (received as sent, callbacks so far)."""
    words = [rnd.getrandbits(32), rnd.getrandbits(32)]
    b.step('RS_FILL', *words)
    b.step('RS_TX')
    time.sleep(0.05)
    rep, _ = b.step('RS_READ')
    return [rep['ret0'], rep['ret1']] == words, rep['ret2']


def loop_rs485(b, mux):
    good = True
    rnd = random.Random()
    for sub, baud in (('a', LOOP_BAUD), ('b', 2656250)):
        mux.disable_all()
        b.reset()
        b.step('RS_CUSTOM', baud, 0)
        mux.route_many({'ch1': 'PC10', 'ch2': 'PC11'})
        time.sleep(0.3)
        got = [frame(b, rnd) for _ in range(LOOP_FRAMES)]
        n_ok, calls = sum(ok for ok, _ in got), got[-1][1]
        ok = n_ok == LOOP_FRAMES and calls == LOOP_FRAMES
        good &= line(f'L0-COM-20.{sub}', ok if sub == 'a' else 'INFO',
                     f'{LOOP_FRAMES} frames of {N_BUF} random bytes at {baud / 1e6:g} Mbit/s, PC10 looped to PC11 through the MUX',
                     f'all received as sent, {LOOP_FRAMES} callbacks' if sub == 'a' else 'recorded (MUX path limit)',
                     f'{n_ok}/{LOOP_FRAMES} as sent, {calls} callbacks')
    b.step('RS_OFF')
    c0 = b.step('RS_READ')[0]['ret2']
    b.step('RS_FILL', FRAME, FRAME)
    b.step('RS_TX')
    time.sleep(0.1)
    c1 = b.step('RS_READ')[0]['ret2']
    good &= line('L0-COM-21.a', c1 == c0, 'startTransmission() after turnOffCommunication()', 'nothing received',
                 f'{c1 - c0} callback(s)')
    mux.disable_all()
    b.reset()
    b.step('RS_CUSTOM', LOOP_BAUD, 0)
    mux.route_many({'ch1': 'PC10', 'ch2': 'PC11'})
    time.sleep(0.3)
    b.step('RS_OFF')
    b.step('RS_ON')
    ok, calls = frame(b, rnd)
    good &= line('L0-COM-21.b', ok and calls == 1, 'a frame after turnOffCommunication() then turnOnCommunication()',
                 'received as sent, 1 callback', f'{"as sent" if ok else "not as sent"}, {calls} callback(s)')
    mux.disable_all()
    return good


def loop_analog(b, mux):
    """PA6 (DAC2) looped to PC4 (ADC2), joined on the Twist. The route is closed only after analog.init(): the
    bootloader leaves PC4 driving USART1 TX (#79)."""
    mux.disable_all()
    b.reset()
    b.step('AN_INIT')
    mux.route_many({'ch1': 'PA6', 'ch2': 'PC4'})
    time.sleep(0.3)
    b.step('AN_START')
    good, pts = True, []
    for k, n in enumerate(AN_LEVELS):
        b.step('AN_SET', n)
        time.sleep(0.05)
        vals = [struct.unpack('<f', struct.pack('<I', b.step('AN_GET', 4)[0]['ret0']))[0] for _ in range(5)]
        v = statistics.median(vals)
        pts.append(v)
        good &= line(f'L0-COM-22.{SUB[k]}', abs(v - n) <= AN_TOL, f'getAnalogCommValue() with setAnalogCommValue({n}), PA6 '
                     'looped to PC4 through the MUX', f'{n} ±{AN_TOL}', f'{v:.1f} (median of 5, spread {max(vals) - min(vals):.0f})')
    mux.disable_all()
    return good


# ----------------------------------------------------------------------------------------------------------- main


def blocked(reason, only=None):
    for cid, what in CASES:
        if only is None or cid in only:
            th.line(cid, 'BLOCKED', what, '-', reason)
    return 0


def run_profile(name, fn, b, sc, first):
    t0 = time.monotonic()
    if b.reset() is None:
        th.line(first, 'FAIL', f'{name}: fresh boot', 'report reachable', 'firmware did not boot after the reset')
        return False
    try:
        ok = fn(b, sc)
    except Exception as e:  # noqa: BLE001 - a step that never returns must not hide the remaining profiles
        th.line(first, 'FAIL', f'{name} stopped', 'every step acknowledged', f'{type(e).__name__}: {e}')
        sc.mux.disable_all()
        ok = False
    print(f'== {name}: {time.monotonic() - t0:.0f} s, {len(b.log)} steps so far', flush=True)
    return ok


def main():
    t_start = time.monotonic()
    if '--run' not in sys.argv and os.environ.get('CORE_TARGET') != '1':
        return blocked('on-target: run tests/run_all.sh --l0 --target (reflashes the CUT, needs the SPOC bench)')
    import rigol_mho
    from spoc import boards
    from mux_controller import MuxController
    mux_port = boards.find('mux')
    if not mux_port:
        return blocked('MUX Spin not found (bash tests/common/spoc_preflight.sh)')
    out = os.environ.get('CORE_TEST_OUT') or tempfile.mkdtemp(prefix='target_com_')
    flash_log = os.path.join(out, 'target_communication_flash.log')
    rc = th.flash(ENV, flash_log)
    if rc != 0:
        th.line('L0-COM-01', 'FAIL', 'env COM builds and flashes over the ST-Link', 'pio upload exit 0',
                f'exit {rc}, see {os.path.basename(flash_log)}')
        blocked('flash failed', [c for c, _ in CASES[1:]])
        return 1
    b = Bench()
    scope = rigol_mho.RigolScope(rigol_mho.open_transport())
    mux = MuxController(mux_port)
    mux.connect()
    good = True
    try:
        mux.disable_all()
        sc = Scope(scope, mux)
        boot = b.wait_boot()
        good &= line('L0-COM-01', boot is not None, 'env COM builds, flashes and answers over SWD',
                     f'pio upload exit 0, magic {MAGIC:#010x}', 'no report' if boot is None else
                     f"magic {boot['magic']:#010x}, boot {boot['boot_count']}")
        if boot is None:
            return 1
        good &= run_profile('P1 rs485.configure', p1_rs485, b, sc, 'L0-COM-02')
        good &= run_profile('P2 rs485 custom, frame', p2_custom, b, sc, 'L0-COM-04')
        good &= run_profile('P3 analog bus', p3_analog, b, sc, 'L0-COM-07')
        good &= run_profile('P4 sync master', p4_master, b, sc, 'L0-COM-08')
        good &= run_profile('P5 sync slave', p5_slave, b, sc, 'L0-COM-10')
        if os.environ.get('CORE_NIGHTLY') == '1' or '--run' in sys.argv:
            good &= run_profile('P6 loopbacks', p6_loops, b, sc, 'L0-COM-20')
        else:
            blocked('nightly tier: tests/run_all.sh --l0 --target --nightly (or run.sh --run)', NIGHTLY)
        b.reset()  # leave the CUT with nothing driven
    finally:
        mux.disable_all()
        mux.close()
        scope.display_only(1, 2, 3, 4)
    line('L0-COM-23', 'INFO', 'module duration (flash, profiles, scope)', 'recorded',
         f'{time.monotonic() - t_start:.0f} s, {len(b.log)} steps')
    return 0 if good else 1


if __name__ == '__main__':
    sys.exit(main())
