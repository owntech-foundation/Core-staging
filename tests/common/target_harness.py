#!/usr/bin/env python3
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file target_harness.py
## @brief Shared helpers of the on-target tests (a Spin + ST-Link): build and flash a test env, find a
##        symbol, read and write target RAM over SWD without halting, drive a command/acknowledge protocol that
##        rides through resets, print result lines. Standard library only.
import json
import os
import struct
import subprocess
import sys
import tempfile
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
PIO = os.path.expanduser(os.environ.get('PIO', '~/.platformio/penv/bin/pio'))
PKG = os.path.expanduser(os.environ.get('PLATFORMIO_PACKAGES_DIR', '~/.platformio/packages'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from openocd_dir import openocd_dir  # noqa: E402  (OpenOCD 3.1200.0, see openocd_dir.py)
OCD_DIR = openocd_dir(PKG)
OPENOCD = os.path.join(OCD_DIR, 'bin', 'openocd')
OPENOCD_SCRIPTS = os.path.join(OCD_DIR, 'openocd', 'scripts')
NM = os.path.join(PKG, 'toolchain-gccarmnoneeabi', 'bin', 'arm-none-eabi-nm')
# ST-Link interface, the probe named by $SPOC_CUT_STLINK, STM32G4: two ST-Links on the bench (Core-staging#189).
SPOC_CUT_CFG = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'spoc_cut.cfg')


def elf(env):
    return os.path.join(REPO, '.pio', 'build', env, 'firmware.elf')


# A build that fails because PlatformIO could not clone a library (GitHub or DNS down) is a bench fault, not a
# firmware fault (Core-staging#131): flash() retries it once, and reports NETWORK_RC if the clone fails again, so the
# caller reports BLOCKED (flash_verdict) instead of a new FAIL.
NETWORK_RC = 75   # EX_TEMPFAIL
NETWORK_SIGNS = ("VCSBaseException: VCS: Could not process command ['git', 'clone'",)
NETWORK_RETRY_S = 30


def network_failure(log_path):
    """@brief True when the build log shows a library clone that failed (network), see NETWORK_SIGNS."""
    try:
        with open(log_path, errors='replace') as f:
            text = f.read()
    except OSError:
        return False
    return any(sign in text for sign in NETWORK_SIGNS)


def flash_verdict(rc):
    """@brief Verdict of a build-and-flash criterion: PASS, BLOCKED when a library clone failed twice, else FAIL."""
    return 'PASS' if rc == 0 else 'BLOCKED' if rc == NETWORK_RC else 'FAIL'


def flash_result(rc, log_path):
    """@brief Measured text of a build-and-flash criterion."""
    log = os.path.basename(log_path)
    if rc == NETWORK_RC:
        return f'a library clone failed twice (network, Core-staging#131), see {log}'
    return f'exit {rc}, see {log}'


def flash(env, log_path):
    """@brief Builds and flashes env over the ST-Link; restores zephyr/CMakeLists.txt's board lines. A failed library
    clone is retried once (the first log is kept as <log>.try1). @return rc, NETWORK_RC when the clone failed twice."""
    rc = _flash_once(env, log_path)
    if rc != 0 and network_failure(log_path):
        os.replace(log_path, log_path + '.try1')
        print(f'{env}: a library clone failed (network); retrying in {NETWORK_RETRY_S} s', flush=True)
        time.sleep(NETWORK_RETRY_S)
        rc = _flash_once(env, log_path)
        if rc != 0 and network_failure(log_path):
            return NETWORK_RC
    return rc


def _flash_once(env, log_path):
    # A fresh build folder needs Kconfig/ before Zephyr's CMake runs (Kconfig.modules).
    os.makedirs(os.path.join(REPO, '.pio', 'build', env, 'Kconfig'), exist_ok=True)
    # The envs' pre-scripts (owntech/scripts/pre_stlink.py, pre_usb.py) rewrite the console line of the tracked
    # spin.dts; put back what was there, so a campaign does not leave the tree modified (record: "-dirty").
    dts = os.path.join(REPO, 'zephyr', 'boards', 'owntech', 'spin', 'spin.dts')
    with open(dts) as f:
        dts_before = f.read()
    with open(log_path, 'w') as f:
        r = subprocess.run([PIO, 'run', '-e', env, '-t', 'upload'], cwd=REPO, stdout=f, stderr=subprocess.STDOUT)
    subprocess.run([sys.executable, os.path.join(REPO, 'tools', 'restore_board_lines.py')], cwd=REPO)
    with open(dts) as f:
        if f.read() != dts_before:
            with open(dts, 'w') as g:
                g.write(dts_before)
    if r.returncode == 0:
        clear_safety_record()
    return r.returncode


# The Safety API latches a fault in the TAMP backup registers (safety_supervision.c), which survive a reset and a
# reflash. A test that injected a fault would leave the next test's firmware with its outputs refused until
# clearFault(), so every flash starts from a clean record: backup-domain write access (RCC_APB1ENR1.PWREN,
# PWR_CR1.DBP), TAMP_BKP0R = 0 (the record's magic word), then a reset.
TAMP_BKP0R, PWR_CR1, RCC_APB1ENR1 = 0x40002500, 0x40007000, 0x40021058


def clear_safety_record():
    """@brief Invalidates the Safety API's fault record on the CUT and resets it. @return True if done."""
    r = openocd('reset halt', f'mmw {RCC_APB1ENR1:#x} 0x10000000 0', f'mmw {PWR_CR1:#x} 0x100 0',
                f'mww {TAMP_BKP0R:#x} 0', 'reset run', check=False)
    return r.returncode == 0


def symbol(env, name):
    out = subprocess.run([NM, '-S', elf(env)], check=True, capture_output=True, text=True).stdout
    for line in out.splitlines():
        p = line.split()
        if len(p) == 4 and p[3] == name:
            return int(p[0], 16), int(p[1], 16)
    sys.exit(f'target_harness: symbol {name} not in {elf(env)}')


def symbol_at(env, addr):
    """@brief Name+offset of the data symbol containing addr, '-' for 0."""
    if not addr:
        return '-'
    out = subprocess.run([NM, '-S', elf(env)], check=True, capture_output=True, text=True).stdout
    for line in out.splitlines():
        p = line.split()
        if len(p) == 4 and int(p[0], 16) <= addr < int(p[0], 16) + int(p[1], 16):
            return f'{p[3]}+{addr - int(p[0], 16)}'
    return '?'


def openocd(*cmds, check=True):
    args = [OPENOCD, '-d0', '-s', OPENOCD_SCRIPTS, '-f', SPOC_CUT_CFG,
            '-c', 'init']
    for c in cmds:
        args += ['-c', c]
    args += ['-c', 'shutdown']
    r = subprocess.run(args, capture_output=True, text=True, timeout=60)
    if check and r.returncode != 0:
        raise RuntimeError(r.stderr[-1500:])
    return r


def read_words(addr, n):
    """@brief n 32-bit words of target memory, read without halting; None on an SWD error (e.g. during a reset)."""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'm.bin')
        r = openocd(f'dump_image {path} {addr:#x} {4 * n}', check=False)
        if r.returncode != 0 or not os.path.exists(path) or os.path.getsize(path) != 4 * n:
            return None
        return list(struct.unpack(f'<{n}I', open(path, 'rb').read()))


def read_blocks(regions):
    """@brief Several regions [(addr, n words), ...] in one OpenOCD session, without halting; a list of word lists,
    or None on an SWD error."""
    with tempfile.TemporaryDirectory() as d:
        paths = [os.path.join(d, f'm{i}.bin') for i in range(len(regions))]
        r = openocd(*[f'dump_image {p} {a:#x} {4 * n}' for p, (a, n) in zip(paths, regions)], check=False)
        if r.returncode != 0:
            return None
        out = []
        for p, (_, n) in zip(paths, regions):
            if not os.path.exists(p) or os.path.getsize(p) != 4 * n:
                return None
            out.append(list(struct.unpack(f'<{n}I', open(p, 'rb').read())))
        return out


def write_word(addr, value):
    openocd(f'mww {addr:#x} {value:#x}')


def write_words(pairs):
    """@brief Writes [(addr, value), ...] in order, in one OpenOCD session (a step's arguments, then its command)."""
    openocd(*[f'mww {a:#x} {v & 0xFFFFFFFF:#x}' for a, v in pairs])


def idcode():
    out = openocd('mdw 0xE0042000', check=False)
    text = out.stdout + out.stderr
    return next((int(l.split()[1], 16) for l in text.splitlines() if l.startswith('0xe0042000:')), None)


class Protocol:
    """Command/acknowledge over SWD: the firmware publishes a report struct (magic, layout, boot_count, ack, busy,
    then its own fields) and polls a command word (sequence << 8) | case."""

    def __init__(self, env, report_symbol, cmd_symbol, fields, magic):
        self.env = env
        self.addr, size = symbol(env, report_symbol)
        self.cmd, _ = symbol(env, cmd_symbol)
        self.fields = fields
        self.magic = magic
        if size != 4 * len(fields):
            sys.exit(f'target_harness: {report_symbol} is {size} bytes, the reader expects {4 * len(fields)}')

    def read(self):
        w = read_words(self.addr, len(self.fields))
        if w is None or w[0] != self.magic:
            return None
        return dict(zip(self.fields, w))

    def wait(self, pred, timeout, what):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            rep = self.read()
            if rep is not None and pred(rep):
                return rep
            time.sleep(0.5)
        raise TimeoutError(what)

    def run(self, name, code, timeout=20):
        """@brief Runs one case; @return (report after, entry for the log)."""
        before = self.wait(lambda r: r['busy'] == 0, 30, 'firmware not idle')
        seq = (before['ack'] & 0xFFFFFF) + 1
        t0 = time.monotonic()
        write_word(self.cmd, (seq << 8) | code)
        try:
            rep = self.wait(lambda r: r['ack'] == seq and r['busy'] == 0, timeout, f'{name} not acknowledged')
            status = 'acknowledged'
        except TimeoutError as e:
            rep = self.read() or before
            status = str(e)
        entry = {'case': name, 'seq': seq, 'status': status, 'seconds': round(time.monotonic() - t0, 2),
                 'boots': rep['boot_count'] - before['boot_count']}
        print(f"== {name}: {status}, {entry['boots']} reset(s), {entry['seconds']} s", flush=True)
        return rep, entry


def line(cid, verdict, text, expected, measured):
    print(f'@@\t{cid}\t{verdict}\t{text}\t{expected}\t{measured}', flush=True)


def judge(ok):
    return 'PASS' if ok else 'FAIL'


def git_state():
    sha = subprocess.run(['git', 'rev-parse', '--short=7', 'HEAD'], cwd=REPO, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=REPO, capture_output=True,
                           text=True).stdout.strip()
    return sha + ('-dirty' if dirty else '')


def write_target_manifest(out, title, purpose, criteria, conditions, env, figures, report='report.json',
                          board='Spin, bare (no shield, no power stage)'):
    idc = idcode()
    target = [['Board', board],
              ['MCU', f'STM32G474RE, DBGMCU_IDCODE {idc:#010x}' if idc is not None else 'STM32G474RE'],
              ['Firmware', f'env {env} at {git_state()}'],
              ['Probe', 'ST-Link over SWD, PlatformIO OpenOCD; results read from RAM and TAMP backup registers']]
    with open(os.path.join(out, 'target_manifest.json'), 'w') as f:
        json.dump({'title': title, 'purpose': purpose, 'criteria': criteria, 'conditions': conditions,
                   'target': target, 'report': report, 'figures': figures}, f, indent=1)
