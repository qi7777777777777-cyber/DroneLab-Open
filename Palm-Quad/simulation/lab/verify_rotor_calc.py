"""
Palm Quad Lab V1.1「旋翼计算」纯离线自动化自测与实渲染截图脚本。

验证覆盖：
1. 纯数学内核：默认虚拟教学假设、二次推力公式 T=Tref*(RPM/RPMref)^2、四桨独立转速汇总与不均提示。
2. 零边界与缺数据边界：全零转速、零质量（推重比无定义不报 inf/nan）、空值/负数/NaN/Inf、
   无效参考点（RPMref<=0 或 Tref<=0）、无效质量。
3. UI 与非模态集成：保留主窗口原导航、从「部件图鉴」内明显按钮打开独立非模态窗口（不重复弹出）、
   四桨独立输入、同步调整与同步锁定、对齐均分悬停、归零、复位默认、边界提示与核心教学声明。
4. 1366×768 布局兼容性与 Windows 原生实渲染截图输出。
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "windows" if sys.platform == "win32" else "offscreen")

_LAB_DIR = Path(__file__).resolve().parent
if str(_LAB_DIR) not in sys.path:
    sys.path.insert(0, str(_LAB_DIR))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from main import create_application  # noqa: E402
from main_window import MainWindow  # noqa: E402
from rotor_calc import (  # noqa: E402
    DEFAULT_MASS_G,
    DEFAULT_REF_RPM,
    DEFAULT_REF_THRUST_GF,
    DEFAULT_ROTOR_RPMS,
    GF_TO_NEWTON,
    compute_hover_rpm_per_rotor,
    compute_single_rotor_thrust_gf,
    evaluate_quad_rotors,
    parse_optional_float,
)
from widgets.rotor_calc_window import RotorCalcWindow  # noqa: E402


class TestRotorCalcMath(unittest.TestCase):
    """纯计算内核与数学边界单元测试（无 GUI 依赖）。"""

    def test_defaults_and_quadratic_law(self) -> None:
        res = evaluate_quad_rotors(
            DEFAULT_ROTOR_RPMS,
            DEFAULT_REF_RPM,
            DEFAULT_REF_THRUST_GF,
            DEFAULT_MASS_G,
        )
        self.assertTrue(res.reference_valid)
        self.assertTrue(res.mass_valid)
        self.assertEqual(len(res.rotors), 4)
        for r in res.rotors:
            self.assertAlmostEqual(r.rpm, 10000.0, places=6)
            self.assertAlmostEqual(r.thrust_gf, 10.0, places=6)
            self.assertAlmostEqual(r.thrust_n, 10.0 * GF_TO_NEWTON, places=7)

        self.assertAlmostEqual(res.total_thrust_gf, 40.0, places=6)
        self.assertAlmostEqual(res.total_thrust_n, 40.0 * GF_TO_NEWTON, places=7)
        self.assertAlmostEqual(res.weight_gf, 40.0, places=6)
        self.assertAlmostEqual(res.twr, 1.0, places=6)
        self.assertAlmostEqual(res.thrust_minus_weight_gf, 0.0, places=6)
        self.assertAlmostEqual(res.hover_thrust_per_rotor_gf, 10.0, places=6)
        self.assertAlmostEqual(res.hover_rpm_per_rotor, 10000.0, places=6)
        self.assertTrue(res.rotors_equal)
        self.assertEqual(res.balance_status_code, "BALANCED")

        # 二次缩放验证：2 倍转速 -> 4 倍推力；0.5 倍转速 -> 0.25 倍推力
        self.assertAlmostEqual(
            compute_single_rotor_thrust_gf(20000.0, 10000.0, 10.0), 40.0, places=6
        )
        self.assertAlmostEqual(
            compute_single_rotor_thrust_gf(5000.0, 10000.0, 10.0), 2.5, places=6
        )
        # 自定义参考点与反推均分悬停转速
        self.assertAlmostEqual(
            compute_hover_rpm_per_rotor(12.5, 20000.0, 25.0),
            20000.0 * math.sqrt(0.5),
            places=6,
        )

    def test_independent_unequal_rotors(self) -> None:
        res = evaluate_quad_rotors(
            (12000.0, 10000.0, 8000.0, 15000.0),
            ref_rpm=10000.0,
            ref_thrust_gf=10.0,
            mass_g=40.0,
        )
        expected_gf = [14.4, 10.0, 6.4, 22.5]
        for r, exp in zip(res.rotors, expected_gf):
            self.assertAlmostEqual(r.thrust_gf, exp, places=6)
        self.assertAlmostEqual(res.total_thrust_gf, sum(expected_gf), places=6)
        self.assertAlmostEqual(res.twr, sum(expected_gf) / 40.0, places=6)
        self.assertAlmostEqual(
            res.thrust_minus_weight_gf, sum(expected_gf) - 40.0, places=6
        )
        self.assertFalse(res.rotors_equal)
        self.assertEqual(res.balance_status_code, "EXCESS")
        self.assertTrue(any("不一致" in w for w in res.warnings))

    def test_zero_boundaries(self) -> None:
        # 1. 全零转速，非零质量
        res_zero_rpm = evaluate_quad_rotors((0.0, 0.0, 0.0, 0.0), 10000.0, 10.0, 40.0)
        self.assertAlmostEqual(res_zero_rpm.total_thrust_gf, 0.0, places=6)
        self.assertAlmostEqual(res_zero_rpm.twr, 0.0, places=6)
        self.assertAlmostEqual(res_zero_rpm.thrust_minus_weight_gf, -40.0, places=6)
        self.assertEqual(res_zero_rpm.balance_status_code, "ZERO_THRUST")

        # 2. 零质量边界：推重比必须为 None（明确无定义，不返回 inf/nan）
        res_zero_mass = evaluate_quad_rotors(
            (10000.0, 10000.0, 10000.0, 10000.0), 10000.0, 10.0, 0.0
        )
        self.assertTrue(res_zero_mass.mass_valid)
        self.assertAlmostEqual(res_zero_mass.weight_gf, 0.0, places=6)
        self.assertAlmostEqual(res_zero_mass.hover_thrust_per_rotor_gf, 0.0, places=6)
        self.assertAlmostEqual(res_zero_mass.hover_rpm_per_rotor, 0.0, places=6)
        self.assertIsNone(res_zero_mass.twr)
        self.assertIsNotNone(res_zero_mass.twr_undefined_reason)
        self.assertEqual(res_zero_mass.balance_status_code, "ZERO_MASS")

    def test_missing_and_invalid_boundaries(self) -> None:
        # 解析器边界
        self.assertEqual(parse_optional_float(""), (None, "缺数据"))
        self.assertEqual(parse_optional_float("abc"), (None, "格式无效"))
        nan_val, nan_err = parse_optional_float("nan")
        inf_val, inf_err = parse_optional_float("inf")
        self.assertIsNone(nan_val)
        self.assertIsNotNone(nan_err)
        self.assertIn("非有限数值", nan_err)
        self.assertIsNone(inf_val)
        self.assertIsNotNone(inf_err)
        self.assertIn("非有限数值", inf_err)

        # 单个旋翼缺数据：不静默补零，总推力必须为 None
        res_missing_rpm = evaluate_quad_rotors((10000.0, None, 10000.0, 10000.0), 10000.0, 10.0, 40.0)
        self.assertFalse(res_missing_rpm.rotors[1].rpm_valid)
        self.assertIsNone(res_missing_rpm.rotors[1].thrust_gf)
        self.assertIsNotNone(res_missing_rpm.rotors[0].thrust_gf)
        self.assertIsNone(res_missing_rpm.total_thrust_gf)
        self.assertIsNone(res_missing_rpm.twr)
        self.assertEqual(res_missing_rpm.balance_status_code, "INCOMPLETE")

        # 参考点为 0 或负：各桨推力与均分参考 RPM 为 None，但重力与每桨均分 gf 仍可算
        res_bad_ref = evaluate_quad_rotors((10000.0, 10000.0, 10000.0, 10000.0), 0.0, 10.0, 40.0)
        self.assertFalse(res_bad_ref.reference_valid)
        self.assertIsNone(res_bad_ref.total_thrust_gf)
        self.assertIsNone(res_bad_ref.hover_rpm_per_rotor)
        self.assertAlmostEqual(res_bad_ref.weight_gf, 40.0, places=6)
        self.assertAlmostEqual(res_bad_ref.hover_thrust_per_rotor_gf, 10.0, places=6)

        # 负质量：质量无效，但总推力仍可算
        res_bad_mass = evaluate_quad_rotors((10000.0, 10000.0, 10000.0, 10000.0), 10000.0, 10.0, -5.0)
        self.assertFalse(res_bad_mass.mass_valid)
        self.assertAlmostEqual(res_bad_mass.total_thrust_gf, 40.0, places=6)
        self.assertIsNone(res_bad_mass.weight_gf)
        self.assertIsNone(res_bad_mass.twr)


class TestRotorCalcUI(unittest.TestCase):
    """GUI 非模态窗口、部件图鉴入口、交互与 1366×768 布局自测。"""

    _app: QApplication | None = None

    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or create_application([])

    def _process(self, rounds: int = 4) -> None:
        assert self._app is not None
        for _ in range(rounds):
            self._app.processEvents()

    def test_entry_from_parts_atlas_non_modal_and_preserves_navigation(self) -> None:
        win = MainWindow()
        try:
            win.resize(1366, 768)
            win.show()
            self._process()

            # 原主窗口导航完整保留
            for attr in (
                "btn_view_sim",
                "btn_view_vserial",
                "btn_view_filter",
                "btn_view_closed_loop",
                "btn_view_visual_imu",
                "btn_view_parts_atlas",
            ):
                self.assertTrue(hasattr(win, attr), f"主窗口缺少原导航按钮: {attr}")

            # 切到部件图鉴页并检查显眼入口按钮
            win.btn_view_parts_atlas.click()
            self._process()
            btn = win.parts_atlas_page.btn_open_rotor_calc
            self.assertTrue(btn.isVisible())
            self.assertIn("旋翼计算", btn.text())

            # 点击按钮打开独立非模态窗口
            btn.click()
            self._process()
            rc_win = win.parts_atlas_page.rotor_calc_window
            self.assertIsNotNone(rc_win)
            assert rc_win is not None
            self.assertTrue(rc_win.isVisible())
            self.assertTrue(rc_win.isWindow())
            self.assertEqual(rc_win.windowModality(), Qt.NonModal)

            # 再次点击不重复新建窗口
            btn.click()
            self._process()
            self.assertIs(win.parts_atlas_page.rotor_calc_window, rc_win)

            # 1366×768 兼容性检查
            self.assertLessEqual(rc_win.width(), 1366)
            self.assertLessEqual(rc_win.height(), 768)
        finally:
            win.close()
            self._process()

    def test_noninteger_balance_and_out_of_range_reference(self) -> None:
        rc = RotorCalcWindow()
        try:
            for mass in (35, 80, 125):
                rc.set_mass_text(str(mass))
                rc.btn_align_hover.click()
                self.assertEqual(rc.current_result.balance_status_code, "BALANCED")
                self.assertAlmostEqual(rc.current_result.total_thrust_gf, mass, places=5)
            rc.set_reference_text("1e-200", "10")
            self.assertIsNone(rc.current_result.total_thrust_gf)
        finally:
            rc.close()

    def test_interactive_controls_boundaries_and_screenshot(self) -> None:
        rc = RotorCalcWindow()
        try:
            rc.resize(1220, 700)
            rc.show()
            self._process()

            # 核心声明文案检查
            banner = rc.lbl_banner.text()
            self.assertIn("非 8520+48mm 实测", banner)
            self.assertIn("带桨转速", banner)
            self.assertIn("直驱", banner)
            self.assertIn("推力相同", rc.lbl_stability_note.text())
            self.assertIn("姿态稳定", rc.lbl_stability_note.text())

            # 1. 四桨独立输入 + 截图（展示四个不同转速/推力与均分参考，视觉信息最丰富）
            rc.set_rotor_rpm_text(0, "12000")
            rc.set_rotor_rpm_text(1, "10000")
            rc.set_rotor_rpm_text(2, "8500")
            rc.set_rotor_rpm_text(3, "13500")
            self._process()
            self.assertAlmostEqual(rc.current_result.rotors[0].thrust_gf, 14.4, places=4)
            self.assertAlmostEqual(rc.current_result.rotors[3].thrust_gf, 18.225, places=4)
            self.assertTrue(rc.lbl_warnings.isVisible())

            shot_dir = _LAB_DIR / "screenshots"
            shot_dir.mkdir(parents=True, exist_ok=True)
            shot_path = shot_dir / "19_v11_rotor_calc_1366x768.png"
            pix = rc.grab()
            self.assertFalse(pix.isNull())
            self.assertTrue(pix.save(str(shot_path)))
            self.assertTrue(shot_path.is_file() and shot_path.stat().st_size > 10_000)

            # 2. 同步锁定与同步调整
            rc.chk_sync_lock.setChecked(True)
            rc.set_rotor_rpm_text(0, "15000")
            self._process()
            for r in rc.current_result.rotors:
                self.assertAlmostEqual(r.rpm, 15000.0, places=4)
                self.assertAlmostEqual(r.thrust_gf, 22.5, places=4)
            self.assertAlmostEqual(rc.current_result.total_thrust_gf, 90.0, places=4)

            # 3. 缺数据边界（清空 M2 输入）
            rc.chk_sync_lock.setChecked(False)
            rc.set_rotor_rpm_text(1, "")
            self._process()
            self.assertIsNone(rc.current_result.total_thrust_gf)
            self.assertIn("—", rc.lbl_total_thrust.text())
            self.assertTrue(rc.lbl_warnings.isVisible())

            # 4. 零质量边界
            rc.set_rotor_rpm_text(1, "10000")
            rc.set_mass_text("0")
            self._process()
            self.assertIsNone(rc.current_result.twr)
            self.assertIn("无定义", rc.lbl_twr.text())

            # 5. 一键复位默认
            rc.reset_defaults()
            self._process()
            self.assertAlmostEqual(rc.current_result.total_thrust_gf, 40.0, places=4)
            self.assertAlmostEqual(rc.current_result.twr, 1.0, places=4)
            self.assertEqual(rc.current_result.balance_status_code, "BALANCED")

            # 6. 四桨归零与一键对齐均分悬停
            rc.zero_all_rotors()
            self._process()
            self.assertAlmostEqual(rc.current_result.total_thrust_gf, 0.0, places=4)
            rc.align_to_hover_rpm()
            self._process()
            self.assertAlmostEqual(rc.current_result.total_thrust_gf, 40.0, places=2)
        finally:
            rc.close()
            self._process()


if __name__ == "__main__":
    unittest.main(verbosity=2)
