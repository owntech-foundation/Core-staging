#!/usr/bin/env python3
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file cut_stlink.py
## @brief Checks that OpenOCD reaches the CUT, not the partner Spin, when the bench has more than one ST-Link.
##
## With the partner Spin of the SPOC pair (ADR 0018) the bench PC sees two ST-Links. OpenOCD with no `adapter serial`
## takes the first it finds: on 2026-12-15 that was the partner's, so bench_restore, the target modules and a
## labelled run flashed the partner while the scope measured the CUT (Core-staging#189). Every OpenOCD call of the
## harness goes through tests/common/spoc_cut.cfg, which names the probe in $SPOC_CUT_STLINK. This script checks
## that setting before a campaign flashes anything:
##   - more than one ST-Link plugged and SPOC_CUT_STLINK unset: MISSING, with the serials seen;
##   - SPOC_CUT_STLINK names a probe that is not plugged: MISSING;
##   - the chip behind the probe is not the CUT (its unique ID, as the CUT's USB serial shows it): MISSING.
## The CUT's USB serial comes from SPOC_CUT_USB, else from the Spin that answers as the CUT (spoc.boards). When
## neither is known (the CUT runs a test firmware without ThingSet), the pairing is not checked and the line says so.
##
## @par Usage
##   python3 tests/common/cut_stlink.py      # one line, "OK ..." or "MISSING ...: why. Fix: ...", exit 0 when OK
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(HERE, 'spoc_cut.cfg')
SYSFS_USB = '/sys/bus/usb/devices'
ST_VID = '0483'
ST_LINK_PIDS = ('3748', '374b', '374d', '374e', '374f', '3752', '3753', '3754')
UID_ADDR = 0x1FFF7590   # STM32G4 96-bit unique device ID; Zephyr's USB serial is word 1 then word 0, in hex


def usb_serial(words):
    """@brief The USB serial a Spin reports (Zephyr hwinfo) for the first two words of its chip's unique ID."""
    return f'{words[1]:08X}{words[0]:08X}'


def stlink_serials(sysfs=SYSFS_USB):
    """@brief Serial numbers of the ST-Links on USB, sorted."""
    found = []
    for dev in sorted(os.listdir(sysfs)) if os.path.isdir(sysfs) else []:
        def attr(name):
            try:
                with open(os.path.join(sysfs, dev, name)) as f:
                    return f.read().strip()
            except OSError:
                return ''
        if attr('idVendor') == ST_VID and attr('idProduct') in ST_LINK_PIDS and attr('serial'):
            found.append(attr('serial'))
    return sorted(set(found))


def openocd(cfg, var, probe, *commands, timeout=30):
    """@brief Runs OpenOCD with configuration `cfg`, its probe named by environment variable `var` = `probe` (None:
    unset), then `commands` and shutdown. @return OpenOCD's output (stdout and stderr), '' when it could not run."""
    sys.path.insert(0, HERE)
    from openocd_dir import openocd_dir
    ocd = openocd_dir()
    env = dict(os.environ)
    env.pop(var, None)
    if probe:
        env[var] = probe
    args = [os.path.join(ocd, 'bin', 'openocd'), '-d0', '-s', os.path.join(ocd, 'openocd', 'scripts'), '-f', cfg]
    for c in commands + ('shutdown',):
        args += ['-c', c]
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return r.stdout + r.stderr


def chip_usb_serial(probe, cfg=CFG, var='SPOC_CUT_STLINK'):
    """@brief The USB serial of the chip behind ST-Link `probe` (None: OpenOCD's default probe), or None."""
    out = openocd(cfg, var, probe, 'init', f'mdw {UID_ADDR:#x} 2')
    for line in out.splitlines():
        if line.lower().startswith(f'{UID_ADDR:#x}:'):
            p = line.split()
            if len(p) >= 3:
                return usb_serial([int(p[1], 16), int(p[2], 16)])
    return None


def cut_usb_serial():
    """@brief The CUT's USB serial: SPOC_CUT_USB, else the Spin that answers as the CUT; None when unknown."""
    if os.environ.get('SPOC_CUT_USB'):
        return os.environ['SPOC_CUT_USB']
    try:
        from serial.tools import list_ports
        from spoc.boards import find
    except ImportError:
        return None
    port = find('cut', tries=1)
    for p in list_ports.comports():
        if port and p.device == port:
            return p.serial_number
    return None


def check(serials, setting, chip_of, cut_usb):
    """@brief The verdict on the CUT's probe. serials: ST-Links plugged; setting: SPOC_CUT_STLINK or None;
    chip_of(probe or None): the USB serial of the chip behind it, or None; cut_usb: the CUT's, or None.
    @return (ok, one line of text)."""
    fix = 'export SPOC_CUT_STLINK=<serial of the ST-Link on the CUT> (the runner: its .env, tests/runner/install.sh)'
    if setting and setting not in serials:
        return False, (f'SPOC_CUT_STLINK={setting} is not plugged (ST-Links seen: {", ".join(serials) or "none"}). '
                       f'Fix: plug it, or {fix}')
    if not setting and len(serials) > 1:
        return False, (f'{len(serials)} ST-Links plugged ({", ".join(serials)}) and SPOC_CUT_STLINK unset: OpenOCD '
                       f'would take the first it finds. Fix: {fix}')
    chip = chip_of(setting)
    probe = setting or (serials[0] if serials else 'default')
    if chip is None:
        return False, f'no chip ID read through ST-Link {probe}. Fix: check the Spin is powered and its SWD cable'
    if cut_usb is None:
        return True, f'ST-Link {probe} reaches chip {chip} (the CUT does not answer as the CUT: pairing not checked)'
    if chip != cut_usb:
        return False, (f'ST-Link {probe} reaches chip {chip}, not the CUT ({cut_usb}). Fix: {fix}')
    return True, f'ST-Link {probe} reaches the CUT (chip {chip})'


def main():
    ok, text = check(stlink_serials(), os.environ.get('SPOC_CUT_STLINK') or None, chip_usb_serial, cut_usb_serial())
    print(('OK CUT ST-Link: ' if ok else 'MISSING CUT ST-Link: ') + text)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
