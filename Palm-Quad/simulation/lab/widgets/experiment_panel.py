"""
实验录制管理、多组对比选择面板与独立回放控制条。

- ExperimentPanel：嵌入右侧 ControlPanel 的“记录与对比”标签页，
  提供开始/结束录制、实验记录列表（含颜色标识与多选对比勾选）、
  本地保存/加载 JSON、回放、删除与参数详情预览。
- ReplayControlBar：仅在回放模式显示的紧凑控制条，支持播放/暂停、
  单帧步进、时间轴拖动定位、变速倍率与一键退出回放返回实时仿真。
"""

from __future__ import annotations

import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSlider,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from experiment_record import DEFAULT_MAX_RECORD_SAMPLES, ExperimentRecord


REPLAY_SPEED_OPTIONS: tuple[float, ...] = (0.25, 0.5, 1.0, 2.0, 4.0)


def _make_color_icon(hex_color: str, size: int = 12) -> QIcon:
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setBrush(QColor(hex_color))
    painter.setPen(Qt.NoPen)
    painter.drawRoundedRect(1, 1, size - 2, size - 2, 3, 3)
    painter.end()
    return QIcon(pix)


class ExperimentPanel(QWidget):
    """右侧“记录与对比”管理页。"""

    recordToggleRequested = Signal()
    replayRequested = Signal(str)  # record_id
    compareViewToggled = Signal(bool)
    compareSelectionChanged = Signal(list)  # list[str] record_ids
    saveRecordRequested = Signal(str)  # record_id
    loadRecordRequested = Signal()
    deleteRecordRequested = Signal(str)  # record_id

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._records: dict[str, ExperimentRecord] = {}
        self._colors: dict[str, str] = {}
        self._syncing_list: bool = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(8)

        # --- 1. 录制状态与快捷入口 ---
        rec_card = QFrame()
        rec_card.setObjectName("CardFrame")
        r_lay = QVBoxLayout(rec_card)
        r_lay.setContentsMargins(8, 8, 8, 8)
        r_lay.setSpacing(6)

        rec_row = QHBoxLayout()
        rec_row.setSpacing(6)
        self.btn_record = QPushButton("● 开始录制实验")
        self.btn_record.setObjectName("RecordButton")
        self.btn_record.setToolTip("录制当前仿真真实时序、参数与控制量；重置或换预设时会自动封存")
        self.btn_record.clicked.connect(self.recordToggleRequested.emit)
        rec_row.addWidget(self.btn_record, stretch=1)

        self.btn_load_top = QPushButton("📂 加载")
        self.btn_load_top.setToolTip("从本地加载已保存的实验记录 (.json)")
        self.btn_load_top.clicked.connect(self.loadRecordRequested.emit)
        rec_row.addWidget(self.btn_load_top)
        r_lay.addLayout(rec_row)

        self.lbl_rec_status = QLabel(
            f"待录制 · 单次上限 {DEFAULT_MAX_RECORD_SAMPLES:,} 点（超 12,000 点缓存仍完整保留）"
        )
        self.lbl_rec_status.setObjectName("MutedHint")
        self.lbl_rec_status.setWordWrap(True)
        r_lay.addWidget(self.lbl_rec_status)
        layout.addWidget(rec_card)

        # --- 2. 实验记录列表（勾选复选框用于多组对比，选中高亮用于回放/保存/删除） ---
        list_hdr = QHBoxLayout()
        list_title = QLabel("已录制 / 已加载实验（勾选对比，双击回放）")
        list_title.setStyleSheet("color:#93C5FD; font-weight:600; font-size:11px;")
        list_hdr.addWidget(list_title)
        list_hdr.addStretch(1)
        self.lbl_checked_count = QLabel("已选 0 组")
        self.lbl_checked_count.setObjectName("MutedHint")
        list_hdr.addWidget(self.lbl_checked_count)
        layout.addLayout(list_hdr)

        self.record_list = QListWidget()
        self.record_list.setMinimumHeight(140)
        self.record_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.record_list.setTextElideMode(Qt.ElideRight)
        self.record_list.itemChanged.connect(self._on_item_changed)
        self.record_list.currentItemChanged.connect(self._on_current_item_changed)
        self.record_list.itemDoubleClicked.connect(self._on_item_double_clicked)
        layout.addWidget(self.record_list, stretch=2)

        # --- 3. 操作按钮网格 ---
        actions = QGridLayout()
        actions.setHorizontalSpacing(6)
        actions.setVerticalSpacing(6)

        self.btn_replay = QPushButton("▶ 回放选中")
        self.btn_replay.setObjectName("PrimaryButton")
        self.btn_replay.setToolTip("按真实记录时间戳独立回放选中实验，不污染实时仿真")
        self.btn_replay.clicked.connect(self._emit_replay_selected)
        actions.addWidget(self.btn_replay, 0, 0)

        self.btn_compare = QPushButton("📊 叠加对比")
        self.btn_compare.setObjectName("FollowButton")
        self.btn_compare.setCheckable(True)
        self.btn_compare.setToolTip("切换左侧曲线区为多组实验同轴叠加对比视图（起点对齐）")
        self.btn_compare.toggled.connect(self.compareViewToggled.emit)
        actions.addWidget(self.btn_compare, 0, 1)

        self.btn_clear_checks = QPushButton("取消勾选")
        self.btn_clear_checks.setToolTip("取消全部已勾选的对比实验")
        self.btn_clear_checks.clicked.connect(self.clear_checked_records)
        actions.addWidget(self.btn_clear_checks, 0, 2)

        self.btn_save = QPushButton("💾 保存记录")
        self.btn_save.setToolTip("将选中实验保存为本地 JSON 文件，便于后续重新加载与对比")
        self.btn_save.clicked.connect(self._emit_save_selected)
        actions.addWidget(self.btn_save, 1, 0)

        self.btn_load = QPushButton("📂 加载记录")
        self.btn_load.setToolTip("加载本地 JSON 实验记录并校验文件完整性")
        self.btn_load.clicked.connect(self.loadRecordRequested.emit)
        actions.addWidget(self.btn_load, 1, 1)

        self.btn_delete = QPushButton("🗑 删除选中")
        self.btn_delete.setToolTip("从当前实验库移除选中记录（不删除磁盘文件）")
        self.btn_delete.clicked.connect(self._emit_delete_selected)
        actions.addWidget(self.btn_delete, 1, 2)

        layout.addLayout(actions)

        # --- 4. 选中实验详情区 ---
        self.detail_box = QTextBrowser()
        self.detail_box.setMinimumHeight(88)
        self.detail_box.setMaximumHeight(138)
        self.detail_box.setOpenExternalLinks(False)
        self.detail_box.setHtml(
            "<span style='color:#94A3B8; font-size:11px;'>点击“开始录制”或加载本地实验后，可在此查看参数详情、进行真实时间戳回放及多组叠加对比。</span>"
        )
        layout.addWidget(self.detail_box, stretch=1)

        self._update_button_states()

    # --- 外部同步 API ---

    def set_recording_state(
        self,
        recording: bool,
        *,
        sample_count: int = 0,
        duration_s: float = 0.0,
        max_samples: int = DEFAULT_MAX_RECORD_SAMPLES,
        ring_capacity: int = 12_000,
    ) -> None:
        if recording:
            self.btn_record.setText("■ 结束录制")
            self.btn_record.setObjectName("RecordActiveButton")
            if sample_count > ring_capacity:
                self.lbl_rec_status.setText(
                    f"● 录制中：{sample_count:,} / {max_samples:,} 点 · {duration_s:.2f} s（已超环形缓存，完整保留至上限）"
                )
                self.lbl_rec_status.setStyleSheet("color: #FBBF24; font-size: 11px; font-weight: 600;")
            else:
                self.lbl_rec_status.setText(
                    f"● 录制中：{sample_count:,} / {max_samples:,} 点 · {duration_s:.2f} s"
                )
                self.lbl_rec_status.setStyleSheet("color: #FCA5A5; font-size: 11px; font-weight: 600;")
        else:
            self.btn_record.setText("● 开始录制实验")
            self.btn_record.setObjectName("RecordButton")
            self.lbl_rec_status.setText(
                f"待录制 · 单次上限 {max_samples:,} 点（超 {ring_capacity:,} 点缓存仍完整保留）"
            )
            self.lbl_rec_status.setStyleSheet("color: #94A3B8; font-size: 11px;")

        self.btn_record.style().unpolish(self.btn_record)
        self.btn_record.style().polish(self.btn_record)

    def set_compare_mode_checked(self, active: bool) -> None:
        self.btn_compare.blockSignals(True)
        self.btn_compare.setChecked(active)
        self.btn_compare.blockSignals(False)

    def add_record(self, record: ExperimentRecord, color_hex: str, auto_check: bool = True) -> None:
        self._records[record.record_id] = record
        self._colors[record.record_id] = color_hex

        self._syncing_list = True
        try:
            item = QListWidgetItem(
                f"{record.name}  ({record.duration_s:.2f}s · {record.sample_count}点)\n"
                f"  {record.param_summary_text()}"
            )
            item.setData(Qt.UserRole, record.record_id)
            item.setIcon(_make_color_icon(color_hex))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if auto_check else Qt.Unchecked)
            item.setToolTip(
                f"{record.name}\n预设：{record.preset_tag}\n参数：{record.param_summary_text()}\n"
                f"时长：{record.duration_s:.3f} s（{record.sample_count} 点）"
            )
            self.record_list.addItem(item)
            self.record_list.setCurrentItem(item)
        finally:
            self._syncing_list = False

        self._refresh_detail(record.record_id)
        self._update_button_states()
        self.compareSelectionChanged.emit(self.checked_record_ids())

    def remove_record(self, record_id: str) -> None:
        self._records.pop(record_id, None)
        self._colors.pop(record_id, None)
        self._syncing_list = True
        try:
            for i in range(self.record_list.count()):
                it = self.record_list.item(i)
                if it.data(Qt.UserRole) == record_id:
                    self.record_list.takeItem(i)
                    break
        finally:
            self._syncing_list = False

        cur = self.selected_record_id()
        self._refresh_detail(cur)
        self._update_button_states()
        self.compareSelectionChanged.emit(self.checked_record_ids())

    def selected_record_id(self) -> str | None:
        item = self.record_list.currentItem()
        if item is None:
            return None
        return str(item.data(Qt.UserRole))

    def checked_record_ids(self) -> list[str]:
        ids: list[str] = []
        for i in range(self.record_list.count()):
            it = self.record_list.item(i)
            if it.checkState() == Qt.Checked:
                ids.append(str(it.data(Qt.UserRole)))
        return ids

    def set_record_checked(self, record_id: str, checked: bool) -> None:
        self._syncing_list = True
        try:
            for i in range(self.record_list.count()):
                it = self.record_list.item(i)
                if it.data(Qt.UserRole) == record_id:
                    it.setCheckState(Qt.Checked if checked else Qt.Unchecked)
                    break
        finally:
            self._syncing_list = False
        self._update_button_states()
        self.compareSelectionChanged.emit(self.checked_record_ids())

    def clear_checked_records(self) -> None:
        self._syncing_list = True
        try:
            for i in range(self.record_list.count()):
                self.record_list.item(i).setCheckState(Qt.Unchecked)
        finally:
            self._syncing_list = False
        self._update_button_states()
        self.compareSelectionChanged.emit([])

    # --- 内部槽函数 ---

    def _on_item_changed(self, _item: QListWidgetItem) -> None:
        if self._syncing_list:
            return
        self._update_button_states()
        self.compareSelectionChanged.emit(self.checked_record_ids())

    def _on_current_item_changed(
        self, current: QListWidgetItem | None, _prev: QListWidgetItem | None
    ) -> None:
        rid = str(current.data(Qt.UserRole)) if current is not None else None
        self._refresh_detail(rid)
        self._update_button_states()

    def _on_item_double_clicked(self, item: QListWidgetItem) -> None:
        rid = str(item.data(Qt.UserRole))
        if rid in self._records:
            self.replayRequested.emit(rid)

    def _emit_replay_selected(self) -> None:
        rid = self.selected_record_id()
        if rid:
            self.replayRequested.emit(rid)

    def _emit_save_selected(self) -> None:
        rid = self.selected_record_id()
        if rid:
            self.saveRecordRequested.emit(rid)

    def _emit_delete_selected(self) -> None:
        rid = self.selected_record_id()
        if rid:
            self.deleteRecordRequested.emit(rid)

    def _update_button_states(self) -> None:
        has_sel = self.selected_record_id() is not None
        checked_n = len(self.checked_record_ids())
        self.lbl_checked_count.setText(f"已选 {checked_n} 组")
        self.btn_replay.setEnabled(has_sel)
        self.btn_save.setEnabled(has_sel)
        self.btn_delete.setEnabled(has_sel)
        self.btn_clear_checks.setEnabled(checked_n > 0)

    def _refresh_detail(self, record_id: str | None) -> None:
        if not record_id or record_id not in self._records:
            self.detail_box.setHtml(
                "<span style='color:#94A3B8; font-size:11px;'>点击“开始录制”或加载本地实验后，可在此查看参数详情、进行真实时间戳回放及多组叠加对比。</span>"
            )
            return

        rec = self._records[record_id]
        col = self._colors.get(record_id, "#22D3EE")
        limit_note = (
            f"<div style='color:#FBBF24; margin-top:3px;'>⚠ 已达单次录制上限 ({rec.sample_limit:,} 点) 自动封存</div>"
            if rec.hit_sample_limit
            else ""
        )
        events_html = ""
        if rec.param_events:
            ev_items = "；".join(
                f"t={ev.rel_t_s:.2f}s {html.escape(ev.summary)}" for ev in rec.param_events[:4]
            )
            if len(rec.param_events) > 4:
                ev_items += f" 等共 {len(rec.param_events)} 次"
            events_html = (
                f"<div style='color:#93C5FD; margin-top:3px;'><b>中途变更：</b>{ev_items}</div>"
            )

        self.detail_box.setHtml(
            f"<div style='font-size:11px; line-height:1.45;'>"
            f"<div style='color:{col}; font-weight:700;'>{html.escape(rec.name)}</div>"
            f"<div style='color:#CBD5E1;'><b>参数：</b>{html.escape(rec.param_summary_text())}</div>"
            f"<div style='color:#94A3B8;'>时长 {rec.duration_s:.3f} s · {rec.sample_count:,} 点 · 预设：{html.escape(rec.preset_tag)}</div>"
            f"{events_html}{limit_note}"
            f"</div>"
        )


class ReplayControlBar(QFrame):
    """独立实验回放传输条（仅在回放模式显示）。"""

    playPauseToggled = Signal()
    stepFrameRequested = Signal(int)
    seekTimeRequested = Signal(float)
    speedChanged = Signal(float)
    exitReplayRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ReplayBar")
        self.setFixedHeight(44)
        self._duration_s: float = 0.0
        self._syncing_slider: bool = False

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 4, 14, 4)
        lay.setSpacing(8)

        badge = QLabel("回放模式")
        badge.setStyleSheet(
            "background-color:#4C1D95; color:#EDE9FE; border:1px solid #8B5CF6; "
            "border-radius:9px; padding:2px 8px; font-weight:700; font-size:11px;"
        )
        lay.addWidget(badge)

        self.lbl_name = QLabel("--")
        self.lbl_name.setStyleSheet("color:#E2E8F0; font-weight:600; font-size:12px;")
        self.lbl_name.setMaximumWidth(210)
        lay.addWidget(self.lbl_name)

        self.btn_play_pause = QPushButton("▶ 播放")
        self.btn_play_pause.setObjectName("PrimaryButton")
        self.btn_play_pause.setFixedWidth(78)
        self.btn_play_pause.clicked.connect(self.playPauseToggled.emit)
        lay.addWidget(self.btn_play_pause)

        self.btn_prev = QPushButton("⏮")
        self.btn_prev.setFixedWidth(30)
        self.btn_prev.setToolTip("后退一帧")
        self.btn_prev.clicked.connect(lambda: self.stepFrameRequested.emit(-1))
        lay.addWidget(self.btn_prev)

        self.btn_next = QPushButton("⏭")
        self.btn_next.setFixedWidth(30)
        self.btn_next.setToolTip("前进一帧")
        self.btn_next.clicked.connect(lambda: self.stepFrameRequested.emit(1))
        lay.addWidget(self.btn_next)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 10_000)
        self.slider.setToolTip("拖动时间轴定位至任意真实采样时刻")
        self.slider.valueChanged.connect(self._on_slider_changed)
        lay.addWidget(self.slider, stretch=1)

        self.lbl_time = QLabel("0.00 / 0.00 s")
        self.lbl_time.setStyleSheet(
            "font-family: Consolas; color:#C4B5FD; font-weight:700; font-size:12px;"
        )
        self.lbl_time.setMinimumWidth(104)
        lay.addWidget(self.lbl_time)

        self.speed_combo = QComboBox()
        self.speed_combo.setFixedWidth(66)
        for spd in REPLAY_SPEED_OPTIONS:
            self.speed_combo.addItem(f"{spd:g}×", spd)
        self.speed_combo.setCurrentIndex(2)  # 1×
        self.speed_combo.currentIndexChanged.connect(self._on_speed_changed)
        lay.addWidget(self.speed_combo)

        self.btn_exit = QPushButton("✕ 结束回放 / 返回实时")
        self.btn_exit.setObjectName("ExitReplayButton")
        self.btn_exit.clicked.connect(self.exitReplayRequested.emit)
        lay.addWidget(self.btn_exit)

    def bind_record(self, name: str, duration_s: float, speed: float = 1.0) -> None:
        self._duration_s = max(0.0, float(duration_s))
        self.lbl_name.setText(name)
        self.lbl_name.setToolTip(name)
        self.speed_combo.blockSignals(True)
        for idx in range(self.speed_combo.count()):
            if abs(float(self.speed_combo.itemData(idx)) - speed) < 1e-6:
                self.speed_combo.setCurrentIndex(idx)
                break
        self.speed_combo.blockSignals(False)
        self.update_cursor(0.0, playing=False)

    def update_cursor(self, cursor_t_s: float, playing: bool) -> None:
        self.btn_play_pause.setText("⏸ 暂停" if playing else "▶ 播放")
        self.lbl_time.setText(f"{cursor_t_s:5.2f} / {self._duration_s:5.2f} s")

        self._syncing_slider = True
        try:
            if self._duration_s <= 1e-9:
                self.slider.setValue(0)
            else:
                pos = int(round(max(0.0, min(1.0, cursor_t_s / self._duration_s)) * 10_000))
                self.slider.setValue(pos)
        finally:
            self._syncing_slider = False

    def _on_slider_changed(self, raw: int) -> None:
        if self._syncing_slider:
            return
        t_s = (raw / 10_000.0) * self._duration_s
        self.seekTimeRequested.emit(t_s)

    def _on_speed_changed(self) -> None:
        spd = float(self.speed_combo.currentData())
        self.speedChanged.emit(spd)
