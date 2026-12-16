"""Palm Quad Lab V2.2「XFOIL 翼型极曲线」PySide6 + PyQtGraph 中文教学页。"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from widgets.solver_job import SolverJob

_STYLE = """
QWidget#FoilPage {
    background-color: #0F172A;
    color: #E2E8F0;
}
QFrame#Card {
    background-color: #111827;
    border: 1px solid #243247;
    border-radius: 6px;
}
QLabel {
    color: #CBD5E1;
}
QLabel#SectionTitle {
    color: #F8FAFC;
    font-weight: 700;
    font-size: 13px;
}
QLabel#MonoValue {
    color: #F1F5F9;
    font-family: Consolas, monospace;
}
QComboBox, QSpinBox {
    background-color: #0B1220;
    color: #F1F5F9;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 4px 8px;
    font-family: Consolas, monospace;
}
QComboBox:disabled, QSpinBox:disabled {
    background-color: #172033;
    color: #64748B;
    border-color: #1E293B;
}
QPushButton {
    background-color: #1E293B;
    color: #E2E8F0;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 5px 12px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #273549;
    border-color: #38BDF8;
}
QPushButton:disabled {
    background-color: #172033;
    color: #64748B;
    border-color: #1E293B;
}
QPushButton#PrimaryBtn {
    background-color: #0E7490;
    border-color: #22D3EE;
    color: #ECFEFF;
}
QPushButton#PrimaryBtn:hover {
    background-color: #0891B2;
}
"""

_BANNER_INFO = (
    "background-color:#0F2942; color:#BAE6FD; border:1px solid #0284C7; "
    "border-radius:4px; padding:5px 8px;"
)
_BANNER_OK = (
    "background-color:#064E3B; color:#6EE7B7; border:1px solid #10B981; "
    "border-radius:4px; padding:5px 8px; font-weight:600;"
)
_BANNER_WARN = (
    "background-color:#78350F; color:#FDE68A; border:1px solid #F59E0B; "
    "border-radius:4px; padding:5px 8px; font-weight:600;"
)
_BANNER_ERR = (
    "background-color:#7F1D1D; color:#FECACA; border:1px solid #EF4444; "
    "border-radius:4px; padding:5px 8px; font-weight:600;"
)

XFOIL_SCRIPT = Path(__file__).resolve().parents[1] / "xfoil_core.py"


class FoilPage(QWidget):
    """V2.2 XFOIL 隔离求解：翼型截面几何与 CL、CD、CL/CD 极曲线。"""

    def __init__(self, lab: Any = None) -> None:
        super().__init__()
        self.lab = lab
        self.job = SolverJob(self, self._on_job_failed)
        self.last: dict[str, Any] | None = None
        self._last_request: dict[str, Any] | None = None

        self.setObjectName("FoilPage")
        self.setStyleSheet(_STYLE)
        pg.setConfigOptions(antialias=True, background="#0B1220", foreground="#CBD5E1")

        self._build_ui()
        self._sync_apc_controls()
        self.clear()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # 顶栏：翼型来源、站位、攻角范围、雷诺数与运行/取消
        ctrl_card = QFrame()
        ctrl_card.setObjectName("Card")
        ctrl_layout = QVBoxLayout(ctrl_card)
        ctrl_layout.setContentsMargins(10, 8, 10, 8)
        ctrl_layout.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setSpacing(8)

        lbl_src = QLabel("翼型来源：")
        lbl_src.setObjectName("SectionTitle")
        row1.addWidget(lbl_src)

        self.source_combo = QComboBox()
        self.source_combo.addItem("NACA 0012 基准", "naca0012")
        self.source_combo.addItem("当前 APC 站位", "apc")
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        row1.addWidget(self.source_combo)

        row1.addWidget(QLabel("站位索引："))
        self.station_spin = QSpinBox()
        self.station_spin.setRange(0, 0)
        self.station_spin.setValue(0)
        self.station_spin.setEnabled(False)
        self.station_spin.setToolTip("APC 原厂截面站位索引（从 0 开始）")
        self.station_spin.valueChanged.connect(self._on_param_changed)
        row1.addWidget(self.station_spin)

        self.station_info = QLabel("NACA 0012 对称基准翼型")
        self.station_info.setObjectName("MonoValue")
        row1.addWidget(self.station_info, 1)

        ctrl_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(8)

        row2.addWidget(QLabel("攻角范围："))
        self.alpha_min_spin = QSpinBox()
        self.alpha_min_spin.setRange(-10, 20)
        self.alpha_min_spin.setValue(-4)
        self.alpha_min_spin.setSuffix(" °")
        self.alpha_min_spin.valueChanged.connect(self._on_param_changed)
        row2.addWidget(self.alpha_min_spin)

        row2.addWidget(QLabel("至"))
        self.alpha_max_spin = QSpinBox()
        self.alpha_max_spin.setRange(-10, 20)
        self.alpha_max_spin.setValue(8)
        self.alpha_max_spin.setSuffix(" °")
        self.alpha_max_spin.valueChanged.connect(self._on_param_changed)
        row2.addWidget(self.alpha_max_spin)

        row2.addWidget(QLabel("雷诺数 Re："))
        self.re_spin = QSpinBox()
        self.re_spin.setRange(20_000, 1_000_000)
        self.re_spin.setSingleStep(10_000)
        self.re_spin.setValue(200_000)
        self.re_spin.valueChanged.connect(self._on_param_changed)
        row2.addWidget(self.re_spin)

        row2.addStretch(1)

        self.run_btn = QPushButton("运行 XFOIL")
        self.run_btn.setObjectName("PrimaryBtn")
        self.run_btn.clicked.connect(self.run)
        row2.addWidget(self.run_btn)

        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(lambda: self.clear("已取消计算，旧结果已清除。"))
        row2.addWidget(self.cancel_btn)

        ctrl_layout.addLayout(row2)
        root.addWidget(ctrl_card)

        # 状态提示条
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(Qt.PlainText)
        root.addWidget(self.status_label)

        # 元信息摘要卡片：版本、耗时、收敛点数与缺解角度
        meta_card = QFrame()
        meta_card.setObjectName("Card")
        meta_grid = QGridLayout(meta_card)
        meta_grid.setContentsMargins(10, 6, 10, 6)
        meta_grid.setHorizontalSpacing(12)
        meta_grid.setVerticalSpacing(4)

        self.val_version = self._make_value_label()
        self.val_seconds = self._make_value_label()
        self.val_converged = self._make_value_label()
        self.val_missing = self._make_value_label(wrap=True)

        meta_grid.addWidget(QLabel("求解器版本："), 0, 0)
        meta_grid.addWidget(self.val_version, 0, 1)
        meta_grid.addWidget(QLabel("计算耗时："), 0, 2)
        meta_grid.addWidget(self.val_seconds, 0, 3)
        meta_grid.addWidget(QLabel("收敛点数："), 0, 4)
        meta_grid.addWidget(self.val_converged, 0, 5)
        meta_grid.addWidget(QLabel("未收敛缺解："), 1, 0)
        meta_grid.addWidget(self.val_missing, 1, 1, 1, 5)
        meta_grid.setColumnStretch(1, 2)
        meta_grid.setColumnStretch(3, 1)
        meta_grid.setColumnStretch(5, 1)

        root.addWidget(meta_card)

        # 2×2 绘图区：翼型截面、CL、CD、CL/CD
        plot_grid = QGridLayout()
        plot_grid.setSpacing(8)

        self.coords_plot = pg.PlotWidget(title="翼型截面几何 (x/c, y/c)")
        self.coords_plot.setAspectLocked(True)
        self.coords_plot.showGrid(x=True, y=True, alpha=0.25)
        self.coords_plot.setLabel("bottom", "弦向位置 x/c")
        self.coords_plot.setLabel("left", "厚度位置 y/c")
        self._curve_coords = self.coords_plot.plot([], [], pen=pg.mkPen("#38BDF8", width=2.2))

        self.cl_plot = pg.PlotWidget(title="升力系数 CL(α)（缺解断线）")
        self.cl_plot.showGrid(x=True, y=True, alpha=0.25)
        self.cl_plot.setLabel("bottom", "攻角 α", units="°")
        self.cl_plot.setLabel("left", "CL")
        self._curve_cl_line = self.cl_plot.plot(
            [], [], pen=pg.mkPen("#34D399", width=2.0), connect="finite"
        )
        self._curve_cl_pts = self.cl_plot.plot(
            [], [], pen=None, symbol="o", symbolSize=6, symbolBrush="#34D399", symbolPen=None
        )

        self.cd_plot = pg.PlotWidget(title="阻力系数 CD(α)（缺解断线）")
        self.cd_plot.showGrid(x=True, y=True, alpha=0.25)
        self.cd_plot.setLabel("bottom", "攻角 α", units="°")
        self.cd_plot.setLabel("left", "CD")
        self.cd_plot.setXLink(self.cl_plot)
        self._curve_cd_line = self.cd_plot.plot(
            [], [], pen=pg.mkPen("#F59E0B", width=2.0), connect="finite"
        )
        self._curve_cd_pts = self.cd_plot.plot(
            [], [], pen=None, symbol="s", symbolSize=6, symbolBrush="#F59E0B", symbolPen=None
        )

        self.ld_plot = pg.PlotWidget(title="升阻比 CL/CD(α)（缺解断线）")
        self.ld_plot.showGrid(x=True, y=True, alpha=0.25)
        self.ld_plot.setLabel("bottom", "攻角 α", units="°")
        self.ld_plot.setLabel("left", "CL / CD")
        self.ld_plot.setXLink(self.cl_plot)
        self._curve_ld_line = self.ld_plot.plot(
            [], [], pen=pg.mkPen("#F472B6", width=2.0), connect="finite"
        )
        self._curve_ld_pts = self.ld_plot.plot(
            [], [], pen=None, symbol="t", symbolSize=6, symbolBrush="#F472B6", symbolPen=None
        )

        plot_grid.addWidget(self.coords_plot, 0, 0)
        plot_grid.addWidget(self.cl_plot, 0, 1)
        plot_grid.addWidget(self.cd_plot, 1, 0)
        plot_grid.addWidget(self.ld_plot, 1, 1)
        plot_grid.setRowStretch(0, 1)
        plot_grid.setRowStretch(1, 1)
        plot_grid.setColumnStretch(0, 1)
        plot_grid.setColumnStretch(1, 1)

        root.addLayout(plot_grid, 1)

    @staticmethod
    def _make_value_label(wrap: bool = False) -> QLabel:
        lbl = QLabel("—")
        lbl.setObjectName("MonoValue")
        lbl.setTextFormat(Qt.PlainText)
        lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lbl.setWordWrap(wrap)
        return lbl

    def _set_status(self, text: str, level: str = "info") -> None:
        self.status_label.setText(text)
        style = {
            "ok": _BANNER_OK,
            "warn": _BANNER_WARN,
            "err": _BANNER_ERR,
        }.get(level, _BANNER_INFO)
        self.status_label.setStyleSheet(style)

    def _current_apc(self) -> dict[str, Any] | None:
        apc_page = getattr(self.lab, "apc", None)
        current = getattr(apc_page, "current", None)
        return current if isinstance(current, dict) else None

    def _is_apc_mode(self) -> bool:
        return self.source_combo.currentData() == "apc"

    def _sync_apc_controls(self) -> None:
        use_apc = self._is_apc_mode()
        self.station_spin.setEnabled(use_apc)
        if not use_apc:
            self.station_info.setText("NACA 0012 对称基准翼型")
            return

        model = self._current_apc()
        stations = (model.get("stations") or []) if model else []
        self.station_spin.blockSignals(True)
        if stations:
            max_idx = len(stations) - 1
            self.station_spin.setRange(0, max_idx)
            if self.station_spin.value() > max_idx:
                self.station_spin.setValue(max_idx)
        else:
            self.station_spin.setRange(0, 0)
            self.station_spin.setValue(0)
        self.station_spin.blockSignals(False)
        self._update_station_info()

    def _update_station_info(self) -> None:
        if not self._is_apc_mode():
            self.station_info.setText("NACA 0012 对称基准翼型")
            return
        model = self._current_apc()
        stations = (model.get("stations") or []) if model else []
        if not model or not stations:
            self.station_info.setText("未加载 APC 型号（请先在 APC 页选择）")
            return
        idx = self.station_spin.value()
        if 0 <= idx < len(stations):
            r_norm = float(stations[idx][0])
            thickness = model.get("thickness") or []
            tc_txt = f" · t/c={float(thickness[idx]):.4f}" if idx < len(thickness) else ""
            self.station_info.setText(
                f"{model.get('model', 'APC')} · 站位 {idx}/{len(stations) - 1} · r/R={r_norm:.4f}{tc_txt}"
            )
        else:
            self.station_info.setText(f"{model.get('model', 'APC')} · 站位越界")

    def _on_source_changed(self) -> None:
        self._sync_apc_controls()
        self.clear("参数已更改，请点击「运行 XFOIL」重新计算。")

    def _on_param_changed(self) -> None:
        self._update_station_info()
        self.clear("参数已更改，请点击「运行 XFOIL」重新计算。")

    def _on_job_failed(self, error: str) -> None:
        self.clear(f"XFOIL 计算失败：{error}", level="err")

    def clear(
        self,
        msg: str = "选择翼型、攻角范围与雷诺数后点击「运行 XFOIL」。缺解点将断线留空，不填零。",
        level: str = "info",
    ) -> None:
        """停止进行中的求解任务并清空旧结果与全部图表。"""
        self.job.stop()
        self.last = None
        self._last_request = None
        self.run_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)

        for lbl in (self.val_version, self.val_seconds, self.val_converged, self.val_missing):
            lbl.setText("—")

        self._curve_coords.setData([], [])
        for curve in (
            self._curve_cl_line,
            self._curve_cl_pts,
            self._curve_cd_line,
            self._curve_cd_pts,
            self._curve_ld_line,
            self._curve_ld_pts,
        ):
            curve.setData([], [])

        self._set_status(msg, level)

    def snapshot(self) -> dict[str, Any]:
        """构造发送给 xfoil_core.py 的当前参数快照。"""
        a_min = int(self.alpha_min_spin.value())
        a_max = int(self.alpha_max_spin.value())
        if a_min > a_max:
            raise ValueError("起始攻角不能大于终止攻角。")
        if a_min < -10 or a_max > 20:
            raise ValueError("攻角须在 -10° 至 20° 整数范围内。")

        re_val = int(self.re_spin.value())
        if not (20_000 <= re_val <= 1_000_000):
            raise ValueError("雷诺数 Re 须在 20,000 至 1,000,000 之间。")

        if self._is_apc_mode():
            model = self._current_apc()
            if not model:
                raise ValueError("当前未加载 APC 型号，请先在 V2.1 APC 页选择型号。")
            stations = model.get("stations") or []
            idx = int(self.station_spin.value())
            if not (0 <= idx < len(stations)):
                raise ValueError(f"站位索引 {idx} 超出范围（0 ~ {max(0, len(stations) - 1)}）。")
        else:
            model = None
            idx = 0

        return {
            "model": model,
            "i": idx,
            "re": re_val,
            "angles": list(range(a_min, a_max + 1)),
        }

    def run(self) -> None:
        """异步调用 xfoil_core.py 计算翼型极曲线。"""
        self._sync_apc_controls()
        try:
            payload = self.snapshot()
        except ValueError as exc:
            self.clear(str(exc), level="err")
            return

        self.clear("正在异步运行 XFOIL，请稍候…", level="info")
        self.run_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self._last_request = payload

        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.job.run(
            sys.executable,
            [str(XFOIL_SCRIPT)],
            data,
            lambda result: self._show_result(payload, result),
            timeout=90_000,
        )

    def _show_result(self, payload: dict[str, Any], result: dict[str, Any]) -> None:
        self.run_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)

        try:
            if self.snapshot() != payload:
                self.clear("输入参数已改变，已丢弃过期计算结果。", level="warn")
                return
        except ValueError as exc:
            self.clear(str(exc), level="err")
            return

        if not isinstance(result, dict):
            self.clear("返回结果格式无效。", level="err")
            return

        coords = result.get("coords") or []
        polar = result.get("polar") or []
        missing = result.get("missing") or []
        seconds = result.get("seconds")
        version = str(result.get("version") or "未知版本")

        # 绘制翼型截面
        if coords:
            arr = np.asarray(coords, dtype=float)
            if arr.ndim == 2 and arr.shape[1] >= 2:
                self._curve_coords.setData(arr[:, 0], arr[:, 1])

        # 按完整攻角序列构建含 NaN 的曲线，确保缺解点断线而不填零
        polar_map: dict[float, tuple[float, float]] = {}
        for row in polar:
            if len(row) < 3:
                continue
            a, cl, cd = float(row[0]), float(row[1]), float(row[2])
            if math.isfinite(a) and math.isfinite(cl) and math.isfinite(cd):
                polar_map[a] = (cl, cd)

        req_angles = [float(a) for a in payload["angles"]]
        all_angles = sorted(set(req_angles) | set(polar_map.keys()) | {float(a) for a in missing})

        xs_all = np.asarray(all_angles, dtype=float)
        cl_all = np.full(len(all_angles), np.nan, dtype=float)
        cd_all = np.full(len(all_angles), np.nan, dtype=float)
        ld_all = np.full(len(all_angles), np.nan, dtype=float)

        xs_ok: list[float] = []
        cl_ok: list[float] = []
        cd_ok: list[float] = []
        xs_ld: list[float] = []
        ld_ok: list[float] = []

        for idx, a in enumerate(all_angles):
            item = polar_map.get(a)
            if item is None:
                continue
            cl_v, cd_v = item
            cl_all[idx] = cl_v
            cd_all[idx] = cd_v
            xs_ok.append(a)
            cl_ok.append(cl_v)
            cd_ok.append(cd_v)
            if cd_v > 0.0:
                ld_v = cl_v / cd_v
                if math.isfinite(ld_v):
                    ld_all[idx] = ld_v
                    xs_ld.append(a)
                    ld_ok.append(ld_v)

        self._curve_cl_line.setData(xs_all, cl_all, connect="finite")
        self._curve_cl_pts.setData(xs_ok, cl_ok)
        self._curve_cd_line.setData(xs_all, cd_all, connect="finite")
        self._curve_cd_pts.setData(xs_ok, cd_ok)
        self._curve_ld_line.setData(xs_all, ld_all, connect="finite")
        self._curve_ld_pts.setData(xs_ld, ld_ok)

        self.last = result
        self._last_request = payload

        self.val_version.setText(version)
        self.val_seconds.setText(
            f"{float(seconds):.2f} s" if isinstance(seconds, (int, float)) and math.isfinite(seconds) else "—"
        )
        total_n = len(payload["angles"])
        conv_n = len(xs_ok)
        self.val_converged.setText(f"{conv_n} / {total_n}")

        if missing:
            miss_txt = ", ".join(f"{a:g}°" for a in missing)
            self.val_missing.setText(f"共 {len(missing)} 点未收敛：{miss_txt}（已断线留空）")
        else:
            self.val_missing.setText("无缺解（全部攻角收敛）")

        foil_name = (
            f"{payload['model'].get('model', 'APC')} 站位 {payload['i']}"
            if payload["model"] is not None
            else "NACA 0012 基准"
        )
        if conv_n == 0:
            self._set_status(
                f"{foil_name} · Re={payload['re']:,} · 0/{total_n} 点收敛，未生成极曲线。",
                level="warn",
            )
        elif missing:
            self._set_status(
                f"计算完成（存在缺解）· {foil_name} · Re={payload['re']:,} · 收敛 {conv_n}/{total_n} 点。",
                level="warn",
            )
        else:
            self._set_status(
                f"计算完成 · {foil_name} · Re={payload['re']:,} · 全部 {conv_n} 点收敛。",
                level="ok",
            )

    def showEvent(self, event: Any) -> None:
        self._sync_apc_controls()
        if self._last_request is not None:
            try:
                if self.snapshot() != self._last_request:
                    self.clear("上游 APC 型号或参数已改变，已清除旧结果。", level="warn")
            except ValueError as exc:
                self.clear(str(exc), level="err")
        super().showEvent(event)
