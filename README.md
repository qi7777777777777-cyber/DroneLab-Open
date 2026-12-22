# DroneLab-Open · Build a palm-sized quadcopter with AI help

[中文](README.zh-CN.md) · [Course map](course/README.md) · [Build log](course/build-log/README.md) · [UI glossary](docs/ui-glossary.md)

When AI says a connection is safe, how can you tell? This open course for beginners teaches you to ask precise questions, spot invented details and check answers against manufacturer documents, simulations and eventually measurements. Lessons and lab controls are in Chinese.

**Start without buying parts.** Check a power claim in [Lesson 0](course/00-safety-and-ai-copilot.md), watch the quad slide after you release a key in [Lesson 1](course/01-how-quadcopter-flies.md), then measure overshoot in [Lesson 2](course/02-pid-intuition.md).

> **Safety**　The course is under construction. No kit has been flight-verified. Check every hardware parameter against the manufacturer's datasheet for the exact revision and physical measurements. Disconnect power before rewiring, remove propellers for bench debugging and stop using damaged batteries. Never power up or fly based on AI advice or simulation settings alone. Check safety conditions and local rules yourself.

## Course progress

| Lesson | Task | Verification |
|---|---|---|
| 0 | [Safety and checking AI answers](course/00-safety-and-ai-copilot.md) | Ready · safety and source review |
| 1 | [How a quadcopter flies](course/01-how-quadcopter-flies.md) | Ready · simulation only |
| 2 | [Reading PID response curves](course/02-pid-intuition.md) | Ready · simulation only |
| 3 | [Parts selection and wiring checks](course/roadmap-03-to-08.md) | In progress · hardware verification pending |
| 4 | [Controller and IMU power checks without propellers](course/roadmap-03-to-08.md) | In progress · hardware verification pending |
| 5 | [Motor and emergency stop tests without propellers](course/roadmap-03-to-08.md) | In progress · hardware verification pending |
| 6 | [Assembled system response without propellers](course/roadmap-03-to-08.md) | In progress · hardware verification pending |
| 7 | [Tuning on a constrained or tethered rig](course/roadmap-03-to-08.md) | In progress · hardware verification pending |
| 8 | [Low-altitude flight and review](course/roadmap-03-to-08.md) | In progress · hardware verification pending |

## Lesson 1 · Try it without installing software

In desktop Chrome or Edge, [open the 3D flight lab](https://qi7777777777777-cyber.github.io/DroneLab-Open/) or [download the source ZIP](https://github.com/qi7777777777777-cyber/DroneLab-Open/archive/refs/heads/main.zip), extract it and double-click [index.html](Palm-Quad/simulation/flight/index.html). Press E to climb, briefly press W and release, then press Space to pause and scrub the timeline.

![Simulated flight and replay in Lesson 1](docs/flight-demo.gif)

For Lesson 2, read the [single-axis PID tutorial](Palm-Quad/simulation/single_axis/pid-tutorial.md) alongside the [experiment plots](Palm-Quad/simulation/single_axis/results/).

<a id="desktop"></a>

## Optional toolbox · PySide6 desktop control lab

Install the [desktop lab](Palm-Quad/simulation/lab/README.md) to experiment with settings. Start at the repository root. After closing the window, run the last line for core checks.

Windows PowerShell

```powershell
py -3.13 -m venv Palm-Quad/.venv
.\Palm-Quad\.venv\Scripts\python.exe -m pip install -r Palm-Quad/simulation/lab/requirements.txt
.\Palm-Quad\launch_palm_quad_lab.bat
.\Palm-Quad\.venv\Scripts\python.exe tools/run_checks.py
```

macOS / Linux (the desktop GUI has not been manually verified on either platform)

```bash
python3.13 -m venv Palm-Quad/.venv
Palm-Quad/.venv/bin/python -m pip install -r Palm-Quad/simulation/lab/requirements.txt
Palm-Quad/.venv/bin/python Palm-Quad/simulation/lab/main.py
Palm-Quad/.venv/bin/python tools/run_checks.py
```

[Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md) · [MIT](LICENSE) · [Third-party notices](Palm-Quad/simulation/flight/NOTICE.txt)
