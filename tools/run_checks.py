#!/usr/bin/env python3
"""Run the Python checks that work on a fresh checkout.

    python tools/run_checks.py                 # core checks, as in CI
    python tools/run_checks.py --with-solvers  # also tests that need local solver data

Run it with the Python interpreter of the Palm-Quad virtual environment,
for example Palm-Quad/.venv/Scripts/python.exe on Windows.

The solver tests read data and executables from
%LOCALAPPDATA%/DroneLab/solvers (Julia, XFOIL, CalculiX, APC PE0 files,
wind-tunnel and FLOW runs). Those files are not distributed with this
repository, so the tests fail without them.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PALM = ROOT / "Palm-Quad"
LAB = PALM / "simulation" / "lab"

CORE = [
    (PALM, "simulation/single_axis/verify.py"),
    (LAB, "test_blade.py"),
    (LAB, "test_static_props.py"),
    (LAB, "test_vehicle.py"),
    (LAB, "test_visual_imu.py"),
    (LAB, "test_visual_scene.py"),
    (LAB, "test_wake.py"),
    (LAB, "verify_lab.py"),
    (LAB, "verify_parts_atlas.py"),
    (LAB, "verify_rotor_calc.py"),
    (LAB, "verify_rotor_momentum.py"),
    (LAB, "verify_visual_imu.py"),
]
SOLVER = [
    (LAB, name)
    for name in (
        "test_aero.py", "test_apc.py", "test_flow.py", "test_flow_frames.py",
        "test_multire.py", "test_structure.py", "test_tunnel.py", "test_xfoil.py",
    )
]
# Needs a real GPU for 3D picking; fails under QT_QPA_PLATFORM=offscreen.
GPU = [(LAB, "verify_parts_atlas_3d.py")]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--with-solvers", action="store_true", help="also run tests that need local solver data")
    parser.add_argument("--with-gpu", action="store_true", help="also run the 3D picking check (needs a GPU)")
    args = parser.parse_args()

    env = dict(os.environ, PYTHONUTF8="1", PYTHONPATH="")
    env.setdefault("MPLBACKEND", "Agg")
    if not args.with_gpu:
        env.setdefault("QT_QPA_PLATFORM", "offscreen")

    checks = CORE + (SOLVER if args.with_solvers else []) + (GPU if args.with_gpu else [])
    failed = []
    for cwd, script in checks:
        print(f"::group::{script}" if os.environ.get("GITHUB_ACTIONS") else f"== {script}", flush=True)
        code = subprocess.call([sys.executable, "-B", script], cwd=cwd, env=env)
        if os.environ.get("GITHUB_ACTIONS"):
            print("::endgroup::", flush=True)
        print(f"{'PASS' if code == 0 else 'FAIL'} {script} (exit {code})", flush=True)
        if code:
            failed.append(script)

    print(f"\n{len(checks) - len(failed)}/{len(checks)} checks passed")
    if not args.with_solvers:
        print(f"Skipped {len(SOLVER)} solver tests (need local solver data): use --with-solvers")
    print("Some verify scripts regenerate screenshots. Run `git status` and restore files you did not change.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
