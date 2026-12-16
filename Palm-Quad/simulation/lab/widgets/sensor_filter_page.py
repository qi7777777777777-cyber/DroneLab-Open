"""
Palm Quad Lab — V0.5 传感器噪声、漂移与滤波算法教学实验工作页。

布局设计（兼容 1280×720 与 1440×860 高 DPI）：
- 顶部条：纯软件模拟声明徽章、一键教学预设选择、重新生成、换种子、恢复预设、导出 CSV
- 主体左右分栏（QSplitter）：
  - 左侧：观察提示卡片 + 曲线开关栏 + PyQtGraph 上下联动双图（倾角对比 + 估计误差）+ 同条件量化对比表
  - 右侧滚动区：滤波参数（同采样即时重算）+ 传感器噪声/零偏/游走/种子/采样率 + 真值轨迹设置
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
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
    QSlider,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from sensor_filter_lab import (
    ESTIMATOR_KEYS,
    ESTIMATOR_LABELS,
    FilterParams,
    FilterRunResult,
    SensorFilterExperiment,
    SensorFilterPreset,
    SensorSimParams,
    TRAJECTORY_LABELS,
    build_sensor_filter_presets,
)
from widgets.control_panel import SliderSpinRow


CURVE_COLORS: dict[str, str] = {
    "true": "#F8FAFC",
    "acc": "#60A5FA",
    "gyro_int": "#F59E0B",
    "ma": "#10B981",
    "lpf": "#A78BFA",
    "cf": "#22D3EE",
}

CURVE_NAMES: dict[str, str] = {
    "true": "--- 真值 θ_true",
    "acc": "加速度计原始",
    "gyro_int": "陀螺积分",
    "ma": "滑动平均 MA",
    "lpf": "一阶低通 LPF",
    "cf": "互补滤波 CF",
}


class IntSliderSpinRow(QWidget):
    """双向同步的整数“标签 + 滑块 + SpinBox”复合控件。"""

    valueChanged = Signal(int)

    def __init__(
        self,
        title: str,
        unit: str,
        tooltip: str,
        min_val: int,
        max_val: int,
        initial: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._min = int(min_val)
        self._max = int(max_val)
        self._syncing = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(2)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel(f"{title} ({unit})" if unit else title)
        lbl.setToolTip(tooltip)
        lbl.setStyleSheet("color: #CBD5E1; font-size: 11px;")
        top.addWidget(lbl)
        top.addStretch(1)

        self.spin = QSpinBox()
        self.spin.setRange(self._min, self._max)
        self.spin.setFixedWidth(86)
        self.spin.setToolTip(tooltip)
        top.addWidget(self.spin)
        layout.addLayout(top)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(self._min, self._max)
        self.slider.setToolTip(tooltip)
        layout.addWidget(self.slider)

        self.spin.valueChanged.connect(self._on_spin_changed)
        self.slider.valueChanged.connect(self._on_slider_changed)
        self.set_value(initial, emit=False)

    def value(self) -> int:
        return int(self.spin.value())

    def set_value(self, val: int, emit: bool = False) -> None:
        clamped = max(self._min, min(self._max, int(val)))
        self._syncing = True
        try:
            self.spin.setValue(clamped)
            self.slider.setValue(clamped)
        finally:
            self._syncing = False
        if emit:
            self.valueChanged.emit(clamped)

    def _on_spin_changed(self, val: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self.slider.setValue(val)
        finally:
            self._syncing = False
        self.valueChanged.emit(int(val))

    def _on_slider_changed(self, val: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self.spin.setValue(val)
        finally:
            self._syncing = False
        self.valueChanged.emit(int(val))


class SensorFilterPage(QWidget):
    """V0.5 传感器噪声、漂移与滤波算法教学实验独立工作页。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        pg.setConfigOptions(antialias=True, background="#111827", foreground="#CBD5E1")

        self.presets: list[SensorFilterPreset] = build_sensor_filter_presets()
        self._active_preset_index: int = 3  # 默认加载“4. 互补融合（噪声+漂移下的正弦运动）”直观展示全貌
        default_preset = self.presets[self._active_preset_index]
        self.experiment = SensorFilterExperiment(
            sim_params=default_preset.sim_params,
            filter_params=default_preset.filter_params,
        )
        self._syncing_controls: bool = False

        self._build_ui()
        self._connect_signals()
        self._sync_controls_from_experiment()
        self._update_tip_text(default_preset.observation_tip)
        self._render_result(auto_range=True)

    # --- 页面构建 ---

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        # 1. 顶部工具栏
        top_card = QFrame()
        top_card.setObjectName("CardFrame")
        top_lay = QHBoxLayout(top_card)
        top_lay.setContentsMargins(12, 6, 12, 6)
        top_lay.setSpacing(8)

        self.lbl_sim_badge = QLabel("纯软件模拟 · 单轴倾角滤波实验")
        self.lbl_sim_badge.setStyleSheet(
            "background-color:#1E1B4B; color:#C4B5FD; border:1px solid #6366F1; "
            "border-radius:10px; padding:3px 10px; font-size:11px; font-weight:700;"
        )
        top_lay.addWidget(self.lbl_sim_badge)

        lbl_pre = QLabel("教学预设:")
        lbl_pre.setObjectName("MutedHint")
        top_lay.addWidget(lbl_pre)

        self.combo_preset = QComboBox()
        self.combo_preset.setMinimumWidth(235)
        for p in self.presets:
            self.combo_preset.addItem(p.title, p.preset_id)
        self.combo_preset.setCurrentIndex(self._active_preset_index)
        top_lay.addWidget(self.combo_preset)

        self.btn_recompute = QPushButton("↻ 重新生成")
        self.btn_recompute.setToolTip("按当前轨迹、传感器参数与随机种子重新生成采样并计算")
        top_lay.addWidget(self.btn_recompute)

        self.btn_next_seed = QPushButton("换种子 (+1)")
        self.btn_next_seed.setToolTip("随机种子加 1 并重新采样，观察不同随机实现下的稳定性")
        top_lay.addWidget(self.btn_next_seed)

        self.btn_restore_preset = QPushButton("↺ 恢复预设")
        self.btn_restore_preset.setToolTip("恢复当前选中教学预设的默认传感器与滤波参数")
        top_lay.addWidget(self.btn_restore_preset)

        top_lay.addStretch(1)

        self.lbl_sample_info = QLabel("100 Hz | dt=10.0 ms | 1001 点")
        self.lbl_sample_info.setObjectName("MutedHint")
        top_lay.addWidget(self.lbl_sample_info)

        self.btn_export_csv = QPushButton("导出 CSV")
        self.btn_export_csv.setObjectName("PrimaryButton")
        self.btn_export_csv.setToolTip("导出含时间、真值、原始传感、各滤波器输出及误差的 CSV 文件")
        top_lay.addWidget(self.btn_export_csv)

        root.addWidget(top_card)

        # 2. 中部左右分栏
        self.main_splitter = QSplitter(Qt.Horizontal)

        # --- 左侧：提示条 + 曲线开关 + 双图 + 量化对比表 ---
        left_w = QWidget()
        left_v = QVBoxLayout(left_w)
        left_v.setContentsMargins(0, 0, 0, 0)
        left_v.setSpacing(6)

        # 观察提示卡片
        tip_frame = QFrame()
        tip_frame.setStyleSheet(
            "QFrame { background-color:#132032; border:1px solid #263B57; "
            "border-left:3px solid #22D3EE; border-radius:6px; }"
        )
        tip_lay = QHBoxLayout(tip_frame)
        tip_lay.setContentsMargins(10, 5, 10, 5)
        self.lbl_observation_tip = QLabel()
        self.lbl_observation_tip.setWordWrap(True)
        self.lbl_observation_tip.setStyleSheet("color:#CBD5E1; font-size:11px; border:none; background:transparent;")
        tip_lay.addWidget(self.lbl_observation_tip)
        left_v.addWidget(tip_frame)

        # 曲线显隐与视图控制卡片
        plot_card = QFrame()
        plot_card.setObjectName("CardFrame")
        plot_v = QVBoxLayout(plot_card)
        plot_v.setContentsMargins(8, 6, 8, 6)
        plot_v.setSpacing(4)

        toggle_row = QHBoxLayout()
        toggle_row.setSpacing(10)
        self.curve_checks: dict[str, QCheckBox] = {}
        for key in ("true", "acc", "gyro_int", "ma", "lpf", "cf"):
            chk = QCheckBox(CURVE_NAMES[key])
            chk.setChecked(True)
            chk.setStyleSheet(f"QCheckBox {{ color: {CURVE_COLORS[key]}; font-size: 11px; font-weight: 600; }}")
            self.curve_checks[key] = chk
            toggle_row.addWidget(chk)

        toggle_row.addStretch(1)
        self.btn_auto_range = QPushButton("自适应缩放")
        self.btn_auto_range.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        toggle_row.addWidget(self.btn_auto_range)
        plot_v.addLayout(toggle_row)

        # 上下联动双图
        self.plot_splitter = QSplitter(Qt.Vertical)

        self.angle_plot = pg.PlotWidget()
        self.angle_plot.setTitle("单轴倾角对比（纯模拟，非固件实测）", color="#E2E8F0", size="10pt")
        self.angle_plot.setLabel("left", "角度", units="°")
        self.angle_plot.setLabel("bottom", "时间", units="s")
        self.angle_plot.showGrid(x=True, y=True, alpha=0.22)
        self.angle_plot.setMenuEnabled(False)

        self.error_plot = pg.PlotWidget()
        self.error_plot.setTitle("估计误差（估计 − 真值）", color="#CBD5E1", size="9.5pt")
        self.error_plot.setLabel("left", "误差", units="°")
        self.error_plot.setLabel("bottom", "时间", units="s")
        self.error_plot.showGrid(x=True, y=True, alpha=0.22)
        self.error_plot.setMenuEnabled(False)
        self.error_plot.setXLink(self.angle_plot)
        self.error_plot.addItem(
            pg.InfiniteLine(pos=0.0, angle=0, pen=pg.mkPen("#475569", width=1, style=Qt.DashLine))
        )

        # 创建各条曲线对象
        self.angle_curves: dict[str, pg.PlotDataItem] = {}
        self.error_curves: dict[str, pg.PlotDataItem] = {}

        pen_specs: dict[str, pg.QtGui.QPen] = {
            "true": pg.mkPen(CURVE_COLORS["true"], width=1.8, style=Qt.DashLine),
            "acc": pg.mkPen(QColor(96, 165, 250, 155), width=1.1),
            "gyro_int": pg.mkPen(CURVE_COLORS["gyro_int"], width=1.6),
            "ma": pg.mkPen(CURVE_COLORS["ma"], width=1.8),
            "lpf": pg.mkPen(CURVE_COLORS["lpf"], width=1.8),
            "cf": pg.mkPen(CURVE_COLORS["cf"], width=2.3),
        }
        for key in ("true", "acc", "gyro_int", "ma", "lpf", "cf"):
            self.angle_curves[key] = self.angle_plot.plot(name=CURVE_NAMES[key], pen=pen_specs[key])
            if key != "true":
                self.error_curves[key] = self.error_plot.plot(pen=pen_specs[key])

        self.plot_splitter.addWidget(self.angle_plot)
        self.plot_splitter.addWidget(self.error_plot)
        self.plot_splitter.setStretchFactor(0, 62)
        self.plot_splitter.setStretchFactor(1, 38)
        self.plot_splitter.setSizes([280, 170])
        plot_v.addWidget(self.plot_splitter, stretch=1)
        left_v.addWidget(plot_card, stretch=1)

        # 同条件量化对比表卡片
        metrics_card = QFrame()
        metrics_card.setObjectName("CardFrame")
        m_lay = QVBoxLayout(metrics_card)
        m_lay.setContentsMargins(8, 6, 8, 6)
        m_lay.setSpacing(4)

        self.metrics_table = QTableWidget(len(ESTIMATOR_KEYS), 5)
        self.metrics_table.setHorizontalHeaderLabels(
            ["估计算法", "角度 RMSE (°)", "最大误差 (°)", "末端误差/漂移 (°)", "响应滞后 (ms)"]
        )
        self.metrics_table.verticalHeader().setVisible(False)
        self.metrics_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.metrics_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.metrics_table.setFocusPolicy(Qt.NoFocus)
        self.metrics_table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.metrics_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.metrics_table.setStyleSheet(
            "QTableWidget { background-color:#0F172A; color:#E2E8F0; gridline-color:#243247; "
            "border:1px solid #26354B; border-radius:4px; font-size:11px; }"
            "QHeaderView::section { background-color:#162030; color:#93C5FD; border:none; "
            "border-bottom:1px solid #26354B; padding:4px 6px; font-weight:600; font-size:11px; }"
        )
        hh = self.metrics_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 5):
            hh.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        row_h = 23
        for r in range(len(ESTIMATOR_KEYS)):
            self.metrics_table.setRowHeight(r, row_h)
        self.metrics_table.setFixedHeight(27 + row_h * len(ESTIMATOR_KEYS) + 4)
        m_lay.addWidget(self.metrics_table)

        lbl_note = QLabel(
            "假设：陀螺积分从已知初角对齐（隔离漂移），滤波器仅用当前/历史观测。"
            "RMSE 为全时段均方根误差；末端误差 = θ_est(T)−θ_true(T)；"
            "滞后按同口径 50% 过点/基波相位，无定义显示 —。"
        )
        lbl_note.setObjectName("MutedHint")
        lbl_note.setWordWrap(True)
        m_lay.addWidget(lbl_note)

        left_v.addWidget(metrics_card)

        # --- 右侧：参数调节滚动面板 ---
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setMinimumWidth(345)
        right_scroll.setMaximumWidth(420)

        right_inner = QWidget()
        right_v = QVBoxLayout(right_inner)
        right_v.setContentsMargins(2, 0, 6, 4)
        right_v.setSpacing(8)

        # 分组 1：滤波算法参数（同采样即时重算）
        grp_filter = QGroupBox("滤波算法参数（同采样即时重算）")
        gf_lay = QVBoxLayout(grp_filter)
        gf_lay.setContentsMargins(10, 10, 10, 8)
        gf_lay.setSpacing(4)

        self.row_ma_window = IntSliderSpinRow(
            title="滑动平均窗口 N",
            unit="点",
            tooltip="因果滑动平均窗口长度 N（仅使用当前及历史采样，越大越平滑但滞后越大）",
            min_val=1,
            max_val=200,
            initial=15,
        )
        gf_lay.addWidget(self.row_ma_window)
        self.lbl_ma_hint = QLabel("等效窗口时长 = 150 ms")
        self.lbl_ma_hint.setObjectName("MutedHint")
        gf_lay.addWidget(self.lbl_ma_hint)

        self.row_lpf_cutoff = SliderSpinRow(
            title="一阶低通截止频率 fc",
            unit="Hz",
            tooltip="一阶指数低通截止频率（越低越平滑但动态滞后越大）",
            min_val=0.10,
            max_val=25.00,
            step=0.10,
            decimals=2,
            initial=2.00,
        )
        gf_lay.addWidget(self.row_lpf_cutoff)
        self.lbl_lpf_hint = QLabel("等效平滑系数 α = 0.112")
        self.lbl_lpf_hint.setObjectName("MutedHint")
        gf_lay.addWidget(self.lbl_lpf_hint)

        self.row_cf_alpha = SliderSpinRow(
            title="互补滤波陀螺权重 α",
            unit="",
            tooltip="θ[k] = α(θ[k-1]+ω·dt) + (1-α)·θ_acc；越接近 1 越信任陀螺，抗噪强但零偏稳态偏差 b·τ 越大",
            min_val=0.000,
            max_val=0.999,
            step=0.005,
            decimals=3,
            initial=0.980,
        )
        gf_lay.addWidget(self.row_cf_alpha)
        self.lbl_cf_hint = QLabel("融合时间常数 τ = 0.49 s")
        self.lbl_cf_hint.setObjectName("MutedHint")
        gf_lay.addWidget(self.lbl_cf_hint)

        right_v.addWidget(grp_filter)

        # 分组 2：传感器噪声、零偏与随机游走
        grp_sensor = QGroupBox("传感器误差建模（修改后重新采样）")
        gs_lay = QVBoxLayout(grp_sensor)
        gs_lay.setContentsMargins(10, 10, 10, 8)
        gs_lay.setSpacing(4)

        self.row_acc_noise = SliderSpinRow(
            title="加速度计噪声 σ_acc",
            unit="°",
            tooltip="加速度计等效倾角高斯测量噪声标准差（0 表示理想无噪）",
            min_val=0.00,
            max_val=10.00,
            step=0.10,
            decimals=2,
            initial=2.00,
        )
        gs_lay.addWidget(self.row_acc_noise)

        self.row_gyro_noise = SliderSpinRow(
            title="陀螺角速度噪声 σ_gyro",
            unit="°/s",
            tooltip="陀螺仪角速度高频白噪声标准差（0 表示无白噪声）",
            min_val=0.00,
            max_val=10.00,
            step=0.10,
            decimals=2,
            initial=0.40,
        )
        gs_lay.addWidget(self.row_gyro_noise)

        self.row_gyro_bias = SliderSpinRow(
            title="陀螺固定零偏 bias",
            unit="°/s",
            tooltip="恒定角速度零偏（可正可负），纯恒偏积分误差约为 bias × t",
            min_val=-10.00,
            max_val=10.00,
            step=0.10,
            decimals=2,
            initial=0.00,
        )
        gs_lay.addWidget(self.row_gyro_bias)

        self.row_gyro_rw = SliderSpinRow(
            title="陀螺慢变游走 σ_rw",
            unit="°/s/√s",
            tooltip="陀螺零偏随时间缓慢随机游走的强度（0 表示无慢变漂移）",
            min_val=0.00,
            max_val=2.00,
            step=0.05,
            decimals=2,
            initial=0.00,
        )
        gs_lay.addWidget(self.row_gyro_rw)

        grid_s = QGridLayout()
        grid_s.setContentsMargins(0, 4, 0, 0)
        grid_s.setHorizontalSpacing(6)
        grid_s.setVerticalSpacing(4)

        lbl_seed = QLabel("随机种子")
        lbl_seed.setObjectName("MutedHint")
        self.spin_seed = QSpinBox()
        self.spin_seed.setRange(0, 2_147_483_647)
        self.spin_seed.setToolTip("固定随机种子，确保同一组参数每次生成完全一致的噪声序列")

        lbl_fs = QLabel("采样率 (Hz)")
        lbl_fs.setObjectName("MutedHint")
        self.spin_fs = QDoubleSpinBox()
        self.spin_fs.setRange(10.0, 500.0)
        self.spin_fs.setSingleStep(10.0)
        self.spin_fs.setDecimals(0)
        self.spin_fs.setToolTip("离散采样频率，默认 100 Hz (dt = 10 ms)")

        lbl_dur = QLabel("时长 (s)")
        lbl_dur.setObjectName("MutedHint")
        self.spin_duration = QDoubleSpinBox()
        self.spin_duration.setRange(2.0, 30.0)
        self.spin_duration.setSingleStep(1.0)
        self.spin_duration.setDecimals(1)
        self.spin_duration.setToolTip("单次实验总时长 (s)")

        grid_s.addWidget(lbl_seed, 0, 0)
        grid_s.addWidget(self.spin_seed, 0, 1)
        grid_s.addWidget(lbl_fs, 1, 0)
        grid_s.addWidget(self.spin_fs, 1, 1)
        grid_s.addWidget(lbl_dur, 2, 0)
        grid_s.addWidget(self.spin_duration, 2, 1)
        gs_lay.addLayout(grid_s)

        right_v.addWidget(grp_sensor)

        # 分组 3：真值轨迹设置
        grp_traj = QGroupBox("真值轨迹（仅用于生成与评估）")
        gt_lay = QVBoxLayout(grp_traj)
        gt_lay.setContentsMargins(10, 10, 10, 8)
        gt_lay.setSpacing(4)

        traj_row = QHBoxLayout()
        lbl_tr = QLabel("轨迹类型:")
        lbl_tr.setStyleSheet("color:#CBD5E1; font-size:11px;")
        self.combo_trajectory = QComboBox()
        for key, label in TRAJECTORY_LABELS.items():
            self.combo_trajectory.addItem(label, key)
        traj_row.addWidget(lbl_tr)
        traj_row.addWidget(self.combo_trajectory, stretch=1)
        gt_lay.addLayout(traj_row)

        self.row_amplitude = SliderSpinRow(
            title="幅值 / 静态角",
            unit="°",
            tooltip="静止轨迹为静态倾角；阶跃/正弦轨迹为目标幅值",
            min_val=-60.0,
            max_val=60.0,
            step=1.0,
            decimals=1,
            initial=20.0,
        )
        gt_lay.addWidget(self.row_amplitude)

        self.row_sine_freq = SliderSpinRow(
            title="正弦频率",
            unit="Hz",
            tooltip="仅正弦摆动轨迹有效",
            min_val=0.10,
            max_val=3.00,
            step=0.05,
            decimals=2,
            initial=0.50,
        )
        gt_lay.addWidget(self.row_sine_freq)

        self.row_step_rise = SliderSpinRow(
            title="平滑阶跃过渡",
            unit="s",
            tooltip="仅平滑阶跃轨迹有效，控制上升段柔和程度（受当前总时长与起跳时刻约束）",
            min_val=0.05,
            max_val=2.00,
            step=0.05,
            decimals=2,
            initial=0.40,
        )
        gt_lay.addWidget(self.row_step_rise)

        self.lbl_step_range_hint = QLabel("")
        self.lbl_step_range_hint.setObjectName("MutedHint")
        self.lbl_step_range_hint.setWordWrap(True)
        gt_lay.addWidget(self.lbl_step_range_hint)

        right_v.addWidget(grp_traj)
        right_v.addStretch(1)

        right_scroll.setWidget(right_inner)

        self.main_splitter.addWidget(left_w)
        self.main_splitter.addWidget(right_scroll)
        self.main_splitter.setStretchFactor(0, 1)
        self.main_splitter.setStretchFactor(1, 0)
        self.main_splitter.setSizes([1000, 380])
        root.addWidget(self.main_splitter, stretch=1)

    # --- 信号绑定 ---

    def _connect_signals(self) -> None:
        self.combo_preset.currentIndexChanged.connect(self.load_preset)
        self.btn_recompute.clicked.connect(self.recompute)
        self.btn_next_seed.clicked.connect(self.next_seed_and_recompute)
        self.btn_restore_preset.clicked.connect(self.restore_current_preset)
        self.btn_export_csv.clicked.connect(self.export_csv_dialog)
        self.btn_auto_range.clicked.connect(self._auto_range_plots)

        for key, chk in self.curve_checks.items():
            chk.toggled.connect(lambda checked, k=key: self.set_curve_visible(k, checked))

        # 滤波参数变化 -> 同采样即时重算（绝不重新生成传感器采样）
        self.row_ma_window.valueChanged.connect(self._on_filter_param_changed)
        self.row_lpf_cutoff.valueChanged.connect(self._on_filter_param_changed)
        self.row_cf_alpha.valueChanged.connect(self._on_filter_param_changed)

        # 传感器 / 轨迹参数变化 -> 仅更新变更字段，保留其余期望参数并同步实际生效显示
        self.row_acc_noise.valueChanged.connect(lambda v: self._update_sim_field(acc_noise_std_deg=v))
        self.row_gyro_noise.valueChanged.connect(lambda v: self._update_sim_field(gyro_noise_std_deg_s=v))
        self.row_gyro_bias.valueChanged.connect(lambda v: self._update_sim_field(gyro_bias_deg_s=v))
        self.row_gyro_rw.valueChanged.connect(lambda v: self._update_sim_field(gyro_rw_std_deg_s_sqrt_s=v))
        self.spin_seed.valueChanged.connect(lambda v: self._update_sim_field(random_seed=int(v)))
        self.spin_fs.valueChanged.connect(lambda v: self._update_sim_field(sample_rate_hz=float(v)))
        self.spin_duration.valueChanged.connect(lambda v: self._update_sim_field(duration_s=float(v)))
        self.combo_trajectory.currentIndexChanged.connect(self._on_trajectory_changed)
        self.row_amplitude.valueChanged.connect(lambda v: self._update_sim_field(amplitude_deg=v))
        self.row_sine_freq.valueChanged.connect(lambda v: self._update_sim_field(sine_freq_hz=v))
        self.row_step_rise.valueChanged.connect(lambda v: self._update_sim_field(step_rise_s=v))

    # --- 对外公共 API ---

    def load_preset(self, index: int) -> None:
        if not (0 <= index < len(self.presets)):
            return
        self._active_preset_index = index
        preset = self.presets[index]
        self.experiment.load_preset(preset)
        self._sync_controls_from_experiment()
        self._update_tip_text(preset.observation_tip)
        self._render_result(auto_range=True)

    def restore_current_preset(self) -> None:
        self.load_preset(self._active_preset_index)

    def recompute(self) -> None:
        self.experiment.regenerate()
        self._render_result(auto_range=True)

    def next_seed_and_recompute(self) -> None:
        next_seed = (self.experiment.sim_params.random_seed + 1) % 2_147_483_647
        self.spin_seed.setValue(next_seed)

    def set_curve_visible(self, key: str, visible: bool) -> None:
        if key in self.curve_checks and self.curve_checks[key].isChecked() != visible:
            self.curve_checks[key].blockSignals(True)
            self.curve_checks[key].setChecked(visible)
            self.curve_checks[key].blockSignals(False)
        if key in self.angle_curves:
            self.angle_curves[key].setVisible(visible)
        if key in self.error_curves:
            self.error_curves[key].setVisible(visible)

    def export_csv_to_file(self, file_path: Path | str) -> Path:
        return self.experiment.export_csv(file_path)

    def export_csv_dialog(self) -> None:
        default_dir = Path(__file__).resolve().parent.parent / "exports"
        default_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        preset_id = self.presets[self._active_preset_index].preset_id
        default_file = default_dir / f"sensor_filter_{preset_id}_{stamp}.csv"

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "导出传感器与滤波实验 CSV",
            str(default_file),
            "CSV 文件 (*.csv)",
        )
        if not file_path:
            return
        try:
            saved = self.export_csv_to_file(file_path)
        except OSError as exc:
            QMessageBox.warning(self, "导出失败", f"无法写入 CSV 文件：\n{exc}")
            return
        QMessageBox.information(
            self,
            "导出成功",
            f"已导出 {len(self.experiment.dataset.t_s)} 行实验数据：\n{saved}",
        )

    def metrics_table_texts(self) -> dict[str, dict[str, str]]:
        """返回界面指标表当前显示文本（供自动化核验与计算结果一致性）。"""
        out: dict[str, dict[str, str]] = {}
        for r, key in enumerate(ESTIMATOR_KEYS):
            out[key] = {
                "label": self.metrics_table.item(r, 0).text() if self.metrics_table.item(r, 0) else "",
                "rmse": self.metrics_table.item(r, 1).text() if self.metrics_table.item(r, 1) else "",
                "max_abs": self.metrics_table.item(r, 2).text() if self.metrics_table.item(r, 2) else "",
                "end_err": self.metrics_table.item(r, 3).text() if self.metrics_table.item(r, 3) else "",
                "lag": self.metrics_table.item(r, 4).text() if self.metrics_table.item(r, 4) else "",
            }
        return out

    # --- 内部同步与渲染 ---

    def _sync_controls_from_experiment(self) -> None:
        sp = self.experiment.sim_params
        fp = self.experiment.filter_params
        self._syncing_controls = True
        try:
            if self.combo_preset.currentIndex() != self._active_preset_index:
                self.combo_preset.setCurrentIndex(self._active_preset_index)
            self.row_ma_window.set_value(fp.ma_window, emit=False)
            self.row_lpf_cutoff.set_value(fp.lpf_cutoff_hz, emit=False)
            self.row_cf_alpha.set_value(fp.cf_alpha, emit=False)

            self.row_acc_noise.set_value(sp.acc_noise_std_deg, emit=False)
            self.row_gyro_noise.set_value(sp.gyro_noise_std_deg_s, emit=False)
            self.row_gyro_bias.set_value(sp.gyro_bias_deg_s, emit=False)
            self.row_gyro_rw.set_value(sp.gyro_rw_std_deg_s_sqrt_s, emit=False)
            self.spin_seed.setValue(sp.random_seed)
            self.spin_fs.setValue(sp.sample_rate_hz)
            self.spin_duration.setValue(sp.duration_s)

            traj_idx = self.combo_trajectory.findData(sp.trajectory)
            if traj_idx >= 0:
                self.combo_trajectory.setCurrentIndex(traj_idx)
            self.row_amplitude.set_value(sp.amplitude_deg, emit=False)
            self.row_sine_freq.set_value(sp.sine_freq_hz, emit=False)
            self.row_step_rise.set_value(sp.step_rise_s, emit=False)
        finally:
            self._syncing_controls = False
        self._update_trajectory_control_states()

    def _update_trajectory_control_states(self) -> None:
        traj = self.combo_trajectory.currentData()
        self.row_sine_freq.set_enabled_state(traj == "sine")
        self.row_step_rise.set_enabled_state(traj == "smooth_step")
        self._update_step_range_hint()

    def _update_step_range_hint(self) -> None:
        eff = self.experiment.sim_params
        req = self.experiment.requested_sim_params
        if eff.trajectory not in ("step", "smooth_step"):
            self.lbl_step_range_hint.setVisible(False)
            return
        self.lbl_step_range_hint.setVisible(True)
        rise_max = eff.effective_step_rise_max()
        parts = [f"起跳 {eff.step_time_s:.2f} s"]
        if abs(eff.step_time_s - req.step_time_s) > 1e-6:
            parts[0] += f"（受时长限制，原设 {req.step_time_s:.2f} s）"
        if eff.trajectory == "smooth_step":
            rise_txt = f"有效过渡上限 {rise_max:.2f} s"
            if abs(eff.step_rise_s - req.step_rise_s) > 1e-6:
                rise_txt += f"（已按上限生效，原设 {req.step_rise_s:.2f} s）"
            parts.append(rise_txt)
        self.lbl_step_range_hint.setText(" · ".join(parts))

    def _update_tip_text(self, text: str) -> None:
        self.lbl_observation_tip.setText(text)

    def _on_filter_param_changed(self, *_args) -> None:
        if self._syncing_controls:
            return
        self.experiment.update_filter_params(
            ma_window=self.row_ma_window.value(),
            lpf_cutoff_hz=self.row_lpf_cutoff.value(),
            cf_alpha=self.row_cf_alpha.value(),
        )
        self._render_result(auto_range=False)

    def _on_trajectory_changed(self, *_args) -> None:
        if self._syncing_controls:
            return
        traj = str(self.combo_trajectory.currentData() or "stationary")
        self._update_sim_field(trajectory=traj)

    def _update_sim_field(self, **kwargs) -> None:
        if self._syncing_controls:
            return
        self.experiment.update_sim_params(**kwargs)
        # 始终把实际生效参数同步回控件显示（避免短时长下界面显示与实际生效值脱节）
        self._sync_controls_from_experiment()
        self._render_result(auto_range=True)

    def _auto_range_plots(self) -> None:
        self.angle_plot.enableAutoRange(axis="xy", enable=True)
        self.error_plot.enableAutoRange(axis="xy", enable=True)

    def _render_result(self, auto_range: bool = False) -> None:
        res: FilterRunResult = self.experiment.result
        ds = res.dataset
        fp = res.filter_params
        t = ds.t_s

        # 更新顶部采样信息与滤波衍生参数提示
        self.lbl_sample_info.setText(
            f"{ds.sim_params.sample_rate_hz:.0f} Hz | dt={ds.dt_s * 1000.0:.1f} ms | "
            f"{len(t)} 点 | 种子 {ds.sim_params.random_seed}"
        )
        self.lbl_ma_hint.setText(f"等效窗口时长 = {fp.ma_window * ds.dt_s * 1000.0:.0f} ms")
        lpf_a = fp.lpf_alpha(ds.dt_s)
        self.lbl_lpf_hint.setText(f"等效平滑系数 α = {lpf_a:.3f} (τ = {1.0 / (2.0 * np.pi * fp.lpf_cutoff_hz):.3f} s)")
        cf_tau = fp.cf_time_constant_s(ds.dt_s)
        tau_txt = f"{cf_tau:.2f} s" if np.isfinite(cf_tau) else "∞"
        self.lbl_cf_hint.setText(f"融合时间常数 τ = {tau_txt}（纯恒偏稳态偏差 ≈ b·τ）")

        # 更新主图与误差图
        self.angle_curves["true"].setData(t, ds.theta_true_deg)
        for key in ESTIMATOR_KEYS:
            self.angle_curves[key].setData(t, res.estimates[key])
            self.error_curves[key].setData(t, res.errors[key])

        if auto_range:
            self._auto_range_plots()

        # 更新量化指标表（标记 RMSE 最低者为亮青加粗）
        best_rmse = min(m.rmse_deg for m in res.metrics.values())
        mono_font = QFont("Consolas", 9)

        for row, key in enumerate(ESTIMATOR_KEYS):
            m = res.metrics[key]
            lag_txt = f"{m.lag_ms:+.1f}" if m.lag_ms is not None else "—"
            row_vals = [
                m.label,
                f"{m.rmse_deg:.3f}",
                f"{m.max_abs_error_deg:.3f}",
                f"{m.end_error_deg:+.3f}",
                lag_txt,
            ]
            for col, text in enumerate(row_vals):
                item = QTableWidgetItem(text)
                if col == 0:
                    item.setForeground(QColor(CURVE_COLORS[key]))
                    item.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
                else:
                    item.setFont(mono_font)
                    item.setTextAlignment(Qt.AlignVCenter | Qt.AlignRight)
                    if col == 1 and abs(m.rmse_deg - best_rmse) < 1e-12:
                        item.setForeground(QColor("#22D3EE"))
                        f_bold = QFont(mono_font)
                        f_bold.setBold(True)
                        item.setFont(f_bold)
                self.metrics_table.setItem(row, col, item)
