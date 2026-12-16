"""
Palm Quad Lab — V0.3/V0.4 虚拟串口、双轴姿态曲线与三维姿态可视化工作页。

布局设计（适配 1280×720 及高 DPI）：
- 顶部数据源与连接控制卡片：连接状态徽章、模拟/本地 CSV 来源标注、选择 CSV / 恢复默认、
  连接/开始、暂停/继续、停止/断开、重播/重连、回放倍速、导出有效 CSV
- 中部左右分栏（QSplitter）：
  - 左侧：实时横滚/俯仰/航向固定参考/时刻读数卡片 + 视图切换栏（3D + 曲线联动 / 3D 姿态 / 双轴曲线 + 一键恢复视角）
    + 自绘掌心四轴 3D 姿态画布与 PyQtGraph 双轴实时曲线同页联动分栏
  - 右侧：会话与异常统计卡片 + 实时事件/异常日志
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable

import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from virtual_serial import (
    AttitudeSample,
    AttitudeStreamStats,
    DEFAULT_SYNTHETIC_CSV,
    VIRTUAL_SERIAL_URL,
    VirtualSerialAttitudeSource,
)
from widgets.attitude_3d_widget import Attitude3DWidget


STATE_BADGE_INFO: dict[str, tuple[str, str]] = {
    "DISCONNECTED": (
        "未连接",
        "background-color:#1E293B; color:#CBD5E1; border:1px solid #64748B;",
    ),
    "STREAMING": (
        "已连接 · 传输中",
        "background-color:#064E3B; color:#34D399; border:1px solid #10B981;",
    ),
    "PAUSED": (
        "已暂停",
        "background-color:#451A03; color:#FBBF24; border:1px solid #D97706;",
    ),
    "COMPLETED": (
        "传输完成",
        "background-color:#0C4A6E; color:#38BDF8; border:1px solid #0EA5E9;",
    ),
    "ERROR": (
        "连接异常",
        "background-color:#7F1D1D; color:#FCA5A5; border:1px solid #EF4444;",
    ),
}


class VirtualSerialPage(QWidget):
    """独立虚拟串口工作页，避免横向挤压且不干扰单轴控制仿真状态。"""

    attitudeSampleReceived = Signal(object)  # AttitudeSample（供 V0.4 3D 视图等订阅）
    sessionStarted = Signal(int, str)  # (session_id, source_label)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        pg.setConfigOptions(antialias=True, background="#111827", foreground="#CBD5E1")

        self.source = VirtualSerialAttitudeSource(DEFAULT_SYNTHETIC_CSV)
        self._window_s: float = 0.0  # 默认显示全部，12.99 s 合成曲线一目了然
        self._auto_follow: bool = True
        self._updating_range: bool = False
        self._last_rendered_count: int = -1
        self._last_rendered_session: int = -1
        self._last_log_snapshot: list[tuple[str, str]] = []
        self._view_mode: str = "split"  # "split" | "3d" | "plot"

        self._build_ui()
        self._connect_signals()

        # 30 Hz 轻量级 UI 轮询定时器（实际串口收发在后台线程，绝不阻塞事件循环）
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(33)
        self._poll_timer.timeout.connect(self.refresh_from_source)
        self._poll_timer.start()

        self.refresh_from_source(force_plot=True)

    # --- 对外双轴订阅接口（供 V0.4 复用） ---

    def subscribe(self, callback: Callable[[AttitudeSample], None]) -> Callable[[], None]:
        return self.source.subscribe(callback)

    def unsubscribe(self, callback: Callable[[AttitudeSample], None]) -> None:
        self.source.unsubscribe(callback)

    def latest_attitude(self) -> AttitudeSample | None:
        return self.source.latest_attitude()

    @property
    def view_mode(self) -> str:
        return self._view_mode

    # --- 页面构建 ---

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(8)

        # 1. 顶部连接与数据源控制卡片
        top_card = QFrame()
        top_card.setObjectName("CardFrame")
        top_v = QVBoxLayout(top_card)
        top_v.setContentsMargins(12, 8, 12, 8)
        top_v.setSpacing(6)

        # Row 1: 状态徽章 + 数据源说明 + 选择 CSV
        r1 = QHBoxLayout()
        r1.setSpacing(10)

        self.lbl_conn_badge = QLabel("未连接")
        self.lbl_conn_badge.setObjectName("StatusBadge")
        r1.addWidget(self.lbl_conn_badge)

        self.lbl_sim_tag = QLabel("纯软件模拟 · loop://")
        self.lbl_sim_tag.setStyleSheet(
            "background-color:#1E1B4B; color:#C4B5FD; border:1px solid #6366F1; "
            "border-radius:10px; padding:3px 10px; font-size:11px; font-weight:700;"
        )
        r1.addWidget(self.lbl_sim_tag)

        self.lbl_source_info = QLabel()
        self.lbl_source_info.setStyleSheet("color:#E2E8F0; font-weight:600; font-size:12px;")
        r1.addWidget(self.lbl_source_info, stretch=1)

        self.btn_choose_csv = QPushButton("选择本地 CSV…")
        self.btn_choose_csv.setToolTip("选择符合 t_us,roll_deg,pitch_deg 格式的本地姿态 CSV 作为虚拟串口输入")
        r1.addWidget(self.btn_choose_csv)

        self.btn_default_csv = QPushButton("恢复默认模拟源")
        self.btn_default_csv.setToolTip("恢复为项目内置 SYNTHETIC_attitude.csv（1,300 条模拟双轴姿态样本）")
        r1.addWidget(self.btn_default_csv)
        top_v.addLayout(r1)

        # Row 2: 传输按钮 + 倍速 + 导出
        r2 = QHBoxLayout()
        r2.setSpacing(8)

        self.btn_connect = QPushButton("▶ 连接 / 开始")
        self.btn_connect.setObjectName("PrimaryButton")
        self.btn_connect.setMinimumWidth(116)
        r2.addWidget(self.btn_connect)

        self.btn_pause = QPushButton("⏸ 暂停")
        self.btn_pause.setMinimumWidth(84)
        self.btn_pause.setEnabled(False)
        r2.addWidget(self.btn_pause)

        self.btn_stop = QPushButton("■ 停止 / 断开")
        self.btn_stop.setMinimumWidth(104)
        self.btn_stop.setEnabled(False)
        r2.addWidget(self.btn_stop)

        self.btn_replay = QPushButton("↺ 重播 / 重连")
        self.btn_replay.setToolTip("断开当前会话并以新会话编号从第 1 条重新发送")
        r2.addWidget(self.btn_replay)

        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setStyleSheet("color:#26354B;")
        r2.addWidget(sep)

        spd_lbl = QLabel("发送速率:")
        spd_lbl.setObjectName("MutedHint")
        r2.addWidget(spd_lbl)

        self.speed_combo = QComboBox()
        self.speed_combo.setFixedWidth(104)
        for text, spd in (
            ("0.5× 慢放", 0.5),
            ("1× 原时序", 1.0),
            ("2× 加速", 2.0),
            ("4× 快速", 4.0),
            ("10× 极速", 10.0),
        ):
            self.speed_combo.addItem(text, spd)
        self.speed_combo.setCurrentIndex(1)  # 默认 1× 原时序
        r2.addWidget(self.speed_combo)

        self.chk_boot_log = QCheckBox("发送模拟启动日志")
        self.chk_boot_log.setChecked(True)
        self.chk_boot_log.setToolTip("在 CSV 表头前发送模拟 ESP-IDF 启动日志，验证解析器自动过滤非数据行")
        r2.addWidget(self.chk_boot_log)

        r2.addStretch(1)

        self.btn_export_csv = QPushButton("导出有效 CSV")
        self.btn_export_csv.setToolTip("导出当前会话收到的全部有效双轴姿态样本（t_us,roll_deg,pitch_deg），可由原工具读回")
        self.btn_export_csv.setEnabled(False)
        r2.addWidget(self.btn_export_csv)

        top_v.addLayout(r2)
        root.addWidget(top_card)

        # 2. 中部左右分栏
        splitter = QSplitter(Qt.Horizontal)

        # 左侧：实时读数卡片 + 视图切换栏 + 3D 姿态 / 双轴曲线联动区
        left_w = QWidget()
        left_v = QVBoxLayout(left_w)
        left_v.setContentsMargins(0, 0, 0, 0)
        left_v.setSpacing(6)

        readout_row = QHBoxLayout()
        readout_row.setSpacing(8)

        self.lbl_roll_val = self._make_readout_card(
            readout_row,
            title="横滚角 Roll (+右倾)",
            accent="#22D3EE",
            sub="FRD 绕 +X 右侧下沉",
        )
        self.lbl_pitch_val = self._make_readout_card(
            readout_row,
            title="俯仰角 Pitch (+抬头)",
            accent="#F59E0B",
            sub="FRD 绕 +Y 机头抬起",
        )
        self.lbl_yaw_ref_val = self._make_readout_card(
            readout_row,
            title="航向参考 Yaw",
            accent="#94A3B8",
            sub="无航向数据 · 固定 0° 参考",
            initial_text="0.00°",
        )
        self.lbl_time_val, self.lbl_time_sub = self._make_time_card(readout_row)
        left_v.addLayout(readout_row)

        # 视图切换与视角控制栏（同页切换，保持会话/时钟/暂停完全连续）
        view_bar = QHBoxLayout()
        view_bar.setContentsMargins(2, 0, 2, 0)
        view_bar.setSpacing(6)

        v_lbl = QLabel("视图:")
        v_lbl.setObjectName("MutedHint")
        view_bar.addWidget(v_lbl)

        self._view_mode_group = QButtonGroup(self)
        self._view_mode_group.setExclusive(True)

        self.btn_mode_split = QPushButton("3D + 曲线联动")
        self.btn_mode_split.setObjectName("ModeButton")
        self.btn_mode_split.setCheckable(True)
        self.btn_mode_split.setChecked(True)
        self.btn_mode_split.setToolTip("同页并排联动显示三维姿态与双轴实时曲线")
        self._view_mode_group.addButton(self.btn_mode_split)
        view_bar.addWidget(self.btn_mode_split)

        self.btn_mode_3d = QPushButton("3D 姿态")
        self.btn_mode_3d.setObjectName("ModeButton")
        self.btn_mode_3d.setCheckable(True)
        self.btn_mode_3d.setToolTip("大画幅展示掌心四轴三维刚体姿态（保持虚拟串口会话连续）")
        self._view_mode_group.addButton(self.btn_mode_3d)
        view_bar.addWidget(self.btn_mode_3d)

        self.btn_mode_plot = QPushButton("双轴曲线")
        self.btn_mode_plot.setObjectName("ModeButton")
        self.btn_mode_plot.setCheckable(True)
        self.btn_mode_plot.setToolTip("全宽展示双轴姿态随时间曲线（保持虚拟串口会话连续）")
        self._view_mode_group.addButton(self.btn_mode_plot)
        view_bar.addWidget(self.btn_mode_plot)

        view_bar.addStretch(1)

        self.lbl_camera_hint = QLabel("左键拖拽绕看 · 滚轮缩放 · 镜头操作不改数据")
        self.lbl_camera_hint.setObjectName("MutedHint")
        view_bar.addWidget(self.lbl_camera_hint)

        self.btn_reset_camera = QPushButton("↺ 恢复视角")
        self.btn_reset_camera.setToolTip("一键恢复默认斜后上方观察视角（不影响姿态数据与曲线）")
        self.btn_reset_camera.setFixedHeight(26)
        view_bar.addWidget(self.btn_reset_camera)

        left_v.addLayout(view_bar)

        # 3D 姿态与双轴曲线联动分栏容器
        self.viz_splitter = QSplitter(Qt.Horizontal)

        self.attitude_3d_card = QFrame()
        self.attitude_3d_card.setObjectName("CardFrame")
        a3d_v = QVBoxLayout(self.attitude_3d_card)
        a3d_v.setContentsMargins(3, 3, 3, 3)
        a3d_v.setSpacing(0)
        self.attitude_3d = Attitude3DWidget()
        a3d_v.addWidget(self.attitude_3d)

        # PyQtGraph 双轴姿态随时间曲线卡片
        self.plot_card = QFrame()
        self.plot_card.setObjectName("CardFrame")
        p_v = QVBoxLayout(self.plot_card)
        p_v.setContentsMargins(8, 6, 8, 6)
        p_v.setSpacing(4)

        p_bar = QHBoxLayout()
        p_bar.setSpacing(8)

        self.chk_roll = QCheckBox("横滚 Roll")
        self.chk_roll.setChecked(True)
        self.chk_roll.setStyleSheet("QCheckBox { color:#22D3EE; font-weight:600; font-size:11px; }")
        p_bar.addWidget(self.chk_roll)

        self.chk_pitch = QCheckBox("俯仰 Pitch")
        self.chk_pitch.setChecked(True)
        self.chk_pitch.setStyleSheet("QCheckBox { color:#F59E0B; font-weight:600; font-size:11px; }")
        p_bar.addWidget(self.chk_pitch)

        p_bar.addStretch(1)

        win_lbl = QLabel("时间窗:")
        win_lbl.setObjectName("MutedHint")
        p_bar.addWidget(win_lbl)

        self.window_combo = QComboBox()
        self.window_combo.setFixedWidth(68)
        for text, sec in (("5 s", 5.0), ("10 s", 10.0), ("20 s", 20.0), ("全部", 0.0)):
            self.window_combo.addItem(text, sec)
        self.window_combo.setCurrentIndex(3)  # 默认全部
        p_bar.addWidget(self.window_combo)

        self.btn_follow = QPushButton("自动跟随")
        self.btn_follow.setObjectName("FollowButton")
        self.btn_follow.setCheckable(True)
        self.btn_follow.setChecked(True)
        self.btn_follow.setFixedHeight(24)
        p_bar.addWidget(self.btn_follow)

        p_v.addLayout(p_bar)

        self.plot_widget = pg.PlotWidget()
        self.plot_widget.showGrid(x=True, y=True, alpha=0.22)
        self.plot_widget.setLabel("left", "姿态角", units="°", color="#CBD5E1")
        self.plot_widget.setLabel("bottom", "会话相对时间", units="s", color="#94A3B8")
        self.plot_widget.setMenuEnabled(False)
        self.plot_widget.addItem(
            pg.InfiniteLine(pos=0.0, angle=0, pen=pg.mkPen("#475569", width=1.0, style=Qt.DotLine))
        )
        self.curve_roll = self.plot_widget.plot(pen=pg.mkPen("#22D3EE", width=2.2), name="Roll")
        self.curve_pitch = self.plot_widget.plot(pen=pg.mkPen("#F59E0B", width=2.0), name="Pitch")
        p_v.addWidget(self.plot_widget, stretch=1)

        self.viz_splitter.addWidget(self.attitude_3d_card)
        self.viz_splitter.addWidget(self.plot_card)
        self.viz_splitter.setStretchFactor(0, 58)
        self.viz_splitter.setStretchFactor(1, 42)
        self.viz_splitter.setSizes([580, 410])

        left_v.addWidget(self.viz_splitter, stretch=1)

        # 右侧：帧统计、异常计数与事件日志（去除开发接口卡片，腾出可视空间）
        right_w = QWidget()
        right_w.setMinimumWidth(285)
        right_w.setMaximumWidth(360)
        right_v = QVBoxLayout(right_w)
        right_v.setContentsMargins(0, 0, 0, 0)
        right_v.setSpacing(8)

        stats_box = QGroupBox("会话统计与异常检测")
        sg = QGridLayout(stats_box)
        sg.setContentsMargins(10, 12, 10, 10)
        sg.setHorizontalSpacing(8)
        sg.setVerticalSpacing(6)

        self.stat_labels: dict[str, QLabel] = {}
        stat_defs = [
            ("valid", "有效帧 / 源总数", 0, 0),
            ("bytes", "串口收发字节", 0, 1),
            ("session", "当前会话 / 重置", 1, 0),
            ("headers", "表头 / 启动日志", 1, 1),
            ("malformed", "坏行丢弃", 2, 0),
            ("time_err", "重复 / 回退时间", 2, 1),
            ("truncated", "末尾截断帧", 3, 0),
            ("anomaly_total", "异常汇总", 3, 1),
        ]
        for key, title, row, col in stat_defs:
            cell = QFrame()
            cell.setStyleSheet(
                "QFrame { background-color:#0F172A; border:1px solid #243247; border-radius:6px; }"
            )
            cv = QVBoxLayout(cell)
            cv.setContentsMargins(8, 5, 8, 5)
            cv.setSpacing(2)
            t_lbl = QLabel(title)
            t_lbl.setObjectName("MetricName")
            v_lbl = QLabel("--")
            v_lbl.setObjectName("MetricValue")
            cv.addWidget(t_lbl)
            cv.addWidget(v_lbl)
            sg.addWidget(cell, row, col)
            self.stat_labels[key] = v_lbl
        right_v.addWidget(stats_box)

        log_box = QGroupBox("连接与异常事件日志")
        lv = QVBoxLayout(log_box)
        lv.setContentsMargins(8, 12, 8, 8)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet(
            "QPlainTextEdit { font-family: 'Consolas', 'Microsoft YaHei UI', monospace; font-size: 11px; }"
        )
        self.log_view.setPlaceholderText("点击“▶ 连接 / 开始”启动 loop:// 虚拟串口回环，日志与异常将在此显示…")
        lv.addWidget(self.log_view)
        right_v.addWidget(log_box, stretch=1)

        splitter.addWidget(left_w)
        splitter.addWidget(right_w)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes([990, 310])

        root.addWidget(splitter, stretch=1)
        self.set_view_mode("split")

    def _make_readout_card(
        self,
        parent_layout: QHBoxLayout,
        *,
        title: str,
        accent: str,
        sub: str,
        initial_text: str = "--.--°",
    ) -> QLabel:
        card = QFrame()
        card.setObjectName("CardFrame")
        v = QVBoxLayout(card)
        v.setContentsMargins(10, 6, 10, 6)
        v.setSpacing(1)

        t_lbl = QLabel(title)
        t_lbl.setObjectName("MetricName")
        val_lbl = QLabel(initial_text)
        val_lbl.setStyleSheet(
            f"font-family:'Consolas','Cascadia Mono',monospace; font-size:21px; font-weight:700; color:{accent};"
        )
        s_lbl = QLabel(sub)
        s_lbl.setObjectName("MutedHint")

        v.addWidget(t_lbl)
        v.addWidget(val_lbl)
        v.addWidget(s_lbl)
        parent_layout.addWidget(card, stretch=1)
        return val_lbl

    def _make_time_card(self, parent_layout: QHBoxLayout) -> tuple[QLabel, QLabel]:
        card = QFrame()
        card.setObjectName("CardFrame")
        v = QVBoxLayout(card)
        v.setContentsMargins(10, 6, 10, 6)
        v.setSpacing(1)

        t_lbl = QLabel("时刻 / 会话来源")
        t_lbl.setObjectName("MetricName")
        val_lbl = QLabel("0.000 s")
        val_lbl.setStyleSheet(
            "font-family:'Consolas','Cascadia Mono',monospace; font-size:20px; font-weight:700; color:#F8FAFC;"
        )
        sub_lbl = QLabel("t_us = --  |  模拟源待连接")
        sub_lbl.setObjectName("MutedHint")

        v.addWidget(t_lbl)
        v.addWidget(val_lbl)
        v.addWidget(sub_lbl)
        parent_layout.addWidget(card, stretch=1)
        return val_lbl, sub_lbl

    def set_view_mode(self, mode: str) -> None:
        """在 'split'（3D + 曲线联动）、'3d'（3D 姿态）、'plot'（双轴曲线）间无中断切换。"""
        if mode not in ("split", "3d", "plot"):
            mode = "split"
        self._view_mode = mode
        show_3d = mode in ("split", "3d")
        show_plot = mode in ("split", "plot")

        self.attitude_3d_card.setVisible(show_3d)
        self.plot_card.setVisible(show_plot)
        self.lbl_camera_hint.setVisible(show_3d)
        self.btn_reset_camera.setVisible(show_3d)

        self.btn_mode_split.setChecked(mode == "split")
        self.btn_mode_3d.setChecked(mode == "3d")
        self.btn_mode_plot.setChecked(mode == "plot")

        if mode == "split":
            self.viz_splitter.setSizes([580, 410])
        if show_3d:
            self.attitude_3d.update()

    def _connect_signals(self) -> None:
        self.btn_connect.clicked.connect(self.connect_and_start)
        self.btn_pause.clicked.connect(self.toggle_pause)
        self.btn_stop.clicked.connect(self.stop_and_disconnect)
        self.btn_replay.clicked.connect(self.reconnect_and_replay)
        self.btn_choose_csv.clicked.connect(self.choose_csv_dialog)
        self.btn_default_csv.clicked.connect(self.restore_default_csv)
        self.btn_export_csv.clicked.connect(self.export_csv_dialog)

        self.btn_mode_split.clicked.connect(lambda: self.set_view_mode("split"))
        self.btn_mode_3d.clicked.connect(lambda: self.set_view_mode("3d"))
        self.btn_mode_plot.clicked.connect(lambda: self.set_view_mode("plot"))
        self.btn_reset_camera.clicked.connect(self.attitude_3d.reset_camera)

        self.speed_combo.currentIndexChanged.connect(self._on_speed_changed)
        self.chk_roll.toggled.connect(self._apply_curve_visibility)
        self.chk_pitch.toggled.connect(self._apply_curve_visibility)
        self.window_combo.currentIndexChanged.connect(self._on_window_changed)
        self.btn_follow.toggled.connect(self._on_follow_toggled)
        self.plot_widget.getViewBox().sigRangeChangedManually.connect(self._on_manual_zoom)

    # --- 控制动作 ---

    def _selected_speed(self) -> float:
        data = self.speed_combo.currentData()
        return float(data) if data is not None else 1.0

    def _on_speed_changed(self) -> None:
        self.source.set_speed(self._selected_speed())

    def connect_and_start(self) -> int | None:
        try:
            sid = self.source.connect_and_start(
                speed=self._selected_speed(),
                emit_boot_log=self.chk_boot_log.isChecked(),
            )
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "虚拟串口启动失败", f"无法启动 {VIRTUAL_SERIAL_URL} 会话：\n{exc}")
            return None
        self._last_rendered_count = -1
        self._last_rendered_session = -1
        if not self._poll_timer.isActive():
            self._poll_timer.start()
        self.sessionStarted.emit(sid, self.source.get_stats().source_label)
        self.refresh_from_source(force_plot=True)
        return sid

    def toggle_pause(self) -> None:
        self.source.toggle_pause()
        self.refresh_from_source(force_plot=False)

    def stop_and_disconnect(self) -> None:
        self.source.disconnect(reason="用户手动停止")
        self.refresh_from_source(force_plot=True)

    def reconnect_and_replay(self) -> int | None:
        return self.connect_and_start()

    def release_active_session(self, reason: str = "切换页面自动释放连接") -> None:
        """离开虚拟串口页面时停止后台收发并释放 loop:// 串口资源，不销毁已收到的样本。"""
        if self.source.state in ("STREAMING", "PAUSED") or self.source.is_port_open or self.source.is_worker_alive:
            self.source.disconnect(reason=reason)
        self._poll_timer.stop()
        self.refresh_from_source(force_plot=False)

    def on_page_activated(self) -> None:
        if not self._poll_timer.isActive():
            self._poll_timer.start()
        self.refresh_from_source(force_plot=True)

    def shutdown(self) -> None:
        """主窗口关闭时调用，彻底停止定时器、后台线程与 loop:// 端口。"""
        self._poll_timer.stop()
        self.source.disconnect(reason="主窗口关闭")

    def choose_csv_dialog(self) -> None:
        default_dir = str(DEFAULT_SYNTHETIC_CSV.parent if DEFAULT_SYNTHETIC_CSV.exists() else Path.cwd())
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择姿态 CSV 测试文件 (t_us,roll_deg,pitch_deg)",
            default_dir,
            "CSV 文件 (*.csv);;所有文件 (*.*)",
        )
        if not file_path:
            return
        self.load_csv_file(file_path, show_error_dialog=True)

    def load_csv_file(self, path: Path | str, *, show_error_dialog: bool = False) -> bool:
        try:
            self.source.load_csv(path)
        except (OSError, ValueError) as exc:
            if show_error_dialog:
                QMessageBox.warning(
                    self,
                    "CSV 格式无效",
                    f"无法加载所选 CSV（需符合 t_us,roll_deg,pitch_deg 且时间戳单调递增）：\n{exc}",
                )
            return False
        self._last_rendered_count = -1
        self._last_rendered_session = -1
        self.refresh_from_source(force_plot=True)
        return True

    def restore_default_csv(self) -> bool:
        return self.load_csv_file(DEFAULT_SYNTHETIC_CSV, show_error_dialog=True)

    def export_csv_dialog(self) -> None:
        if self.source.get_stats().valid_frames <= 0:
            QMessageBox.information(self, "暂无数据", "当前会话尚未收到有效姿态样本，无法导出。")
            return
        default_dir = Path(__file__).resolve().parent.parent / "exports"
        default_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        sid = self.source.get_stats().session_id
        default_file = default_dir / f"virtual_serial_s{sid}_{stamp}.csv"

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "导出虚拟串口有效姿态数据 (CSV)",
            str(default_file),
            "CSV 文件 (*.csv)",
        )
        if not file_path:
            return
        try:
            rows = self.source.export_valid_csv(file_path, overwrite=True)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "导出失败", f"无法导出 CSV 文件：\n{exc}")
            return
        QMessageBox.information(
            self,
            "导出成功",
            f"已导出 {rows:,} 条有效双轴姿态样本（保留原始 t_us 时序，可由 attitude_csv.py 读回）：\n{file_path}",
        )

    # --- 曲线交互 ---

    def _apply_curve_visibility(self) -> None:
        self.curve_roll.setVisible(self.chk_roll.isChecked())
        self.curve_pitch.setVisible(self.chk_pitch.isChecked())

    def _on_window_changed(self) -> None:
        data = self.window_combo.currentData()
        self._window_s = float(data) if data is not None else 0.0
        self.refresh_from_source(force_plot=True)

    def _on_follow_toggled(self, checked: bool) -> None:
        self._auto_follow = checked
        if checked:
            self.refresh_from_source(force_plot=True)

    def _on_manual_zoom(self) -> None:
        if self._updating_range:
            return
        if self.btn_follow.isChecked():
            self.btn_follow.blockSignals(True)
            self.btn_follow.setChecked(False)
            self.btn_follow.blockSignals(False)
            self._auto_follow = False

    # --- UI 刷新（严格在主线程执行） ---

    def _apply_state_ui(self, stats: AttitudeStreamStats) -> None:
        text, style = STATE_BADGE_INFO.get(stats.state, STATE_BADGE_INFO["DISCONNECTED"])
        self.lbl_conn_badge.setText(text)
        self.lbl_conn_badge.setStyleSheet(
            f"QLabel#StatusBadge {{ {style} padding: 4px 12px; border-radius: 11px; font-weight: 700; font-size: 12px; }}"
        )

        is_streaming = stats.state == "STREAMING"
        is_paused = stats.state == "PAUSED"
        is_active = is_streaming or is_paused

        self.btn_connect.setEnabled(not is_active)
        self.btn_pause.setEnabled(is_active)
        self.btn_stop.setEnabled(is_active)
        self.btn_export_csv.setEnabled(stats.valid_frames > 0)

        if is_paused:
            self.btn_pause.setText("▶ 继续")
            self.btn_pause.setObjectName("PrimaryButton")
        else:
            self.btn_pause.setText("⏸ 暂停")
            self.btn_pause.setObjectName("PauseButton" if is_streaming else "")
        self.btn_pause.style().unpolish(self.btn_pause)
        self.btn_pause.style().polish(self.btn_pause)

        src_name = self.source.csv_path.name
        src_rows = self.source.source_sample_count
        self.lbl_source_info.setText(f"数据源：{src_name}（{src_rows:,} 帧，格式 t_us,roll_deg,pitch_deg）")

    def refresh_from_source(self, force_plot: bool = False) -> None:
        # 1. 排空新样本并通过 Qt 信号发出（供 V0.4 3D 视图等主线程消费者使用）
        new_samples = self.source.drain_pending_samples()
        for sample in new_samples:
            self.attitudeSampleReceived.emit(sample)

        stats = self.source.get_stats()
        self._apply_state_ui(stats)

        # 2. 更新实时读数卡片与 V0.4 3D 姿态视图（同源同帧、主线程自然合帧不堆积）
        latest = self.source.latest_attitude()
        self.attitude_3d.set_attitude_sample(
            latest,
            stream_state=stats.state,
            source_label=stats.source_label,
        )
        if latest is not None:
            self.lbl_roll_val.setText(f"{latest.roll_deg:+7.2f}°")
            self.lbl_pitch_val.setText(f"{latest.pitch_deg:+7.2f}°")
            self.lbl_time_val.setText(f"{latest.rel_t_s:6.3f} s")
            self.lbl_time_sub.setText(
                f"t_us={latest.t_us:,} · 会话 #{latest.session_id}"
            )
        else:
            self.lbl_roll_val.setText("--.--°")
            self.lbl_pitch_val.setText("--.--°")
            self.lbl_time_val.setText("0.000 s")
            self.lbl_time_sub.setText(f"t_us = --  |  {self.source.csv_path.name}")

        # 3. 更新统计与异常卡片
        self.stat_labels["valid"].setText(f"{stats.valid_frames:,} / {stats.total_source_frames:,}")
        self.stat_labels["bytes"].setText(f"{stats.bytes_sent:,} / {stats.bytes_received:,} B")
        self.stat_labels["session"].setText(f"#{stats.session_id} / {stats.session_resets} 次")
        self.stat_labels["headers"].setText(f"{stats.header_count} / {stats.log_lines}")
        self.stat_labels["malformed"].setText(str(stats.malformed_lines))
        self.stat_labels["time_err"].setText(f"{stats.duplicate_timestamps} / {stats.rollback_timestamps}")
        self.stat_labels["truncated"].setText(str(stats.truncated_frames))

        anomalies = stats.anomaly_count
        if anomalies > 0 or stats.hit_sample_limit or stats.last_error:
            self.stat_labels["anomaly_total"].setText(f"⚠ {anomalies} 项异常")
            self.stat_labels["anomaly_total"].setStyleSheet(
                "font-family:'Consolas',monospace; font-size:13px; font-weight:700; color:#FCA5A5;"
            )
        else:
            self.stat_labels["anomaly_total"].setText("0 项异常")
            self.stat_labels["anomaly_total"].setStyleSheet(
                "font-family:'Consolas',monospace; font-size:13px; font-weight:700; color:#34D399;"
            )

        # 4. 更新日志框（仅在内容变化时刷新，避免滚动条抖动）
        log_entries = self.source.get_event_log(limit=80)
        if log_entries != self._last_log_snapshot:
            self._last_log_snapshot = log_entries
            lines = []
            for kind, msg in log_entries:
                prefix = {
                    "info": "[信息]",
                    "log": "[日志]",
                    "session": "[会话]",
                    "anomaly": "[异常]",
                }.get(kind, "[事件]")
                lines.append(f"{prefix} {msg}")
            self.log_view.setPlainText("\n".join(lines))
            sb = self.log_view.verticalScrollBar()
            sb.setValue(sb.maximum())

        # 5. 更新双轴时间曲线
        need_plot = (
            force_plot
            or stats.valid_frames != self._last_rendered_count
            or stats.session_id != self._last_rendered_session
        )
        if need_plot:
            self._last_rendered_count = stats.valid_frames
            self._last_rendered_session = stats.session_id
            win = (self._window_s + 1.0) if (self._window_s > 0.0 and self._auto_follow) else None
            arr = self.source.history_arrays(window_s=win)
            t_s = arr["t_s"]
            roll = arr["roll_deg"]
            pitch = arr["pitch_deg"]
            self.curve_roll.setData(t_s, roll)
            self.curve_pitch.setData(t_s, pitch)

            if self._auto_follow and len(t_s) > 0:
                self._updating_range = True
                try:
                    t_end = float(t_s[-1])
                    if self._window_s > 0.0:
                        t_start = max(0.0, t_end - self._window_s)
                        self.plot_widget.setXRange(t_start, max(t_start + self._window_s, t_end), padding=0.02)
                    else:
                        self.plot_widget.setXRange(0.0, max(1.0, t_end), padding=0.02)
                    self.plot_widget.enableAutoRange(axis="y", enable=True)
                finally:
                    self._updating_range = False
