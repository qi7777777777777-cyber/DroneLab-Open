"""
Palm Quad Lab — V0.7 传感滤波与单轴反馈闭环教学实验工作页。

布局设计（兼容 1280×720 与 1440×860 高 DPI）：
- 顶部条：离线纯模拟与非真机增益声明徽章、5 组教学预设、重新仿真、换种子、恢复预设、导出 CSV
- 主体左右分栏（QSplitter）：
  - 左侧：引导问题与观察提示卡片 + 故障保护状态条（触发时高亮）+ 分支显隐开关 +
          PyQtGraph 三联联动曲线（真实角/参考、估计角或估计误差、控制输出力矩）+ 量化指标对比表
  - 右侧三标签面板（每页独立滚动）：滤波与控制 / 传感器与故障 / 新手课程（含可复现检查点）
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from closed_loop_lab import (
    BRANCH_KEYS,
    BRANCH_LABELS,
    CONTROLLER_MODES,
    ClosedLoopExperiment,
    ClosedLoopParams,
    ClosedLoopPreset,
    ClosedLoopRunResult,
    FAULT_MODE_LABELS,
    SCENARIO_LABELS,
    build_closed_loop_presets,
)
from widgets.control_panel import SliderSpinRow
from widgets.sensor_filter_page import IntSliderSpinRow


BRANCH_COLORS: dict[str, str] = {
    "truth": "#F8FAFC",
    "raw_acc": "#60A5FA",
    "ma": "#10B981",
    "lpf": "#A78BFA",
    "gyro_int": "#F59E0B",
    "cf": "#22D3EE",
}

BRANCH_SHORT_NAMES: dict[str, str] = {
    "truth": "理想真值",
    "raw_acc": "原始 Acc",
    "ma": "滑动平均 MA",
    "lpf": "一阶低通 LPF",
    "gyro_int": "陀螺积分",
    "cf": "互补滤波 CF",
}


class ClosedLoopPage(QWidget):
    """V0.7 传感滤波与单轴闭环控制教学实验工作页。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        pg.setConfigOptions(antialias=True, background="#111827", foreground="#CBD5E1")

        self.presets: list[ClosedLoopPreset] = build_closed_loop_presets()
        self._active_preset_index: int = 1  # 默认展示“2. 长窗口平滑滞后引发振荡（MA/LPF）”直观呈现闭环影响
        default_preset = self.presets[self._active_preset_index]
        self.experiment = ClosedLoopExperiment(params=default_preset.params)
        self._syncing_controls: bool = False
        self._show_est_error_mode: bool = False

        self._build_ui()
        self._connect_signals()
        self._sync_controls_from_experiment()
        self._update_guidance_text(default_preset.guided_question, default_preset.observation_tip)
        self._render_result(auto_range=True)

    # --- UI 构建 ---

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 6, 10, 6)
        root.setSpacing(6)

        # 1. 顶部工具栏
        top_card = QFrame()
        top_card.setObjectName("CardFrame")
        top_lay = QHBoxLayout(top_card)
        top_lay.setContentsMargins(10, 5, 10, 5)
        top_lay.setSpacing(6)

        self.lbl_sim_badge = QLabel("离线纯模拟 · 非真机增益 · 禁真实输出")
        self.lbl_sim_badge.setStyleSheet(
            "background-color:#1E1B4B; color:#C4B5FD; border:1px solid #6366F1; "
            "border-radius:10px; padding:2px 9px; font-size:11px; font-weight:700;"
        )
        top_lay.addWidget(self.lbl_sim_badge)

        lbl_pre = QLabel("预设:")
        lbl_pre.setObjectName("MutedHint")
        top_lay.addWidget(lbl_pre)

        self.combo_preset = QComboBox()
        self.combo_preset.setMinimumWidth(240)
        for pr in self.presets:
            self.combo_preset.addItem(pr.title, pr.preset_id)
        self.combo_preset.setCurrentIndex(self._active_preset_index)
        top_lay.addWidget(self.combo_preset)

        self.btn_rerun = QPushButton("↻ 重新仿真")
        self.btn_rerun.setToolTip("按当前参数与固定随机种子重新运行全部 6 条独立闭环分支")
        top_lay.addWidget(self.btn_rerun)

        self.btn_next_seed = QPushButton("换种子 (+1)")
        self.btn_next_seed.setToolTip("随机种子加 1 并重跑，验证不同随机噪声实现下的规律稳定性")
        top_lay.addWidget(self.btn_next_seed)

        self.btn_restore_preset = QPushButton("↺ 恢复预设")
        self.btn_restore_preset.setToolTip("恢复当前选中教学预设的默认滤波、控制与故障参数")
        top_lay.addWidget(self.btn_restore_preset)

        top_lay.addStretch(1)

        self.lbl_sample_info = QLabel("100 Hz | dt=10 ms | 601 点")
        self.lbl_sample_info.setObjectName("MutedHint")
        top_lay.addWidget(self.lbl_sample_info)

        self.btn_export_csv = QPushButton("导出 CSV")
        self.btn_export_csv.setObjectName("PrimaryButton")
        self.btn_export_csv.setToolTip("导出全部 6 条独立闭环分支的真实角、估计角、力矩与故障状态 CSV")
        top_lay.addWidget(self.btn_export_csv)

        root.addWidget(top_card)

        # 2. 中部左右分栏
        self.main_splitter = QSplitter(Qt.Horizontal)

        # --- 左侧：引导卡片 + 故障条 + 分支开关 + 三联图 + 指标表 ---
        left_w = QWidget()
        left_v = QVBoxLayout(left_w)
        left_v.setContentsMargins(0, 0, 0, 0)
        left_v.setSpacing(5)

        # 引导问题与观察提示卡片
        tip_frame = QFrame()
        tip_frame.setStyleSheet(
            "QFrame { background-color:#132032; border:1px solid #263B57; "
            "border-left:3px solid #22D3EE; border-radius:6px; }"
        )
        tip_lay = QVBoxLayout(tip_frame)
        tip_lay.setContentsMargins(9, 4, 9, 4)
        tip_lay.setSpacing(2)
        self.lbl_guided_question = QLabel()
        self.lbl_guided_question.setWordWrap(True)
        self.lbl_guided_question.setStyleSheet(
            "color:#FDE68A; font-size:11px; font-weight:600; border:none; background:transparent;"
        )
        self.lbl_observation_tip = QLabel()
        self.lbl_observation_tip.setWordWrap(True)
        self.lbl_observation_tip.setStyleSheet(
            "color:#CBD5E1; font-size:11px; border:none; background:transparent;"
        )
        tip_lay.addWidget(self.lbl_guided_question)
        tip_lay.addWidget(self.lbl_observation_tip)
        left_v.addWidget(tip_frame)

        # 故障保护状态提示条（仅在启用故障注入时显示）
        self.fault_banner = QLabel()
        self.fault_banner.setWordWrap(True)
        self.fault_banner.setStyleSheet(
            "background-color:#450A0A; color:#FECACA; border:1px solid #EF4444; "
            "border-radius:6px; padding:4px 9px; font-size:11px; font-weight:700;"
        )
        self.fault_banner.setVisible(False)
        left_v.addWidget(self.fault_banner)

        # 曲线分支开关栏（无图内重复图例）
        toggle_frame = QFrame()
        toggle_frame.setObjectName("CardFrame")
        toggle_lay = QHBoxLayout(toggle_frame)
        toggle_lay.setContentsMargins(8, 3, 8, 3)
        toggle_lay.setSpacing(8)

        self.chk_ref = QCheckBox("--- 参考 θ_ref")
        self.chk_ref.setChecked(True)
        self.chk_ref.setStyleSheet("color:#F472B6; font-weight:700; font-size:11px;")
        toggle_lay.addWidget(self.chk_ref)

        self.branch_checks: dict[str, QCheckBox] = {}
        for key in BRANCH_KEYS:
            cb = QCheckBox(BRANCH_SHORT_NAMES[key])
            cb.setChecked(True)
            cb.setStyleSheet(f"color:{BRANCH_COLORS[key]}; font-weight:600; font-size:11px;")
            self.branch_checks[key] = cb
            toggle_lay.addWidget(cb)

        toggle_lay.addStretch(1)

        self.btn_est_mode = QPushButton("中图：估计角")
        self.btn_est_mode.setCheckable(True)
        self.btn_est_mode.setToolTip("切换中间子图显示“估计角度 θ_est”或“估计误差 θ_est - θ_true”")
        self.btn_est_mode.setFixedHeight(22)
        toggle_lay.addWidget(self.btn_est_mode)

        left_v.addWidget(toggle_frame)

        # 三联联动曲线 + 指标表（上下可调）
        self.left_vsplitter = QSplitter(Qt.Vertical)

        plot_frame = QFrame()
        plot_frame.setObjectName("CardFrame")
        plot_lay = QVBoxLayout(plot_frame)
        plot_lay.setContentsMargins(4, 4, 4, 4)
        plot_lay.setSpacing(3)

        # 图 1：真实角度 & 参考
        self.true_plot = self._create_plot("真实角度 θ_true & 参考 θ_ref (°)", "角度 (°)")
        # 图 2：估计角度（或估计误差）
        self.est_plot = self._create_plot("估计角度 θ_est (°)", "估计角 (°)")
        self.est_plot.setXLink(self.true_plot)
        # 图 3：控制输出力矩
        self.torque_plot = self._create_plot("控制输出力矩 τ_sat (mN·m)", "力矩 (mN·m)")
        self.torque_plot.setLabel("bottom", "仿真时间 (s)")
        self.torque_plot.setXLink(self.true_plot)

        plot_lay.addWidget(self.true_plot, stretch=38)
        plot_lay.addWidget(self.est_plot, stretch=32)
        plot_lay.addWidget(self.torque_plot, stretch=30)

        # 故障时间窗阴影区域
        self._fault_regions: list[pg.LinearRegionItem] = []
        for plt in (self.true_plot, self.est_plot, self.torque_plot):
            reg = pg.LinearRegionItem(
                values=[2.0, 3.5],
                orientation="vertical",
                brush=pg.mkBrush(239, 68, 68, 36),
                pen=pg.mkPen("#EF4444", width=1, style=Qt.DashLine),
                movable=False,
            )
            reg.setVisible(False)
            plt.addItem(reg)
            self._fault_regions.append(reg)

        # 参考曲线与力矩限幅参考线
        self.ref_curve = self.true_plot.plot(
            pen=pg.mkPen("#F472B6", width=1.6, style=Qt.DashLine)
        )
        self.tau_pos_line = pg.InfiniteLine(
            pos=8.0, angle=0, pen=pg.mkPen("#EF4444", width=1.0, style=Qt.DotLine)
        )
        self.tau_neg_line = pg.InfiniteLine(
            pos=-8.0, angle=0, pen=pg.mkPen("#EF4444", width=1.0, style=Qt.DotLine)
        )
        self.torque_plot.addItem(self.tau_pos_line)
        self.torque_plot.addItem(self.tau_neg_line)

        # 各分支曲线
        self.true_curves: dict[str, pg.PlotDataItem] = {}
        self.est_curves: dict[str, pg.PlotDataItem] = {}
        self.torque_curves: dict[str, pg.PlotDataItem] = {}
        for key in BRANCH_KEYS:
            color = BRANCH_COLORS[key]
            width = 2.1 if key in ("truth", "cf") else 1.5
            style = Qt.DashLine if key == "truth" else Qt.SolidLine
            pen = pg.mkPen(color, width=width, style=style)
            self.true_curves[key] = self.true_plot.plot(pen=pen)
            self.est_curves[key] = self.est_plot.plot(pen=pen)
            self.torque_curves[key] = self.torque_plot.plot(pen=pen)

        self.left_vsplitter.addWidget(plot_frame)

        # 量化指标对比表
        table_frame = QFrame()
        table_frame.setObjectName("CardFrame")
        table_lay = QVBoxLayout(table_frame)
        table_lay.setContentsMargins(6, 4, 6, 4)
        table_lay.setSpacing(2)

        tbl_hdr = QLabel("同种子独立闭环量化对比（教学判据：末端在容差带内持续 ≥0.5 s 方确认稳定，否则“—/未确认”；均可由 CSV 复算）")
        tbl_hdr.setStyleSheet("color:#94A3B8; font-size:11px; font-weight:600;")
        table_lay.addWidget(tbl_hdr)

        self.metrics_table = QTableWidget(len(BRANCH_KEYS), 8)
        self.metrics_table.setHorizontalHeaderLabels(
            [
                "闭环分支",
                "跟踪RMSE(°)",
                "估计RMSE(°)",
                "末端误差(°)",
                "饱和比例(%)",
                "超调(%)",
                "稳定时间(s)",
                "教学状态",
            ]
        )
        self.metrics_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.metrics_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.metrics_table.verticalHeader().setVisible(False)
        self.metrics_table.verticalHeader().setDefaultSectionSize(20)
        hdr = self.metrics_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 7):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(7, QHeaderView.Fixed)
        self.metrics_table.setColumnWidth(7, 112)
        self.metrics_table.setMinimumHeight(148)
        self.metrics_table.setMaximumHeight(185)
        table_lay.addWidget(self.metrics_table)

        self.left_vsplitter.addWidget(table_frame)
        self.left_vsplitter.setStretchFactor(0, 74)
        self.left_vsplitter.setStretchFactor(1, 26)
        self.left_vsplitter.setSizes([450, 175])
        left_v.addWidget(self.left_vsplitter, stretch=1)

        self.main_splitter.addWidget(left_w)

        # --- 右侧：三标签配置与新手课程 ---
        self.right_tabs = QTabWidget()
        self.right_tabs.setMinimumWidth(320)
        self.right_tabs.setMaximumWidth(410)
        self.right_tabs.addTab(self._build_filter_control_tab(), "滤波与控制")
        self.right_tabs.addTab(self._build_sensor_fault_tab(), "传感器与故障")
        self.right_tabs.addTab(self._build_tutorial_tab(), "新手课程")

        self.main_splitter.addWidget(self.right_tabs)
        self.main_splitter.setStretchFactor(0, 1)
        self.main_splitter.setStretchFactor(1, 0)
        self.main_splitter.setSizes([1040, 360])
        root.addWidget(self.main_splitter, stretch=1)

    def _create_plot(self, title: str, y_label: str) -> pg.PlotWidget:
        pw = pg.PlotWidget()
        pw.setBackground("#0F172A")
        pw.showGrid(x=True, y=True, alpha=0.22)
        pw.setTitle(title, color="#E2E8F0", size="10pt")
        pw.setLabel("left", y_label)
        pw.getAxis("left").setWidth(52)
        pw.setMenuEnabled(False)
        return pw

    def _wrap_scroll(self, inner: QWidget) -> QScrollArea:
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.setWidget(inner)
        return sc

    def _build_filter_control_tab(self) -> QScrollArea:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)

        # 1. 滤波参数组
        grp_f = QGroupBox("滤波算法参数（复用 V0.5 严格因果定义）")
        gf = QVBoxLayout(grp_f)
        gf.setSpacing(4)

        self.row_ma_window = IntSliderSpinRow(
            "滑动平均窗口 N",
            "点",
            "因果滑动平均窗口点数 N（越大越平滑，但闭环相位滞后越大、越容易振荡）",
            1,
            100,
            10,
        )
        gf.addWidget(self.row_ma_window)

        self.row_lpf_cutoff = SliderSpinRow(
            "一阶低通截止 fc",
            "Hz",
            "一阶指数低通滤波截止频率 fc（越低越平滑，但相位滞后越严重）",
            0.1,
            30.0,
            0.1,
            1,
            3.0,
        )
        gf.addWidget(self.row_lpf_cutoff)

        self.row_cf_alpha = SliderSpinRow(
            "互补滤波陀螺权重 α",
            "",
            "θ[k] = α(θ[k-1]+ω·dt) + (1-α)·acc，兼顾快速响应与抑制陀螺漂移",
            0.0,
            0.999,
            0.001,
            3,
            0.980,
        )
        gf.addWidget(self.row_cf_alpha)

        self.lbl_filter_hint = QLabel("滞后参考：MA≈45 ms | CF τ≈0.49 s")
        self.lbl_filter_hint.setObjectName("MutedHint")
        gf.addWidget(self.lbl_filter_hint)
        lay.addWidget(grp_f)

        # 2. 控制器参数组
        grp_c = QGroupBox("单轴反馈控制器（离线教学参数，非真机增益）")
        gc = QVBoxLayout(grp_c)
        gc.setSpacing(4)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("控制模式:"))
        self.combo_ctrl_mode = QComboBox()
        for m in CONTROLLER_MODES:
            self.combo_ctrl_mode.addItem(m, m)
        mode_row.addWidget(self.combo_ctrl_mode, stretch=1)

        mode_row.addWidget(QLabel("dt (ms):"))
        self.spin_dt_ms = QDoubleSpinBox()
        self.spin_dt_ms.setRange(2.0, 50.0)
        self.spin_dt_ms.setSingleStep(2.0)
        self.spin_dt_ms.setDecimals(1)
        self.spin_dt_ms.setFixedWidth(72)
        mode_row.addWidget(self.spin_dt_ms)
        gc.addLayout(mode_row)

        # 增益按 mN·m/rad 等常用教学量纲展示（与 V0.1 面板一致，内部自动 ×1e-3 转 SI）
        self.row_kp = SliderSpinRow("比例 Kp", "mN·m/rad", "比例增益（离线假设对象）", 0.0, 30.0, 0.1, 3, 5.625)
        self.row_ki = SliderSpinRow("积分 Ki", "mN·m/(rad·s)", "积分增益（消除常值外力偏置）", 0.0, 50.0, 0.5, 2, 12.0)
        self.row_kd = SliderSpinRow("微分 Kd", "mN·m·s/rad", "微分阻尼增益（抑制超调）", 0.0, 4.0, 0.02, 4, 0.5425)
        self.row_tau_lim = SliderSpinRow("力矩限幅 τ_max", "mN·m", "执行器对称输出上限", 1.0, 25.0, 0.5, 1, 8.0)
        self.row_i_lim = SliderSpinRow("积分限幅 I_max", "mN·m", "积分项绝对值钳位上限", 0.0, 25.0, 0.5, 1, 8.0)

        for r in (self.row_kp, self.row_ki, self.row_kd, self.row_tau_lim, self.row_i_lim):
            gc.addWidget(r)

        chk_row = QHBoxLayout()
        self.chk_anti_windup = QCheckBox("抗积分饱和 (Clamping)")
        self.chk_anti_windup.setChecked(True)
        self.chk_d_filter = QCheckBox("微分低通 (15 Hz)")
        self.chk_d_filter.setChecked(True)
        chk_row.addWidget(self.chk_anti_windup)
        chk_row.addWidget(self.chk_d_filter)
        gc.addLayout(chk_row)

        lay.addWidget(grp_c)
        lay.addStretch(1)
        return self._wrap_scroll(w)

    def _build_sensor_fault_tab(self) -> QScrollArea:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)

        # 1. 参考与场景
        grp_s = QGroupBox("参考输入与仿真时长（全部独立分支共享）")
        gs = QGridLayout(grp_s)
        gs.setSpacing(5)

        gs.addWidget(QLabel("实验场景:"), 0, 0)
        self.combo_scenario = QComboBox()
        for k, lbl in SCENARIO_LABELS.items():
            self.combo_scenario.addItem(lbl, k)
        gs.addWidget(self.combo_scenario, 0, 1, 1, 3)

        gs.addWidget(QLabel("初始角 θ₀ (°):"), 1, 0)
        self.spin_init_theta = QDoubleSpinBox()
        self.spin_init_theta.setRange(-45.0, 45.0)
        self.spin_init_theta.setDecimals(1)
        gs.addWidget(self.spin_init_theta, 1, 1)

        gs.addWidget(QLabel("目标角 (°):"), 1, 2)
        self.spin_setpoint = QDoubleSpinBox()
        self.spin_setpoint.setRange(-45.0, 45.0)
        self.spin_setpoint.setDecimals(1)
        gs.addWidget(self.spin_setpoint, 1, 3)

        gs.addWidget(QLabel("阶跃时刻 (s):"), 2, 0)
        self.spin_step_time = QDoubleSpinBox()
        self.spin_step_time.setRange(0.0, 15.0)
        self.spin_step_time.setSingleStep(0.1)
        self.spin_step_time.setDecimals(2)
        gs.addWidget(self.spin_step_time, 2, 1)

        gs.addWidget(QLabel("时长 (s):"), 2, 2)
        self.spin_duration = QDoubleSpinBox()
        self.spin_duration.setRange(1.0, 20.0)
        self.spin_duration.setSingleStep(0.5)
        self.spin_duration.setDecimals(1)
        gs.addWidget(self.spin_duration, 2, 3)

        gs.addWidget(QLabel("随机种子:"), 3, 0)
        self.spin_seed = QSpinBox()
        self.spin_seed.setRange(0, 2_147_483_647)
        gs.addWidget(self.spin_seed, 3, 1, 1, 3)
        lay.addWidget(grp_s)

        # 2. 外部扰动
        grp_d = QGroupBox("外部扰动力矩（合成物理外力）")
        gd = QGridLayout(grp_d)
        gd.setSpacing(5)

        gd.addWidget(QLabel("偏置力矩 (mN·m):"), 0, 0)
        self.spin_bias_torque = QDoubleSpinBox()
        self.spin_bias_torque.setRange(-10.0, 10.0)
        self.spin_bias_torque.setSingleStep(0.1)
        self.spin_bias_torque.setDecimals(3)
        gd.addWidget(self.spin_bias_torque, 0, 1)

        gd.addWidget(QLabel("脉冲力矩 (mN·m):"), 1, 0)
        self.spin_impulse_torque = QDoubleSpinBox()
        self.spin_impulse_torque.setRange(-10.0, 10.0)
        self.spin_impulse_torque.setSingleStep(0.2)
        self.spin_impulse_torque.setDecimals(3)
        gd.addWidget(self.spin_impulse_torque, 1, 1)

        gd.addWidget(QLabel("脉冲起始 (s):"), 2, 0)
        self.spin_impulse_start = QDoubleSpinBox()
        self.spin_impulse_start.setRange(0.0, 18.0)
        self.spin_impulse_start.setSingleStep(0.1)
        self.spin_impulse_start.setDecimals(2)
        gd.addWidget(self.spin_impulse_start, 2, 1)

        gd.addWidget(QLabel("脉冲时长 (s):"), 3, 0)
        self.spin_impulse_dur = QDoubleSpinBox()
        self.spin_impulse_dur.setRange(0.0, 5.0)
        self.spin_impulse_dur.setSingleStep(0.05)
        self.spin_impulse_dur.setDecimals(2)
        gd.addWidget(self.spin_impulse_dur, 3, 1)
        lay.addWidget(grp_d)

        # 3. 传感器噪声与漂移
        grp_n = QGroupBox("合成传感器噪声与陀螺漂移")
        gn = QVBoxLayout(grp_n)
        gn.setSpacing(4)
        self.row_acc_noise = SliderSpinRow("加速度计噪声 σ", "°", "等效倾角高斯白噪声", 0.0, 10.0, 0.1, 2, 1.5)
        self.row_gyro_noise = SliderSpinRow("陀螺白噪声 σ", "°/s", "角速度白噪声", 0.0, 10.0, 0.05, 2, 0.3)
        self.row_gyro_bias = SliderSpinRow("陀螺恒定零偏", "°/s", "固定角速度偏置（拖偏积分分支）", -10.0, 10.0, 0.1, 2, 0.0)
        self.row_gyro_rw = SliderSpinRow("陀螺随机游走", "°/s/√s", "慢变零偏漂移系数", 0.0, 2.0, 0.05, 2, 0.0)
        for r in (self.row_acc_noise, self.row_gyro_noise, self.row_gyro_bias, self.row_gyro_rw):
            gn.addWidget(r)
        lay.addWidget(grp_n)

        # 4. 传感器故障注入
        grp_flt = QGroupBox("传感器故障注入与保护（锁存后不自动恢复）")
        gfl = QGridLayout(grp_flt)
        gfl.setSpacing(5)

        gfl.addWidget(QLabel("故障模式:"), 0, 0)
        self.combo_fault_mode = QComboBox()
        for k, lbl in FAULT_MODE_LABELS.items():
            self.combo_fault_mode.addItem(lbl, k)
        gfl.addWidget(self.combo_fault_mode, 0, 1)

        gfl.addWidget(QLabel("故障起始 (s):"), 1, 0)
        self.spin_fault_start = QDoubleSpinBox()
        self.spin_fault_start.setRange(0.1, 18.0)
        self.spin_fault_start.setSingleStep(0.1)
        self.spin_fault_start.setDecimals(2)
        gfl.addWidget(self.spin_fault_start, 1, 1)

        gfl.addWidget(QLabel("故障持续 (s):"), 2, 0)
        self.spin_fault_dur = QDoubleSpinBox()
        self.spin_fault_dur.setRange(0.1, 15.0)
        self.spin_fault_dur.setSingleStep(0.1)
        self.spin_fault_dur.setDecimals(2)
        gfl.addWidget(self.spin_fault_dur, 2, 1)

        gfl.addWidget(QLabel("检测阈值 (s):"), 3, 0)
        self.spin_fault_detect = QDoubleSpinBox()
        self.spin_fault_detect.setRange(0.01, 1.0)
        self.spin_fault_detect.setSingleStep(0.01)
        self.spin_fault_detect.setDecimals(2)
        gfl.addWidget(self.spin_fault_detect, 3, 1)
        lay.addWidget(grp_flt)

        lay.addStretch(1)
        return self._wrap_scroll(w)

    def _build_tutorial_tab(self) -> QScrollArea:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)

        intro = QLabel(
            "<b>V0.7 新手闭环实验课程（纯离线仿真）</b><br>"
            "本页让 6 个独立闭环分支在同一种子与外力下正面交锋，"
            "帮你亲眼看懂“滤波器延迟、陀螺漂移、传感器掉线”如何直接改变真实姿态。<br>"
            "<span style='color:#FCA5A5;'>安全声明：本页全部参数均为离线教学假设值，严禁直接照搬上真实飞机！</span>"
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color:#CBD5E1; font-size:11px; line-height:1.4;")
        lay.addWidget(intro)

        lessons = [
            (
                0,
                "第 1 课：噪声放大与互补滤波减抖",
                "参数：初角 15°→0°，Acc 噪声 2.5°，t=2.5 s 施加 2 mN·m 脉冲，CF α=0.98。\n"
                "检查点：看图 3（控制力矩），原始 Acc 力矩峰值约 5.5 mN·m 且剧烈抖动；CF 峰值约 2.8 mN·m，几乎贴合理想真值基线。",
            ),
            (
                1,
                "第 2 课：长窗口滤波滞后如何“吃掉”阻尼",
                "参数：阶跃 0°→20°（t=0.5 s），MA 窗口 N=10，LPF fc=3.0 Hz，dt=10 ms。\n"
                "检查点：MA 出现大幅振荡并触发力矩饱和（约 44%），把 N 从 10 降到 3 后振荡显著收敛；同条件下 CF 超调仅约 17%。",
            ),
            (
                2,
                "第 3 课：陀螺零偏与互补滤波",
                "参数：初角 10°→0°，时长 8 s，陀螺恒定零偏 +2.5 °/s，随机游走 0.15。\n"
                "检查点：陀螺积分估计末角约 -0.008°，模拟机身末角却被反向拖偏至 -20.501°；CF 末角 -1.274°。"
                "在右侧「传感器与故障」中把「陀螺恒定零偏」依次改为 0 与 -2.5 °/s，观察正负号翻转与残差。",
            ),
            (
                3,
                "第 4 课：传感器冻结保护与禁止自动恢复",
                "参数：阶跃 0°→15°，t=2.00~3.50 s 注入冻结（stale 标志），检测阈值 0.10 s（连续 10 帧）。\n"
                "检查点：曲线为离线预计算，并非首帧立判；连续 10 帧至 t=2.09 s 触发“冻结保护(停用)”，力矩归 0 且 t>3.50 s 绝不自动恢复（纯仿真教学逻辑，非已验证硬件保护）。",
            ),
            (
                4,
                "第 5 课：数据掉线中断与导出复核",
                "参数：初角 15°→0°，t=2.20~3.40 s 注入掉线，检测阈值 0.05 s（连续 5 帧）。\n"
                "检查点：连续 5 帧至 t=2.24 s 锁存停用输出（0 mN·m）且 t>3.40 s 不自动恢复，超调与稳定时间记为“—”；导出 CSV 可逐行复算。完整讲义见 closed_loop_tutorial.md。",
            ),
        ]

        for idx, title, body in lessons:
            card = QFrame()
            card.setStyleSheet(
                "QFrame { background-color:#132032; border:1px solid #263B57; border-radius:6px; }"
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(8, 6, 8, 6)
            cl.setSpacing(4)
            t_lbl = QLabel(title)
            t_lbl.setStyleSheet("color:#38BDF8; font-weight:700; font-size:11px; border:none;")
            b_lbl = QLabel(body)
            b_lbl.setWordWrap(True)
            b_lbl.setStyleSheet("color:#CBD5E1; font-size:11px; border:none;")
            btn = QPushButton(f"载入第 {idx + 1} 课预设")
            btn.setFixedHeight(24)
            btn.clicked.connect(lambda _checked=False, i=idx: self.select_preset(i))
            cl.addWidget(t_lbl)
            cl.addWidget(b_lbl)
            cl.addWidget(btn)
            lay.addWidget(card)

        lay.addStretch(1)
        return self._wrap_scroll(w)

    # --- 信号绑定 ---

    def _connect_signals(self) -> None:
        self.combo_preset.currentIndexChanged.connect(self._on_preset_changed)
        self.btn_rerun.clicked.connect(self._on_rerun_clicked)
        self.btn_next_seed.clicked.connect(self._on_next_seed_clicked)
        self.btn_restore_preset.clicked.connect(self._on_restore_preset_clicked)
        self.btn_export_csv.clicked.connect(self.export_csv_dialog)

        self.chk_ref.toggled.connect(self._apply_curve_visibility)
        for cb in self.branch_checks.values():
            cb.toggled.connect(self._apply_curve_visibility)
        self.btn_est_mode.toggled.connect(self._on_est_mode_toggled)

        # 滤波与控制参数变更
        self.row_ma_window.valueChanged.connect(self._on_any_param_changed)
        self.row_lpf_cutoff.valueChanged.connect(self._on_any_param_changed)
        self.row_cf_alpha.valueChanged.connect(self._on_any_param_changed)
        self.combo_ctrl_mode.currentIndexChanged.connect(self._on_any_param_changed)
        self.spin_dt_ms.valueChanged.connect(self._on_any_param_changed)
        self.row_kp.valueChanged.connect(self._on_any_param_changed)
        self.row_ki.valueChanged.connect(self._on_any_param_changed)
        self.row_kd.valueChanged.connect(self._on_any_param_changed)
        self.row_tau_lim.valueChanged.connect(self._on_any_param_changed)
        self.row_i_lim.valueChanged.connect(self._on_any_param_changed)
        self.chk_anti_windup.toggled.connect(self._on_any_param_changed)
        self.chk_d_filter.toggled.connect(self._on_any_param_changed)

        # 传感器、场景与故障参数变更
        self.combo_scenario.currentIndexChanged.connect(self._on_any_param_changed)
        self.spin_init_theta.valueChanged.connect(self._on_any_param_changed)
        self.spin_setpoint.valueChanged.connect(self._on_any_param_changed)
        self.spin_step_time.valueChanged.connect(self._on_any_param_changed)
        self.spin_duration.valueChanged.connect(self._on_any_param_changed)
        self.spin_seed.valueChanged.connect(self._on_any_param_changed)
        self.spin_bias_torque.valueChanged.connect(self._on_any_param_changed)
        self.spin_impulse_torque.valueChanged.connect(self._on_any_param_changed)
        self.spin_impulse_start.valueChanged.connect(self._on_any_param_changed)
        self.spin_impulse_dur.valueChanged.connect(self._on_any_param_changed)
        self.row_acc_noise.valueChanged.connect(self._on_any_param_changed)
        self.row_gyro_noise.valueChanged.connect(self._on_any_param_changed)
        self.row_gyro_bias.valueChanged.connect(self._on_any_param_changed)
        self.row_gyro_rw.valueChanged.connect(self._on_any_param_changed)
        self.combo_fault_mode.currentIndexChanged.connect(self._on_any_param_changed)
        self.spin_fault_start.valueChanged.connect(self._on_any_param_changed)
        self.spin_fault_dur.valueChanged.connect(self._on_any_param_changed)
        self.spin_fault_detect.valueChanged.connect(self._on_any_param_changed)

    # --- 同步与事件处理 ---

    def select_preset(self, index: int) -> None:
        if 0 <= index < len(self.presets):
            self.combo_preset.setCurrentIndex(index)

    def _on_preset_changed(self, index: int) -> None:
        if not (0 <= index < len(self.presets)):
            return
        self._active_preset_index = index
        pr = self.presets[index]
        self.experiment.load_preset(pr)
        self._sync_controls_from_experiment()
        self._update_guidance_text(pr.guided_question, pr.observation_tip)
        self._render_result(auto_range=True)

    def _on_restore_preset_clicked(self) -> None:
        pr = self.presets[self._active_preset_index]
        self.experiment.load_preset(pr)
        self._sync_controls_from_experiment()
        self._update_guidance_text(pr.guided_question, pr.observation_tip)
        self._render_result(auto_range=True)

    def _on_rerun_clicked(self) -> None:
        self.experiment.rerun(self._collect_params_from_ui())
        self._sync_controls_from_experiment()
        self._render_result(auto_range=True)

    def _on_next_seed_clicked(self) -> None:
        new_seed = (self.experiment.params.random_seed + 1) % 2_147_483_647
        self.experiment.update_params(random_seed=new_seed)
        self._sync_controls_from_experiment()
        self._render_result(auto_range=False)

    def _on_any_param_changed(self, *_args) -> None:
        if self._syncing_controls:
            return
        params = self._collect_params_from_ui()
        self.experiment.rerun(params)
        self._sync_controls_from_experiment()
        self._render_result(auto_range=True)

    def _on_est_mode_toggled(self, checked: bool) -> None:
        self._show_est_error_mode = bool(checked)
        if self._show_est_error_mode:
            self.btn_est_mode.setText("中图：估计误差")
            self.est_plot.setTitle("估计误差 θ_est - θ_true (°)", color="#E2E8F0", size="10pt")
            self.est_plot.setLabel("left", "估计误差 (°)")
        else:
            self.btn_est_mode.setText("中图：估计角")
            self.est_plot.setTitle("估计角度 θ_est (°)", color="#E2E8F0", size="10pt")
            self.est_plot.setLabel("left", "估计角 (°)")
        self._render_result(auto_range=True)

    def _collect_params_from_ui(self) -> ClosedLoopParams:
        return ClosedLoopParams(
            scenario=str(self.combo_scenario.currentData()),
            initial_theta_deg=float(self.spin_init_theta.value()),
            initial_omega_deg_s=0.0,
            setpoint_deg=float(self.spin_setpoint.value()),
            step_time_s=float(self.spin_step_time.value()),
            duration_s=float(self.spin_duration.value()),
            dt_ctrl_s=float(self.spin_dt_ms.value()) * 1e-3,
            random_seed=int(self.spin_seed.value()),
            torque_limit_nm=float(self.row_tau_lim.value()) * 1e-3,
            bias_torque_nm=float(self.spin_bias_torque.value()) * 1e-3,
            impulse_torque_nm=float(self.spin_impulse_torque.value()) * 1e-3,
            impulse_start_s=float(self.spin_impulse_start.value()),
            impulse_duration_s=float(self.spin_impulse_dur.value()),
            controller_mode=str(self.combo_ctrl_mode.currentData()),
            kp=float(self.row_kp.value()) * 1e-3,
            ki=float(self.row_ki.value()) * 1e-3,
            kd=float(self.row_kd.value()) * 1e-3,
            integral_limit_nm=float(self.row_i_lim.value()) * 1e-3,
            anti_windup_enabled=bool(self.chk_anti_windup.isChecked()),
            d_filter_enabled=bool(self.chk_d_filter.isChecked()),
            acc_noise_std_deg=float(self.row_acc_noise.value()),
            gyro_noise_std_deg_s=float(self.row_gyro_noise.value()),
            gyro_bias_deg_s=float(self.row_gyro_bias.value()),
            gyro_rw_std_deg_s_sqrt_s=float(self.row_gyro_rw.value()),
            ma_window=int(self.row_ma_window.value()),
            lpf_cutoff_hz=float(self.row_lpf_cutoff.value()),
            cf_alpha=float(self.row_cf_alpha.value()),
            fault_mode=str(self.combo_fault_mode.currentData()),
            fault_start_s=float(self.spin_fault_start.value()),
            fault_duration_s=float(self.spin_fault_dur.value()),
            fault_detect_s=float(self.spin_fault_detect.value()),
        )

    def _sync_controls_from_experiment(self) -> None:
        p = self.experiment.params
        self._syncing_controls = True
        try:
            self.row_ma_window.set_value(p.ma_window, emit=False)
            self.row_lpf_cutoff.set_value(p.lpf_cutoff_hz, emit=False)
            self.row_cf_alpha.set_value(p.cf_alpha, emit=False)

            idx_m = self.combo_ctrl_mode.findData(p.controller_mode)
            if idx_m >= 0:
                self.combo_ctrl_mode.setCurrentIndex(idx_m)
            self.spin_dt_ms.setValue(p.dt_ctrl_s * 1e3)
            self.row_kp.set_value(p.kp * 1e3, emit=False)
            self.row_ki.set_value(p.ki * 1e3, emit=False)
            self.row_kd.set_value(p.kd * 1e3, emit=False)
            self.row_tau_lim.set_value(p.torque_limit_nm * 1e3, emit=False)
            self.row_i_lim.set_value(p.integral_limit_nm * 1e3, emit=False)
            self.chk_anti_windup.setChecked(p.anti_windup_enabled)
            self.chk_d_filter.setChecked(p.d_filter_enabled)

            idx_s = self.combo_scenario.findData(p.scenario)
            if idx_s >= 0:
                self.combo_scenario.setCurrentIndex(idx_s)
            self.spin_init_theta.setValue(p.initial_theta_deg)
            self.spin_setpoint.setValue(p.setpoint_deg)
            self.spin_step_time.setValue(p.step_time_s)
            self.spin_step_time.setEnabled(p.scenario == "step_ref")
            self.spin_duration.setValue(p.duration_s)
            self.spin_seed.setValue(p.random_seed)

            self.spin_bias_torque.setValue(p.bias_torque_nm * 1e3)
            self.spin_impulse_torque.setValue(p.impulse_torque_nm * 1e3)
            self.spin_impulse_start.setValue(p.impulse_start_s)
            self.spin_impulse_dur.setValue(p.impulse_duration_s)

            self.row_acc_noise.set_value(p.acc_noise_std_deg, emit=False)
            self.row_gyro_noise.set_value(p.gyro_noise_std_deg_s, emit=False)
            self.row_gyro_bias.set_value(p.gyro_bias_deg_s, emit=False)
            self.row_gyro_rw.set_value(p.gyro_rw_std_deg_s_sqrt_s, emit=False)

            idx_f = self.combo_fault_mode.findData(p.fault_mode)
            if idx_f >= 0:
                self.combo_fault_mode.setCurrentIndex(idx_f)
            fault_on = p.fault_mode != "none"
            self.spin_fault_start.setValue(p.fault_start_s)
            self.spin_fault_dur.setValue(p.fault_duration_s)
            self.spin_fault_detect.setValue(p.fault_detect_s)
            self.spin_fault_start.setEnabled(fault_on)
            self.spin_fault_dur.setEnabled(fault_on)
            self.spin_fault_detect.setEnabled(fault_on)

            ma_lag_ms = 0.5 * (p.ma_window - 1) * p.dt_ctrl_s * 1e3
            cf_tau_s = (p.cf_alpha * p.dt_ctrl_s) / max(1e-6, 1.0 - p.cf_alpha)
            self.lbl_filter_hint.setText(
                f"滞后参考：MA 约 {ma_lag_ms:.0f} ms | CF 时间常数 τ≈{cf_tau_s:.2f} s"
            )
        finally:
            self._syncing_controls = False

    def _update_guidance_text(self, question: str, tip: str) -> None:
        self.lbl_guided_question.setText(question)
        self.lbl_observation_tip.setText(tip)

    def _apply_curve_visibility(self) -> None:
        self.ref_curve.setVisible(self.chk_ref.isChecked())
        for key, cb in self.branch_checks.items():
            vis = cb.isChecked()
            self.true_curves[key].setVisible(vis)
            self.est_curves[key].setVisible(vis)
            self.torque_curves[key].setVisible(vis)

    # --- 绘图与表格渲染 ---

    def _render_result(self, auto_range: bool = True) -> None:
        res: ClosedLoopRunResult = self.experiment.result
        p = res.params
        t = res.t_s
        fs_hz = 1.0 / p.dt_ctrl_s

        self.lbl_sample_info.setText(
            f"{fs_hz:.0f} Hz | dt={p.dt_ctrl_s*1e3:.1f} ms | {len(t)} 点 | 种子 {p.random_seed}"
        )

        # 更新参考曲线与力矩限幅线
        self.ref_curve.setData(t, res.setpoint_deg)
        tau_lim_mnm = p.torque_limit_nm * 1e3
        self.tau_pos_line.setPos(tau_lim_mnm)
        self.tau_neg_line.setPos(-tau_lim_mnm)

        # 更新故障时间窗阴影与顶部保护横幅
        if p.fault_mode != "none":
            f0 = p.fault_start_s
            f1 = p.fault_start_s + p.fault_duration_s
            for reg in self._fault_regions:
                reg.setRegion([f0, f1])
                reg.setVisible(True)
            cf_m = res.metrics["cf"]
            if cf_m.fault_latched and cf_m.fault_trip_time_s is not None:
                fname = FAULT_MODE_LABELS[p.fault_mode]
                n_frames = (
                    max(1, int(round(p.fault_detect_s / p.dt_ctrl_s)))
                    if p.fault_mode == "dropout"
                    else max(2, int(round(p.fault_detect_s / p.dt_ctrl_s)))
                )
                self.fault_banner.setText(
                    f"⚠ 教学安全保护已锁存（{fname} 连续 {n_frames} 帧 @ t={cf_m.fault_trip_time_s:.2f} s，纯仿真注入逻辑）："
                    f"传感分支输出已停用（0 mN·m），t={f1:.2f} s 故障结束后绝不自动恢复！"
                )
            else:
                self.fault_banner.setText(
                    f"ℹ 已启用{FAULT_MODE_LABELS[p.fault_mode]}注入（t={f0:.2f}~{f1:.2f} s），"
                    f"当前检测阈值 {p.fault_detect_s:.2f} s 尚未触发保护锁存。"
                )
            self.fault_banner.setVisible(True)
        else:
            for reg in self._fault_regions:
                reg.setVisible(False)
            self.fault_banner.setVisible(False)

        # 更新各独立分支三条曲线
        for key in BRANCH_KEYS:
            tr = res.branches[key]
            self.true_curves[key].setData(t, tr.theta_true_deg)
            if self._show_est_error_mode:
                self.est_curves[key].setData(t, tr.theta_est_deg - tr.theta_true_deg)
            else:
                self.est_curves[key].setData(t, tr.theta_est_deg)
            self.torque_curves[key].setData(t, tr.torque_sat_mnm)

        self._apply_curve_visibility()

        if auto_range and len(t) > 1:
            self.true_plot.setXRange(float(t[0]), float(t[-1]), padding=0.01)
            self.true_plot.enableAutoRange(axis="y")
            self.est_plot.enableAutoRange(axis="y")
            self.torque_plot.setYRange(-tau_lim_mnm * 1.15, tau_lim_mnm * 1.15, padding=0.02)

        self._update_metrics_table(res)

    def _update_metrics_table(self, res: ClosedLoopRunResult) -> None:
        bold_font = QFont(self.font())
        bold_font.setBold(True)

        for row_idx, key in enumerate(BRANCH_KEYS):
            m = res.metrics[key]
            ov_txt = f"{m.overshoot_pct:.1f}" if m.overshoot_pct is not None else "—"
            ts_txt = f"{m.settling_time_s:.2f}" if m.settling_time_s is not None else "—"
            cells = [
                m.label,
                f"{m.tracking_rmse_deg:.3f}",
                f"{m.est_rmse_deg:.3f}",
                f"{m.end_tracking_error_deg:+.3f}",
                f"{m.saturation_ratio_pct:.1f}",
                ov_txt,
                ts_txt,
                m.status_text,
            ]
            for col_idx, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setTextAlignment(
                    Qt.AlignLeft | Qt.AlignVCenter
                    if col_idx in (0, 7)
                    else Qt.AlignRight | Qt.AlignVCenter
                )
                if col_idx == 0:
                    item.setForeground(QColor(BRANCH_COLORS[key]))
                    item.setFont(bold_font)
                elif col_idx == 7:
                    if m.fault_latched:
                        item.setForeground(QColor("#FCA5A5"))
                        item.setFont(bold_font)
                    elif m.status_code in ("STABLE", "IDEAL"):
                        item.setForeground(QColor("#34D399"))
                    elif m.status_code == "OSCILLATING":
                        item.setForeground(QColor("#FBBF24"))
                    else:
                        item.setForeground(QColor("#CBD5E1"))
                self.metrics_table.setItem(row_idx, col_idx, item)

    def metrics_table_texts(self) -> dict[str, dict[str, str]]:
        """供自动化测试核验 GUI 指标表读数与内存计算结果严格一致。"""
        out: dict[str, dict[str, str]] = {}
        for row_idx, key in enumerate(BRANCH_KEYS):
            out[key] = {
                "label": self.metrics_table.item(row_idx, 0).text(),
                "tracking_rmse": self.metrics_table.item(row_idx, 1).text(),
                "est_rmse": self.metrics_table.item(row_idx, 2).text(),
                "end_err": self.metrics_table.item(row_idx, 3).text(),
                "sat_ratio": self.metrics_table.item(row_idx, 4).text(),
                "overshoot": self.metrics_table.item(row_idx, 5).text(),
                "settling": self.metrics_table.item(row_idx, 6).text(),
                "status": self.metrics_table.item(row_idx, 7).text(),
            }
        return out

    # --- CSV 导出 ---

    def export_csv_to_file(self, file_path: Path | str) -> Path:
        return self.experiment.export_csv(file_path)

    def export_csv_dialog(self) -> None:
        default_dir = Path(__file__).resolve().parent.parent / "exports"
        default_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_file = default_dir / f"closed_loop_v07_{stamp}.csv"

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "导出 V0.7 闭环对比实验数据 (CSV)",
            str(default_file),
            "CSV 文件 (*.csv)",
        )
        if not file_path:
            return
        saved = self.export_csv_to_file(file_path)
        n_rows = len(self.experiment.result.t_s)
        QMessageBox.information(
            self,
            "导出成功",
            f"已成功导出 {n_rows} 行多分支闭环仿真数据至：\n{saved}",
        )
