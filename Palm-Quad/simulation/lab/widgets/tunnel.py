"""Palm Quad Lab V2.4「风洞静态系数对照」PySide6 + PyQtGraph 只读展示页。"""

from __future__ import annotations

import json
import math
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from apc_library import ROOT

_STYLE = """
QWidget#TunnelPage {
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
QLabel#NoteText {
    color: #94A3B8;
    font-size: 11px;
}
QComboBox {
    background-color: #0B1220;
    color: #F1F5F9;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 4px 10px;
    min-width: 110px;
}
QComboBox:disabled {
    background-color: #172033;
    color: #64748B;
    border-color: #1E293B;
}
QComboBox QAbstractItemView {
    background-color: #0B1220;
    color: #F1F5F9;
    selection-background-color: #1E3A5F;
    border: 1px solid #334155;
}
QPushButton {
    background-color: #1E293B;
    color: #E2E8F0;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 5px 12px;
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
    color: #E2E8F0;
    gridline-color: #1E293B;
    border: 1px solid #243247;
    border-radius: 4px;
    selection-background-color: #1E3A5F;
    selection-color: #F8FAFC;
}
QHeaderView::section {
    background-color: #162033;
    color: #CBD5E1;
    border: none;
    border-right: 1px solid #243247;
    border-bottom: 1px solid #243247;
    padding: 4px 6px;
    font-weight: 600;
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
_BANNER_WARN = (
    "background-color:#78350F; color:#FDE68A; border:1px solid #F59E0B; "
    "border-radius:4px; padding:5px 8px; font-weight:600;"
)
_BANNER_ERR = (
    "background-color:#7F1D1D; color:#FECACA; border:1px solid #EF4444; "
    "border-radius:4px; padding:5px 8px; font-weight:600;"
)

MAPE_T_LIMIT = 10.0
MAPE_P_LIMIT = 15.0
GRID_LIMIT = 2.0


def _finite(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
        return float(val)
    return None


def _geom_label(geom: str) -> str:
    if geom == "UIUC":
        return "UIUC（主检验·投影几何）"
    if geom == "APC":
        return "APC（次检验·原厂几何）"
    return geom or "未知"


def _sample_label(holdout: bool) -> str:
    return "留出（未调参）" if holdout else "历史对照"


class TunnelPage(QWidget):
    """V2.4 风洞静态系数对照只读页：读取 ROOT/'tunnel.json' 并展示汇总与逐点曲线。"""

    def __init__(self, owner: Any = None) -> None:
        super().__init__()
        self.owner = owner
        self.groups: list[dict[str, Any]] = []
        self._syncing = False

        self.setObjectName("TunnelPage")
        self.setStyleSheet(_STYLE)
        pg.setConfigOptions(antialias=True, background="#0B1220", foreground="#CBD5E1")

        self._build_ui()
        self.reload()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # 顶栏：型号与几何选择 + 刷新按钮
        ctrl_card = QFrame()
        ctrl_card.setObjectName("Card")
        ctrl_layout = QHBoxLayout(ctrl_card)
        ctrl_layout.setContentsMargins(10, 8, 10, 8)
        ctrl_layout.setSpacing(8)

        title = QLabel("风洞静态系数对照（CT / CP）")
        title.setObjectName("SectionTitle")
        ctrl_layout.addWidget(title)
        ctrl_layout.addSpacing(8)

        ctrl_layout.addWidget(QLabel("型号："))
        self.model_combo = QComboBox()
        self.model_combo.currentTextChanged.connect(self._on_model_changed)
        ctrl_layout.addWidget(self.model_combo)

        ctrl_layout.addWidget(QLabel("几何："))
        self.geom_combo = QComboBox()
        self.geom_combo.currentIndexChanged.connect(self._on_geom_changed)
        ctrl_layout.addWidget(self.geom_combo)

        ctrl_layout.addStretch(1)

        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.setObjectName("PrimaryBtn")
        self.refresh_btn.clicked.connect(self.reload)
        ctrl_layout.addWidget(self.refresh_btn)

        root.addWidget(ctrl_card)

        # 状态条
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(Qt.PlainText)
        root.addWidget(self.status_label)

        # 汇总表格 + 说明
        summary_card = QFrame()
        summary_card.setObjectName("Card")
        summary_layout = QVBoxLayout(summary_card)
        summary_layout.setContentsMargins(10, 8, 10, 8)
        summary_layout.setSpacing(6)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            [
                "型号",
                "几何来源",
                "样本类型",
                "推力 CT MAPE",
                "功率 CP MAPE",
                "静态点数",
                "受限站累计",
                "最大网格差",
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setMinimumHeight(125)
        self.table.setMaximumHeight(185)
        self.table.itemSelectionChanged.connect(self._on_table_selected)
        summary_layout.addWidget(self.table)

        self.detail_label = QLabel("当前选中：—")
        self.detail_label.setObjectName("MonoValue")
        self.detail_label.setWordWrap(True)
        self.detail_label.setTextFormat(Qt.PlainText)
        summary_layout.addWidget(self.detail_label)

        note = QLabel(
            "口径说明：本页展示静态（零来流）风洞无量纲系数 CT、CP 对照。"
            "仿真曲线为冻结的 NeuralFoil 代理极曲线 + CCBlade 数值结果，实测曲线为公开风洞静态表，两者严格分开；"
            "「留出」为冻结模型后独立检验的未调参型号，「历史对照」为既有型号；"
            "几何区分「UIUC」（主检验：UIUC 实测 c/R、β 线性投影至 APC 站位，保留 APC 厚度与翼型近似）"
            "与「APC」（次检验：未修改 APC 原厂几何）。目标门槛：CT MAPE < 10%、CP MAPE < 15%、网格差 < 2%。"
        )
        note.setObjectName("NoteText")
        note.setWordWrap(True)
        summary_layout.addWidget(note)

        root.addWidget(summary_card)

        # 逐点曲线：CT 与 CP
        plot_row = QHBoxLayout()
        plot_row.setSpacing(8)

        self.ct_plot = pg.PlotWidget(title="静态推力系数 CT 逐转速对照")
        self.ct_plot.showGrid(x=True, y=True, alpha=0.25)
        self.ct_plot.setLabel("bottom", "转速", units="RPM")
        self.ct_plot.setLabel("left", "推力系数 CT")
        self.ct_plot.addLegend(offset=(10, 10))
        self._ct_meas = self.ct_plot.plot(
            [],
            [],
            name="风洞实测 CT",
            pen=pg.mkPen("#F59E0B", width=2.2),
            symbol="o",
            symbolSize=6,
            symbolBrush="#F59E0B",
            symbolPen=None,
        )
        self._ct_pred = self.ct_plot.plot(
            [],
            [],
            name="NeuralFoil 代理仿真 CT",
            pen=pg.mkPen("#38BDF8", width=2.2, style=Qt.DashLine),
            symbol="s",
            symbolSize=5,
            symbolBrush="#38BDF8",
            symbolPen=None,
        )

        self.cp_plot = pg.PlotWidget(title="静态功率系数 CP 逐转速对照")
        self.cp_plot.showGrid(x=True, y=True, alpha=0.25)
        self.cp_plot.setLabel("bottom", "转速", units="RPM")
        self.cp_plot.setLabel("left", "功率系数 CP")
        self.cp_plot.setXLink(self.ct_plot)
        self.cp_plot.addLegend(offset=(10, 10))
        self._cp_meas = self.cp_plot.plot(
            [],
            [],
            name="风洞实测 CP",
            pen=pg.mkPen("#F59E0B", width=2.2),
            symbol="o",
            symbolSize=6,
            symbolBrush="#F59E0B",
            symbolPen=None,
        )
        self._cp_pred = self.cp_plot.plot(
            [],
            [],
            name="NeuralFoil 代理仿真 CP",
            pen=pg.mkPen("#34D399", width=2.2, style=Qt.DashLine),
            symbol="s",
            symbolSize=5,
            symbolBrush="#34D399",
            symbolPen=None,
        )

        plot_row.addWidget(self.ct_plot, 1)
        plot_row.addWidget(self.cp_plot, 1)
        root.addLayout(plot_row, 1)

    def _set_status(self, text: str, level: str = "info") -> None:
        self.status_label.setText(text)
        style = {
            "ok": _BANNER_OK,
            "warn": _BANNER_WARN,
            "err": _BANNER_ERR,
        }.get(level, _BANNER_INFO)
        self.status_label.setStyleSheet(style)

    def clear(self, msg: str, level: str = "warn") -> None:
        """清除所有旧汇总表、下拉选项与逐点曲线，并显示提示。"""
        self._syncing = True
        try:
            self.groups = []
            self.table.setRowCount(0)
            self.model_combo.clear()
            self.geom_combo.clear()
            self.model_combo.setEnabled(False)
            self.geom_combo.setEnabled(False)
            self.detail_label.setText("当前选中：—")
            self._clear_plots()
        finally:
            self._syncing = False
        self._set_status(msg, level)

    def _clear_plots(self) -> None:
        self._ct_meas.setData([], [])
        self._ct_pred.setData([], [])
        self._cp_meas.setData([], [])
        self._cp_pred.setData([], [])

    def reload(self) -> None:
        """重新读取 ROOT/'tunnel.json'；缺失或无效时清除旧结果并提示在 lab 运行 tunnel.py。"""
        path = ROOT / "tunnel.json"
        if not path.is_file():
            self.clear(
                f"未找到风洞对照文件（{path}）。请在 Palm-Quad/simulation/lab 目录运行 tunnel.py 生成数据后点击「刷新」。",
                level="warn",
            )
            return

        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            self.clear(
                f"读取 {path.name} 失败（{exc}）。请在 Palm-Quad/simulation/lab 目录重新运行 tunnel.py 后点击「刷新」。",
                level="err",
            )
            return

        raw_groups = raw.get("groups") if isinstance(raw, dict) else None
        if not isinstance(raw_groups, list):
            self.clear(
                f"{path.name} 缺少有效的 groups 字段。请在 Palm-Quad/simulation/lab 目录重新运行 tunnel.py 后点击「刷新」。",
                level="err",
            )
            return

        groups = [g for g in raw_groups if isinstance(g, dict) and str(g.get("model", "")).strip()]
        if not groups:
            self.clear(
                f"{path.name} 中无有效对照数据。请在 Palm-Quad/simulation/lab 目录运行 tunnel.py 生成数据后点击「刷新」。",
                level="warn",
            )
            return

        prev_model = self.model_combo.currentText()
        prev_geom = self.geom_combo.currentData()

        self._syncing = True
        try:
            self.groups = groups
            self._populate_table()

            models = list(dict.fromkeys(str(g.get("model", "")) for g in self.groups))
            self.model_combo.clear()
            self.model_combo.addItems(models)
            self.model_combo.setEnabled(True)
            self.geom_combo.setEnabled(True)

            if prev_model in models:
                self.model_combo.setCurrentText(prev_model)
            self._sync_geom_combo(preferred=prev_geom)
        finally:
            self._syncing = False

        self._update_selected_view()

    def _group_stats(self, group: dict[str, Any]) -> tuple[int, int, float | None]:
        rows = group.get("rows")
        if not isinstance(rows, list):
            return 0, 0, None
        valid_rows = [r for r in rows if isinstance(r, dict)]
        limited_total = sum(int(r.get("limited", 0) or 0) for r in valid_rows)
        grids = [g for r in valid_rows if (g := _finite(r.get("grid"))) is not None]
        max_grid = max(grids) if grids else None
        return len(valid_rows), limited_total, max_grid

    def _populate_table(self) -> None:
        self.table.setRowCount(len(self.groups))
        for row_idx, g in enumerate(self.groups):
            model = str(g.get("model", ""))
            geom = str(g.get("geometry", ""))
            holdout = bool(g.get("holdout", False))
            mape_t = _finite(g.get("mapeT"))
            mape_p = _finite(g.get("mapeP"))
            count, limited_total, max_grid = self._group_stats(g)

            cells = [
                model,
                _geom_label(geom),
                _sample_label(holdout),
                f"{mape_t:.2f}%" if mape_t is not None else "—",
                f"{mape_p:.2f}%" if mape_p is not None else "—",
                f"{count}",
                f"{limited_total}",
                f"{max_grid:.2f}%" if max_grid is not None else "—",
            ]
            for col_idx, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignCenter if col_idx != 1 else (Qt.AlignVCenter | Qt.AlignLeft))
                if col_idx == 2 and holdout:
                    item.setForeground(QColor("#38BDF8"))
                elif col_idx == 3 and mape_t is not None:
                    item.setForeground(QColor("#6EE7B7" if mape_t < MAPE_T_LIMIT else "#FCD34D"))
                elif col_idx == 4 and mape_p is not None:
                    item.setForeground(QColor("#6EE7B7" if mape_p < MAPE_P_LIMIT else "#FCD34D"))
                elif col_idx == 7 and max_grid is not None:
                    item.setForeground(QColor("#6EE7B7" if max_grid < GRID_LIMIT else "#FCD34D"))
                self.table.setItem(row_idx, col_idx, item)

    def _sync_geom_combo(self, preferred: Any = None) -> None:
        model = self.model_combo.currentText()
        geoms = list(
            dict.fromkeys(
                str(g.get("geometry", ""))
                for g in self.groups
                if str(g.get("model", "")) == model
            )
        )
        self.geom_combo.clear()
        for geom in geoms:
            self.geom_combo.addItem(_geom_label(geom), geom)
        if preferred in geoms:
            idx = self.geom_combo.findData(preferred)
            if idx >= 0:
                self.geom_combo.setCurrentIndex(idx)

    def _on_model_changed(self) -> None:
        if self._syncing:
            return
        preferred = self.geom_combo.currentData()
        self._syncing = True
        try:
            self._sync_geom_combo(preferred=preferred)
        finally:
            self._syncing = False
        self._update_selected_view()

    def _on_geom_changed(self) -> None:
        if self._syncing:
            return
        self._update_selected_view()

    def _on_table_selected(self) -> None:
        if self._syncing:
            return
        row = self.table.currentRow()
        if not (0 <= row < len(self.groups)):
            return
        g = self.groups[row]
        model = str(g.get("model", ""))
        geom = str(g.get("geometry", ""))
        self._syncing = True
        try:
            self.model_combo.setCurrentText(model)
            self._sync_geom_combo(preferred=geom)
        finally:
            self._syncing = False
        self._update_selected_view(sync_table=False)

    def _find_selected_index(self) -> int:
        model = self.model_combo.currentText()
        geom = self.geom_combo.currentData()
        for idx, g in enumerate(self.groups):
            if str(g.get("model", "")) == model and str(g.get("geometry", "")) == geom:
                return idx
        return -1

    def _update_selected_view(self, sync_table: bool = True) -> None:
        idx = self._find_selected_index()
        if idx < 0:
            self._clear_plots()
            self.detail_label.setText("当前选中：无匹配分组")
            self._set_status("未找到所选型号与几何组合的数据。", level="warn")
            return

        if sync_table:
            self._syncing = True
            try:
                self.table.selectRow(idx)
            finally:
                self._syncing = False

        group = self.groups[idx]
        model = str(group.get("model", ""))
        geom = str(group.get("geometry", ""))
        holdout = bool(group.get("holdout", False))
        mape_t = _finite(group.get("mapeT"))
        mape_p = _finite(group.get("mapeP"))
        count, limited_total, max_grid = self._group_stats(group)

        raw_rows = group.get("rows")
        rows = [r for r in raw_rows if isinstance(r, dict)] if isinstance(raw_rows, list) else []
        rows.sort(key=lambda r: _finite(r.get("rpm")) or 0.0)

        rpm_ct_m, ct_m = [], []
        rpm_ct_p, ct_p = [], []
        rpm_cp_m, cp_m = [], []
        rpm_cp_p, cp_p = [], []

        for r in rows:
            rpm = _finite(r.get("rpm"))
            if rpm is None:
                continue
            if (v := _finite(r.get("ct"))) is not None:
                rpm_ct_m.append(rpm)
                ct_m.append(v)
            if (v := _finite(r.get("predCT"))) is not None:
                rpm_ct_p.append(rpm)
                ct_p.append(v)
            if (v := _finite(r.get("cp"))) is not None:
                rpm_cp_m.append(rpm)
                cp_m.append(v)
            if (v := _finite(r.get("predCP"))) is not None:
                rpm_cp_p.append(rpm)
                cp_p.append(v)

        self._ct_meas.setData(np.asarray(rpm_ct_m, dtype=float), np.asarray(ct_m, dtype=float))
        self._ct_pred.setData(np.asarray(rpm_ct_p, dtype=float), np.asarray(ct_p, dtype=float))
        self._cp_meas.setData(np.asarray(rpm_cp_m, dtype=float), np.asarray(cp_m, dtype=float))
        self._cp_pred.setData(np.asarray(rpm_cp_p, dtype=float), np.asarray(cp_p, dtype=float))

        ct_txt = f"{mape_t:.2f}%" if mape_t is not None else "—"
        cp_txt = f"{mape_p:.2f}%" if mape_p is not None else "—"
        grid_txt = f"{max_grid:.2f}%" if max_grid is not None else "—"
        self.detail_label.setText(
            f"当前选中：{model} · {_geom_label(geom)} · {_sample_label(holdout)} ｜ "
            f"CT MAPE {ct_txt} · CP MAPE {cp_txt} · {count} 个转速点 · "
            f"受限站累计 {limited_total} · 最大网格差 {grid_txt}"
        )

        if not rows:
            self._set_status(
                f"{model}（{geom}）无逐点转速记录，曲线已清空。",
                level="warn",
            )
            return

        exceeds: list[str] = []
        if mape_t is None or mape_t >= MAPE_T_LIMIT:
            exceeds.append(f"CT MAPE {ct_txt}")
        if mape_p is None or mape_p >= MAPE_P_LIMIT:
            exceeds.append(f"CP MAPE {cp_txt}")
        if max_grid is not None and max_grid >= GRID_LIMIT:
            exceeds.append(f"网格差 {grid_txt}")

        if exceeds:
            self._set_status(
                f"已加载 {len(self.groups)} 组静态风洞对照（只读）· 当前 {model} / {geom}（{_sample_label(holdout)}）"
                f"超出参考门槛：{'、'.join(exceeds)}。NeuralFoil 代理仿真与风洞实测分列对照。",
                level="warn",
            )
        else:
            self._set_status(
                f"已加载 {len(self.groups)} 组静态风洞对照（只读）· 当前 {model} / {geom}（{_sample_label(holdout)}）"
                f"满足参考门槛（CT {ct_txt} < 10%，CP {cp_txt} < 15%，最大网格差 {grid_txt} < 2%）。",
                level="ok",
            )
