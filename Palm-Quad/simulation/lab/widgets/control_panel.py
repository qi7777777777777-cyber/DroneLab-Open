"""
右侧专业控制与教学面板。

结构设计（兼顾紧凑性与高可读性，避免不同窗口尺寸下文字截断）：
- 顶部常驻：实时性能指标卡片（8 项核心指标一目了然）
- 下方多标签页（每页自带平滑滚动区）：
  1. 控制器与扰动：模式切换、Kp/Ki/Kd/目标角/输出限幅/积分限幅/抗饱和/微分滤波、左右脉冲与持续偏置
  2. 教学实验 (8)：一键加载 8 个内置实验预设与完整四段式中文原理说明
  3. 环境与模型：转动惯量 I、阻尼系数 c、传感器噪声 σ、控制周期 dt（含合法性限制与假设声明）
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QScrollArea,
    QSlider,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from presets import TeachingPreset
from simulation_engine import (
    CONTROLLER_LABELS,
    CONTROLLER_MODES,
    LabParameters,
    LiveMetricsSnapshot,
)
from widgets.experiment_panel import ExperimentPanel


class SliderSpinRow(QWidget):
    """双向同步的“标签 + 滑块 + 数值输入框”复合控件。"""

    valueChanged = Signal(float)

    def __init__(
        self,
        title: str,
        unit: str,
        tooltip: str,
        min_val: float,
        max_val: float,
        step: float,
        decimals: int,
        initial: float,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._min = float(min_val)
        self._max = float(max_val)
        self._scale = 10 ** max(1, min(3, decimals))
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

        self.spin = QDoubleSpinBox()
        self.spin.setRange(self._min, self._max)
        self.spin.setSingleStep(step)
        self.spin.setDecimals(decimals)
        self.spin.setFixedWidth(86)
        self.spin.setToolTip(tooltip)
        top.addWidget(self.spin)
        layout.addLayout(top)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(int(round(self._min * self._scale)), int(round(self._max * self._scale)))
        self.slider.setToolTip(tooltip)
        layout.addWidget(self.slider)

        self.spin.valueChanged.connect(self._on_spin_changed)
        self.slider.valueChanged.connect(self._on_slider_changed)
        self.set_value(initial, emit=False)

    def value(self) -> float:
        return float(self.spin.value())

    def set_value(self, val: float, emit: bool = False) -> None:
        clamped = max(self._min, min(self._max, float(val)))
        self._syncing = True
        try:
            self.spin.setValue(clamped)
            self.slider.setValue(int(round(clamped * self._scale)))
        finally:
            self._syncing = False
        if emit:
            self.valueChanged.emit(clamped)

    def set_enabled_state(self, enabled: bool) -> None:
        self.spin.setEnabled(enabled)
        self.slider.setEnabled(enabled)

    def _on_spin_changed(self, val: float) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self.slider.setValue(int(round(val * self._scale)))
        finally:
            self._syncing = False
        self.valueChanged.emit(float(val))

    def _on_slider_changed(self, raw: int) -> None:
        if self._syncing:
            return
        val = raw / self._scale
        self._syncing = True
        try:
            self.spin.setValue(val)
        finally:
            self._syncing = False
        self.valueChanged.emit(float(val))


class ControlPanel(QWidget):
    """右侧参数调节、扰动注入、教学预设与实时指标综合面板。"""

    controllerModeChanged = Signal(str)
    controllerParamsChanged = Signal(dict)
    environmentParamsChanged = Signal(dict)
    impulseRequested = Signal(float, float)  # (torque_nm, duration_s)
    restoreDefaultControllerRequested = Signal()
    restoreDefaultEnvRequested = Signal()
    presetSelected = Signal(int)

    def __init__(
        self,
        presets: list[TeachingPreset],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._presets = presets
        self.setMinimumWidth(360)
        self.setMaximumWidth(450)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # --- 1. 顶部常驻：实时性能指标卡片 ---
        root.addWidget(self._build_metrics_card())

        # --- 2. 中下部多标签工作区 ---
        self.tabs = QTabWidget()
        self._ctrl_tab = self._wrap_scroll(self._build_controller_tab())
        self._presets_tab = self._build_presets_tab()
        self._env_tab = self._wrap_scroll(self._build_environment_tab())
        self.experiment_panel = ExperimentPanel()

        self.tabs.addTab(self._ctrl_tab, "控制与扰动")
        self.tabs.addTab(self._presets_tab, f"教学 ({len(presets)})")
        self.tabs.addTab(self._env_tab, "环境模型")
        self.tabs.addTab(self.experiment_panel, "记录对比")
        root.addWidget(self.tabs, stretch=1)

    def set_live_controls_enabled(self, enabled: bool) -> None:
        """回放模式下锁定实时参数与预设页，防止误操作；记录对比页保持可用。"""
        self._ctrl_tab.setEnabled(enabled)
        self._presets_tab.setEnabled(enabled)
        self._env_tab.setEnabled(enabled)

    def update_record_tab_count(self, count: int) -> None:
        title = f"记录对比 ({count})" if count > 0 else "记录对比"
        self.tabs.setTabText(3, title)

    @staticmethod
    def _wrap_scroll(inner: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setWidget(inner)
        return area

    def _build_metrics_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("CardFrame")
        vbox = QVBoxLayout(card)
        vbox.setContentsMargins(10, 8, 10, 8)
        vbox.setSpacing(6)

        hdr = QHBoxLayout()
        title = QLabel("实时性能指标")
        title.setStyleSheet("color: #22D3EE; font-weight: 700; font-size: 12px;")
        hdr.addWidget(title)
        hdr.addStretch(1)
        self.lbl_sat_badge = QLabel("● 输出正常")
        self.lbl_sat_badge.setStyleSheet("color: #10B981; font-weight: 700; font-size: 11px;")
        hdr.addWidget(self.lbl_sat_badge)
        vbox.addLayout(hdr)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(5)
        self._metric_labels: dict[str, QLabel] = {}

        specs = [
            ("theta", "当前角度", 0, 0),
            ("omega", "角速度", 0, 1),
            ("error", "当前误差", 0, 2),
            ("torque", "控制力矩", 0, 3),
            ("overshoot", "最大超调", 1, 0),
            ("settling", "稳定时间", 1, 1),
            ("steady_err", "稳态误差", 1, 2),
            ("sat_time", "饱和时长", 1, 3),
        ]
        for key, name, r, c in specs:
            cell = QVBoxLayout()
            cell.setSpacing(1)
            n_lbl = QLabel(name)
            n_lbl.setObjectName("MetricName")
            v_lbl = QLabel("--")
            v_lbl.setObjectName("MetricValue")
            cell.addWidget(n_lbl)
            cell.addWidget(v_lbl)
            grid.addLayout(cell, r, c)
            self._metric_labels[key] = v_lbl

        vbox.addLayout(grid)
        return card

    def _build_controller_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(8)

        # 控制器切换按钮组
        mode_box = QGroupBox("控制器结构")
        mode_row = QHBoxLayout(mode_box)
        mode_row.setContentsMargins(8, 6, 8, 8)
        mode_row.setSpacing(6)
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._mode_buttons: dict[str, QPushButton] = {}
        for mode in CONTROLLER_MODES:
            btn = QPushButton(CONTROLLER_LABELS[mode])
            btn.setObjectName("ModeButton")
            btn.setCheckable(True)
            self._mode_group.addButton(btn)
            self._mode_buttons[mode] = btn
            mode_row.addWidget(btn)
            btn.clicked.connect(lambda _checked, m=mode: self.controllerModeChanged.emit(m))
        layout.addWidget(mode_box)

        # 核心参数调节（内部 SI，界面用更直观的 mN·m 量级展示）
        gain_box = QGroupBox("控制器参数调节")
        g_lay = QVBoxLayout(gain_box)
        g_lay.setContentsMargins(8, 6, 8, 8)
        g_lay.setSpacing(4)

        self.row_setpoint = SliderSpinRow(
            "目标角度 θ_ref", "°", "期望维持的平衡角度（顺时针/右侧下沉为正）",
            -60.0, 60.0, 1.0, 1, 0.0,
        )
        self.row_kp = SliderSpinRow(
            "比例增益 Kp", "mN·m/rad", "虚拟弹簧刚度：越大回正越快，过大易振荡",
            0.0, 25.0, 0.2, 3, 5.625,
        )
        self.row_ki = SliderSpinRow(
            "积分增益 Ki", "mN·m/(rad·s)", "消除常值重心/推力偏置静差，过大增加超调",
            0.0, 60.0, 0.5, 2, 12.0,
        )
        self.row_kd = SliderSpinRow(
            "微分增益 Kd", "mN·m·s/rad", "主动阻尼减震器：压制振荡，过大放大传感器噪声",
            0.0, 2.5, 0.02, 4, 0.5425,
        )
        self.row_torque_lim = SliderSpinRow(
            "输出限幅 τ_max", "mN·m", "执行器对称最大输出力矩上限",
            1.0, 25.0, 0.5, 1, 8.0,
        )
        self.row_i_lim = SliderSpinRow(
            "积分限幅 I_max", "mN·m", "积分项绝对值上限（关闭抗饱和时放宽以演示 Windup）",
            0.0, 60.0, 0.5, 1, 8.0,
        )

        for r in (
            self.row_setpoint,
            self.row_kp,
            self.row_ki,
            self.row_kd,
            self.row_torque_lim,
            self.row_i_lim,
        ):
            g_lay.addWidget(r)

        # 抗积分饱和开关 + 微分低通滤波
        self.chk_anti_windup = QCheckBox("开启抗积分饱和（条件积分钳位 Clamping）")
        self.chk_anti_windup.setToolTip("执行器饱和且误差继续朝饱和方向推动时暂停积分累积")
        self.chk_anti_windup.setChecked(True)
        g_lay.addWidget(self.chk_anti_windup)

        self.chk_d_filter = QCheckBox("开启微分一阶低通滤波（抑制高频噪声放大）")
        self.chk_d_filter.setChecked(True)
        g_lay.addWidget(self.chk_d_filter)

        self.row_d_fc = SliderSpinRow(
            "微分滤波截止频率 fc", "Hz", "越低越平滑，过低会引入相位滞后",
            2.0, 45.0, 1.0, 1, 15.0,
        )
        g_lay.addWidget(self.row_d_fc)

        btn_reset_ctrl = QPushButton("恢复默认控制器参数")
        btn_reset_ctrl.clicked.connect(self.restoreDefaultControllerRequested.emit)
        g_lay.addWidget(btn_reset_ctrl)
        layout.addWidget(gain_box)

        # 物理扰动控制区
        dist_box = QGroupBox("物理外力扰动（与手动拖动横杆区分）")
        d_lay = QVBoxLayout(dist_box)
        d_lay.setContentsMargins(8, 6, 8, 8)
        d_lay.setSpacing(6)

        self.row_pulse_mag = SliderSpinRow(
            "短时脉冲力矩强度", "mN·m", "点击左右脉冲按钮施加持续 0.15 s 的真实物理外力矩",
            0.5, 12.0, 0.5, 1, 4.0,
        )
        d_lay.addWidget(self.row_pulse_mag)

        pulse_row = QHBoxLayout()
        btn_left = QPushButton("◀ 向左外力脉冲 (-τ)")
        btn_left.setObjectName("DisturbButton")
        btn_left.setToolTip("施加逆时针方向短时物理脉冲扰动（0.15 s）")
        btn_left.clicked.connect(lambda: self.impulseRequested.emit(-self.row_pulse_mag.value() * 1e-3, 0.15))

        btn_right = QPushButton("向右外力脉冲 (+τ) ▶")
        btn_right.setObjectName("DisturbButton")
        btn_right.setToolTip("施加顺时针方向短时物理脉冲扰动（0.15 s）")
        btn_right.clicked.connect(lambda: self.impulseRequested.emit(self.row_pulse_mag.value() * 1e-3, 0.15))
        pulse_row.addWidget(btn_left)
        pulse_row.addWidget(btn_right)
        d_lay.addLayout(pulse_row)

        self.row_bias = SliderSpinRow(
            "持续外部偏置力矩", "mN·m", "模拟重心偏移或电机推力不一致造成的常值外扰",
            -5.0, 5.0, 0.1, 2, 0.0,
        )
        d_lay.addWidget(self.row_bias)

        btn_zero_bias = QPushButton("清零持续偏置力矩")
        btn_zero_bias.clicked.connect(lambda: self.row_bias.set_value(0.0, emit=True))
        d_lay.addWidget(btn_zero_bias)
        layout.addWidget(dist_box)
        layout.addStretch(1)

        # 连接信号
        self.row_setpoint.valueChanged.connect(lambda v: self.controllerParamsChanged.emit({"setpoint_deg": v}))
        self.row_kp.valueChanged.connect(lambda v: self.controllerParamsChanged.emit({"kp": v * 1e-3}))
        self.row_ki.valueChanged.connect(lambda v: self.controllerParamsChanged.emit({"ki": v * 1e-3}))
        self.row_kd.valueChanged.connect(lambda v: self.controllerParamsChanged.emit({"kd": v * 1e-3}))
        self.row_torque_lim.valueChanged.connect(lambda v: self.controllerParamsChanged.emit({"torque_limit_nm": v * 1e-3}))
        self.row_i_lim.valueChanged.connect(lambda v: self.controllerParamsChanged.emit({"integral_limit_nm": v * 1e-3}))
        self.chk_anti_windup.toggled.connect(lambda on: self.controllerParamsChanged.emit({"anti_windup_enabled": on}))
        self.chk_d_filter.toggled.connect(self._on_d_filter_toggled)
        self.row_d_fc.valueChanged.connect(lambda v: self.controllerParamsChanged.emit({"d_filter_cutoff_hz": v}))
        self.row_bias.valueChanged.connect(lambda v: self.environmentParamsChanged.emit({"bias_torque_nm": v * 1e-3}))

        return page

    def _on_d_filter_toggled(self, on: bool) -> None:
        self.row_d_fc.set_enabled_state(on)
        self.controllerParamsChanged.emit({"d_filter_enabled": on})

    def _build_presets_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(8)

        hint = QLabel("点击下方教学实验查看原理说明，点击“一键加载并运行”即可直接演示：")
        hint.setWordWrap(True)
        hint.setObjectName("MutedHint")
        layout.addWidget(hint)

        self.preset_list = QListWidget()
        self.preset_list.setMinimumHeight(216)
        self.preset_list.setMaximumHeight(232)
        for p in self._presets:
            self.preset_list.addItem(p.title)
        self.preset_list.currentRowChanged.connect(self._update_preset_description)
        self.preset_list.itemDoubleClicked.connect(
            lambda _item: self.presetSelected.emit(self.preset_list.currentRow())
        )
        layout.addWidget(self.preset_list)

        self.btn_load_preset = QPushButton("▶ 一键加载并运行选中实验")
        self.btn_load_preset.setObjectName("PrimaryButton")
        self.btn_load_preset.clicked.connect(
            lambda: self.presetSelected.emit(max(0, self.preset_list.currentRow()))
        )
        layout.addWidget(self.btn_load_preset)

        self.preset_desc = QTextBrowser()
        self.preset_desc.setOpenExternalLinks(False)
        layout.addWidget(self.preset_desc, stretch=1)

        if self._presets:
            self.preset_list.setCurrentRow(2)  # 默认高亮实验 3（PD 快速回正）
        return page

    def _update_preset_description(self, index: int) -> None:
        if not (0 <= index < len(self._presets)):
            return
        p = self._presets[index]
        html = f"""
        <div style="line-height: 1.55; font-size: 12px;">
          <div style="color:#22D3EE; font-weight:700; font-size:13px; margin-bottom:6px;">{p.title}</div>
          <p style="margin:4px 0;"><b style="color:#93C5FD;">实验目的：</b>{p.purpose}</p>
          <p style="margin:4px 0;"><b style="color:#FBBF24;">参数设置：</b>{p.param_summary}</p>
          <p style="margin:4px 0;"><b style="color:#34D399;">观察现象：</b>{p.observations}</p>
          <p style="margin:4px 0;"><b style="color:#C4B5FD;">控制理论：</b>{p.theory}</p>
        </div>
        """
        self.preset_desc.setHtml(html)

    def _build_environment_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(8)

        note = QLabel("注：以下物理参数均为掌心四轴工程假设值，后续需通过真实台架实验标定。")
        note.setWordWrap(True)
        note.setStyleSheet(
            "background-color:#1E293B; color:#FBBF24; border:1px solid #475569; border-radius:6px; padding:6px 8px; font-size:11px;"
        )
        layout.addWidget(note)

        env_box = QGroupBox("动力学对象与采样环境")
        e_lay = QVBoxLayout(env_box)
        e_lay.setContentsMargins(8, 6, 8, 8)
        e_lay.setSpacing(6)

        self.row_inertia = SliderSpinRow(
            "转动惯量 I", "×10⁻⁵ kg·m²", "单轴旋转惯性（默认 2.5，对应 ~50 g 掌心机）",
            0.5, 10.0, 0.25, 2, 2.50,
        )
        self.row_damping = SliderSpinRow(
            "粘性阻尼系数 c", "×10⁻⁵ N·m·s/rad", "空气阻力与转轴摩擦阻尼（默认 2.0）",
            0.0, 15.0, 0.5, 2, 2.00,
        )
        self.row_noise = SliderSpinRow(
            "传感器角度噪声 σ", "°", "高斯白噪声标准差（0 = 理想无噪，0.25° 接近桌面 MPU6050）",
            0.0, 2.0, 0.05, 2, 0.00,
        )
        self.row_dt = SliderSpinRow(
            "离散控制周期 dt", "ms", "控制器更新周期（默认 10 ms = 100 Hz，范围 2~50 ms）",
            2.0, 50.0, 1.0, 0, 10.0,
        )
        for r in (self.row_inertia, self.row_damping, self.row_noise, self.row_dt):
            e_lay.addWidget(r)

        # 快捷控制周期按钮（对应离线实验 F1）
        dt_quick = QHBoxLayout()
        dt_lbl = QLabel("快捷周期:")
        dt_lbl.setObjectName("MutedHint")
        dt_quick.addWidget(dt_lbl)
        for ms in (5, 10, 20, 40):
            b = QPushButton(f"{ms}ms")
            b.setFixedHeight(24)
            b.clicked.connect(lambda _checked, val=float(ms): self.row_dt.set_value(val, emit=True))
            dt_quick.addWidget(b)
        e_lay.addLayout(dt_quick)

        btn_reset_env = QPushButton("恢复默认实验环境")
        btn_reset_env.clicked.connect(self.restoreDefaultEnvRequested.emit)
        e_lay.addWidget(btn_reset_env)

        layout.addWidget(env_box)
        layout.addStretch(1)

        self.row_inertia.valueChanged.connect(lambda v: self.environmentParamsChanged.emit({"inertia_kg_m2": v * 1e-5}))
        self.row_damping.valueChanged.connect(lambda v: self.environmentParamsChanged.emit({"damping_nm_s_rad": v * 1e-5}))
        self.row_noise.valueChanged.connect(lambda v: self.environmentParamsChanged.emit({"sensor_noise_std_deg": v}))
        self.row_dt.valueChanged.connect(lambda v: self.environmentParamsChanged.emit({"dt_ctrl_s": v * 1e-3}))

        return page

    # --- 从引擎同步参数与实时指标至 UI ---

    def sync_from_params(self, p: LabParameters) -> None:
        if p.controller_mode in self._mode_buttons:
            self._mode_buttons[p.controller_mode].setChecked(True)

        self.row_setpoint.set_value(p.setpoint_deg, emit=False)
        self.row_kp.set_value(p.kp * 1e3, emit=False)
        self.row_ki.set_value(p.ki * 1e3, emit=False)
        self.row_kd.set_value(p.kd * 1e3, emit=False)
        self.row_torque_lim.set_value(p.torque_limit_nm * 1e3, emit=False)
        self.row_i_lim.set_value(p.integral_limit_nm * 1e3, emit=False)

        self.chk_anti_windup.blockSignals(True)
        self.chk_anti_windup.setChecked(p.anti_windup_enabled)
        self.chk_anti_windup.blockSignals(False)

        self.chk_d_filter.blockSignals(True)
        self.chk_d_filter.setChecked(p.d_filter_enabled)
        self.chk_d_filter.blockSignals(False)
        self.row_d_fc.set_value(p.d_filter_cutoff_hz, emit=False)
        self.row_d_fc.set_enabled_state(p.d_filter_enabled and p.controller_mode in ("PD", "PID"))

        self.row_bias.set_value(p.bias_torque_nm * 1e3, emit=False)
        self.row_inertia.set_value(p.inertia_kg_m2 * 1e5, emit=False)
        self.row_damping.set_value(p.damping_nm_s_rad * 1e5, emit=False)
        self.row_noise.set_value(p.sensor_noise_std_deg, emit=False)
        self.row_dt.set_value(p.dt_ctrl_s * 1e3, emit=False)

        # 按当前控制器模式启用/置灰对应项，减少误操作
        self.row_kp.set_enabled_state(p.controller_mode in ("P", "PD", "PID"))
        self.row_ki.set_enabled_state(p.controller_mode == "PID")
        self.row_kd.set_enabled_state(p.controller_mode in ("PD", "PID"))
        self.row_i_lim.set_enabled_state(p.controller_mode == "PID")
        self.chk_anti_windup.setEnabled(p.controller_mode == "PID")
        self.chk_d_filter.setEnabled(p.controller_mode in ("PD", "PID"))

    def update_metrics(self, m: LiveMetricsSnapshot) -> None:
        self._metric_labels["theta"].setText(f"{m.theta_deg:+.2f}°")
        self._metric_labels["omega"].setText(f"{m.omega_deg_s:+.1f}°/s")
        self._metric_labels["error"].setText(f"{m.error_deg:+.2f}°")
        self._metric_labels["torque"].setText(f"{m.torque_sat_mnm:+.2f} mNm")

        if not m.overshoot_applicable:
            self._metric_labels["overshoot"].setText("不适用")
        elif m.overshoot_pct is None:
            self._metric_labels["overshoot"].setText("等待计算")
        else:
            self._metric_labels["overshoot"].setText(f"{m.overshoot_pct:.1f}%")

        if m.settling_time_s is None:
            self._metric_labels["settling"].setText("未稳定")
            self._metric_labels["settling"].setStyleSheet("color: #F59E0B; font-family: Consolas; font-weight: 700; font-size: 12px;")
        else:
            self._metric_labels["settling"].setText(f"{m.settling_time_s:.2f} s")
            self._metric_labels["settling"].setStyleSheet("color: #10B981; font-family: Consolas; font-weight: 700; font-size: 12px;")

        if m.steady_state_mae_deg is None:
            self._metric_labels["steady_err"].setText("等待计算")
        else:
            self._metric_labels["steady_err"].setText(f"{m.steady_state_mae_deg:.3f}°")

        self._metric_labels["sat_time"].setText(f"{m.saturation_time_s:.2f} s")

        if m.saturated:
            self.lbl_sat_badge.setText("▲ 输出饱和限幅")
            self.lbl_sat_badge.setStyleSheet("color: #EF4444; font-weight: 700; font-size: 11px;")
        else:
            self.lbl_sat_badge.setText("● 输出正常")
            self.lbl_sat_badge.setStyleSheet("color: #10B981; font-weight: 700; font-size: 11px;")
