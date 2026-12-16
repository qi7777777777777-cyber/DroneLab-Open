"""
基于 PyQtGraph 的实时多通道曲线面板。

包含两个 X 轴联动的实时图表：
1. 姿态响应图：实际角度 θ (°)、目标角度 θ_ref (°)、可选含噪测量 θ_meas (°) + 右轴角速度 ω (°/s)
2. 控制输出图：实际控制力矩 τ (mN·m)、P/I/D 各分量、外部扰动力矩 τ_dist 与 ±τ_max 饱和线

支持：实时滚动、图例复选框开关、暂停自由缩放/拖拽、时间窗口切换与恢复自动跟随。
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class RealtimePlotWidget(QWidget):
    """实时滚动与交互缩放的多通道控制曲线组件。"""

    windowDurationChanged = Signal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        pg.setConfigOptions(antialias=True, background="#111827", foreground="#CBD5E1")

        self._window_s: float = 10.0
        self._auto_follow: bool = True
        self._updating_range: bool = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        # --- 顶部工具栏：图例开关 + 时间窗 + 自动跟随 ---
        bar = QHBoxLayout()
        bar.setContentsMargins(4, 2, 4, 2)
        bar.setSpacing(8)

        self._checks: dict[str, QCheckBox] = {}
        toggle_specs = [
            ("theta", "实际角 θ", "#22D3EE", True),
            ("setpoint", "目标角", "#F59E0B", True),
            ("meas", "含噪测量", "#94A3B8", False),
            ("omega", "角速度 ω", "#A78BFA", True),
            ("torque", "控制 τ", "#38BDF8", True),
            ("p", "P", "#FBBF24", True),
            ("i", "I", "#FB7185", True),
            ("d", "D", "#34D399", True),
            ("dist", "外扰", "#E879F9", True),
        ]
        for key, label, hex_col, default_on in toggle_specs:
            cb = QCheckBox(label)
            cb.setChecked(default_on)
            cb.setStyleSheet(f"QCheckBox {{ color: {hex_col}; font-size: 11px; font-weight: 600; }}")
            cb.toggled.connect(self._apply_visibility)
            bar.addWidget(cb)
            self._checks[key] = cb

        bar.addStretch(1)

        win_lbl = QLabel("时间窗:")
        win_lbl.setObjectName("MutedHint")
        bar.addWidget(win_lbl)

        self.window_combo = QComboBox()
        self.window_combo.setFixedWidth(74)
        for text, sec in (("5 s", 5.0), ("10 s", 10.0), ("20 s", 20.0), ("30 s", 30.0), ("全部", 0.0)):
            self.window_combo.addItem(text, sec)
        self.window_combo.setCurrentIndex(1)  # 默认 10 s
        self.window_combo.currentIndexChanged.connect(self._on_window_changed)
        bar.addWidget(self.window_combo)

        self.follow_btn = QPushButton("自动跟随")
        self.follow_btn.setObjectName("FollowButton")
        self.follow_btn.setCheckable(True)
        self.follow_btn.setChecked(True)
        self.follow_btn.setFixedHeight(24)
        self.follow_btn.setToolTip("关闭后可用鼠标滚轮与拖拽自由放大查看任意历史时段")
        self.follow_btn.toggled.connect(self._on_follow_toggled)
        bar.addWidget(self.follow_btn)

        root.addLayout(bar)

        # --- Plot 1: 角度（左轴）+ 角速度（右轴） ---
        self.angle_plot = pg.PlotWidget()
        self.angle_plot.setMinimumHeight(130)
        self.angle_plot.showGrid(x=True, y=True, alpha=0.22)
        self.angle_plot.setLabel("left", "角度", units="°", color="#22D3EE")
        self.angle_plot.getAxis("bottom").setStyle(showValues=False)
        self.angle_plot.setMenuEnabled(False)

        self.curve_meas = self.angle_plot.plot(
            pen=pg.mkPen("#64748B", width=1.0), name="含噪测量"
        )
        self.curve_setpoint = self.angle_plot.plot(
            pen=pg.mkPen("#F59E0B", width=1.8, style=Qt.DashLine), name="目标角"
        )
        self.curve_theta = self.angle_plot.plot(
            pen=pg.mkPen("#22D3EE", width=2.2), name="实际角"
        )
        playhead_pen = pg.mkPen("#C084FC", width=1.8, style=Qt.DashLine)
        self.playhead_angle = pg.InfiniteLine(pos=0.0, angle=90, pen=playhead_pen)
        self.playhead_angle.setVisible(False)
        self.angle_plot.addItem(self.playhead_angle)

        # 右轴 ViewBox 用于显示角速度 ω (°/s)
        self._omega_vb = pg.ViewBox()
        self.angle_plot.showAxis("right")
        self.angle_plot.scene().addItem(self._omega_vb)
        self.angle_plot.getAxis("right").linkToView(self._omega_vb)
        self._omega_vb.setXLink(self.angle_plot)
        self.angle_plot.getAxis("left").setWidth(56)
        self.angle_plot.getAxis("right").setWidth(58)
        self.angle_plot.getAxis("right").setLabel("角速度 ω", units="°/s", color="#A78BFA")
        self.angle_plot.getAxis("right").setPen(pg.mkPen("#6D28D9"))
        self.angle_plot.getAxis("right").setTextPen(pg.mkPen("#C4B5FD"))

        self.curve_omega = pg.PlotCurveItem(
            pen=pg.mkPen("#A78BFA", width=1.4, style=Qt.DashDotLine)
        )
        self._omega_vb.addItem(self.curve_omega)
        self.angle_plot.getViewBox().sigResized.connect(self._sync_omega_view)

        root.addWidget(self.angle_plot, stretch=1)

        # --- Plot 2: 控制力矩 + P / I / D 分量 + 外部扰动 ---
        self.torque_plot = pg.PlotWidget()
        self.torque_plot.setMinimumHeight(130)
        self.torque_plot.showGrid(x=True, y=True, alpha=0.22)
        self.torque_plot.setLabel("left", "力矩", units="mN·m", color="#38BDF8")
        self.torque_plot.getAxis("left").setWidth(56)
        self.torque_plot.showAxis("right")
        self.torque_plot.getAxis("right").setWidth(58)
        self.torque_plot.getAxis("right").setStyle(showValues=False, tickLength=0)
        self.torque_plot.getAxis("right").setPen(pg.mkPen("#1E293B"))
        self.torque_plot.setLabel("bottom", "仿真时间", units="s", color="#94A3B8")
        self.torque_plot.setXLink(self.angle_plot)
        self.torque_plot.setMenuEnabled(False)

        sat_pen = pg.mkPen("#EF4444", width=1.1, style=Qt.DotLine)
        self.sat_line_pos = pg.InfiniteLine(pos=8.0, angle=0, pen=sat_pen)
        self.sat_line_neg = pg.InfiniteLine(pos=-8.0, angle=0, pen=sat_pen)
        self.torque_plot.addItem(self.sat_line_pos)
        self.torque_plot.addItem(self.sat_line_neg)

        self.curve_p = self.torque_plot.plot(pen=pg.mkPen("#FBBF24", width=1.3), name="P")
        self.curve_i = self.torque_plot.plot(pen=pg.mkPen("#FB7185", width=1.6), name="I")
        self.curve_d = self.torque_plot.plot(pen=pg.mkPen("#34D399", width=1.3), name="D")
        self.curve_dist = self.torque_plot.plot(
            pen=pg.mkPen("#E879F9", width=1.6, style=Qt.DashLine), name="外扰"
        )
        self.curve_torque = self.torque_plot.plot(
            pen=pg.mkPen("#38BDF8", width=2.2), name="控制力矩"
        )
        self.playhead_torque = pg.InfiniteLine(pos=0.0, angle=90, pen=playhead_pen)
        self.playhead_torque.setVisible(False)
        self.torque_plot.addItem(self.playhead_torque)

        # 用户手动拖拽/缩放图表时自动解除跟随，便于暂停查看细节
        self.angle_plot.getViewBox().sigRangeChangedManually.connect(self._on_manual_zoom)
        self.torque_plot.getViewBox().sigRangeChangedManually.connect(self._on_manual_zoom)

        root.addWidget(self.torque_plot, stretch=1)
        self._apply_visibility()

    def _sync_omega_view(self) -> None:
        self._omega_vb.setGeometry(self.angle_plot.getViewBox().sceneBoundingRect())
        self._omega_vb.linkedViewChanged(self.angle_plot.getViewBox(), self._omega_vb.XAxis)

    def _on_window_changed(self) -> None:
        sec = float(self.window_combo.currentData())
        self._window_s = sec
        self.windowDurationChanged.emit(sec)

    def _on_follow_toggled(self, checked: bool) -> None:
        self._auto_follow = checked
        if checked:
            self.angle_plot.enableAutoRange(axis="y", enable=True)
            self.torque_plot.enableAutoRange(axis="y", enable=True)
            self._omega_vb.enableAutoRange(axis="y", enable=True)

    def _on_manual_zoom(self, *_args) -> None:
        if not self._updating_range and self._auto_follow:
            self._auto_follow = False
            self.follow_btn.blockSignals(True)
            self.follow_btn.setChecked(False)
            self.follow_btn.blockSignals(False)

    def _apply_visibility(self) -> None:
        self.curve_theta.setVisible(self._checks["theta"].isChecked())
        self.curve_setpoint.setVisible(self._checks["setpoint"].isChecked())
        self.curve_meas.setVisible(self._checks["meas"].isChecked())
        omega_on = self._checks["omega"].isChecked()
        self.curve_omega.setVisible(omega_on)
        self.angle_plot.showAxis("right", show=omega_on)

        self.curve_torque.setVisible(self._checks["torque"].isChecked())
        self.curve_p.setVisible(self._checks["p"].isChecked())
        self.curve_i.setVisible(self._checks["i"].isChecked())
        self.curve_d.setVisible(self._checks["d"].isChecked())
        self.curve_dist.setVisible(self._checks["dist"].isChecked())

    def set_torque_limit_mnm(self, limit_mnm: float) -> None:
        self.sat_line_pos.setValue(limit_mnm)
        self.sat_line_neg.setValue(-limit_mnm)

    def set_curve_checked(self, key: str, checked: bool) -> None:
        if key in self._checks:
            self._checks[key].setChecked(checked)

    def set_replay_cursor(self, rel_t_s: float | None) -> None:
        """显示或隐藏回放时间游标线。"""
        if rel_t_s is None:
            self.playhead_angle.setVisible(False)
            self.playhead_torque.setVisible(False)
            self.torque_plot.setLabel("bottom", "仿真时间", units="s", color="#94A3B8")
            return
        self.playhead_angle.setValue(float(rel_t_s))
        self.playhead_torque.setValue(float(rel_t_s))
        self.playhead_angle.setVisible(True)
        self.playhead_torque.setVisible(True)
        self.torque_plot.setLabel("bottom", "回放相对时间", units="s", color="#C4B5FD")

    def update_replay_plots(
        self,
        arrays: dict[str, np.ndarray],
        cursor_t_s: float,
        fit_full_range: bool = False,
    ) -> None:
        """刷新回放全段曲线并同步游标线位置（不破坏用户手动缩放）。"""
        t = arrays["t_s"]
        if len(t) == 0:
            self.update_plots(arrays)
            self.set_replay_cursor(None)
            return

        self.curve_theta.setData(t, arrays["theta_deg"])
        self.curve_setpoint.setData(t, arrays["setpoint_deg"])
        self.curve_meas.setData(t, arrays["theta_meas_deg"])
        self.curve_omega.setData(t, arrays["omega_deg_s"])

        self.curve_torque.setData(t, arrays["torque_sat_mnm"])
        self.curve_p.setData(t, arrays["p_mnm"])
        self.curve_i.setData(t, arrays["i_mnm"])
        self.curve_d.setData(t, arrays["d_mnm"])
        self.curve_dist.setData(t, arrays["torque_dist_mnm"])

        self.set_replay_cursor(cursor_t_s)

        if fit_full_range or self._auto_follow:
            self._updating_range = True
            try:
                t_start = float(t[0])
                t_end = max(t_start + 0.2, float(t[-1]))
                if fit_full_range or self._window_s <= 0.0 or (t_end - t_start) <= self._window_s:
                    self.angle_plot.setXRange(t_start, t_end, padding=0.02)
                else:
                    half = self._window_s * 0.5
                    lo = max(t_start, min(t_end - self._window_s, cursor_t_s - half))
                    self.angle_plot.setXRange(lo, lo + self._window_s, padding=0.02)
            finally:
                self._updating_range = False

    def update_plots(self, arrays: dict[str, np.ndarray]) -> None:
        t = arrays["t_s"]
        if len(t) == 0:
            for c in (
                self.curve_theta,
                self.curve_setpoint,
                self.curve_meas,
                self.curve_omega,
                self.curve_torque,
                self.curve_p,
                self.curve_i,
                self.curve_d,
                self.curve_dist,
            ):
                c.setData([], [])
            return

        self.curve_theta.setData(t, arrays["theta_deg"])
        self.curve_setpoint.setData(t, arrays["setpoint_deg"])
        self.curve_meas.setData(t, arrays["theta_meas_deg"])
        self.curve_omega.setData(t, arrays["omega_deg_s"])

        self.curve_torque.setData(t, arrays["torque_sat_mnm"])
        self.curve_p.setData(t, arrays["p_mnm"])
        self.curve_i.setData(t, arrays["i_mnm"])
        self.curve_d.setData(t, arrays["d_mnm"])
        self.curve_dist.setData(t, arrays["torque_dist_mnm"])

        if self._auto_follow:
            self._updating_range = True
            try:
                t_end = float(t[-1])
                if self._window_s > 0.0:
                    t_start = max(0.0, t_end - self._window_s)
                    x_hi = max(self._window_s, t_end)
                    self.angle_plot.setXRange(t_start, x_hi, padding=0.02)
                else:
                    self.angle_plot.setXRange(float(t[0]), max(1.0, t_end), padding=0.02)
            finally:
                self._updating_range = False
