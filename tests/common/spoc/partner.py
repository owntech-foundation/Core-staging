#!/usr/bin/env python3
"""Host side of Core-Partner (tests/firmware/partner, Core-staging#169, ADR 0018): the partner Spin's ThingSet shell.

The partner drives no header pin until it is asked; release() puts every header pin back to high-Z, and every pair
test ends with it (then the bench holds the partner in reset-halt, Core-staging#170).

    from spoc.partner import Partner
    with Partner() as p:          # finds the port by its ThingSet root 'Partner'
        p.set_pin('PB6', 'output', 1)
        p.release()
"""
from __future__ import annotations

import time

import serial

try:
    from . import boards
    from .thingset import ThingSetShell
except ImportError:
    import boards
    from thingset import ThingSetShell

MODES = {'highz': 0, 'input': 1, 'pullup': 2, 'pulldown': 3, 'output': 4}
VERSION = 1


class PartnerError(RuntimeError):
    pass


class Partner:
    def __init__(self, port: str | None = None, verbose: bool = False) -> None:
        self.port = port or boards.find('partner')
        if not self.port:
            raise PartnerError('partner Spin not found (ThingSet root "Partner"): is it fitted and flashed (env PARTNER)?')
        self.verbose = verbose
        self._ser: serial.Serial | None = None
        self._shell: ThingSetShell | None = None

    # ------------------------------------------------------------------ session

    def __enter__(self) -> 'Partner':
        self.connect()
        return self

    def __exit__(self, *exc) -> None:
        try:
            if self._shell is not None:
                self.release()
        finally:
            self.close()

    def connect(self) -> None:
        self._ser = serial.Serial(self.port, 115200, timeout=0.2, write_timeout=1.0)
        self._shell = ThingSetShell(self._ser, verbose=self.verbose)
        for _ in range(3):
            if self._shell.enter_thingset():
                break
            time.sleep(0.5)
        else:
            raise PartnerError(f'could not enter the ThingSet shell on the partner ({self.port})')
        v = self.get('Partner/rVersion')
        if int(v) != VERSION:
            raise PartnerError(f'Core-Partner version {v}, this host side speaks {VERSION}: reflash env PARTNER')

    def close(self) -> None:
        if self._ser is not None:
            self._ser.close()
        self._ser = self._shell = None

    def get(self, path: str) -> str:
        ok, value = self._sh().get_value(path)
        if not ok or value is None:
            raise PartnerError(f'read {path} failed')
        return value

    def set(self, path: str, value) -> None:
        if isinstance(value, bool):
            value = 'true' if value else 'false'
        ok, reply = self._sh().set_value(path, str(value))
        if not ok:
            raise PartnerError(f'write {path} = {value} failed: {reply.strip()!r}')

    def _sh(self) -> ThingSetShell:
        if self._shell is None:
            raise PartnerError('not connected')
        return self._shell

    def _rc(self, group: str, what: str) -> None:
        rc = int(self.get(f'{group}/rRc'))
        if rc != 0:
            raise PartnerError(f'{what}: rc {rc}')

    # ------------------------------------------------------------------ partner

    def release(self) -> int:
        """Every header pin back to high-Z, USART3 and the SCIN interrupt stopped. Returns the header pins still not
        in analog mode (0 expected)."""
        self.set('Partner/xRelease', True)
        return int(self.get('Partner/rNonAnalog'))

    def boot_count(self) -> int:
        return int(self.get('Partner/rBoot'))

    # ------------------------------------------------------------------ pins

    @staticmethod
    def _pin(name: str) -> tuple[int, int]:
        name = name.upper()
        if len(name) < 3 or name[0] != 'P' or name[1] not in 'ABCD':
            raise PartnerError(f'not a pin name: {name}')
        return 'ABCD'.index(name[1]), int(name[2:])

    def set_pin(self, name: str, mode: str, level: int = 0) -> None:
        port, num = self._pin(name)
        self.set('Pin/wPort', port)
        self.set('Pin/wPin', num)
        self.set('Pin/wMode', MODES[mode])
        self.set('Pin/wLevel', bool(level))
        self.set('Pin/xApply', True)
        self._rc('Pin', f'set {name} {mode}')

    def read_pin(self, name: str) -> int:
        port, num = self._pin(name)
        self.set('Pin/wPort', port)
        self.set('Pin/wPin', num)
        return 1 if self.get('Pin/rLevel').lower() in ('true', '1') else 0

    # ------------------------------------------------------------------ USART3 (RS485 pins)

    def uart_start(self, baud: int, de: bool = False) -> None:
        self.set('Uart/wBaud', baud)
        self.set('Uart/wDe', de)
        self.set('Uart/xStart', True)
        self._rc('Uart', f'start USART3 at {baud} bit/s')

    def uart_send(self, data: bytes) -> None:
        if len(data) > 32:
            raise PartnerError('at most 32 bytes per send')
        self.set('Uart/wTx', data.hex().upper())
        self.set('Uart/xSend', True)
        self._rc('Uart', f'send {data.hex()}')

    def uart_received(self) -> tuple[int, bytes, int]:
        """(bytes received since start or clear, the last 32 of them, receive errors)."""
        n = int(self.get('Uart/rRxCount'))
        tail = bytes.fromhex(self.get('Uart/rRx').strip('"'))
        return n, tail, int(self.get('Uart/rErrors'))

    def uart_clear(self) -> None:
        self.set('Uart/xClear', True)

    # ------------------------------------------------------------------ sync

    def pulse(self, width_us: int = 1, period_us: int = 5, count: int = 1) -> None:
        """Pulses on PB1 (SCOUT), at most 1000 and 10 ms in all."""
        self.set('Sync/wPulseUs', width_us)
        self.set('Sync/wPeriodUs', period_us)
        self.set('Sync/wCount', count)
        self.set('Sync/xPulse', True)
        self._rc('Sync', 'pulse')

    def arm_scin(self, pin: str = 'PB6') -> None:
        """Count rising edges on the SCIN pin, PB6 or PB2 (Core-staging#165)."""
        port, num = self._pin(pin)
        if port != 1 or num not in (2, 6):
            raise PartnerError('SCIN is PB2 or PB6')
        self.set('Sync/wScinPin', num)
        self.set('Sync/xArm', True)
        self._rc('Sync', f'arm {pin}')

    def scin_edges(self) -> tuple[int, int, int]:
        """(rising edges since arm, first and last edge in µs after arm)."""
        return (int(self.get('Sync/rEdges')), int(self.get('Sync/rFirstUs')), int(self.get('Sync/rLastUs')))
