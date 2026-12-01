#!/usr/bin/env bash
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file run.sh
## @brief L0-COM: the Communication module of the API regression suite (Core-staging#43): communication.rs485, analog
##        and sync over SWD, on the SPOC scope through the MUX, and looped back through the MUX (nightly).
##
## On target only with tests/run_all.sh --l0 --target (CORE_TARGET=1), or `run.sh --run`: REFLASHES the CUT on the
## ST-Link with env COM (drives PC10, PB14, PA6, PB1: a bare Spin only). Otherwise every criterion reports BLOCKED. The
## loopback rows (L0-COM-20..22) are nightly: --nightly (CORE_NIGHTLY=1), or `run.sh --run`.
## @flashes-cut
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
py=python3; [ -x "$repo/.venv/bin/python" ] && py="$repo/.venv/bin/python"
exec "$py" "$here/run.py" "$@"
