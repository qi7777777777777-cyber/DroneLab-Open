"""Palm Quad Lab V2.1「APC 原厂几何库（PE0）」PySide6 + PyQtGraph 中文教学页。"""

from __future__ import annotations

from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from apc_library import catalog, import_file

INCH_TO_M = 0.0254

_STYLE = """
QWidget#ApcLibraryPage {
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
QComboBox {
    background-color: #0B1220;
    color: #F1F5F9;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 4px 8px;
    font-family: Consolas, monospace;
}
QPushButton {
    background-color: #1E293B;
    color: #E2E8F0;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 5px 10px;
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

_BANNER_INFO = (
    "background-color:#0F2942; color:#BAE6FD; border:1px solid #0284C7; "
    "border-radius:4px; padding:5px 8px;"
)
_BANNER_OK = (
    "background-color:#064E3B; color:#6EE7B7; border:1px solid #10B981; "
    "border-radius:4px; padding:5px 8px; font-weight:600;"
)
_BANNER_ERR = (
    "background-color:#7F1D1D; color:#FECACA; border:1px solid #EF4444; "
    "border-radius:4px; padding:5px 8px; font-weight:600;"
)


def _zone_label(r_norm: float, transition: list[float] | tuple[float, ...]) -> str:
    if len(transition) >= 2:
        t0, t1 = float(transition[0]), float(transition[1])
        lo, hi = (t0, t1) if t0 <= t1 else (t1, t0)
        if r_norm < lo - 1e-9:
            return "根段"
        if r_norm <= hi + 1e-9:
            return "过渡区"
        return "外段"
    return "—"


class ApcLibraryPage(QWidget):
    """V2.1 APC PE0 原厂几何库浏览、导入与截面分布教学页。"""

    def __init__(self, lab: Any = None) -> None:
        super().__init__()
        self.lab = lab
        self.current: dict[str, Any] | None = None
        self._models: list[dict[str, Any]] = []

        self.setObjectName("ApcLibraryPage")
        self.setStyleSheet(_STYLE)
        pg.setConfigOptions(antialias=True, background="#0B1220", foreground="#CBD5E1")

        self._build_ui()
        self.reload_catalog()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # 顶栏：型号选择、导入、刷新与传递到几何页
        top_card = QFrame()
        top_card.setObjectName("Card")
        top_layout = QHBoxLayout(top_card)
        top_layout.setContentsMargins(10, 8, 10, 8)
        top_layout.setSpacing(8)

        lbl_model = QLabel("APC 型号：")
        lbl_model.setObjectName("SectionTitle")
        top_layout.addWidget(lbl_model)

        self.model_combo = QComboBox()
        self.model_combo.setMinimumWidth(220)
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        top_layout.addWidget(self.model_combo, 1)

        self.import_btn = QPushButton("导入 PE0 文件…")
        self.import_btn.clicked.connect(self.import_pe0)
        top_layout.addWidget(self.import_btn)

        self.refresh_btn = QPushButton("刷新本地库")
        self.refresh_btn.clicked.connect(self.reload_catalog)
        top_layout.addWidget(self.refresh_btn)

        self.transfer = QPushButton("发送到桨叶几何页")
        self.transfer.setObjectName("PrimaryBtn")
        self.transfer.setEnabled(False)
        top_layout.addWidget(self.transfer)

        root.addWidget(top_card)

        # 状态与教学说明条
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(Qt.PlainText)
        self._set_status("正在加载本地 APC PE0 几何库…", "info")
        root.addWidget(self.status_label)

        # 主体分栏：左侧来源/过渡卡片 + 原厂截面表；右侧弦长/厚弦比与扭角图
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)

        # 过渡与来源信息卡片
        meta_card = QFrame()
        meta_card.setObjectName("Card")
        meta_grid = QGridLayout(meta_card)
        meta_grid.setContentsMargins(10, 8, 10, 8)
        meta_grid.setHorizontalSpacing(10)
        meta_grid.setVerticalSpacing(4)

        title_meta = QLabel("型号摘要 · 翼型过渡与来源")
        title_meta.setObjectName("SectionTitle")
        meta_grid.addWidget(title_meta, 0, 0, 1, 4)

        self.val_diameter = self._make_value_label()
        self.val_blades = self._make_value_label()
        self.val_foils = self._make_value_label()
        self.val_transition = self._make_value_label()
        self.val_source = self._make_value_label(wrap=True)
        self.val_sha256 = self._make_value_label(wrap=True)

        meta_grid.addWidget(QLabel("直径 / 半径："), 1, 0)
        meta_grid.addWidget(self.val_diameter, 1, 1)
        meta_grid.addWidget(QLabel("桨叶 / 站点数："), 1, 2)
        meta_grid.addWidget(self.val_blades, 1, 3)

        meta_grid.addWidget(QLabel("根部 → 外段翼型："), 2, 0)
        meta_grid.addWidget(self.val_foils, 2, 1, 1, 3)

        meta_grid.addWidget(QLabel("翼型过渡区 r/R："), 3, 0)
        meta_grid.addWidget(self.val_transition, 3, 1, 1, 3)

        meta_grid.addWidget(QLabel("数据来源："), 4, 0)
        meta_grid.addWidget(self.val_source, 4, 1, 1, 3)

        meta_grid.addWidget(QLabel("SHA-256："), 5, 0)
        meta_grid.addWidget(self.val_sha256, 5, 1, 1, 3)

        note = QLabel("注：PE0 为原厂设计截面表（英寸已换算为米），不代表注塑加工后的真实实测轮廓。")
        note.setWordWrap(True)
        note.setStyleSheet("color:#94A3B8; font-size:11px;")
        meta_grid.addWidget(note, 6, 0, 1, 4)

        left_layout.addWidget(meta_card)

        # 原厂截面表卡片
        table_card = QFrame()
        table_card.setObjectName("Card")
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(10, 8, 10, 8)
        table_layout.setSpacing(6)

        lbl_table = QLabel("原厂截面表（无量纲与毫米换算）")
        lbl_table.setObjectName("SectionTitle")
        table_layout.addWidget(lbl_table)

        self.station_table = QTableWidget(0, 7)
        self.station_table.setHorizontalHeaderLabels(
            ["站号", "r/R", "r (mm)", "c/R", "c (mm)", "扭角 β (°)", "厚弦比 t/c · 区段"]
        )
        self.station_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.station_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.station_table.setAlternatingRowColors(True)
        self.station_table.verticalHeader().setVisible(False)
        hdr = self.station_table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeToContents)
        hdr.setStretchLastSection(True)
        table_layout.addWidget(self.station_table, 1)

        left_layout.addWidget(table_card, 1)

        # 右侧绘图卡片：弦长/厚弦比图 + 扭角图
        right_card = QFrame()
        right_card.setObjectName("Card")
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(10, 8, 10, 8)
        right_layout.setSpacing(8)

        lbl_plot = QLabel("沿展向几何分布（阴影区为翼型过渡区）")
        lbl_plot.setObjectName("SectionTitle")
        right_layout.addWidget(lbl_plot)

        self.chord_plot = pg.PlotWidget(title="弦长比 c/R 与厚弦比 t/c")
        self.chord_plot.showGrid(x=True, y=True, alpha=0.25)
        self.chord_plot.setLabel("left", "无量纲比值")
        self.chord_plot.setLabel("bottom", "相对半径 r/R")
        self.chord_plot.addLegend(offset=(10, 10))
        self._chord_region = pg.LinearRegionItem(
            values=(0.0, 0.0),
            movable=False,
            brush=pg.mkBrush(245, 158, 11, 45),
            pen=pg.mkPen("#F59E0B", style=Qt.DashLine, width=1),
        )
        self._chord_region.setVisible(False)
        self.chord_plot.addItem(self._chord_region)
        self._curve_chord = self.chord_plot.plot(
            [], [], pen=pg.mkPen("#38BDF8", width=2.2), symbol="o", symbolSize=6,
            symbolBrush="#38BDF8", name="弦长比 c/R",
        )
        self._curve_thick = self.chord_plot.plot(
            [], [], pen=pg.mkPen("#F59E0B", width=1.8, style=Qt.DashLine), symbol="s", symbolSize=5,
            symbolBrush="#F59E0B", name="厚弦比 t/c",
        )
        right_layout.addWidget(self.chord_plot, 1)

        self.twist_plot = pg.PlotWidget(title="桨距扭角 β (°)")
        self.twist_plot.showGrid(x=True, y=True, alpha=0.25)
        self.twist_plot.setLabel("left", "扭角 β", units="°")
        self.twist_plot.setLabel("bottom", "相对半径 r/R")
        self.twist_plot.setXLink(self.chord_plot)
        self._twist_region = pg.LinearRegionItem(
            values=(0.0, 0.0),
            movable=False,
            brush=pg.mkBrush(245, 158, 11, 45),
            pen=pg.mkPen("#F59E0B", style=Qt.DashLine, width=1),
        )
        self._twist_region.setVisible(False)
        self.twist_plot.addItem(self._twist_region)
        self._curve_twist = self.twist_plot.plot(
            [], [], pen=pg.mkPen("#34D399", width=2.2), symbol="o", symbolSize=6,
            symbolBrush="#34D399", name="扭角 β (°)",
        )
        right_layout.addWidget(self.twist_plot, 1)

        splitter.addWidget(left_panel)
        splitter.addWidget(right_card)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 6)
        root.addWidget(splitter, 1)

    @staticmethod
    def _make_value_label(wrap: bool = False) -> QLabel:
        lbl = QLabel("—")
        lbl.setObjectName("MonoValue")
        lbl.setTextFormat(Qt.PlainText)
        lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lbl.setWordWrap(wrap)
        return lbl

    def _set_status(self, text: str, level: str = "info") -> None:
        self.status_label.setText(text)
        style = {"ok": _BANNER_OK, "err": _BANNER_ERR}.get(level, _BANNER_INFO)
        self.status_label.setStyleSheet(style)

    def reload_catalog(self) -> None:
        """重新读取本地 APC 几何库并刷新型号下拉列表。"""
        prev_key = (
            (self.current.get("model"), self.current.get("sha256"))
            if isinstance(self.current, dict)
            else None
        )
        try:
            items = list(catalog())
        except (ValueError, OSError) as exc:
            self._models = []
            self._populate_combo()
            self._clear_display()
            self._set_status(f"读取本地 APC 库失败：{exc}", "err")
            return

        self._models = items
        self._populate_combo(select_key=prev_key)
        if not self._models:
            self._clear_display()
            self._set_status("本地 APC 几何库为空，请点击「导入 PE0 文件…」导入原厂几何。", "info")
        else:
            self._set_status(f"已加载本地 APC 几何库，共 {len(self._models)} 款型号。", "ok")

    def import_pe0(self) -> None:
        """通过文件对话框导入单个 APC PE0 文件并选中展示。"""
        path, _ = QFileDialog.getOpenFileName(
            self,
            "导入 APC 原厂几何文件（PE0）",
            "",
            "APC PE0 文件 (*.PE0 *.pe0 *.txt);;所有文件 (*)",
        )
        if not path:
            return
        try:
            item = import_file(path)
        except (ValueError, OSError) as exc:
            self._set_status(f"导入失败：{exc}", "err")
            return

        key = (item.get("model"), item.get("sha256"))
        replaced = False
        for idx, existing in enumerate(self._models):
            if (existing.get("model"), existing.get("sha256")) == key:
                self._models[idx] = item
                replaced = True
                break
        if not replaced:
            self._models.append(item)

        self._populate_combo(select_key=key)
        self._set_status(f"已导入并选中型号：{item.get('model', '未知型号')}", "ok")

    def _populate_combo(self, select_key: tuple[Any, Any] | None = None) -> None:
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        target_idx = 0
        for idx, item in enumerate(self._models):
            model_name = str(item.get("model", f"型号 #{idx + 1}"))
            diam_in = float(item.get("diameter", 0.0)) / INCH_TO_M
            blades = int(item.get("blades", 0))
            self.model_combo.addItem(f"{model_name}  ({diam_in:.2f} in · {blades} 叶)")
            if select_key is not None and (item.get("model"), item.get("sha256")) == select_key:
                target_idx = idx
        self.model_combo.blockSignals(False)

        if self._models:
            self.model_combo.setCurrentIndex(target_idx)
            self._apply_model(self._models[target_idx])
        else:
            self._clear_display()

    def _on_model_changed(self, index: int) -> None:
        if 0 <= index < len(self._models):
            self._apply_model(self._models[index])
        else:
            self._clear_display()

    def _clear_display(self) -> None:
        self.current = None
        self.transfer.setEnabled(False)
        for lbl in (
            self.val_diameter,
            self.val_blades,
            self.val_foils,
            self.val_transition,
            self.val_source,
            self.val_sha256,
        ):
            lbl.setText("—")
            lbl.setToolTip("")
        self.station_table.setRowCount(0)
        self._curve_chord.setData([], [])
        self._curve_thick.setData([], [])
        self._curve_twist.setData([], [])
        self._chord_region.setVisible(False)
        self._twist_region.setVisible(False)

    def _apply_model(self, item: dict[str, Any]) -> None:
        self.current = item
        self.transfer.setEnabled(True)

        diam_m = float(item.get("diameter", 0.0))
        radius_mm = diam_m * 500.0
        diam_in = diam_m / INCH_TO_M
        blades = int(item.get("blades", 0))
        stations = item.get("stations") or []
        thickness = item.get("thickness") or []
        foils = item.get("foils") or []
        transition = item.get("transition") or []
        source = str(item.get("source", "—"))
        sha256 = str(item.get("sha256", "—"))

        self.val_diameter.setText(f"{diam_m:.4f} m ({diam_in:.2f} in)  /  R = {radius_mm:.2f} mm")
        self.val_blades.setText(f"{blades} 叶  /  {len(stations)} 站")

        if len(foils) >= 2:
            self.val_foils.setText(f"{foils[0]}  →  {foils[1]}")
        elif len(foils) == 1:
            self.val_foils.setText(str(foils[0]))
        else:
            self.val_foils.setText("—")

        if len(transition) >= 2:
            t0, t1 = float(transition[0]), float(transition[1])
            lo, hi = (t0, t1) if t0 <= t1 else (t1, t0)
            self.val_transition.setText(
                f"r/R ∈ [{lo:.4f}, {hi:.4f}]（r = {lo * radius_mm:.1f} ~ {hi * radius_mm:.1f} mm）"
            )
            self._chord_region.setRegion((lo, hi))
            self._twist_region.setRegion((lo, hi))
            self._chord_region.setVisible(True)
            self._twist_region.setVisible(True)
        else:
            self.val_transition.setText("无过渡区信息")
            self._chord_region.setVisible(False)
            self._twist_region.setVisible(False)

        self.val_source.setText(source)
        self.val_source.setToolTip(source)
        sha_short = f"{sha256[:16]}…{sha256[-8:]}" if len(sha256) > 28 else sha256
        self.val_sha256.setText(sha_short)
        self.val_sha256.setToolTip(sha256)

        # 填充原厂截面表
        self.station_table.setRowCount(len(stations))
        rs: list[float] = []
        cs: list[float] = []
        betas: list[float] = []
        tcs: list[float] = []
        r_tc: list[float] = []

        for i, row in enumerate(stations):
            r_norm = float(row[0])
            c_norm = float(row[1])
            beta_deg = float(row[2])
            rs.append(r_norm)
            cs.append(c_norm)
            betas.append(beta_deg)

            tc_str = "—"
            if i < len(thickness) and thickness[i] is not None:
                tc_val = float(thickness[i])
                tcs.append(tc_val)
                r_tc.append(r_norm)
                tc_str = f"{tc_val:.4f}"

            zone = _zone_label(r_norm, transition)
            cells = [
                str(i + 1),
                f"{r_norm:.4f}",
                f"{r_norm * radius_mm:.2f}",
                f"{c_norm:.4f}",
                f"{c_norm * radius_mm:.2f}",
                f"{beta_deg:.2f}",
                f"{tc_str} · {zone}",
            ]
            for col, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter if col < 6 else Qt.AlignCenter)
                self.station_table.setItem(i, col, cell)

        # 更新绘图
        if rs:
            self._curve_chord.setData(np.asarray(rs, dtype=float), np.asarray(cs, dtype=float))
            self._curve_twist.setData(np.asarray(rs, dtype=float), np.asarray(betas, dtype=float))
        else:
            self._curve_chord.setData([], [])
            self._curve_twist.setData([], [])

        if r_tc:
            self._curve_thick.setData(np.asarray(r_tc, dtype=float), np.asarray(tcs, dtype=float))
        else:
            self._curve_thick.setData([], [])
