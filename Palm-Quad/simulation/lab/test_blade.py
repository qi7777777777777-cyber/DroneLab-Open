"""Palm Quad Lab V1.4「三维桨叶」纯离线单元测试（校验、UIUC geom 导入、PySide6 交互与 QPainter 3D 投影）。"""

from __future__ import annotations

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

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QTableWidgetItem  # noqa: E402

from widgets.blade import (  # noqa: E402
    DEFAULT_BLADES,
    DEFAULT_DIAMETER_M,
    DEFAULT_STATIONS,
    BladePage,
    parse_uiuc_geom_text,
    validate_geometry,
)


class TestBladeCore(unittest.TestCase):
    """几何校验与 UIUC geom 文本解析纯函数测试。"""

    def test_validate_geometry_accepts_default_and_empty_airfoil(self) -> None:
        g1 = validate_geometry(DEFAULT_DIAMETER_M, DEFAULT_BLADES, DEFAULT_STATIONS, "教学默认", "NACA0012")
        self.assertAlmostEqual(g1["diameter"], 0.254, places=9)
        self.assertEqual(g1["blades"], 2)
        self.assertEqual(len(g1["stations"]), 5)
        self.assertEqual(g1["airfoil"], "NACA0012")
        g2 = validate_geometry(0.2, 3, [[0.1, 0.12, 25.0], [1.0, 0.05, 10.0]], "UIUC", "")
        self.assertEqual(g2["airfoil"], "")
        self.assertEqual(g2["stations"][-1][0], 1.0)

    def test_validate_geometry_rejects_invalid_cases(self) -> None:
        base = [[0.2, 0.1, 30.0], [0.6, 0.12, 18.0], [1.0, 0.06, 10.0]]
        bad_cases = [
            (0.0, 2, base, "s", "NACA0012"),
            (-0.2, 2, base, "s", "NACA0012"),
            (math.nan, 2, base, "s", "NACA0012"),
            (0.254, 0, base, "s", "NACA0012"),
            (0.254, True, base, "s", "NACA0012"),
            (0.254, 2, base, "s", "CLARK-Y"),
            (0.254, 2, [[0.2, 0.1, 20.0]], "s", "NACA0012"),
            (0.254, 2, [[0.05, 0.1, 30.0], [1.0, 0.06, 10.0]], "s", "NACA0012"),
            (0.254, 2, [[0.35, 0.1, 30.0], [1.0, 0.06, 10.0]], "s", "NACA0012"),
            (0.254, 2, [[0.2, 0.1, 30.0], [0.95, 0.06, 10.0]], "s", "NACA0012"),
            (0.254, 2, [[0.2, 0.1, 30.0], [0.2, 0.12, 20.0], [1.0, 0.06, 10.0]], "s", "NACA0012"),
            (0.254, 2, [[0.2, 0.1, 30.0], [0.7, 0.12, 20.0], [0.5, 0.1, 15.0], [1.0, 0.06, 10.0]], "s", "NACA0012"),
            (0.254, 2, [[0.2, 0.0, 30.0], [1.0, 0.06, 10.0]], "s", "NACA0012"),
            (0.254, 2, [[0.2, 0.1, 95.0], [1.0, 0.06, 10.0]], "s", "NACA0012"),
        ]
        for args in bad_cases:
            with self.assertRaises(ValueError, msg=str(args)):
                validate_geometry(*args)

    def test_parse_uiuc_geom_text(self) -> None:
        sample = (
            "# UIUC prop geom sample\n"
            "r/R       c/R       beta\n"
            "0.1500    0.1120    34.20\n"
            "0.5000    0.1450    21.50\n"
            "1.0000    0.0520    10.10\n"
        )
        rows = parse_uiuc_geom_text(sample)
        self.assertEqual(len(rows), 3)
        self.assertAlmostEqual(rows[0][0], 0.15)
        self.assertAlmostEqual(rows[-1][2], 10.1)
        for bad in ("r/R c/R beta\n0.2 0.1\n1.0 0.05 10\n", "r/R c/R beta\n0.2 0.1 20\n", "0.2 NaN 20\n1.0 0.05 10\n"):
            with self.assertRaises(ValueError):
                parse_uiuc_geom_text(bad)


class TestBladePageUI(unittest.TestCase):
    """BladePage() 无参构造、表格编辑、UIUC 导入、actions 插槽与 3D 渲染自测。"""

    _app: QApplication | None = None

    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def _process(self) -> None:
        assert self._app is not None
        for _ in range(3):
            self._app.processEvents()

    def test_page_defaults_actions_and_interactions(self) -> None:
        page = BladePage()
        try:
            page.resize(1120, 680)
            page.show()
            self._process()

            # 1. 默认两叶 D=0.254m、5站点、NACA0012 示意
            g = page.geometry_data()
            self.assertEqual(set(g.keys()), {"diameter", "blades", "stations", "source", "airfoil"})
            self.assertAlmostEqual(g["diameter"], 0.254, places=9)
            self.assertEqual(g["blades"], 2)
            self.assertEqual(len(g["stations"]), 5)
            self.assertEqual(g["airfoil"], "NACA0012")
            self.assertIsInstance(g["source"], str)
            self.assertFalse(page.lbl_error.isVisible())

            # 2. 页面最底部 self.actions 为 QHBoxLayout，可插入外部几何校核按钮
            self.assertIsInstance(page.actions, QHBoxLayout)
            root_lay = page.layout()
            self.assertIsNotNone(root_lay)
            self.assertIs(root_lay.itemAt(root_lay.count() - 1).layout(), page.actions)
            ext_btn = QPushButton("外部 OpenVSP 几何校核")
            page.actions.addWidget(ext_btn)
            self.assertEqual(page.actions.count(), 1)

            # 3. 调整直径、桨叶数与翼型模式
            page.spin_diameter.setValue(0.3048)
            page.spin_blades.setValue(3)
            page.combo_airfoil.setCurrentIndex(1)
            self._process()
            g2 = page.geometry_data()
            self.assertAlmostEqual(g2["diameter"], 0.3048, places=6)
            self.assertEqual(g2["blades"], 3)
            self.assertEqual(g2["airfoil"], "")
            self.assertIn("缺翼型", page.lbl_badge.text())
            self.assertFalse(page.grab().isNull())

            # 4. UIUC geom 文件导入（成功与拒绝）
            uiuc_txt = "r/R  c/R  beta\n0.15 0.11 35.0\n0.45 0.15 22.0\n0.75 0.12 15.0\n1.00 0.05 9.5\n"
            with tempfile.TemporaryDirectory() as tmp:
                f = Path(tmp) / "demo_geom.txt"
                f.write_text(uiuc_txt, encoding="utf-8")
                self.assertTrue(page.import_geom_file(f))
            self._process()
            g3 = page.geometry_data()
            self.assertEqual(len(g3["stations"]), 4)
            self.assertEqual(g3["airfoil"], "")
            self.assertIn("demo_geom.txt", g3["source"])

            self.assertFalse(page.import_geom_text("r/R c/R beta\n0.05 0.1 30\n1.0 0.05 10\n"))
            self.assertTrue(page.lbl_error.isVisible())

            # 5. 编辑表格制造无效状态 -> geometry_data() 必须 raise ValueError
            page.table.setItem(0, 0, QTableWidgetItem("0.05"))
            self._process()
            self.assertTrue(page.lbl_error.isVisible())
            with self.assertRaises(ValueError):
                page.geometry_data()

            page.table.setItem(0, 0, QTableWidgetItem("0.20"))
            page.table.setItem(page.table.rowCount() - 1, 0, QTableWidgetItem("0.92"))
            self._process()
            with self.assertRaises(ValueError):
                page.geometry_data()

            # 6. 恢复教学默认并测试 3D 画布构网深度排序与视角更新
            page.reset_default()
            self._process()
            polys = page.canvas._build_polygons(page.geometry_data())
            depths = [p[0] for p in polys]
            self.assertGreater(len(polys), 40)
            self.assertEqual(depths, sorted(depths))

            page.canvas._drag_pos = QPointF(100.0, 100.0)
            page.canvas._yaw_deg = 72.0
            page.canvas._pitch_deg = 40.0
            page.canvas.update()
            self._process()
            self.assertFalse(page.canvas.grab().isNull())
            page.canvas.reset_view()
            self.assertEqual(page.canvas._yaw_deg, 36.0)
        finally:
            page.close()
            self._process()


if __name__ == "__main__":
    unittest.main(verbosity=2)
