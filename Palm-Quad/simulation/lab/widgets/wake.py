"""V1.7 尾流教学页：规定涡环尾迹与简化线性入流响应（独立示例，非 CFD、非实测）。"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from widgets.solver_job import SolverJob

CORE_SCRIPT = Path(__file__).resolve().parents[1] / "wake_core.py"

DISCLAIMER = (
    "教学模型：规定涡环尾迹与简化线性入流响应（独立示例，不读取上游页面数据）；"
    "非 CFD、非实测，不用于气动定型或结构安全结论。时间步与空间离散变化均 <5% 才视为收敛，否则仅作探索展示。"
)
DEFAULT_HINT = "调整单桨径、孤立单桨推力、两桨间距比与空气密度，点击「运行计算」。"
CONVERGENCE_LIMIT = 0.05


def _finite_num(value, name: str, min_val: float | None = None) -> float:
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"返回结果含非有限值：{name}")
    if min_val is not None and num < min_val:
        raise ValueError(f"返回结果超出范围：{name}")
    return num


def _finite_seq(values, name: str) -> list[float]:
    if not isinstance(values, list) or not values:
        raise ValueError(f"返回结果缺少有效数组：{name}")
    out = [float(v) for v in values]
    if not all(math.isfinite(v) for v in out):
        raise ValueError(f"返回结果含非有限值：{name}")
    return out


class _SpacingDiagram(QWidget):
    """俯视双桨间距示意图，随桨径与间距比实时刷新。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.diameter = 0.254
        self.spacing = 1.2
        self.setMinimumHeight(112)
        self.setMaximumHeight(140)

    def set_geometry(self, diameter: float, spacing: float):
        self.diameter = diameter
        self.spacing = spacing
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect()
        painter.fillRect(rect, QColor("#101927"))
        painter.setPen(QPen(QColor("#24344d"), 1))
        painter.drawRect(rect.adjusted(0, 0, -1, -1))

        w = rect.width()
        h = rect.height()
        total_d = self.spacing + 1.0
        scale = min((w - 56.0) / max(total_d, 1e-6), (h - 46.0) / 1.0)
        r = max(10.0, 0.5 * scale)
        center_dist = self.spacing * 2.0 * r
        cy = h * 0.50
        cx1 = w * 0.5 - center_dist * 0.5
        cx2 = w * 0.5 + center_dist * 0.5

        disk_pen = QPen(QColor("#39d9ff"), 2)
        painter.setPen(disk_pen)
        painter.setBrush(QColor(57, 217, 255, 36))
        painter.drawEllipse(QPointF(cx1, cy), r, r)
        painter.drawEllipse(QPointF(cx2, cy), r, r)

        painter.setPen(QPen(QColor("#94a3b8"), 1, Qt.DashLine))
        painter.drawLine(QPointF(cx1, cy), QPointF(cx2, cy))
        painter.setPen(QPen(QColor("#ffb454"), 1.5))
        painter.drawEllipse(QPointF(cx1, cy), 2.5, 2.5)
        painter.drawEllipse(QPointF(cx2, cy), 2.5, 2.5)

        gap_x1 = cx1 + r
        gap_x2 = cx2 - r
        if gap_x2 > gap_x1 + 2.0:
            gap_y = cy + r + 10.0
            painter.setPen(QPen(QColor("#52e09b"), 1.5))
            painter.drawLine(QPointF(gap_x1, gap_y), QPointF(gap_x2, gap_y))

        painter.setPen(QColor("#e2e8f0"))
        painter.drawText(QRectF(cx1 - r, cy - 10, 2 * r, 20), Qt.AlignCenter, "桨 1")
        painter.drawText(QRectF(cx2 - r, cy - 10, 2 * r, 20), Qt.AlignCenter, "桨 2")

        center_m = self.spacing * self.diameter
        gap_m = max(0.0, (self.spacing - 1.0) * self.diameter)
        top_text = f"双桨俯视示意 · 桨径 D={self.diameter:g} m · 中心距 S={self.spacing:g}D ({center_m:.3f} m)"
        bottom_text = f"桨尖净距 = {gap_m:.3f} m（{self.spacing - 1.0:.2f}D）"
        painter.setPen(QColor("#cbd5e1"))
        painter.drawText(QRectF(8, 4, w - 16, 18), Qt.AlignCenter, top_text)
        painter.setPen(QColor("#52e09b"))
        painter.drawText(QRectF(8, h - 20, w - 16, 18), Qt.AlignCenter, bottom_text)


class WakePage(QWidget):
    def __init__(self, lab=None):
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

        self.diameter = QDoubleSpinBox()
        self.diameter.setRange(0.05, 1.0)
        self.diameter.setDecimals(3)
        self.diameter.setSingleStep(0.01)
        self.diameter.setValue(0.254)
        self.diameter.setSuffix(" m")

        self.thrust = QDoubleSpinBox()
        self.thrust.setRange(0.1, 20.0)
        self.thrust.setDecimals(2)
        self.thrust.setSingleStep(0.2)
        self.thrust.setValue(2.0)
        self.thrust.setSuffix(" N")

        self.spacing = QDoubleSpinBox()
        self.spacing.setRange(1.05, 4.0)
        self.spacing.setDecimals(2)
        self.spacing.setSingleStep(0.05)
        self.spacing.setValue(1.2)
        self.spacing.setSuffix(" D")

        self.rho = QDoubleSpinBox()
        self.rho.setRange(0.8, 1.5)
        self.rho.setDecimals(3)
        self.rho.setSingleStep(0.025)
        self.rho.setValue(1.225)
        self.rho.setSuffix(" kg/m³")

        for label, spin in [
            ("单桨径", self.diameter),
            ("孤立单桨推力", self.thrust),
            ("中心距/直径", self.spacing),
            ("空气密度", self.rho),
        ]:
            spin.valueChanged.connect(self._on_param_changed)
            bar.addWidget(QLabel(label))
            bar.addWidget(spin)

        self.run_btn = QPushButton("运行计算")
        self.run_btn.clicked.connect(self.run)
        bar.addWidget(self.run_btn)

        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.clicked.connect(lambda: self.clear("已取消"))
        bar.addWidget(self.cancel_btn)

        self.save_btn = QPushButton("保存算例 JSON")
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(lambda: self.save())
        bar.addWidget(self.save_btn)
        bar.addStretch(1)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)

        mid = QHBoxLayout()
        layout.addLayout(mid)

        self.diagram = _SpacingDiagram()
        mid.addWidget(self.diagram, 2)

        self.compare_table = QTableWidget(2, 4)
        self.compare_table.setHorizontalHeaderLabels(
            ["对比工况", "每桨推力 (N)", "相对独桨变化", "邻桨平均诱导速度 (m/s)"]
        )
        self.compare_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.compare_table.verticalHeader().setVisible(False)
        self.compare_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.compare_table.setSelectionMode(QTableWidget.NoSelection)
        self.compare_table.setFixedHeight(112)
        mid.addWidget(self.compare_table, 3)

        plots = QHBoxLayout()
        layout.addLayout(plots, 1)

        self.force_plot = pg.PlotWidget(background="#101927")
        self.force_plot.addLegend()
        self.force_plot.setTitle("每桨推力时程（双桨并列 vs 孤立单桨基线）")
        self.force_plot.setLabel("bottom", "时间", "s")
        self.force_plot.setLabel("left", "每桨推力", "N")
        self.force_plot.showGrid(x=True, y=True, alpha=0.18)
        plots.addWidget(self.force_plot, 1)

        self.velocity_plot = pg.PlotWidget(background="#101927")
        self.velocity_plot.addLegend()
        self.velocity_plot.setTitle("邻桨盘平均轴向诱导速度")
        self.velocity_plot.setLabel("bottom", "时间", "s")
        self.velocity_plot.setLabel("left", "轴向诱导速度", "m/s")
        self.velocity_plot.showGrid(x=True, y=True, alpha=0.18)
        plots.addWidget(self.velocity_plot, 1)

        self._sync_baseline()
        self.clear()

    def _on_param_changed(self):
        self._sync_baseline()
        self.clear()

    def _sync_baseline(self):
        d = float(self.diameter.value())
        t0 = float(self.thrust.value())
        s = float(self.spacing.value())
        self.diagram.set_geometry(d, s)
        self._set_row(0, ["孤立单桨基线", f"{t0:.4g}", "0.00%（基线）", "0（无邻桨）"])
        self._set_row(1, [f"双桨并列（S={s:g}D）", "—", "—", "—"])

    def _set_row(self, row: int, values: list[str]):
        for col, text in enumerate(values):
            item = QTableWidgetItem(text)
            item.setTextAlignment(Qt.AlignCenter)
            self.compare_table.setItem(row, col, item)

    def snapshot(self) -> dict:
        return {
            "diameter": float(self.diameter.value()),
            "thrust": float(self.thrust.value()),
            "spacing": float(self.spacing.value()),
            "rho": float(self.rho.value()),
        }

    def clear(self, msg: str = DEFAULT_HINT):
        self.job.stop()
        self.last = None
        self.save_btn.setEnabled(False)
        self.status.setText(msg)
        self.force_plot.clear()
        self.velocity_plot.clear()
        self._sync_baseline()

    def run(self):
        self.clear("正在异步计算规定涡环尾迹与时间步/空间离散收敛检查…")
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
        if not isinstance(out, dict):
            raise ValueError("返回结果格式无效")

        for key in ("diameter", "thrust", "spacing", "rho"):
            val = _finite_num(out.get(key), key)
            if not math.isclose(val, req[key], rel_tol=1e-6, abs_tol=1e-9):
                raise ValueError(f"返回参数与输入不一致：{key}")

        time_s = _finite_seq(out.get("time"), "time")
        force = _finite_seq(out.get("force"), "force")
        velocity = _finite_seq(out.get("velocity"), "velocity")
        if not (len(time_s) == len(force) == len(velocity)):
            raise ValueError("返回数组长度不一致")

        mean_f = _finite_num(out.get("mean"), "mean")
        dt_err = _finite_num(out.get("dt_error"), "dt_error", min_val=0.0)
        grid_err = _finite_num(out.get("grid_error"), "grid_error", min_val=0.0)
        seconds = _finite_num(out.get("seconds"), "seconds", min_val=0.0)
        peak_mb = _finite_num(out.get("peak_mb"), "peak_mb", min_val=0.0)

        t0 = req["thrust"]
        rel_delta = (mean_f - t0) / t0 if t0 > 0.0 else 0.0
        v_mean = sum(velocity) / len(velocity)
        v_end = velocity[-1]
        converged = dt_err < CONVERGENCE_LIMIT and grid_err < CONVERGENCE_LIMIT

        self.force_plot.clear()
        self.velocity_plot.clear()

        self.force_plot.plot(
            time_s,
            force,
            pen=pg.mkPen("#39d9ff", width=2),
            name="双桨每桨推力",
        )
        t_span = [time_s[0], time_s[-1]] if len(time_s) > 1 else [time_s[0], time_s[0] + 1e-6]
        self.force_plot.plot(
            t_span,
            [t0, t0],
            pen=pg.mkPen("#ffb454", width=1.5, style=Qt.DashLine),
            name="孤立单桨基线",
        )
        self.force_plot.plot(
            t_span,
            [mean_f, mean_f],
            pen=pg.mkPen("#52e09b", width=1.5, style=Qt.DotLine),
            name="双桨平均推力",
        )

        self.velocity_plot.plot(
            time_s,
            velocity,
            pen=pg.mkPen("#ff6b6b", width=2),
            name="邻桨盘诱导速度",
        )

        self._set_row(0, ["孤立单桨基线", f"{t0:.4g}", "0.00%（基线）", "0（无邻桨）"])
        self._set_row(
            1,
            [
                f"双桨并列（S={req['spacing']:g}D）",
                f"{mean_f:.4g}",
                f"{rel_delta:+.2%}",
                f"均 {v_mean:.4g} / 末 {v_end:.4g}",
            ],
        )

        state = "收敛检查通过（<5%）" if converged else "未收敛（≥5%），仅供探索"
        self.last = (req, out)
        self.save_btn.setEnabled(True)
        self.status.setText(
            f"{state} · 孤立单桨 {t0:.4g} N / 双桨每桨平均 {mean_f:.4g} N（{rel_delta:+.2%}） · "
            f"时间步变化 {dt_err:.6%} · 空间离散变化 {grid_err:.6%} · "
            f"尾迹长度翻倍 {out['long_mean']:.6f} N/桨 · 微小增益对截断敏感，不能据此选间距。"
            f"耗时 {seconds:.2f} s · 峰值内存 {peak_mb:.1f} MB · "
            "规定涡环尾迹/简化线性入流响应，非CFD非实测"
        )

    def build_case_record(self) -> dict:
        if not self.last:
            raise ValueError("暂无可保存的计算结果")
        req, out = self.last
        dt_err = float(out["dt_error"])
        grid_err = float(out["grid_error"])
        converged = dt_err < CONVERGENCE_LIMIT and grid_err < CONVERGENCE_LIMIT
        return {
            "version": "V1.7",
            "model": "规定涡环尾迹 + 简化线性入流响应（独立示例，非CFD、非实测）",
            "convergence_limit": CONVERGENCE_LIMIT,
            "converged": converged,
            "status": "converged" if converged else "exploratory",
            "units": {
                "diameter": "m",
                "thrust": "N",
                "spacing": "D",
                "rho": "kg/m^3",
                "time": "s",
                "force": "N",
                "velocity": "m/s",
                "mean": "N",
                "long_mean": "N",
                "dt_error": "relative",
                "grid_error": "relative",
                "seconds": "s",
                "peak_mb": "MB",
            },
            "input": req,
            "result": out,
        }

    def save(self, path: str | Path | None = None) -> Path | None:
        if not self.last:
            self.status.setText("暂无可保存的计算结果，请先运行计算。")
            return None
        req = self.last[0]
        if path is None:
            default_name = f"wake_D{req['diameter']:.3f}_T{req['thrust']:.2f}_S{req['spacing']:.2f}D.json"
            chosen, _ = QFileDialog.getSaveFileName(
                self,
                "保存尾流算例 JSON",
                default_name,
                "JSON 文件 (*.json)",
            )
            if not chosen:
                return None
            target = Path(chosen)
        else:
            target = Path(path)

        try:
            record = self.build_case_record()
            target.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
            self.status.setText(f"已保存算例：{target.name} · {self.status.text()}")
            return target
        except Exception as exc:
            self.status.setText(f"保存失败：{exc}")
            return None
