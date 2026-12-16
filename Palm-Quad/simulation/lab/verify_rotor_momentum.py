"""
Palm Quad Lab V1.2「理想悬停功率对比」纯离线自动化验证脚本。

验证覆盖：
1. 纯数学与物理内核：
   - 隔离等载桨公式：A总 = N*pi*D^2/4，P理想 = T*sqrt(T/(2*rho*A总))。
   - 默认教学示例：100 N、4 桨、rho=1.225 kg/m^3、直径 0.5 m / 1.0 m，
     验证约 721 W / 360 W，未取整比值精确 2.0，面积比精确 4.0。
   - 同面积异桨数、密度缩放、推力 3/2 次方缩放及 P理想(D) 曲线采样一致性。
   - 零推力边界：归零且 0/0 比值与力效明确为 None（无 NaN/Inf）。
   - 无效输入拒绝：直径 <=0、桨数 <=0/小数/布尔/超范围、密度 <=0、负推力、空值/非有限数。
   - 缺 C_T 不推算唯一转速。
2. GUI 与集成验证：
   - 从主窗口「部件图鉴」→「旋翼计算」打开非模态窗口，验证顶栏 V1.2 醒目入口与模式切换。
   - 滑杆与精确数字双向联动（含超出滑杆上限的精确数值保持）。
   - 可展开公式/代入/单位/模型假设面板展开与收起、实时更新。
   - 零推力与无效输入 UI 告警与一键「恢复示例」。
   - 1366×768 紧凑窗口与 1680×960 大屏实渲染检查（不修改任何已有截图文件）。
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
from rotor_momentum import (  # noqa: E402
    DEFAULT_AIR_DENSITY_KG_M3,
    DEFAULT_SCHEME_A_COUNT,
    DEFAULT_SCHEME_A_DIAMETER_M,
    DEFAULT_SCHEME_B_COUNT,
    DEFAULT_SCHEME_B_DIAMETER_M,
    DEFAULT_TOTAL_THRUST_N,
    build_formula_breakdown_text,
    compute_ideal_hover_power_w,
    compute_total_disk_area_m2,
    evaluate_momentum_comparison,
    evaluate_momentum_from_texts,
    parse_positive_int,
    sample_power_vs_diameter_curve,
)
from widgets.rotor_calc_window import RotorCalcWindow  # noqa: E402


class TestRotorMomentumMath(unittest.TestCase):
    """V1.2 纯动量理论计算内核与数学边界测试（无 GUI 依赖）。"""

    def test_default_example_100n_4rotors_0p5_vs_1m(self) -> None:
        res = evaluate_momentum_comparison(
            DEFAULT_TOTAL_THRUST_N,
            DEFAULT_AIR_DENSITY_KG_M3,
            scheme_a_count=DEFAULT_SCHEME_A_COUNT,
            scheme_a_diameter_m=DEFAULT_SCHEME_A_DIAMETER_M,
            scheme_b_count=DEFAULT_SCHEME_B_COUNT,
            scheme_b_diameter_m=DEFAULT_SCHEME_B_DIAMETER_M,
        )
        self.assertEqual(res.version, "V1.2")
        self.assertEqual(res.solve_status_code, "OK")
        self.assertTrue(res.scheme_a.valid)
        self.assertTrue(res.scheme_b.valid)

        # 面积验证
        expected_area_a = 4 * math.pi * (0.5 ** 2) / 4.0
        expected_area_b = 4 * math.pi * (1.0 ** 2) / 4.0
        self.assertAlmostEqual(res.scheme_a.total_disk_area_m2, expected_area_a, places=12)
        self.assertAlmostEqual(res.scheme_b.total_disk_area_m2, expected_area_b, places=12)
        self.assertAlmostEqual(res.area_ratio_b_over_a, 4.0, places=12)

        # 理想悬停功率验证（约 721 W vs 360 W，未取整比值精确 2）
        expected_pa = 100.0 * math.sqrt(100.0 / (2.0 * 1.225 * expected_area_a))
        expected_pb = 100.0 * math.sqrt(100.0 / (2.0 * 1.225 * expected_area_b))
        self.assertAlmostEqual(res.scheme_a.ideal_power_w, expected_pa, places=9)
        self.assertAlmostEqual(res.scheme_b.ideal_power_w, expected_pb, places=9)
        self.assertEqual(round(res.scheme_a.ideal_power_w), 721)
        self.assertEqual(round(res.scheme_b.ideal_power_w), 360)
        self.assertAlmostEqual(res.power_ratio_a_over_b, 2.0, places=12)
        self.assertAlmostEqual(res.power_ratio_b_over_a, 0.5, places=12)
        self.assertAlmostEqual(res.power_change_pct_b_vs_a, -50.0, places=10)

        # 单桨功率与独立单桨公式恒等
        t1 = 100.0 / 4.0
        a1_a = math.pi * (0.5 ** 2) / 4.0
        self.assertAlmostEqual(
            res.scheme_a.ideal_power_per_rotor_w,
            t1 * math.sqrt(t1 / (2.0 * 1.225 * a1_a)),
            places=9,
        )

        # 缺 C_T 不推唯一转速
        self.assertIsNone(res.scheme_a.rpm_estimate)
        self.assertIsNone(res.scheme_b.rpm_estimate)
        self.assertIn("C_T", res.scheme_a.rpm_unavailable_reason)
        self.assertIn("C_T", res.no_ct_rpm_note)

    def test_scaling_laws_and_curve_sampling(self) -> None:
        # 1. 同总扫掠面积异桨数：4 桨 0.5 m 与 1 桨 1.0 m 总面积均为 pi/4，功率应完全相等
        same_area = evaluate_momentum_comparison(
            100.0, 1.225,
            scheme_a_count=4, scheme_a_diameter_m=0.5,
            scheme_b_count=1, scheme_b_diameter_m=1.0,
        )
        self.assertAlmostEqual(same_area.area_ratio_b_over_a, 1.0, places=12)
        self.assertAlmostEqual(same_area.power_ratio_a_over_b, 1.0, places=12)
        self.assertAlmostEqual(same_area.power_diff_b_minus_a_w, 0.0, places=9)

        # 2. 推力变为 4 倍 -> 功率变为 4^(3/2) = 8 倍
        p_t1 = compute_ideal_hover_power_w(25.0, 4, 0.5, 1.225)
        p_t4 = compute_ideal_hover_power_w(100.0, 4, 0.5, 1.225)
        self.assertAlmostEqual(p_t4 / p_t1, 8.0, places=12)

        # 3. 密度变为 1/4 -> 功率变为 2 倍
        p_rho1 = compute_ideal_hover_power_w(100.0, 4, 0.5, 1.225)
        p_rho_q = compute_ideal_hover_power_w(100.0, 4, 0.5, 1.225 / 4.0)
        self.assertAlmostEqual(p_rho_q / p_rho1, 2.0, places=12)

        # 4. 曲线采样单调递减且与单点公式一致
        pts = sample_power_vs_diameter_curve(100.0, 4, 1.225, 0.2, 1.5, num_points=40)
        self.assertEqual(len(pts), 40)
        for i in range(1, len(pts)):
            self.assertGreater(pts[i][0], pts[i - 1][0])
            self.assertLess(pts[i][1], pts[i - 1][1])
        d_mid, p_mid = pts[20]
        self.assertAlmostEqual(p_mid, compute_ideal_hover_power_w(100.0, 4, d_mid, 1.225), places=9)

    def test_zero_thrust_boundary(self) -> None:
        res = evaluate_momentum_comparison(
            0.0, 1.225,
            scheme_a_count=4, scheme_a_diameter_m=0.5,
            scheme_b_count=4, scheme_b_diameter_m=1.0,
        )
        self.assertEqual(res.solve_status_code, "ZERO_THRUST")
        self.assertTrue(res.scheme_a.valid and res.scheme_b.valid)
        for sc in (res.scheme_a, res.scheme_b):
            self.assertEqual(sc.status_code, "ZERO_THRUST")
            self.assertEqual(sc.thrust_per_rotor_n, 0.0)
            self.assertEqual(sc.disk_loading_n_per_m2, 0.0)
            self.assertEqual(sc.induced_velocity_mps, 0.0)
            self.assertEqual(sc.ideal_power_w, 0.0)
            self.assertEqual(sc.ideal_power_per_rotor_w, 0.0)
            self.assertIsNone(sc.power_loading_n_per_w)
            self.assertIsNone(sc.rpm_estimate)

        self.assertEqual(res.power_diff_b_minus_a_w, 0.0)
        self.assertIsNone(res.power_ratio_a_over_b)
        self.assertIsNone(res.power_ratio_b_over_a)
        self.assertIsNone(res.power_change_pct_b_vs_a)
        self.assertAlmostEqual(res.area_ratio_b_over_a, 4.0, places=12)

    def test_invalid_inputs_rejected(self) -> None:
        # 桨数解析器严格拒绝非正整数
        for bad in ("", "0", "-4", "2.5", "4.0", "abc", "nan", "inf", True, 0, -1, 3.5):
            val, err = parse_positive_int(bad)
            self.assertIsNone(val, f"桨数 {bad!r} 应被拒绝")
            self.assertIsNotNone(err)
        self.assertEqual(parse_positive_int("4"), (4, None))
        self.assertEqual(parse_positive_int(6), (6, None))

        # 负推力
        r_neg_t = evaluate_momentum_from_texts("-10", "1.225", "4", "0.5", "4", "1")
        self.assertEqual(r_neg_t.solve_status_code, "INVALID_INPUT")
        self.assertFalse(r_neg_t.thrust_valid)
        self.assertIsNone(r_neg_t.scheme_a.ideal_power_w)

        # 无效密度（0 / 负 / NaN）
        for bad_rho in ("0", "-1.225", "nan", "inf", ""):
            r_rho = evaluate_momentum_from_texts("100", bad_rho, "4", "0.5", "4", "1")
            self.assertFalse(r_rho.density_valid)
            self.assertIsNone(r_rho.scheme_a.ideal_power_w)

        # 仅方案 B 直径无效：方案 A 保留结果，方案 B 拒绝，状态 PARTIAL_INVALID
        for bad_d in ("0", "-0.5", "nan", "inf", "abc", ""):
            r_d = evaluate_momentum_from_texts("100", "1.225", "4", "0.5", "4", bad_d)
            self.assertEqual(r_d.solve_status_code, "PARTIAL_INVALID")
            self.assertTrue(r_d.scheme_a.valid)
            self.assertFalse(r_d.scheme_b.valid)
            self.assertIsNone(r_d.scheme_b.ideal_power_w)
            self.assertIsNone(r_d.power_ratio_a_over_b)

        # 仅方案 A 桨数无效（小数或 0）
        for bad_n in ("0", "-2", "2.5", "4.0"):
            r_n = evaluate_momentum_from_texts("100", "1.225", bad_n, "0.5", "4", "1")
            self.assertEqual(r_n.solve_status_code, "PARTIAL_INVALID")
            self.assertFalse(r_n.scheme_a.valid)
            self.assertTrue(r_n.scheme_b.valid)
            self.assertIsNone(r_n.scheme_a.ideal_power_w)

        # 直接函数调用非法参数抛 ValueError
        with self.assertRaises(ValueError):
            compute_total_disk_area_m2(0, 0.5)
        with self.assertRaises(ValueError):
            compute_ideal_hover_power_w(100.0, 4, 0.0, 1.225)
        with self.assertRaises(ValueError):
            compute_ideal_hover_power_w(-1.0, 4, 0.5, 1.225)

    def test_formula_breakdown_contains_units_substitution_and_assumptions(self) -> None:
        res = evaluate_momentum_comparison()
        text = build_formula_breakdown_text(res)
        for token in (
            "V1.2",
            "A总 = N × (π D² / 4)",
            "P理想 = T × vi",
            "kg/m³",
            "m²",
            "m/s",
            "720.90",
            "360.45",
            "2.000000",
            "隔离等载桨",
            "缺 C_T",
        ):
            self.assertIn(token, text)


class TestRotorMomentumUI(unittest.TestCase):
    """V1.2 GUI 入口、滑杆与精确输入联动、可展开公式、边界与多屏尺寸自测。"""

    _app: QApplication | None = None

    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or create_application([])

    def _process(self, rounds: int = 4) -> None:
        assert self._app is not None
        for _ in range(rounds):
            self._app.processEvents()

    def test_entry_from_parts_atlas_and_mode_switching(self) -> None:
        win = MainWindow()
        try:
            win.resize(1366, 768)
            win.show()
            self._process()

            win.btn_view_parts_atlas.click()
            self._process()
            win.parts_atlas_page.btn_open_rotor_calc.click()
            self._process()

            rc = win.parts_atlas_page.rotor_calc_window
            self.assertIsNotNone(rc)
            assert rc is not None
            self.assertEqual(rc.current_mode, "v11")
            self.assertTrue(rc.btn_mode_v12.isVisible())
            self.assertIn("V1.2", rc.btn_mode_v12.text())

            # 切至 V1.2
            rc.btn_mode_v12.click()
            self._process()
            self.assertEqual(rc.current_mode, "v12")
            self.assertEqual(rc.mode_stack.currentIndex(), 1)
            self.assertTrue(rc.momentum_widget.isVisible())
            self.assertIn("C_T", rc.lbl_banner.text())

            # 切回 V1.1，验证旧模式完全保留
            rc.btn_mode_v11.click()
            self._process()
            self.assertEqual(rc.current_mode, "v11")
            self.assertEqual(rc.mode_stack.currentIndex(), 0)
            self.assertIn("非 8520+48mm 实测", rc.lbl_banner.text())
        finally:
            win.close()
            self._process()

    def test_v12_controls_formula_drawer_boundaries_and_resolutions(self) -> None:
        rc = RotorCalcWindow()
        try:
            rc.resize(1220, 700)  # 1366x768 友好尺寸
            rc.show()
            rc.set_mode("v12")
            self._process()

            mw = rc.momentum_widget
            # 1. 默认示例读数核对
            self.assertAlmostEqual(mw.current_result.scheme_a.ideal_power_w, 720.895006, places=4)
            self.assertAlmostEqual(mw.current_result.scheme_b.ideal_power_w, 360.447503, places=4)
            self.assertAlmostEqual(mw.current_result.power_ratio_a_over_b, 2.0, places=9)
            va_rpm, vb_rpm, vd_rpm = mw._metric_cells["rpm"]
            self.assertEqual(va_rpm.text(), "—")
            self.assertEqual(vb_rpm.text(), "—")
            self.assertIn("C_T", vd_rpm.text())

            # 2. 滑杆 -> 输入框与计算联动
            mw.slider_diam_a.setValue(100)  # 1.00 m
            self._process()
            self.assertEqual(mw.edit_diam_a.text(), "1")
            self.assertAlmostEqual(mw.current_result.power_ratio_a_over_b, 1.0, places=9)

            # 3. 精确数字输入框（含超出滑杆上限 2.00 m 的 2.5 m）不篡改文本
            mw.set_inputs_text(diam_b="2.5", count_b="6")
            self._process()
            self.assertEqual(mw.edit_diam_b.text(), "2.5")
            self.assertEqual(mw.slider_diam_b.value(), mw.slider_diam_b.maximum())
            self.assertEqual(mw.slider_count_b.value(), 6)
            self.assertAlmostEqual(mw.current_result.scheme_b.diameter_m, 2.5, places=6)
            self.assertEqual(mw.current_result.scheme_b.rotor_count, 6)

            # 4. 可展开公式、代入、单位与假设面板
            self.assertFalse(mw.is_formula_expanded)
            self.assertFalse(mw.formula_panel.isVisible())
            mw.btn_toggle_formula.click()
            self._process()
            self.assertTrue(mw.is_formula_expanded)
            self.assertTrue(mw.formula_panel.isVisible())
            self.assertIn("2.5", mw.lbl_formula_detail.text())
            self.assertIn("隔离等载桨", mw.lbl_formula_detail.text())

            # 5. 零推力边界
            mw.set_inputs_text(thrust="0")
            self._process()
            self.assertEqual(mw.current_result.solve_status_code, "ZERO_THRUST")
            self.assertEqual(mw.current_result.scheme_a.ideal_power_w, 0.0)
            self.assertIsNone(mw.current_result.power_ratio_a_over_b)
            self.assertTrue(mw.lbl_warnings.isVisible())

            # 6. 无效输入拒绝（直径为 0、桨数为小数）
            mw.set_inputs_text(thrust="100", diam_a="0", count_b="2.5")
            self._process()
            self.assertEqual(mw.current_result.solve_status_code, "INVALID_INPUT")
            self.assertFalse(mw.current_result.scheme_a.valid)
            self.assertFalse(mw.current_result.scheme_b.valid)
            self.assertTrue(mw.lbl_warnings.isVisible())

            # 曲线在计算域边缘也必须可绘制，坐标轴留白不能触发越界。
            mw.restore_example()
            for value in ("1000000", "0.001"):
                mw.edit_diam_b.setText(value)
                self._process()
                self.assertTrue(mw.current_result.scheme_b.valid)
                self.assertFalse(mw.canvas.grab().isNull())

            # 7. 一键恢复示例
            mw.btn_restore_example.click()
            self._process()
            self.assertEqual(mw.edit_thrust.text(), "100")
            self.assertEqual(mw.edit_density.text(), "1.225")
            self.assertEqual(mw.edit_count_a.text(), "4")
            self.assertEqual(mw.edit_diam_a.text(), "0.5")
            self.assertEqual(mw.edit_count_b.text(), "4")
            self.assertEqual(mw.edit_diam_b.text(), "1")
            self.assertAlmostEqual(mw.current_result.power_ratio_a_over_b, 2.0, places=9)
            self.assertFalse(mw.lbl_warnings.isVisible())

            # 8. 1366x768 与 1680x960 大屏实渲染检查（仅内存 grab，不落盘不改已有截图）
            for w, h in ((1220, 700), (1680, 960)):
                rc.resize(w, h)
                self._process()
                pix = rc.grab()
                self.assertFalse(pix.isNull())
                self.assertGreaterEqual(mw.canvas.width(), 420)
                self.assertGreaterEqual(mw.canvas.height(), 360)

            # 收起公式抽屉
            mw.btn_toggle_formula.click()
            self._process()
            self.assertFalse(mw.formula_panel.isVisible())
        finally:
            rc.close()
            self._process()


if __name__ == "__main__":
    unittest.main(verbosity=2)
