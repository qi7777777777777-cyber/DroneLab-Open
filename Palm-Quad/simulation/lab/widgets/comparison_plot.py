"""
多组实验同轴叠加对比曲线组件（PyQtGraph）。

设计要点：
- 所有选中实验均以各自起始时刻对齐（t_rel = 0.0 s）；
- 每条曲线直接绘制其真实采样时间戳 rel_t_s，天然兼容不同实验时长、不同采样周期（如 10 ms vs 40 ms）及中途变周期；
- 顶部独立紧凑颜色图例栏，清晰展示每组实验的颜色标识、名称、控制器结构与主要参数，不遮挡绘图区；
- 支持切换显示实际角度 θ、目标角度 θ_ref、右轴角速度 ω 与控制力矩 τ，支持自适应范围与一键返回实时视图。
"""

from __future__ import annotations

import html

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from experiment_record import ExperimentRecord


class ComparisonPlotWidget(QWidget):
    """多组实验同轴叠加对比图（角度/角速度 + 控制力矩双图联动）。"""

    exitComparisonRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        pg.setConfigOptions(antialias=True, background="#111827", foreground="#CBD5E1")

        self._items: list[tuple[ExperimentRecord, str]] = []
        self._theta_curves: list[pg.PlotDataItem] = []
        self._sp_curves: list[pg.PlotDataItem] = []
        self._omega_curves: list[pg.PlotCurveItem] = []
        self._torque_curves: list[pg.PlotDataItem] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        # --- 顶部工具栏 ---
        bar = QHBoxLayout()
        bar.setContentsMargins(4, 2, 4, 2)
        bar.setSpacing(8)

        title = QLabel("多组实验对比（起点 t=0 对齐）")
        title.setStyleSheet("color: #22D3EE; font-weight: 700; font-size: 12px;")
        bar.addWidget(title)

        self.chk_theta = QCheckBox("角度 θ")
        self.chk_theta.setChecked(True)
        self.chk_setpoint = QCheckBox("目标角")
        self.chk_setpoint.setChecked(True)
        self.chk_omega = QCheckBox("角速度 ω")
        self.chk_omega.setChecked(False)
        self.chk_torque = QCheckBox("控制力矩 τ")
        self.chk_torque.setChecked(True)
        for cb in (self.chk_theta, self.chk_setpoint, self.chk_omega, self.chk_torque):
            cb.setStyleSheet("QCheckBox { color: #CBD5E1; font-size: 11px; font-weight: 600; }")
            cb.toggled.connect(self._apply_visibility)
            bar.addWidget(cb)

        bar.addStretch(1)

        self.btn_fit = QPushButton("自适应范围")
        self.btn_fit.setFixedHeight(24)
        self.btn_fit.clicked.connect(self.fit_view)
        bar.addWidget(self.btn_fit)

        self.btn_back = QPushButton("返回实时曲线")
        self.btn_back.setObjectName("FollowButton")
        self.btn_back.setFixedHeight(24)
        self.btn_back.clicked.connect(self.exitComparisonRequested.emit)
        bar.addWidget(self.btn_back)

        root.addLayout(bar)

        # --- 独立颜色图例栏（不遮挡曲线，支持高对比度参数标识） ---
        legend_frame = QFrame()
        legend_frame.setStyleSheet(
            "background-color:#0D131F; border:1px solid #243247; border-radius:5px;"
        )
        l_lay = QHBoxLayout(legend_frame)
        l_lay.setContentsMargins(8, 4, 8, 4)
        self.lbl_legend = QLabel("请在右侧“记录与对比”页勾选至少 2 组实验进行同轴对比。")
        self.lbl_legend.setWordWrap(True)
        self.lbl_legend.setTextFormat(Qt.RichText)
        self.lbl_legend.setStyleSheet("border:none; background:transparent; color:#94A3B8; font-size:11px;")
        l_lay.addWidget(self.lbl_legend)
        root.addWidget(legend_frame)

        # --- Plot 1: 角度 θ（左轴）+ 可选角速度 ω（右轴） ---
        self.angle_plot = pg.PlotWidget()
        self.angle_plot.setMinimumHeight(120)
        self.angle_plot.showGrid(x=True, y=True, alpha=0.22)
        self.angle_plot.setLabel("left", "角度", units="°", color="#22D3EE")
        self.angle_plot.getAxis("bottom").setStyle(showValues=False)
        self.angle_plot.setMenuEnabled(False)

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
        self.angle_plot.getViewBox().sigResized.connect(self._sync_omega_view)

        root.addWidget(self.angle_plot, stretch=1)

        # --- Plot 2: 控制力矩 τ ---
        self.torque_plot = pg.PlotWidget()
        self.torque_plot.setMinimumHeight(110)
        self.torque_plot.showGrid(x=True, y=True, alpha=0.22)
        self.torque_plot.setLabel("left", "控制力矩", units="mN·m", color="#38BDF8")
        self.torque_plot.getAxis("left").setWidth(56)
        self.torque_plot.showAxis("right")
        self.torque_plot.getAxis("right").setWidth(58)
        self.torque_plot.getAxis("right").setStyle(showValues=False, tickLength=0)
        self.torque_plot.getAxis("right").setPen(pg.mkPen("#1E293B"))
        self.torque_plot.setLabel("bottom", "相对时间（各实验起点对齐）", units="s", color="#94A3B8")
        self.torque_plot.setXLink(self.angle_plot)
        self.torque_plot.setMenuEnabled(False)

        root.addWidget(self.torque_plot, stretch=1)
        self._apply_visibility()

    def _sync_omega_view(self) -> None:
        self._omega_vb.setGeometry(self.angle_plot.getViewBox().sceneBoundingRect())
        self._omega_vb.linkedViewChanged(self.angle_plot.getViewBox(), self._omega_vb.XAxis)

    def _clear_curves(self) -> None:
        for item in self._theta_curves + self._sp_curves:
            self.angle_plot.removeItem(item)
        for item in self._omega_curves:
            self._omega_vb.removeItem(item)
        for item in self._torque_curves:
            self.torque_plot.removeItem(item)
        self._theta_curves.clear()
        self._sp_curves.clear()
        self._omega_curves.clear()
        self._torque_curves.clear()

    def set_records(self, items: list[tuple[ExperimentRecord, str]]) -> None:
        """更新当前叠加对比的实验列表 [(ExperimentRecord, color_hex), ...]。"""
        self._items = list(items)
        self._clear_curves()

        if not self._items:
            self.lbl_legend.setText(
                "<span style='color:#94A3B8;'>尚未勾选对比实验：请在右侧<b>“记录与对比”</b>页勾选至少 2 组实验。</span>"
            )
            return

        legend_chunks: list[str] = []
        for rec, color_hex in self._items:
            t = rec.rel_t_s
            th_item = self.angle_plot.plot(
                t,
                rec.theta_deg,
                pen=pg.mkPen(color_hex, width=2.2),
                name=rec.name,
            )
            sp_item = self.angle_plot.plot(
                t,
                rec.setpoint_deg,
                pen=pg.mkPen(color_hex, width=1.2, style=Qt.DashLine),
            )
            om_item = pg.PlotCurveItem(
                t,
                rec.omega_deg_s,
                pen=pg.mkPen(color_hex, width=1.2, style=Qt.DashDotLine),
            )
            self._omega_vb.addItem(om_item)
            tq_item = self.torque_plot.plot(
                t,
                rec.torque_sat_mnm,
                pen=pg.mkPen(color_hex, width=2.0),
                name=rec.name,
            )

            self._theta_curves.append(th_item)
            self._sp_curves.append(sp_item)
            self._omega_curves.append(om_item)
            self._torque_curves.append(tq_item)

            safe_name = html.escape(rec.name)
            safe_summary = html.escape(rec.param_summary_text())
            legend_chunks.append(
                f"<span style='color:{color_hex}; font-weight:700;'>━━ {safe_name}</span>"
                f"<span style='color:#CBD5E1;'> ({safe_summary} · {rec.duration_s:.2f}s/{rec.sample_count}点)</span>"
            )

        prefix = ""
        if len(self._items) == 1:
            prefix = "<span style='color:#FBBF24;'>提示：当前仅选 1 组，再勾选 1 组即可同轴叠加比较 ｜ </span>"
        self.lbl_legend.setText(prefix + "&nbsp;&nbsp;&nbsp;".join(legend_chunks))
        self._apply_visibility()
        self.fit_view()

    def _apply_visibility(self) -> None:
        show_th = self.chk_theta.isChecked()
        show_sp = self.chk_setpoint.isChecked()
        show_om = self.chk_omega.isChecked()
        show_tq = self.chk_torque.isChecked()

        for c in self._theta_curves:
            c.setVisible(show_th)
        for c in self._sp_curves:
            c.setVisible(show_sp)
        for c in self._omega_curves:
            c.setVisible(show_om)
        self.angle_plot.showAxis("right", show=show_om)
        for c in self._torque_curves:
            c.setVisible(show_tq)

    def fit_view(self) -> None:
        if not self._items:
            return
        max_dur = max((rec.duration_s for rec, _ in self._items), default=1.0)
        self.angle_plot.setXRange(0.0, max(0.2, max_dur), padding=0.03)
        self.angle_plot.enableAutoRange(axis="y", enable=True)
        self.torque_plot.enableAutoRange(axis="y", enable=True)
        self._omega_vb.enableAutoRange(axis="y", enable=True)
        self._sync_omega_view()

    @property
    def curve_count(self) -> int:
        return len(self._theta_curves)
