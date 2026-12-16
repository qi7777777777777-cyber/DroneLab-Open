"""V2.0 整机预算与续航分析页（PySide6 + PyQtGraph 中文界面）。"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from vehicle_core import DEFAULTS, evaluate

MODEL_VERSION = "V2.0"

ASSUMPTIONS_TEXT = (
    "整机悬停收支估算（理论/实测曲线分列）：电池增重同步重算总质量与悬停功率；"
    "空机质量已含全部推进系统；缺效率或可用电量不报确定续航；结果仅供离线教学与方案初筛，非实测续航或硬件选型结论。"
)

_STYLE = """
QWidget#VehiclePage {
    background-color: #0F172A;
    color: #E2E8F0;
}
QFrame#PanelCard, QFrame#KpiCard {
    background-color: #111827;
    border: 1px solid #243247;
    border-radius: 6px;
}
QFrame#KpiCardHighlight {
    background-color: #0C2336;
    border: 1px solid #0E7490;
    border-radius: 6px;
}
QLabel {
    color: #CBD5E1;
}
QLabel#BannerLabel {
    background-color: #17253B;
    border: 1px solid #2B4162;
    border-radius: 5px;
    padding: 5px 8px;
    color: #CBD5E1;
    font-size: 11px;
}
QLabel#KpiTitle {
    color: #94A3B8;
    font-size: 11px;
}
QLabel#KpiValue {
    color: #F8FAFC;
    font-family: Consolas, monospace;
    font-size: 13px;
    font-weight: 700;
}
QLabel#KpiValueAccent {
    color: #38BDF8;
    font-family: Consolas, monospace;
    font-size: 14px;
    font-weight: 700;
}
QLineEdit {
    background-color: #0B1220;
    color: #F1F5F9;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 3px 6px;
    font-family: Consolas, monospace;
    font-size: 12px;
}
QLineEdit:focus {
    border-color: #38BDF8;
}
QLineEdit:read-only {
    background-color: #162033;
    color: #94A3B8;
    border-color: #243247;
}
QCheckBox {
    color: #E2E8F0;
    font-weight: 600;
    spacing: 6px;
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
QPushButton:disabled {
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
    padding: 2px 4px;
    font-weight: 700;
    font-size: 11px;
}
"""

_FIELD_SPECS: tuple[tuple[str, str, str, str], ...] = (
    ("dry", "空机含推进 (g)", "float", "含机架与所有推进系统的空机质量，可留空"),
    ("payload", "任务载荷 (g)", "float", "额外载荷质量，可留空"),
    ("battery", "电池质量 (g)", "float", "单组电池质量，可留空"),
    ("energy", "可用电量 (Wh)", "float", "整个电池可用能量（Wh），留空不报续航"),
    ("count", "桨数 (个)", "int", "旋翼数量（正整数）"),
    ("diameter", "单桨径 (m)", "float", "单副螺旋桨直径（米）"),
    ("rho", "空气密度 (kg/m³)", "float", "标准海平面约 1.225 kg/m³"),
    ("aux", "附件功耗 (W)", "float", "飞控/图传/传感器等常驻功耗"),
    ("eta_low", "效率下限 η_low", "float", "保守效率估计，留空不报续航"),
    ("eta_high", "效率上限 η_high", "float", "乐观效率估计，留空不报续航"),
    ("fixed_cost", "空机成本 (元)", "float", "不含电池的整机固定成本（人民币）"),
    ("pack_cost", "单组电池 (元)", "float", "单组电池价格（人民币）"),
    ("source", "数据来源", "str", "标注参数来源与假设，如「教学假设」"),
)

_FIELD_LABELS = {key: label for key, label, _, _ in _FIELD_SPECS}


def _fmt_num(val, spec: str = ".1f", suffix: str = "") -> str:
    if val is None:
        return "—"
    num = float(val)
    if not math.isfinite(num):
        return "—"
    return f"{num:{spec}}{suffix}"


def _fmt_range(lo, hi, spec: str = ".1f", suffix: str = "") -> str:
    if lo is None and hi is None:
        return "—"
    if lo is None:
        return _fmt_num(hi, spec, suffix)
    if hi is None:
        return _fmt_num(lo, spec, suffix)
    return f"{float(lo):{spec}} ~ {float(hi):{spec}}{suffix}"


def _analysis_meta(analysis) -> dict | None:
    if analysis is None:
        return None
    ds = getattr(analysis, "dataset", None)
    return {
        "model_name": getattr(ds, "model_name", "未知型号"),
        "source_label": getattr(ds, "source_label", "未知来源"),
        "is_fictional": bool(getattr(ds, "is_fictional", False)),
        "sha256": getattr(ds, "sha256", ""),
        "rpm_min": getattr(ds, "rpm_min", None),
        "rpm_max": getattr(ds, "rpm_max", None),
        "diameter_m": getattr(analysis, "diameter_m", None),
        "air_density_kg_m3": getattr(analysis, "air_density_kg_m3", None),
    }


class VehiclePage(QWidget):
    """V2.0 整机预算与续航分析页。"""

    def __init__(self, lab=None):
        super().__init__()
        self.setObjectName("VehiclePage")
        self.setStyleSheet(_STYLE)
        self.lab = lab
        self.last: dict | None = None
        self._last_input: dict | None = None
        self._last_analysis_meta: dict | None = None
        self._synced_analysis = None
        self._updating = False

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        root.setSpacing(6)

        banner = QLabel(ASSUMPTIONS_TEXT)
        banner.setObjectName("BannerLabel")
        banner.setWordWrap(True)
        root.addWidget(banner)

        body = QHBoxLayout()
        body.setSpacing(8)
        root.addLayout(body, 1)

        # ---- 左栏：输入与模式控制 ----
        left_card = QFrame()
        left_card.setObjectName("PanelCard")
        left_card.setMinimumWidth(420)
        left_card.setMaximumWidth(470)
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(10, 8, 10, 8)
        left_layout.setSpacing(6)
        body.addWidget(left_card, 0)

        input_title = QLabel("整机参数与假设 · 缺少效率或可用电量时不估算续航")
        input_title.setStyleSheet("color:#F8FAFC; font-weight:700; font-size:12px;")
        left_layout.addWidget(input_title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(5)
        left_layout.addLayout(grid)

        self.inputs: dict[str, QLineEdit] = {}
        self._field_label_widgets: dict[str, QLabel] = {}
        for idx, (key, label, _kind, tip) in enumerate(_FIELD_SPECS):
            edit = QLineEdit()
            edit.setPlaceholderText("可留空")
            edit.setToolTip(tip)
            edit.textChanged.connect(self._on_input_changed)
            self.inputs[key] = edit

            lbl = QLabel(label)
            lbl.setToolTip(tip)
            self._field_label_widgets[key] = lbl

            if key == "source":
                row = idx // 2
                grid.addWidget(lbl, row, 0)
                grid.addWidget(edit, row, 1, 1, 3)
            else:
                row = idx // 2
                col = (idx % 2) * 2
                grid.addWidget(lbl, row, col)
                grid.addWidget(edit, row, col + 1)

        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

        self.eta_hint = QLabel()
        self.eta_hint.setWordWrap(True)
        left_layout.addWidget(self.eta_hint)

        self.use_static = QCheckBox("导入 V1.3 实测静态曲线（匹配桨径与密度）")
        self.use_static.setToolTip(
            "启用后读取「V1.3 静态数据」当前分析结果，同步桨径和空气密度；"
            "此时效率仅代表轴功率/电功率，须重新输入。"
        )
        self.use_static.toggled.connect(self._on_static_toggled)
        left_layout.addWidget(self.use_static)

        self.static_info = QLabel("静态曲线：未启用（当前按动量理论理想功率估算）")
        self.static_info.setWordWrap(True)
        self.static_info.setTextFormat(Qt.PlainText)
        self.static_info.setStyleSheet(
            "background-color:#0B1220; border:1px solid #1E293B; border-radius:4px; "
            "padding:4px 6px; color:#94A3B8; font-size:11px;"
        )
        left_layout.addWidget(self.static_info)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.reset_btn = QPushButton("重置示例")
        self.reset_btn.clicked.connect(self.reset_defaults)
        btn_row.addWidget(self.reset_btn)

        self.save_btn = QPushButton("保存 JSON")
        self.save_btn.setObjectName("PrimaryBtn")
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(lambda: self.save())
        btn_row.addWidget(self.save_btn)
        btn_row.addStretch(1)
        left_layout.addLayout(btn_row)
        left_layout.addStretch(1)

        # ---- 右栏：KPI + 状态 + 续航曲线 + 敏感性表 ----
        right = QVBoxLayout()
        right.setSpacing(6)
        body.addLayout(right, 1)

        kpi_grid = QGridLayout()
        kpi_grid.setHorizontalSpacing(6)
        kpi_grid.setVerticalSpacing(6)
        right.addLayout(kpi_grid)

        self._kpi_labels: dict[str, QLabel] = {}
        kpi_defs = [
            ("mass", "起飞总重", False),
            ("thrust", "悬停总推力", False),
            ("ideal", "理想悬停功率", False),
            ("shaft", "转速 / 轴功率", False),
            ("power", "电功率区间", False),
            ("minutes", "悬停续航区间", True),
            ("cost", "整机成本", False),
            ("source_mode", "模式与来源", False),
        ]
        for idx, (k, title, highlight) in enumerate(kpi_defs):
            card = QFrame()
            card.setObjectName("KpiCardHighlight" if highlight else "KpiCard")
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(8, 5, 8, 5)
            c_lay.setSpacing(2)
            t_lbl = QLabel(title)
            t_lbl.setObjectName("KpiTitle")
            v_lbl = QLabel("—")
            v_lbl.setObjectName("KpiValueAccent" if highlight else "KpiValue")
            v_lbl.setTextFormat(Qt.PlainText)
            if k == "source_mode":
                v_lbl.setStyleSheet("color:#E2E8F0; font-size:11px; font-weight:600;")
            c_lay.addWidget(t_lbl)
            c_lay.addWidget(v_lbl)
            self._kpi_labels[k] = v_lbl
            kpi_grid.addWidget(card, idx // 4, idx % 4)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        self.status.setStyleSheet(
            "background-color:#111827; border:1px solid #243247; border-radius:4px; "
            "padding:4px 8px; color:#CBD5E1; font-size:11px;"
        )
        right.addWidget(self.status)

        self.plot = pg.PlotWidget(background="#101927")
        self.plot.setMinimumHeight(210)
        self._legend = self.plot.addLegend(offset=(10, 10))
        self.plot.setTitle("电池质量对悬停续航区间的影响（同比例增减质量 / 可用 Wh / 价格）")
        self.plot.setLabel("bottom", "电池质量", "g")
        self.plot.setLabel("left", "悬停续航", "min")
        self.plot.showGrid(x=True, y=True, alpha=0.2)
        right.addWidget(self.plot, 1)

        self.sweep_table = QTableWidget(0, 5)
        self.sweep_table.setHorizontalHeaderLabels(
            ["电池质量 (g)", "续航下限 (min)", "续航上限 (min)", "理想功率 (W)", "整机成本 (元)"]
        )
        self.sweep_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.sweep_table.verticalHeader().setVisible(False)
        self.sweep_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.sweep_table.setSelectionMode(QTableWidget.NoSelection)
        self.sweep_table.setAlternatingRowColors(True)
        self.sweep_table.setFixedHeight(112)
        right.addWidget(self.sweep_table)

        self.reset_defaults()

    def _current_static_analysis(self):
        static_page = getattr(self.lab, "static", None)
        return getattr(static_page, "current_analysis", None)

    def _update_mode_hints(self, static_mode: bool) -> None:
        self.inputs["diameter"].setReadOnly(static_mode)
        self.inputs["rho"].setReadOnly(static_mode)
        if static_mode:
            self._field_label_widgets["eta_low"].setText("电驱效率下限")
            self._field_label_widgets["eta_high"].setText("电驱效率上限")
            self.eta_hint.setText(
                "效率定义：轴功率 / 电功率（不含桨叶气动效率，切换静态曲线后须重新输入）。"
            )
            self.eta_hint.setStyleSheet(
                "background-color:#3B2305; color:#FDE68A; border:1px solid #D97706; "
                "border-radius:4px; padding:4px 6px; font-size:11px;"
            )
        else:
            self._field_label_widgets["eta_low"].setText("效率下限 η_low")
            self._field_label_widgets["eta_high"].setText("效率上限 η_high")
            self.eta_hint.setText(
                "效率定义：理想功率 / 电功率（含桨叶气动与电驱综合效率，默认教学假设 0.45 ~ 0.60）。"
            )
            self.eta_hint.setStyleSheet(
                "background-color:#0B1220; color:#94A3B8; border:1px solid #1E293B; "
                "border-radius:4px; padding:4px 6px; font-size:11px;"
            )

    def _on_input_changed(self) -> None:
        if not self._updating:
            self.refresh()

    def _on_static_toggled(self, checked: bool) -> None:
        if self._updating:
            return
        self._updating = True
        try:
            self._update_mode_hints(checked)
            self._synced_analysis = None
            self.inputs["eta_low"].clear()
            self.inputs["eta_high"].clear()
        finally:
            self._updating = False
        self.refresh()

    def reset_defaults(self) -> None:
        self._updating = True
        try:
            self.use_static.setChecked(False)
            self._synced_analysis = None
            self._update_mode_hints(False)
            for key, _label, kind, _tip in _FIELD_SPECS:
                val = DEFAULTS.get(key)
                if val is None:
                    text = ""
                elif kind == "int":
                    text = str(int(val))
                elif kind == "str":
                    text = str(val)
                else:
                    text = f"{float(val):g}"
                self.inputs[key].setText(text)
        finally:
            self._updating = False
        self.refresh()

    def collect_inputs(self) -> dict:
        data: dict = {}
        for key, label, kind, _tip in _FIELD_SPECS:
            raw = self.inputs[key].text().strip()
            if not raw:
                data[key] = None
                continue
            if kind == "str":
                data[key] = raw
            elif kind == "int":
                try:
                    val = int(raw)
                except ValueError as exc:
                    raise ValueError(f"{label}必须为整数") from exc
                data[key] = val
            else:
                try:
                    val = float(raw)
                except ValueError as exc:
                    raise ValueError(f"{label}必须为有效数字") from exc
                if not math.isfinite(val):
                    raise ValueError(f"{label}必须为有限数字")
                data[key] = val
        return data

    def _clear_results(self, message: str, *, is_error: bool = True) -> None:
        self.last = None
        self._last_input = None
        self._last_analysis_meta = None
        self.save_btn.setEnabled(False)
        for lbl in self._kpi_labels.values():
            lbl.setText("—")
        self.sweep_table.setRowCount(0)
        self.plot.clear()
        self._legend.clear()
        if is_error:
            self.status.setStyleSheet(
                "background-color:#3B1519; border:1px solid #DC2626; border-radius:4px; "
                "padding:4px 8px; color:#FECACA; font-size:11px;"
            )
        else:
            self.status.setStyleSheet(
                "background-color:#111827; border:1px solid #243247; border-radius:4px; "
                "padding:4px 8px; color:#CBD5E1; font-size:11px;"
            )
        self.status.setText(message)

    def _render_plot(self, data: dict, result: dict) -> None:
        self.plot.clear()
        self._legend.clear()
        sweep = result.get("sweep") or []

        xs: list[float] = []
        lows: list[float] = []
        highs: list[float] = []
        for row in sweep:
            b = row.get("battery")
            mlo = row.get("minutes_low")
            mhi = row.get("minutes_high")
            if b is None or mlo is None or mhi is None:
                continue
            bf, lf, hf = float(b), float(mlo), float(mhi)
            if math.isfinite(bf) and math.isfinite(lf) and math.isfinite(hf):
                xs.append(bf)
                lows.append(lf)
                highs.append(hf)

        if not xs:
            msg = pg.TextItem("缺少效率或可用电量，暂不绘制续航区间", color="#FBBF24", anchor=(0.5, 0.5))
            self.plot.addItem(msg)
            msg.setPos(0.5, 0.5)
            self.plot.setXRange(0, 1)
            self.plot.setYRange(0, 1)
            return

        order = sorted(range(len(xs)), key=lambda i: xs[i])
        xs = [xs[i] for i in order]
        lows = [lows[i] for i in order]
        highs = [highs[i] for i in order]

        c_hi = self.plot.plot(
            xs,
            highs,
            pen=pg.mkPen("#38BDF8", width=2),
            symbol="o",
            symbolSize=5,
            symbolBrush="#38BDF8",
            name="续航上限 (min)",
        )
        c_lo = self.plot.plot(
            xs,
            lows,
            pen=pg.mkPen("#F59E0B", width=2),
            symbol="o",
            symbolSize=5,
            symbolBrush="#F59E0B",
            name="续航下限 (min)",
        )
        fill = pg.FillBetweenItem(c_lo, c_hi, brush=pg.mkBrush(56, 189, 248, 45))
        self.plot.addItem(fill)

        cur_b = data.get("battery")
        cur_lo = result.get("minutes_low")
        cur_hi = result.get("minutes_high")
        if cur_b is not None and cur_lo is not None and cur_hi is not None:
            vline = pg.InfiniteLine(
                pos=float(cur_b),
                angle=90,
                pen=pg.mkPen("#94A3B8", width=1, style=Qt.DashLine),
            )
            self.plot.addItem(vline)
            self.plot.plot(
                [float(cur_b), float(cur_b)],
                [float(cur_lo), float(cur_hi)],
                pen=None,
                symbol="d",
                symbolSize=9,
                symbolBrush="#22C55E",
                symbolPen=pg.mkPen("#ECFDF5", width=1),
                name="当前配置",
            )
        self.plot.enableAutoRange()

    def _render_sweep_table(self, sweep: list[dict]) -> None:
        self.sweep_table.setRowCount(len(sweep))
        for r, item in enumerate(sweep):
            vals = [
                _fmt_num(item.get("battery"), ".0f"),
                _fmt_num(item.get("minutes_low"), ".1f"),
                _fmt_num(item.get("minutes_high"), ".1f"),
                _fmt_num(item.get("ideal_w"), ".1f"),
                _fmt_num(item.get("cost"), ".0f"),
            ]
            for c, text in enumerate(vals):
                cell = QTableWidgetItem(text)
                cell.setTextAlignment(Qt.AlignCenter)
                self.sweep_table.setItem(r, c, cell)

    def refresh(self) -> None:
        static_mode = self.use_static.isChecked()
        self._update_mode_hints(static_mode)
        analysis = None

        if static_mode:
            analysis = self._current_static_analysis()
            if analysis is None:
                self._synced_analysis = None
                self.static_info.setText(
                    "静态曲线：缺失。请先在「V1.3 静态数据」页加载静态表后再勾选，旧结果已清除。"
                )
                self.static_info.setStyleSheet(
                    "background-color:#3B1519; border:1px solid #DC2626; border-radius:4px; "
                    "padding:4px 6px; color:#FECACA; font-size:11px;"
                )
                self._clear_results(
                    "拒绝计算：未在「V1.3 静态数据」检测到已加载静态曲线，已清除原结果以防沿用。"
                )
                return

            if analysis is not self._synced_analysis:
                self._updating = True
                try:
                    self.inputs["diameter"].setText(f"{float(analysis.diameter_m):g}")
                    self.inputs["rho"].setText(f"{float(analysis.air_density_kg_m3):g}")
                    self.inputs["eta_low"].clear()
                    self.inputs["eta_high"].clear()
                    self._synced_analysis = analysis
                finally:
                    self._updating = False

            meta = _analysis_meta(analysis)
            tag = "虚构教学" if meta["is_fictional"] else "外部导入"
            sha_short = (meta["sha256"] or "")[:10]
            self.static_info.setText(
                f"已联动 V1.3（{tag}）：{meta['model_name']} · "
                f"D={meta['diameter_m']:g} m · ρ={meta['air_density_kg_m3']:g} kg/m³ · "
                f"来源：{meta['source_label']} · SHA256:{sha_short}"
            )
            self.static_info.setStyleSheet(
                "background-color:#0C2336; border:1px solid #0E7490; border-radius:4px; "
                "padding:4px 6px; color:#BAE6FD; font-size:11px;"
            )
        else:
            self._synced_analysis = None
            self.static_info.setText("静态曲线：未启用（当前按动量理论理想功率估算）")
            self.static_info.setStyleSheet(
                "background-color:#0B1220; border:1px solid #1E293B; border-radius:4px; "
                "padding:4px 6px; color:#94A3B8; font-size:11px;"
            )

        try:
            data = self.collect_inputs()
            result = evaluate(data, analysis)
        except ValueError as exc:
            self._clear_results(f"输入或模型校验未通过：{exc}")
            return

        self.last = result
        self._last_input = data
        self._last_analysis_meta = _analysis_meta(analysis)
        self.save_btn.setEnabled(True)

        self._kpi_labels["mass"].setText(_fmt_num(result.get("mass_g"), ".1f", " g"))
        self._kpi_labels["thrust"].setText(_fmt_num(result.get("thrust_n"), ".2f", " N"))
        self._kpi_labels["ideal"].setText(_fmt_num(result.get("ideal_w"), ".1f", " W"))

        rpm_txt = _fmt_num(result.get("rpm"), ".0f", " RPM")
        shaft_txt = _fmt_num(result.get("shaft_w"), ".1f", " W")
        self._kpi_labels["shaft"].setText(
            "—" if (result.get("rpm") is None and result.get("shaft_w") is None) else f"{rpm_txt} / {shaft_txt}"
        )
        self._kpi_labels["power"].setText(
            _fmt_range(result.get("power_low"), result.get("power_high"), ".1f", " W")
        )
        self._kpi_labels["minutes"].setText(
            _fmt_range(result.get("minutes_low"), result.get("minutes_high"), ".1f", " min")
        )
        cost_val = result.get("cost")
        self._kpi_labels["cost"].setText("—" if cost_val is None else f"¥{float(cost_val):.0f}")

        src_text = data.get("source") or "未填写来源"
        mode_tag = "V1.3 静态曲线" if static_mode else "动量理论"
        self._kpi_labels["source_mode"].setText(f"{mode_tag} · {src_text}")

        note = str(result.get("note") or "").strip()
        self.status.setStyleSheet(
            "background-color:#111827; border:1px solid #243247; border-radius:4px; "
            "padding:4px 8px; color:#CBD5E1; font-size:11px;"
        )
        self.status.setText(note if note else f"{mode_tag}计算完成 · 来源：{src_text}")

        self._render_plot(data, result)
        self._render_sweep_table(result.get("sweep") or [])

    def build_case_record(self) -> dict:
        if self.last is None or self._last_input is None:
            raise ValueError("暂无可保存的计算结果")
        static_mode = self._last_analysis_meta is not None
        return {
            "version": MODEL_VERSION,
            "mode": "static_curve" if static_mode else "momentum_theory",
            "efficiency_definition": (
                "shaft_power / electric_power" if static_mode else "ideal_power / electric_power"
            ),
            "source": self._last_input.get("source"),
            "assumptions": ASSUMPTIONS_TEXT,
            "static_curve": self._last_analysis_meta,
            "units": {
                "dry": "g",
                "payload": "g",
                "battery": "g",
                "energy": "Wh",
                "count": "1",
                "diameter": "m",
                "rho": "kg/m^3",
                "eta_low": "1",
                "eta_high": "1",
                "aux": "W",
                "fixed_cost": "CNY",
                "pack_cost": "CNY",
                "mass_g": "g",
                "thrust_n": "N",
                "ideal_w": "W",
                "rpm": "RPM",
                "shaft_w": "W",
                "power_low": "W",
                "power_high": "W",
                "minutes_low": "min",
                "minutes_high": "min",
                "cost": "CNY",
            },
            "input": dict(self._last_input),
            "result": self.last,
        }

    def save(self, path: str | Path | None = None) -> Path | None:
        if self.last is None:
            self.status.setText("暂无可保存的计算结果，请先输入有效参数。")
            return None
        if path is None:
            mass = self.last.get("mass_g")
            tag = f"{float(mass):.0f}g" if mass is not None else "case"
            chosen, _ = QFileDialog.getSaveFileName(
                self,
                "保存整机预算算例 JSON",
                f"vehicle_budget_{tag}.json",
                "JSON 文件 (*.json)",
            )
            if not chosen:
                return None
            target = Path(chosen)
        else:
            target = Path(path)

        try:
            record = self.build_case_record()
            target.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
            self.status.setText(f"已保存算例：{target.name}")
            return target
        except Exception as exc:
            self.status.setText(f"保存失败：{exc}")
            return None

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()
