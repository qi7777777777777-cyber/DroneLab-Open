"""
Palm Quad Lab 主窗口。

布局设计：
- 顶栏：软件标题、当前实验预设标签、仿真运行状态徽章（绿/青/橙/红）、仿真时钟与控制周期提示
- 主体左右分栏（QSplitter 可调宽）：
  - 左侧上下分栏（QSplitter 可调高）：物理仿真画布 + PyQtGraph 双通道实时曲线
  - 右侧面板：常驻实时性能指标 + 控制器与扰动 / 教学实验(8) / 环境与模型
- 底栏：运行/暂停、单步、重置、仿真速度（0.25×/0.5×/1×/2×/4×）、一键导出 CSV
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from pathlib import Path
import time

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QCloseEvent, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from experiment_record import (
    COMPARE_PALETTE,
    DEFAULT_MAX_RECORD_SAMPLES,
    ExperimentRecord,
    ExperimentRecorder,
    PlaybackDataSource,
    RecordFormatError,
)
from presets import TeachingPreset, build_teaching_presets
from simulation_engine import (
    CONTROLLER_LABELS,
    LabParameters,
    LiveMetricsSnapshot,
    SimulationEngine,
)
from widgets.closed_loop_page import ClosedLoopPage
from widgets.comparison_plot import ComparisonPlotWidget
from widgets.control_panel import ControlPanel
from widgets.experiment_panel import ReplayControlBar
from widgets.parts_atlas_page import PartsAtlasPage
from widgets.physics_canvas import PhysicsCanvas
from widgets.realtime_plot import RealtimePlotWidget
from widgets.sensor_filter_page import SensorFilterPage
from widgets.virtual_serial_page import VirtualSerialPage
from widgets.visual_imu_page import VisualImuPage


STATUS_STYLES: dict[str, str] = {
    "STABLE": "background-color:#064E3B; color:#34D399; border:1px solid #10B981;",
    "REGULATING": "background-color:#0C4A6E; color:#38BDF8; border:1px solid #0EA5E9;",
    "OPEN_LOOP": "background-color:#1E293B; color:#CBD5E1; border:1px solid #64748B;",
    "SATURATED": "background-color:#7F1D1D; color:#FCA5A5; border:1px solid #EF4444;",
    "UNSTABLE": "background-color:#7F1D1D; color:#FCA5A5; border:1px solid #EF4444;",
    "PAUSED": "background-color:#451A03; color:#FBBF24; border:1px solid #D97706;",
    "DRAGGING": "background-color:#164E63; color:#67E8F9; border:1px solid #22D3EE;",
    "REPLAY": "background-color:#3B1F70; color:#DDD6FE; border:1px solid #8B5CF6;",
}

SPEED_OPTIONS = (0.25, 0.5, 1.0, 2.0, 4.0)


class MainWindow(QMainWindow):
    """Palm Quad Lab 交互式单轴控制系统仿真实验室主窗口。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Palm Quad Lab — 交互式单轴控制系统仿真实验室")
        self.resize(1440, 860)
        self.setMinimumSize(1080, 660)

        self.presets: list[TeachingPreset] = build_teaching_presets()
        self._active_preset: TeachingPreset | None = None
        self.engine = SimulationEngine(LabParameters())

        # V0.2 实验录制、实验库与独立回放状态
        self.recorder = ExperimentRecorder(max_samples=DEFAULT_MAX_RECORD_SAMPLES)
        self.engine.add_sample_listener(self._on_engine_sample)
        self._records: dict[str, ExperimentRecord] = {}
        self._record_colors: dict[str, str] = {}
        self._record_seq: int = 0
        self._playback: PlaybackDataSource | None = None
        self._compare_mode: bool = False

        self._last_wall_s: float = time.perf_counter()
        self._frame_counter: int = 0
        self._plot_window_s: float = 10.0

        self._build_ui()
        self._connect_signals()
        self._setup_shortcuts()

        # 初始化同步（默认处于暂停准备态，初始角度 15° -> 0° PID，用户可立即点击运行或拖杆）
        self.control_panel.sync_from_params(self.engine.params)
        self.plot_widget.set_torque_limit_mnm(self.engine.params.torque_limit_nm * 1e3)
        self._refresh_all_views(force_metrics=True)

        # 60 Hz UI 主循环（物理步长 1 ms / 控制周期 10 ms 均与刷新率解耦）
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_vbox = QVBoxLayout(central)
        main_vbox.setContentsMargins(0, 0, 0, 0)
        main_vbox.setSpacing(0)

        # --- 1. 顶部状态栏 ---
        header = QFrame()
        header.setObjectName("TopHeaderBar")
        header.setFixedHeight(48)
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(10, 4, 10, 4)
        h_lay.setSpacing(6)

        title_lbl = QLabel("Palm Quad Lab")
        title_lbl.setObjectName("AppTitle")
        h_lay.addWidget(title_lbl)

        sub_lbl = QLabel("仿真与姿态实验室")
        sub_lbl.setObjectName("AppSubtitle")
        h_lay.addWidget(sub_lbl)

        # V0.3 顶栏模式切换：单轴控制仿真 / 虚拟串口（独立页面，避免横向挤压）
        self._workspace_group = QButtonGroup(self)
        self._workspace_group.setExclusive(True)

        self.btn_view_sim = QPushButton("单轴控制仿真")
        self.btn_view_sim.setObjectName("ModeButton")
        self.btn_view_sim.setCheckable(True)
        self.btn_view_sim.setChecked(True)
        self.btn_view_sim.setToolTip("切换到单轴 PID 控制仿真、实验录制、回放与多组对比视图")
        self._workspace_group.addButton(self.btn_view_sim)
        h_lay.addWidget(self.btn_view_sim)

        self.btn_view_vserial = QPushButton("虚拟串口 · 3D 姿态")
        self.btn_view_vserial.setObjectName("ModeButton")
        self.btn_view_vserial.setCheckable(True)
        self.btn_view_vserial.setToolTip("切换到纯软件虚拟串口 (pyserial loop://)、三维姿态与双轴曲线视图")
        self._workspace_group.addButton(self.btn_view_vserial)
        h_lay.addWidget(self.btn_view_vserial)

        self.btn_view_filter = QPushButton("传感器与滤波")
        self.btn_view_filter.setObjectName("ModeButton")
        self.btn_view_filter.setCheckable(True)
        self.btn_view_filter.setToolTip("切换到纯软件单轴倾角传感器噪声、陀螺漂移与滤波算法教学实验")
        self._workspace_group.addButton(self.btn_view_filter)
        h_lay.addWidget(self.btn_view_filter)

        self.btn_view_closed_loop = QPushButton("闭环实验")
        self.btn_view_closed_loop.setObjectName("ModeButton")
        self.btn_view_closed_loop.setCheckable(True)
        self.btn_view_closed_loop.setToolTip("切换到 V0.7 传感滤波延迟/漂移/故障对单轴闭环控制影响的纯软件对比实验")
        self._workspace_group.addButton(self.btn_view_closed_loop)
        h_lay.addWidget(self.btn_view_closed_loop)

        self.btn_view_visual_imu = QPushButton("传感器 3D")
        self.btn_view_visual_imu.setObjectName("ModeButton")
        self.btn_view_visual_imu.setCheckable(True)
        self.btn_view_visual_imu.setToolTip("切换到 V0.8 可视化传感器 3D 实验室（纯软件离线教学）")
        self._workspace_group.addButton(self.btn_view_visual_imu)
        h_lay.addWidget(self.btn_view_visual_imu)

        self.btn_view_parts_atlas = QPushButton("部件图鉴")
        self.btn_view_parts_atlas.setObjectName("ModeButton")
        self.btn_view_parts_atlas.setCheckable(True)
        self.btn_view_parts_atlas.setToolTip("切换到 V1.0 掌心四轴三维交互式部件实验室与二维图鉴（纯离线科普示意）")
        self._workspace_group.addButton(self.btn_view_parts_atlas)
        h_lay.addWidget(self.btn_view_parts_atlas)

        self.btn_flight = QPushButton("三维飞行 ↗")
        self.btn_flight.setObjectName("ModeButton")
        self.btn_flight.setToolTip("在默认浏览器打开离线模拟器，支持机载视角、航迹和回放")
        self.btn_flight.clicked.connect(self._open_flight)
        h_lay.addWidget(self.btn_flight)

        self.lbl_preset_tag = QLabel("自定义实验")
        self.lbl_preset_tag.setStyleSheet(
            "background-color:#1E293B; color:#93C5FD; border:1px solid #334155; border-radius:10px; padding:3px 10px; font-size:11px; font-weight:600;"
        )
        h_lay.addWidget(self.lbl_preset_tag)

        h_lay.addStretch(1)

        self.lbl_rec_badge = QLabel("● REC 0点")
        self.lbl_rec_badge.setStyleSheet(
            "background-color:#7F1D1D; color:#FECDD3; border:1px solid #FB7185; "
            "border-radius:10px; padding:3px 10px; font-size:11px; font-weight:700;"
        )
        self.lbl_rec_badge.setVisible(False)
        h_lay.addWidget(self.lbl_rec_badge)

        self.lbl_status_badge = QLabel("已暂停")
        self.lbl_status_badge.setObjectName("StatusBadge")
        h_lay.addWidget(self.lbl_status_badge)

        self.lbl_sim_time = QLabel("t = 0.00 s  |  dt = 10 ms")
        self.lbl_sim_time.setObjectName("SimTimeLabel")
        h_lay.addWidget(self.lbl_sim_time)

        main_vbox.addWidget(header)

        # --- 工作区堆栈：Page 0 单轴控制仿真 / Page 1 V0.3 虚拟串口 ---
        self.workspace_stack = QStackedWidget()
        sim_page = QWidget()
        sim_vbox = QVBoxLayout(sim_page)
        sim_vbox.setContentsMargins(0, 0, 0, 0)
        sim_vbox.setSpacing(0)

        # --- 2. 中部工作区 ---
        body = QWidget()
        body_lay = QHBoxLayout(body)
        body_lay.setContentsMargins(10, 8, 10, 8)
        body_lay.setSpacing(10)

        self.h_splitter = QSplitter(Qt.Horizontal)

        # 左侧：画布 + 实时曲线（上下可调比例）
        self.left_splitter = QSplitter(Qt.Vertical)
        self.canvas = PhysicsCanvas()
        canvas_frame = QFrame()
        canvas_frame.setObjectName("CardFrame")
        c_lay = QVBoxLayout(canvas_frame)
        c_lay.setContentsMargins(2, 2, 2, 2)
        c_lay.addWidget(self.canvas)

        plot_frame = QFrame()
        plot_frame.setObjectName("CardFrame")
        p_lay = QVBoxLayout(plot_frame)
        p_lay.setContentsMargins(6, 4, 6, 4)
        self.plot_stack = QStackedWidget()
        self.plot_widget = RealtimePlotWidget()
        self.comparison_plot = ComparisonPlotWidget()
        self.plot_stack.addWidget(self.plot_widget)
        self.plot_stack.addWidget(self.comparison_plot)
        p_lay.addWidget(self.plot_stack)

        self.left_splitter.addWidget(canvas_frame)
        self.left_splitter.addWidget(plot_frame)
        self.left_splitter.setStretchFactor(0, 46)
        self.left_splitter.setStretchFactor(1, 54)
        self.left_splitter.setSizes([340, 390])

        # 右侧：参数、教学预设与指标
        self.control_panel = ControlPanel(self.presets)

        self.h_splitter.addWidget(self.left_splitter)
        self.h_splitter.addWidget(self.control_panel)
        self.h_splitter.setStretchFactor(0, 1)
        self.h_splitter.setStretchFactor(1, 0)
        self.h_splitter.setSizes([1020, 400])

        body_lay.addWidget(self.h_splitter)
        sim_vbox.addWidget(body, stretch=1)

        # --- 2.5 回放传输条（仅在回放模式显示） ---
        self.replay_bar = ReplayControlBar()
        self.replay_bar.setVisible(False)
        sim_vbox.addWidget(self.replay_bar)

        # --- 3. 底部控制栏 ---
        footer = QFrame()
        footer.setObjectName("BottomTransportBar")
        footer.setFixedHeight(50)
        f_lay = QHBoxLayout(footer)
        f_lay.setContentsMargins(14, 6, 14, 6)
        f_lay.setSpacing(6)

        self.btn_run_pause = QPushButton("▶ 运行 (Space)")
        self.btn_run_pause.setObjectName("PrimaryButton")
        self.btn_run_pause.setFixedWidth(114)
        f_lay.addWidget(self.btn_run_pause)

        self.btn_step = QPushButton("⏭ 单步 (+dt)")
        self.btn_step.setToolTip("在暂停状态下精确推进一个离散控制周期（默认 10 ms）")
        f_lay.addWidget(self.btn_step)

        self.btn_reset = QPushButton("↺ 重置 (R)")
        self.btn_reset.setToolTip("重置角度/角速度、清零控制器积分与滤波状态、清空历史曲线")
        f_lay.addWidget(self.btn_reset)

        self.btn_record = QPushButton("● 录制")
        self.btn_record.setObjectName("RecordButton")
        self.btn_record.setFixedWidth(88)
        self.btn_record.setToolTip("开始/结束录制当前实验；支持保存、加载、真实时间戳回放与多组对比")
        f_lay.addWidget(self.btn_record)

        sep1 = QFrame()
        sep1.setFrameShape(QFrame.VLine)
        sep1.setStyleSheet("color:#26354B;")
        f_lay.addWidget(sep1)

        spd_lbl = QLabel("速度:")
        spd_lbl.setObjectName("MutedHint")
        f_lay.addWidget(spd_lbl)

        self._speed_group = QButtonGroup(self)
        self._speed_group.setExclusive(True)
        self._speed_buttons: dict[float, QPushButton] = {}
        for spd in SPEED_OPTIONS:
            txt = f"{spd:g}×"
            b = QPushButton(txt)
            b.setObjectName("SpeedButton")
            b.setCheckable(True)
            if abs(spd - 1.0) < 1e-6:
                b.setChecked(True)
            self._speed_group.addButton(b)
            self._speed_buttons[spd] = b
            f_lay.addWidget(b)
            b.clicked.connect(lambda _checked, s=spd: self.set_speed(s))

        f_lay.addStretch(1)

        self.lbl_footer_note = QLabel("提示：点击“● 录制”记录实验，在“记录对比”页可回放与多组叠加比较")
        self.lbl_footer_note.setObjectName("MutedHint")
        f_lay.addWidget(self.lbl_footer_note)

        self.btn_export = QPushButton("导出 CSV")
        self.btn_export.setToolTip("将当前缓存中的全部仿真遥测数据导出为 CSV 文件")
        f_lay.addWidget(self.btn_export)

        sim_vbox.addWidget(footer)

        self.virtual_serial_page = VirtualSerialPage()
        self.sensor_filter_page = SensorFilterPage()
        self.closed_loop_page = ClosedLoopPage()
        self.visual_imu_page = VisualImuPage()
        self.parts_atlas_page = PartsAtlasPage()
        self.workspace_stack.addWidget(sim_page)
        self.workspace_stack.addWidget(self.virtual_serial_page)
        self.workspace_stack.addWidget(self.sensor_filter_page)
        self.workspace_stack.addWidget(self.closed_loop_page)
        self.workspace_stack.addWidget(self.visual_imu_page)
        self.workspace_stack.addWidget(self.parts_atlas_page)
        main_vbox.addWidget(self.workspace_stack, stretch=1)

    def _connect_signals(self) -> None:
        self.btn_view_sim.clicked.connect(lambda: self.set_workspace_mode("simulation"))
        self.btn_view_vserial.clicked.connect(lambda: self.set_workspace_mode("virtual_serial"))
        self.btn_view_filter.clicked.connect(lambda: self.set_workspace_mode("sensor_filter"))
        self.btn_view_closed_loop.clicked.connect(lambda: self.set_workspace_mode("closed_loop"))
        self.btn_view_visual_imu.clicked.connect(lambda: self.set_workspace_mode("visual_imu"))
        self.btn_view_parts_atlas.clicked.connect(lambda: self.set_workspace_mode("parts_atlas"))

        self.btn_run_pause.clicked.connect(self.toggle_run_pause)
        self.btn_step.clicked.connect(self.step_sim)
        self.btn_reset.clicked.connect(self.reset_sim)
        self.btn_record.clicked.connect(self.toggle_recording)
        self.btn_export.clicked.connect(self.export_csv_dialog)

        # 画布鼠标交互
        self.canvas.manualDragStarted.connect(self._on_manual_drag_start)
        self.canvas.manualAngleChanged.connect(self._on_manual_drag_move)
        self.canvas.manualDragEnded.connect(self._on_manual_drag_end)
        self.canvas.setpointDragged.connect(self._on_canvas_setpoint_dragged)

        # 控制面板交互
        self.control_panel.controllerModeChanged.connect(self._on_controller_mode_changed)
        self.control_panel.controllerParamsChanged.connect(self._on_controller_params_changed)
        self.control_panel.environmentParamsChanged.connect(self._on_env_params_changed)
        self.control_panel.impulseRequested.connect(self._on_impulse_requested)
        self.control_panel.restoreDefaultControllerRequested.connect(self._on_restore_default_controller)
        self.control_panel.restoreDefaultEnvRequested.connect(self._on_restore_default_env)
        self.control_panel.presetSelected.connect(self.load_preset)

        # V0.2 录制、回放与多组对比交互
        ep = self.control_panel.experiment_panel
        ep.recordToggleRequested.connect(self.toggle_recording)
        ep.replayRequested.connect(self.start_replay)
        ep.compareViewToggled.connect(self.set_comparison_mode)
        ep.compareSelectionChanged.connect(self._on_compare_selection_changed)
        ep.saveRecordRequested.connect(self.save_record_dialog)
        ep.loadRecordRequested.connect(self.load_record_dialog)
        ep.deleteRecordRequested.connect(self.delete_record)

        self.comparison_plot.exitComparisonRequested.connect(lambda: self.set_comparison_mode(False))

        self.replay_bar.playPauseToggled.connect(self.toggle_replay_play_pause)
        self.replay_bar.stepFrameRequested.connect(self.step_replay_frame)
        self.replay_bar.seekTimeRequested.connect(self.seek_replay_time)
        self.replay_bar.speedChanged.connect(self.set_replay_speed)
        self.replay_bar.exitReplayRequested.connect(self.exit_replay)

        self.plot_widget.windowDurationChanged.connect(self._on_plot_window_changed)

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence(Qt.Key_Space), self, self._on_space_shortcut)
        QShortcut(QKeySequence("R"), self, self._on_reset_shortcut)
        QShortcut(QKeySequence("S"), self, self._on_step_shortcut)
        QShortcut(QKeySequence("K"), self, self._on_visual_imu_compare_shortcut)
        QShortcut(QKeySequence("T"), self, self._on_visual_imu_pair_shortcut)

    def _on_space_shortcut(self) -> None:
        idx = self.workspace_stack.currentIndex()
        if idx == 0:
            if self.in_replay_mode:
                self.toggle_replay_play_pause()
            else:
                self.toggle_run_pause()
        elif idx == 4:
            self.visual_imu_page.toggle_play_pause()

    def _on_reset_shortcut(self) -> None:
        if self.workspace_stack.currentIndex() != 0:
            return
        self.reset_sim()

    def _on_step_shortcut(self) -> None:
        if self.workspace_stack.currentIndex() != 0:
            return
        self.step_sim()

    def _on_visual_imu_compare_shortcut(self) -> None:
        if self.workspace_stack.currentIndex() != 4:
            return
        self.visual_imu_page.jump_to_compare_moment()

    def _on_visual_imu_pair_shortcut(self) -> None:
        if self.workspace_stack.currentIndex() != 4:
            return
        self.visual_imu_page.toggle_push_tilt_compare()

    @property
    def virtual_serial_source(self):
        """返回 V0.3 虚拟串口双轴姿态数据源（供 V0.4 3D 视图订阅）。"""
        return self.virtual_serial_page.source

    def _open_flight(self) -> None:
        page = Path(__file__).resolve().parents[1] / "flight" / "index.html"
        if not page.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(page))):
            QMessageBox.warning(self, "三维飞行", f"浏览器打开失败，请手动打开 {page}")

    def set_workspace_mode(self, mode: str) -> None:
        """在 6 个独立工作页间切换（含 V0.9 部件图鉴）；离开虚拟串口页自动释放连接，离开传感器 3D 页自动停跑并保留状态。"""
        prev_idx = self.workspace_stack.currentIndex()
        if prev_idx == 1 and mode != "virtual_serial":
            if mode == "sensor_filter":
                reason = "切换至传感器与滤波实验"
            elif mode == "closed_loop":
                reason = "切换至闭环实验"
            elif mode == "visual_imu":
                reason = "切换至传感器 3D 实验室"
            elif mode == "parts_atlas":
                reason = "切换至部件图鉴"
            else:
                reason = "切换回仿真视图"
            self.virtual_serial_page.release_active_session(reason=reason)
        if prev_idx == 4 and mode != "visual_imu":
            self.visual_imu_page.on_page_deactivated()

        if mode == "virtual_serial":
            self.workspace_stack.setCurrentIndex(1)
            self.btn_view_vserial.setChecked(True)
            self.lbl_preset_tag.setVisible(False)
            self.lbl_status_badge.setVisible(False)
            self.lbl_sim_time.setVisible(False)
            self.virtual_serial_page.on_page_activated()
        elif mode == "sensor_filter":
            self.workspace_stack.setCurrentIndex(2)
            self.btn_view_filter.setChecked(True)
            self.lbl_preset_tag.setVisible(False)
            self.lbl_status_badge.setVisible(False)
            self.lbl_sim_time.setVisible(False)
        elif mode == "closed_loop":
            self.workspace_stack.setCurrentIndex(3)
            self.btn_view_closed_loop.setChecked(True)
            self.lbl_preset_tag.setVisible(False)
            self.lbl_status_badge.setVisible(False)
            self.lbl_sim_time.setVisible(False)
        elif mode == "visual_imu":
            self.workspace_stack.setCurrentIndex(4)
            self.btn_view_visual_imu.setChecked(True)
            self.lbl_preset_tag.setVisible(False)
            self.lbl_status_badge.setVisible(False)
            self.lbl_sim_time.setVisible(False)
            self.visual_imu_page.on_page_activated()
        elif mode == "parts_atlas":
            self.workspace_stack.setCurrentIndex(5)
            self.btn_view_parts_atlas.setChecked(True)
            self.lbl_preset_tag.setVisible(False)
            self.lbl_status_badge.setVisible(False)
            self.lbl_sim_time.setVisible(False)
        else:
            self.workspace_stack.setCurrentIndex(0)
            self.btn_view_sim.setChecked(True)
            self.lbl_preset_tag.setVisible(True)
            self.lbl_status_badge.setVisible(True)
            self.lbl_sim_time.setVisible(True)
            self._last_wall_s = time.perf_counter()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._timer.stop()
        self.virtual_serial_page.shutdown()
        self.visual_imu_page.shutdown()
        self.parts_atlas_page.close_child_windows()
        super().closeEvent(event)

    @property
    def in_replay_mode(self) -> bool:
        return self._playback is not None

    # --- 传输控制 API ---

    def start_sim(self) -> None:
        if self.in_replay_mode:
            return
        self.engine.running = True
        self._last_wall_s = time.perf_counter()
        self._update_run_button_ui()
        self._refresh_all_views(force_metrics=True)

    def pause_sim(self) -> None:
        if self.in_replay_mode:
            return
        self.engine.running = False
        self._update_run_button_ui()
        self._refresh_all_views(force_metrics=True)

    def toggle_run_pause(self) -> None:
        if self.in_replay_mode:
            return
        if self.engine.running:
            self.pause_sim()
        else:
            self.start_sim()

    def step_sim(self) -> None:
        if self.in_replay_mode:
            self.step_replay_frame(1)
            return
        if self.engine.running:
            self.pause_sim()
        self.engine.step_once()
        self._refresh_all_views(force_metrics=True)

    def reset_sim(self) -> None:
        if self.in_replay_mode:
            self.exit_replay()
        if self.recorder.active:
            self.stop_recording(reason="reset")
        pulses = list(self._active_preset.scheduled_pulses) if self._active_preset else None
        self.engine.reset(clear_pulses=True, scheduled_pulses=pulses)
        self._last_wall_s = time.perf_counter()
        self._refresh_all_views(force_metrics=True)

    def set_speed(self, speed: float) -> None:
        self.engine.set_playback_speed(speed)
        if speed in self._speed_buttons:
            self._speed_buttons[speed].setChecked(True)

    def load_preset(self, index: int, auto_start: bool = True) -> None:
        if not (0 <= index < len(self.presets)):
            return
        if self.in_replay_mode:
            self.exit_replay()
        if self.recorder.active:
            self.stop_recording(reason="preset")
        preset = self.presets[index]
        self._active_preset = preset
        self.engine.params = replace(preset.params)
        self.engine.reset(clear_pulses=True, scheduled_pulses=list(preset.scheduled_pulses))
        self.set_speed(preset.recommended_speed)

        self.control_panel.sync_from_params(self.engine.params)
        self.control_panel.preset_list.setCurrentRow(index)
        self.plot_widget.set_torque_limit_mnm(self.engine.params.torque_limit_nm * 1e3)
        # 噪声实验自动打开含噪测量曲线以便直观对比
        self.plot_widget.set_curve_checked("meas", preset.params.sensor_noise_std_deg > 0.0)

        self.lbl_preset_tag.setText(f"实验预设：{preset.short_tag}")
        self.lbl_footer_note.setText(f"已加载【{preset.title}】")

        if auto_start:
            self.start_sim()
        else:
            self.pause_sim()

    # --- V0.2 实验录制、实验库、独立回放与多组对比 API ---

    def _next_record_color(self) -> str:
        idx = len(self._records) % len(COMPARE_PALETTE)
        used = set(self._record_colors.values())
        for offset in range(len(COMPARE_PALETTE)):
            cand = COMPARE_PALETTE[(idx + offset) % len(COMPARE_PALETTE)]
            if cand not in used:
                return cand
        return COMPARE_PALETTE[idx]

    def _add_record_to_library(self, record: ExperimentRecord, auto_check: bool = True) -> ExperimentRecord:
        if record.record_id in self._records:
            # 防止重复导入同一文件时覆盖已有条目
            import uuid
            record = replace(record, record_id=uuid.uuid4().hex[:12])
        color = self._next_record_color()
        self._records[record.record_id] = record
        self._record_colors[record.record_id] = color
        self.control_panel.experiment_panel.add_record(record, color, auto_check=auto_check)
        self.control_panel.update_record_tab_count(len(self._records))
        return record

    def start_recording(self, name: str | None = None) -> None:
        if self.in_replay_mode:
            self.exit_replay()
        if self.recorder.active:
            return
        self._record_seq += 1
        preset_tag = self._active_preset.short_tag if self._active_preset else "自定义实验"
        base_label = (
            self._active_preset.short_tag
            if self._active_preset
            else CONTROLLER_LABELS.get(self.engine.params.controller_mode, self.engine.params.controller_mode)
        )
        rec_name = (name or f"#{self._record_seq} {base_label}").strip()
        self.recorder.start(
            name=rec_name,
            preset_tag=preset_tag,
            initial_params=self.engine.params.to_dict(),
            source_type=self.engine.source_kind(),
        )
        self._update_recording_ui()
        self.lbl_footer_note.setText(
            f"开始录制【{rec_name}】…（运行或单步推进即可捕获真实时序，上限 {self.recorder.max_samples:,} 点）"
        )

    def stop_recording(self, reason: str = "manual") -> ExperimentRecord | None:
        if not self.recorder.active:
            return None
        rec = self.recorder.stop()
        self._update_recording_ui()

        if rec is None:
            if reason == "manual":
                self.lbl_footer_note.setText("本次录制尚未采集到仿真帧（请先运行或单步推进）")
            elif reason in ("reset", "preset"):
                self.lbl_footer_note.setText("已取消空录制（0 帧）")
            return None

        self._add_record_to_library(rec, auto_check=True)

        if reason == "limit":
            self.lbl_footer_note.setText(
                f"⚠ 已达单次录制上限 ({rec.sample_limit:,} 点)，已自动封存【{rec.name}】（无静默截断）"
            )
            self.control_panel.experiment_panel.lbl_rec_status.setText(
                f"⚠ 上次录制【{rec.name}】达到 {rec.sample_limit:,} 点上限，已自动完整封存"
            )
            self.control_panel.experiment_panel.lbl_rec_status.setStyleSheet(
                "color: #FBBF24; font-size: 11px; font-weight: 600;"
            )
        elif reason == "reset":
            self.lbl_footer_note.setText(
                f"重置前已自动封存录制【{rec.name}】（{rec.sample_count:,} 点，{rec.duration_s:.2f} s）"
            )
        elif reason == "preset":
            self.lbl_footer_note.setText(
                f"切换预设前已自动封存录制【{rec.name}】（{rec.sample_count:,} 点，{rec.duration_s:.2f} s）"
            )
        else:
            self.lbl_footer_note.setText(
                f"已结束录制【{rec.name}】（{rec.sample_count:,} 点，{rec.duration_s:.2f} s）"
            )
        return rec

    def toggle_recording(self) -> None:
        if self.recorder.active:
            self.stop_recording(reason="manual")
        else:
            self.start_recording()

    def _on_engine_sample(self, sample) -> None:  # noqa: ANN001
        if not self.recorder.active:
            return
        keep_going = self.recorder.on_sample(sample)
        if not keep_going:
            self.stop_recording(reason="limit")

    def _update_recording_ui(self) -> None:
        active = self.recorder.active
        cnt = self.recorder.sample_count
        dur = self.recorder.duration_s
        if active:
            self.btn_record.setText("■ 结束录制")
            self.btn_record.setObjectName("RecordActiveButton")
            ring_tag = " [超缓存]" if self.recorder.exceeds_ring_buffer(self.engine.buffer.capacity) else ""
            self.lbl_rec_badge.setText(f"● REC {dur:5.2f}s · {cnt:,}点{ring_tag}")
            self.lbl_rec_badge.setVisible(True)
        else:
            self.btn_record.setText("● 录制")
            self.btn_record.setObjectName("RecordButton")
            self.lbl_rec_badge.setVisible(False)
        self.btn_record.style().unpolish(self.btn_record)
        self.btn_record.style().polish(self.btn_record)

        self.control_panel.experiment_panel.set_recording_state(
            active,
            sample_count=cnt,
            duration_s=dur,
            max_samples=self.recorder.max_samples,
            ring_capacity=self.engine.buffer.capacity,
        )

    def start_replay(self, record_id: str) -> None:
        rec = self._records.get(record_id)
        if rec is None:
            return
        if self.recorder.active:
            self.stop_recording(reason="manual")

        # 回放独立于实时仿真：暂停仿真但不重置或修改其内部状态
        self.engine.running = False
        self._update_run_button_ui()

        self._playback = PlaybackDataSource(rec)
        self._last_wall_s = time.perf_counter()

        # 退出对比视图以展示回放波形与同步游标
        if self._compare_mode:
            self.set_comparison_mode(False)

        self.canvas.set_interactive(False)
        self.control_panel.set_live_controls_enabled(False)
        self._set_live_footer_enabled(False)

        self.plot_widget.set_torque_limit_mnm(rec.torque_limit_mnm)
        self.replay_bar.bind_record(rec.name, rec.duration_s, speed=self._playback.speed)
        self.replay_bar.setVisible(True)
        self._refresh_replay_views(fit_full_range=True)
        self.lbl_footer_note.setText(
            f"已进入独立回放【{rec.name}】（{rec.sample_count:,} 点，{rec.duration_s:.2f} s），不影响实时仿真状态"
        )

    def exit_replay(self) -> None:
        if not self.in_replay_mode:
            return
        self._playback = None
        self.replay_bar.setVisible(False)
        self.plot_widget.set_replay_cursor(None)
        self.canvas.set_interactive(True)
        self.control_panel.set_live_controls_enabled(True)
        self._set_live_footer_enabled(True)
        self.plot_widget.set_torque_limit_mnm(self.engine.params.torque_limit_nm * 1e3)
        self._last_wall_s = time.perf_counter()
        self._refresh_all_views(update_plot=True, force_metrics=True)
        self.lbl_footer_note.setText("已结束回放，恢复实时仿真视图")

    def toggle_replay_play_pause(self) -> None:
        if self._playback is None:
            return
        self._playback.toggle_play()
        self._last_wall_s = time.perf_counter()
        self._refresh_replay_views(fit_full_range=False)

    def step_replay_frame(self, delta: int) -> None:
        if self._playback is None:
            return
        self._playback.step_frame(delta)
        self._refresh_replay_views(fit_full_range=False)

    def seek_replay_time(self, rel_t_s: float) -> None:
        if self._playback is None:
            return
        self._playback.seek_time(rel_t_s)
        self._refresh_replay_views(fit_full_range=False)

    def set_replay_speed(self, speed: float) -> None:
        if self._playback is None:
            return
        self._playback.set_speed(speed)
        self._refresh_replay_views(fit_full_range=False)

    def _set_live_footer_enabled(self, enabled: bool) -> None:
        self.btn_run_pause.setEnabled(enabled)
        self.btn_step.setEnabled(enabled)
        self.btn_reset.setEnabled(enabled)
        self.btn_record.setEnabled(enabled)
        for btn in self._speed_buttons.values():
            btn.setEnabled(enabled)

    def _refresh_replay_views(self, fit_full_range: bool = False) -> None:
        pb = self._playback
        if pb is None:
            return
        sample = pb.latest_sample()
        metrics = pb.compute_metrics()
        self._last_status_code = metrics.status_code
        self._apply_status_badge(metrics)
        self.control_panel.update_metrics(metrics)

        self.lbl_sim_time.setText(
            f"回放 {pb.cursor_t_s:5.2f}/{pb.duration_s:5.2f} s  |  {pb.speed:g}×"
        )
        self.replay_bar.update_cursor(pb.cursor_t_s, playing=pb.playing)
        self.canvas.update_state(
            sample=sample,
            torque_limit_mnm=pb.record.torque_limit_mnm,
            status_code=metrics.status_code,
        )
        self.plot_widget.update_replay_plots(
            pb.history_arrays(),
            cursor_t_s=pb.cursor_t_s,
            fit_full_range=fit_full_range,
        )

    def set_comparison_mode(self, enabled: bool) -> None:
        self._compare_mode = bool(enabled)
        self.plot_stack.setCurrentIndex(1 if self._compare_mode else 0)
        self.control_panel.experiment_panel.set_compare_mode_checked(self._compare_mode)
        if self._compare_mode:
            self._sync_comparison_plot()
            checked = self.control_panel.experiment_panel.checked_record_ids()
            self.lbl_footer_note.setText(
                f"多组实验对比视图：当前叠加 {len(checked)} 组实验（各自起点 t=0 对齐）"
            )
        else:
            if self.in_replay_mode:
                self._refresh_replay_views(fit_full_range=False)
            else:
                self._refresh_all_views(update_plot=True, force_metrics=False)

    def _on_compare_selection_changed(self, _record_ids: list[str]) -> None:
        self._sync_comparison_plot()

    def _sync_comparison_plot(self) -> None:
        ids = self.control_panel.experiment_panel.checked_record_ids()
        items = [
            (self._records[rid], self._record_colors.get(rid, COMPARE_PALETTE[0]))
            for rid in ids
            if rid in self._records
        ]
        self.comparison_plot.set_records(items)

    def save_record_to_file(self, record_id: str, file_path: Path | str) -> Path:
        rec = self._records.get(record_id)
        if rec is None:
            raise KeyError(f"未找到实验记录：{record_id}")
        return rec.save_json(file_path)

    def load_record_from_file(self, file_path: Path | str, auto_check: bool = True) -> ExperimentRecord:
        rec = ExperimentRecord.load_json(file_path)
        return self._add_record_to_library(rec, auto_check=auto_check)

    def save_record_dialog(self, record_id: str) -> None:
        rec = self._records.get(record_id)
        if rec is None:
            return
        default_dir = Path(__file__).resolve().parent / "recordings"
        default_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_stub = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in rec.name).strip("_") or "record"
        default_file = default_dir / f"{safe_stub}_{stamp}.json"

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "保存实验记录 (JSON)",
            str(default_file),
            "实验记录文件 (*.json)",
        )
        if not file_path:
            return
        try:
            saved = self.save_record_to_file(record_id, file_path)
        except OSError as exc:
            self.lbl_footer_note.setText(f"保存实验记录失败：{exc}")
            QMessageBox.warning(self, "保存失败", f"无法写入实验记录文件：\n{exc}")
            return
        self.lbl_footer_note.setText(f"已保存实验【{rec.name}】至 {saved.name}")
        QMessageBox.information(
            self,
            "保存成功",
            f"已保存实验记录【{rec.name}】（{rec.sample_count:,} 点，{rec.duration_s:.2f} s）：\n{saved}",
        )

    def load_record_dialog(self) -> None:
        default_dir = Path(__file__).resolve().parent / "recordings"
        default_dir.mkdir(parents=True, exist_ok=True)
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "加载本地实验记录 (JSON)",
            str(default_dir),
            "实验记录文件 (*.json);;所有文件 (*.*)",
        )
        if not file_path:
            return
        try:
            rec = self.load_record_from_file(file_path, auto_check=True)
        except (RecordFormatError, OSError) as exc:
            self.lbl_footer_note.setText(f"加载失败：{exc}")
            QMessageBox.warning(self, "实验记录不合法", f"无法加载所选文件：\n{exc}")
            return
        self.control_panel.tabs.setCurrentIndex(3)
        self.lbl_footer_note.setText(
            f"已加载实验【{rec.name}】（{rec.sample_count:,} 点，{rec.duration_s:.2f} s）"
        )

    def delete_record(self, record_id: str) -> None:
        rec = self._records.get(record_id)
        if rec is None:
            return
        if self._playback is not None and self._playback.record.record_id == record_id:
            self.exit_replay()
        self._records.pop(record_id, None)
        self._record_colors.pop(record_id, None)
        self.control_panel.experiment_panel.remove_record(record_id)
        self.control_panel.update_record_tab_count(len(self._records))
        self.lbl_footer_note.setText(f"已从实验库移除【{rec.name}】")

    # --- 槽函数 ---

    def _on_tick(self) -> None:
        now = time.perf_counter()
        real_dt = now - self._last_wall_s
        self._last_wall_s = now

        if self.workspace_stack.currentIndex() != 0:
            return

        if self._playback is not None:
            if self._playback.advance_real_time(real_dt):
                self._refresh_replay_views(fit_full_range=False)
            return

        steps = self.engine.advance_real_time(real_dt)
        self._frame_counter += 1

        if steps > 0 or self.engine.manual_dragging:
            # 画布每帧刷新保证丝滑动画，曲线每 2 帧刷新（~30 FPS），指标每 6 帧刷新（~10 Hz）
            refresh_plot = (self._frame_counter % 2 == 0)
            refresh_metrics = (self._frame_counter % 6 == 0)
            self._refresh_all_views(
                update_plot=refresh_plot,
                force_metrics=refresh_metrics,
            )

    def _on_manual_drag_start(self, angle_deg: float) -> None:
        self.engine.begin_manual_drag(angle_deg)
        self.lbl_footer_note.setText(f"手动设定横杆姿态：{angle_deg:+.1f}°（松开鼠标后由控制器接管恢复）")
        self._refresh_all_views(update_plot=False, force_metrics=True)

    def _on_manual_drag_move(self, angle_deg: float) -> None:
        self.engine.set_manual_angle(angle_deg)
        self._refresh_all_views(update_plot=False, force_metrics=True)

    def _on_manual_drag_end(self) -> None:
        self.engine.end_manual_drag()
        if self.recorder.active:
            ang = self.engine.latest_sample().theta_deg
            self.recorder.record_param_event(
                sim_t_s=self.engine.sim_time_s,
                kind="manual_drag",
                summary=f"手动释放姿态 {ang:+.1f}°",
                changes={"theta_deg": round(ang, 3)},
            )
        self.lbl_footer_note.setText("已释放横杆，观察系统恢复动态")
        if not self.engine.running:
            self.start_sim()
        else:
            self._refresh_all_views(force_metrics=True)

    def _on_canvas_setpoint_dragged(self, target_deg: float) -> None:
        self.engine.update_controller_params(setpoint_deg=target_deg)
        if self.recorder.active:
            self.recorder.record_param_event(
                sim_t_s=self.engine.sim_time_s,
                kind="controller",
                summary=f"目标角→{target_deg:+.1f}°",
                changes={"setpoint_deg": target_deg},
            )
        self.control_panel.row_setpoint.set_value(target_deg, emit=False)
        self.lbl_footer_note.setText(f"已将目标角度调整为 {target_deg:+.1f}°")
        self._refresh_all_views(update_plot=True, force_metrics=True)

    def _on_controller_mode_changed(self, mode: str) -> None:
        self.engine.set_controller_mode(mode)
        if self.recorder.active:
            self.recorder.record_param_event(
                sim_t_s=self.engine.sim_time_s,
                kind="mode",
                summary=f"切换模式→{CONTROLLER_LABELS.get(mode, mode)}",
                changes={"controller_mode": mode},
            )
        self.control_panel.sync_from_params(self.engine.params)
        self._refresh_all_views(force_metrics=True)

    def _on_controller_params_changed(self, kwargs: dict) -> None:
        try:
            self.engine.update_controller_params(**kwargs)
        except ValueError as exc:
            self.lbl_footer_note.setText(f"参数无效：{exc}")
            self.control_panel.sync_from_params(self.engine.params)
            return
        if self.recorder.active:
            desc = ", ".join(f"{k}={v:g}" if isinstance(v, float) else f"{k}={v}" for k, v in kwargs.items())
            self.recorder.record_param_event(
                sim_t_s=self.engine.sim_time_s,
                kind="controller",
                summary=f"调参 {desc}",
                changes=kwargs,
            )
        if "torque_limit_nm" in kwargs:
            self.plot_widget.set_torque_limit_mnm(self.engine.params.torque_limit_nm * 1e3)
        self._refresh_all_views(update_plot=True, force_metrics=True)

    def _on_env_params_changed(self, kwargs: dict) -> None:
        try:
            self.engine.update_environment_params(**kwargs)
        except ValueError as exc:
            self.lbl_footer_note.setText(f"环境参数无效：{exc}")
            self.control_panel.sync_from_params(self.engine.params)
            return
        if self.recorder.active:
            parts = []
            for k, v in kwargs.items():
                if k == "dt_ctrl_s":
                    parts.append(f"dt→{float(v)*1e3:.0f}ms")
                elif isinstance(v, float):
                    parts.append(f"{k}={v:g}")
                else:
                    parts.append(f"{k}={v}")
            self.recorder.record_param_event(
                sim_t_s=self.engine.sim_time_s,
                kind="environment",
                summary="环境 " + ", ".join(parts),
                changes=kwargs,
            )
        if "sensor_noise_std_deg" in kwargs and kwargs["sensor_noise_std_deg"] > 0.0:
            self.plot_widget.set_curve_checked("meas", True)
        self._refresh_all_views(update_plot=True, force_metrics=True)

    def _on_impulse_requested(self, torque_nm: float, duration_s: float) -> None:
        self.engine.trigger_impulse_disturbance(torque_nm, duration_s)
        if self.recorder.active:
            self.recorder.record_param_event(
                sim_t_s=self.engine.sim_time_s,
                kind="impulse",
                summary=f"脉冲 {torque_nm*1e3:+.1f}mNm ({duration_s:.2f}s)",
                changes={"torque_nm": torque_nm, "duration_s": duration_s},
            )
        direction = "顺时针 (+)" if torque_nm > 0 else "逆时针 (-)"
        self.lbl_footer_note.setText(
            f"已注入物理外力脉冲：{direction} {abs(torque_nm)*1e3:.1f} mN·m，持续 {duration_s:.2f} s"
        )
        if not self.engine.running:
            self.start_sim()
        else:
            self._refresh_all_views(force_metrics=True)

    def _on_restore_default_controller(self) -> None:
        defaults = LabParameters()
        self.engine.set_controller_mode(defaults.controller_mode)
        self.engine.update_controller_params(
            kp=defaults.kp,
            ki=defaults.ki,
            kd=defaults.kd,
            setpoint_deg=defaults.setpoint_deg,
            torque_limit_nm=defaults.torque_limit_nm,
            integral_limit_nm=defaults.integral_limit_nm,
            anti_windup_enabled=defaults.anti_windup_enabled,
            d_filter_enabled=defaults.d_filter_enabled,
            d_filter_cutoff_hz=defaults.d_filter_cutoff_hz,
        )
        self.plot_widget.set_torque_limit_mnm(defaults.torque_limit_nm * 1e3)
        self.control_panel.sync_from_params(self.engine.params)
        if self.recorder.active:
            self.recorder.record_param_event(
                sim_t_s=self.engine.sim_time_s,
                kind="controller",
                summary="恢复默认控制器参数",
                changes={"controller_mode": defaults.controller_mode},
            )
        self.lbl_footer_note.setText("已恢复默认控制器参数（极点配置基准 PID）")
        self._refresh_all_views(force_metrics=True)

    def _on_restore_default_env(self) -> None:
        defaults = LabParameters()
        self.engine.update_environment_params(
            inertia_kg_m2=defaults.inertia_kg_m2,
            damping_nm_s_rad=defaults.damping_nm_s_rad,
            sensor_noise_std_deg=defaults.sensor_noise_std_deg,
            dt_ctrl_s=defaults.dt_ctrl_s,
            bias_torque_nm=defaults.bias_torque_nm,
        )
        self.control_panel.sync_from_params(self.engine.params)
        if self.recorder.active:
            self.recorder.record_param_event(
                sim_t_s=self.engine.sim_time_s,
                kind="environment",
                summary="恢复默认环境参数",
                changes={"dt_ctrl_s": defaults.dt_ctrl_s},
            )
        self.lbl_footer_note.setText("已恢复默认动力学对象与采样环境参数")
        self._refresh_all_views(force_metrics=True)

    def _on_plot_window_changed(self, sec: float) -> None:
        self._plot_window_s = sec
        self._refresh_all_views(update_plot=True, force_metrics=False)

    def export_csv_dialog(self) -> None:
        default_dir = Path(__file__).resolve().parent / "exports"
        default_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_file = default_dir / f"palm_quad_lab_{stamp}.csv"

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "导出仿真遥测数据 (CSV)",
            str(default_file),
            "CSV 文件 (*.csv)",
        )
        if not file_path:
            return
        if self._playback is not None:
            rows = self._playback.export_csv(file_path)
            src_desc = f"回放实验【{self._playback.record.name}】"
        else:
            rows = self.engine.export_csv(file_path)
            src_desc = "当前实时仿真缓存"
        self.lbl_footer_note.setText(f"已导出 {rows} 条采样数据（{src_desc}）至 {Path(file_path).name}")
        QMessageBox.information(
            self,
            "导出成功",
            f"已成功导出 {rows} 行数据（{src_desc}）：\n{file_path}",
        )

    # --- 视图刷新 ---

    def _update_run_button_ui(self) -> None:
        if self.engine.running:
            self.btn_run_pause.setText("⏸ 暂停 (Space)")
            self.btn_run_pause.setObjectName("PauseButton")
        else:
            self.btn_run_pause.setText("▶ 运行 (Space)")
            self.btn_run_pause.setObjectName("PrimaryButton")
        # 触发 QSS 重新匹配 objectName
        self.btn_run_pause.style().unpolish(self.btn_run_pause)
        self.btn_run_pause.style().polish(self.btn_run_pause)

    def _apply_status_badge(self, metrics: LiveMetricsSnapshot) -> None:
        self.lbl_status_badge.setText(metrics.status_text)
        style = STATUS_STYLES.get(metrics.status_code, STATUS_STYLES["PAUSED"])
        self.lbl_status_badge.setStyleSheet(
            f"QLabel#StatusBadge {{ {style} padding: 4px 12px; border-radius: 11px; font-weight: 700; font-size: 12px; }}"
        )

    def _refresh_all_views(
        self,
        update_plot: bool = True,
        force_metrics: bool = False,
    ) -> None:
        sample = self.engine.latest_sample()
        dt_ms = self.engine.params.dt_ctrl_s * 1e3
        self.lbl_sim_time.setText(
            f"t = {self.engine.sim_time_s:6.2f} s  |  dt = {dt_ms:.0f} ms  |  {self.engine.playback_speed:g}×"
        )

        if force_metrics:
            metrics = self.engine.compute_live_metrics()
            self._last_status_code = metrics.status_code
            self._apply_status_badge(metrics)
            self.control_panel.update_metrics(metrics)
        else:
            self._last_status_code = getattr(self, "_last_status_code", "PAUSED")

        self.canvas.update_state(
            sample=sample,
            torque_limit_mnm=self.engine.params.torque_limit_nm * 1e3,
            status_code=self._last_status_code,
        )

        if update_plot and not self._compare_mode:
            # 若关闭自动跟随，传入全量有界缓存供自由缩放到任意历史段；否则只取可视窗+余量提升绘制效率
            win = (self._plot_window_s + 2.0) if (self._plot_window_s > 0.0 and self.plot_widget.follow_btn.isChecked()) else None
            self.plot_widget.update_plots(self.engine.history_arrays(window_s=win))

        if self.recorder.active:
            self._update_recording_ui()
