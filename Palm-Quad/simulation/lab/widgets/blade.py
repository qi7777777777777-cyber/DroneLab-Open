"""Palm Quad Lab V1.4「三维桨叶参数化与截面示意」PySide6 中文交互页（纯离线 QPainter）。"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

DEFAULT_DIAMETER_M = 0.254
DEFAULT_BLADES = 2
DEFAULT_SOURCE = "内置教学默认桨叶（两叶 D=0.254 m，NACA0012 示意）"
DEFAULT_STATIONS: list[list[float]] = [
    [0.20, 0.10, 32.0],
    [0.40, 0.14, 24.0],
    [0.60, 0.13, 18.0],
    [0.80, 0.10, 14.0],
    [1.00, 0.06, 11.0],
]

_STYLE = """
QWidget#BladePage { background:#0F172A; color:#E2E8F0; }
QFrame#Card { background:#111827; border:1px solid #243247; border-radius:6px; }
QLabel { color:#CBD5E1; }
QDoubleSpinBox, QSpinBox, QComboBox {
    background:#0B1220; color:#F1F5F9; border:1px solid #334155;
    border-radius:4px; padding:3px 6px; font-family:Consolas, monospace;
}
QPushButton {
    background:#1E293B; color:#E2E8F0; border:1px solid #334155;
    border-radius:4px; padding:4px 10px; font-weight:600;
}
QPushButton:hover { background:#273549; border-color:#38BDF8; }
QPushButton#PrimaryBtn { background:#0E7490; border-color:#22D3EE; color:#ECFEFF; }
QTableWidget {
    background:#0B1220; alternate-background-color:#111827; color:#E2E8F0;
    gridline-color:#1E293B; border:1px solid #243247; font-family:Consolas, monospace; font-size:11px;
}
QHeaderView::section {
    background:#1E293B; color:#94A3B8; border:1px solid #243247; padding:3px; font-weight:700;
}
"""


def _finite(val: Any, name: str) -> float:
    try:
        x = float(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} 必须为有效数值") from exc
    if not math.isfinite(x):
        raise ValueError(f"{name} 必须为有限数值")
    return x


def validate_geometry(
    diameter: Any, blades: Any, stations: list[list[Any]], source: str, airfoil: str
) -> dict[str, Any]:
    """校验桨叶几何并返回标准字典，任何越界或格式错误抛出 ValueError。"""
    d = _finite(diameter, "直径 D")
    if d <= 0.0:
        raise ValueError("直径 D 必须大于 0 m")
    if isinstance(blades, bool) or not isinstance(blades, int) or blades < 1:
        raise ValueError("桨叶数必须为正整数")
    if airfoil not in ("NACA0012", ""):
        raise ValueError("翼型仅支持 'NACA0012' 或空字符串")
    if not isinstance(source, str):
        raise ValueError("来源必须为字符串")
    if len(stations) < 2:
        raise ValueError("至少需要 2 个径向站点")

    parsed: list[list[float]] = []
    prev_r: float | None = None
    for idx, row in enumerate(stations, start=1):
        if len(row) != 3:
            raise ValueError(f"第 {idx} 行站点必须包含 r/R、c/R、beta 三列")
        r = _finite(row[0], f"第 {idx} 行 r/R")
        c = _finite(row[1], f"第 {idx} 行 c/R")
        beta = _finite(row[2], f"第 {idx} 行 beta")
        if c <= 0.0:
            raise ValueError(f"第 {idx} 行弦长比 c/R 必须大于 0")
        if not (-90.0 < beta < 90.0):
            raise ValueError(f"第 {idx} 行扭角 beta 须位于 (-90°, 90°) 内")
        if prev_r is not None and r <= prev_r:
            raise ValueError(f"站位 r/R 必须严格递增（第 {idx} 行 {r:g} <= {prev_r:g}）")
        prev_r = r
        parsed.append([r, c, beta])

    if not (0.1 - 1e-9 <= parsed[0][0] <= 0.3 + 1e-9):
        raise ValueError(f"根部站位 r/R={parsed[0][0]:g} 超出允许范围 [0.1, 0.3]")
    if abs(parsed[-1][0] - 1.0) > 1e-6:
        raise ValueError(f"末端站位 r/R={parsed[-1][0]:g} 必须等于 1.0")
    parsed[-1][0] = 1.0

    return {
        "diameter": d,
        "blades": blades,
        "stations": parsed,
        "source": source,
        "airfoil": airfoil,
    }


def parse_uiuc_geom_text(text: str) -> list[list[float]]:
    """解析 UIUC *_geom.txt 三列文本（r/R、c/R、beta 度），忽略空行、注释与表头。"""
    rows: list[list[float]] = []
    header_seen = False
    for line_no, raw in enumerate(text.splitlines(), start=1):
        s = raw.strip()
        if not s or s.startswith(("#", "%", "//")):
            continue
        parts = s.replace(",", " ").split()
        if not rows and not header_seen:
            low = s.lower()
            if "r/r" in low or "c/r" in low or "beta" in low:
                header_seen = True
                continue
        if len(parts) != 3:
            raise ValueError(f"第 {line_no} 行列数无效（期望 3 列 r/R c/R beta，实际 {len(parts)} 列）")
        rows.append([_finite(parts[0], f"第{line_no}行r/R"), _finite(parts[1], f"第{line_no}行c/R"), _finite(parts[2], f"第{line_no}行beta")])
    if len(rows) < 2:
        raise ValueError("UIUC 几何文本有效站点不足 2 行")
    return rows


def _naca0012_loop() -> list[tuple[float, float]]:
    """返回 NACA0012 闭合截面点集 (x_c in [0,1], y_c)，按前缘绕行。"""
    xs = (0.0, 0.08, 0.22, 0.42, 0.68, 1.0)
    yt = [
        0.6 * (0.2969 * math.sqrt(x) - 0.1260 * x - 0.3516 * x**2 + 0.2843 * x**3 - 0.1036 * x**4)
        for x in xs
    ]
    upper = [(x, y) for x, y in zip(xs, yt)]
    lower = [(x, -y) for x, y in reversed(list(zip(xs[1:-1], yt[1:-1])))]
    return upper + lower


_NACA0012_PTS = _naca0012_loop()


class Blade3DCanvas(QWidget):
    """纯 QPainter 三维桨叶截面构网与深度排序可旋转投影画布。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(420, 320)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._geom: dict[str, Any] | None = None
        self._yaw_deg = 36.0
        self._pitch_deg = 28.0
        self._zoom = 1.0
        self._drag_pos: QPointF | None = None

    def set_geometry(self, geom: dict[str, Any] | None) -> None:
        self._geom = geom
        self.update()

    def reset_view(self) -> None:
        self._yaw_deg, self._pitch_deg, self._zoom = 36.0, 28.0, 1.0
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.position()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None:
            delta = event.position() - self._drag_pos
            self._drag_pos = event.position()
            self._yaw_deg = (self._yaw_deg + delta.x() * 0.6) % 360.0
            self._pitch_deg = max(-85.0, min(85.0, self._pitch_deg + delta.y() * 0.5))
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_pos = None

    def wheelEvent(self, event) -> None:
        step = 1.1 if event.angleDelta().y() > 0 else 1 / 1.1
        self._zoom = max(0.45, min(3.0, self._zoom * step))
        self.update()

    def _cam_pt(self, x: float, y: float, z: float, cy: float, sy: float, cp: float, sp: float) -> tuple[float, float, float]:
        x1 = x * cy - y * sy
        y1 = x * sy + y * cy
        return x1, y1 * cp + z * sp, -y1 * sp + z * cp

    def _project(self, pt: tuple[float, float, float], r_max: float, cx: float, cy_s: float, scale: float) -> QPointF:
        d_cam = 4.2 * r_max
        persp = d_cam / max(0.6 * r_max, d_cam - pt[1])
        return QPointF(cx + pt[0] * scale * persp, cy_s - pt[2] * scale * persp)

    def _build_polygons(self, geom: dict[str, Any]) -> list[tuple[float, list[tuple[float, float, float]], QColor, QColor]]:
        r_max = 0.5 * geom["diameter"]
        blades = geom["blades"]
        stations = geom["stations"]
        has_foil = geom["airfoil"] == "NACA0012"
        cy = math.cos(math.radians(self._yaw_deg))
        sy = math.sin(math.radians(self._yaw_deg))
        cp = math.cos(math.radians(self._pitch_deg))
        sp = math.sin(math.radians(self._pitch_deg))

        def to_cam(x: float, y: float, z: float) -> tuple[float, float, float]:
            return self._cam_pt(x, y, z, cy, sy, cp, sp)

        polys: list[tuple[float, list[tuple[float, float, float]], QColor, QColor]] = []

        def add_face(pts_c: list[tuple[float, float, float]], base: tuple[int, int, int], alpha: int, edge: QColor) -> None:
            ax, ay, az = pts_c[1][0] - pts_c[0][0], pts_c[1][1] - pts_c[0][1], pts_c[1][2] - pts_c[0][2]
            bx, by, bz = pts_c[-1][0] - pts_c[0][0], pts_c[-1][1] - pts_c[0][1], pts_c[-1][2] - pts_c[0][2]
            nx, ny, nz = ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx
            n_len = math.hypot(nx, ny, nz) or 1.0
            lit = 0.35 + 0.65 * abs((nx * 0.35 + ny * 0.72 + nz * 0.60) / n_len)
            fill = QColor(min(255, int(base[0] * lit)), min(255, int(base[1] * lit)), min(255, int(base[2] * lit)), alpha)
            depth = sum(p[1] for p in pts_c) / len(pts_c)
            polys.append((depth, pts_c, fill, edge))

        # 桨毂柱体
        hub_r = max(0.04 * r_max, min(0.14 * r_max, stations[0][0] * r_max * 0.85))
        hub_h = 0.08 * r_max
        n_hub = 12
        top_ring = [to_cam(hub_r * math.cos(2 * math.pi * i / n_hub), hub_r * math.sin(2 * math.pi * i / n_hub), hub_h) for i in range(n_hub)]
        bot_ring = [to_cam(hub_r * math.cos(2 * math.pi * i / n_hub), hub_r * math.sin(2 * math.pi * i / n_hub), -hub_h) for i in range(n_hub)]
        hub_edge = QColor("#64748B")
        for i in range(n_hub):
            j = (i + 1) % n_hub
            add_face([bot_ring[i], bot_ring[j], top_ring[j], top_ring[i]], (120, 140, 165), 235, hub_edge)
        add_face(top_ring, (148, 163, 184), 240, hub_edge)
        add_face(bot_ring, (100, 116, 139), 240, hub_edge)

        profile = _NACA0012_PTS if has_foil else [(0.0, 0.0), (1.0, 0.0)]
        base_rgb = (56, 189, 248) if has_foil else (245, 158, 11)
        edge_col = QColor("#082F49") if has_foil else QColor("#FDE68A")
        alpha = 232 if has_foil else 165

        for b_idx in range(blades):
            phi = 2.0 * math.pi * b_idx / blades
            c_phi, s_phi = math.cos(phi), math.sin(phi)
            rings: list[list[tuple[float, float, float]]] = []
            for r_ratio, c_ratio, beta_deg in stations:
                r = r_ratio * r_max
                chord = c_ratio * r_max
                br = math.radians(beta_deg)
                cb, sb = math.cos(br), math.sin(br)
                ring: list[tuple[float, float, float]] = []
                for xc, yc in profile:
                    s = (xc - 0.25) * chord
                    t = yc * chord
                    yl = s * cb + t * sb
                    zl = -s * sb + t * cb
                    wx = r * c_phi - yl * s_phi
                    wy = r * s_phi + yl * c_phi
                    ring.append(to_cam(wx, wy, zl))
                rings.append(ring)

            for s_i in range(len(rings) - 1):
                r0, r1 = rings[s_i], rings[s_i + 1]
                if has_foil:
                    m = len(r0)
                    for k in range(m):
                        kn = (k + 1) % m
                        add_face([r0[k], r0[kn], r1[kn], r1[k]], base_rgb, alpha, edge_col)
                else:
                    add_face([r0[0], r0[1], r1[1], r1[0]], base_rgb, alpha, edge_col)
            if has_foil:
                add_face(rings[0], (34, 211, 238), 220, edge_col)
                add_face(rings[-1], (34, 211, 238), 220, edge_col)

        polys.sort(key=lambda item: item[0])
        return polys

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#0B1220"))
        painter.setPen(QPen(QColor("#243247"), 1))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))

        if self._geom is None:
            painter.setPen(QColor("#FCA5A5"))
            painter.setFont(QFont("Microsoft YaHei UI", 11))
            painter.drawText(self.rect(), Qt.AlignCenter, "几何参数无效，请修正后查看三维投影")
            return

        r_max = 0.5 * self._geom["diameter"]
        cx, cy_s = self.width() * 0.5, self.height() * 0.52
        scale = min(self.width(), self.height()) * 0.45 * self._zoom / r_max

        for _, pts_c, fill, edge in self._build_polygons(self._geom):
            poly = QPolygonF([self._project(p, r_max, cx, cy_s, scale) for p in pts_c])
            painter.setBrush(fill)
            painter.setPen(QPen(edge, 1.0))
            painter.drawPolygon(poly)

        foil_tag = "NACA0012（示意）" if self._geom["airfoil"] == "NACA0012" else "缺翼型（仅弦线示意）"
        info = (
            f"D = {self._geom['diameter']:.4f} m ｜ {self._geom['blades']} 叶 ｜ "
            f"{len(self._geom['stations'])} 站点 ｜ {foil_tag}\n"
            f"左键拖拽旋转（方位 {self._yaw_deg:.0f}° / 俯仰 {self._pitch_deg:.0f}°）· 滚轮缩放"
        )
        painter.setPen(QColor("#94A3B8"))
        painter.setFont(QFont("Microsoft YaHei UI", 9))
        painter.drawText(self.rect().adjusted(10, 8, -10, -8), Qt.AlignTop | Qt.AlignLeft, info)


class BladePage(QWidget):
    """V1.4 交互式三维桨叶参数化页面（无参构造）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("BladePage")
        self.setStyleSheet(_STYLE)
        self._syncing = False
        self._source = DEFAULT_SOURCE
        self._build_ui()
        self.reset_default()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        top = QHBoxLayout()
        title = QLabel("V1.4 三维桨叶几何（可旋转投影 · 离线示意）")
        title.setStyleSheet("color:#22D3EE; font-size:14px; font-weight:700;")
        top.addWidget(title)
        top.addStretch(1)
        self.btn_import_file = QPushButton("导入 UIUC geom 文件")
        self.btn_import_file.setObjectName("PrimaryBtn")
        self.btn_import_text = QPushButton("粘贴 UIUC geom 文本")
        self.btn_reset = QPushButton("恢复教学默认")
        self.btn_reset_view = QPushButton("重置视角")
        for b in (self.btn_import_file, self.btn_import_text, self.btn_reset, self.btn_reset_view):
            top.addWidget(b)
        root.addLayout(top)

        self.lbl_badge = QLabel()
        self.lbl_badge.setWordWrap(True)
        root.addWidget(self.lbl_badge)

        self.lbl_error = QLabel()
        self.lbl_error.setWordWrap(True)
        self.lbl_error.setStyleSheet(
            "background:#7F1D1D; color:#FECACA; border:1px solid #EF4444; border-radius:4px; padding:4px 8px; font-weight:600;"
        )
        self.lbl_error.setVisible(False)
        root.addWidget(self.lbl_error)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 4, 0)
        left_lay.setSpacing(6)

        card = QFrame()
        card.setObjectName("Card")
        grid = QGridLayout(card)
        grid.setContentsMargins(8, 6, 8, 6)
        grid.setSpacing(5)

        self.spin_diameter = QDoubleSpinBox()
        self.spin_diameter.setRange(0.01, 5.0)
        self.spin_diameter.setDecimals(4)
        self.spin_diameter.setSingleStep(0.01)
        self.spin_diameter.setSuffix(" m")

        self.spin_blades = QSpinBox()
        self.spin_blades.setRange(1, 12)

        self.combo_airfoil = QComboBox()
        self.combo_airfoil.addItem("NACA0012（示意）", "NACA0012")
        self.combo_airfoil.addItem("无翼型（仅弦线示意）", "")

        self.lbl_source = QLabel(self._source)
        self.lbl_source.setWordWrap(True)
        self.lbl_source.setStyleSheet("color:#94A3B8; font-size:11px;")

        for row_i, (label, w) in enumerate(
            (("直径 D：", self.spin_diameter), ("桨叶数：", self.spin_blades), ("翼型截面：", self.combo_airfoil), ("来源：", self.lbl_source))
        ):
            grid.addWidget(QLabel(label), row_i, 0)
            grid.addWidget(w, row_i, 1)
        left_lay.addWidget(card)

        tbl_bar = QHBoxLayout()
        tbl_bar.addWidget(QLabel("径向站位表（根 r/R∈[0.1,0.3]，末端 1，严格递增）"))
        tbl_bar.addStretch(1)
        self.btn_add_row = QPushButton("+ 站点")
        self.btn_del_row = QPushButton("- 删除")
        tbl_bar.addWidget(self.btn_add_row)
        tbl_bar.addWidget(self.btn_del_row)
        left_lay.addLayout(tbl_bar)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["r/R", "c/R", "beta (°)"])
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        left_lay.addWidget(self.table, 1)

        self.canvas = Blade3DCanvas()
        splitter.addWidget(left)
        splitter.addWidget(self.canvas)
        splitter.setSizes([380, 680])
        root.addWidget(splitter, 1)

        # 页面最底部预留外部几何校核按钮区
        self.actions = QHBoxLayout()
        self.actions.setSpacing(6)
        root.addLayout(self.actions)

        self.btn_import_file.clicked.connect(self._on_open_file)
        self.btn_import_text.clicked.connect(self._on_paste_text)
        self.btn_reset.clicked.connect(self.reset_default)
        self.btn_reset_view.clicked.connect(self.canvas.reset_view)
        self.btn_add_row.clicked.connect(self._on_add_row)
        self.btn_del_row.clicked.connect(self._on_del_row)
        self.spin_diameter.valueChanged.connect(self._refresh)
        self.spin_blades.valueChanged.connect(self._refresh)
        self.combo_airfoil.currentIndexChanged.connect(self._refresh)
        self.table.itemChanged.connect(self._refresh)

    def _set_stations(self, stations: list[list[float]]) -> None:
        self._syncing = True
        try:
            self.table.setRowCount(len(stations))
            for r_i, row in enumerate(stations):
                for c_i, val in enumerate(row):
                    self.table.setItem(r_i, c_i, QTableWidgetItem(f"{val:g}"))
        finally:
            self._syncing = False

    def reset_default(self) -> None:
        self._syncing = True
        try:
            self.spin_diameter.setValue(DEFAULT_DIAMETER_M)
            self.spin_blades.setValue(DEFAULT_BLADES)
            self.combo_airfoil.setCurrentIndex(0)
            self._source = DEFAULT_SOURCE
            self.lbl_source.setText(self._source)
            self._set_stations([row[:] for row in DEFAULT_STATIONS])
        finally:
            self._syncing = False
        self._refresh()

    def import_geom_text(self, text: str, source: str = "UIUC geom 文本导入") -> bool:
        """导入 UIUC geom 文本（r/R c/R beta）；缺翼型自动切换为仅示意。"""
        try:
            stations = parse_uiuc_geom_text(text)
            validate_geometry(self.spin_diameter.value(), self.spin_blades.value(), stations, source, "")
        except ValueError as exc:
            self._show_error(f"UIUC 几何导入失败：{exc}")
            return False
        self._syncing = True
        try:
            self._source = source
            self.lbl_source.setText(source)
            self.combo_airfoil.setCurrentIndex(1)  # UIUC geom 不含翼型坐标，标为空字符串示意
            self._set_stations(stations)
        finally:
            self._syncing = False
        self._refresh()
        return True

    def import_geom_file(self, path: str | Path) -> bool:
        p = Path(path)
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            self._show_error(f"无法读取文件：{exc}")
            return False
        return self.import_geom_text(text, source=f"UIUC geom 文件：{p.name}")

    def geometry_data(self) -> dict[str, Any]:
        """返回校验后的桨叶几何字典；无效时抛出 ValueError。"""
        stations: list[list[Any]] = []
        for r_i in range(self.table.rowCount()):
            row = []
            for c_i in range(3):
                item = self.table.item(r_i, c_i)
                txt = item.text().strip() if item is not None else ""
                if not txt:
                    raise ValueError(f"第 {r_i + 1} 行第 {c_i + 1} 列为空")
                row.append(txt)
            stations.append(row)
        airfoil = str(self.combo_airfoil.currentData() or "")
        return validate_geometry(
            self.spin_diameter.value(),
            self.spin_blades.value(),
            stations,
            self._source,
            airfoil,
        )

    def _on_open_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入 UIUC geom 文本", "", "几何文本 (*.txt *.dat);;所有文件 (*.*)")
        if path:
            self.import_geom_file(path)

    def _on_paste_text(self) -> None:
        text, ok = QInputDialog.getMultiLineText(self, "粘贴 UIUC geom 文本", "每行三列：r/R  c/R  beta(度)")
        if ok and text.strip():
            self.import_geom_text(text, source="UIUC geom 剪贴板导入")

    def _on_add_row(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= self.table.rowCount() - 1:
            row = max(0, self.table.rowCount() - 2)
        self._syncing = True
        try:
            n = self.table.rowCount()
            if n >= 2 and row + 1 < n:
                vals = [
                    0.5 * (float(self.table.item(row, c).text()) + float(self.table.item(row + 1, c).text()))
                    for c in range(3)
                ]
                insert_at = row + 1
            else:
                vals, insert_at = [0.5, 0.1, 20.0], n
            self.table.insertRow(insert_at)
            for c, v in enumerate(vals):
                self.table.setItem(insert_at, c, QTableWidgetItem(f"{v:.4g}"))
        except (AttributeError, ValueError):
            self.table.insertRow(n)
            for c, v in enumerate((0.5, 0.1, 20.0)):
                self.table.setItem(n, c, QTableWidgetItem(f"{v:g}"))
        finally:
            self._syncing = False
        self._refresh()

    def _on_del_row(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            row = self.table.rowCount() - 1
        if self.table.rowCount() > 0 and row >= 0:
            self.table.removeRow(row)
            self._refresh()

    def _show_error(self, msg: str) -> None:
        self.lbl_error.setText(msg)
        self.lbl_error.setVisible(True)

    def _refresh(self) -> None:
        if self._syncing:
            return
        try:
            geom = self.geometry_data()
        except ValueError as exc:
            self._show_error(f"几何校验未通过：{exc}")
            self.canvas.set_geometry(None)
            return
        self.lbl_error.setVisible(False)
        if geom["airfoil"] == "NACA0012":
            self.lbl_badge.setStyleSheet(
                "background:#083344; color:#67E8F9; border:1px solid #06B6D4; border-radius:4px; padding:4px 8px; font-weight:600;"
            )
            self.lbl_badge.setText("【NACA0012 截面示意】当前按对称翼型构网投影，仅供教学与几何预览。")
        else:
            self.lbl_badge.setStyleSheet(
                "background:#3B2305; color:#FDE68A; border:1px solid #D97706; border-radius:4px; padding:4px 8px; font-weight:600;"
            )
            self.lbl_badge.setText("【缺翼型 · 仅弦线示意】未指定翼型剖面，仅绘制弦线扭转示意，不送结构分析。")
        self.canvas.set_geometry(geom)
