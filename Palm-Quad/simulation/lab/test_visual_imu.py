"""
Palm Quad V0.8 可视化传感器实验室内核单元测试（离线、无 GUI、可重复）。

运行方式（在项目根目录）：
    .venv\\Scripts\\python.exe -m unittest simulation/lab/test_visual_imu.py -v
"""

from __future__ import annotations

from dataclasses import fields
import math
from pathlib import Path
import sys
import subprocess
import unittest

_LAB_DIR = str(Path(__file__).resolve().parent)
if _LAB_DIR not in sys.path:
    sys.path.insert(0, _LAB_DIR)

from visual_imu import (  # noqa: E402
    BRAKE_MAX_G,
    DEMO_DURATION_S,
    G_MPS2,
    ImuFrame,
    MAX_ACCEL_G,
    MAX_ANGLE_DEG,
    VisualImu,
    demo_command,
)


REQUIRED_FRAME_FIELDS = (
    "t_s",
    "roll_deg",
    "pitch_deg",
    "x_m",
    "y_m",
    "vx_ms",
    "vy_ms",
    "ax_g",
    "ay_g",
    "fx_g",
    "fy_g",
    "fz_g",
    "gx_dps",
    "gy_dps",
    "gz_dps",
    "acc_roll_deg",
    "acc_pitch_deg",
    "est_roll_deg",
    "est_pitch_deg",
    "adaptive_roll_deg",
    "adaptive_pitch_deg",
    "trust",
)


def _run_demo(name: str, dt: float = 0.01, duration_s: float = DEMO_DURATION_S) -> list[ImuFrame]:
    sim = VisualImu(dt=dt)
    steps = int(round(duration_s / dt))
    frames = [sim.current()]
    for _ in range(steps):
        t_start = sim.current().t_s
        r, p, ax, ay, brk = demo_command(name, t_start)
        frames.append(sim.step(r, p, ax, ay, brake=brk))
    return frames


def _frame_at(frames: list[ImuFrame], t_target: float) -> ImuFrame:
    return min(frames, key=lambda f: abs(f.t_s - t_target))


class TestVisualImuApiAndInitialState(unittest.TestCase):
    def test_no_gui_dependency_and_constants(self) -> None:
        self.assertEqual(DEMO_DURATION_S, 8.0)
        # Check the import in isolation even if another test has already loaded Qt.
        subprocess.run(
            [sys.executable, "-B", "-c",
             "import sys, visual_imu; sys.exit(int('PySide6' in sys.modules))"],
            cwd=_LAB_DIR, check=True,
        )

    def test_frame_schema_and_initial_state(self) -> None:
        sim = VisualImu()
        f0 = sim.current()
        self.assertIsInstance(f0, ImuFrame)

        actual_fields = tuple(fld.name for fld in fields(ImuFrame))
        for name in REQUIRED_FRAME_FIELDS:
            self.assertIn(name, actual_fields)
            val = getattr(f0, name)
            self.assertIs(type(val), float, f"{name} should be native float, got {type(val)}")
            self.assertTrue(math.isfinite(val), f"{name} is not finite: {val}")

        self.assertEqual(f0.t_s, 0.0)
        self.assertEqual(f0.roll_deg, 0.0)
        self.assertEqual(f0.pitch_deg, 0.0)
        self.assertEqual(f0.x_m, 0.0)
        self.assertEqual(f0.y_m, 0.0)
        self.assertEqual(f0.vx_ms, 0.0)
        self.assertEqual(f0.vy_ms, 0.0)
        self.assertEqual(f0.ax_g, 0.0)
        self.assertEqual(f0.ay_g, 0.0)
        self.assertEqual(f0.fx_g, 0.0)
        self.assertEqual(f0.fy_g, 0.0)
        self.assertEqual(f0.fz_g, -1.0)
        self.assertEqual(f0.gx_dps, 0.0)
        self.assertEqual(f0.gy_dps, 0.0)
        self.assertEqual(f0.gz_dps, 0.0)
        self.assertEqual(f0.acc_roll_deg, 0.0)
        self.assertEqual(f0.acc_pitch_deg, 0.0)
        self.assertEqual(f0.est_roll_deg, 0.0)
        self.assertEqual(f0.est_pitch_deg, 0.0)
        self.assertEqual(f0.adaptive_roll_deg, 0.0)
        self.assertEqual(f0.adaptive_pitch_deg, 0.0)
        self.assertEqual(f0.trust, 1.0)

    def test_stationary_and_reset_repeatability(self) -> None:
        sim = VisualImu(dt=0.01)
        for _ in range(500):
            f = sim.step(0.0, 0.0, 0.0, 0.0)
        self.assertAlmostEqual(f.t_s, 5.0, places=9)
        self.assertEqual(f.fx_g, 0.0)
        self.assertEqual(f.fy_g, 0.0)
        self.assertEqual(f.fz_g, -1.0)
        self.assertEqual(f.est_roll_deg, 0.0)
        self.assertEqual(f.est_pitch_deg, 0.0)
        self.assertEqual(f.adaptive_roll_deg, 0.0)
        self.assertEqual(f.adaptive_pitch_deg, 0.0)
        self.assertEqual(f.trust, 1.0)

        # 两次带动态的运行经 reset 后严格逐帧一致
        sim.reset()
        self.assertEqual(sim.current(), VisualImu(dt=0.01).current())
        run1 = _run_demo("mixed", dt=0.01)
        sim.reset()
        run2 = [sim.current()]
        for _ in range(int(round(DEMO_DURATION_S / 0.01))):
            r, p, ax, ay, brk = demo_command("mixed", sim.current().t_s)
            run2.append(sim.step(r, p, ax, ay, brake=brk))
        self.assertEqual(run1, run2)


class TestPhysicsAndKinematics(unittest.TestCase):
    def test_gravity_and_positive_negative_signs(self) -> None:
        # 水平向前加速 +0.2g -> acc_pitch_deg = +atan(0.2) ≈ +11.31°
        sim = VisualImu(dt=0.01)
        f_fwd = sim.step(0.0, 0.0, 0.2, 0.0)
        expected_deg = math.degrees(math.atan(0.2))
        self.assertAlmostEqual(f_fwd.fx_g, 0.2, places=12)
        self.assertAlmostEqual(f_fwd.fy_g, 0.0, places=12)
        self.assertAlmostEqual(f_fwd.fz_g, -1.0, places=12)
        self.assertAlmostEqual(f_fwd.acc_pitch_deg, expected_deg, places=6)
        self.assertAlmostEqual(f_fwd.acc_pitch_deg, 11.31, places=2)
        self.assertAlmostEqual(f_fwd.acc_roll_deg, 0.0, places=12)

        # 水平向后加速 -0.2g -> acc_pitch_deg = -11.31°
        sim.reset()
        f_bwd = sim.step(0.0, 0.0, -0.2, 0.0)
        self.assertAlmostEqual(f_bwd.acc_pitch_deg, -expected_deg, places=6)

        # 水平向右加速 +0.2g -> fy = +0.2g, acc_roll_deg = -11.31°
        sim.reset()
        f_right = sim.step(0.0, 0.0, 0.0, 0.2)
        self.assertAlmostEqual(f_right.fy_g, 0.2, places=12)
        self.assertAlmostEqual(f_right.acc_roll_deg, -expected_deg, places=6)
        self.assertAlmostEqual(f_right.acc_pitch_deg, 0.0, places=12)

        # 水平向左加速 -0.2g -> acc_roll_deg = +11.31°
        sim.reset()
        f_left = sim.step(0.0, 0.0, 0.0, -0.2)
        self.assertAlmostEqual(f_left.acc_roll_deg, expected_deg, places=6)

    def test_static_dual_axis_accuracy_positive_and_negative(self) -> None:
        for target_roll, target_pitch in (
            (30.0, 20.0),
            (-30.0, 25.0),
            (25.0, -30.0),
            (-20.0, -15.0),
        ):
            sim = VisualImu(dt=0.01)
            for _ in range(300):  # 3.0 s 充分稳态
                f = sim.step(target_roll, target_pitch, 0.0, 0.0)

            self.assertAlmostEqual(f.roll_deg, target_roll, places=4)
            self.assertAlmostEqual(f.pitch_deg, target_pitch, places=4)

            # 校验比力模长为 1g，且各轴符号符合 FRD
            f_norm = math.sqrt(f.fx_g**2 + f.fy_g**2 + f.fz_g**2)
            self.assertAlmostEqual(f_norm, 1.0, places=12)
            self.assertAlmostEqual(f.fx_g, math.sin(math.radians(f.pitch_deg)), places=10)
            self.assertAlmostEqual(
                f.fy_g,
                -math.cos(math.radians(f.pitch_deg)) * math.sin(math.radians(f.roll_deg)),
                places=10,
            )
            self.assertAlmostEqual(
                f.fz_g,
                -math.cos(math.radians(f.pitch_deg)) * math.cos(math.radians(f.roll_deg)),
                places=10,
            )

            # 无噪静态双轴：acc / 普通互补 / 自适应互补全部准确
            self.assertAlmostEqual(f.acc_roll_deg, f.roll_deg, places=6)
            self.assertAlmostEqual(f.acc_pitch_deg, f.pitch_deg, places=6)
            self.assertAlmostEqual(f.est_roll_deg, f.roll_deg, places=4)
            self.assertAlmostEqual(f.est_pitch_deg, f.pitch_deg, places=4)
            self.assertAlmostEqual(f.adaptive_roll_deg, f.roll_deg, places=4)
            self.assertAlmostEqual(f.adaptive_pitch_deg, f.pitch_deg, places=4)
            self.assertGreater(f.trust, 0.999)

    def test_compound_axis_body_gyro_coupling_and_recovery(self) -> None:
        """先滚转到 +30° 稳态，再做俯仰运动，验证机体 gz_dps 非零耦合与估计器准确还原。"""
        sim = VisualImu(dt=0.01)
        for _ in range(250):
            sim.step(30.0, 0.0, 0.0, 0.0)

        max_gz_abs = 0.0
        max_est_err = 0.0
        max_adp_err = 0.0
        saw_coupling = False

        for _ in range(150):
            prev_pitch = sim.current().pitch_deg
            f = sim.step(30.0, 25.0, 0.0, 0.0)
            pitch_rate_dps = (f.pitch_deg - prev_pitch) / sim.dt

            if abs(pitch_rate_dps) > 10.0:
                saw_coupling = True
                # 当 roll=30° 且 pitch_rate > 0 时：gy ≈ pitch_rate*cos(30°), gz ≈ -pitch_rate*sin(30°)
                self.assertAlmostEqual(
                    f.gy_dps,
                    pitch_rate_dps * math.cos(math.radians(30.0)),
                    places=2,
                )
                self.assertAlmostEqual(
                    f.gz_dps,
                    -pitch_rate_dps * math.sin(math.radians(30.0)),
                    places=2,
                )

            max_gz_abs = max(max_gz_abs, abs(f.gz_dps))
            max_est_err = max(
                max_est_err,
                abs(f.est_roll_deg - f.roll_deg),
                abs(f.est_pitch_deg - f.pitch_deg),
            )
            max_adp_err = max(
                max_adp_err,
                abs(f.adaptive_roll_deg - f.roll_deg),
                abs(f.adaptive_pitch_deg - f.pitch_deg),
            )

        self.assertTrue(saw_coupling)
        self.assertGreater(max_gz_abs, 20.0)
        self.assertLess(max_est_err, 1e-3)
        self.assertLess(max_adp_err, 1e-3)

    def test_manual_accel_coast_and_brake_no_zero_crossing(self) -> None:
        sim = VisualImu(dt=0.01)

        # 1. 手动 +0.2g 持续加速 2 秒
        for _ in range(200):
            f = sim.step(0.0, 0.0, 0.2, -0.1)
        expected_vx = 0.2 * G_MPS2 * 2.0
        expected_vy = -0.1 * G_MPS2 * 2.0
        expected_x = 0.5 * 0.2 * G_MPS2 * (2.0**2)
        expected_y = 0.5 * (-0.1) * G_MPS2 * (2.0**2)
        self.assertAlmostEqual(f.vx_ms, expected_vx, places=9)
        self.assertAlmostEqual(f.vy_ms, expected_vy, places=9)
        self.assertAlmostEqual(f.x_m, expected_x, places=9)
        self.assertAlmostEqual(f.y_m, expected_y, places=9)

        # 2. 松开后匀速，且比力恢复为 (0, 0, -1)g（区分匀速与加速度）
        for _ in range(100):
            f = sim.step(0.0, 0.0, 0.0, 0.0)
        self.assertAlmostEqual(f.vx_ms, expected_vx, places=9)
        self.assertAlmostEqual(f.vy_ms, expected_vy, places=9)
        self.assertAlmostEqual(f.x_m, expected_x + expected_vx * 1.0, places=9)
        self.assertAlmostEqual(f.y_m, expected_y + expected_vy * 1.0, places=9)
        self.assertAlmostEqual(f.fx_g, 0.0, places=12)
        self.assertAlmostEqual(f.fy_g, 0.0, places=12)
        self.assertAlmostEqual(f.fz_g, -1.0, places=12)

        # 3. 刹车最大约 0.6g 且绝不穿零
        max_brake_g = 0.0
        for _ in range(150):
            f = sim.step(0.0, 0.0, 0.5, 0.5, brake=True)
            a_mag = math.hypot(f.ax_g, f.ay_g)
            max_brake_g = max(max_brake_g, a_mag)
            self.assertLessEqual(a_mag, BRAKE_MAX_G + 1e-9)
            self.assertGreaterEqual(f.vx_ms, 0.0)  # 原为正，不穿零
            self.assertLessEqual(f.vy_ms, 0.0)  # 原为负，不穿零

        self.assertAlmostEqual(max_brake_g, BRAKE_MAX_G, places=6)
        self.assertEqual(f.vx_ms, 0.0)
        self.assertEqual(f.vy_ms, 0.0)
        self.assertEqual(f.ax_g, 0.0)
        self.assertEqual(f.ay_g, 0.0)


class TestDemoPresetsAndAdaptiveComparison(unittest.TestCase):
    def test_demo_command_boundaries_with_float_rounding(self) -> None:
        tilt_deg = math.degrees(math.atan(0.2))

        # 边界前一个步长仍属上一段，边界处因浮点舍入略小（如 1.0 - 1e-12）应归入新一段
        self.assertEqual(demo_command("push", 0.0), (0.0, 0.0, 0.0, 0.0, False))
        self.assertEqual(demo_command("push", 0.99), (0.0, 0.0, 0.0, 0.0, False))
        self.assertEqual(demo_command("push", 1.0 - 1e-12), (0.0, 0.0, 0.2, 0.0, False))
        self.assertEqual(demo_command("push", 2.99), (0.0, 0.0, 0.2, 0.0, False))
        self.assertEqual(demo_command("push", 3.0 - 1e-12), (0.0, 0.0, 0.0, 0.0, False))
        self.assertEqual(demo_command("push", 4.99), (0.0, 0.0, 0.0, 0.0, False))
        self.assertEqual(demo_command("push", 5.0 - 1e-12), (0.0, 0.0, 0.0, 0.0, True))
        self.assertEqual(demo_command("push", 5.99), (0.0, 0.0, 0.0, 0.0, True))
        self.assertEqual(demo_command("push", 6.0 - 1e-12), (0.0, 0.0, 0.0, 0.0, False))

        self.assertEqual(demo_command("tilt", 0.99), (0.0, 0.0, 0.0, 0.0, False))
        self.assertAlmostEqual(demo_command("tilt", 1.0 - 1e-12)[1], tilt_deg, places=12)
        self.assertAlmostEqual(demo_command("tilt", 4.99)[1], tilt_deg, places=12)
        self.assertEqual(demo_command("tilt", 5.0 - 1e-12), (0.0, 0.0, 0.0, 0.0, False))

        # mixed 具有非零倾角与水平加速度，并在 5~6s 刹车回平，6~8s 停稳
        m_acc = demo_command("mixed", 1.0 - 1e-12)
        self.assertNotEqual(m_acc[0], 0.0)
        self.assertNotEqual(m_acc[1], 0.0)
        self.assertNotEqual(m_acc[2], 0.0)
        self.assertFalse(m_acc[4])
        m_coast = demo_command("mixed", 3.0 - 1e-12)
        self.assertEqual(m_coast[2], 0.0)
        self.assertEqual(m_coast[3], 0.0)
        self.assertFalse(m_coast[4])
        self.assertEqual(demo_command("mixed", 5.0 - 1e-12), (0.0, 0.0, 0.0, 0.0, True))
        self.assertEqual(demo_command("mixed", 6.0 - 1e-12), (0.0, 0.0, 0.0, 0.0, False))

    def test_tilt_vs_push_at_2_5s_and_full_recovery(self) -> None:
        tilt_frames = _run_demo("tilt", dt=0.01)
        push_frames = _run_demo("push", dt=0.01)

        ft = _frame_at(tilt_frames, 2.5)
        fp = _frame_at(push_frames, 2.5)
        expected_deg = math.degrees(math.atan(0.2))

        # 2.5s 对照：两者加速度计表观俯仰角几乎一致（≈ +11.31°）
        self.assertAlmostEqual(ft.acc_pitch_deg, expected_deg, places=2)
        self.assertAlmostEqual(fp.acc_pitch_deg, expected_deg, places=6)

        # tilt 场景：真实抬头，普通/自适应均准确，trust 高
        self.assertAlmostEqual(ft.pitch_deg, expected_deg, places=2)
        self.assertAlmostEqual(ft.est_pitch_deg, ft.pitch_deg, places=2)
        self.assertAlmostEqual(ft.adaptive_pitch_deg, ft.pitch_deg, places=2)
        self.assertGreater(ft.trust, 0.98)

        # push 场景：真实水平，普通互补被明显拉偏，自适应明显减弱且 trust 下降
        self.assertEqual(fp.pitch_deg, 0.0)
        self.assertGreater(fp.est_pitch_deg, 7.0)
        self.assertLess(abs(fp.adaptive_pitch_deg), 1.0)
        self.assertLess(abs(fp.adaptive_pitch_deg), 0.15 * abs(fp.est_pitch_deg))
        self.assertLess(fp.trust, 0.1)

        # push 匀速段末（t=5.0s）：加速度计归零、trust 恢复、估计回归水平
        fp_coast = _frame_at(push_frames, 5.0)
        self.assertGreater(fp_coast.vx_ms, 3.5)
        self.assertAlmostEqual(fp_coast.acc_pitch_deg, 0.0, places=12)
        self.assertGreater(fp_coast.trust, 0.95)
        self.assertLess(abs(fp_coast.adaptive_pitch_deg), 0.2)

        # push 刹车与停稳段（t=8.0s）：速度归零、trust 恢复、两估计恢复
        fp_end = _frame_at(push_frames, 8.0)
        self.assertEqual(fp_end.vx_ms, 0.0)
        self.assertEqual(fp_end.vy_ms, 0.0)
        self.assertGreater(fp_end.trust, 0.99)
        self.assertLess(abs(fp_end.adaptive_pitch_deg), 0.1)
        self.assertLess(abs(fp_end.est_pitch_deg), 1.0)

        # tilt 结束时回平停稳
        ft_end = _frame_at(tilt_frames, 8.0)
        self.assertLess(abs(ft_end.pitch_deg), 1e-4)
        self.assertLess(abs(ft_end.est_pitch_deg), 1e-3)
        self.assertLess(abs(ft_end.adaptive_pitch_deg), 1e-3)

    def test_mixed_demo_adaptive_outperforms_fixed(self) -> None:
        frames = _run_demo("mixed", dt=0.01)
        f25 = _frame_at(frames, 2.5)
        f50 = _frame_at(frames, 5.0)
        f80 = _frame_at(frames, 8.0)

        est_err_25 = math.hypot(f25.est_roll_deg - f25.roll_deg, f25.est_pitch_deg - f25.pitch_deg)
        adp_err_25 = math.hypot(
            f25.adaptive_roll_deg - f25.roll_deg,
            f25.adaptive_pitch_deg - f25.pitch_deg,
        )
        self.assertGreater(est_err_25, 8.0)
        self.assertLess(adp_err_25, 1.5)
        self.assertLess(f25.trust, 0.1)

        # 匀速保持倾角时恢复可信
        self.assertGreater(f50.trust, 0.95)
        self.assertLess(abs(f50.adaptive_roll_deg - f50.roll_deg), 0.2)
        self.assertLess(abs(f50.adaptive_pitch_deg - f50.pitch_deg), 0.2)

        # 结束停稳回平
        self.assertEqual(f80.vx_ms, 0.0)
        self.assertEqual(f80.vy_ms, 0.0)
        self.assertLess(abs(f80.roll_deg), 1e-4)
        self.assertLess(abs(f80.pitch_deg), 1e-4)
        self.assertLess(abs(f80.adaptive_roll_deg), 0.1)
        self.assertLess(abs(f80.adaptive_pitch_deg), 0.1)


class TestMultiDtAndEdgeCases(unittest.TestCase):
    def test_multi_dt_consistency(self) -> None:
        ref = _frame_at(_run_demo("push", dt=0.01), 2.5)
        for dt in (0.005, 0.02, 0.05):
            f25 = _frame_at(_run_demo("push", dt=dt), 2.5)
            f80 = _frame_at(_run_demo("push", dt=dt), 8.0)
            self.assertAlmostEqual(f25.vx_ms, ref.vx_ms, places=6)
            self.assertAlmostEqual(f25.x_m, ref.x_m, places=6)
            self.assertAlmostEqual(f25.est_pitch_deg, ref.est_pitch_deg, delta=0.35)
            self.assertLess(abs(f25.adaptive_pitch_deg), 1.5)
            self.assertEqual(f80.vx_ms, 0.0)
            self.assertGreater(f80.trust, 0.99)

    def test_invalid_and_non_finite_inputs_preserve_state(self) -> None:
        for bad_dt in (0.0, -0.01, float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ValueError):
                VisualImu(dt=bad_dt)

        sim = VisualImu(dt=0.01)
        valid_frame = sim.step(10.0, -5.0, 0.1, -0.1)

        bad_inputs = (
            (float("nan"), 0.0, 0.0, 0.0),
            (0.0, float("inf"), 0.0, 0.0),
            (0.0, 0.0, float("-inf"), 0.0),
            (0.0, 0.0, 0.0, float("nan")),
        )
        for args in bad_inputs:
            with self.assertRaises(ValueError):
                sim.step(*args)
            self.assertEqual(sim.current(), valid_frame)

        with self.assertRaises(ValueError):
            demo_command("unknown", 0.0)
        with self.assertRaises(ValueError):
            demo_command("push", float("nan"))
        with self.assertRaises(ValueError):
            demo_command("tilt", float("inf"))

    def test_extreme_finite_inputs_are_clamped_and_finite(self) -> None:
        sim = VisualImu(dt=0.01)
        for _ in range(300):
            f = sim.step(1e6, -1e6, 1e6, -1e6)
        for name in REQUIRED_FRAME_FIELDS:
            val = getattr(f, name)
            self.assertIs(type(val), float)
            self.assertTrue(math.isfinite(val), f"{name} not finite: {val}")
        self.assertLessEqual(abs(f.roll_deg), MAX_ANGLE_DEG + 1e-9)
        self.assertLessEqual(abs(f.pitch_deg), MAX_ANGLE_DEG + 1e-9)
        self.assertLessEqual(abs(f.ax_g), MAX_ACCEL_G + 1e-9)
        self.assertLessEqual(abs(f.ay_g), MAX_ACCEL_G + 1e-9)
        self.assertGreaterEqual(f.trust, 0.0)
        self.assertLessEqual(f.trust, 1.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
