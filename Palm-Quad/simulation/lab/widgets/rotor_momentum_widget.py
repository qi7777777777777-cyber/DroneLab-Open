"""
Palm Quad Lab V1.2「理想悬停功率对比」纯离线中文教学交互面板。

功能与边界：
- 共享总推力 T (默认 100 N) 与空气密度 ρ (默认 1.225 kg/m³)。
- 方案 A / 方案 B 各自独立可调桨数 N (默认 4 / 4) 与单桨直径 D (默认 0.5 / 1 m)，
  所有参数均支持滑杆与精确数字双向联动。
- 左侧实时联动等比旋翼扫掠圆盘与 P理想(D) 曲线，右侧展示双方案功率与差异对比、
  可展开的公式/数值代入/单位/模型假设，以及一键「恢复示例」。
- 零推力归零、严格拒绝无效直径/桨数/密度/负推力、缺实测 C_T 明确不推算唯一转速。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtWidgets import (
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
    QVBoxLayout,
    QWidget,
)

from rotor_calc import parse_optional_float
from rotor_momentum import (
    DEFAULT_AIR_DENSITY_KG_M3,
    DEFAULT_SCHEME_A_COUNT,
    DEFAULT_SCHEME_A_DIAMETER_M,
    DEFAULT_SCHEME_B_COUNT,
    DEFAULT_SCHEME_B_DIAMETER_M,
    DEFAULT_TOTAL_THRUST_N,
    DENSITY_SLIDER_MAX,
    DENSITY_SLIDER_MIN,
    DIAMETER_SLIDER_MAX_M,
    DIAMETER_SLIDER_MIN_M,
    NO_CT_RPM_NOTE,
    ROTOR_COUNT_SLIDER_MAX,
    ROTOR_COUNT_SLIDER_MIN,
    THRUST_SLIDER_MAX_N,
    MomentumCompareResult,
    build_formula_breakdown_text,
    evaluate_momentum_from_texts,
    parse_positive_int,
)
from widgets.rotor_momentum_canvas import RotorMomentumCanvas

_STATUS_PILL_STYLES: dict[str, str] = {
    "OK": "background-color:#064E3B; color:#6EE7B7; border:1px solid #10B981;",
    "ZERO_THRUST": "background-color:#334155; color:#CBD5E1; border:1px solid #64748B;",
    "PARTIAL_INVALID": "background-color:#451A03; color:#FDE68A; border:1px solid #D97706;",
    "INVALID_INPUT": "background-color:#7F1D1D; color:#FCA5A5; border:1px solid #EF4444;",
}

_EDIT_VALID_STYLE = "font-family:Consolas, monospace; font-weight:600;"
_EDIT_INVALID_STYLE = (
    "font-family:Consolas, monospace; font-weight:700; "
    "border:1px solid #EF4444; background-color:#2D1215; color:#FECACA;"
)


def _fmt_edit_float(val: float) -> str:
    if abs(val - round(val)) < 1e-6:
        return str(int(round(val)))
    return f"{val:.6g}"


def _clamp_int(val: float, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(round(val))))


class RotorMomentumWidget(QWidget):
    """V1.2 双方案理想悬停功率对比（一维动量理论）教学工作区。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._updating_ui: bool = False
        self._result: MomentumCompareResult = evaluate_momentum_from_texts(
            str(DEFAULT_TOTAL_THRUST_N),
            str(DEFAULT_AIR_DENSITY_KG_M3),
            str(DEFAULT_SCHEME_A_COUNT),
            str(DEFAULT_SCHEME_A_DIAMETER_M),
            str(DEFAULT_SCHEME_B_COUNT),
            str(DEFAULT_SCHEME_B_DIAMETER_M),
        )

        self._build_ui()
        self._connect_signals()
        self.restore_example()

    # ------------------------------------------------------------------
    # UI 构建
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        # --- 左栏：可视化画布 + 核心差异与无 CT 说明 + 动态边界警告 ---
        left_col = QWidget()
        left_lay = QVBoxLayout(left_col)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(6)

        canvas_card = QFrame()
        canvas_card.setObjectName("CardFrame")
        c_lay = QVBoxLayout(canvas_card)
        c_lay.setContentsMargins(5, 5, 5, 5)
        c_lay.setSpacing(4)

        self.canvas = RotorMomentumCanvas()
        c_lay.addWidget(self.canvas, stretch=1)
        left_lay.addWidget(canvas_card, stretch=1)

        # 差异结论 + 缺 CT 不推转速常驻卡片
        note_card = QFrame()
        note_card.setStyleSheet(
            "QFrame { background-color:#102235; border:1px solid #0284C7; border-radius:7px; }"
        )
        n_lay = QVBoxLayout(note_card)
        n_lay.setContentsMargins(10, 6, 10, 6)
        n_lay.setSpacing(3)

        self.lbl_diff_summary = QLabel("")
        self.lbl_diff_summary.setWordWrap(True)
        self.lbl_diff_summary.setStyleSheet(
            "color:#F0F9FF; font-size:11px; font-weight:700; border:none; background:transparent;"
        )
        n_lay.addWidget(self.lbl_diff_summary)

        self.lbl_no_ct_note = QLabel(f"边界声明：{NO_CT_RPM_NOTE}")
        self.lbl_no_ct_note.setWordWrap(True)
        self.lbl_no_ct_note.setStyleSheet(
            "color:#BAE6FD; font-size:10px; border:none; background:transparent;"
        )
        n_lay.addWidget(self.lbl_no_ct_note)
        left_lay.addWidget(note_card)

        # 动态警告区
        self.lbl_warnings = QLabel("")
        self.lbl_warnings.setWordWrap(True)
        self.lbl_warnings.setVisible(False)
        self.lbl_warnings.setStyleSheet(
            "background-color:#3B1518; color:#FECACA; border:1px solid #EF4444; "
            "border-radius:6px; padding:5px 9px; font-size:11px;"
        )
        left_lay.addWidget(self.lbl_warnings)

        # --- 右栏：可滚动输入、双方案对比结果与可展开公式 ---
        right_scroll = QScrollArea()
        self._scroll = right_scroll
        right_scroll.setWidgetResizable(True)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        right_scroll.setMinimumWidth(430)

        right_container = QWidget()
        right_container.setStyleSheet("background-color: transparent;")
        r_lay = QVBoxLayout(right_container)
        r_lay.setContentsMargins(4, 2, 8, 8)
        r_lay.setSpacing(6)

        # (A) 共享工况参数卡片
        shared_card = QFrame()
        shared_card.setObjectName("CardFrame")
        sh_lay = QVBoxLayout(shared_card)
        sh_lay.setContentsMargins(10, 6, 10, 6)
        sh_lay.setSpacing(5)

        sh_hdr = QHBoxLayout()
        sh_title = QLabel("共享悬停工况（SI 单位，A / B 同工况对比）")
        sh_title.setStyleSheet("font-size:12px; font-weight:700; color:#FBBF24; background:transparent;")
        sh_hdr.addWidget(sh_title)
        sh_hdr.addStretch(1)

        self.btn_restore_example = QPushButton("↺ 恢复示例")
        self.btn_restore_example.setFixedHeight(24)
        self.btn_restore_example.setToolTip(
            "恢复默认教学示例：T = 100 N，ρ = 1.225 kg/m³，方案 A (4 桨, 0.5 m) vs 方案 B (4 桨, 1 m)"
        )
        self.btn_restore_example.setStyleSheet(
            "QPushButton { background-color:#1E3A5F; color:#E0F2FE; border:1px solid #0284C7; "
            "border-radius:5px; padding:2px 10px; font-size:11px; font-weight:700; }"
            "QPushButton:hover { background-color:#0369A1; }"
        )
        sh_hdr.addWidget(self.btn_restore_example)
        sh_lay.addLayout(sh_hdr)

        # 总推力 T：滑杆 0..400 映射 0.0..200.0 N (步进 0.5 N)
        self.slider_thrust, self.edit_thrust = self._add_slider_edit_row(
            sh_lay,
            label="总推力 T",
            unit="N",
            slider_min=0,
            slider_max=int(round(THRUST_SLIDER_MAX_N * 2)),
            single_step=2,
            page_step=20,
            placeholder="≥ 0",
        )
        # 空气密度 rho：滑杆 500..1500 映射 0.500..1.500 kg/m³
        self.slider_density, self.edit_density = self._add_slider_edit_row(
            sh_lay,
            label="空气密度 ρ",
            unit="kg/m³",
            slider_min=int(round(DENSITY_SLIDER_MIN * 1000)),
            slider_max=int(round(DENSITY_SLIDER_MAX * 1000)),
            single_step=5,
            page_step=50,
            placeholder="> 0",
        )
        r_lay.addWidget(shared_card)

        # (B) 双方案 A / B 参数卡片
        schemes_card = QFrame()
        schemes_card.setObjectName("CardFrame")
        sc_lay = QVBoxLayout(schemes_card)
        sc_lay.setContentsMargins(10, 6, 10, 6)
        sc_lay.setSpacing(6)

        # 方案 A
        lbl_a = QLabel("方案 A（天青）· 隔离等载桨配置")
        lbl_a.setStyleSheet("font-size:12px; font-weight:700; color:#38BDF8; background:transparent;")
        sc_lay.addWidget(lbl_a)

        self.slider_count_a, self.edit_count_a = self._add_slider_edit_row(
            sc_lay,
            label="A 桨数 N",
            unit="桨",
            slider_min=ROTOR_COUNT_SLIDER_MIN,
            slider_max=ROTOR_COUNT_SLIDER_MAX,
            single_step=1,
            page_step=2,
            placeholder="正整数",
        )
        # 直径滑杆 4..200 映射 0.04..2.00 m (步进 0.01 m)
        self.slider_diam_a, self.edit_diam_a = self._add_slider_edit_row(
            sc_lay,
            label="A 直径 D",
            unit="m",
            slider_min=int(round(DIAMETER_SLIDER_MIN_M * 100)),
            slider_max=int(round(DIAMETER_SLIDER_MAX_M * 100)),
            single_step=1,
            page_step=10,
            placeholder="> 0",
        )

        # 分隔线
        div = QFrame()
        div.setFrameShape(QFrame.HLine)
        div.setStyleSheet("color:#24344D; background-color:#24344D; max-height:1px;")
        sc_lay.addWidget(div)

        # 方案 B
        lbl_b = QLabel("方案 B（翠绿）· 隔离等载桨配置")
        lbl_b.setStyleSheet("font-size:12px; font-weight:700; color:#34D399; background:transparent;")
        sc_lay.addWidget(lbl_b)

        self.slider_count_b, self.edit_count_b = self._add_slider_edit_row(
            sc_lay,
            label="B 桨数 N",
            unit="桨",
            slider_min=ROTOR_COUNT_SLIDER_MIN,
            slider_max=ROTOR_COUNT_SLIDER_MAX,
            single_step=1,
            page_step=2,
            placeholder="正整数",
        )
        self.slider_diam_b, self.edit_diam_b = self._add_slider_edit_row(
            sc_lay,
            label="B 直径 D",
            unit="m",
            slider_min=int(round(DIAMETER_SLIDER_MIN_M * 100)),
            slider_max=int(round(DIAMETER_SLIDER_MAX_M * 100)),
            single_step=1,
            page_step=10,
            placeholder="> 0",
        )
        r_lay.addWidget(schemes_card)

        # (C) 双方案计算结果与差异卡片
        result_card = QFrame()
        result_card.setObjectName("CardFrame")
        res_lay = QVBoxLayout(result_card)
        res_lay.setContentsMargins(10, 6, 10, 6)
        res_lay.setSpacing(5)

        res_hdr = QLabel("理想悬停功率与差异对比（纯理论下界，非实测）")
        res_hdr.setStyleSheet("font-size:12px; font-weight:700; color:#E2E8F0; background:transparent;")
        res_lay.addWidget(res_hdr)

        self.lbl_status_pill = QLabel("")
        self.lbl_status_pill.setWordWrap(True)
        res_lay.addWidget(self.lbl_status_pill)

        # 三列对比表：指标名 | 方案 A | 方案 B | 差异 / 比值
        tbl = QGridLayout()
        tbl.setHorizontalSpacing(6)
        tbl.setVerticalSpacing(4)

        headers = (
            ("指标 (单位)", "#94A3B8", Qt.AlignLeft),
            ("方案 A", "#38BDF8", Qt.AlignRight),
            ("方案 B", "#34D399", Qt.AlignRight),
            ("对比 / 差异", "#FBBF24", Qt.AlignRight),
        )
        for col, (text, color, align) in enumerate(headers):
            h_lbl = QLabel(text)
            h_lbl.setAlignment(align | Qt.AlignVCenter)
            h_lbl.setStyleSheet(f"color:{color}; font-size:10px; font-weight:700; background:transparent;")
            tbl.addWidget(h_lbl, 0, col)

        self._metric_cells: dict[str, tuple[QLabel, QLabel, QLabel]] = {}
        rows = (
            ("ideal_power", "总理想功率 P理想 (W)"),
            ("single_power", "单桨理想功率 P₁ (W)"),
            ("total_area", "总扫掠面积 A总 (m²)"),
            ("disk_loading", "盘载荷 DL (N/m²)"),
            ("induced_v", "理想诱导速度 vi (m/s)"),
            ("power_loading", "理想力效 T/P (N/W)"),
            ("rpm", "转速 RPM"),
        )
        for r_idx, (key, title) in enumerate(rows, start=1):
            t_lbl = QLabel(title)
            t_lbl.setStyleSheet("color:#CBD5E1; font-size:11px; background:transparent;")
            tbl.addWidget(t_lbl, r_idx, 0)

            va = self._make_table_value_label("#E0F2FE")
            vb = self._make_table_value_label("#D1FAE5")
            vd = self._make_table_value_label("#FEF3C7")
            if key == "ideal_power":
                va.setStyleSheet(
                    "font-family:Consolas, monospace; font-size:12px; font-weight:700; "
                    "color:#38BDF8; background-color:#0F172A; border:1px solid #1E3A5F; "
                    "border-radius:4px; padding:2px 5px;"
                )
                vb.setStyleSheet(
                    "font-family:Consolas, monospace; font-size:12px; font-weight:700; "
                    "color:#34D399; background-color:#0F172A; border:1px solid #065F46; "
                    "border-radius:4px; padding:2px 5px;"
                )
                vd.setStyleSheet(
                    "font-family:Consolas, monospace; font-size:11px; font-weight:700; "
                    "color:#FDE68A; background-color:#1E1B12; border:1px solid #92400E; "
                    "border-radius:4px; padding:2px 5px;"
                )
            tbl.addWidget(va, r_idx, 1)
            tbl.addWidget(vb, r_idx, 2)
            tbl.addWidget(vd, r_idx, 3)
            self._metric_cells[key] = (va, vb, vd)

        tbl.setColumnStretch(0, 3)
        tbl.setColumnStretch(1, 2)
        tbl.setColumnStretch(2, 2)
        tbl.setColumnStretch(3, 3)
        res_lay.addLayout(tbl)
        r_lay.addWidget(result_card)

        # (D) 可展开：公式、数值代入、单位与模型假设
        formula_card = QFrame()
        formula_card.setObjectName("CardFrame")
        f_lay = QVBoxLayout(formula_card)
        f_lay.setContentsMargins(10, 6, 10, 6)
        f_lay.setSpacing(5)

        self.btn_toggle_formula = QPushButton("▶ 展开：公式、数值代入、单位与模型假设")
        self.btn_toggle_formula.setCheckable(True)
        self.btn_toggle_formula.setChecked(False)
        self.btn_toggle_formula.setFixedHeight(27)
        self.btn_toggle_formula.setStyleSheet(
            "QPushButton { text-align:left; background-color:#132337; color:#93C5FD; "
            "border:1px solid #1D4E73; border-radius:6px; padding:3px 10px; "
            "font-size:11px; font-weight:700; }"
            "QPushButton:hover { background-color:#1B324D; border-color:#38BDF8; }"
            "QPushButton:checked { background-color:#0C334E; color:#E0F2FE; border-color:#38BDF8; }"
        )
        f_lay.addWidget(self.btn_toggle_formula)

        self.formula_panel = QFrame()
        self.formula_panel.setVisible(False)
        self.formula_panel.setStyleSheet(
            "QFrame { background-color:#0B1220; border:1px solid #24344D; border-radius:6px; }"
        )
        fp_lay = QVBoxLayout(self.formula_panel)
        fp_lay.setContentsMargins(8, 7, 8, 7)
        fp_lay.setSpacing(4)

        self.lbl_formula_detail = QLabel("")
        self.lbl_formula_detail.setWordWrap(True)
        self.lbl_formula_detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_formula_detail.setStyleSheet(
            "font-family:Consolas, 'Microsoft YaHei UI', monospace; font-size:10.5px; "
            "color:#CBD5E1; border:none; background:transparent;"
        )
        fp_lay.addWidget(self.lbl_formula_detail)
        f_lay.addWidget(self.formula_panel)

        r_lay.addWidget(formula_card)
        r_lay.addStretch(1)

        right_scroll.setWidget(right_container)

        self.splitter.addWidget(left_col)
        self.splitter.addWidget(right_scroll)
        self.splitter.setStretchFactor(0, 6)
        self.splitter.setStretchFactor(1, 5)
        self.splitter.setSizes([640, 540])

        root.addWidget(self.splitter, stretch=1)

    def _add_slider_edit_row(
        self,
        parent_layout: QVBoxLayout,
        *,
        label: str,
        unit: str,
        slider_min: int,
        slider_max: int,
        single_step: int,
        page_step: int,
        placeholder: str,
    ) -> tuple[QSlider, QLineEdit]:
        row = QHBoxLayout()
        row.setSpacing(6)

        lbl = QLabel(label)
        lbl.setFixedWidth(74)
        lbl.setStyleSheet("color:#CBD5E1; font-size:11px; font-weight:600; background:transparent;")
        row.addWidget(lbl)

        slider = QSlider(Qt.Horizontal)
        slider.setRange(slider_min, slider_max)
        slider.setSingleStep(single_step)
        slider.setPageStep(page_step)
        row.addWidget(slider, stretch=1)

        edit = QLineEdit()
        edit.setFixedWidth(78)
        edit.setAlignment(Qt.AlignRight)
        edit.setPlaceholderText(placeholder)
        edit.setStyleSheet(_EDIT_VALID_STYLE)
        row.addWidget(edit)

        u_lbl = QLabel(unit)
        u_lbl.setFixedWidth(40)
        u_lbl.setStyleSheet("color:#94A3B8; font-size:11px; background:transparent;")
        row.addWidget(u_lbl)

        parent_layout.addLayout(row)
        return slider, edit

    def _make_table_value_label(self, color: str) -> QLabel:
        lbl = QLabel("—")
        lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lbl.setStyleSheet(
            f"font-family:Consolas, monospace; font-size:11px; font-weight:600; "
            f"color:{color}; background-color:#0F172A; border:1px solid #1E293B; "
            f"border-radius:4px; padding:2px 5px;"
        )
        return lbl

    # ------------------------------------------------------------------
    # 信号连接
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        self.btn_restore_example.clicked.connect(self.restore_example)
        self.btn_toggle_formula.toggled.connect(self._on_formula_toggled)

        # 滑杆 -> 输入框
        self.slider_thrust.valueChanged.connect(
            lambda v: self._on_slider_float_changed(self.edit_thrust, v / 2.0)
        )
        self.slider_density.valueChanged.connect(
            lambda v: self._on_slider_float_changed(self.edit_density, v / 1000.0)
        )
        self.slider_count_a.valueChanged.connect(
            lambda v: self._on_slider_int_changed(self.edit_count_a, v)
        )
        self.slider_diam_a.valueChanged.connect(
            lambda v: self._on_slider_float_changed(self.edit_diam_a, v / 100.0)
        )
        self.slider_count_b.valueChanged.connect(
            lambda v: self._on_slider_int_changed(self.edit_count_b, v)
        )
        self.slider_diam_b.valueChanged.connect(
            lambda v: self._on_slider_float_changed(self.edit_diam_b, v / 100.0)
        )

        # 输入框 -> 滑杆与重算
        self.edit_thrust.textChanged.connect(
            lambda t: self._on_edit_float_changed(
                t, self.slider_thrust, scale=2.0, allow_zero=True
            )
        )
        self.edit_density.textChanged.connect(
            lambda t: self._on_edit_float_changed(
                t, self.slider_density, scale=1000.0, allow_zero=False
            )
        )
        self.edit_count_a.textChanged.connect(
            lambda t: self._on_edit_int_changed(t, self.slider_count_a)
        )
        self.edit_diam_a.textChanged.connect(
            lambda t: self._on_edit_float_changed(
                t, self.slider_diam_a, scale=100.0, allow_zero=False
            )
        )
        self.edit_count_b.textChanged.connect(
            lambda t: self._on_edit_int_changed(t, self.slider_count_b)
        )
        self.edit_diam_b.textChanged.connect(
            lambda t: self._on_edit_float_changed(
                t, self.slider_diam_b, scale=100.0, allow_zero=False
            )
        )

    # ------------------------------------------------------------------
    # 公共接口（交互与离线测试）
    # ------------------------------------------------------------------

    @property
    def current_result(self) -> MomentumCompareResult:
        return self._result

    @property
    def is_formula_expanded(self) -> bool:
        return self.btn_toggle_formula.isChecked()

    def set_formula_expanded(self, expanded: bool) -> None:
        self.btn_toggle_formula.setChecked(bool(expanded))

    def restore_example(self) -> None:
        """一键恢复默认教学对比示例：100 N、1.225 kg/m³、4 桨 0.5 m vs 4 桨 1 m。"""
        self._updating_ui = True
        try:
            self.edit_thrust.setText(_fmt_edit_float(DEFAULT_TOTAL_THRUST_N))
            self.slider_thrust.setValue(_clamp_int(DEFAULT_TOTAL_THRUST_N * 2.0, self.slider_thrust.minimum(), self.slider_thrust.maximum()))

            self.edit_density.setText(_fmt_edit_float(DEFAULT_AIR_DENSITY_KG_M3))
            self.slider_density.setValue(_clamp_int(DEFAULT_AIR_DENSITY_KG_M3 * 1000.0, self.slider_density.minimum(), self.slider_density.maximum()))

            self.edit_count_a.setText(str(DEFAULT_SCHEME_A_COUNT))
            self.slider_count_a.setValue(DEFAULT_SCHEME_A_COUNT)

            self.edit_diam_a.setText(_fmt_edit_float(DEFAULT_SCHEME_A_DIAMETER_M))
            self.slider_diam_a.setValue(_clamp_int(DEFAULT_SCHEME_A_DIAMETER_M * 100.0, self.slider_diam_a.minimum(), self.slider_diam_a.maximum()))

            self.edit_count_b.setText(str(DEFAULT_SCHEME_B_COUNT))
            self.slider_count_b.setValue(DEFAULT_SCHEME_B_COUNT)

            self.edit_diam_b.setText(_fmt_edit_float(DEFAULT_SCHEME_B_DIAMETER_M))
            self.slider_diam_b.setValue(_clamp_int(DEFAULT_SCHEME_B_DIAMETER_M * 100.0, self.slider_diam_b.minimum(), self.slider_diam_b.maximum()))
        finally:
            self._updating_ui = False
        self._recompute_from_ui()

    def set_inputs_text(
        self,
        *,
        thrust: str | None = None,
        density: str | None = None,
        count_a: str | None = None,
        diam_a: str | None = None,
        count_b: str | None = None,
        diam_b: str | None = None,
    ) -> None:
        """按文本批量或局部更新输入框并触发同步与重算。"""
        if thrust is not None:
            self.edit_thrust.setText(thrust)
        if density is not None:
            self.edit_density.setText(density)
        if count_a is not None:
            self.edit_count_a.setText(count_a)
        if diam_a is not None:
            self.edit_diam_a.setText(diam_a)
        if count_b is not None:
            self.edit_count_b.setText(count_b)
        if diam_b is not None:
            self.edit_diam_b.setText(diam_b)

    # ------------------------------------------------------------------
    # 内部联动处理
    # ------------------------------------------------------------------

    def _on_formula_toggled(self, checked: bool) -> None:
        self.formula_panel.setVisible(checked)
        if checked:
            self.btn_toggle_formula.setText("▼ 收起：公式、数值代入、单位与模型假设")
            QTimer.singleShot(0, self._reveal_formula)
        else:
            self.btn_toggle_formula.setText("▶ 展开：公式、数值代入、单位与模型假设")
            self._scroll.verticalScrollBar().setValue(0)

    def _reveal_formula(self) -> None:
        if self.btn_toggle_formula.isChecked():
            y = self.btn_toggle_formula.mapTo(self._scroll.widget(), QPoint()).y()
            self._scroll.verticalScrollBar().setValue(max(0, y - 8))

    def _on_slider_float_changed(self, edit: QLineEdit, value: float) -> None:
        if self._updating_ui:
            return
        self._updating_ui = True
        try:
            edit.setText(_fmt_edit_float(value))
        finally:
            self._updating_ui = False
        self._recompute_from_ui()

    def _on_slider_int_changed(self, edit: QLineEdit, value: int) -> None:
        if self._updating_ui:
            return
        self._updating_ui = True
        try:
            edit.setText(str(int(value)))
        finally:
            self._updating_ui = False
        self._recompute_from_ui()

    def _on_edit_float_changed(
        self, text: str, slider: QSlider, *, scale: float, allow_zero: bool
    ) -> None:
        if self._updating_ui:
            return
        val, err = parse_optional_float(text)
        ok = (err is None and val is not None and (val >= 0.0 if allow_zero else val > 0.0))
        if ok and val is not None:
            self._updating_ui = True
            try:
                slider.setValue(_clamp_int(val * scale, slider.minimum(), slider.maximum()))
            finally:
                self._updating_ui = False
        self._recompute_from_ui()

    def _on_edit_int_changed(self, text: str, slider: QSlider) -> None:
        if self._updating_ui:
            return
        val, err = parse_positive_int(text)
        if err is None and val is not None:
            self._updating_ui = True
            try:
                slider.setValue(_clamp_int(float(val), slider.minimum(), slider.maximum()))
            finally:
                self._updating_ui = False
        self._recompute_from_ui()

    # ------------------------------------------------------------------
    # 计算与视图刷新
    # ------------------------------------------------------------------

    def _recompute_from_ui(self) -> None:
        res = evaluate_momentum_from_texts(
            self.edit_thrust.text(),
            self.edit_density.text(),
            self.edit_count_a.text(),
            self.edit_diam_a.text(),
            self.edit_count_b.text(),
            self.edit_diam_b.text(),
        )
        self._result = res
        self._apply_result_to_ui(res)

    def _apply_result_to_ui(self, res: MomentumCompareResult) -> None:
        # 1. 更新输入框校验高亮
        self.edit_thrust.setStyleSheet(_EDIT_VALID_STYLE if res.thrust_valid else _EDIT_INVALID_STYLE)
        self.edit_density.setStyleSheet(_EDIT_VALID_STYLE if res.density_valid else _EDIT_INVALID_STYLE)
        self.edit_count_a.setStyleSheet(_EDIT_VALID_STYLE if res.scheme_a.rotor_count_valid else _EDIT_INVALID_STYLE)
        self.edit_diam_a.setStyleSheet(_EDIT_VALID_STYLE if res.scheme_a.diameter_valid else _EDIT_INVALID_STYLE)
        self.edit_count_b.setStyleSheet(_EDIT_VALID_STYLE if res.scheme_b.rotor_count_valid else _EDIT_INVALID_STYLE)
        self.edit_diam_b.setStyleSheet(_EDIT_VALID_STYLE if res.scheme_b.diameter_valid else _EDIT_INVALID_STYLE)

        # 2. 更新画布
        self.canvas.set_result(res)

        # 3. 更新状态条与总结
        pill_style = _STATUS_PILL_STYLES.get(res.solve_status_code, _STATUS_PILL_STYLES["INVALID_INPUT"])
        self.lbl_status_pill.setStyleSheet(
            f"{pill_style} border-radius:6px; padding:4px 8px; font-size:11px; font-weight:700;"
        )
        self.lbl_status_pill.setText(res.solve_status_text)
        self.lbl_diff_summary.setText(res.comparison_summary_text)

        # 4. 更新对比表
        sa, sb = res.scheme_a, res.scheme_b

        # 总理想功率
        va, vb, vd = self._metric_cells["ideal_power"]
        va.setText(f"{sa.ideal_power_w:.2f}" if sa.ideal_power_w is not None else "—")
        vb.setText(f"{sb.ideal_power_w:.2f}" if sb.ideal_power_w is not None else "—")
        if res.power_ratio_a_over_b is not None and res.power_diff_b_minus_a_w is not None:
            vd.setText(f"{res.power_diff_b_minus_a_w:+.1f} W ({res.power_ratio_a_over_b:.3f}×)")
        elif res.solve_status_code == "ZERO_THRUST":
            vd.setText("0.0 W (比值无定义)")
        else:
            vd.setText("—")

        # 单桨理想功率
        va, vb, vd = self._metric_cells["single_power"]
        va.setText(f"{sa.ideal_power_per_rotor_w:.2f}" if sa.ideal_power_per_rotor_w is not None else "—")
        vb.setText(f"{sb.ideal_power_per_rotor_w:.2f}" if sb.ideal_power_per_rotor_w is not None else "—")
        if sa.ideal_power_per_rotor_w is not None and sb.ideal_power_per_rotor_w is not None:
            vd.setText(f"{sb.ideal_power_per_rotor_w - sa.ideal_power_per_rotor_w:+.2f} W")
        else:
            vd.setText("—")

        # 总扫掠面积
        va, vb, vd = self._metric_cells["total_area"]
        va.setText(f"{sa.total_disk_area_m2:.4f}" if sa.total_disk_area_m2 is not None else "—")
        vb.setText(f"{sb.total_disk_area_m2:.4f}" if sb.total_disk_area_m2 is not None else "—")
        vd.setText(f"B/A = {res.area_ratio_b_over_a:.2f}×" if res.area_ratio_b_over_a is not None else "—")

        # 盘载荷
        va, vb, vd = self._metric_cells["disk_loading"]
        va.setText(f"{sa.disk_loading_n_per_m2:.2f}" if sa.disk_loading_n_per_m2 is not None else "—")
        vb.setText(f"{sb.disk_loading_n_per_m2:.2f}" if sb.disk_loading_n_per_m2 is not None else "—")
        if res.disk_loading_ratio_a_over_b is not None:
            vd.setText(f"A/B = {res.disk_loading_ratio_a_over_b:.2f}×")
        elif res.solve_status_code == "ZERO_THRUST":
            vd.setText("0 (零推力)")
        else:
            vd.setText("—")

        # 理想诱导速度
        va, vb, vd = self._metric_cells["induced_v"]
        va.setText(f"{sa.induced_velocity_mps:.3f}" if sa.induced_velocity_mps is not None else "—")
        vb.setText(f"{sb.induced_velocity_mps:.3f}" if sb.induced_velocity_mps is not None else "—")
        if res.induced_vel_ratio_a_over_b is not None:
            vd.setText(f"A/B = {res.induced_vel_ratio_a_over_b:.3f}×")
        elif res.solve_status_code == "ZERO_THRUST":
            vd.setText("0 (零推力)")
        else:
            vd.setText("—")

        # 理想力效 T/P
        va, vb, vd = self._metric_cells["power_loading"]
        if sa.power_loading_n_per_w is not None:
            va.setText(f"{sa.power_loading_n_per_w:.4f}")
        elif sa.status_code == "ZERO_THRUST":
            va.setText("无定义")
        else:
            va.setText("—")

        if sb.power_loading_n_per_w is not None:
            vb.setText(f"{sb.power_loading_n_per_w:.4f}")
        elif sb.status_code == "ZERO_THRUST":
            vb.setText("无定义")
        else:
            vb.setText("—")

        if sa.power_loading_n_per_w is not None and sb.power_loading_n_per_w is not None:
            vd.setText(f"B/A = {sb.power_loading_n_per_w / sa.power_loading_n_per_w:.3f}×")
        elif res.solve_status_code == "ZERO_THRUST":
            vd.setText("0/0 无定义")
        else:
            vd.setText("—")

        # 转速 RPM（恒不推算）
        va, vb, vd = self._metric_cells["rpm"]
        va.setText("—")
        vb.setText("—")
        vd.setText("缺 C_T 不推转速")

        # 5. 更新可展开公式代入与假设文本
        self.lbl_formula_detail.setText(build_formula_breakdown_text(res))

        # 6. 动态边界警告
        if res.warnings:
            self.lbl_warnings.setText("边界与输入提示：\n• " + "\n• ".join(res.warnings))
            self.lbl_warnings.setVisible(True)
        else:
            self.lbl_warnings.setText("")
            self.lbl_warnings.setVisible(False)
