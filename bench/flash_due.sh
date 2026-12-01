#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
# Arduino Due only: write/verify with J-Link and OpenOCD, then wait for its USB port.
set -euo pipefail
exec python3 "$(dirname -- "${BASH_SOURCE[0]}")/flash_due.py" "$@"
