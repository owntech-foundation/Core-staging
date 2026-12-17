#!/usr/bin/env python3
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file spin_header_check.py
## @brief Build tier: the devicetree map of the Spin header (spin_header.dtsi) agrees with GpioHAL (Core-staging#166).
##
## Two tables say which MCU pin each Spin header pin is: the `gpio-map` of zephyr/boards/owntech/spin/spin_header.dtsi
## (used by the shield overlays) and GpioHAL::getGpioDevice()/getPinNumber() (used by spin.gpio). The check fails when
## two header pins map to the same MCU pin in the devicetree, or when the two tables disagree on a pin they both list.
## Pins only one table lists are reported, not failed (NRST, pin 59, is only in the devicetree).
##
## @par Usage
##   python3 tools/spin_header_check.py [--self-test] [--summary FILE]
import argparse
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DTSI = os.path.join(REPO, 'zephyr/boards/owntech/spin/spin_header.dtsi')
GPIOHAL = os.path.join(REPO, 'zephyr/modules/owntech_spin_api/zephyr/src/GpioHAL.cpp')


def dtsi_map(text):
    """@return {header pin: 'PA8'} from the gpio-map, and the list of entries in order."""
    entries = [(int(pin), f'P{port.upper()}{int(num)}')
               for pin, port, num in re.findall(r'<\s*(\d+)\s+0\s+&gpio([a-g])\s+(\d+)\s+0\s*>', text)]
    return dict(entries), entries


def function_body(text, name):
    start = text.index(name)
    i = text.index('{', start)
    depth = 0
    for j in range(i, len(text)):
        depth += {'{': 1, '}': -1}.get(text[j], 0)
        if depth == 0:
            return text[i:j + 1]
    raise ValueError(name)


def gpiohal_map(text):
    """@return {header pin: 'PA8'} from GpioHAL: the port from getGpioDevice()'s pin-number switch, the bit from
    getPinNumber()'s pin-number branch."""
    numbers = {}
    body = function_body(text, 'GpioHAL::getPinNumber')
    branch = body[body.index('/* Pin number */'):]
    for pin, bit in re.findall(r'pin\s*==\s*(\d+)\s*\)\s*return\s+(\d+)', branch):
        numbers[int(pin)] = int(bit)
    ports = {}
    body = function_body(text, 'GpioHAL::getGpioDevice')
    branch = body[body.index('/* Pin number */'):]
    pending = []
    for token in re.finditer(r'case\s+(\d+)\s*:|return\s+GPIO_([A-G])', branch):
        if token.group(1):
            pending.append(int(token.group(1)))
        else:
            for pin in pending:
                ports[pin] = token.group(2)
            pending = []
    return {pin: f'P{ports[pin]}{numbers[pin]}' for pin in numbers if pin in ports}


def check(dtsi_text, hal_text):
    """@return (errors, notes)"""
    errors, notes = [], []
    dt, entries = dtsi_map(dtsi_text)
    seen = {}
    for pin, mcu in entries:
        if mcu in seen:
            errors.append(f'spin_header.dtsi maps pins {seen[mcu]} and {pin} both to {mcu}')
        seen.setdefault(mcu, pin)
    hal = gpiohal_map(hal_text)
    for pin in sorted(set(dt) & set(hal)):
        if dt[pin] != hal[pin]:
            errors.append(f'pin {pin}: spin_header.dtsi says {dt[pin]}, GpioHAL says {hal[pin]}')
    for pin in sorted(set(dt) - set(hal)):
        notes.append(f'pin {pin} ({dt[pin]}) is only in spin_header.dtsi')
    for pin in sorted(set(hal) - set(dt)):
        notes.append(f'pin {pin} ({hal[pin]}) is only in GpioHAL')
    if not dt or not hal:
        errors.append('a table could not be read (spin_header.dtsi or GpioHAL.cpp changed shape)')
    return errors, notes


def self_test():
    dtsi = '<10 0 &gpioc 8 0>, <12 0 &gpioc 8 0>, <14 0 &gpioa 9 0>;'
    hal = ('GpioHAL::getPinNumber(uint8_t pin) { /* Pin number */ if (pin == 10) return 8; '
           'else if (pin == 12) return 8; else if (pin == 14) return 9; } '
           'GpioHAL::getGpioDevice(uint8_t pin) { /* Pin number */ switch (pin) { case 12: case 14: return GPIO_A; '
           'case 10: return GPIO_C; } }')
    errors, _ = check(dtsi, hal)
    assert any('pins 10 and 12 both to PC8' in e for e in errors), errors
    assert any('pin 12: spin_header.dtsi says PC8, GpioHAL says PA8' in e for e in errors), errors
    errors, _ = check(dtsi.replace('<12 0 &gpioc 8 0>', '<12 0 &gpioa 8 0>'), hal)
    assert errors == [], errors
    print('self-test: ok')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--self-test', action='store_true')
    ap.add_argument('--summary')
    args = ap.parse_args()
    if args.self_test:
        self_test()
        return 0
    errors, notes = check(open(DTSI).read(), open(GPIOHAL).read())
    lines = ['### Spin header map (spin_header.dtsi against GpioHAL)', '']
    lines += [f'- **{e}**' for e in errors] or ['Every pin agrees, and no MCU pin is mapped twice.']
    lines += [f'- {n}' for n in notes]
    text = '\n'.join(lines) + '\n'
    print(text)
    if args.summary:
        open(args.summary, 'a').write(text)
    for e in errors:
        print(f'::error file=zephyr/boards/owntech/spin/spin_header.dtsi::{e}')
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
