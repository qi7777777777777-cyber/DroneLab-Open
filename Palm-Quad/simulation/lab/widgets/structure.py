"""V1.6 结构静力教学页：标准悬臂矩形梁基准与旋翼变截面等效矩形梁。"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from widgets.solver_job import SolverJob

CORE_SCRIPT = Path(__file__).resolve().parents[1] / "structure_core.py"

DISCLAIMER = (
    "教学近似：仅线弹性静力小变形；根部集中应力与支座奇异点未解析；"
    "不含疲劳、复合材料各向异性及安全系数，不输出安全结论。"
)
STD_INFO = "标准基准：长 0.2 m × 宽 0.02 m × 厚 0.004 m 悬臂矩形梁，尖端集中力 1 N（用于解析解与加密收敛核对）。"
ROTOR_INFO = "旋翼载荷：读取「V1.5 气动力」当前选中工况分布载荷与含翼型几何，按厚弦比等效为变截面矩形梁。"


def _finite_seq(values, name: str) -> list[float]:
    if not isinstance(values, list) or not values:
        raise ValueError(f"返回结果缺少有效数组：{name}")
    out = [float(v) for v in values]
    if not all(math.isfinite(v) for v in out):
        raise ValueError(f"返回结果含非有限值：{name}")
    return out


class StructurePage(QWidget):
    def __init__(self, lab):
        super().__init__()
        self.lab = lab
        self.job = SolverJob(self, self.clear)
        self.last = None

        layout = QVBoxLayout(self)
        note = QLabel(DISCLAIMER)
        note.setWordWrap(True)
        layout.addWidget(note)

        bar = QHBoxLayout()
        layout.addLayout(bar)

        self.mode = QComboBox()
        self.mode.addItems(["标准悬臂矩形梁（默认）", "旋翼变截面等效矩形梁"])
        self.mode.currentIndexChanged.connect(self._on_mode_changed)
        bar.addWidget(self.mode)

        self.modulus = QDoubleSpinBox()
        self.modulus.setRange(0.1, 1000.0)
        self.modulus.setDecimals(2)
        self.modulus.setSingleStep(5.0)
        self.modulus.setValue(70.0)
        self.modulus.setSuffix(" GPa")
        self.modulus.valueChanged.connect(lambda: self.clear())

        self.density = QDoubleSpinBox()
        self.density.setRange(50.0, 25000.0)
        self.density.setDecimals(1)
        self.density.setSingleStep(100.0)
        self.density.setValue(2700.0)
        self.density.setSuffix(" kg/m³")
        self.density.valueChanged.connect(lambda: self.clear())

        self.ratio = QDoubleSpinBox()
        self.ratio.setRange(0.02, 0.50)
        self.ratio.setDecimals(3)
        self.ratio.setSingleStep(0.01)
        self.ratio.setValue(0.12)
        self.ratio.valueChanged.connect(lambda: self.clear())

        for text, widget in [("E", self.modulus), ("密度", self.density), ("厚弦比", self.ratio)]:
            bar.addWidget(QLabel(text))
            bar.addWidget(widget)

        self.run_btn = QPushButton("运行计算")
        self.run_btn.clicked.connect(self.run)
        bar.addWidget(self.run_btn)

        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.clicked.connect(lambda: self.clear("已取消"))
        bar.addWidget(self.cancel_btn)
        bar.addStretch(1)

        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.PlainText)
        layout.addWidget(self.info)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)

        plots = QHBoxLayout()
        layout.addLayout(plots, 1)

        self.deflection_plot = pg.PlotWidget(background="#101927")
        self.deflection_plot.addLegend()
        self.deflection_plot.setTitle("挠度分布 w(r)")
        self.deflection_plot.setLabel("bottom", "位置", "m")
        self.deflection_plot.setLabel("left", "挠度", "m")
        self.deflection_plot.showGrid(x=True, y=True, alpha=0.18)
        plots.addWidget(self.deflection_plot, 1)

        self.stress_plot = pg.PlotWidget(background="#101927")
        self.stress_plot.addLegend()
        self.stress_plot.setTitle("名义应力分布（根部集中应力未解析）")
        self.stress_plot.setLabel("bottom", "位置", "m")
        self.stress_plot.setLabel("left", "名义应力", "MPa")
        self.stress_plot.showGrid(x=True, y=True, alpha=0.18)
        plots.addWidget(self.stress_plot, 1)

        self._on_mode_changed()

    def _is_rotor_mode(self) -> bool:
        return self.mode.currentIndex() == 1

    def _on_mode_changed(self):
        rotor = self._is_rotor_mode()
        self.ratio.setEnabled(rotor)
        self.info.setText(ROTOR_INFO if rotor else STD_INFO)
        self.clear()

    def clear(self, msg: str = "选择模式并设置材料参数，点击「运行计算」。"):
        self.job.stop()
        self.last = None
        self.status.setText(msg)
        self.deflection_plot.clear()
        self.stress_plot.clear()

    def snapshot(self) -> dict:
        payload = {
            "E": float(self.modulus.value()),
            "density": float(self.density.value()),
            "ratio": float(self.ratio.value()),
            "geom": None,
            "case": None,
        }
        if self._is_rotor_mode():
            aero = getattr(self.lab, "aero", None)
            if aero is None or not aero.last:
                raise ValueError("请先在「V1.5 气动力」完成计算并选中工况行")
            x, out = aero.last
            if aero.snapshot() != x:
                raise ValueError("上游气动输入已改变，请先在气动力页重算")
            geom = x.get("geom") or {}
            if not str(geom.get("airfoil", "")).strip():
                raise ValueError("当前桨叶缺少翼型，仅作示意，不送结构分析")
            row = aero.table.currentRow()
            cases = out.get("cases") or []
            if row < 0 or row >= len(cases):
                raise ValueError("请在「V1.5 气动力」表格中选中有效工况行")
            payload["geom"] = geom
            payload["case"] = cases[row]
        return payload

    def run(self):
        self.clear("正在异步计算结构响应与网格加密对比…")
        try:
            req = self.snapshot()
            raw = json.dumps(req, ensure_ascii=False).encode("utf-8")
            self.job.run(
                sys.executable,
                [CORE_SCRIPT],
                raw,
                lambda result: self.show_result(req, result),
                60000,
            )
        except Exception as exc:
            self.clear(str(exc))

    def show_result(self, req: dict, out: dict):
        if self.snapshot() != req:
            return self.clear("输入已更改，请重算")

        r = _finite_seq(out.get("r"), "r")
        w = _finite_seq(out.get("w"), "w")
        bend = _finite_seq(out.get("bend"), "bend")
        axial = _finite_seq(out.get("axial"), "axial")
        if not (len(r) == len(w) == len(bend) == len(axial)):
            raise ValueError("返回数组长度不一致")

        delta = float(out["delta"])
        seconds = float(out["seconds"])
        if not (math.isfinite(delta) and math.isfinite(seconds)):
            raise ValueError("加密变化或耗时非有限值")

        exact = out.get("exact")
        if exact is not None:
            exact = float(exact)
            if not math.isfinite(exact):
                raise ValueError("解析尖端挠度非有限值")

        self.deflection_plot.clear()
        self.stress_plot.clear()

        self.deflection_plot.plot(r, w, pen=pg.mkPen("#39d9ff", width=2), name="数值挠度 w")
        if exact is not None:
            self.deflection_plot.plot(
                [r[-1]],
                [exact],
                pen=None,
                symbol="o",
                symbolBrush="#ffb454",
                symbolPen=pg.mkPen("#ffb454"),
                symbolSize=8,
                name="解析尖端挠度",
            )

        self.stress_plot.plot(r, bend, pen=pg.mkPen("#ff6b6b", width=2), name="名义弯曲应力")
        self.stress_plot.plot(r, axial, pen=pg.mkPen("#52e09b", width=2), name="离心拉应力")

        max_w_mm = max(abs(v) for v in w) * 1e3
        max_bend = max(abs(v) for v in bend)
        max_axial = max(abs(v) for v in axial)

        parts = [f"最大挠度 {max_w_mm:.4g} mm"]
        if exact is not None:
            tip_mm = w[-1] * 1e3
            exact_mm = exact * 1e3
            if abs(exact) > 0.0:
                rel_err = abs(w[-1] - exact) / abs(exact)
                tag = "基准误差 <2%" if rel_err < 0.02 else "基准误差 ≥2%"
                parts.append(f"尖端 {tip_mm:.4g} mm / 解析 {exact_mm:.4g} mm（误差 {rel_err:.2%}，{tag}）")
            else:
                parts.append(f"尖端 {tip_mm:.4g} mm / 解析 {exact_mm:.4g} mm")
        else:
            rpm = req["case"].get("rpm", "—")
            airfoil = req["geom"].get("airfoil", "—")
            parts.append(f"旋翼 {rpm:g} RPM · 翼型 {airfoil} · 厚弦比 {req['ratio']:g}" if isinstance(rpm, (int, float)) else f"旋翼工况 · 翼型 {airfoil}")

        parts.extend([
            f"加密变化 {delta:.2%}",
            f"最大名义弯曲 {max_bend:.4g} MPa",
            f"最大离心拉应力 {max_axial:.4g} MPa",
            f"耗时 {seconds:.2f} s",
            "仅线弹性静力近似，根部集中应力未解析，无疲劳/复材与安全结论",
        ])

        self.last = (req, out)
        self.status.setText(" · ".join(parts))

    def showEvent(self, event):
        if self.last:
            try:
                if self.snapshot() != self.last[0]:
                    self.clear("上游输入已改变，请重算")
            except ValueError as exc:
                self.clear(str(exc))
        super().showEvent(event)
