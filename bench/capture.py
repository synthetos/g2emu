#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Capture controller activity. No serial command is sent before capture startup succeeds.

SECONDS is the total capture duration, including setup, the one-second pause after setup,
program sending and final queries. Each reply chunk is timestamped when read by the host.
A | joins program lines into one write. Output directories are never reused.
"""
import argparse
from contextlib import contextmanager
import glob
import json
import os
from pathlib import Path
import select
import termios
import time
from common import positive


class Serial:
    def __init__(self, path): self.path=path; self.fd=None
    def __enter__(self):
        self.fd=os.open(self.path,os.O_RDWR|os.O_NOCTTY|os.O_NONBLOCK)
        try:
            t=termios.tcgetattr(self.fd)
            t[0]=t[1]=t[3]=0; t[2]=termios.CS8|termios.CREAD|termios.CLOCAL
            t[4]=t[5]=termios.B115200
            termios.tcsetattr(self.fd,termios.TCSANOW,t)
        except BaseException:
            os.close(self.fd); self.fd=None
            raise
        return self
    def __exit__(self,*exc): os.close(self.fd)
    def write(self,data,timeout):
        deadline=time.monotonic()+timeout
        while data:
            remaining=deadline-time.monotonic()
            if remaining<=0 or not select.select([], [self.fd], [], remaining)[1]:
                raise TimeoutError('serial write timed out')
            try: n=os.write(self.fd,data)
            except BlockingIOError: continue
            if n<=0: raise OSError('serial write made no progress')
            data=data[n:]
    def read(self,timeout):
        if select.select([self.fd],[],[],max(0,timeout))[0]:
            data=os.read(self.fd,4096)
            if not data: raise OSError('serial disconnected')
            return data
        return b''


class Logic:
    """Only this adapter imports the hardware API. Tests supply a fake context manager."""
    @contextmanager
    def capture(self,a):
        from saleae import automation
        with automation.Manager.connect(port=a.saleae_port) as manager:
            devices=[d for d in manager.get_devices() if not d.is_simulation]
            if a.device:
                if a.device not in {d.device_id for d in devices}: raise ValueError('requested analyser is not connected')
                device=a.device
            else:
                if len(devices)!=1: raise ValueError('give --device: expected exactly one physical analyser')
                device=devices[0].device_id
            cfg=automation.LogicDeviceConfiguration(enabled_digital_channels=list(range(a.channels)),
                digital_sample_rate=a.rate,digital_threshold_volts=a.threshold)
            mode=automation.CaptureConfiguration(capture_mode=automation.TimedCaptureMode(duration_seconds=a.seconds))
            with manager.start_capture(device_id=device,device_configuration=cfg,capture_configuration=mode) as capture:
                yield capture,device


def validate(a):
    a.seconds=positive(a.seconds); a.threshold=positive(a.threshold)
    if a.rate<=0 or not 1<=a.channels<=16 or not 1<=a.saleae_port<=65535:
        raise ValueError('rate must be positive, channels 1..16, and server port 1..65535')
    setup=[s for s in a.setup.split(';') if s]
    program=[s for s in a.program.split(';') if s]
    minimum=.3+.4*(1+len(setup))+1+.05*len(program)+1.2+.2
    if a.seconds<minimum: raise ValueError(f'capture duration must be at least {minimum:.2f}s for these lines')
    return setup,program


def run(a, backend=None, serial_factory=Serial, clock=time.monotonic, wall=time.time):
    setup,program=validate(a)
    port=a.serial
    if not port:
        found=glob.glob('/dev/serial/by-id/*TinyG*-if00')
        if len(found)!=1: raise ValueError(f'give --serial: found {len(found)} candidate ports')
        port=found[0]
    out=Path(a.out_dir); out.mkdir(exist_ok=False)
    log=[]
    manifest=dict(setup=setup,program=program,seconds=a.seconds,sample_rate=a.rate,
                  threshold_volts=a.threshold,channels=a.channels,serial=os.path.basename(port),log=log,status='failed')
    try:
        started=clock(); deadline=started+a.seconds
        with (backend or Logic()).capture(a) as (capture,device):
            manifest['saleae_device']=device
            manifest['capture_started_host']=wall()
            with serial_factory(port) as serial:
                def read_until(end):
                    if end>deadline: raise TimeoutError('capture deadline reached')
                    while clock()<end:
                        data=serial.read(min(.05,end-clock()))
                        if data: log.append(dict(t=wall(),elapsed=clock()-started,rx=data.decode(errors='replace')))
                def send(line,wait):
                    if clock()+wait>=deadline: raise TimeoutError('capture deadline reached before all commands were sent')
                    data=(line.replace('|','\n')+'\n').encode()
                    serial.write(data,timeout=deadline-clock()-wait)
                    log.append(dict(t=wall(),elapsed=clock()-started,tx=line))
                    read_until(clock()+wait)
                read_until(clock()+.3)
                send('{"mpo":null}',.4)
                for line in setup: send(line,.4)
                pause_end=clock()+1
                read_until(pause_end)
                for line in program: send(line,.05)
                read_until(deadline-1.3)
                for line,wait in [('{"sr":null}',.5),('{"mpo":null}',.4),('{"fbs":null}',.3)]: send(line,wait)
            capture.wait()
            capture.export_raw_data_csv(directory=str(out),digital_channels=list(range(a.channels)))
            capture.save_capture(filepath=str(out/'capture.sal'))
        manifest['status']='complete'
    except BaseException as e:
        manifest['error']=f'{type(e).__name__}: {e}'
        raise
    finally:
        with open(out/'run.json','x') as file: json.dump(manifest,file,indent=2)
    return manifest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out_dir');p.add_argument('seconds',type=positive);p.add_argument('setup');p.add_argument('program')
    p.add_argument('--serial',default=os.environ.get('G2EMU_SERIAL'))
    p.add_argument('--saleae-port',type=int,default=10430)
    p.add_argument('--device',default=os.environ.get('G2EMU_SALEAE_DEVICE'))
    p.add_argument('--rate',type=int,default=12500000);p.add_argument('--threshold',type=positive,default=3.3)
    p.add_argument('--channels',type=int,default=16)
    try: run(p.parse_args())
    except (OSError,ValueError,RuntimeError,ImportError) as e: p.exit(2,f'capture: {e}\n')


if __name__=='__main__': main()
