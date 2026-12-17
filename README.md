# DroneLab

**English** · [简体中文](README.zh-CN.md)

[![CI](https://github.com/qi7777777777777-cyber/DroneLab-Open/actions/workflows/ci.yml/badge.svg)](https://github.com/qi7777777777777-cyber/DroneLab-Open/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Learn how a small drone is controlled by flying one in simulation and pausing to look at what happened.**

DroneLab is a set of offline teaching labs. Fly a quadcopter through gates in your browser, then scrub the timeline to replay its altitude and path. Open the desktop lab to see how a PID controller removes a steady-state error. A separate lab uses a farming scenario to show the trade-off between payload, budget and flight time.

**[Try the 3D flight lab in your browser](https://qi7777777777777-cyber.github.io/DroneLab-Open/)**: desktop Chrome or Edge with WebGL 2. The interface is in Chinese; the controls are listed in the table below. Once loaded, it runs entirely in your browser and sends no data back.

- **Nothing to install for the browser labs.** Download, unzip and open an HTML file. No server, no account, no network.
- **Results are simulations, not measurements.** Built-in parameters are teaching assumptions and have not been calibrated against real hardware. Some desktop pages can load public propeller test tables or your own data for comparison.
- **The interface and tutorials are in Chinese.** English docs cover setup, testing and contributing, and the [UI glossary](docs/ui-glossary.md) translates the buttons, panels and readouts of each lab. Translations are welcome.

![Flight lab recording: take off from the pad, fly through gate G1 and turn, then drag the timeline back to replay the climb](docs/flight-demo.gif)

*Real-time, uncut recording of a scripted flight in the online lab, ending with a timeline replay. The panel on the right shows the 2D path, telemetry and altitude plot. All visuals are simulated.*

## Who it is for

- Students learning feedback control who want to see P, I and D act on a moving object.
- Hobbyists curious about how hover, braking and drift relate to the control loop.
- Teachers who need a classroom demo that runs offline on ordinary laptops.

It is not flight-controller firmware and does not give guidance for real flights or crop spraying.

## Quick start

[Download the source ZIP](https://github.com/qi7777777777777-cyber/DroneLab-Open/archive/refs/heads/main.zip) and extract the whole folder. GitHub's file preview only shows source code, so open the pages from the extracted folder. The flight lab is also available online.

| Lab | Open locally | Try this first |
|---|---|---|
| [3D flight and replay](Palm-Quad/simulation/flight/README.md) | `Palm-Quad/simulation/flight/index.html`, or [online](https://qi7777777777777-cyber.github.io/DroneLab-Open/) | Desktop Chrome or Edge with WebGL 2. Press E to climb, W to move forward, Space to pause, then drag the timeline. |
| [Farm cost estimator](AgriDrone/lab/README.md) | `AgriDrone/lab/index.html` | Pick the default baseline (默认基准), change the test payload (试算有效载荷) and watch the estimated hover time. |
| [Desktop control lab](Palm-Quad/simulation/lab/README.md) | `Palm-Quad/launch_palm_quad_lab.bat` | Install it [as shown below](#desktop), open the closed-loop page (闭环实验) and compare the response before and after a disturbance. |
| [Single-axis PID](Palm-Quad/simulation/single_axis/README.md) | `Palm-Quad/simulation/single_axis/simulate.py` | Read the [illustrated tutorial](Palm-Quad/simulation/single_axis/pid-tutorial.md). To rerun the script, first install the Python environment [as shown below](#desktop). |

## What you can learn

[Palm Quad roadmap](Palm-Quad/ROADMAP.md) (Chinese) covers the wider project’s plans for natural-language commands, simulation previews and flight review. The public labs remain offline.

| Topic | Where |
|---|---|
| Hover, braking distance and heading in 3D | Flight lab, with a CSV export of every run |
| P, PD and PID control | Single-axis PID experiments A–F |
| Integral windup and anti-windup | Extra comparison in the single-axis script |
| Closed-loop response to a disturbance | Desktop lab, closed-loop page |
| Sensor noise and filtering | Desktop lab, sensor filter and visual IMU pages |
| Rotor thrust, momentum theory and propeller data | Desktop lab, rotor and propeller pages |
| Payload, battery, budget and flight time | Farm cost estimator |

<a id="desktop"></a>
## Desktop control lab (Windows, Python 3.13)

Open PowerShell in the extracted repository root. The first install needs internet access.

```powershell
cd Palm-Quad
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r simulation/lab/requirements.txt
.\launch_palm_quad_lab.bat
```

![Desktop control lab](Palm-Quad/simulation/lab/screenshots/01_main_1440x860_pid_bias.png)

Windows is the tested desktop platform. On macOS or Linux, the following should work, but the GUI has not been checked there by hand:

```bash
cd Palm-Quad
python3.13 -m venv .venv
.venv/bin/python -m pip install -r simulation/lab/requirements.txt
.venv/bin/python simulation/lab/main.py
```

The virtual serial port replays synthetic samples. Some advanced engineering pages can use a local solver, Julia or an external dataset. The basic labs do not need any of them.

## Run the checks

The same checks run in [GitHub Actions](.github/workflows/ci.yml) on pushes to `main` and on pull requests. From the repository root, using the virtual environment created above:

```powershell
.\Palm-Quad\.venv\Scripts\python.exe tools/run_checks.py
```

On macOS or Linux, use `Palm-Quad/.venv/bin/python` instead. The script runs the single-axis checks, the self-contained lab tests and the lab acceptance scripts. Eight further lab tests need solver data and executables (Julia, XFOIL, CalculiX, propeller and wind-tunnel files) that are not distributed with this repository. If you have them under `%LOCALAPPDATA%\DroneLab\solvers`, add `--with-solvers`.

Browser lab checks need Node.js 24. Run them in `Palm-Quad/simulation/flight`. Details are in the [flight lab README](Palm-Quad/simulation/flight/README.md).

```powershell
npm ci --ignore-scripts
npm run build
node test_physics.mjs
npm test
```

## Repository layout

```text
AgriDrone/lab/                     Farm cost estimator (single HTML file)
Palm-Quad/simulation/flight/       3D browser flight lab (Three.js + cannon-es)
Palm-Quad/simulation/lab/          PySide6 desktop control lab and its tests
Palm-Quad/simulation/single_axis/  Single-axis PID model, experiments and results
Palm-Quad/attitude_bench/          Synthetic attitude data and a CSV tool
tools/run_checks.py                Python checks used by CI
tools/privacy_scan.py              Pre-push check for personal data
```

## Contributing

Bug reports, translations, new experiments and clearer explanations are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request. Please report security issues privately as described in [SECURITY.md](SECURITY.md).

When you report a problem, include your OS, browser or Python version, the steps to reproduce it and what you expected. Remove personal paths and any real location records first.

If you use an AI coding assistant, point it to [AGENTS.md](AGENTS.md).

## License

Original project code is released under the [MIT License](LICENSE). Third-party code and models keep their own licenses. See the [Three.js and cannon-es notices](Palm-Quad/simulation/flight/NOTICE.txt) and the [Bitcraze mesh provenance](Palm-Quad/simulation/lab/assets/parts_3d/README.md).
