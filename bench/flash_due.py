#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Write and verify an Arduino Due image through OpenOCD/J-Link. Due only."""
import argparse
import glob
from pathlib import Path
import subprocess
import time


def tcl_string(value):
    # Quote a single Tcl argument, including command/variable substitution characters.
    return '"'+''.join('\\'+c if c in '\\"$[]' else c for c in str(value))+'"'


def flash(image, probe=None, serial=None, runner=subprocess.run, ports=glob.glob, sleep=time.sleep):
    image=Path(image).resolve(strict=True)
    if not image.is_file() or image.stat().st_size==0: raise ValueError('image must be a nonempty regular file')
    if any(c in str(image) for c in '\r\n'): raise ValueError('image path must not contain newlines')
    command=['openocd','-f','interface/jlink.cfg','-c','transport select swd; adapter speed 2000']
    if probe:
        if not probe.isdecimal(): raise ValueError('--probe must be a numeric J-Link serial')
        command+=['-c',f'adapter serial {tcl_string(probe)}']
    command+=['-f','target/at91sam3ax_8x.cfg']
    for c in ['init','reset halt',f'flash write_image erase {tcl_string(image)} 0x00080000 bin',
              f'verify_image {tcl_string(image)} 0x00080000 bin','at91sam3 gpnvm set 1','reset run','shutdown']:
        command+=['-c',c]
    # No grep pipeline: timeout or any OpenOCD failure propagates before checking USB.
    runner(command,check=True,timeout=170)
    for _ in range(20):
        found=[serial] if serial and Path(serial).exists() else ([] if serial else ports('/dev/serial/by-id/*TinyG*-if00'))
        if len(found)==1: return found[0]
        if len(found)>1: raise ValueError('multiple controller ports; give --serial')
        sleep(1)
    raise TimeoutError('controller serial port did not appear within 20 seconds')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('image');p.add_argument('--probe');p.add_argument('--serial')
    a=p.parse_args()
    try: print(flash(a.image,a.probe,a.serial))
    except (OSError,ValueError,subprocess.SubprocessError) as e: p.exit(2,f'flash_due: {e}\n')


if __name__=='__main__': main()
