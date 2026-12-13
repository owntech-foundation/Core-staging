#!/usr/bin/env python3
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file openocd_dir.py
## @brief The PlatformIO OpenOCD package the test harness runs: version 3.1200.0, wherever PlatformIO put it.
##
## Core asks PlatformIO for tool-openocd 3.1200.7 (owntech/pio_extra.ini: ststm32@20.0.0 uploads with it), Core-CUT
## and the runner's install.sh for 3.1200.0. Both are installed, one as `tool-openocd`, the other as
## `tool-openocd@<version>`, and which one holds the plain name depends on the install order: on the SPOC runner it
## changed during a campaign. The harness reads and writes the CUT's RAM over SWD without halting it; with 3.1200.7
## its first write fails ("Failed to write memory at 0xe004200c", L0-NVS-01, 5 runs in 5 on the SPOC bench,
## 2026-12-10), with 3.1200.0 it works (5 in 5). So the harness picks the package by its version.
## SPOC_OPENOCD_DIR overrides the choice (a package folder with bin/openocd).
##
## @par Usage
##   python3 tests/common/openocd_dir.py      # prints the folder (shell scripts: target_preflight.sh)
import glob
import json
import os
import sys

HARNESS_OPENOCD_VERSION = '3.1200.0'
PKG = os.path.expanduser(os.environ.get('PLATFORMIO_PACKAGES_DIR', '~/.platformio/packages'))


def version(d):
    try:
        with open(os.path.join(d, 'package.json')) as f:
            return json.load(f).get('version')
    except (OSError, ValueError):
        return None


def openocd_dir(pkg=PKG, want=HARNESS_OPENOCD_VERSION):
    """@brief SPOC_OPENOCD_DIR if set; else the tool-openocd or tool-openocd@* folder whose package.json says `want`;
    else tool-openocd (and a warning: the harness may then fail on its first SWD write)."""
    override = os.environ.get('SPOC_OPENOCD_DIR')
    if override:
        return os.path.expanduser(override)
    plain = os.path.join(pkg, 'tool-openocd')
    for d in [plain] + sorted(glob.glob(os.path.join(pkg, 'tool-openocd@*'))):
        if version(d) == want:
            return d
    print(f'openocd_dir: no tool-openocd {want} in {pkg}; using {plain} ({version(plain)}). Install it: '
          f'pio pkg install -g -t platformio/tool-openocd@{want}', file=sys.stderr)
    return plain


if __name__ == '__main__':
    print(openocd_dir())
