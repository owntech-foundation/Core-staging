#!/usr/bin/env bash
## SPDX-License-Identifier: LGPL-2.1
## Copyright (c) 2026 OWNTECH TECHNOLOGIES
##
## @file run.sh
## @brief L0-IDP: spin.pwm.setFrequency() while a critical task with data dispatch runs (Core-staging#100, L0
##        interdependency scope): the task's period and the conversions it receives, before and after.
##
## On target only with tests/run_all.sh --l0 --target (CORE_TARGET=1), or `run.sh --run`: REFLASHES the CUT on the
## ST-Link with env IDP. Judged on-chip over SWD; L0-IDP-12/13 on the scope (PA9 direct probe, PA6 through the
## MUX, Core-staging#195). Otherwise every criterion reports BLOCKED.
## @flashes-cut
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
py=python3; [ -x "$repo/.venv/bin/python" ] && py="$repo/.venv/bin/python"
exec "$py" "$here/run.py" "$@"
