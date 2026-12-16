"""
Palm Quad Lab V1.3「静态螺旋桨实验数据与平方律对照」纯离线单元测试（内核 + PySide6/PyQtGraph UI）。
不访问网络，不下载也不打包任何真实 UIUC 数据，不修改截图或入口文件。
"""

from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "windows" if sys.platform == "win32" else "offscreen")

_LAB_DIR = Path(__file__).resolve().parent
if str(_LAB_DIR) not in sys.path:
    sys.path.insert(0, str(_LAB_DIR))

from PySide6.QtWidgets import QApplication  # noqa: E402

from static_props import (  # noqa: E402
    DEFAULT_AIR_DENSITY_KG_M3,
    INCH_TO_METER,
    MODEL_VERSION,
    DuplicateConflictError,
    ExtrapolationError,
    MixedModelError,
    MixedUnitError,
    StaticPropError,
    analyze_static_prop,
    build_fictional_teaching_dataset,
    compute_shaft_power_w,
    compute_thrust_n,
    ensure_single_model,
    infer_diameter_m_from_name,
    load_uiuc_static_file,
    parse_density_kg_m3,
    parse_diameter_to_m,
    parse_uiuc_static_text,
    query_rpm,
    sample_static_curves,
)
from widgets.static_props import StaticPropsPage  # noqa: E402


class TestStaticPropsCore(unittest.TestCase):
    """V1.3 纯计算、解析、留一对照与反例拒绝测试（无 GUI 依赖）。"""

    def test_physics_formulas_exact(self) -> None:
        rpm, ct, cp, d, rho = 4800.0, 0.12, 0.05, 0.254, 1.225
        n = rpm / 60.0
        self.assertAlmostEqual(compute_thrust_n(rpm, ct, d, rho), ct * rho * n**2 * d**4, places=12)
        self.assertAlmostEqual(compute_shaft_power_w(rpm, cp, d, rho), cp * rho * n**3 * d**5, places=12)

    def test_fictional_case_and_loo_beats_square_law(self) -> None:
        ds = build_fictional_teaching_dataset()
        self.assertTrue(ds.is_fictional)
        self.assertEqual(ds.point_count, 12)
        self.assertEqual(len(ds.sha256), 64)
        self.assertEqual(ds.rpm_min, 2000.0)
        self.assertEqual(ds.rpm_max, 7500.0)

        analysis = analyze_static_prop(ds, ds.default_diameter_m or 0.2032, DEFAULT_AIR_DENSITY_KG_M3)
        self.assertEqual(analysis.version, MODEL_VERSION)
        self.assertEqual(analysis.cal_index, 6)
        self.assertEqual(analysis.loo.all_non_cal_count, 11)
        self.assertEqual(analysis.loo.loo_count, 9)  # 12 - 2 ends - 1 cal
        self.assertGreater(analysis.loo.low_end_fixed_ct_err_pct, 0.0)
        self.assertLess(analysis.loo.high_end_fixed_ct_err_pct, 0.0)
        assert analysis.loo.fixed_ct_mape_pct is not None
        assert analysis.loo.interp_ct_mape_pct is not None
        assert analysis.loo.interp_cp_mape_pct is not None
        self.assertLess(analysis.loo.interp_ct_mape_pct, analysis.loo.fixed_ct_mape_pct)
        self.assertLess(analysis.loo.interp_ct_mape_pct, 0.5)
        self.assertLess(analysis.loo.interp_cp_mape_pct, 0.5)

    def test_loo_exact_on_affine_and_non_uniform_rpm(self) -> None:
        # 对严格线性 CT(RPM), CP(RPM)，留一线性插值误差必须为 0%，固定 CT 误差严格匹配 CT_ref/CT - 1
        rpms = [2000, 2350, 2900, 3400, 4100, 4900, 5600, 6500]
        lines = ["RPM   CT   CP"]
        for r in rpms:
            ct = 0.08 + 5e-6 * r
            cp = 0.04 + 2e-6 * r
            lines.append(f"{r}  {ct:.8f}  {cp:.8f}")
        ds = parse_uiuc_static_text("\n".join(lines), model_name="AFFINE-SYNTH")
        res = analyze_static_prop(ds, 0.25, 1.225, cal_index=4)
        self.assertEqual(res.loo.loo_count, 5)  # 8 - 2 - 1
        self.assertIsNotNone(res.loo.interp_ct_mape_pct)
        self.assertIsNotNone(res.loo.interp_cp_mape_pct)
        assert res.loo.interp_ct_mape_pct is not None and res.loo.interp_cp_mape_pct is not None
        self.assertAlmostEqual(res.loo.interp_ct_mape_pct, 0.0, places=10)
        self.assertAlmostEqual(res.loo.interp_cp_mape_pct, 0.0, places=10)
        cal_ct = ds.rows[4].ct
        expected_err0 = 100.0 * (cal_ct / ds.rows[0].ct - 1.0)
        self.assertAlmostEqual(res.loo.low_end_fixed_ct_err_pct, expected_err0, places=10)

    def test_file_import_sha256_sort_and_exact_duplicate_collapse(self) -> None:
        raw_text = (
            "RPM       CT       CP\n"
            "4000   0.1100   0.0500\n"
            "3000   0.1050   0.0480\n"
            "3000   0.1050   0.0480\n"
            "5000   0.1140   0.0520\n"
        )
        raw_bytes = raw_text.encode("utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "demo_10x4.7_static_test.txt"
            p.write_bytes(raw_bytes)
            ds = load_uiuc_static_file(p)
        self.assertEqual(ds.sha256, hashlib.sha256(raw_bytes).hexdigest())
        self.assertFalse(ds.is_fictional)
        self.assertEqual(ds.point_count, 3)
        self.assertEqual(ds.duplicate_exact_count, 1)
        self.assertEqual([r.rpm for r in ds.rows], [3000.0, 4000.0, 5000.0])
        self.assertAlmostEqual(ds.default_diameter_m or 0.0, 10.0 * INCH_TO_METER, places=9)
        self.assertAlmostEqual(infer_diameter_m_from_name("apcsf_10x4.7_static.txt") or 0.0, 0.254, places=9)

    def test_reject_mixed_model(self) -> None:
        # 1. 双表头拼接
        two_tables = (
            "RPM CT CP\n3000 0.10 0.05\n4000 0.11 0.05\n"
            "RPM CT CP\n3000 0.12 0.06\n4000 0.13 0.06\n"
        )
        with self.assertRaises(MixedModelError):
            parse_uiuc_static_text(two_tables)

        # 2. 注释声明两个不同型号
        two_models = "# Model: PropA\n# Model: PropB\nRPM CT CP\n3000 0.10 0.05\n4000 0.11 0.05\n"
        with self.assertRaises(MixedModelError):
            parse_uiuc_static_text(two_models)

        # 3. 跨数据集隔离检查
        ds_a = parse_uiuc_static_text("RPM CT CP\n3000 0.10 0.05\n4000 0.11 0.05\n", model_name="PropA")
        ds_b = parse_uiuc_static_text("RPM CT CP\n3000 0.12 0.06\n4000 0.13 0.06\n", model_name="PropB")
        with self.assertRaises(MixedModelError):
            ensure_single_model([ds_a, ds_b])
        ensure_single_model([ds_a, ds_a])

    def test_reject_mixed_units(self) -> None:
        for bad_text in (
            "J CT CP eta\n0.1 0.10 0.05 0.5\n0.2 0.09 0.05 0.6\n",
            "rad/s CT CP\n300 0.10 0.05\n400 0.11 0.05\n",
            "# unit: rad/s\nRPM CT CP\n3000 0.10 0.05\n4000 0.11 0.05\n",
            "RPM CT CP\n3000rpm 0.10 0.05\n4000 0.11 0.05\n",
            "RPM CT CP\n3000 0.10N 0.05\n4000 0.11 0.05\n",
        ):
            with self.assertRaises(MixedUnitError, msg=bad_text):
                parse_uiuc_static_text(bad_text)

        with self.assertRaises(MixedUnitError):
            parse_diameter_to_m("10in", "m")
        with self.assertRaises(MixedUnitError):
            parse_diameter_to_m("10 in", "in")
        with self.assertRaises(MixedUnitError):
            parse_density_kg_m3("1.225kg/m3")
        self.assertAlmostEqual(parse_diameter_to_m("10", "in"), 0.254, places=9)
        self.assertAlmostEqual(parse_diameter_to_m("254", "mm"), 0.254, places=9)

    def test_reject_non_finite_invalid_and_duplicate_conflict(self) -> None:
        for bad_text in (
            "RPM CT CP\n3000 NaN 0.05\n4000 0.11 0.05\n",
            "RPM CT CP\n3000 0.10 inf\n4000 0.11 0.05\n",
            "RPM CT CP\n-3000 0.10 0.05\n4000 0.11 0.05\n",
            "RPM CT CP\n3000 0.0 0.05\n4000 0.11 0.05\n",
            "3000 0.10 0.05\n4000 0.11 0.05\n",  # 缺表头
            "RPM CT CP\n3000 0.10\n4000 0.11\n",  # 错列数
            "RPM CT CP\n3000 0.10 0.05\n",        # 点数不足
        ):
            with self.assertRaises(StaticPropError, msg=bad_text):
                parse_uiuc_static_text(bad_text)

        conflict = "RPM CT CP\n3000 0.1000 0.0500\n3000 0.1020 0.0500\n4000 0.1100 0.0520\n"
        with self.assertRaises(DuplicateConflictError):
            parse_uiuc_static_text(conflict)

    def test_query_interpolation_and_forbid_extrapolation(self) -> None:
        ds = build_fictional_teaching_dataset()
        d = ds.default_diameter_m or 0.2032

        # 端点与区间中点合法
        q_lo = query_rpm(ds, ds.rpm_min, d)
        self.assertAlmostEqual(q_lo.ct_interp, ds.rows[0].ct, places=12)
        q_hi = query_rpm(ds, ds.rpm_max, d)
        self.assertAlmostEqual(q_hi.cp_interp, ds.rows[-1].cp, places=12)
        q_mid = query_rpm(ds, 2250.0, d)
        self.assertAlmostEqual(q_mid.ct_interp, 0.5 * (ds.rows[0].ct + ds.rows[1].ct), places=12)

        # 越界与非有限转速严格拒绝外推
        for bad_rpm in (1999.9, 7500.1, 0.0, -100.0, math.nan, math.inf):
            with self.assertRaises(ExtrapolationError):
                query_rpm(ds, bad_rpm, d)

        # 曲线采样严格位于 [rpm_min, rpm_max]
        analysis = analyze_static_prop(ds, d)
        curves = sample_static_curves(analysis, num_points=50)
        self.assertEqual(curves["rpm"][0], ds.rpm_min)
        self.assertEqual(curves["rpm"][-1], ds.rpm_max)


class TestStaticPropsUI(unittest.TestCase):
    """V1.3 StaticPropsPage(QWidget) 无参构造、交互、校验拒绝与渲染自测。"""

    _app: QApplication | None = None

    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def _process(self, rounds: int = 3) -> None:
        assert self._app is not None
        for _ in range(rounds):
            self._app.processEvents()

    def test_zero_arg_page_interactions_and_rejections(self) -> None:
        page = StaticPropsPage()
        try:
            page.resize(1280, 720)
            page.show()
            self._process()

            # 1. 默认加载内置虚构算例
            self.assertTrue(page.current_dataset.is_fictional)
            self.assertIsNotNone(page.current_analysis)
            self.assertIn("虚构教学算例", page.lbl_dataset_badge.text())
            self.assertEqual(page.lbl_sha256.text(), page.current_dataset.sha256)
            self.assertEqual(page.table_loo.rowCount(), 9)
            self.assertFalse(page.lbl_error.isVisible())

            # 2. 区间内查询通过，越界查询被拒绝
            page.edit_query_rpm.setText("3250")
            q_ok = page.run_rpm_query()
            self._process()
            self.assertIsNotNone(q_ok)
            self.assertFalse(page.lbl_error.isVisible())

            page.edit_query_rpm.setText("9999")
            q_bad = page.run_rpm_query()
            self._process()
            self.assertIsNone(q_bad)
            self.assertTrue(page.lbl_error.isVisible())
            self.assertIn("外推", page.lbl_error.text())

            # 3. 离线导入有效文本文件
            sample_txt = (
                "RPM       CT       CP\n"
                "2500   0.1000   0.0450\n"
                "3500   0.1060   0.0470\n"
                "4500   0.1110   0.0490\n"
                "5500   0.1150   0.0505\n"
                "6500   0.1180   0.0518\n"
            )
            with tempfile.TemporaryDirectory() as tmp:
                f = Path(tmp) / "sample_9x4.5_static.txt"
                f.write_text(sample_txt, encoding="utf-8")
                ds = page.import_file(f)
                self._process()
            self.assertIsNotNone(ds)
            self.assertFalse(page.current_dataset.is_fictional)
            self.assertEqual(page.current_dataset.point_count, 5)
            self.assertEqual(page.table_loo.rowCount(), 2)  # 5 - 2 ends - 1 cal

            # 4. 拒绝混单位/冲突重复文本导入
            bad = page.import_text("RPM CT CP\n3000 0.10 0.05\n3000 0.12 0.05\n4000 0.11 0.05\n")
            self._process()
            self.assertIsNone(bad)
            self.assertTrue(page.lbl_error.isVisible())
            self.assertIn("DUPLICATE_CONFLICT", page.lbl_error.text())

            # 5. 无效直径清除过期分析，修正后恢复
            page.edit_diameter.setText("10in")
            self._process()
            self.assertIsNone(page.current_analysis)
            self.assertEqual(page.table_loo.rowCount(), 0)
            self.assertTrue(page.lbl_error.isVisible())

            page.edit_diameter.setText("0.2286")
            self._process()
            self.assertIsNotNone(page.current_analysis)
            self.assertFalse(page.lbl_error.isVisible())

            # 6. 切换标定点实时更新
            page.combo_cal_point.setCurrentIndex(1)
            self._process()
            assert page.current_analysis is not None
            self.assertEqual(page.current_analysis.cal_index, 1)

            # 7. 两档分辨率内存渲染检查（不落盘不改截图）
            for w, h in ((1280, 720), (1600, 900)):
                page.resize(w, h)
                self._process()
                self.assertFalse(page.grab().isNull())
        finally:
            page.close()
            self._process()


if __name__ == "__main__":
    unittest.main(verbosity=2)
