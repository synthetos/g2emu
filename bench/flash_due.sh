#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
# Write and verify a g2core image on an Arduino Due (ATSAM3X8E) through a J-Link with OpenOCD, set
# boot-from-flash, reset, and wait for the controller's USB serial port.
# usage: flash_due.sh <image.bin>
set -e
[ -f "$1" ] || { echo "usage: flash_due.sh <image.bin>" >&2; exit 2; }
timeout 170 openocd -f interface/jlink.cfg -c "transport select swd; adapter speed 2000" -f target/at91sam3ax_8x.cfg \
  -c "init" -c "reset halt" -c "flash write_image erase $1 0x00080000 bin" -c "verify_image $1 0x00080000 bin" \
  -c "at91sam3 gpnvm set 1" -c "reset run" -c "shutdown" 2>&1 | grep -i "wrote\|verified\|error"
for i in $(seq 1 20); do ls /dev/serial/by-id/*TinyG*-if00 >/dev/null 2>&1 && break; sleep 1; done
ls /dev/serial/by-id/*TinyG*-if00
