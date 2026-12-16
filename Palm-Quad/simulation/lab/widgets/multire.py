"""Palm Quad Lab V2.3「多雷诺数悬停（CCBlade + NeuralFoil）」PySide6 + PyQtGraph 中文教学页。"""

from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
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
QWidget#MultiRePage {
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
QLabel#NoteText {
    color: #94A3B8;
    font-size: 11px;
}
QSpinBox {
    background-color: #0B1220;
    color: #F1F5F9;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 4px 8px;
    font-family: Consolas, monospace;
}
QSpinBox:disabled {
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

MULTIRE_SCRIPT = Path(__file__).resolve().parents[1] / "multire.py"
DELTA_LIMIT = 0.02
RPM_MIN = 2000
RPM_MAX = 8000
RPM_DEFAULT = 4500


def _finite_float(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
        return float(val)
    return None


class MultiRePage(QWidget):
    """V2.3 按截面与雷诺数极曲线接入 CCBlade 悬停求解的教学页。"""

    def __init__(self, lab: Any = None) -> None:
        super().__init__()
        self.lab = lab
        self.job = SolverJob(self, self._on_job_failed)
        self.last: dict[str, Any] | None = None
        self._last_request: dict[str, Any] | None = None

        self.setObjectName("MultiRePage")
        self.setStyleSheet(_STYLE)
        pg.setConfigOptions(antialias=True, background="#0B1220", foreground="#CBD5E1")

        self._build_ui()
        self._sync_apc_info()
        self.clear()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # 顶栏：APC 型号摘要、转速选择、运行与取消
        ctrl_card = QFrame()
        ctrl_card.setObjectName("Card")
        ctrl_layout = QHBoxLayout(ctrl_card)
        ctrl_layout.setContentsMargins(10, 8, 10, 8)
        ctrl_layout.setSpacing(8)

        lbl_apc = QLabel("当前 APC 原厂表：")
        lbl_apc.setObjectName("SectionTitle")
        ctrl_layout.addWidget(lbl_apc)

        self.apc_info = QLabel("未加载 APC 型号")
        self.apc_info.setObjectName("MonoValue")
        ctrl_layout.addWidget(self.apc_info, 1)

        ctrl_layout.addWidget(QLabel("转速："))
        self.rpm_spin = QSpinBox()
        self.rpm_spin.setRange(RPM_MIN, RPM_MAX)
        self.rpm_spin.setSingleStep(100)
        self.rpm_spin.setValue(RPM_DEFAULT)
        self.rpm_spin.setSuffix(" RPM")
        self.rpm_spin.setToolTip(f"悬停转速（{RPM_MIN}~{RPM_MAX} RPM）")
        self.rpm_spin.valueChanged.connect(self._on_param_changed)
        ctrl_layout.addWidget(self.rpm_spin)

        self.run_btn = QPushButton("运行多 Re 悬停")
        self.run_btn.setObjectName("PrimaryBtn")
        self.run_btn.clicked.connect(self.run)
        ctrl_layout.addWidget(self.run_btn)

        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(lambda: self.clear("已取消计算，旧结果已清除。"))
        ctrl_layout.addWidget(self.cancel_btn)

        root.addWidget(ctrl_card)

        # 状态提示条
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(Qt.PlainText)
        root.addWidget(self.status_label)

        # 结果摘要卡片
        meta_card = QFrame()
        meta_card.setObjectName("Card")
        meta_grid = QGridLayout(meta_card)
        meta_grid.setContentsMargins(10, 6, 10, 6)
        meta_grid.setHorizontalSpacing(12)
        meta_grid.setVerticalSpacing(4)

        self.val_thrust = self._make_value_label()
        self.val_torque = self._make_value_label()
        self.val_power = self._make_value_label()
        self.val_seconds = self._make_value_label()
        self.val_delta = self._make_value_label()
        self.val_limited = self._make_value_label()
        self.val_missing = self._make_value_label()
        self.val_alpha = self._make_value_label()

        meta_grid.addWidget(QLabel("推力 T："), 0, 0)
        meta_grid.addWidget(self.val_thrust, 0, 1)
        meta_grid.addWidget(QLabel("扭矩 Q："), 0, 2)
        meta_grid.addWidget(self.val_torque, 0, 3)
        meta_grid.addWidget(QLabel("轴功率 P："), 0, 4)
        meta_grid.addWidget(self.val_power, 0, 5)
        meta_grid.addWidget(QLabel("计算耗时："), 0, 6)
        meta_grid.addWidget(self.val_seconds, 0, 7)

        meta_grid.addWidget(QLabel("网格差 Δ："), 1, 0)
        meta_grid.addWidget(self.val_delta, 1, 1)
        meta_grid.addWidget(QLabel("受限站数："), 1, 2)
        meta_grid.addWidget(self.val_limited, 1, 3)
        meta_grid.addWidget(QLabel("代理表缺失点数："), 1, 4)
        meta_grid.addWidget(self.val_missing, 1, 5)
        meta_grid.addWidget(QLabel("攻角范围 α："), 1, 6)
        meta_grid.addWidget(self.val_alpha, 1, 7)

        for col in (1, 3, 5, 7):
            meta_grid.setColumnStretch(col, 1)

        note = QLabel(
            "NeuralFoil 代理极曲线 + CCBlade。各站 Re 忽略诱导速度。"
            "局部置信指标低于 0.5、查表越界或网格差 ≥ 2% 时仅供探索。"
            "本页均为离线数值仿真，未实测验证。"
        )
        note.setObjectName("NoteText")
        note.setWordWrap(True)
        meta_grid.addWidget(note, 2, 0, 1, 8)

        root.addWidget(meta_card)

        # 两图：法向载荷分布 + 展向雷诺数分布
        plot_row = QHBoxLayout()
        plot_row.setSpacing(8)

        self.load_plot = pg.PlotWidget(title="单叶法向分布载荷")
        self.load_plot.showGrid(x=True, y=True, alpha=0.25)
        self.load_plot.setLabel("bottom", "半径 r", units="m")
        self.load_plot.setLabel("left", "法向载荷", units="N/m")
        self._curve_load = self.load_plot.plot(
            [],
            [],
            pen=pg.mkPen("#38BDF8", width=2.2),
            symbol="o",
            symbolSize=5,
            symbolBrush="#38BDF8",
            symbolPen=None,
        )

        self.re_plot = pg.PlotWidget(title="展向雷诺数 Re（忽略诱导速度）")
        self.re_plot.showGrid(x=True, y=True, alpha=0.25)
        self.re_plot.setLabel("bottom", "半径 r", units="m")
        self.re_plot.setLabel("left", "雷诺数 Re")
        self.re_plot.setXLink(self.load_plot)
        self._curve_re = self.re_plot.plot(
            [],
            [],
            pen=pg.mkPen("#34D399", width=2.2),
            symbol="s",
            symbolSize=5,
            symbolBrush="#34D399",
            symbolPen=None,
        )

        plot_row.addWidget(self.load_plot, 1)
        plot_row.addWidget(self.re_plot, 1)
        root.addLayout(plot_row, 1)

    @staticmethod
    def _make_value_label() -> QLabel:
        lbl = QLabel("—")
        lbl.setObjectName("MonoValue")
        lbl.setTextFormat(Qt.PlainText)
        lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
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

    def _sync_apc_info(self) -> None:
        model = self._current_apc()
        if not model:
            self.apc_info.setText("未加载 APC 型号（请先在 V2.1 APC 页选择）")
            return
        name = str(model.get("model", "APC"))
        diam_m = _finite_float(model.get("diameter"))
        blades = model.get("blades")
        stations = model.get("stations") or []
        parts = [name]
        if diam_m is not None:
            parts.append(f"D={diam_m:.4f} m")
        if isinstance(blades, int):
            parts.append(f"{blades} 叶")
        parts.append(f"{len(stations)} 站")
        self.apc_info.setText(" · ".join(parts))

    def _on_param_changed(self) -> None:
        self.clear("参数已更改，旧结果已失效，请重新点击「运行多 Re 悬停」。")

    def _on_job_failed(self, error: str) -> None:
        self.clear(f"多 Re 悬停计算失败：{error}", level="err")

    def clear(
        self,
        msg: str = "从 V2.1 APC 页选取原厂表并设定转速后点击「运行多 Re 悬停」（叶段离散近似，Re 忽略诱导速度，未实测）。",
        level: str = "info",
    ) -> None:
        """停止进行中的计算任务，并清除旧结果与两张图表。"""
        self.job.stop()
        self.last = None
        self._last_request = None
        self.run_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)

        for lbl in (
            self.val_thrust,
            self.val_torque,
            self.val_power,
            self.val_seconds,
            self.val_delta,
            self.val_limited,
            self.val_missing,
            self.val_alpha,
        ):
            lbl.setText("—")

        self._curve_load.setData([], [])
        self._curve_re.setData([], [])
        self._set_status(msg, level)

    def snapshot(self) -> dict[str, Any]:
        """构造发送给 multire.py 的输入 JSON 快照。"""
        model = self._current_apc()
        if not model:
            raise ValueError("当前未加载 APC 原厂表，请先在 V2.1 APC 页选择型号。")
        rpm = int(self.rpm_spin.value())
        if not (RPM_MIN <= rpm <= RPM_MAX):
            raise ValueError(f"转速须在 {RPM_MIN} 至 {RPM_MAX} RPM 之间。")
        return {
            "model": copy.deepcopy(model),
            "rpms": [rpm],
        }

    def run(self) -> None:
        """异步调用 simulation/lab/multire.py 执行多雷诺数悬停计算。"""
        self._sync_apc_info()
        try:
            payload = self.snapshot()
        except ValueError as exc:
            self.clear(str(exc), level="err")
            return

        self.clear("正在异步生成多 Re 极曲线并运行悬停计算，请稍候…", level="info")
        self.run_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self._last_request = payload

        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.job.run(
            sys.executable,
            [str(MULTIRE_SCRIPT)],
            data,
            lambda result: self._show_result(payload, result),
            timeout=300_000,
        )

    def _show_result(self, payload: dict[str, Any], result: dict[str, Any]) -> None:
        self.run_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)

        try:
            if self.snapshot() != payload:
                self.clear("输入参数或 APC 型号已改变，已丢弃过期计算结果。", level="warn")
                return
        except ValueError as exc:
            self.clear(str(exc), level="err")
            return

        if not isinstance(result, dict):
            self.clear("返回结果格式无效。", level="err")
            return

        cases = result.get("cases")
        if not isinstance(cases, list) or not cases or not isinstance(cases[0], dict):
            self.clear("返回结果缺少有效工况数据。", level="err")
            return

        case = cases[0]
        radius = np.asarray(case.get("radius") or [], dtype=float)
        normal = np.asarray(case.get("normal") or [], dtype=float)
        re_arr = np.asarray(case.get("re") or [], dtype=float)
        alpha_arr = np.asarray(case.get("alpha") or [], dtype=float)

        if radius.ndim != 1 or normal.shape != radius.shape or re_arr.shape != radius.shape:
            self.clear("返回展向数组长度不一致，无法绘图。", level="err")
            return

        self._curve_load.setData(radius, normal)
        self._curve_re.setData(radius, re_arr)

        t_val = _finite_float(case.get("T"))
        q_val = _finite_float(case.get("Q"))
        p_val = _finite_float(case.get("P"))
        delta_val = _finite_float(case.get("delta"))
        rpm_val = _finite_float(case.get("rpm"))
        seconds_val = _finite_float(result.get("seconds"))
        limited = int(case.get("limited", 0))
        missing = int(result.get("missing", 0))

        self.val_thrust.setText(f"{t_val:.4f} N" if t_val is not None else "—")
        self.val_torque.setText(f"{q_val:.5f} N·m" if q_val is not None else "—")
        self.val_power.setText(f"{p_val:.2f} W" if p_val is not None else "—")
        self.val_seconds.setText(f"{seconds_val:.2f} s" if seconds_val is not None else "—")
        self.val_delta.setText(f"{delta_val:.2%}" if delta_val is not None else "—")
        self.val_limited.setText(f"{limited} 站")
        self.val_missing.setText(f"{missing} 点")

        finite_alpha = alpha_arr[np.isfinite(alpha_arr)] if alpha_arr.size else np.asarray([], dtype=float)
        if finite_alpha.size:
            self.val_alpha.setText(f"{float(np.min(finite_alpha)):.2f}° ~ {float(np.max(finite_alpha)):.2f}°")
        else:
            self.val_alpha.setText("—")

        self.last = result
        self._last_request = payload

        model_name = str(payload["model"].get("model", "APC"))
        rpm_txt = f"{rpm_val:g}" if rpm_val is not None else str(payload["rpms"][0])
        exploratory = limited != 0 or delta_val is None or delta_val >= DELTA_LIMIT

        if exploratory:
            reasons: list[str] = []
            if limited != 0:
                reasons.append(f"受限站数={limited}")
            if delta_val is None or delta_val >= DELTA_LIMIT:
                delta_txt = f"{delta_val:.2%}" if delta_val is not None else "未知"
                reasons.append(f"网格差={delta_txt} ≥ 2%")
            self._set_status(
                f"仅供探索（{'、'.join(reasons)}）· {model_name} @ {rpm_txt} RPM · "
                f"叶段离散近似、Re 忽略诱导速度、未实测。",
                level="warn",
            )
        else:
            self._set_status(
                f"计算完成 · {model_name} @ {rpm_txt} RPM · 网格差 {delta_val:.2%} · "
                f"受限 0 站 · 叶段离散近似、Re 忽略诱导速度、未实测。",
                level="ok",
            )

    def showEvent(self, event: Any) -> None:
        self._sync_apc_info()
        if self._last_request is not None:
            try:
                if self.snapshot() != self._last_request:
                    self.clear("上游 APC 型号或参数已改变，旧结果已失效。", level="warn")
            except ValueError as exc:
                self.clear(str(exc), level="err")
        super().showEvent(event)
