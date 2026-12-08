#!/usr/bin/env bash
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file run.sh
## @brief L0-SHD: the Shield API with a shield overlay on the SPOC bare CUT (Core-staging#106, tracer bullet of the
##        L0 Shield module, Core-staging#103): legs, sensors and NGND switch as the overlay declares them.
##
## On target only with tests/run_all.sh --l0 --target (CORE_TARGET=1), or `run.sh --run`: REFLASHES the CUT on the
## ST-Link with env SHD (Twist 1.4.2). Judged on-chip over SWD and on the direct probes, MUX off. Otherwise every
## criterion reports BLOCKED.
## @flashes-cut
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
py=python3; [ -x "$repo/.venv/bin/python" ] && py="$repo/.venv/bin/python"
exec "$py" "$here/run.py" "$@"
