"""
Palm Quad Lab V1.3「静态螺旋桨实验数据与平方律对照」PySide6 + PyQtGraph 中文教学交互页。

核心职责：
- 离线导入 UIUC 单型号静态三列文本（RPM、CT、CP），明确展示型号、来源、SHA-256 摘要、有效 RPM 区间与虚构/导入标识。
- 提供内置虚构教学算例与打开 UIUC 原数据/引用页面的外部链接，不内置也不自动下载任何真实 UIUC 数据。
- 联动展示推力 T(RPM)、轴功率 P轴(RPM) 与固定 C_T / C_P 平方律曲线、残差与逐点隐藏留一对照图（LOO）。
- 严格校验并拒绝混型号、混单位、非有限值、冲突重复 RPM、无效直径/密度与越界外推；出错时清除过期物理结果。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from static_props import (
    DEFAULT_AIR_DENSITY_KG_M3,
    FICTIONAL_DEFAULT_DIAMETER_M,
    MODEL_VERSION,
    STATIC_PROP_ASSUMPTIONS,
    UIUC_CITATION_URL,
    UIUC_VOLUME1_URL,
    RpmQueryResult,
    StaticPropAnalysis,
    StaticPropDataset,
    StaticPropError,
    analyze_static_prop,
    build_fictional_teaching_dataset,
    load_uiuc_static_file,
    parse_density_kg_m3,
    parse_diameter_to_m,
    parse_uiuc_static_text,
    query_rpm,
    sample_static_curves,
)

_PAGE_STYLE = """
QWidget#StaticPropsPage {
    background-color: #0F172A;
    color: #E2E8F0;
}
QFrame#CardFrame {
    background-color: #111827;
    border: 1px solid #243247;
    border-radius: 6px;
}
QLabel {
    color: #CBD5E1;
}
QLineEdit, QComboBox {
    background-color: #0B1220;
    color: #F1F5F9;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 3px 6px;
    font-family: Consolas, monospace;
}
QPushButton {
    background-color: #1E293B;
    color: #E2E8F0;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 4px 10px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #273549;
    border-color: #38BDF8;
}
QPushButton#PrimaryBtn {
    background-color: #0E7490;
    border-color: #22D3EE;
    color: #ECFEFF;
}
QPushButton#PrimaryBtn:hover {
    background-color: #0891B2;
}
QTableWidget {
    background-color: #0B1220;
    alternate-background-color: #111827;
    color: #E2E8F0;
    gridline-color: #1E293B;
    border: 1px solid #243247;
    font-family: Consolas, monospace;
    font-size: 11px;
}
QHeaderView::section {
    background-color: #1E293B;
    color: #94A3B8;
    border: 1px solid #243247;
    padding: 3px 4px;
    font-weight: 700;
    font-size: 11px;
}
"""

_BANNER_FICTIONAL = (
    "background-color:#3B2305; color:#FDE68A; border:1px solid #D97706; "
    "border-radius:4px; padding:4px 8px; font-weight:600;"
)
_BANNER_IMPORTED = (
    "background-color:#064E3B; color:#6EE7B7; border:1px solid #10B981; "
    "border-radius:4px; padding:4px 8px; font-weight:600;"
)
_BANNER_ERROR = (
    "background-color:#7F1D1D; color:#FECACA; border:1px solid #EF4444; "
    "border-radius:4px; padding:5px 8px; font-weight:600;"
)
_EDIT_INVALID_STYLE = (
    "background-color:#2D1215; color:#FECACA; border:1px solid #EF4444; "
    "border-radius:4px; padding:3px 6px; font-family:Consolas, monospace; font-weight:700;"
)


def _fmt_num(val: float | None, digits: int = 4) -> str:
    if val is None:
        return "—"
    return f"{val:.{digits}f}"


class StaticPropsPage(QWidget):
    """V1.3 静态螺旋桨实验数据、平方律对比、残差与逐点隐藏留一对照页（无构造参数）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("StaticPropsPage")
        self.setStyleSheet(_PAGE_STYLE)
        pg.setConfigOptions(antialias=True, background="#0B1220", foreground="#CBD5E1")

        self._updating_ui: bool = False
        self._dataset: StaticPropDataset = build_fictional_teaching_dataset()
        self._analysis: StaticPropAnalysis | None = None
        self._last_query: RpmQueryResult | None = None
        self._last_error: str | None = None

        self._build_ui()
        self._connect_signals()
        self.load_fictional_case()

    # ------------------------------------------------------------------
    # 只读状态属性（便于集成方与测试核对）
    # ------------------------------------------------------------------

    @property
    def current_dataset(self) -> StaticPropDataset:
        return self._dataset

    @property
    def current_analysis(self) -> StaticPropAnalysis | None:
        return self._analysis

    @property
    def last_query_result(self) -> RpmQueryResult | None:
        return self._last_query

    @property
    def last_error(self) -> str | None:
        return self._last_error

    # ------------------------------------------------------------------
    # UI 构建
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # --- 顶栏：操作按钮 + UIUC 外部链接 + 数据性质标识 ---
        top_bar = QHBoxLayout()
        top_bar.setSpacing(6)

        title = QLabel(f"V1.3 静态螺旋桨实验数据与平方律对照")
        title.setStyleSheet("color:#22D3EE; font-size:14px; font-weight:700;")
        top_bar.addWidget(title)

        top_bar.addStretch(1)

        self.btn_import_file = QPushButton("离线导入 UIUC 静态文本 (.txt)")
        self.btn_import_file.setObjectName("PrimaryBtn")
        top_bar.addWidget(self.btn_import_file)

        self.btn_load_fictional = QPushButton("加载内置虚构算例")
        top_bar.addWidget(self.btn_load_fictional)

        self.btn_open_uiuc = QPushButton("打开 UIUC 原数据页 ↗")
        self.btn_open_uiuc.setToolTip(f"自行前往 UIUC 数据库下载单型号静态 .txt：{UIUC_VOLUME1_URL}")
        top_bar.addWidget(self.btn_open_uiuc)

        self.btn_open_citation = QPushButton("UIUC 引用说明 ↗")
        self.btn_open_citation.setToolTip(UIUC_CITATION_URL)
        top_bar.addWidget(self.btn_open_citation)

        root.addLayout(top_bar)

        # --- 状态与告警条 ---
        self.lbl_dataset_badge = QLabel()
        self.lbl_dataset_badge.setWordWrap(True)
        root.addWidget(self.lbl_dataset_badge)

        self.lbl_error = QLabel()
        self.lbl_error.setWordWrap(True)
        self.lbl_error.setStyleSheet(_BANNER_ERROR)
        self.lbl_error.setVisible(False)
        root.addWidget(self.lbl_error)

        # --- 主分栏：左控制与汇总 / 右 PyQtGraph 三联图 ---
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.NoFrame)
        left_scroll.setMinimumWidth(330)
        left_scroll.setMaximumWidth(450)

        left_panel = QWidget()
        left_lay = QVBoxLayout(left_panel)
        left_lay.setContentsMargins(0, 0, 4, 0)
        left_lay.setSpacing(6)

        # 1. 来源与摘要卡片
        meta_card = QFrame()
        meta_card.setObjectName("CardFrame")
        meta_grid = QGridLayout(meta_card)
        meta_grid.setContentsMargins(8, 6, 8, 6)
        meta_grid.setSpacing(4)

        meta_hdr = QLabel("单型号来源与校验摘要")
        meta_hdr.setStyleSheet("color:#38BDF8; font-weight:700; font-size:12px;")
        meta_grid.addWidget(meta_hdr, 0, 0, 1, 2)

        self.lbl_model_name = QLabel("—")
        self.lbl_model_name.setWordWrap(True)
        self.lbl_model_name.setStyleSheet("color:#F8FAFC; font-weight:700;")
        self.lbl_source = QLabel("—")
        self.lbl_source.setWordWrap(True)
        self.lbl_sha256 = QLabel("—")
        self.lbl_sha256.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_sha256.setStyleSheet("font-family:Consolas, monospace; font-size:10px; color:#94A3B8;")
        self.lbl_rpm_range = QLabel("—")
        self.lbl_rpm_range.setStyleSheet("font-family:Consolas, monospace; color:#6EE7B7;")

        for row_idx, (k, w) in enumerate(
            (
                ("型号：", self.lbl_model_name),
                ("来源：", self.lbl_source),
                ("SHA-256：", self.lbl_sha256),
                ("有效区间：", self.lbl_rpm_range),
            ),
            start=1,
        ):
            lk = QLabel(k)
            lk.setStyleSheet("color:#94A3B8; font-size:11px;")
            meta_grid.addWidget(lk, row_idx, 0, Qt.AlignTop)
            meta_grid.addWidget(w, row_idx, 1)

        left_lay.addWidget(meta_card)

        # 2. SI 参数与标定点卡片
        param_card = QFrame()
        param_card.setObjectName("CardFrame")
        p_grid = QGridLayout(param_card)
        p_grid.setContentsMargins(8, 6, 8, 6)
        p_grid.setSpacing(5)

        p_hdr = QLabel("物理换算参数（SI）与标定点")
        p_hdr.setStyleSheet("color:#38BDF8; font-weight:700; font-size:12px;")
        p_grid.addWidget(p_hdr, 0, 0, 1, 3)

        p_grid.addWidget(QLabel("桨径 D："), 1, 0)
        self.edit_diameter = QLineEdit(f"{FICTIONAL_DEFAULT_DIAMETER_M:.4f}")
        self.edit_diameter.setPlaceholderText("正实数，不含单位")
        p_grid.addWidget(self.edit_diameter, 1, 1)

        self.combo_diam_unit = QComboBox()
        self.combo_diam_unit.addItems(["m", "mm", "in"])
        self.combo_diam_unit.setFixedWidth(60)
        p_grid.addWidget(self.combo_diam_unit, 1, 2)

        p_grid.addWidget(QLabel("空气密度 ρ："), 2, 0)
        self.edit_density = QLineEdit(f"{DEFAULT_AIR_DENSITY_KG_M3:.3f}")
        p_grid.addWidget(self.edit_density, 2, 1)
        lbl_rho_u = QLabel("kg/m³")
        lbl_rho_u.setStyleSheet("color:#94A3B8; font-size:11px;")
        p_grid.addWidget(lbl_rho_u, 2, 2)

        p_grid.addWidget(QLabel("平方律标定点："), 3, 0)
        self.combo_cal_point = QComboBox()
        p_grid.addWidget(self.combo_cal_point, 3, 1, 1, 2)

        left_lay.addWidget(param_card)

        # 3. 区间内单点查询（严格禁止外推）
        query_card = QFrame()
        query_card.setObjectName("CardFrame")
        q_lay = QVBoxLayout(query_card)
        q_lay.setContentsMargins(8, 6, 8, 6)
        q_lay.setSpacing(4)

        q_hdr = QLabel("区间内转速插值查询（严禁越界外推）")
        q_hdr.setStyleSheet("color:#38BDF8; font-weight:700; font-size:12px;")
        q_lay.addWidget(q_hdr)

        q_row = QHBoxLayout()
        q_row.setSpacing(4)
        self.edit_query_rpm = QLineEdit()
        self.edit_query_rpm.setPlaceholderText("输入区间内 RPM")
        self.btn_query_rpm = QPushButton("查询插值")
        q_row.addWidget(QLabel("RPM："))
        q_row.addWidget(self.edit_query_rpm, 1)
        q_row.addWidget(self.btn_query_rpm)
        q_lay.addLayout(q_row)

        self.lbl_query_result = QLabel("输入有效区间内 RPM 可对比分段线性插值与平方律预测。")
        self.lbl_query_result.setWordWrap(True)
        self.lbl_query_result.setStyleSheet("font-family:Consolas, monospace; font-size:11px; color:#CBD5E1;")
        q_lay.addWidget(self.lbl_query_result)

        left_lay.addWidget(query_card)

        # 4. 逐点隐藏留一对照汇总卡片
        loo_card = QFrame()
        loo_card.setObjectName("CardFrame")
        loo_lay = QVBoxLayout(loo_card)
        loo_lay.setContentsMargins(8, 6, 8, 6)
        loo_lay.setSpacing(4)

        loo_hdr = QLabel("平方律与逐点隐藏留一对照（LOO）汇总")
        loo_hdr.setStyleSheet("color:#38BDF8; font-weight:700; font-size:12px;")
        loo_lay.addWidget(loo_hdr)

        self.lbl_loo_summary = QLabel("—")
        self.lbl_loo_summary.setWordWrap(True)
        self.lbl_loo_summary.setStyleSheet("font-family:Consolas, monospace; font-size:11px; color:#E2E8F0;")
        loo_lay.addWidget(self.lbl_loo_summary)

        self.table_loo = QTableWidget(0, 4)
        self.table_loo.setHorizontalHeaderLabels(["RPM", "固定CT误差%", "留一CT误差%", "留一CP误差%"])
        self.table_loo.setAlternatingRowColors(True)
        self.table_loo.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table_loo.verticalHeader().setVisible(False)
        self.table_loo.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_loo.setMinimumHeight(135)
        self.table_loo.setMaximumHeight(200)
        loo_lay.addWidget(self.table_loo)

        left_lay.addWidget(loo_card)

        # 5. 模型假设与边界声明
        note_card = QFrame()
        note_card.setObjectName("CardFrame")
        n_lay = QVBoxLayout(note_card)
        n_lay.setContentsMargins(8, 6, 8, 6)
        n_lay.setSpacing(3)
        n_hdr = QLabel("物理边界与引用说明")
        n_hdr.setStyleSheet("color:#94A3B8; font-weight:700; font-size:11px;")
        n_lay.addWidget(n_hdr)

        notes_text = "\n".join(f"• {item}" for item in STATIC_PROP_ASSUMPTIONS)
        lbl_notes = QLabel(notes_text)
        lbl_notes.setWordWrap(True)
        lbl_notes.setStyleSheet("color:#94A3B8; font-size:10px;")
        n_lay.addWidget(lbl_notes)
        left_lay.addWidget(note_card)

        left_lay.addStretch(1)
        left_scroll.setWidget(left_panel)
        self.splitter.addWidget(left_scroll)

        # --- 右栏：PyQtGraph 三联图（推力、轴功率、残差与留一对照） ---
        right_panel = QWidget()
        right_lay = QVBoxLayout(right_panel)
        right_lay.setContentsMargins(2, 0, 0, 0)
        right_lay.setSpacing(6)

        top_plots = QHBoxLayout()
        top_plots.setSpacing(6)

        self.plot_thrust = self._make_plot(
            title="静推力 · 插值与平方律",
            y_label="推力 T (N)",
            x_label="转速 (RPM)",
        )
        self.plot_power = self._make_plot(
            title="轴功率 · 插值与立方律",
            y_label="轴功率 P轴 (W)",
            x_label="转速 (RPM)",
        )
        top_plots.addWidget(self.plot_thrust, 1)
        top_plots.addWidget(self.plot_power, 1)
        right_lay.addLayout(top_plots, 11)

        self.plot_residual = self._make_plot(
            title="残差图与逐点隐藏留一对照：固定 C_T 平方律 vs 留一线性插值相对误差 (%)",
            y_label="相对误差 (%)",
            x_label="转速 (RPM)",
        )
        self.plot_residual.addLine(y=0.0, pen=pg.mkPen("#64748B", style=Qt.DashLine, width=1))
        right_lay.addWidget(self.plot_residual, 10)

        # 绑定绘图图元
        self._t_interp_curve = self.plot_thrust.plot(
            pen=pg.mkPen("#22D3EE", width=2), name="分段线性插值（区间内）"
        )
        self._t_sq_curve = self.plot_thrust.plot(
            pen=pg.mkPen("#F59E0B", width=2, style=Qt.DashLine), name="平方律（固定 C_T）"
        )
        self._t_obs_scatter = pg.ScatterPlotItem(
            size=8, brush=pg.mkBrush("#E2E8F0"), pen=pg.mkPen("#0F172A", width=1), name="离散数据点"
        )
        self._t_cal_scatter = pg.ScatterPlotItem(
            size=12, symbol="star", brush=pg.mkBrush("#F43F5E"), pen=pg.mkPen("#FFF1F2", width=1), name="标定点"
        )
        self._t_query_scatter = pg.ScatterPlotItem(
            size=10, symbol="d", brush=pg.mkBrush("#10B981"), pen=pg.mkPen("#ECFDF5", width=1), name="当前查询点"
        )
        self.plot_thrust.addItem(self._t_obs_scatter)
        self.plot_thrust.addItem(self._t_cal_scatter)
        self.plot_thrust.addItem(self._t_query_scatter)

        self._p_interp_curve = self.plot_power.plot(
            pen=pg.mkPen("#38BDF8", width=2), name="分段线性插值（区间内）"
        )
        self._p_sq_curve = self.plot_power.plot(
            pen=pg.mkPen("#FB923C", width=2, style=Qt.DashLine), name="固定 C_P 立方律"
        )
        self._p_obs_scatter = pg.ScatterPlotItem(
            size=8, brush=pg.mkBrush("#E2E8F0"), pen=pg.mkPen("#0F172A", width=1), name="离散数据点"
        )
        self._p_cal_scatter = pg.ScatterPlotItem(
            size=12, symbol="star", brush=pg.mkBrush("#F43F5E"), pen=pg.mkPen("#FFF1F2", width=1), name="标定点"
        )
        self._p_query_scatter = pg.ScatterPlotItem(
            size=10, symbol="d", brush=pg.mkBrush("#10B981"), pen=pg.mkPen("#ECFDF5", width=1), name="当前查询点"
        )
        self.plot_power.addItem(self._p_obs_scatter)
        self.plot_power.addItem(self._p_cal_scatter)
        self.plot_power.addItem(self._p_query_scatter)

        self._r_fixed_ct_curve = self.plot_residual.plot(
            pen=pg.mkPen("#F59E0B", width=2, style=Qt.DashLine),
            symbol="o",
            symbolSize=6,
            symbolBrush="#F59E0B",
            name="固定 C_T 平方律误差 (%)",
        )
        self._r_loo_ct_curve = self.plot_residual.plot(
            pen=pg.mkPen("#22D3EE", width=2),
            symbol="s",
            symbolSize=6,
            symbolBrush="#22D3EE",
            name="留一插值 C_T 误差 (%)",
        )
        self._r_loo_cp_curve = self.plot_residual.plot(
            pen=pg.mkPen("#10B981", width=2),
            symbol="t",
            symbolSize=6,
            symbolBrush="#10B981",
            name="留一插值 C_P 误差 (%)",
        )

        self.splitter.addWidget(right_panel)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([468, 730])
        root.addWidget(self.splitter, 1)

    def _make_plot(self, *, title: str, y_label: str, x_label: str) -> pg.PlotWidget:
        pw = pg.PlotWidget()
        pw.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        pw.setMinimumHeight(210)
        pw.showGrid(x=True, y=True, alpha=0.25)
        pw.setTitle(title, color="#E2E8F0", size="10pt")
        pw.setLabel("left", y_label, color="#94A3B8")
        pw.setLabel("bottom", x_label, color="#94A3B8")
        legend = pw.addLegend(offset=(8, 8))
        legend.setBrush(pg.mkBrush(15, 23, 42, 180))
        legend.setPen(pg.mkPen("#334155"))
        return pw

    def _connect_signals(self) -> None:
        self.btn_import_file.clicked.connect(self._on_open_file_dialog)
        self.btn_load_fictional.clicked.connect(self.load_fictional_case)
        self.btn_open_uiuc.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(UIUC_VOLUME1_URL)))
        self.btn_open_citation.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(UIUC_CITATION_URL)))

        self.edit_diameter.textChanged.connect(self._recompute)
        self.combo_diam_unit.currentIndexChanged.connect(self._recompute)
        self.edit_density.textChanged.connect(self._recompute)
        self.combo_cal_point.currentIndexChanged.connect(self._recompute)

        self.btn_query_rpm.clicked.connect(self.run_rpm_query)
        self.edit_query_rpm.returnPressed.connect(self.run_rpm_query)

    # ------------------------------------------------------------------
    # 公共控制方法（便于集成与自动化测试）
    # ------------------------------------------------------------------

    def load_fictional_case(self) -> StaticPropDataset:
        """加载内置虚构教学算例（非实测，不访问网络）。"""
        ds = build_fictional_teaching_dataset()
        self._apply_dataset(ds, reset_diameter=True)
        return ds

    def import_file(
        self,
        path: str | Path,
        *,
        model_name: str = "",
        source_label: str = "本地导入 UIUC 静态文本",
        source_url: str = "",
    ) -> StaticPropDataset | None:
        """离线导入本地 UIUC 单型号静态文本文件；校验失败时显示错误并保留告警状态。"""
        try:
            ds = load_uiuc_static_file(
                path,
                model_name=model_name,
                source_label=source_label,
                source_url=source_url,
            )
        except StaticPropError as exc:
            self._show_error(f"导入被拒绝（{exc.code}）：{exc}")
            return None
        self._apply_dataset(ds, reset_diameter=True)
        return ds

    def import_text(
        self,
        text: str,
        *,
        model_name: str = "",
        source_label: str = "本地文本导入",
        source_url: str = "",
        filename: str = "",
    ) -> StaticPropDataset | None:
        """离线导入静态文本字符串（便于测试或剪贴板扩展）；校验失败时拒绝并提示。"""
        try:
            ds = parse_uiuc_static_text(
                text,
                model_name=model_name,
                source_label=source_label,
                source_url=source_url,
                filename=filename,
                is_fictional=False,
            )
        except StaticPropError as exc:
            self._show_error(f"导入被拒绝（{exc.code}）：{exc}")
            return None
        self._apply_dataset(ds, reset_diameter=True)
        return ds

    def run_rpm_query(self) -> RpmQueryResult | None:
        """在有效区间 [RPM_min, RPM_max] 内查询单点插值；越界严格拒绝外推。"""
        self._last_query = None
        self._t_query_scatter.setData([], [])
        self._p_query_scatter.setData([], [])

        if self._analysis is None:
            self.lbl_query_result.setText("当前参数无效，请先修正直径与空气密度后再查询。")
            return None

        raw = self.edit_query_rpm.text().strip()
        if not raw:
            self.lbl_query_result.setText(
                f"请输入 [{self._dataset.rpm_min:g}, {self._dataset.rpm_max:g}] RPM 范围内的转速。"
            )
            return None

        try:
            rpm = float(raw)
            res = query_rpm(
                self._dataset,
                rpm,
                self._analysis.diameter_m,
                self._analysis.air_density_kg_m3,
                cal_index=self._analysis.cal_index,
            )
        except (ValueError, StaticPropError) as exc:
            msg = str(exc) if isinstance(exc, StaticPropError) else f"查询转速格式无效：{raw!r}"
            self._show_error(msg)
            self.lbl_query_result.setText(f"已拒绝查询：{msg}")
            self.lbl_query_result.setStyleSheet("font-family:Consolas, monospace; font-size:11px; color:#FCA5A5;")
            return None

        self._clear_error()
        self._last_query = res
        self._t_query_scatter.setData([res.rpm], [res.thrust_interp_n])
        self._p_query_scatter.setData([res.rpm], [res.shaft_power_interp_w])
        self.lbl_query_result.setStyleSheet("font-family:Consolas, monospace; font-size:11px; color:#A7F3D0;")
        self.lbl_query_result.setText(
            f"RPM = {res.rpm:g}（插值区间 [{res.bracket_rpm_low:g}, {res.bracket_rpm_high:g}]）\n"
            f"插值：C_T = {res.ct_interp:.5f}，C_P = {res.cp_interp:.5f}\n"
            f"推力：插值 {res.thrust_interp_n:.4f} N ｜ 平方律 {res.thrust_square_law_n:.4f} N（差 {res.thrust_diff_pct:+.2f}%）\n"
            f"轴功：插值 {res.shaft_power_interp_w:.3f} W ｜ 固定C_P {res.shaft_power_fixed_cp_w:.3f} W（差 {res.power_diff_pct:+.2f}%）"
        )
        return res

    # ------------------------------------------------------------------
    # 内部刷新与渲染
    # ------------------------------------------------------------------

    def _on_open_file_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "离线导入 UIUC 单型号静态数据（RPM CT CP）",
            "",
            "UIUC 静态文本 (*.txt *.dat *.csv);;所有文件 (*.*)",
        )
        if not path:
            return
        self.import_file(path)

    def _apply_dataset(self, ds: StaticPropDataset, *, reset_diameter: bool) -> None:
        self._updating_ui = True
        try:
            self._dataset = ds
            self._last_query = None
            self.edit_query_rpm.clear()
            self.lbl_query_result.setStyleSheet("font-family:Consolas, monospace; font-size:11px; color:#CBD5E1;")
            self.lbl_query_result.setText(
                f"有效查询区间：[{ds.rpm_min:g}, {ds.rpm_max:g}] RPM（严禁越界外推）。"
            )

            self.lbl_model_name.setText(ds.model_name)
            self.lbl_source.setText(ds.source_label)
            self.lbl_sha256.setText(ds.sha256)
            dup_note = f"（已折叠 {ds.duplicate_exact_count} 条完全重复行）" if ds.duplicate_exact_count else ""
            self.lbl_rpm_range.setText(
                f"[{ds.rpm_min:g}, {ds.rpm_max:g}] RPM · 共 {ds.point_count} 点{dup_note}"
            )

            if ds.is_fictional:
                self.lbl_dataset_badge.setStyleSheet(_BANNER_FICTIONAL)
                self.lbl_dataset_badge.setText(
                    "【虚构教学算例 · 非实测】当前为内置合成数据，仅用于演示平方律偏差与留一插值；"
                    "未打包任何真实 UIUC 文件，可点击右上角打开 UIUC 官网自行下载后离线导入。"
                )
            else:
                self.lbl_dataset_badge.setStyleSheet(_BANNER_IMPORTED)
                self.lbl_dataset_badge.setText(
                    f"【单型号离线导入 · {MODEL_VERSION}】型号：{ds.model_name} ｜ "
                    f"轴功率不含电机/电调损耗，严禁外推至区间外或其他型号。"
                )

            self.combo_cal_point.clear()
            for i, pt in enumerate(ds.rows):
                self.combo_cal_point.addItem(
                    f"#{i + 1} · {pt.rpm:g} RPM (CT={pt.ct:.4f}, CP={pt.cp:.4f})",
                    userData=i,
                )
            self.combo_cal_point.setCurrentIndex(ds.default_cal_index)

            if reset_diameter and ds.default_diameter_m is not None:
                self.combo_diam_unit.setCurrentText("m")
                self.edit_diameter.setText(f"{ds.default_diameter_m:.4f}")
        finally:
            self._updating_ui = False

        self._clear_error()
        self._recompute()

    def _recompute(self) -> None:
        if self._updating_ui:
            return

        self.edit_diameter.setStyleSheet("")
        self.edit_density.setStyleSheet("")

        try:
            d_m = parse_diameter_to_m(self.edit_diameter.text(), self.combo_diam_unit.currentText())
        except StaticPropError as exc:
            self.edit_diameter.setStyleSheet(_EDIT_INVALID_STYLE)
            self._invalidate_analysis(f"桨径无效：{exc}")
            return

        try:
            rho = parse_density_kg_m3(self.edit_density.text())
        except StaticPropError as exc:
            self.edit_density.setStyleSheet(_EDIT_INVALID_STYLE)
            self._invalidate_analysis(f"空气密度无效：{exc}")
            return

        cal_idx = self.combo_cal_point.currentIndex()
        if cal_idx < 0 or cal_idx >= self._dataset.point_count:
            cal_idx = self._dataset.default_cal_index

        try:
            analysis = analyze_static_prop(self._dataset, d_m, rho, cal_index=cal_idx)
        except StaticPropError as exc:
            self._invalidate_analysis(f"分析计算失败：{exc}")
            return

        self._clear_error()
        self._analysis = analysis
        self._render_analysis(analysis)
        if self.edit_query_rpm.text().strip():
            self.run_rpm_query()

    def _invalidate_analysis(self, message: str) -> None:
        self._analysis = None
        self._last_query = None
        self._show_error(message)
        self.lbl_loo_summary.setText("参数无效，已清除过期计算结果。")
        self.table_loo.setRowCount(0)
        for item in (
            self._t_interp_curve,
            self._t_sq_curve,
            self._p_interp_curve,
            self._p_sq_curve,
            self._r_fixed_ct_curve,
            self._r_loo_ct_curve,
            self._r_loo_cp_curve,
        ):
            item.setData([], [])
        for sc in (
            self._t_obs_scatter,
            self._t_cal_scatter,
            self._t_query_scatter,
            self._p_obs_scatter,
            self._p_cal_scatter,
            self._p_query_scatter,
        ):
            sc.setData([], [])

    def _render_analysis(self, analysis: StaticPropAnalysis) -> None:
        curves = sample_static_curves(analysis, num_points=120)
        rpms_c = np.asarray(curves["rpm"], dtype=float)
        self._t_interp_curve.setData(rpms_c, np.asarray(curves["thrust_interp_n"], dtype=float))
        self._t_sq_curve.setData(rpms_c, np.asarray(curves["thrust_square_law_n"], dtype=float))
        self._p_interp_curve.setData(rpms_c, np.asarray(curves["power_interp_w"], dtype=float))
        self._p_sq_curve.setData(rpms_c, np.asarray(curves["power_fixed_cp_w"], dtype=float))

        pts = analysis.points
        rpms_pts = [p.rpm for p in pts]
        t_pts = [p.thrust_n for p in pts]
        p_pts = [p.shaft_power_w for p in pts]
        cal_pt = pts[analysis.cal_index]

        self._t_obs_scatter.setData(rpms_pts, t_pts)
        self._t_cal_scatter.setData([cal_pt.rpm], [cal_pt.thrust_n])
        self._p_obs_scatter.setData(rpms_pts, p_pts)
        self._p_cal_scatter.setData([cal_pt.rpm], [cal_pt.shaft_power_w])

        # 残差与留一图
        self._r_fixed_ct_curve.setData(rpms_pts, [p.fixed_ct_rel_err_pct for p in pts])
        loo = analysis.loo
        if loo.points:
            loo_rpms = [r.rpm for r in loo.points]
            self._r_loo_ct_curve.setData(loo_rpms, [r.interp_ct_rel_err_pct for r in loo.points])
            self._r_loo_cp_curve.setData(loo_rpms, [r.interp_cp_rel_err_pct for r in loo.points])
        else:
            self._r_loo_ct_curve.setData([], [])
            self._r_loo_cp_curve.setData([], [])

        # 更新留一汇总文本与明细表
        lines = [
            f"SI 参数：D = {analysis.diameter_m:.4f} m，ρ = {analysis.air_density_kg_m3:.3f} kg/m³",
            f"标定点：#{loo.cal_index + 1} · {loo.cal_rpm:g} RPM（C_T={loo.cal_ct:.4f}，C_P={loo.cal_cp:.4f}）",
            f"全点（除标定 {loo.all_non_cal_count} 点）固定 C_T MAPE：{loo.all_non_cal_fixed_ct_mape_pct:.2f}%",
            f"两端点固定 C_T 误差：低速 {loo.low_end_fixed_ct_err_pct:+.2f}% ｜ 高速 {loo.high_end_fixed_ct_err_pct:+.2f}%",
        ]
        if loo.loo_count > 0:
            lines.extend(
                [
                    f"内部留一对照（共 {loo.loo_count} 点，排除两端与标定点）：",
                    f"  • 固定 C_T 平方律：MAPE {_fmt_num(loo.fixed_ct_mape_pct)}%（最大 {_fmt_num(loo.fixed_ct_max_ape_pct)}%）",
                    f"  • 留一插值 C_T：   MAPE {_fmt_num(loo.interp_ct_mape_pct)}%（最大 {_fmt_num(loo.interp_ct_max_ape_pct)}%）",
                    f"  • 留一插值 C_P：   MAPE {_fmt_num(loo.interp_cp_mape_pct)}%（最大 {_fmt_num(loo.interp_cp_max_ape_pct)}%）",
                ]
            )
        else:
            lines.append("内部留一对照：当前内部点不足（需至少 3 个点且有非标定内部点）。")

        self.lbl_loo_summary.setText("\n".join(lines))

        self.table_loo.setRowCount(len(loo.points))
        for r_idx, item in enumerate(loo.points):
            vals = (
                f"{item.rpm:g}",
                f"{item.fixed_ct_rel_err_pct:+.3f}",
                f"{item.interp_ct_rel_err_pct:+.3f}",
                f"{item.interp_cp_rel_err_pct:+.3f}",
            )
            for c_idx, txt in enumerate(vals):
                cell = QTableWidgetItem(txt)
                cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table_loo.setItem(r_idx, c_idx, cell)

    def _show_error(self, message: str) -> None:
        self._last_error = message
        self.lbl_error.setText(message)
        self.lbl_error.setVisible(True)

    def _clear_error(self) -> None:
        self._last_error = None
        self.lbl_error.clear()
        self.lbl_error.setVisible(False)
