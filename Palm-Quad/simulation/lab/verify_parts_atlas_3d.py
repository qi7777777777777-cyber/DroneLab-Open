"""
Palm Quad Lab V1.0「三维交互式部件实验室」纯离线自动化验收与渲染自测脚本。

验证覆盖：
1. Bitcraze MIT 网格资产、完整 LICENSE、provenance.json（固定 commit 与 SHA-256）完整性校验。
2. 14 项部件三维元数据与科普边界校验（真实复用网格 / 板载集成示意 / 选配示意清晰区分）。
3. 随机点击测验状态机确定性单元测试（范围、判题、计分、连对、显示答案）。
4. QtQuick3D + QQuickWidget 真实离线渲染、1366×768 与 1280×720 布局无越界、2D/3D 切换同步。
5. 旋转/平移/缩放交互、全部 14 项三维拾取与详情联动、选配默认隐藏防误点、爆炸滑块、
   隔离放大、半透明透视、装配空间演示动画、一键复原视角与三维随机点击测验闭环。
6. 三维初始化失败自动退回二维图鉴容错验证。
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "windows" if sys.platform == "win32" else "offscreen")

_LAB_DIR = Path(__file__).resolve().parent
if str(_LAB_DIR) not in sys.path:
    sys.path.insert(0, str(_LAB_DIR))

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from main import create_application  # noqa: E402
from main_window import MainWindow  # noqa: E402
from parts_atlas_3d_data import (  # noqa: E402
    ASSETS_3D_DIR,
    PartsQuizEngine,
    build_parts_3d_metadata,
    load_provenance,
    verify_offline_3d_assets,
)
from parts_atlas_data import build_parts_catalog  # noqa: E402
from widgets.parts_atlas_page import PartsAtlasPage  # noqa: E402


EXPECTED_PINNED_COMMIT = "38388c9da728fa98a2f00f195d55eed484e85d11"


class TestParts3DAssetsAndLogic(unittest.TestCase):
    def test_offline_assets_license_and_provenance_hashes(self) -> None:
        ok, missing = verify_offline_3d_assets()
        self.assertTrue(ok, f"离线三维资产缺失: {missing}")

        prov = load_provenance()
        self.assertEqual(prov["upstream_commit"], EXPECTED_PINNED_COMMIT)
        self.assertEqual(prov["license"], "MIT")
        self.assertIn("bitcraze/crazyflie-simulation", prov["upstream_repo"])

        lic_path = ASSETS_3D_DIR / prov["license_file"]
        lic_text = lic_path.read_text(encoding="utf-8")
        self.assertIn("MIT License", lic_text)
        self.assertIn("Bitcraze", lic_text)

        self.assertEqual(len(prov["assets"]), 8)
        for entry in prov["assets"]:
            mesh_path = ASSETS_3D_DIR / entry["mesh_file"]
            self.assertTrue(mesh_path.is_file(), f"缺少网格: {mesh_path}")
            digest = hashlib.sha256(mesh_path.read_bytes()).hexdigest()
            self.assertEqual(digest, entry["mesh_sha256"], f"网格哈希不匹配: {mesh_path.name}")

    def test_14_parts_metadata_and_boundaries(self) -> None:
        catalog = build_parts_catalog()
        meta_list = build_parts_3d_metadata()
        self.assertEqual(len(meta_list), 14)

        cat_ids = {p.part_id for p in catalog}
        meta_ids = {m.part_id for m in meta_list}
        self.assertEqual(meta_ids, cat_ids)

        by_id = {m.part_id: m for m in meta_list}
        mesh_parts = {m.part_id for m in meta_list if m.representation == "mesh_mit"}
        integ_parts = {m.part_id for m in meta_list if m.representation == "integrated_schematic"}
        opt_parts = {m.part_id for m in meta_list if m.representation == "optional_schematic"}

        self.assertEqual(mesh_parts, {"frame", "propeller", "motor", "battery"})
        self.assertEqual(integ_parts, {"esc", "fc", "imu", "receiver"})
        self.assertEqual(opt_parts, {"camera", "rangefinder", "gps", "barometer", "magnetometer", "optical_flow"})

        self.assertIn("ESP32-S3", by_id["fc"].representation_label)
        self.assertIn("非实测", by_id["fc"].representation_label)
        self.assertIn("MPU6050", by_id["imu"].representation_label)
        self.assertIn("非实测", by_id["imu"].representation_label)

        orders = sorted(m.assembly_order for m in meta_list)
        self.assertEqual(orders, list(range(1, 15)))

    def test_quiz_engine_logic(self) -> None:
        quiz = PartsQuizEngine(seed=42)
        t1 = quiz.start(scope="core")
        self.assertTrue(quiz.active)
        self.assertEqual(len(quiz.pool_ids()), 8)
        self.assertEqual(t1.category, "core")

        wrong_id = "battery" if t1.part_id != "battery" else "frame"
        r_wrong = quiz.submit_click(wrong_id)
        self.assertIsNotNone(r_wrong)
        self.assertFalse(r_wrong.correct)
        self.assertEqual(r_wrong.score_correct, 0)
        self.assertEqual(r_wrong.score_total, 1)
        self.assertEqual(r_wrong.streak, 0)

        t2 = quiz.next_question()
        self.assertNotEqual(t2.part_id, t1.part_id)
        r_right = quiz.submit_click(t2.part_id)
        self.assertIsNotNone(r_right)
        self.assertTrue(r_right.correct)
        self.assertEqual(r_right.score_correct, 1)
        self.assertEqual(r_right.score_total, 2)
        self.assertEqual(r_right.streak, 1)

        t3 = quiz.start(scope="all")
        self.assertEqual(len(quiz.pool_ids()), 14)
        rev = quiz.reveal_answer()
        self.assertEqual(rev.part_id, t3.part_id)
        self.assertTrue(quiz.revealed)
        quiz.stop()
        self.assertFalse(quiz.active)


class TestPartsAtlas3DUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or create_application(["verify_parts_atlas_3d"])

    def setUp(self) -> None:
        self.win = MainWindow()
        self.win.setAttribute(Qt.WA_DontShowOnScreen)
        self.win.resize(1366, 768)
        self.win.show()
        self._app.processEvents()

    def tearDown(self) -> None:
        self.win.close()
        self._app.processEvents()

    def _pump_3d(self, view_3d, ms: int = 80) -> None:
        QTest.qWait(ms)
        if view_3d.quick_widget is not None:
            view_3d.quick_widget.grabFramebuffer()
        self._app.processEvents()

    def test_3d_load_2d_3d_toggle_and_compact_layout(self) -> None:
        self.win.set_workspace_mode("parts_atlas")
        page = self.win.parts_atlas_page
        self._pump_3d(page.view_3d, 100)

        self.assertTrue(page.view_3d.is_available, f"3D 初始化失败: {page.view_3d.init_error}")
        self.assertEqual(page.view_mode, "3d")
        self.assertTrue(page.btn_mode_3d.isChecked())

        # 检查 1366x768 与 1280x720 下 3D 视口尺寸正常
        for w, h in ((1366, 768), (1280, 720)):
            self.win.resize(w, h)
            self._pump_3d(page.view_3d, 60)
            qw = page.view_3d.quick_widget
            self.assertGreater(qw.width(), 420, f"{w}x{h} 下 3D 视口过窄: {qw.width()}")
            self.assertGreater(qw.height(), 360, f"{w}x{h} 下 3D 视口过矮: {qw.height()}")

        # 2D <-> 3D 切换保持当前选中部件同步
        page.select_part("battery")
        page.set_view_mode("2d")
        self._app.processEvents()
        self.assertEqual(page.view_mode, "2d")
        self.assertEqual(page.canvas.selected_part_id, "battery")

        page.set_view_mode("3d")
        self._pump_3d(page.view_3d, 60)
        self.assertEqual(page.view_mode, "3d")
        self.assertEqual(page.view_3d.selected_part_id, "battery")

    def test_pick_all_14_parts_and_optional_hidden_by_default(self) -> None:
        self.win.set_workspace_mode("parts_atlas")
        self.win.resize(1366, 768)
        page = self.win.parts_atlas_page
        v3 = page.view_3d
        self._pump_3d(v3, 120)

        # 1) 默认不显示选配模块，扫描视口不应拾取到选配部件
        self.assertFalse(v3.btn_show_optional.isChecked())
        qw = v3.quick_widget
        optional_ids = {"camera", "rangefinder", "gps", "barometer", "magnetometer", "optical_flow"}
        for y in range(80, qw.height() - 60, 40):
            for x in range(80, qw.width() - 60, 40):
                hit = v3.pick_at_widget_pos(x, y)
                self.assertNotIn(hit, optional_ids, f"默认隐藏时不应拾取到选配部件: {hit}")

        # 2) 开启选配 + 爆炸 90%，逐一投影并真实点击全部 14 项，校验 3D -> 目录 -> 详情全链路同步
        v3.set_show_optional(True)
        v3.set_explode_percent(90)
        self._pump_3d(v3, 90)

        for part in page.parts_catalog:
            px, py, valid = v3.project_part_to_widget(part.part_id)
            self.assertTrue(valid, f"{part.part_id} 投影超界: ({px}, {py})")
            picked = v3.pick_at_widget_pos(px, py)
            self.assertEqual(picked, part.part_id, f"3D 拾取不匹配 {part.part_id}: 实际={picked}")

            QTest.mouseClick(qw, Qt.LeftButton, Qt.NoModifier, QPoint(int(round(px)), int(round(py))))
            self._app.processEvents()
            self.assertEqual(page.selected_part_id, part.part_id)
            self.assertEqual(page.lbl_part_title.text(), part.name_zh)
            self.assertEqual(page.lbl_position.text(), part.position_text)

    def test_camera_controls_isolate_xray_assembly_and_quiz(self) -> None:
        self.win.set_workspace_mode("parts_atlas")
        self.win.resize(1366, 768)
        page = self.win.parts_atlas_page
        v3 = page.view_3d
        self._pump_3d(v3, 100)
        root = v3.root_object
        qw = v3.quick_widget

        # 保存 1366x768 完整装配态三维截图
        page.select_part("fc")
        self._pump_3d(v3, 80)
        shot_dir = _LAB_DIR / "screenshots"
        shot_dir.mkdir(parents=True, exist_ok=True)
        shot_assembled = shot_dir / "17_v10_parts_3d_assembled_1366x768.png"
        self.win.grab().save(str(shot_assembled))
        self.assertTrue(shot_assembled.exists())
        self.assertGreater(shot_assembled.stat().st_size, 15_000)

        # 1) 轨道旋转（左键拖动）与缩放（滚轮）
        yaw0 = float(root.property("cameraYaw"))
        pitch0 = float(root.property("cameraPitch"))
        dist0 = float(root.property("cameraDistance"))

        c_pt = QPoint(qw.width() // 2, qw.height() // 2)
        QTest.mousePress(qw, Qt.LeftButton, Qt.NoModifier, c_pt)
        QTest.mouseMove(qw, c_pt + QPoint(50, -25))
        QTest.mouseRelease(qw, Qt.LeftButton, Qt.NoModifier, c_pt + QPoint(50, -25))
        self._app.processEvents()
        self.assertNotAlmostEqual(float(root.property("cameraYaw")), yaw0, places=1)
        self.assertNotAlmostEqual(float(root.property("cameraPitch")), pitch0, places=1)

        wheel_ev = QWheelEvent(
            QPointF(c_pt),
            QPointF(qw.mapToGlobal(c_pt)),
            QPoint(0, 0),
            QPoint(0, 120),
            Qt.NoButton,
            Qt.NoModifier,
            Qt.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(qw, wheel_ev)
        self._app.processEvents()
        self.assertLess(float(root.property("cameraDistance")), dist0)

        # 2) 隔离放大与半透明透视
        page.select_part("imu")
        v3.set_isolate(True)
        self._pump_3d(v3, 280)
        self.assertTrue(bool(root.property("isolateMode")))
        self.assertLess(float(root.property("cameraDistance")), 100.0)

        v3.set_isolate(False)
        v3.set_xray(True)
        self._pump_3d(v3, 60)
        self.assertTrue(bool(root.property("xrayMode")))

        # 3) 装配空间演示动画
        v3.start_assembly_demo()
        self._pump_3d(v3, 200)
        self.assertTrue(bool(root.property("assemblyActive")))
        prog_mid = float(root.property("assemblyProgress"))
        self.assertGreater(prog_mid, 0.0)
        v3.stop_assembly_demo()
        self.assertFalse(bool(root.property("assemblyActive")))

        # 4) 一键复原视角
        v3.reset_view()
        self._pump_3d(v3, 280)
        self.assertEqual(v3.slider_explode.value(), 0)
        self.assertFalse(v3.btn_isolate.isChecked())
        self.assertFalse(v3.btn_xray.isChecked())
        self.assertAlmostEqual(float(root.property("cameraYaw")), 34.0, delta=1.0)
        self.assertAlmostEqual(float(root.property("cameraDistance")), 165.0, delta=2.0)

        # 5) 交互式三维随机点击测验 + 爆炸态测验截图
        v3.set_explode_percent(85)
        v3.set_quiz_active(True)
        self._pump_3d(v3, 100)
        self.assertTrue(v3.quiz.active)
        self.assertTrue(v3.quiz_frame.isVisible())
        target = v3.quiz.current_target
        self.assertIsNotNone(target)

        # 保存爆炸分离 + 测验态截图
        shot_exploded = shot_dir / "18_v10_parts_3d_exploded_quiz_1366x768.png"
        self.win.grab().save(str(shot_exploded))
        self.assertTrue(shot_exploded.exists())
        self.assertGreater(shot_exploded.stat().st_size, 15_000)

        # 模拟在 3D 中点击目标部件并验证答对反馈
        px, py, valid = v3.project_part_to_widget(target.part_id)
        self.assertTrue(valid)
        QTest.mouseClick(qw, Qt.LeftButton, Qt.NoModifier, QPoint(int(round(px)), int(round(py))))
        self._app.processEvents()
        self.assertEqual(v3.quiz.score_correct, 1)
        self.assertEqual(v3.quiz.score_total, 1)
        self.assertIn("答对了", v3.lbl_quiz_feedback.text())

        v3.set_quiz_active(False)
        self.assertFalse(v3.quiz.active)

    def test_restore_after_reveal_animation_and_workspace_switch(self) -> None:
        self.win.set_workspace_mode("parts_atlas")
        v = self.win.parts_atlas_page.view_3d
        self._pump_3d(v, 100)
        root = v.root_object
        v.set_explode_percent(100)
        v.set_quiz_active(True)
        v.btn_quiz_reveal.click()
        self.assertTrue(root.property("isolateMode"))
        v.btn_quiz_next.click()
        self.assertFalse(root.property("isolateMode"))
        self.assertFalse(root.property("quizHighlightAnswer"))
        v.start_assembly_demo()
        self.assertFalse(v.quiz.active)
        self.assertTrue(root.property("assemblyActive"))
        v._assembly_progress = 0.999
        v._on_assembly_tick()
        self._pump_3d(v, 300)
        self.assertEqual(v.slider_explode.value(), 0)
        self.assertAlmostEqual(root.property("explodeAmount"), 0.0)
        v.start_assembly_demo()
        self.win.set_workspace_mode("simulation")
        self.assertFalse(root.property("assemblyActive"))
        self.assertFalse(v._assembly_timer.isActive())

    def test_3d_failure_falls_back_to_2d_cleanly(self) -> None:
        fallback_page = PartsAtlasPage(force_3d_fallback_reason="模拟 OpenGL 渲染后端不可用")
        fallback_page.setAttribute(Qt.WA_DontShowOnScreen)
        fallback_page.resize(1366, 768)
        fallback_page.show()
        self._app.processEvents()
        try:
            self.assertFalse(fallback_page.view_3d.is_available)
            self.assertEqual(fallback_page.view_mode, "2d")
            self.assertFalse(fallback_page.btn_mode_3d.isEnabled())
            self.assertTrue(fallback_page.btn_mode_2d.isChecked())
            self.assertTrue(fallback_page.lbl_fallback_banner.isVisible())
            self.assertIn("退回二维图鉴", fallback_page.lbl_fallback_banner.text())

            # 退回后 2D 图鉴点击依然完整可用
            pt = fallback_page.canvas.part_hit_point("imu")
            QTest.mouseClick(
                fallback_page.canvas,
                Qt.LeftButton,
                Qt.NoModifier,
                QPoint(int(round(pt.x())), int(round(pt.y()))),
            )
            self._app.processEvents()
            self.assertEqual(fallback_page.selected_part_id, "imu")
        finally:
            fallback_page.close()
            self._app.processEvents()


if __name__ == "__main__":
    unittest.main(verbosity=2)
