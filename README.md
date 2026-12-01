# g2emu

Test tools for g2core-family motion controllers that do not depend on one firmware version: the recording
format and its comparison, checks of motion against a machine's own limits, capture of step pulses from a real
board, and (planned) a runner for firmware images on an emulated processor.

A firmware repository keeps what is specific to it (the build that compiles it for a PC, its test programs, its
expected recordings and its list of known violations) and takes this repository as a submodule for the tools.

## check/: run a firmware's test programs and judge the result

Used from a firmware repository that has this repository as a submodule inside its simulator directory (the
directory holding `corpus/`, `recordings/`, the simulator's `Makefile` and the two known lists). Set
`G2EMU_SIM_ROOT` to that directory to use a checkout that is not a submodule.

| Tool | What it does |
|---|---|
| `ci.py` | The whole recipe, the same locally and in CI: build the simulator, run the unit tests, run every program, compare recordings, check motion limits |
| `recordings.py` | Run programs in parallel, compare each recording with its committed reference byte for byte, regenerate references on purpose |
| `limits.py` | Judge recordings against the machine's own settings: junction velocity steps, forward/reverse time symmetry, abrupt stops and starts, executed against planned direction; compare the result with the firmware's known list |
| `sanitizers.py` | Collect address and undefined-behaviour sanitizer reports from a run and compare them with the known set for the reviewed compiler |

`python3 check/ci.py --jobs 4` from anywhere inside the firmware repository runs everything.

## bench/: step pulses from a real board

Records the step and direction pins of a controller with a Saleae Logic analyser while sending it G-code, and
turns the capture into the same step-timeline form the simulator writes, so a board and a simulation can be
compared pulse for pulse.

| Tool | What it does |
|---|---|
| `capture.py` | Sends setup and program lines over serial while the analyser records; writes `digital.csv`, `capture.sal` and `run.json` (every line sent, every reply, machine position before and after, firmware build) into a new run directory |
| `sal2steps.py` | Converts `digital.csv` into a step timeline: one line per pulse, `tick motor dir`, at 400 kHz ticks |
| `compare_steps.py` | Compares two step timelines aligned on their first pulse: pulse counts, net position, direction, per-pulse time difference, a fitted clock ratio and what remains after it; optional plot. Exit 0 when counts, directions and net positions agree |
| `count.py` | Forward and reverse pulse counts on one axis |
| `segments.py` | Runs of pulses per axis and direction with entry, exit and peak speed |
| `rate.py` | Speed from pulse spacing around the largest change |
| `flash_due.sh` | Writes and verifies an image on an Arduino Due through a J-Link with OpenOCD |

Needs Python 3, the `logic2-automation` package and Logic 2 running with its automation server for `capture.py`,
and `matplotlib` only for `compare_steps.py --plot`.

A step timeline's tick unit is the step clock of whatever produced it: 400 kHz for the default simulator
profile and for `sal2steps.py`, 100 kHz for a simulator built with Arduino Due timing. Give `compare_steps.py`
`--hz-a` or `--hz-b` when a side is not 400 kHz.

Example, an Arduino Due with X step on channel 10 and X direction on channel 8:

```sh
python3 bench/capture.py runs/feed-300-600 9 '{"xam":1};{"1pm":2};G21 G90 G94;G92 X0' 'G1 X20 F300|G1 X40 F600'
python3 bench/sal2steps.py runs/feed-300-600 --map X=10:8
python3 bench/compare_steps.py simulated.steps runs/feed-300-600/board.steps --plot compare.png
```

## Licence

GNU General Public License, version 2. See `LICENSE`.
