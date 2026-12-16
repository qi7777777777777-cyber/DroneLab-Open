"""
Palm Quad Lab V1.1 / V1.2「旋翼计算」独立非模态交互窗口。

特点：
- 从「部件图鉴」内明显按钮打开，为独立非模态窗口（Qt.Window），保留主窗口原有导航。
- 沿用深色工程 PySide6 主题，无新增第三方依赖，兼容 1366×768 与大屏。
- 顶部提供醒目模式切换入口：
  - V1.1 四桨推力：保留全部旧模式控件与四桨转速-静态推力二次律教学模型。
  - V1.2 理想悬停功率对比：新增一维动量理论双方案（A/B）对比、等比扫掠圆盘与 P理想(D) 曲线、
    可展开公式/代入/单位/假设，以及零推力/无效输入/无 C_T 不推转速边界。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from rotor_calc import (
    DEFAULT_MASS_G,
    DEFAULT_REF_RPM,
    DEFAULT_REF_THRUST_GF,
    DEFAULT_ROTOR_RPMS,
    GF_TO_NEWTON,
    ROTOR_SLIDER_MAX_RPM,
    ROTOR_SPECS,
    STABILITY_NOTE_TEXT,
    STANDARD_GRAVITY_MPS2,
    VIRTUAL_ASSUMPTION_BANNER,
    QuadRotorResult,
    evaluate_quad_rotors,
    parse_optional_float,
)
from widgets.rotor_calc_canvas import RotorCalcCanvas
from widgets.rotor_momentum_widget import RotorMomentumWidget

_V12_BANNER_TEXT: str = (
    "动量理论下界 · 非实测。隔离等载桨静态悬停，不含型阻与电损；缺实测 C_T 不推算唯一转速。"
)

_ROTOR_HEX: tuple[str, str, str, str] = ("#38BDF8", "#34D399", "#A78BFA", "#FBBF24")

_STATUS_PILL_STYLES: dict[str, str] = {
    "BALANCED": "background-color:#064E3B; color:#6EE7B7; border:1px solid #10B981;",
    "EXCESS": "background-color:#0C4A6E; color:#7DD3FC; border:1px solid #0EA5E9;",
    "DEFICIT": "background-color:#451A03; color:#FDE68A; border:1px solid #D97706;",
    "ZERO_THRUST": "background-color:#334155; color:#CBD5E1; border:1px solid #64748B;",
    "ZERO_MASS": "background-color:#3B1F70; color:#DDD6FE; border:1px solid #8B5CF6;",
    "INCOMPLETE": "background-color:#7F1D1D; color:#FCA5A5; border:1px solid #EF4444;",
}


def _fmt_number(val: float) -> str:
    if abs(val - round(val)) < 1e-6:
        return f"{int(round(val))}"
    return f"{val:.10g}"


class RotorCalcWindow(QWidget):
    """V1.1 掌心四轴旋翼推力与转速教学计算独立非模态窗口。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.Window)
        self.setWindowTitle("Palm Quad Lab V1.2 — 旋翼计算（四桨推力与理想悬停功率对比）")
        self.setWindowModality(Qt.NonModal)
        self.resize(1220, 700)
        self.setMinimumSize(960, 600)

        self._updating_ui: bool = False
        self._mode: str = "v11"
        self._result: QuadRotorResult = evaluate_quad_rotors(
            DEFAULT_ROTOR_RPMS,
            DEFAULT_REF_RPM,
            DEFAULT_REF_THRUST_GF,
            DEFAULT_MASS_G,
        )

        self._rotor_sliders: list[QSlider] = []
        self._rotor_edits: list[QLineEdit] = []
        self._rotor_thrust_labels: list[QLabel] = []

        self._build_ui()
        self._connect_signals()
        self.reset_defaults()

    # ------------------------------------------------------------------
    # UI 构建
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 5, 10, 5)
        root.setSpacing(8)

        # --- 1. 顶部醒目教学边界横幅 ---
        banner_card = QFrame()
        banner_card.setStyleSheet(
            "QFrame { background-color:#2A1A06; border:1px solid #D97706; border-radius:8px; }"
        )
        b_lay = QHBoxLayout(banner_card)
        b_lay.setContentsMargins(10, 6, 10, 6)
        b_lay.setSpacing(8)

        # 顶部醒目模式切换（V1.1 静态推力 / V1.2 理想悬停功率对比）
        mode_switch = QFrame()
        mode_switch.setStyleSheet(
            "QFrame { background-color:#0F172A; border:1px solid #0EA5E9; border-radius:6px; }"
        )
        ms_lay = QHBoxLayout(mode_switch)
        ms_lay.setContentsMargins(2, 2, 2, 2)
        ms_lay.setSpacing(3)

        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)

        self.btn_mode_v11 = QPushButton("V1.1 四桨推力")
        self.btn_mode_v11.setCheckable(True)
        self.btn_mode_v11.setChecked(True)
        self.btn_mode_v11.setFixedHeight(24)
        self.btn_mode_v11.setToolTip("V1.1 静态二次推力模型：四桨带桨转速 (RPM) 与重力平衡教学")
        self.btn_mode_v11.setStyleSheet(
            "QPushButton { background-color:transparent; color:#CBD5E1; border:none; "
            "border-radius:4px; padding:2px 9px; font-size:11px; font-weight:700; }"
            "QPushButton:checked { background-color:#0284C7; color:#F8FAFC; }"
            "QPushButton:hover:!checked { background-color:#1E293B; color:#F8FAFC; }"
        )

        self.btn_mode_v12 = QPushButton("⚡ V1.2 理想悬停功率对比")
        self.btn_mode_v12.setCheckable(True)
        self.btn_mode_v12.setFixedHeight(24)
        self.btn_mode_v12.setToolTip(
            "打开 V1.2 一维动量理论双方案对比（共享总推力与空气密度，A/B 桨数与直径实时对比理想悬停功率）"
        )
        self.btn_mode_v12.setStyleSheet(
            "QPushButton { background-color:#064E3B; color:#A7F3D0; border:1px solid #10B981; "
            "border-radius:4px; padding:2px 10px; font-size:11px; font-weight:700; }"
            "QPushButton:checked { background-color:#059669; color:#FFFFFF; border:1px solid #6EE7B7; }"
            "QPushButton:hover:!checked { background-color:#047857; color:#FFFFFF; }"
        )

        self._mode_group.addButton(self.btn_mode_v11)
        self._mode_group.addButton(self.btn_mode_v12)
        ms_lay.addWidget(self.btn_mode_v11)
        ms_lay.addWidget(self.btn_mode_v12)
        mode_switch.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_lay.addWidget(mode_switch)
        self.engineering = None
        self.btn_eng = QPushButton("工程实验室 ↗")
        self.btn_eng.clicked.connect(self.open_engineering)
        b_lay.addWidget(self.btn_eng)

        self.lbl_banner = QLabel(VIRTUAL_ASSUMPTION_BANNER)
        self.lbl_banner.setWordWrap(True)
        self.lbl_banner.setStyleSheet(
            "color:#FDE68A; font-size:11px; font-weight:600; border:none; background:transparent;"
        )
        b_lay.addWidget(self.lbl_banner, stretch=1)

        self.btn_reset_top = QPushButton("↺ 复位默认")
        self.btn_reset_top.setFixedHeight(26)
        self.btn_reset_top.setToolTip("将四桨转速、参考点与整机质量恢复为默认虚拟教学假设")
        b_lay.addWidget(self.btn_reset_top)

        root.addWidget(banner_card)

        # --- 2. 主体左右两栏（兼容 1366×768） ---
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        # 左栏：四轴俯视示意 + 姿态稳定提醒 + 边界提示
        left_col = QWidget()
        left_lay = QVBoxLayout(left_col)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(8)

        canvas_card = QFrame()
        canvas_card.setObjectName("CardFrame")
        c_lay = QVBoxLayout(canvas_card)
        c_lay.setContentsMargins(6, 6, 6, 6)
        c_lay.setSpacing(4)

        self.canvas = RotorCalcCanvas()
        c_lay.addWidget(self.canvas, stretch=1)
        left_lay.addWidget(canvas_card, stretch=1)

        # 姿态稳定提醒卡片（常驻醒目）
        stability_card = QFrame()
        stability_card.setStyleSheet(
            "QFrame { background-color:#102235; border:1px solid #0284C7; border-radius:7px; }"
        )
        st_lay = QVBoxLayout(stability_card)
        st_lay.setContentsMargins(10, 7, 10, 7)
        st_lay.setSpacing(2)

        self.lbl_stability_note = QLabel(STABILITY_NOTE_TEXT)
        self.lbl_stability_note.setWordWrap(True)
        self.lbl_stability_note.setStyleSheet(
            "color:#BAE6FD; font-size:11px; border:none; background:transparent;"
        )
        st_lay.addWidget(self.lbl_stability_note)
        left_lay.addWidget(stability_card)

        # 动态边界/警告区
        self.lbl_warnings = QLabel("")
        self.lbl_warnings.setWordWrap(True)
        self.lbl_warnings.setVisible(False)
        self.lbl_warnings.setStyleSheet(
            "background-color:#3B1518; color:#FECACA; border:1px solid #EF4444; "
            "border-radius:6px; padding:6px 9px; font-size:11px;"
        )
        left_lay.addWidget(self.lbl_warnings)

        # 右栏：可滚动控制与计算结果面板
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        right_scroll.setMinimumWidth(420)

        right_container = QWidget()
        right_container.setStyleSheet("background-color: transparent;")
        r_lay = QVBoxLayout(right_container)
        r_lay.setContentsMargins(4, 2, 8, 8)
        r_lay.setSpacing(5)

        # (A) 四桨同步调整与快捷操作卡片
        sync_card = QFrame()
        sync_card.setObjectName("CardFrame")
        sync_lay = QVBoxLayout(sync_card)
        sync_lay.setContentsMargins(10, 5, 10, 5)
        sync_lay.setSpacing(4)

        sync_hdr = QHBoxLayout()
        sync_title = QLabel("四桨同步调整（带桨转速 RPM，非油门）")
        sync_title.setStyleSheet("font-size:12px; font-weight:700; color:#7DD3FC; background:transparent;")
        sync_hdr.addWidget(sync_title)
        sync_hdr.addStretch(1)

        self.chk_sync_lock = QCheckBox("同步锁定")
        self.chk_sync_lock.setToolTip("勾选后，拖动或修改任意单个旋翼转速时，四桨同步变为相同转速")
        sync_hdr.addWidget(self.chk_sync_lock)
        sync_lay.addLayout(sync_hdr)

        sync_ctrl = QHBoxLayout()
        sync_ctrl.setSpacing(4)
        self.slider_sync = QSlider(Qt.Horizontal)
        self.slider_sync.setRange(0, ROTOR_SLIDER_MAX_RPM)
        self.slider_sync.setSingleStep(100)
        self.slider_sync.setPageStep(1000)
        sync_ctrl.addWidget(self.slider_sync, stretch=1)

        self.edit_sync_rpm = QLineEdit()
        self.edit_sync_rpm.setFixedWidth(84)
        self.edit_sync_rpm.setAlignment(Qt.AlignRight)
        self.edit_sync_rpm.setPlaceholderText("RPM")
        self.edit_sync_rpm.setStyleSheet("font-family:Consolas, monospace; font-weight:700;")
        sync_ctrl.addWidget(self.edit_sync_rpm)

        lbl_sync_unit = QLabel("RPM")
        lbl_sync_unit.setStyleSheet("color:#94A3B8; font-size:11px; background:transparent;")
        sync_ctrl.addWidget(lbl_sync_unit)
        sync_lay.addLayout(sync_ctrl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        self.btn_step_down = QPushButton("-1000 RPM")
        self.btn_step_up = QPushButton("+1000 RPM")
        self.btn_align_hover = QPushButton("对齐均分悬停")
        self.btn_zero_all = QPushButton("四桨归零")
        self.btn_reset_panel = QPushButton("↺ 复位")
        for b in (
            self.btn_step_down,
            self.btn_step_up,
            self.btn_align_hover,
            self.btn_zero_all,
            self.btn_reset_panel,
        ):
            b.setFixedHeight(25)
            btn_row.addWidget(b)
        sync_lay.addLayout(btn_row)
        r_lay.addWidget(sync_card)

        # (B) 四个独立旋翼转速输入卡片
        rotors_card = QFrame()
        rotors_card.setObjectName("CardFrame")
        rot_lay = QVBoxLayout(rotors_card)
        rot_lay.setContentsMargins(10, 5, 10, 5)
        rot_lay.setSpacing(4)

        rot_hdr = QLabel("四桨独立转速输入（直驱假设：电机转速 = 桨转速）")
        rot_hdr.setStyleSheet("font-size:12px; font-weight:700; color:#E2E8F0; background:transparent;")
        rot_lay.addWidget(rot_hdr)

        for idx, (rid, pos_label, spin_dir) in enumerate(ROTOR_SPECS):
            row = QHBoxLayout()
            row.setSpacing(4)

            tag = QLabel(f"{rid} {pos_label[:2]}")
            tag.setFixedWidth(56)
            tag.setStyleSheet(
                f"color:{_ROTOR_HEX[idx]}; font-weight:700; font-size:11px; background:transparent;"
            )
            tag.setToolTip(f"{rid} {pos_label} · 示意转向 {spin_dir}")
            row.addWidget(tag)

            slider = QSlider(Qt.Horizontal)
            slider.setRange(0, ROTOR_SLIDER_MAX_RPM)
            slider.setSingleStep(100)
            slider.setPageStep(1000)
            row.addWidget(slider, stretch=1)

            edit = QLineEdit()
            edit.setFixedWidth(74)
            edit.setAlignment(Qt.AlignRight)
            edit.setPlaceholderText("RPM")
            edit.setStyleSheet("font-family:Consolas, monospace; font-weight:600;")
            row.addWidget(edit)

            thrust_lbl = QLabel("10.00 gf")
            thrust_lbl.setFixedWidth(88)
            thrust_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            thrust_lbl.setStyleSheet(
                "font-family:Consolas, monospace; font-size:11px; font-weight:700; "
                "color:#7DD3FC; background:transparent;"
            )
            row.addWidget(thrust_lbl)

            self._rotor_sliders.append(slider)
            self._rotor_edits.append(edit)
            self._rotor_thrust_labels.append(thrust_lbl)
            rot_lay.addLayout(row)

        r_lay.addWidget(rotors_card)

        # (C) 可改参考点与整机质量卡片
        model_card = QFrame()
        model_card.setObjectName("CardFrame")
        mod_lay = QVBoxLayout(model_card)
        mod_lay.setContentsMargins(10, 5, 10, 5)
        mod_lay.setSpacing(4)

        mod_hdr = QLabel("静态推力参考点与整机质量（默认虚拟假设，可自行修改）")
        mod_hdr.setStyleSheet("font-size:12px; font-weight:700; color:#FBBF24; background:transparent;")
        mod_lay.addWidget(mod_hdr)

        form_grid = QGridLayout()
        form_grid.setHorizontalSpacing(8)
        form_grid.setVerticalSpacing(4)

        self.edit_ref_rpm = QLineEdit()
        self.edit_ref_rpm.setAlignment(Qt.AlignRight)
        self.edit_ref_rpm.setPlaceholderText("如 10000")
        self.edit_ref_rpm.setStyleSheet("font-family:Consolas, monospace; font-weight:600;")

        self.edit_ref_thrust = QLineEdit()
        self.edit_ref_thrust.setAlignment(Qt.AlignRight)
        self.edit_ref_thrust.setPlaceholderText("如 10")
        self.edit_ref_thrust.setStyleSheet("font-family:Consolas, monospace; font-weight:600;")

        self.edit_mass_g = QLineEdit()
        self.edit_mass_g.setAlignment(Qt.AlignRight)
        self.edit_mass_g.setPlaceholderText("如 40")
        self.edit_mass_g.setStyleSheet("font-family:Consolas, monospace; font-weight:600;")

        lbl_r1 = QLabel("参考转速 RPMref (RPM)")
        lbl_r2 = QLabel("参考推力 Tref (gf)")
        lbl_r3 = QLabel("整机质量 m (g)")
        for lbl in (lbl_r1, lbl_r2, lbl_r3):
            lbl.setStyleSheet("color:#CBD5E1; font-size:11px; background:transparent;")

        form_grid.addWidget(lbl_r1, 0, 0)
        form_grid.addWidget(self.edit_ref_rpm, 0, 1)
        form_grid.addWidget(lbl_r2, 1, 0)
        form_grid.addWidget(self.edit_ref_thrust, 1, 1)
        form_grid.addWidget(lbl_r3, 2, 0)
        form_grid.addWidget(self.edit_mass_g, 2, 1)
        form_grid.setColumnStretch(0, 1)
        form_grid.setColumnStretch(1, 1)
        mod_lay.addLayout(form_grid)

        self.lbl_formula = QLabel("")
        self.lbl_formula.setWordWrap(True)
        self.lbl_formula.setStyleSheet(
            "font-family:Consolas, monospace; font-size:11px; color:#94A3B8; "
            "background-color:#0F172A; border:1px solid #24344D; border-radius:5px; padding:5px 8px;"
        )
        mod_lay.addWidget(self.lbl_formula)
        r_lay.addWidget(model_card)

        # (D) 总推力、重力对比与四桨均分参考卡片
        metrics_card = QFrame()
        metrics_card.setObjectName("CardFrame")
        met_lay = QVBoxLayout(metrics_card)
        met_lay.setContentsMargins(10, 5, 10, 5)
        met_lay.setSpacing(4)

        met_hdr_row = QHBoxLayout()
        met_hdr = QLabel("汇总计算结果与四桨均分参考")
        met_hdr.setStyleSheet("font-size:12px; font-weight:700; color:#34D399; background:transparent;")
        met_hdr_row.addWidget(met_hdr)
        met_hdr_row.addStretch(1)
        met_lay.addLayout(met_hdr_row)

        self.lbl_status_pill = QLabel("")
        self.lbl_status_pill.setWordWrap(True)
        self.lbl_status_pill.setStyleSheet(
            "border-radius:6px; padding:5px 8px; font-size:11px; font-weight:700;"
        )
        met_lay.addWidget(self.lbl_status_pill)

        m_grid = QGridLayout()
        m_grid.setHorizontalSpacing(8)
        m_grid.setVerticalSpacing(4)

        self.lbl_total_thrust = self._add_metric_cell(m_grid, 0, 0, "四桨总推力 (gf / N)")
        self.lbl_weight = self._add_metric_cell(m_grid, 0, 1, "整机重力 (gf / N)")
        self.lbl_twr = self._add_metric_cell(m_grid, 1, 0, "推重比 (TWR)")
        self.lbl_diff = self._add_metric_cell(m_grid, 1, 1, "总推力 − 重力差")
        self.lbl_hover_gf = self._add_metric_cell(m_grid, 2, 0, "四桨均分每桨所需推力")
        self.lbl_hover_rpm = self._add_metric_cell(m_grid, 2, 1, "四桨均分每桨参考转速")
        met_lay.addLayout(m_grid)

        r_lay.addWidget(metrics_card)
        r_lay.addStretch(1)

        right_scroll.setWidget(right_container)

        self.splitter.addWidget(left_col)
        self.splitter.addWidget(right_scroll)
        self.splitter.setStretchFactor(0, 6)
        self.splitter.setStretchFactor(1, 5)
        self.splitter.setSizes([640, 540])

        self.mode_stack = QStackedWidget()
        self.mode_stack.addWidget(self.splitter)  # index 0: V1.1 四桨推力
        self.momentum_widget = RotorMomentumWidget()
        self.mode_stack.addWidget(self.momentum_widget)  # index 1: V1.2 理想悬停功率对比
        self.mode_stack.setCurrentIndex(0)

        root.addWidget(self.mode_stack, stretch=1)

    def _add_metric_cell(
        self, grid: QGridLayout, row: int, col: int, title: str
    ) -> QLabel:
        cell = QFrame()
        cell.setStyleSheet(
            "QFrame { background-color:#111927; border:1px solid #24344D; border-radius:6px; }"
        )
        lay = QVBoxLayout(cell)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(2)

        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("color:#94A3B8; font-size:10px; border:none; background:transparent;")
        v_lbl = QLabel("—")
        v_lbl.setWordWrap(True)
        v_lbl.setStyleSheet(
            "font-family:Consolas, monospace; font-size:12px; font-weight:700; "
            "color:#F8FAFC; border:none; background:transparent;"
        )
        lay.addWidget(t_lbl)
        lay.addWidget(v_lbl)
        grid.addWidget(cell, row, col)
        return v_lbl

    # ------------------------------------------------------------------
    # 信号连接
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        self.btn_mode_v11.clicked.connect(lambda: self.set_mode("v11"))
        self.btn_mode_v12.clicked.connect(lambda: self.set_mode("v12"))
        self.btn_reset_top.clicked.connect(self._on_top_reset_clicked)
        self.btn_reset_panel.clicked.connect(self.reset_defaults)
        self.btn_zero_all.clicked.connect(self.zero_all_rotors)
        self.btn_align_hover.clicked.connect(self.align_to_hover_rpm)
        self.btn_step_down.clicked.connect(lambda: self._nudge_all_rpms(-1000.0))
        self.btn_step_up.clicked.connect(lambda: self._nudge_all_rpms(1000.0))

        self.slider_sync.valueChanged.connect(self._on_sync_slider_changed)
        self.edit_sync_rpm.textChanged.connect(self._on_sync_edit_changed)

        for idx in range(4):
            self._rotor_sliders[idx].valueChanged.connect(
                lambda val, i=idx: self._on_rotor_slider_changed(i, val)
            )
            self._rotor_edits[idx].textChanged.connect(
                lambda text, i=idx: self._on_rotor_edit_changed(i, text)
            )

        self.edit_ref_rpm.textChanged.connect(self._recompute_from_ui)
        self.edit_ref_thrust.textChanged.connect(self._recompute_from_ui)
        self.edit_mass_g.textChanged.connect(self._recompute_from_ui)

    # ------------------------------------------------------------------
    # 公共控制接口（便于交互与离线测试）
    # ------------------------------------------------------------------

    @property
    def current_mode(self) -> str:
        return self._mode

    def open_engineering(self):
        from widgets.engineering import EngineeringLab
        if self.engineering is None:
            self.engineering = EngineeringLab(self)
        self.engineering.showNormal()
        self.engineering.raise_()
        self.engineering.activateWindow()
        return self.engineering

    def closeEvent(self, event):
        if self.engineering is not None:
            self.engineering.close()
        super().closeEvent(event)

    def set_mode(self, mode: str) -> None:
        """在 V1.1 四桨推力模式 ('v11') 与 V1.2 理想悬停功率对比模式 ('v12') 间切换。"""
        if mode not in ("v11", "v12"):
            return
        self._mode = mode
        if mode == "v11":
            self.mode_stack.setCurrentIndex(0)
            self.btn_mode_v11.setChecked(True)
            self.lbl_banner.setText(VIRTUAL_ASSUMPTION_BANNER)
            self.btn_reset_top.setText("↺ 复位默认")
            self.btn_reset_top.setToolTip("将四桨转速、参考点与整机质量恢复为默认虚拟教学假设")
        else:
            self.mode_stack.setCurrentIndex(1)
            self.btn_mode_v12.setChecked(True)
            self.lbl_banner.setText(_V12_BANNER_TEXT)
            self.btn_reset_top.setText("↺ 恢复示例")
            self.btn_reset_top.setToolTip(
                "恢复默认教学对比示例：T = 100 N，ρ = 1.225 kg/m³，4 桨 0.5 m vs 4 桨 1 m"
            )

    def _on_top_reset_clicked(self) -> None:
        if self._mode == "v12":
            self.momentum_widget.restore_example()
        else:
            self.reset_defaults()

    @property
    def current_result(self) -> QuadRotorResult:
        return self._result

    def reset_defaults(self) -> None:
        """复位为整齐的虚拟教学默认假设（非实测）。"""
        self._updating_ui = True
        try:
            self.edit_ref_rpm.setText(_fmt_number(DEFAULT_REF_RPM))
            self.edit_ref_thrust.setText(_fmt_number(DEFAULT_REF_THRUST_GF))
            self.edit_mass_g.setText(_fmt_number(DEFAULT_MASS_G))
            self.chk_sync_lock.setChecked(False)
            for idx, rpm in enumerate(DEFAULT_ROTOR_RPMS):
                self._rotor_edits[idx].setText(_fmt_number(rpm))
                self._rotor_sliders[idx].setValue(int(round(rpm)))
            self.slider_sync.setValue(int(round(DEFAULT_ROTOR_RPMS[0])))
            self.edit_sync_rpm.setText(_fmt_number(DEFAULT_ROTOR_RPMS[0]))
        finally:
            self._updating_ui = False
        self._recompute_from_ui()

    def set_all_rpms(self, rpm: float) -> None:
        clamped = max(0.0, float(rpm))
        slider_val = int(round(min(clamped, float(ROTOR_SLIDER_MAX_RPM))))
        text = _fmt_number(clamped)
        self._updating_ui = True
        try:
            for idx in range(4):
                self._rotor_edits[idx].setText(text)
                self._rotor_sliders[idx].setValue(slider_val)
            self.slider_sync.setValue(slider_val)
            self.edit_sync_rpm.setText(text)
        finally:
            self._updating_ui = False
        self._recompute_from_ui()

    def set_rotor_rpm_text(self, index: int, text: str) -> None:
        if not (0 <= index < 4):
            raise IndexError(f"旋翼索引越界: {index}")
        self._rotor_edits[index].setText(text)

    def set_reference_text(self, ref_rpm_text: str, ref_thrust_text: str) -> None:
        self._updating_ui = True
        try:
            self.edit_ref_rpm.setText(ref_rpm_text)
            self.edit_ref_thrust.setText(ref_thrust_text)
        finally:
            self._updating_ui = False
        self._recompute_from_ui()

    def set_mass_text(self, mass_text: str) -> None:
        self.edit_mass_g.setText(mass_text)

    def zero_all_rotors(self) -> None:
        self.set_all_rpms(0.0)

    def align_to_hover_rpm(self) -> None:
        if self._result.hover_rpm_per_rotor is not None:
            self.set_all_rpms(self._result.hover_rpm_per_rotor)

    # ------------------------------------------------------------------
    # 交互响应
    # ------------------------------------------------------------------

    def _nudge_all_rpms(self, delta: float) -> None:
        self._updating_ui = True
        try:
            new_vals: list[float] = []
            for idx in range(4):
                val, err = parse_optional_float(self._rotor_edits[idx].text())
                base = val if (err is None and val is not None and val >= 0.0) else 0.0
                nxt = max(0.0, base + delta)
                new_vals.append(nxt)
                self._rotor_edits[idx].setText(_fmt_number(nxt))
                self._rotor_sliders[idx].setValue(
                    int(round(min(nxt, float(ROTOR_SLIDER_MAX_RPM))))
                )
            avg = sum(new_vals) / 4.0
            self.slider_sync.setValue(int(round(min(avg, float(ROTOR_SLIDER_MAX_RPM)))))
            self.edit_sync_rpm.setText(_fmt_number(avg))
        finally:
            self._updating_ui = False
        self._recompute_from_ui()

    def _on_sync_slider_changed(self, value: int) -> None:
        if self._updating_ui:
            return
        self.set_all_rpms(float(value))

    def _on_sync_edit_changed(self, text: str) -> None:
        if self._updating_ui:
            return
        val, err = parse_optional_float(text)
        if err is not None or val is None or val < 0.0:
            return
        slider_val = int(round(min(val, float(ROTOR_SLIDER_MAX_RPM))))
        self._updating_ui = True
        try:
            self.slider_sync.setValue(slider_val)
            for idx in range(4):
                self._rotor_edits[idx].setText(text.strip())
                self._rotor_sliders[idx].setValue(slider_val)
        finally:
            self._updating_ui = False
        self._recompute_from_ui()

    def _on_rotor_slider_changed(self, index: int, value: int) -> None:
        if self._updating_ui:
            return
        if self.chk_sync_lock.isChecked():
            self.set_all_rpms(float(value))
            return
        self._updating_ui = True
        try:
            self._rotor_edits[index].setText(str(value))
        finally:
            self._updating_ui = False
        self._recompute_from_ui()

    def _on_rotor_edit_changed(self, index: int, text: str) -> None:
        if self._updating_ui:
            return
        val, err = parse_optional_float(text)
        if err is None and val is not None and val >= 0.0:
            slider_val = int(round(min(val, float(ROTOR_SLIDER_MAX_RPM))))
            if self.chk_sync_lock.isChecked():
                self._updating_ui = True
                try:
                    for idx in range(4):
                        if idx != index:
                            self._rotor_edits[idx].setText(text.strip())
                        self._rotor_sliders[idx].setValue(slider_val)
                    self.slider_sync.setValue(slider_val)
                    self.edit_sync_rpm.setText(text.strip())
                finally:
                    self._updating_ui = False
            else:
                self._updating_ui = True
                try:
                    self._rotor_sliders[index].setValue(slider_val)
                finally:
                    self._updating_ui = False
        self._recompute_from_ui()

    # ------------------------------------------------------------------
    # 核心计算与视图刷新
    # ------------------------------------------------------------------

    def _recompute_from_ui(self) -> None:
        rpm_vals: list[float | None] = []
        rpm_errs: list[str | None] = []
        for idx in range(4):
            v, e = parse_optional_float(self._rotor_edits[idx].text())
            rpm_vals.append(v)
            rpm_errs.append(e)

        ref_rpm, ref_rpm_err = parse_optional_float(self.edit_ref_rpm.text())
        ref_thrust, ref_thrust_err = parse_optional_float(self.edit_ref_thrust.text())
        mass_g, mass_err = parse_optional_float(self.edit_mass_g.text())

        res = evaluate_quad_rotors(
            rpm_vals,
            ref_rpm=ref_rpm,
            ref_thrust_gf=ref_thrust,
            mass_g=mass_g,
            rpm_errors=rpm_errs,
            ref_rpm_error=ref_rpm_err,
            ref_thrust_error=ref_thrust_err,
            mass_error=mass_err,
        )
        self._result = res
        self._apply_result_to_ui(res)

    def _apply_result_to_ui(self, res: QuadRotorResult) -> None:
        # 1. 更新俯视画布
        self.canvas.set_result(res)

        # 2. 更新每桨推力读数
        for idx, rotor in enumerate(res.rotors):
            lbl = self._rotor_thrust_labels[idx]
            if rotor.thrust_gf is not None:
                lbl.setText(f"{rotor.thrust_gf:.2f} gf")
                lbl.setStyleSheet(
                    "font-family:Consolas, monospace; font-size:11px; font-weight:700; "
                    "color:#7DD3FC; background:transparent;"
                )
            else:
                reason = rotor.rpm_error if not rotor.rpm_valid else "缺参考点"
                lbl.setText(f"— ({reason})")
                lbl.setStyleSheet(
                    "font-family:Consolas, monospace; font-size:11px; font-weight:700; "
                    "color:#FCA5A5; background:transparent;"
                )

        # 3. 更新公式说明
        if res.reference_valid and res.ref_rpm is not None and res.ref_thrust_gf is not None:
            self.lbl_formula.setText(
                f"T = {res.ref_thrust_gf:g} × (RPM / {res.ref_rpm:g})² gf   |   "
                f"1 gf = {GF_TO_NEWTON:.7f} N (g₀ = {STANDARD_GRAVITY_MPS2:.5f} m/s²)"
            )
        else:
            self.lbl_formula.setText(
                f"公式：T = Tref × (RPM / RPMref)²  （当前参考点无效：{res.reference_error}）"
            )

        # 4. 更新汇总指标
        if res.total_thrust_gf is not None and res.total_thrust_n is not None:
            self.lbl_total_thrust.setText(
                f"{res.total_thrust_gf:.2f} gf  /  {res.total_thrust_n:.4f} N"
            )
        else:
            self.lbl_total_thrust.setText("—（待补齐有效数据）")

        if res.weight_gf is not None and res.weight_n is not None:
            self.lbl_weight.setText(f"{res.weight_gf:.2f} gf  /  {res.weight_n:.4f} N")
        else:
            self.lbl_weight.setText("—（质量缺失或无效）")

        if res.twr is not None:
            self.lbl_twr.setText(f"{res.twr:.3f}")
        elif res.twr_undefined_reason:
            self.lbl_twr.setText("—（质量为 0，无定义）")
        else:
            self.lbl_twr.setText("—")

        if res.thrust_minus_weight_gf is not None and res.thrust_minus_weight_n is not None:
            self.lbl_diff.setText(
                f"{res.thrust_minus_weight_gf:+.2f} gf  ({res.thrust_minus_weight_n:+.4f} N)"
            )
        else:
            self.lbl_diff.setText("—")

        if res.hover_thrust_per_rotor_gf is not None and res.hover_thrust_per_rotor_n is not None:
            self.lbl_hover_gf.setText(
                f"{res.hover_thrust_per_rotor_gf:.2f} gf  /  {res.hover_thrust_per_rotor_n:.4f} N"
            )
        else:
            self.lbl_hover_gf.setText("—")

        if res.hover_rpm_per_rotor is not None:
            self.lbl_hover_rpm.setText(f"{res.hover_rpm_per_rotor:,.1f} RPM")
            self.btn_align_hover.setEnabled(True)
        else:
            self.lbl_hover_rpm.setText("—")
            self.btn_align_hover.setEnabled(False)

        # 5. 更新状态徽章与边界告警
        pill_style = _STATUS_PILL_STYLES.get(
            res.balance_status_code, _STATUS_PILL_STYLES["INCOMPLETE"]
        )
        self.lbl_status_pill.setStyleSheet(
            f"{pill_style} border-radius:6px; padding:5px 8px; font-size:11px; font-weight:700;"
        )
        self.lbl_status_pill.setText(res.balance_status_text)

        if res.warnings:
            self.lbl_warnings.setText("边界与状态提示：\n• " + "\n• ".join(res.warnings))
            self.lbl_warnings.setVisible(True)
        else:
            self.lbl_warnings.setText("")
            self.lbl_warnings.setVisible(False)
