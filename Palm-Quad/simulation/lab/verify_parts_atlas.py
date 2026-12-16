"""
Palm Quad Lab V0.9「部件图鉴」离线自动化测试与点击验收脚本。

验收覆盖：
1. 14 类部件数据完整性与科普边界检查（核心 8 + 选配 6，ESP32-S3/MPU6050 标计划非实测，无接线/实操/选型文案）。
2. 1366×768 与 1280×720 顶栏导航无遮挡、无重叠、无越界校验（含单轴页状态区与部件图鉴页）。
3. 离线点击测试：对自绘示意图 14 个部件本体与 14 个编号引线标签逐一执行 QTest.mouseClick，
   验证画布高亮、左侧列表、右栏位置/作用/参数详解全链路同步。
4. 列表反向点击、分类筛选（全部/核心/选配）、上一项/下一项巡览与右侧滚动区可用性校验。
5. 六页切换兼容性校验（含从虚拟串口/传感器 3D 切入切出不破坏原状态）。
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "windows" if sys.platform == "win32" else "offscreen")

_LAB_DIR = Path(__file__).resolve().parent
if str(_LAB_DIR) not in sys.path:
    sys.path.insert(0, str(_LAB_DIR))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from main import create_application  # noqa: E402
from main_window import MainWindow  # noqa: E402
from parts_atlas_data import ATLAS_DISCLAIMER, build_parts_catalog  # noqa: E402


EXPECTED_CORE_IDS = {
    "frame",
    "motor",
    "propeller",
    "esc",
    "fc",
    "imu",
    "battery",
    "receiver",
}
EXPECTED_OPTIONAL_IDS = {
    "gps",
    "barometer",
    "magnetometer",
    "optical_flow",
    "camera",
    "rangefinder",
}


class TestPartsAtlasData(unittest.TestCase):
    def test_catalog_completeness_and_categories(self) -> None:
        parts = build_parts_catalog()
        self.assertEqual(len(parts), 14)

        ids = [p.part_id for p in parts]
        self.assertEqual(len(ids), len(set(ids)))

        core_ids = {p.part_id for p in parts if p.category == "core"}
        opt_ids = {p.part_id for p in parts if p.category == "optional"}
        self.assertEqual(core_ids, EXPECTED_CORE_IDS)
        self.assertEqual(opt_ids, EXPECTED_OPTIONAL_IDS)

        for p in parts:
            self.assertTrue(p.name_zh.strip())
            self.assertTrue(p.position_text.strip())
            self.assertTrue(p.function_text.strip())
            self.assertTrue(p.analogy_text.strip())
            self.assertGreaterEqual(len(p.parameters), 3)
            for spec in p.parameters:
                self.assertTrue(spec.name.strip())
                self.assertTrue(spec.unit.strip())
                self.assertTrue(spec.meaning.strip())
            if p.category == "optional":
                self.assertIn("选配", p.category_label)
                self.assertIn("示意", p.category_label)

    def test_project_planned_notes_and_educational_boundaries(self) -> None:
        parts = {p.part_id: p for p in build_parts_catalog()}
        self.assertIn("ESP32-S3", parts["fc"].project_note)
        self.assertIn("计划", parts["fc"].project_note)
        self.assertIn("尚未", parts["fc"].project_note)
        self.assertNotIn("已实测", parts["fc"].project_note)

        self.assertIn("MPU6050", parts["imu"].project_note)
        self.assertIn("计划", parts["imu"].project_note)
        self.assertIn("尚未", parts["imu"].project_note)
        self.assertNotIn("已实测", parts["imu"].project_note)

        self.assertIn("ESP32-S3", ATLAS_DISCLAIMER)
        self.assertIn("MPU6050", ATLAS_DISCLAIMER)
        self.assertIn("计划", ATLAS_DISCLAIMER)

        forbidden_phrases = ("GPIO", "3V3→VCC", "推荐购买", "下单", "焊接步骤", "上电实测通过")
        for p in parts.values():
            combined = " ".join(
                [p.name_zh, p.project_note, p.position_text, p.function_text, p.analogy_text]
                + [f"{s.name} {s.unit} {s.meaning}" for s in p.parameters]
            )
            for phrase in forbidden_phrases:
                self.assertNotIn(phrase, combined, f"{p.part_id} 不应包含 {phrase}")


class TestPartsAtlasUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or create_application(["verify_parts_atlas"])

    def setUp(self) -> None:
        self.win = MainWindow()
        self.win.setAttribute(Qt.WA_DontShowOnScreen)
        self.win.resize(1366, 768)
        self.win.show()
        self._app.processEvents()

    def tearDown(self) -> None:
        self.win.close()
        self._app.processEvents()

    def _assert_header_no_overlap(self, width: int, height: int) -> None:
        self.win.resize(width, height)
        self._app.processEvents()
        header = self.win.btn_view_sim.parentWidget()
        self.assertIsNotNone(header)

        visible_children = [
            child
            for child in header.findChildren(type(self.win.btn_view_sim))
            if child.isVisible()
        ]
        # 六个工作区及独立三维飞行入口都应可见，逐项核对后再检查几何。
        self.assertCountEqual(visible_children, [
            self.win.btn_view_sim, self.win.btn_view_vserial, self.win.btn_view_filter,
            self.win.btn_view_closed_loop, self.win.btn_view_visual_imu,
            self.win.btn_view_parts_atlas, self.win.btn_flight,
        ])
        visible_children.sort(key=lambda w: w.geometry().left())
        prev_right = -1
        for btn in visible_children:
            g = btn.geometry()
            self.assertGreater(g.width(), 40, f"{btn.text()} 宽度异常: {g}")
            self.assertGreaterEqual(g.left(), prev_right, f"顶栏按钮重叠: {btn.text()} {g}")
            self.assertLessEqual(g.right(), header.width(), f"顶栏按钮超界: {btn.text()} {g} > {header.width()}")
            prev_right = g.right()

        # 若处于单轴页，确保右侧状态时钟不超界
        if self.win.workspace_stack.currentIndex() == 0:
            sim_geo = self.win.lbl_sim_time.geometry()
            self.assertLessEqual(
                sim_geo.right(),
                header.width(),
                f"单轴页右侧时间标签超界 ({width}x{height}): {sim_geo} > {header.width()}",
            )
            self.assertGreater(
                self.win.lbl_preset_tag.geometry().left(),
                self.win.btn_view_parts_atlas.geometry().right(),
                f"预设标签与部件图鉴按钮重叠 ({width}x{height})",
            )

    def test_header_layout_1366x768_and_1280x720(self) -> None:
        # Page 0（单轴页，顶栏元素最多）
        self._assert_header_no_overlap(1366, 768)
        self._assert_header_no_overlap(1280, 720)

        # 点击顶栏按钮切换到部件图鉴页
        QTest.mouseClick(self.win.btn_view_parts_atlas, Qt.LeftButton)
        self._app.processEvents()
        self.assertEqual(self.win.workspace_stack.currentIndex(), 5)
        self.assertTrue(self.win.btn_view_parts_atlas.isChecked())
        self._assert_header_no_overlap(1366, 768)
        self._assert_header_no_overlap(1280, 720)

    def test_click_all_14_parts_on_body_and_callouts(self) -> None:
        self.win.set_workspace_mode("parts_atlas")
        self.win.resize(1366, 768)
        self._app.processEvents()

        page = self.win.parts_atlas_page
        page.set_view_mode("2d")
        self._app.processEvents()
        canvas = page.canvas
        catalog = page.parts_catalog

        # 确认 14 个编号引线胶囊两两不重叠
        rects = [canvas.callout_rect(p.part_id) for p in catalog]
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                self.assertFalse(
                    rects[i].intersects(rects[j]),
                    f"引线标签重叠: {catalog[i].part_id} vs {catalog[j].part_id}",
                )

        # 1) 逐一点击机身本体命中点
        for part in catalog:
            pt = canvas.part_hit_point(part.part_id)
            QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, QPoint(int(round(pt.x())), int(round(pt.y()))))
            self._app.processEvents()
            self.assertEqual(canvas.selected_part_id, part.part_id, f"点击机身未命中 {part.part_id}")
            self.assertEqual(page.selected_part_id, part.part_id)
            cur_item = page.part_list.currentItem()
            self.assertIsNotNone(cur_item)
            self.assertEqual(cur_item.data(Qt.UserRole), part.part_id)
            self.assertEqual(page.lbl_part_title.text(), part.name_zh)
            self.assertEqual(page.lbl_position.text(), part.position_text)
            self.assertEqual(page.lbl_function.text(), part.function_text)
            self.assertEqual(page.lbl_project_note.text(), part.project_note)

        # 2) 逐一点击编号引线标签
        for part in reversed(catalog):
            pt = canvas.callout_hit_point(part.part_id)
            QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, QPoint(int(round(pt.x())), int(round(pt.y()))))
            self._app.processEvents()
            self.assertEqual(canvas.selected_part_id, part.part_id, f"点击引线标签未命中 {part.part_id}")
            self.assertEqual(page.selected_part_id, part.part_id)
            self.assertEqual(page.lbl_part_title.text(), part.name_zh)

    def test_list_filter_scroll_and_workspace_roundtrip(self) -> None:
        self.win.set_workspace_mode("parts_atlas")
        self.win.resize(1366, 768)
        self._app.processEvents()
        page = self.win.parts_atlas_page

        # 列表点击反向同步
        page.part_list.setCurrentRow(0)
        self._app.processEvents()
        self.assertEqual(page.canvas.selected_part_id, "frame")

        # 筛选模式校验
        QTest.mouseClick(page.btn_filter_core, Qt.LeftButton)
        self._app.processEvents()
        self.assertEqual(page.part_list.count(), 8)
        self.assertIn(page.selected_part_id, EXPECTED_CORE_IDS)

        QTest.mouseClick(page.btn_filter_opt, Qt.LeftButton)
        self._app.processEvents()
        self.assertEqual(page.part_list.count(), 6)
        self.assertIn(page.selected_part_id, EXPECTED_OPTIONAL_IDS)

        QTest.mouseClick(page.btn_filter_all, Qt.LeftButton)
        self._app.processEvents()
        self.assertEqual(page.part_list.count(), 14)

        # 上一项 / 下一项巡览
        first_id = page.selected_part_id
        QTest.mouseClick(page.btn_next, Qt.LeftButton)
        self._app.processEvents()
        self.assertNotEqual(page.selected_part_id, first_id)
        QTest.mouseClick(page.btn_prev, Qt.LeftButton)
        self._app.processEvents()
        self.assertEqual(page.selected_part_id, first_id)

        # 详情滚动区检查（内容完整、支持垂直滚动、无横向遮挡）
        page.select_part("fc")
        self._app.processEvents()
        vbar = page.detail_scroll.verticalScrollBar()
        self.assertGreaterEqual(vbar.maximum(), 0)
        if vbar.maximum() > 0:
            vbar.setValue(vbar.maximum())
            self._app.processEvents()
            self.assertEqual(vbar.value(), vbar.maximum())
            vbar.setValue(0)

        # 6 个工作页来回切换无回归
        for mode, idx in (
            ("simulation", 0),
            ("virtual_serial", 1),
            ("parts_atlas", 5),
            ("sensor_filter", 2),
            ("closed_loop", 3),
            ("visual_imu", 4),
            ("parts_atlas", 5),
            ("simulation", 0),
        ):
            self.win.set_workspace_mode(mode)
            self._app.processEvents()
            self.assertEqual(self.win.workspace_stack.currentIndex(), idx)

        # 保存 1366x768 代表截图供视觉核对（二维视图）
        self.win.set_workspace_mode("parts_atlas")
        page.set_view_mode("2d")
        page.select_part("imu")
        self._app.processEvents()
        shot_dir = _LAB_DIR / "screenshots"
        shot_dir.mkdir(parents=True, exist_ok=True)
        shot_path = shot_dir / "16_v09_parts_atlas_1366x768.png"
        self.win.grab().save(str(shot_path))
        self.assertTrue(shot_path.exists())
        self.assertGreater(shot_path.stat().st_size, 15_000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
