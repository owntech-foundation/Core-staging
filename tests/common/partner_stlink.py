#!/usr/bin/env python3
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file partner_stlink.py
## @brief The partner Spin's ST-Link (ADR 0018, Core-staging#170): check it, halt the partner, let it run.
##
## The bench PC sees two ST-Links: the CUT's (SPOC_CUT_STLINK, cut_stlink.py, #189) and the partner's (ST-Link #2,
## SPOC_PARTNER_STLINK). Every OpenOCD call to the partner goes through tests/common/spoc_partner.cfg, which has no
## default probe. check() refuses a setting that could reach the CUT:
##   - no partner on the bench (setting unset, one ST-Link, no Spin answers as the partner): no partner, not an error;
##   - setting unset with the partner Spin or a second ST-Link plugged: MISSING;
##   - setting not plugged, equal to SPOC_CUT_STLINK, or a probe whose chip is the CUT: MISSING;
##   - the chip behind the probe is not the partner (its USB serial, SPOC_PARTNER_USB or spoc.boards): MISSING.
## halt() holds the partner in reset-halt through its ST-Link, so its header pins stay in their reset state (analog,
## high-Z) and it leaves USB; run() resets it and lets Core-Partner boot (every header pin high-Z until the host asks).
##
## @par Usage
##   python3 tests/common/partner_stlink.py           # one line, "OK ...", "NONE ..." or "MISSING ...", exit 1 on MISSING
##   python3 tests/common/partner_stlink.py halt|run|state
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cut_stlink  # noqa: E402

CFG = os.path.join(HERE, 'spoc_partner.cfg')
VAR = 'SPOC_PARTNER_STLINK'
FIX = f'export {VAR}=<serial of the partner Spin\'s ST-Link> (the runner: its .env, tests/runner/install.sh)'


def check(serials, setting, chip_of, partner_usb, cut_usb, cut_probe):
    """@brief The verdict on the partner's probe. serials: ST-Links plugged; setting: SPOC_PARTNER_STLINK or None;
    chip_of(probe): the USB serial of the chip behind it, or None; partner_usb, cut_usb: the Spins' USB serials, or
    None; cut_probe: SPOC_CUT_STLINK or None. @return (ok, text); ok is None when the bench has no partner."""
    if setting and setting not in serials:
        return False, f'{VAR}={setting} is not plugged (ST-Links seen: {", ".join(serials) or "none"}). Fix: {FIX}'
    if not setting:
        if partner_usb or len(serials) > 1:
            seen = f'partner Spin {partner_usb} on USB' if partner_usb else f'{len(serials)} ST-Links plugged'
            return False, f'{seen} and {VAR} unset: nothing can halt or flash the partner safely. Fix: {FIX}'
        return None, f'no partner Spin on this bench ({VAR} unset, one ST-Link, no Spin answers as the partner)'
    if cut_probe and setting == cut_probe:
        return False, f'{VAR}={setting} is the CUT\'s ST-Link (SPOC_CUT_STLINK). Fix: {FIX}'
    chip = chip_of(setting)
    if chip is None:
        return False, f'no chip ID read through ST-Link {setting}. Fix: check the partner is powered and its SWD cable'
    if cut_usb and chip == cut_usb:
        return False, f'ST-Link {setting} reaches the CUT (chip {chip}), not the partner. Fix: {FIX}'
    if partner_usb is None:
        return True, f'ST-Link {setting} reaches chip {chip}, not the CUT (no Spin answers as the partner: pairing not checked)'
    if chip != partner_usb:
        return False, f'ST-Link {setting} reaches chip {chip}, not the partner ({partner_usb}). Fix: {FIX}'
    return True, f'ST-Link {setting} reaches the partner (chip {chip})'


def ocd(*commands, timeout=30):
    """@brief OpenOCD on the partner's probe ($SPOC_PARTNER_STLINK; spoc_partner.cfg stops when it is unset)."""
    return cut_stlink.openocd(CFG, VAR, os.environ.get(VAR) or None, *commands, timeout=timeout)


def chip_usb_serial(probe):
    return cut_stlink.chip_usb_serial(probe, CFG, VAR)


def usb_serial_of(role, env):
    """@brief The USB serial of the Spin that answers as `role`: $env, else spoc.boards; None when unknown."""
    if os.environ.get(env):
        return os.environ[env]
    try:
        from serial.tools import list_ports
        from spoc.boards import find
    except ImportError:
        return None
    port = find(role, tries=1)
    for p in list_ports.comports():
        if port and p.device == port:
            return p.serial_number
    return None


def state():
    """@brief 'halted', 'running' or another OpenOCD target state, None when OpenOCD did not reach the partner.
    Reading it does not halt or reset the partner."""
    out = ocd('init', 'echo "STATE [stm32g4x.cpu curstate]"')
    for line in out.splitlines():
        if line.startswith('STATE '):
            return line.split()[1]
    return None


def halt():
    """@brief Reset-halt: the partner's core stops at its reset vector, its pins in their reset state. @return state()."""
    ocd('init', 'reset halt')
    return state()


def run():
    """@brief Reset and run: Core-Partner boots, every header pin high-Z until the host asks. @return state()."""
    ocd('init', 'reset run')
    return state()


def main(argv):
    if argv[1:] == ['halt']:
        print(halt())
        return 0
    if argv[1:] == ['run']:
        print(run())
        return 0
    if argv[1:] == ['state']:
        print(state())
        return 0
    ok, text = check(cut_stlink.stlink_serials(), os.environ.get(VAR) or None, chip_usb_serial,
                     usb_serial_of('partner', 'SPOC_PARTNER_USB'), usb_serial_of('cut', 'SPOC_CUT_USB'),
                     os.environ.get('SPOC_CUT_STLINK') or None)
    print({True: 'OK partner ST-Link: ', None: 'NONE partner: ', False: 'MISSING partner ST-Link: '}[ok] + text)
    return 1 if ok is False else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
