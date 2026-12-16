"""
Palm Quad Lab — V0.8 VisualImuScene 独立离线自测脚本。

测试覆盖：
1. 公共 API 契约（构造、默认选项、set_frame、set_options、三大 Qt 信号、右键菜单禁用）。
2. FRD 旋转矩阵与复合角（roll+ 右侧下沉、pitch+ 机头抬起、yaw=0）。
3. 相机投影方向验证（固定机头偏向屏幕右、前/右区分清晰、抬头/右沉在屏幕投影显著）。
4. 右键拖动反投影方向与屏幕方向严格一致（正向投影与逆映射互逆、限幅 ±0.5g、松手回 0）。
5. 左键拖动倾斜信号（限幅 ±30°、松开保持不归零）、双击刹车信号、滚轮缩放。
6. 绘制只读性验证（paintEvent 不修改帧状态、不触发额外信号）。
7. 多场景/多尺寸离屏渲染不崩溃（760x350 与 1100x550；静止、真抬头、前冲加速普通/自适应、复合角、开关组合）。
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

import numpy as np

# 保证与 simulation/lab 现有 import 风格一致
_LAB_DIR = Path(__file__).resolve().parent
if str(_LAB_DIR) not in sys.path:
    sys.path.insert(0, str(_LAB_DIR))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QFocusEvent, QHideEvent, QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from visual_imu import VisualImu, demo_command
from widgets.visual_imu_scene import (
    DEFAULT_CAMERA_DISTANCE,
    MAX_ACCEL_G,
    MAX_TILT_DEG,
    VisualImuScene,
    rotation_matrix_frd,
)


def make_mock_frame(
    *,
    t_s: float = 0.0,
    roll_deg: float = 0.0,
    pitch_deg: float = 0.0,
    x_m: float = 0.0,
    y_m: float = 0.0,
    vx_ms: float = 0.0,
    vy_ms: float = 0.0,
    ax_g: float = 0.0,
    ay_g: float = 0.0,
    est_roll_deg: float | None = None,
    est_pitch_deg: float | None = None,
    adaptive_roll_deg: float | None = None,
    adaptive_pitch_deg: float | None = None,
    trust: float = 1.0,
) -> SimpleNamespace:
    """按 FRD 比力物理关系生成自洽的临时帧对象（SimpleNamespace）。"""
    rot = rotation_matrix_frd(roll_deg, pitch_deg)
    a_world = np.array([ax_g, ay_g, 0.0], dtype=np.float64)
    g_world = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    f_body = rot.T @ (a_world - g_world)
    fx_g, fy_g, fz_g = float(f_body[0]), float(f_body[1]), float(f_body[2])

    # 加速度计静态倾角解算（FRD：前加速 +0.2g -> fx=+0.2, fz=-1 -> acc_pitch=+11.31°）
    acc_roll_deg = math.degrees(math.atan2(-fy_g, -fz_g))
    acc_pitch_deg = math.degrees(math.atan2(fx_g, math.hypot(fy_g, fz_g)))

    return SimpleNamespace(
        t_s=float(t_s),
        roll_deg=float(roll_deg),
        pitch_deg=float(pitch_deg),
        x_m=float(x_m),
        y_m=float(y_m),
        vx_ms=float(vx_ms),
        vy_ms=float(vy_ms),
        ax_g=float(ax_g),
        ay_g=float(ay_g),
        fx_g=fx_g,
        fy_g=fy_g,
        fz_g=fz_g,
        gx_dps=0.0,
        gy_dps=0.0,
        gz_dps=0.0,
        acc_roll_deg=float(acc_roll_deg),
        acc_pitch_deg=float(acc_pitch_deg),
        est_roll_deg=float(roll_deg if est_roll_deg is None else est_roll_deg),
        est_pitch_deg=float(pitch_deg if est_pitch_deg is None else est_pitch_deg),
        adaptive_roll_deg=float(roll_deg if adaptive_roll_deg is None else adaptive_roll_deg),
        adaptive_pitch_deg=float(pitch_deg if adaptive_pitch_deg is None else adaptive_pitch_deg),
        trust=float(trust),
    )


class TestVisualImuScene(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.scene = VisualImuScene()
        self.scene.resize(900, 460)

    def tearDown(self) -> None:
        self.scene.close()
        self.scene.deleteLater()

    def test_defaults_and_options(self) -> None:
        self.assertTrue(self.scene.show_vectors)
        self.assertTrue(self.scene.show_estimate)
        self.assertFalse(self.scene.adaptive)
        self.assertEqual(self.scene.contextMenuPolicy(), Qt.PreventContextMenu)

        self.scene.set_options(show_vectors=False, show_estimate=True, adaptive=True)
        self.assertFalse(self.scene.show_vectors)
        self.assertTrue(self.scene.show_estimate)
        self.assertTrue(self.scene.adaptive)

    def test_frd_rotation_and_compound_angle(self) -> None:
        # +roll_deg: 右侧 (0, +1, 0) 下沉 -> +Z > 0
        r_roll = rotation_matrix_frd(20.0, 0.0)
        right_vec = r_roll @ np.array([0.0, 1.0, 0.0])
        self.assertGreater(right_vec[2], 0.3)

        # +pitch_deg: 机头 (+1, 0, 0) 抬起 -> -Z (即 z < 0)
        r_pitch = rotation_matrix_frd(0.0, 20.0)
        nose_vec = r_pitch @ np.array([1.0, 0.0, 0.0])
        self.assertLess(nose_vec[2], -0.3)

        # 复合角：R = Ry(pitch) @ Rx(roll)，正交且 det = +1
        r_comp = rotation_matrix_frd(18.0, 14.0)
        self.assertAlmostEqual(float(np.linalg.det(r_comp)), 1.0, places=9)
        np.testing.assert_allclose(r_comp.T @ r_comp, np.eye(3), atol=1e-9)

        # 前加速 +0.2g 水平：acc_pitch_deg = +11.31° 且 -R @ f_body = (-0.2, 0, +1)
        frame = make_mock_frame(ax_g=0.2)
        self.assertAlmostEqual(frame.acc_pitch_deg, math.degrees(math.atan(0.2)), places=4)
        self.assertAlmostEqual(frame.acc_pitch_deg, 11.3099, places=3)
        apparent_down = -(rotation_matrix_frd(frame.roll_deg, frame.pitch_deg) @ np.array([frame.fx_g, frame.fy_g, frame.fz_g]))
        np.testing.assert_allclose(apparent_down, np.array([-0.2, 0.0, 1.0]), atol=1e-9)

    def test_camera_projection_nose_right_and_clear_axes(self) -> None:
        cam = self.scene._camera
        pts = np.array(
            [
                [0.0, 0.0, 0.0],   # 原点
                [1.0, 0.0, 0.0],   # +X 机头前
                [0.0, 1.0, 0.0],   # +Y 右侧
                [0.0, 0.0, 1.0],   # +Z 向下
            ],
            dtype=np.float64,
        )
        sx, sy, zc = cam.project(pts, 900.0, 460.0)
        self.assertTrue(np.all(zc > 0.5))

        vx = np.array([sx[1] - sx[0], sy[1] - sy[0]])
        vy = np.array([sx[2] - sx[0], sy[2] - sy[0]])
        vz = np.array([sx[3] - sx[0], sy[3] - sy[0]])

        # 机头 +X 明显偏向屏幕右侧
        self.assertGreater(vx[0], 80.0)
        # +Z 向下指向屏幕下方
        self.assertGreater(vz[1], 80.0)
        # 向前 (+X) 与向右 (+Y) 在屏幕上有清晰夹角（> 40°）
        cos_xy = float(np.dot(vx, vy) / (np.linalg.norm(vx) * np.linalg.norm(vy)))
        ang_xy_deg = math.degrees(math.acos(max(-1.0, min(1.0, cos_xy))))
        self.assertGreater(ang_xy_deg, 40.0)

        # 抬头 +15° 时机头屏幕 Y 明显上移（sy 变小）
        nose_level = np.array([[1.0, 0.0, 0.0]])
        nose_up = (rotation_matrix_frd(0.0, 15.0) @ nose_level.T).T
        _, sy_lvl, _ = cam.project(nose_level, 900.0, 460.0)
        _, sy_up, _ = cam.project(nose_up, 900.0, 460.0)
        self.assertLess(sy_up[0], sy_lvl[0] - 15.0)

        # 右侧下沉 +20° 时右侧翼尖屏幕 Y 明显下移（sy 变大）
        wing_level = np.array([[0.0, 0.68, 0.0]])
        wing_down = (rotation_matrix_frd(20.0, 0.0) @ wing_level.T).T
        _, wy_lvl, _ = cam.project(wing_level, 900.0, 460.0)
        _, wy_dn, _ = cam.project(wing_down, 900.0, 460.0)
        self.assertGreater(wy_dn[0], wy_lvl[0] + 15.0)

    def test_right_drag_direction_matches_screen(self) -> None:
        """右拖坐标必须与画面方向一致：拖向屏幕某方向，对应的 3D 水平加速度投影回屏幕应指向同一方向。"""
        cam = self.scene._camera
        w, h = 900.0, 460.0
        origin = np.array([[0.0, 0.0, 0.0]], dtype=np.float64)
        ox, oy, _ = cam.project(origin, w, h)

        for dx, dy in [(40.0, 0.0), (-40.0, 0.0), (0.0, 35.0), (0.0, -35.0), (35.0, -20.0), (25.0, 30.0)]:
            ax_g, ay_g = self.scene.screen_delta_to_accel(dx, dy)
            tip = np.array([[ax_g, ay_g, 0.0]], dtype=np.float64)
            tx, ty, _ = cam.project(tip, w, h)
            proj_dx = float(tx[0] - ox[0])
            proj_dy = float(ty[0] - oy[0])

            # 夹角应极小（透视微小畸变内 < 6°）
            dot = dx * proj_dx + dy * proj_dy
            norm = math.hypot(dx, dy) * math.hypot(proj_dx, proj_dy)
            self.assertGreater(norm, 1e-6)
            ang_deg = math.degrees(math.acos(max(-1.0, min(1.0, dot / norm))))
            self.assertLess(ang_deg, 6.0, msg=f"drag=({dx},{dy}) -> accel=({ax_g:.3f},{ay_g:.3f}), ang={ang_deg:.2f}°")

    def test_mouse_signals_left_right_double_click_wheel(self) -> None:
        tilts: list[tuple[float, float]] = []
        moves: list[tuple[float, float]] = []
        brakes: list[int] = []

        self.scene.tiltRequested.connect(lambda r, p: tilts.append((r, p)))
        self.scene.moveRequested.connect(lambda ax, ay: moves.append((ax, ay)))
        self.scene.brakeRequested.connect(lambda: brakes.append(1))

        # 1. 左键拖动倾斜：向右 500px、向上 500px -> 限幅到 (+30°, +30°)，松开不归零
        p_start = QPointF(400.0, 250.0)
        p_end = QPointF(900.0, -250.0)
        self.scene.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, p_start, p_start, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
        self.scene.mouseMoveEvent(QMouseEvent(QMouseEvent.Type.MouseMove, p_end, p_end, Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        self.scene.mouseReleaseEvent(QMouseEvent(QMouseEvent.Type.MouseButtonRelease, p_end, p_end, Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
        self.assertEqual(len(tilts), 1)
        self.assertAlmostEqual(tilts[-1][0], MAX_TILT_DEG, places=6)
        self.assertAlmostEqual(tilts[-1][1], MAX_TILT_DEG, places=6)

        # 2. 右键拖动水平加速：限幅 ±0.5g，松手必须发 (0.0, 0.0)
        r_start = QPointF(300.0, 220.0)
        r_drag = QPointF(600.0, 120.0)
        self.scene.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, r_start, r_start, Qt.RightButton, Qt.RightButton, Qt.NoModifier))
        self.scene.mouseMoveEvent(QMouseEvent(QMouseEvent.Type.MouseMove, r_drag, r_drag, Qt.NoButton, Qt.RightButton, Qt.NoModifier))
        self.assertGreaterEqual(len(moves), 1)
        self.assertLessEqual(abs(moves[-1][0]), MAX_ACCEL_G + 1e-9)
        self.assertLessEqual(abs(moves[-1][1]), MAX_ACCEL_G + 1e-9)
        self.assertGreater(math.hypot(moves[-1][0], moves[-1][1]), 0.1)

        self.scene.mouseReleaseEvent(QMouseEvent(QMouseEvent.Type.MouseButtonRelease, r_drag, r_drag, Qt.RightButton, Qt.NoButton, Qt.NoModifier))
        self.assertEqual(moves[-1], (0.0, 0.0))

        # 3. 双击刹车
        self.scene.mouseDoubleClickEvent(
            QMouseEvent(QMouseEvent.Type.MouseButtonDblClick, p_start, p_start, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        )
        self.assertEqual(len(brakes), 1)

        # 4. 滚轮缩放
        d0 = self.scene.camera_distance
        self.assertAlmostEqual(d0, DEFAULT_CAMERA_DISTANCE, places=6)
        ev_in = QWheelEvent(p_start, p_start, QPoint(0, 0), QPoint(0, 120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        self.scene.wheelEvent(ev_in)
        self.assertLess(self.scene.camera_distance, d0)

    def test_paint_readonly_and_multiscene_render(self) -> None:
        tilts: list[tuple[float, float]] = []
        moves: list[tuple[float, float]] = []
        self.scene.tiltRequested.connect(lambda r, p: tilts.append((r, p)))
        self.scene.moveRequested.connect(lambda ax, ay: moves.append((ax, ay)))

        # 连续喂入移动帧构造轨迹
        for i in range(15):
            t = i * 0.1
            frame = make_mock_frame(
                t_s=t,
                roll_deg=0.0,
                pitch_deg=0.0,
                x_m=0.5 * 1.96 * t * t,
                y_m=0.0,
                vx_ms=1.96 * t,
                ax_g=0.2,
                est_pitch_deg=8.5,
                adaptive_pitch_deg=0.6,
                trust=0.08,
            )
            self.scene.set_frame(frame)

        before_t = frame.t_s
        for w, h in [(760, 350), (1100, 550)]:
            self.scene.resize(w, h)
            for sv, se, ad in [(True, True, False), (True, True, True), (False, True, False), (True, False, False)]:
                self.scene.set_options(show_vectors=sv, show_estimate=se, adaptive=ad)
                pm = self.scene.grab()
                self.assertEqual(pm.width(), w)
                self.assertEqual(pm.height(), h)

        # 绘制绝不推进物理或误发信号
        self.assertEqual(frame.t_s, before_t)
        self.assertEqual(len(tilts), 0)
        self.assertEqual(len(moves), 0)

    def test_real_visual_imu_frames_and_same_timestamp_trail_reset(self) -> None:
        """使用真实 VisualImu 推进 push/tilt/mixed 到 t=2.5s，验证切换同时间戳不残留旧轨迹。"""
        def run_demo_to(name: str, target_t_s: float = 2.5):
            imu = VisualImu(dt=0.01)
            frames = [imu.current()]
            steps = int(round(target_t_s / 0.01))
            for _ in range(steps):
                t_start = imu.current().t_s
                r, p, ax, ay, brk = demo_command(name, t_start)
                frames.append(imu.step(r, p, ax, ay, brake=brk))
            return frames

        push_frames = run_demo_to("push", 2.5)
        tilt_frames = run_demo_to("tilt", 2.5)
        mixed_frames = run_demo_to("mixed", 2.5)

        # 喂入完整 push 轨迹，确认轨迹已累积多点
        for f in push_frames[::5]:
            self.scene.set_frame(f)
        self.scene.set_frame(push_frames[-1])
        self.assertGreater(self.scene.trail_length, 5)
        self.assertAlmostEqual(push_frames[-1].t_s, 2.5, places=6)
        self.assertGreater(push_frames[-1].x_m, 1.0)

        # 同一时间戳 t=2.5s 从 push 切换到 tilt（位置回到 0）：必须自动清空旧轨迹，不残留连线
        self.assertAlmostEqual(tilt_frames[-1].t_s, 2.5, places=6)
        self.scene.set_frame(tilt_frames[-1])
        self.assertEqual(self.scene.trail_length, 1)

        # 公开 reset_trail() 可主动清空已累积轨迹
        for f in mixed_frames[::5]:
            self.scene.set_frame(f)
        self.scene.set_frame(mixed_frames[-1])
        self.assertGreater(self.scene.trail_length, 3)
        self.scene.reset_trail()
        self.assertEqual(self.scene.trail_length, 1)

        # 真实工作页多尺寸与多缩放倍率下正常渲染不崩溃
        for w, h in [(904, 318), (900, 318), (1030, 426), (1060, 410)]:
            self.scene.resize(w, h)
            for zoom_steps in (-2, 0, 2):
                self.scene._camera.distance = DEFAULT_CAMERA_DISTANCE
                for _ in range(abs(zoom_steps)):
                    self.scene._camera.zoom(0.90 if zoom_steps > 0 else 1.11)
                for f in (push_frames[-1], tilt_frames[-1], mixed_frames[-1]):
                    self.scene.set_frame(f)
                    pm = self.scene.grab()
                    self.assertEqual(pm.width(), w)
                    self.assertEqual(pm.height(), h)

    def test_estimate_color_unified_cyan(self) -> None:
        """普通估计与自适应估计轮廓统一使用青色 #22D3EE。"""
        self.scene.set_options(show_vectors=True, show_estimate=True, adaptive=False)
        self.assertEqual(self.scene._estimate_color().name().upper(), "#22D3EE")
        self.scene.set_options(show_vectors=True, show_estimate=True, adaptive=True)
        self.assertEqual(self.scene._estimate_color().name().upper(), "#22D3EE")

    def test_negative_ghost_thrust_on_focus_hide_and_missing_button(self) -> None:
        """负面用例：失焦、隐藏或移动事件无右键按下时，必须立即清零推力防止幽灵加速。"""
        moves: list[tuple[float, float]] = []
        self.scene.moveRequested.connect(lambda ax, ay: moves.append((ax, ay)))

        p0 = QPointF(300.0, 180.0)
        p1 = QPointF(420.0, 150.0)

        # 场景 A：右键拖动中窗口失焦 -> 自动归零
        self.scene.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, p0, p0, Qt.RightButton, Qt.RightButton, Qt.NoModifier))
        self.scene.mouseMoveEvent(QMouseEvent(QMouseEvent.Type.MouseMove, p1, p1, Qt.NoButton, Qt.RightButton, Qt.NoModifier))
        self.assertGreater(math.hypot(*moves[-1]), 0.05)
        self.scene.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut))
        self.assertEqual(moves[-1], (0.0, 0.0))
        self.assertFalse(self.scene._right_dragging)

        # 场景 B：右键拖动中窗口隐藏 -> 自动归零
        moves.clear()
        self.scene.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, p0, p0, Qt.RightButton, Qt.RightButton, Qt.NoModifier))
        self.scene.mouseMoveEvent(QMouseEvent(QMouseEvent.Type.MouseMove, p1, p1, Qt.NoButton, Qt.RightButton, Qt.NoModifier))
        self.assertGreater(math.hypot(*moves[-1]), 0.05)
        self.scene.hideEvent(QHideEvent())
        self.assertEqual(moves[-1], (0.0, 0.0))
        self.assertFalse(self.scene._right_dragging)

        # 场景 C：右键拖动中丢失释放事件，下次 mouseMove 无右键按下 -> 自动归零
        moves.clear()
        self.scene.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, p0, p0, Qt.RightButton, Qt.RightButton, Qt.NoModifier))
        self.scene.mouseMoveEvent(QMouseEvent(QMouseEvent.Type.MouseMove, p1, p1, Qt.NoButton, Qt.RightButton, Qt.NoModifier))
        self.assertGreater(math.hypot(*moves[-1]), 0.05)
        self.scene.mouseMoveEvent(QMouseEvent(QMouseEvent.Type.MouseMove, p1, p1, Qt.NoButton, Qt.NoButton, Qt.NoModifier))
        self.assertEqual(moves[-1], (0.0, 0.0))
        self.assertFalse(self.scene._right_dragging)

        # 场景 D：传入 None 帧安全复位，不崩溃
        self.scene.set_frame(None)
        self.assertEqual(self.scene.trail_length, 1)
        self.assertEqual(self.scene.grab().width(), self.scene.width())


if __name__ == "__main__":
    unittest.main(verbosity=2)
