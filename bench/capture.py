#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Send lines to a g2core-family controller over its serial port while a Saleae Logic analyser records.

usage: capture.py <out_dir> <seconds> <setup;lines> <program;lines>
           [--serial PATH] [--saleae-port N] [--device ID] [--rate HZ] [--threshold V] [--channels N]

The run directory is created once and never overwritten. It receives:
  digital.csv   every edge on every channel (Saleae raw export)
  capture.sal   the Saleae capture
  run.json      the setup and program lines, every reply with its host time, the machine position before
                and after, the firmware build string, and the capture settings
Setup lines are sent one at a time before the capture starts. Program lines are sent one second into the
capture; "|" inside a program entry joins lines into one write, so they reach the planner together.
The Saleae application must be running with its automation server enabled (Logic 2, --automation).
"""
import argparse, glob, json, os, select, sys, termios, threading, time

from saleae import automation


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out_dir"); ap.add_argument("seconds", type=float)
    ap.add_argument("setup"); ap.add_argument("program")
    ap.add_argument("--serial", default=os.environ.get("G2EMU_SERIAL"),
                    help="controller serial port (default: $G2EMU_SERIAL, else the only /dev/serial/by-id/*TinyG* port)")
    ap.add_argument("--saleae-port", type=int, default=10430)
    ap.add_argument("--device", default=os.environ.get("G2EMU_SALEAE_DEVICE"), help="Saleae device id (default: the only physical device)")
    ap.add_argument("--rate", type=int, default=12_500_000, help="digital sample rate, Hz")
    ap.add_argument("--threshold", type=float, default=3.3, help="digital threshold, volts")
    ap.add_argument("--channels", type=int, default=16)
    a = ap.parse_args()
    setup, prog = a.setup.split(";"), a.program.split(";")
    port = a.serial
    if not port:
        found = glob.glob("/dev/serial/by-id/*TinyG*-if00")
        if len(found) != 1:
            sys.exit("capture: give --serial; found %d candidate ports" % len(found))
        port = found[0]
    os.makedirs(a.out_dir, exist_ok=False)

    fd = os.open(port, os.O_RDWR | os.O_NOCTTY)
    t = termios.tcgetattr(fd); t[0] = 0; t[1] = 0; t[2] = termios.CS8 | termios.CREAD | termios.CLOCAL; t[3] = 0
    t[4] = t[5] = termios.B115200; termios.tcsetattr(fd, termios.TCSANOW, t)
    log = []

    def rd(seconds):
        end = time.time() + seconds; b = b""
        while time.time() < end:
            if select.select([fd], [], [], 0.05)[0]:
                b += os.read(fd, 4096)
        return b.decode(errors="replace")

    def send(line, wait):
        os.write(fd, (line.replace("|", "\n") + "\n").encode())
        log.append({"t": time.time(), "tx": line, "rx": rd(wait)})

    rd(0.3)
    send('{"mpo":null}', 0.4)          # machine position first: the end-of-move tail depends on it
    for line in setup:
        if line:
            send(line, 0.4)

    def run():
        time.sleep(1.0)
        for line in prog:
            send(line, 0.05)
        log.append({"t": time.time(), "tx": None, "rx": rd(a.seconds - 1.6)})

    with automation.Manager.connect(port=a.saleae_port) as m:
        device = a.device
        if not device:
            real = [d for d in m.get_devices() if not d.is_simulation]
            if len(real) != 1:
                sys.exit("capture: give --device; found %d physical analysers" % len(real))
            device = real[0].device_id
        cfg = automation.LogicDeviceConfiguration(enabled_digital_channels=list(range(a.channels)),
                                                  digital_sample_rate=a.rate, digital_threshold_volts=a.threshold)
        th = threading.Thread(target=run); th.start()
        with m.start_capture(device_id=device, device_configuration=cfg,
                             capture_configuration=automation.CaptureConfiguration(
                                 capture_mode=automation.TimedCaptureMode(duration_seconds=a.seconds))) as c:
            c.wait(); th.join()
            c.export_raw_data_csv(directory=a.out_dir, digital_channels=list(range(a.channels)))
            c.save_capture(filepath=os.path.join(a.out_dir, "capture.sal"))
    send('{"sr":null}', 0.5); send('{"mpo":null}', 0.4); send('{"fbs":null}', 0.3)
    os.close(fd)
    json.dump({"setup": setup, "program": prog, "seconds": a.seconds, "sample_rate": a.rate, "threshold_volts": a.threshold,
               "channels": a.channels, "serial": os.path.basename(port), "saleae_device": device, "log": log},
              open(os.path.join(a.out_dir, "run.json"), "w"), indent=1)
    print(log[-3]["rx"].strip()[:300])


if __name__ == "__main__":
    main()
