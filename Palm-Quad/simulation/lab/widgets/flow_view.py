"""Palm Quad Lab V2.6「三维非定常尾流回放」PySide6 中文页。

仅读取 V2.5 FLOWUnsteady 实跑输出的真实粒子数值帧（通过 flow_frames.load_frames），
采用 PyQtGraph 2D 等比例正交投影与可调 X 位置 y-z 薄截面（±2 mm）展示；
无数据时清空画面并提示先运行 V2.5，不生成任何替代动画或虚构粒子。
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from flow_frames import load_frames

_STYLE = """
QWidget#FlowViewPage {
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
"""

_BANNER_INFO = (
    "background-color:#0F2942; color:#BAE6FD; border:1px solid #0284C7; "
    "border-radius:4px; padding:4px 8px;"
)
_BANNER_OK = (
    "background-color:#064E3B; color:#6EE7B7; border:1px solid #10B981; "
    "border-radius:4px; padding:4px 8px; font-weight:600;"
)
_BANNER_WARN = (
    "background-color:#78350F; color:#FDE68A; border:1px solid #F59E0B; "
    "border-radius:4px; padding:4px 8px; font-weight:600;"
)

# 固定镜头几何尺度（米）：X 轴向约 0–0.05 m，Y/Z 约 ±0.13 m
_VIEW_CENTER = np.array([0.025, 0.0, 0.0], dtype=float)
_PROJ_LIMIT = 0.185
_SLICE_LIMIT = 0.145
_SLICE_HALF_M = 0.002  # ±2 mm 薄截面
_DEFAULT_AZ = 35
_DEFAULT_EL = 22
_DEFAULT_SLICE_MM = 10.0
_TIMER_MS = 80  # 慢放回放帧间隔（ms）


def _build_gamma_lut(steps: int = 32) -> tuple[QBrush, ...]:
    """按粒子涡量模长 |Γ| 映射的固定色带（青 → 绿 → 黄 → 橙红）。"""
    stops = [
        (0.00, (56, 189, 248)),
        (0.35, (52, 211, 153)),
        (0.70, (250, 204, 21)),
        (1.00, (249, 115, 22)),
    ]
    brushes: list[QBrush] = []
    for i in range(steps):
        u = i / max(steps - 1, 1)
        c0, c1 = stops[0], stops[-1]
        for j in range(len(stops) - 1):
            if stops[j][0] <= u <= stops[j + 1][0]:
                c0, c1 = stops[j], stops[j + 1]
                break
        span = max(c1[0] - c0[0], 1e-9)
        frac = (u - c0[0]) / span
        r = int(round(c0[1][0] + frac * (c1[1][0] - c0[1][0])))
        g = int(round(c0[1][1] + frac * (c1[1][1] - c0[1][1])))
        b = int(round(c0[1][2] + frac * (c1[1][2] - c0[1][2])))
        brushes.append(QBrush(QColor(r, g, b, 215)))
    return tuple(brushes)


_GAMMA_LUT = _build_gamma_lut()


class _OrbitPlotWidget(pg.PlotWidget):
    """支持左键拖动旋转的三维正交投影画布（锁定等比例与固定尺度）。"""

    dragged = Signal(float, float)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._drag_pos = None
        self.setCursor(Qt.OpenHandCursor)

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.LeftButton:
            self._drag_pos = ev.position()
            self.setCursor(Qt.ClosedHandCursor)
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev) -> None:
        if self._drag_pos is not None:
            pos = ev.position()
            dx = float(pos.x() - self._drag_pos.x())
            dy = float(pos.y() - self._drag_pos.y())
            self._drag_pos = pos
            self.dragged.emit(-dx * 0.5, dy * 0.5)
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:
        if ev.button() == Qt.LeftButton and self._drag_pos is not None:
            self._drag_pos = None
            self.setCursor(Qt.OpenHandCursor)
            ev.accept()
            return
        super().mouseReleaseEvent(ev)


class FlowViewPage(QWidget):
    """V2.6 三维非定常尾流回放页（FLOWUnsteady V2.5 真实数值帧）。"""

    def __init__(self, owner: Any = None) -> None:
        super().__init__()
        self.owner = owner
        self.frames: list[dict[str, Any]] = []
        self._loaded_once = False
        self._gamma_scale = 1.0
        self._slowdown_ratio: float | None = None

        self.timer = QTimer(self)
        self.timer.setInterval(_TIMER_MS)
        self.timer.timeout.connect(self._on_tick)

        self.setObjectName("FlowViewPage")
        self.setStyleSheet(_STYLE)
        self._build_ui()
        self.clear("尚未加载 V2.5 尾流帧，点击「重新加载」或先在 V2.5 FLOW 页运行单桨算例。")

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(6)

        # 顶栏：标题、加载与播放控制
        top_card = QFrame()
        top_card.setObjectName("Card")
        top_layout = QHBoxLayout(top_card)
        top_layout.setContentsMargins(10, 6, 10, 6)
        top_layout.setSpacing(8)

        title = QLabel("V2.6 三维非定常尾流回放（仿真慢放 · 真实粒子帧 · 未实测）")
        title.setObjectName("SectionTitle")
        top_layout.addWidget(title, 1)

        self.reload_btn = QPushButton("重新加载")
        self.reload_btn.setObjectName("PrimaryBtn")
        self.reload_btn.clicked.connect(self.reload)
        top_layout.addWidget(self.reload_btn)

        self.play_btn = QPushButton("播放")
        self.play_btn.setEnabled(False)
        self.play_btn.clicked.connect(self.toggle_play)
        top_layout.addWidget(self.play_btn)

        self.reset_view_btn = QPushButton("重置视角")
        self.reset_view_btn.clicked.connect(self._reset_view)
        top_layout.addWidget(self.reset_view_btn)

        root.addWidget(top_card)

        # 状态提示条
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(Qt.PlainText)
        root.addWidget(self.status_label)

        # 时间轴与视角/截面参数栏
        ctrl_card = QFrame()
        ctrl_card.setObjectName("Card")
        ctrl_vbox = QVBoxLayout(ctrl_card)
        ctrl_vbox.setContentsMargins(10, 6, 10, 6)
        ctrl_vbox.setSpacing(6)

        time_row = QHBoxLayout()
        time_row.setSpacing(8)
        time_row.addWidget(QLabel("时间轴："))

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.setEnabled(False)
        self.slider.valueChanged.connect(self._render_current)
        time_row.addWidget(self.slider, 1)

        self.readout_label = QLabel("步 — · 仿真时间 — ms · 粒子 0 · 截内 0 · 慢放 —")
        self.readout_label.setObjectName("MonoValue")
        self.readout_label.setTextFormat(Qt.PlainText)
        time_row.addWidget(self.readout_label)
        ctrl_vbox.addLayout(time_row)

        param_row = QHBoxLayout()
        param_row.setSpacing(8)

        param_row.addWidget(QLabel("方位角："))
        self.az_spin = QSpinBox()
        self.az_spin.setRange(-180, 180)
        self.az_spin.setSingleStep(5)
        self.az_spin.setSuffix("°")
        self.az_spin.setValue(_DEFAULT_AZ)
        self.az_spin.valueChanged.connect(self._render_current)
        param_row.addWidget(self.az_spin)

        param_row.addWidget(QLabel("俯仰角："))
        self.el_spin = QSpinBox()
        self.el_spin.setRange(-89, 89)
        self.el_spin.setSingleStep(5)
        self.el_spin.setSuffix("°")
        self.el_spin.setValue(_DEFAULT_EL)
        self.el_spin.valueChanged.connect(self._render_current)
        param_row.addWidget(self.el_spin)

        param_row.addSpacing(12)
        param_row.addWidget(QLabel("Y-Z 薄截面 X 位置："))
        self.slice_spin = QDoubleSpinBox()
        self.slice_spin.setRange(0.0, 50.0)
        self.slice_spin.setDecimals(1)
        self.slice_spin.setSingleStep(1.0)
        self.slice_spin.setSuffix(" mm (±2 mm)")
        self.slice_spin.setValue(_DEFAULT_SLICE_MM)
        self.slice_spin.valueChanged.connect(self._render_current)
        param_row.addWidget(self.slice_spin)

        param_row.addStretch(1)
        drag_hint = QLabel("提示：左键拖动左图可旋转三维点云，按 |Γ| 着色，绝不补点。")
        drag_hint.setObjectName("NoteText")
        param_row.addWidget(drag_hint)
        ctrl_vbox.addLayout(param_row)

        root.addWidget(ctrl_card)

        # 双图区：左侧三维正交投影 + 右侧 y-z 薄截面
        plots = QHBoxLayout()
        plots.setSpacing(8)
        root.addLayout(plots, 1)

        self.proj_plot = _OrbitPlotWidget(background="#0B1220")
        self.proj_plot.setTitle("三维真实尾流点云正交投影（左键拖动旋转 · 固定尺度）")
        self.proj_plot.setLabel("bottom", "投影水平", "m")
        self.proj_plot.setLabel("left", "投影竖直", "m")
        self.proj_plot.showGrid(x=True, y=True, alpha=0.16)
        self.proj_plot.setAspectLocked(True, ratio=1.0)
        self.proj_plot.setMouseEnabled(x=False, y=False)
        self.proj_plot.setMenuEnabled(False)
        self.proj_plot.setRange(
            xRange=(-_PROJ_LIMIT, _PROJ_LIMIT),
            yRange=(-_PROJ_LIMIT, _PROJ_LIMIT),
            padding=0.0,
        )
        self.proj_plot.dragged.connect(self._on_orbit_drag)

        # 三轴标识线与文字（固定使用真实坐标系原点与方向）
        self._axis_x = self.proj_plot.plot([], [], pen=pg.mkPen("#F59E0B", width=2.2))
        self._axis_y = self.proj_plot.plot([], [], pen=pg.mkPen("#10B981", width=2.0))
        self._axis_z = self.proj_plot.plot([], [], pen=pg.mkPen("#38BDF8", width=2.0))
        self._label_x = pg.TextItem("X 轴向 (0.06m)", color="#FBBF24", anchor=(0.5, 0.5))
        self._label_y = pg.TextItem("Y (0.13m)", color="#34D399", anchor=(0.5, 0.5))
        self._label_z = pg.TextItem("Z (0.13m)", color="#7DD3FC", anchor=(0.5, 0.5))
        self.proj_plot.addItem(self._label_x)
        self.proj_plot.addItem(self._label_y)
        self.proj_plot.addItem(self._label_z)

        self._proj_scatter = pg.ScatterPlotItem(size=3.5, pen=None, pxMode=True)
        self.proj_plot.addItem(self._proj_scatter)
        plots.addWidget(self.proj_plot, 3)

        self.slice_plot = pg.PlotWidget(background="#0B1220")
        self.slice_plot.setTitle("Y-Z 薄截面（X = 10.0 ± 2.0 mm）")
        self.slice_plot.setLabel("bottom", "Y", "m")
        self.slice_plot.setLabel("left", "Z", "m")
        self.slice_plot.showGrid(x=True, y=True, alpha=0.18)
        self.slice_plot.setAspectLocked(True, ratio=1.0)
        self.slice_plot.setMouseEnabled(x=False, y=False)
        self.slice_plot.setMenuEnabled(False)
        self.slice_plot.setRange(
            xRange=(-_SLICE_LIMIT, _SLICE_LIMIT),
            yRange=(-_SLICE_LIMIT, _SLICE_LIMIT),
            padding=0.0,
        )
        self._slice_scatter = pg.ScatterPlotItem(size=4.5, pen=None, pxMode=True)
        self.slice_plot.addItem(self._slice_scatter)
        plots.addWidget(self.slice_plot, 2)

        # 底部声明
        note = QLabel(
            "边界说明：本页仅回放 V2.5 FLOWUnsteady 上游单桨单圈数值仿真帧（总长约 11.11 ms，慢放显示，非实时）；"
            "首帧为 0 粒子，所有散点均来自求解器真实 HDF5 粒子坐标，未达稳态、未实测，不作飞行或结构定型依据。"
        )
        note.setObjectName("NoteText")
        note.setWordWrap(True)
        root.addWidget(note)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._loaded_once:
            self._loaded_once = True
            self.reload()

    def hideEvent(self, event) -> None:
        self.pause()
        super().hideEvent(event)

    def _set_status(self, text: str, level: str = "info") -> None:
        self.status_label.setText(text)
        style = {
            "ok": _BANNER_OK,
            "warn": _BANNER_WARN,
        }.get(level, _BANNER_INFO)
        self.status_label.setStyleSheet(style)

    def pause(self) -> None:
        if self.timer.isActive():
            self.timer.stop()
        self.play_btn.setText("播放")

    def toggle_play(self) -> None:
        if not self.frames:
            self.pause()
            return
        if self.timer.isActive():
            self.pause()
        else:
            if self.slider.value() >= len(self.frames) - 1:
                self.slider.setValue(0)
            self.timer.start()
            self.play_btn.setText("暂停")

    def _on_tick(self) -> None:
        if not self.frames:
            self.pause()
            return
        nxt = self.slider.value() + 1
        if nxt >= len(self.frames):
            nxt = 0
        self.slider.setValue(nxt)

    def _reset_view(self) -> None:
        self.az_spin.blockSignals(True)
        self.el_spin.blockSignals(True)
        self.az_spin.setValue(_DEFAULT_AZ)
        self.el_spin.setValue(_DEFAULT_EL)
        self.az_spin.blockSignals(False)
        self.el_spin.blockSignals(False)
        self._render_current()

    def _on_orbit_drag(self, d_az: float, d_el: float) -> None:
        az = int(round(self.az_spin.value() + d_az))
        while az > 180:
            az -= 360
        while az < -180:
            az += 360
        el = max(-89, min(89, int(round(self.el_spin.value() + d_el))))
        self.az_spin.blockSignals(True)
        self.el_spin.blockSignals(True)
        self.az_spin.setValue(az)
        self.el_spin.setValue(el)
        self.az_spin.blockSignals(False)
        self.el_spin.blockSignals(False)
        self._render_current()

    def clear(self, message: str = "请先运行 V2.5 单桨算例，再重新加载三维尾流数据。", level: str = "warn") -> None:
        self.pause()
        self.frames = []
        self._gamma_scale = 1.0
        self._slowdown_ratio = None
        self.slider.blockSignals(True)
        self.slider.setRange(0, 0)
        self.slider.setValue(0)
        self.slider.setEnabled(False)
        self.slider.blockSignals(False)
        self.play_btn.setEnabled(False)

        empty = np.empty(0, dtype=float)
        self._proj_scatter.setData(x=empty, y=empty)
        self._slice_scatter.setData(x=empty, y=empty)
        self._update_axes()
        self.slice_plot.setTitle(
            f"Y-Z 薄截面（X = {self.slice_spin.value():.1f} ± 2.0 mm · 无数据）"
        )
        self.readout_label.setText("步 — · 仿真时间 — ms · 粒子 0 · 截内 0 · 慢放 —")
        self._set_status(message, level)

    def reload(self) -> None:
        """从 V2.5 求解输出加载真实尾流帧；无数据或校验失败时清空并提示先跑 V2.5。"""
        self.pause()
        try:
            loaded = load_frames()
            if not isinstance(loaded, list) or not loaded:
                raise ValueError("未读取到有效帧数据")
            for idx, frame in enumerate(loaded):
                pts = np.asarray(frame["x"], dtype=float)
                gam = np.asarray(frame["gamma"], dtype=float)
                if pts.ndim != 2 or pts.shape[1] != 3 or gam.shape != pts.shape:
                    raise ValueError(f"第 {idx} 帧粒子维度异常")
                if pts.size and (not np.isfinite(pts).all() or not np.isfinite(gam).all()):
                    raise ValueError(f"第 {idx} 帧包含非有限数值")
                _ = float(frame["t"])
                _ = int(frame["step"])
        except Exception as exc:
            self.clear(f"无法加载三维尾流帧（{exc}）。请先在 V2.5 FLOW 页运行单桨算例，再点击「重新加载」。", level="warn")
            return

        self.frames = loaded
        self._gamma_scale = self._compute_gamma_scale(loaded)
        self._slowdown_ratio = self._compute_slowdown(loaded)

        self.slider.blockSignals(True)
        self.slider.setRange(0, len(self.frames) - 1)
        self.slider.setValue(0)
        self.slider.setEnabled(len(self.frames) > 1)
        self.slider.blockSignals(False)
        self.play_btn.setEnabled(len(self.frames) > 1)

        t_end_ms = float(self.frames[-1]["t"]) * 1000.0
        n_end = int(np.asarray(self.frames[-1]["x"]).shape[0])
        slow_txt = f"慢放约 {self._slowdown_ratio:.0f}×" if self._slowdown_ratio else "慢放回放"
        self._set_status(
            f"已加载 V2.5 真实仿真尾流：{len(self.frames)} 帧（步 {self.frames[0]['step']}–{self.frames[-1]['step']}，"
            f"仿真时长 {t_end_ms:.3f} ms，末帧 {n_end} 粒子，{slow_txt}；单圈仿真未达稳态、未实测）。",
            level="ok",
        )
        self._render_current()

    @staticmethod
    def _compute_gamma_scale(frames: list[dict[str, Any]]) -> float:
        mags = []
        for frame in frames:
            gam = np.asarray(frame["gamma"], dtype=float)
            if gam.shape[0] > 0:
                mags.append(np.linalg.norm(gam, axis=1))
        if not mags:
            return 1.0
        all_mag = np.concatenate(mags)
        p95 = float(np.percentile(all_mag, 95))
        return p95 if math.isfinite(p95) and p95 > 1e-12 else 1.0

    def _compute_slowdown(self, frames: list[dict[str, Any]]) -> float | None:
        if len(frames) < 2:
            return None
        dt = float(frames[-1]["t"]) - float(frames[0]["t"])
        if dt <= 0.0:
            return None
        avg_dt = dt / (len(frames) - 1)
        play_dt = self.timer.interval() / 1000.0
        return play_dt / avg_dt if avg_dt > 0.0 else None

    def _projection_basis(self) -> tuple[np.ndarray, np.ndarray]:
        az = math.radians(float(self.az_spin.value()))
        el = math.radians(float(self.el_spin.value()))
        ca, sa = math.cos(az), math.sin(az)
        ce, se = math.cos(el), math.sin(el)
        u_axis = np.array([-sa, ca, 0.0], dtype=float)
        v_axis = np.array([-se * ca, -se * sa, ce], dtype=float)
        return u_axis, v_axis

    def _project_points(self, pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        u_axis, v_axis = self._projection_basis()
        rel = pts - _VIEW_CENTER
        return rel @ u_axis, rel @ v_axis

    def _update_axes(self) -> None:
        origin = np.array([[0.0, 0.0, 0.0]], dtype=float)
        tips = np.array(
            [
                [0.06, 0.0, 0.0],
                [0.0, 0.13, 0.0],
                [0.0, 0.0, 0.13],
            ],
            dtype=float,
        )
        ou, ov = self._project_points(origin)
        tu, tv = self._project_points(tips)
        o_u, o_v = float(ou[0]), float(ov[0])

        self._axis_x.setData([o_u, float(tu[0])], [o_v, float(tv[0])])
        self._axis_y.setData([o_u, float(tu[1])], [o_v, float(tv[1])])
        self._axis_z.setData([o_u, float(tu[2])], [o_v, float(tv[2])])
        self._label_x.setPos(float(tu[0]), float(tv[0]))
        self._label_y.setPos(float(tu[1]), float(tv[1]))
        self._label_z.setPos(float(tu[2]), float(tv[2]))

    def _brushes_for_gamma(self, gamma: np.ndarray) -> list[QBrush]:
        if gamma.shape[0] == 0:
            return []
        mag = np.linalg.norm(gamma, axis=1)
        norm = np.clip(mag / self._gamma_scale, 0.0, 1.0)
        idx = np.rint(norm * (len(_GAMMA_LUT) - 1)).astype(int)
        return [_GAMMA_LUT[i] for i in idx]

    def _render_current(self) -> None:
        self._update_axes()
        x_slice_mm = float(self.slice_spin.value())
        x_slice_m = x_slice_mm * 1e-3

        if not self.frames:
            self.slice_plot.setTitle(f"Y-Z 薄截面（X = {x_slice_mm:.1f} ± 2.0 mm · 无数据）")
            return

        idx = max(0, min(self.slider.value(), len(self.frames) - 1))
        frame = self.frames[idx]
        pts = np.asarray(frame["x"], dtype=float)
        gam = np.asarray(frame["gamma"], dtype=float)
        t_ms = float(frame["t"]) * 1000.0
        step = int(frame["step"])
        max_step = int(self.frames[-1]["step"])
        n_total = int(pts.shape[0])

        if n_total == 0:
            empty = np.empty(0, dtype=float)
            self._proj_scatter.setData(x=empty, y=empty)
            self._slice_scatter.setData(x=empty, y=empty)
            n_slice = 0
        else:
            u, v = self._project_points(pts)
            brushes = self._brushes_for_gamma(gam)
            self._proj_scatter.setData(x=u, y=v, brush=brushes)

            mask = np.abs(pts[:, 0] - x_slice_m) <= _SLICE_HALF_M
            n_slice = int(np.count_nonzero(mask))
            if n_slice == 0:
                empty = np.empty(0, dtype=float)
                self._slice_scatter.setData(x=empty, y=empty)
            else:
                slice_pts = pts[mask]
                slice_brushes = [brushes[i] for i in np.flatnonzero(mask)]
                self._slice_scatter.setData(
                    x=slice_pts[:, 1],
                    y=slice_pts[:, 2],
                    brush=slice_brushes,
                )

        self.slice_plot.setTitle(
            f"Y-Z 薄截面（X = {x_slice_mm:.1f} ± 2.0 mm · 截内 {n_slice} 粒子）"
        )
        slow_txt = f"慢放 {self._slowdown_ratio:.0f}×" if self._slowdown_ratio else f"慢放 {_TIMER_MS} ms/帧"
        self.readout_label.setText(
            f"步 {step}/{max_step} · 仿真时间 {t_ms:.3f} ms · 总粒子 {n_total} · 截内 {n_slice} · {slow_txt}"
        )
