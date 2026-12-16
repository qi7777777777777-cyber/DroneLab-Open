"""
Palm Quad Lab — V0.8 可视化传感器实验室工作页（纯软件离线教学）。

核心教学目标：
- 让新手通过三维四轴互动（倾斜、水平前推、滑行、刹车）直观理解：
  为何“水平加速前推”会让加速度计误判为“机身抬头”，以及陀螺仪历史角速度与普通/自适应互补滤波的区别。
- 严格遵循物理时钟（固定 dt = 0.01 s）与渲染分离：绘制永不推进物理，暂停/切页不偷跑、不丢状态。
- 所有操作仅驱动纯软件教学模型，无任何真实硬件/串口/控制输出。
"""

from __future__ import annotations

from collections import deque
import csv
from datetime import datetime
import math
from pathlib import Path
import time

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from visual_imu import DEMO_DURATION_S, ImuFrame, VisualImu, demo_command
from widgets.visual_imu_scene import VisualImuScene


SIM_DT_S: float = 0.01
COMPARE_TIME_S: float = 2.50
MAX_HISTORY_FRAMES: int = 2000  # 20 秒 @ 100 Hz，严格有界
PLOT_WINDOW_S: float = 8.0
MANUAL_PUSH_G: float = 0.20
MAX_MANUAL_ANGLE_DEG: float = 35.0
MAX_REAL_DT_CLAMP_S: float = 0.05

PRESET_LABELS: dict[str, str] = {
    "push": "水平前推",
    "tilt": "原地抬头",
    "mixed": "混合运动",
}

CSV_COLUMNS: tuple[str, ...] = (
    "source",
    "mode",
    "t_s",
    "roll_deg",
    "pitch_deg",
    "x_m",
    "y_m",
    "vx_ms",
    "vy_ms",
    "ax_g",
    "ay_g",
    "fx_g",
    "fy_g",
    "fz_g",
    "gx_dps",
    "gy_dps",
    "gz_dps",
    "acc_roll_deg",
    "acc_pitch_deg",
    "est_roll_deg",
    "est_pitch_deg",
    "adaptive_roll_deg",
    "adaptive_pitch_deg",
    "trust",
)


def _gyro_mag_dps(frame: ImuFrame) -> float:
    return math.sqrt(
        frame.gx_dps * frame.gx_dps
        + frame.gy_dps * frame.gy_dps
        + frame.gz_dps * frame.gz_dps
    )


class VisualImuPage(QWidget):
    """V0.8 可视化传感器实验室独立工作页。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        pg.setConfigOptions(antialias=True, background="#111827", foreground="#CBD5E1")

        self.dt: float = SIM_DT_S
        self.engine = VisualImu(dt=self.dt)
        # 每条记录成对保存 (ImuFrame, 采集时刻的 mode_tag)，确保限长淘汰与 CSV 导出严格对齐
        self._history: deque[tuple[ImuFrame, str]] = deque(maxlen=MAX_HISTORY_FRAMES)

        # 运行与模式状态
        self._running: bool = False
        self._page_active: bool = False
        self._shutting_down: bool = False
        self._mode: str = "demo"  # "demo" | "manual"
        self._preset_name: str = "push"
        self._adaptive: bool = False
        self._show_vectors: bool = True
        self._show_estimate: bool = True
        self._plot_axis: str = "pitch"  # "pitch" | "roll"
        self._syncing_controls: bool = False

        # 手动操控目标
        self._manual_roll_deg: float = 0.0
        self._manual_pitch_deg: float = 0.0
        self._manual_ax_g: float = 0.0
        self._manual_ay_g: float = 0.0
        self._manual_brake: bool = False
        self._active_push_btn: QPushButton | None = None

        # 固定步长仿真时钟累加器（与 60 Hz UI 渲染解耦）
        self._accum_s: float = 0.0
        self._last_wall_s: float = time.perf_counter()
        self._render_tick_count: int = 0

        self._build_ui()
        self._connect_signals()

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._on_tick)

        # 初始默认展示“水平前推”在 2.50 s 的定格对照状态（非空白、非已跑完）
        self.jump_to_compare_moment(preset_name="push", target_t_s=COMPARE_TIME_S)

    # ------------------------------------------------------------------
    # UI 构建
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 6, 10, 6)
        root.setSpacing(6)

        # 1. 顶部精简栏：纯仿真声明 + 预设 + 2.50s 一键对照 + 导出
        top_bar = QFrame()
        top_bar.setObjectName("CardFrame")
        top_lay = QHBoxLayout(top_bar)
        top_lay.setContentsMargins(10, 5, 10, 5)
        top_lay.setSpacing(6)

        self.lbl_sim_badge = QLabel("纯软件教学仿真 · 无实机输出")
        self.lbl_sim_badge.setObjectName("VisualImuSimBadge")
        self.lbl_sim_badge.setStyleSheet(
            "background-color:#1E1B4B; color:#C4B5FD; border:1px solid #6366F1; "
            "border-radius:10px; padding:2px 9px; font-size:11px; font-weight:700;"
        )
        top_lay.addWidget(self.lbl_sim_badge)

        self._preset_group = QButtonGroup(self)
        self._preset_group.setExclusive(True)

        self.btn_preset_push = QPushButton("水平前推")
        self.btn_preset_push.setObjectName("VisualImuPresetPush")
        self.btn_preset_push.setCheckable(True)
        self.btn_preset_push.setChecked(True)
        self.btn_preset_push.setToolTip("保持机身水平，1~3s 向前加速 +0.2g，3~5s 匀速，5~6s 刹车停稳")

        self.btn_preset_tilt = QPushButton("原地抬头")
        self.btn_preset_tilt.setObjectName("VisualImuPresetTilt")
        self.btn_preset_tilt.setCheckable(True)
        self.btn_preset_tilt.setToolTip("原地抬起机头约 +11.31°（atan(0.2)），无水平加速度")

        self.btn_preset_mixed = QPushButton("混合运动")
        self.btn_preset_mixed.setObjectName("VisualImuPresetMixed")
        self.btn_preset_mixed.setCheckable(True)
        self.btn_preset_mixed.setToolTip("同时包含姿态倾斜与水平平移加速度的混合运动")

        self._preset_buttons: dict[str, QPushButton] = {
            "push": self.btn_preset_push,
            "tilt": self.btn_preset_tilt,
            "mixed": self.btn_preset_mixed,
        }
        for btn in self._preset_buttons.values():
            btn.setStyleSheet(
                "QPushButton { padding: 4px 10px; font-size: 12px; }"
                "QPushButton:checked { background-color:#0C4A6E; border:1px solid #22D3EE; color:#E0F2FE; }"
            )
            self._preset_group.addButton(btn)
            top_lay.addWidget(btn)

        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setStyleSheet("color:#26354B;")
        top_lay.addWidget(sep)

        self.btn_compare_250 = QPushButton("★ 2.50s 定格 (K)")
        self.btn_compare_250.setObjectName("VisualImuCompare250")
        self.btn_compare_250.setToolTip("将当前预设确定性重放到 2.50 秒并暂停定格，便于精细对照")
        self.btn_compare_250.setStyleSheet(
            "QPushButton { background-color:#1E293B; color:#FDE68A; border:1px solid #D97706; padding:4px 10px; }"
            "QPushButton:hover { background-color:#332614; border-color:#F59E0B; }"
        )
        top_lay.addWidget(self.btn_compare_250)

        self.btn_toggle_compare_pair = QPushButton("⇄ 抬头/前推对比 (T)")
        self.btn_toggle_compare_pair.setObjectName("VisualImuToggleComparePair")
        self.btn_toggle_compare_pair.setToolTip(
            "在“水平前推 @ 2.50s”与“原地抬头 @ 2.50s”之间一键切换，对比相同加速度计读数下的真实姿态差异"
        )
        self.btn_toggle_compare_pair.setStyleSheet(
            "QPushButton { background-color:#0F293A; color:#67E8F9; border:1px solid #0EA5E9; padding:4px 10px; }"
            "QPushButton:hover { background-color:#143B52; border-color:#22D3EE; }"
        )
        top_lay.addWidget(self.btn_toggle_compare_pair)

        top_lay.addStretch(1)

        self.lbl_time_badge = QLabel("t = 2.50 s · 已暂停")
        self.lbl_time_badge.setObjectName("VisualImuTimeBadge")
        self.lbl_time_badge.setStyleSheet(
            "font-family:'Consolas','Cascadia Mono',monospace; font-size:12px; font-weight:600; "
            "color:#E2E8F0; background-color:#1B2638; border:1px solid #2C3E57; "
            "border-radius:6px; padding:3px 9px;"
        )
        top_lay.addWidget(self.lbl_time_badge)

        self.btn_export_csv = QPushButton("导出 CSV")
        self.btn_export_csv.setObjectName("VisualImuExportCsv")
        self.btn_export_csv.setToolTip("导出当前缓存中的纯仿真帧数据（含真值、IMU 读数与滤波估计）")
        top_lay.addWidget(self.btn_export_csv)

        root.addWidget(top_bar)

        # 2. 主体左右分栏（左 ~70% 三维视觉 + 短曲线，右 ~30% 窄读数与控制）
        self.main_splitter = QSplitter(Qt.Horizontal)
        self.main_splitter.setChildrenCollapsible(False)

        # --- 左侧主视觉区 ---
        left_container = QWidget()
        left_lay = QVBoxLayout(left_container)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(6)

        # 动态新手引导条（精炼一句话）
        guide_card = QFrame()
        guide_card.setObjectName("CardFrame")
        guide_lay = QHBoxLayout(guide_card)
        guide_lay.setContentsMargins(10, 6, 10, 6)
        guide_lay.setSpacing(8)

        guide_tag = QLabel("观察提示")
        guide_tag.setStyleSheet(
            "background-color:#0C4A6E; color:#67E8F9; border-radius:4px; "
            "padding:2px 6px; font-size:11px; font-weight:700;"
        )
        guide_lay.addWidget(guide_tag)

        self.lbl_guide = QLabel("")
        self.lbl_guide.setObjectName("VisualImuGuideLabel")
        self.lbl_guide.setWordWrap(True)
        self.lbl_guide.setStyleSheet("color:#E2E8F0; font-size:12px;")
        guide_lay.addWidget(self.lbl_guide, stretch=1)

        left_lay.addWidget(guide_card)

        # 左侧上下分栏：3D 场景（主视觉） + 短动态对比图
        self.left_splitter = QSplitter(Qt.Vertical)
        self.left_splitter.setChildrenCollapsible(False)

        # 3D 场景容器（含操作提示）
        scene_card = QFrame()
        scene_card.setObjectName("CardFrame")
        scene_lay = QVBoxLayout(scene_card)
        scene_lay.setContentsMargins(4, 4, 4, 4)
        scene_lay.setSpacing(3)

        self.scene = VisualImuScene(scene_card)
        self.scene.setObjectName("VisualImuScene")
        self.scene.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        scene_lay.addWidget(self.scene, stretch=1)

        self.lbl_scene_hint = QLabel(
            "交互：左键拖动倾斜机身  ·  右键拖动施加水平推力（松手滑行）  ·  滚轮缩放  ·  双击刹车停稳"
        )
        self.lbl_scene_hint.setObjectName("VisualImuSceneHint")
        self.lbl_scene_hint.setAlignment(Qt.AlignCenter)
        self.lbl_scene_hint.setStyleSheet(
            "color:#94A3B8; font-size:11px; padding:2px 6px; background-color:#111827; border-radius:4px;"
        )
        scene_lay.addWidget(self.lbl_scene_hint)

        # 短动态对比图卡片
        plot_card = QFrame()
        plot_card.setObjectName("CardFrame")
        plot_lay = QVBoxLayout(plot_card)
        plot_lay.setContentsMargins(8, 5, 8, 5)
        plot_lay.setSpacing(4)

        plot_hdr = QHBoxLayout()
        plot_hdr.setSpacing(6)
        self.lbl_plot_title = QLabel("俯仰角实时对比 (°)")
        self.lbl_plot_title.setStyleSheet("color:#93C5FD; font-weight:700; font-size:12px;")
        plot_hdr.addWidget(self.lbl_plot_title)

        self._axis_group = QButtonGroup(self)
        self._axis_group.setExclusive(True)
        self.btn_axis_pitch = QPushButton("俯仰 Pitch")
        self.btn_axis_pitch.setObjectName("VisualImuAxisPitch")
        self.btn_axis_pitch.setCheckable(True)
        self.btn_axis_pitch.setChecked(True)
        self.btn_axis_roll = QPushButton("横滚 Roll")
        self.btn_axis_roll.setObjectName("VisualImuAxisRoll")
        self.btn_axis_roll.setCheckable(True)
        for b in (self.btn_axis_pitch, self.btn_axis_roll):
            b.setStyleSheet(
                "QPushButton { padding:2px 8px; font-size:11px; }"
                "QPushButton:checked { background-color:#0E7490; border:1px solid #22D3EE; color:#FFFFFF; }"
            )
            self._axis_group.addButton(b)
            plot_hdr.addWidget(b)

        plot_hdr.addStretch(1)

        self.lbl_plot_legend = QLabel(
            "<span style='color:#F8FAFC;'>━━ 真实</span> &nbsp; "
            "<span style='color:#F59E0B;'>╌╌ 加速度计推算</span> &nbsp; "
            "<span style='color:#22D3EE;'>━━ 融合估计</span>"
        )
        self.lbl_plot_legend.setStyleSheet("font-size:11px;")
        plot_hdr.addWidget(self.lbl_plot_legend)
        plot_lay.addLayout(plot_hdr)

        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setObjectName("VisualImuPlot")
        self.plot_widget.setMinimumHeight(140)
        self.plot_widget.setMenuEnabled(False)
        self.plot_widget.setMouseEnabled(x=False, y=False)
        self.plot_widget.hideButtons()
        self.plot_widget.showGrid(x=True, y=True, alpha=0.22)
        self.plot_widget.setLabel("left", "角度 (°)", color="#94A3B8")
        self.plot_widget.setLabel("bottom", "时间 (s)", color="#94A3B8")
        self.plot_widget.getAxis("left").setStyle(tickFont=self.font())
        self.plot_widget.getAxis("bottom").setStyle(tickFont=self.font())

        self._curve_true = self.plot_widget.plot(
            pen=pg.mkPen("#F8FAFC", width=2.2), name="真实"
        )
        self._curve_acc = self.plot_widget.plot(
            pen=pg.mkPen("#F59E0B", width=1.8, style=Qt.DashLine), name="加速度计推算"
        )
        self._curve_est = self.plot_widget.plot(
            pen=pg.mkPen("#22D3EE", width=2.2), name="融合估计"
        )
        plot_lay.addWidget(self.plot_widget, stretch=1)

        self.left_splitter.addWidget(scene_card)
        self.left_splitter.addWidget(plot_card)
        self.left_splitter.setStretchFactor(0, 68)
        self.left_splitter.setStretchFactor(1, 32)
        self.left_splitter.setSizes([410, 190])

        left_lay.addWidget(self.left_splitter, stretch=1)

        # 底部精简传输条
        transport = QFrame()
        transport.setObjectName("CardFrame")
        tr_lay = QHBoxLayout(transport)
        tr_lay.setContentsMargins(8, 5, 8, 5)
        tr_lay.setSpacing(6)

        self.btn_play_pause = QPushButton("▶ 播放 (Space)")
        self.btn_play_pause.setObjectName("VisualImuPlayPause")
        self.btn_play_pause.setMinimumWidth(116)
        tr_lay.addWidget(self.btn_play_pause)

        self.btn_step = QPushButton("⏭ 单步 (+10ms)")
        self.btn_step.setObjectName("VisualImuStep")
        self.btn_step.setToolTip("在暂停态精确推进 1 个仿真步长（dt = 0.01 s；预设演示止于 8.00 s）")
        tr_lay.addWidget(self.btn_step)

        self.btn_replay = QPushButton("↺ 重播预设")
        self.btn_replay.setObjectName("VisualImuReplay")
        self.btn_replay.setToolTip("从 t = 0.00 s 重新播放当前选中的演示预设")
        tr_lay.addWidget(self.btn_replay)

        tr_lay.addStretch(1)

        self.btn_brake = QPushButton("⏹ 刹车停稳")
        self.btn_brake.setObjectName("VisualImuBrake")
        self.btn_brake.setToolTip("切入手动模式并制动水平速度至静止（等同双击 3D 场景）")
        tr_lay.addWidget(self.btn_brake)

        self.btn_level = QPushButton("⊞ 姿态回平")
        self.btn_level.setObjectName("VisualImuLevel")
        self.btn_level.setToolTip("将手动目标俯仰与横滚角归零（回平）")
        tr_lay.addWidget(self.btn_level)

        self.btn_reset = QPushButton("⟲ 全部重置")
        self.btn_reset.setObjectName("VisualImuReset")
        self.btn_reset.setToolTip("重置虚拟四轴至水平静止初态并清空历史波形")
        tr_lay.addWidget(self.btn_reset)

        left_lay.addWidget(transport)

        # --- 右侧窄读数与控制区（可垂直滚动，兼容 1280×720 与 150% 缩放） ---
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right_scroll.setMinimumWidth(295)
        right_scroll.setMaximumWidth(375)

        right_inner = QWidget()
        right_lay = QVBoxLayout(right_inner)
        right_lay.setContentsMargins(2, 0, 4, 2)
        right_lay.setSpacing(6)

        # 卡片 1：核心三角度对照（视觉第一层级）
        angles_card = QFrame()
        angles_card.setObjectName("CardFrame")
        ang_lay = QVBoxLayout(angles_card)
        ang_lay.setContentsMargins(9, 6, 9, 6)
        ang_lay.setSpacing(5)

        ang_hdr = QLabel("姿态对照 · 俯仰角 (Pitch)")
        ang_hdr.setStyleSheet("color:#93C5FD; font-weight:700; font-size:12px;")
        ang_lay.addWidget(ang_hdr)

        tri_grid = QGridLayout()
        tri_grid.setSpacing(5)

        self.lbl_val_true_pitch, box_true = self._make_angle_tile("真实俯仰", "#F8FAFC", "#1B2638")
        self.lbl_val_true_pitch.setObjectName("VisualImuTruePitch")

        self.lbl_val_acc_pitch, box_acc = self._make_angle_tile("加速度计推算", "#F59E0B", "#261E14")
        self.lbl_val_acc_pitch.setObjectName("VisualImuAccPitch")

        self.lbl_val_est_pitch, box_est = self._make_angle_tile("普通融合", "#22D3EE", "#0E2534")
        self.lbl_val_est_pitch.setObjectName("VisualImuEstPitch")
        self.lbl_est_pitch_title = box_est.findChild(QLabel, "TileTitle")
        if self.lbl_est_pitch_title is not None:
            self.lbl_est_pitch_title.setObjectName("VisualImuEstPitchTitle")

        tri_grid.addWidget(box_true, 0, 0)
        tri_grid.addWidget(box_acc, 0, 1)
        tri_grid.addWidget(box_est, 0, 2)
        ang_lay.addLayout(tri_grid)

        self.lbl_roll_summary = QLabel("横滚 Roll：真实 +0.0° ｜ 加计 +0.0° ｜ 融合 +0.0°")
        self.lbl_roll_summary.setObjectName("VisualImuRollSummary")
        self.lbl_roll_summary.setStyleSheet(
            "font-family:'Consolas','Microsoft YaHei UI',monospace; font-size:11px; color:#94A3B8;"
        )
        ang_lay.addWidget(self.lbl_roll_summary)

        # 自适应参考权重（普通模式清晰标示“未使用”，避免误解）
        trust_row = QHBoxLayout()
        trust_row.setSpacing(6)
        self.lbl_trust_name = QLabel("自适应参考权重")
        self.lbl_trust_name.setObjectName("VisualImuTrustName")
        self.lbl_trust_name.setToolTip("仅自适应互补模式用于动态缩放加速度计参考权重；普通互补采用固定权重")
        self.lbl_trust_name.setStyleSheet("font-size:11px; color:#94A3B8;")
        trust_row.addWidget(self.lbl_trust_name)

        self.bar_trust = QProgressBar()
        self.bar_trust.setObjectName("VisualImuTrustBar")
        self.bar_trust.setRange(0, 100)
        self.bar_trust.setValue(100)
        self.bar_trust.setTextVisible(False)
        self.bar_trust.setFixedHeight(8)
        self.bar_trust.setStyleSheet(
            "QProgressBar { background-color:#0F172A; border:1px solid #26354B; border-radius:4px; }"
            "QProgressBar::chunk { background-color:#10B981; border-radius:3px; }"
        )
        trust_row.addWidget(self.bar_trust, stretch=1)

        self.lbl_trust_val = QLabel("未使用（固定权重）")
        self.lbl_trust_val.setObjectName("VisualImuTrustValue")
        self.lbl_trust_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.lbl_trust_val.setStyleSheet("font-size:11px; color:#94A3B8;")
        trust_row.addWidget(self.lbl_trust_val)
        ang_lay.addLayout(trust_row)

        right_lay.addWidget(angles_card)

        # 卡片 2：陀螺仪历史对照块（本屏默认可见，揭示 2.50s 静止读数背后的历史差异）
        gyro_card = QFrame()
        gyro_card.setObjectName("VisualImuGyroCard")
        gyro_card.setStyleSheet(
            "QFrame#VisualImuGyroCard { background-color:#131E2E; border:1px solid #29415D; border-radius:8px; }"
        )
        gyro_lay = QVBoxLayout(gyro_card)
        gyro_lay.setContentsMargins(9, 6, 9, 6)
        gyro_lay.setSpacing(3)

        gyro_top = QHBoxLayout()
        gyro_top.setSpacing(6)
        gyro_hdr = QLabel("机身刚才转过吗？（陀螺仪）")
        gyro_hdr.setStyleSheet("color:#67E8F9; font-weight:700; font-size:12px; border:none; background:transparent;")
        gyro_top.addWidget(gyro_hdr)
        gyro_top.addStretch(1)

        self.lbl_gyro_now = QLabel("当前 0.0°/s")
        self.lbl_gyro_now.setObjectName("VisualImuGyroNow")
        self.lbl_gyro_now.setStyleSheet(
            "font-family:'Consolas','Cascadia Mono',monospace; font-size:11px; "
            "color:#CBD5E1; border:none; background:transparent;"
        )
        gyro_top.addWidget(self.lbl_gyro_now)

        self.lbl_gyro_peak = QLabel("本段峰值 0.0°/s")
        self.lbl_gyro_peak.setObjectName("VisualImuGyroPeak")
        self.lbl_gyro_peak.setStyleSheet(
            "font-family:'Consolas','Cascadia Mono',monospace; font-size:11px; font-weight:700; "
            "color:#22D3EE; border:none; background:transparent;"
        )
        gyro_top.addWidget(self.lbl_gyro_peak)
        gyro_lay.addLayout(gyro_top)

        self.lbl_gyro_hint = QLabel("")
        self.lbl_gyro_hint.setObjectName("VisualImuGyroHint")
        self.lbl_gyro_hint.setWordWrap(True)
        self.lbl_gyro_hint.setStyleSheet("color:#94A3B8; font-size:11px; border:none; background:transparent;")
        gyro_lay.addWidget(self.lbl_gyro_hint)

        right_lay.addWidget(gyro_card)

        # 卡片 3：滤波器与 3D 视图显隐
        opt_card = QFrame()
        opt_card.setObjectName("CardFrame")
        opt_lay = QVBoxLayout(opt_card)
        opt_lay.setContentsMargins(9, 6, 9, 6)
        opt_lay.setSpacing(5)

        opt_hdr = QLabel("融合算法与视图叠加")
        opt_hdr.setStyleSheet("color:#93C5FD; font-weight:700; font-size:12px;")
        opt_lay.addWidget(opt_hdr)

        flt_row = QHBoxLayout()
        flt_row.setSpacing(6)
        self._filter_group = QButtonGroup(self)
        self._filter_group.setExclusive(True)

        self.btn_filter_basic = QPushButton("普通互补")
        self.btn_filter_basic.setObjectName("VisualImuFilterBasic")
        self.btn_filter_basic.setCheckable(True)
        self.btn_filter_basic.setChecked(True)
        self.btn_filter_basic.setToolTip("固定权重信任加速度计，水平加速时会被“假倾角”逐渐拉偏")

        self.btn_filter_adaptive = QPushButton("自适应互补")
        self.btn_filter_adaptive.setObjectName("VisualImuFilterAdaptive")
        self.btn_filter_adaptive.setCheckable(True)
        self.btn_filter_adaptive.setToolTip("检测到比力模长偏离 1g 时自动降低加计修正相对权重，更多信赖陀螺仪")

        for b in (self.btn_filter_basic, self.btn_filter_adaptive):
            b.setStyleSheet(
                "QPushButton { padding:4px 8px; }"
                "QPushButton:checked { background-color:#0C4A6E; border:1px solid #22D3EE; color:#E0F2FE; }"
            )
            self._filter_group.addButton(b)
            flt_row.addWidget(b, stretch=1)
        opt_lay.addLayout(flt_row)

        chk_row = QHBoxLayout()
        chk_row.setSpacing(10)
        self.chk_show_vectors = QCheckBox("显示受力矢量")
        self.chk_show_vectors.setObjectName("VisualImuShowVectors")
        self.chk_show_vectors.setChecked(True)
        self.chk_show_estimate = QCheckBox("显示估计轮廓")
        self.chk_show_estimate.setObjectName("VisualImuShowEstimate")
        self.chk_show_estimate.setChecked(True)
        chk_row.addWidget(self.chk_show_vectors)
        chk_row.addWidget(self.chk_show_estimate)
        opt_lay.addLayout(chk_row)

        right_lay.addWidget(opt_card)

        # 卡片 4：手动姿态与水平推力
        manual_card = QFrame()
        manual_card.setObjectName("CardFrame")
        man_lay = QVBoxLayout(manual_card)
        man_lay.setContentsMargins(9, 6, 9, 6)
        man_lay.setSpacing(5)

        man_hdr = QLabel("手动操控（拖动即切入手动）")
        man_hdr.setStyleSheet("color:#93C5FD; font-weight:700; font-size:12px;")
        man_lay.addWidget(man_hdr)

        # 俯仰滑块
        pitch_row = QHBoxLayout()
        pitch_row.setSpacing(6)
        lbl_p = QLabel("俯仰")
        lbl_p.setFixedWidth(30)
        self.slider_pitch = QSlider(Qt.Horizontal)
        self.slider_pitch.setObjectName("VisualImuPitchSlider")
        self.slider_pitch.setRange(-int(MAX_MANUAL_ANGLE_DEG * 10), int(MAX_MANUAL_ANGLE_DEG * 10))
        self.slider_pitch.setValue(0)
        self.lbl_pitch_cmd = QLabel("+0.0°")
        self.lbl_pitch_cmd.setObjectName("VisualImuPitchCmd")
        self.lbl_pitch_cmd.setFixedWidth(48)
        self.lbl_pitch_cmd.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.lbl_pitch_cmd.setStyleSheet("font-family:'Consolas',monospace; color:#F8FAFC;")
        pitch_row.addWidget(lbl_p)
        pitch_row.addWidget(self.slider_pitch, stretch=1)
        pitch_row.addWidget(self.lbl_pitch_cmd)
        man_lay.addLayout(pitch_row)

        # 横滚滑块
        roll_row = QHBoxLayout()
        roll_row.setSpacing(6)
        lbl_r = QLabel("横滚")
        lbl_r.setFixedWidth(30)
        self.slider_roll = QSlider(Qt.Horizontal)
        self.slider_roll.setObjectName("VisualImuRollSlider")
        self.slider_roll.setRange(-int(MAX_MANUAL_ANGLE_DEG * 10), int(MAX_MANUAL_ANGLE_DEG * 10))
        self.slider_roll.setValue(0)
        self.lbl_roll_cmd = QLabel("+0.0°")
        self.lbl_roll_cmd.setObjectName("VisualImuRollCmd")
        self.lbl_roll_cmd.setFixedWidth(48)
        self.lbl_roll_cmd.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.lbl_roll_cmd.setStyleSheet("font-family:'Consolas',monospace; color:#F8FAFC;")
        roll_row.addWidget(lbl_r)
        roll_row.addWidget(self.slider_roll, stretch=1)
        roll_row.addWidget(self.lbl_roll_cmd)
        man_lay.addLayout(roll_row)

        # 按住水平推力按钮（松手自动归零滑行）
        push_hint = QLabel("按住施加水平推力（±0.20g），松手自由滑行：")
        push_hint.setObjectName("MutedHint")
        man_lay.addWidget(push_hint)

        push_grid = QGridLayout()
        push_grid.setSpacing(5)
        self.btn_push_fwd = QPushButton("↑ 前推")
        self.btn_push_fwd.setObjectName("VisualImuPushFwd")
        self.btn_push_back = QPushButton("↓ 后推")
        self.btn_push_back.setObjectName("VisualImuPushBack")
        self.btn_push_left = QPushButton("← 左推")
        self.btn_push_left.setObjectName("VisualImuPushLeft")
        self.btn_push_right = QPushButton("→ 右推")
        self.btn_push_right.setObjectName("VisualImuPushRight")

        self._push_button_vectors: dict[QPushButton, tuple[float, float]] = {
            self.btn_push_fwd: (MANUAL_PUSH_G, 0.0),
            self.btn_push_back: (-MANUAL_PUSH_G, 0.0),
            self.btn_push_left: (0.0, -MANUAL_PUSH_G),
            self.btn_push_right: (0.0, MANUAL_PUSH_G),
        }
        for btn in self._push_button_vectors:
            btn.setAutoRepeat(False)
            btn.installEventFilter(self)

        push_grid.addWidget(self.btn_push_fwd, 0, 0)
        push_grid.addWidget(self.btn_push_back, 0, 1)
        push_grid.addWidget(self.btn_push_left, 1, 0)
        push_grid.addWidget(self.btn_push_right, 1, 1)
        man_lay.addLayout(push_grid)

        right_lay.addWidget(manual_card)

        # 卡片 5：可折叠次要传感器详情（默认收起，保持界面清爽克制）
        details_card = QFrame()
        details_card.setObjectName("CardFrame")
        det_lay = QVBoxLayout(details_card)
        det_lay.setContentsMargins(9, 5, 9, 5)
        det_lay.setSpacing(4)

        self.btn_toggle_details = QPushButton("▸ 展开传感器与运动详情")
        self.btn_toggle_details.setObjectName("VisualImuToggleDetails")
        self.btn_toggle_details.setCheckable(True)
        self.btn_toggle_details.setChecked(False)
        self.btn_toggle_details.setStyleSheet(
            "QPushButton { text-align:left; background-color:transparent; border:none; "
            "color:#93C5FD; padding:2px 0; font-weight:600; }"
            "QPushButton:hover { color:#22D3EE; }"
        )
        det_lay.addWidget(self.btn_toggle_details)

        self.details_box = QWidget()
        self.details_box.setObjectName("VisualImuDetailsBox")
        self.details_box.setVisible(False)
        d_lay = QVBoxLayout(self.details_box)
        d_lay.setContentsMargins(0, 2, 0, 2)
        d_lay.setSpacing(4)

        mono_style = "font-family:'Consolas','Cascadia Mono',monospace; font-size:11px; color:#CBD5E1;"
        self.lbl_imu_acc = QLabel("比力 f: (0.00, 0.00, -1.00) g")
        self.lbl_imu_acc.setStyleSheet(mono_style)
        self.lbl_imu_gyro = QLabel("陀螺 g: (0.0, 0.0, 0.0) °/s")
        self.lbl_imu_gyro.setStyleSheet(mono_style)
        self.lbl_motion_acc_vel = QLabel("水平 a: (0.00, 0.00) g | v: (0.00, 0.00) m/s")
        self.lbl_motion_acc_vel.setStyleSheet(mono_style)
        self.lbl_motion_pos = QLabel("位置 p: (0.00, 0.00) m")
        self.lbl_motion_pos.setStyleSheet(mono_style)
        self.lbl_est_compare = QLabel("普通/自适应俯仰: +0.00° / +0.00°")
        self.lbl_est_compare.setStyleSheet(mono_style)

        for lbl in (
            self.lbl_imu_acc,
            self.lbl_imu_gyro,
            self.lbl_motion_acc_vel,
            self.lbl_motion_pos,
            self.lbl_est_compare,
        ):
            lbl.setWordWrap(True)
            d_lay.addWidget(lbl)

        det_lay.addWidget(self.details_box)
        right_lay.addWidget(details_card)

        right_lay.addStretch(1)
        right_scroll.setWidget(right_inner)

        self.main_splitter.addWidget(left_container)
        self.main_splitter.addWidget(right_scroll)
        self.main_splitter.setStretchFactor(0, 72)
        self.main_splitter.setStretchFactor(1, 28)
        self.main_splitter.setSizes([910, 340])

        root.addWidget(self.main_splitter, stretch=1)

    @staticmethod
    def _make_angle_tile(title: str, value_color: str, bg_color: str) -> tuple[QLabel, QFrame]:
        box = QFrame()
        box.setStyleSheet(
            f"background-color:{bg_color}; border:1px solid #26354B; border-radius:6px;"
        )
        lay = QVBoxLayout(box)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(2)

        lbl_title = QLabel(title)
        lbl_title.setObjectName("TileTitle")
        lbl_title.setAlignment(Qt.AlignCenter)
        lbl_title.setStyleSheet("color:#94A3B8; font-size:11px; border:none; background:transparent;")

        lbl_val = QLabel("+0.0°")
        lbl_val.setAlignment(Qt.AlignCenter)
        lbl_val.setStyleSheet(
            f"font-family:'Consolas','Cascadia Mono',monospace; font-size:16px; "
            f"font-weight:700; color:{value_color}; border:none; background:transparent;"
        )

        lay.addWidget(lbl_title)
        lay.addWidget(lbl_val)
        return lbl_val, box

    # ------------------------------------------------------------------
    # 信号连接（快捷键由 MainWindow 按当前页路由，避免焦点停在顶栏时失灵或跨页争抢）
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        # 预设切换（从 t=0 开始播放）
        self.btn_preset_push.clicked.connect(lambda: self.start_preset("push", auto_play=True))
        self.btn_preset_tilt.clicked.connect(lambda: self.start_preset("tilt", auto_play=True))
        self.btn_preset_mixed.clicked.connect(lambda: self.start_preset("mixed", auto_play=True))

        # 2.50s 对照时刻与同刻快切
        self.btn_compare_250.clicked.connect(lambda: self.jump_to_compare_moment())
        self.btn_toggle_compare_pair.clicked.connect(self.toggle_push_tilt_compare)
        self.btn_export_csv.clicked.connect(self.export_csv_dialog)

        # 播放控制
        self.btn_play_pause.clicked.connect(self.toggle_play_pause)
        self.btn_step.clicked.connect(self.step_single)
        self.btn_replay.clicked.connect(self.replay_current_preset)
        self.btn_brake.clicked.connect(self.trigger_brake)
        self.btn_level.clicked.connect(self.level_attitude)
        self.btn_reset.clicked.connect(self.reset_all)

        # 图表轴切换
        self.btn_axis_pitch.clicked.connect(lambda: self._set_plot_axis("pitch"))
        self.btn_axis_roll.clicked.connect(lambda: self._set_plot_axis("roll"))

        # 滤波与显示选项
        self.btn_filter_basic.clicked.connect(lambda: self.set_adaptive_mode(False))
        self.btn_filter_adaptive.clicked.connect(lambda: self.set_adaptive_mode(True))
        self.chk_show_vectors.toggled.connect(self._on_scene_options_changed)
        self.chk_show_estimate.toggled.connect(self._on_scene_options_changed)

        # 手动滑块
        self.slider_pitch.valueChanged.connect(self._on_attitude_slider_changed)
        self.slider_roll.valueChanged.connect(self._on_attitude_slider_changed)

        # 按住推力按钮
        for btn, (ax_g, ay_g) in self._push_button_vectors.items():
            btn.pressed.connect(lambda b=btn, ax=ax_g, ay=ay_g: self._on_push_button_pressed(b, ax, ay))
            btn.released.connect(self._release_push_thrust)

        # 次要详情折叠
        self.btn_toggle_details.toggled.connect(self._on_toggle_details)

        # 3D 场景交互信号
        self.scene.tiltRequested.connect(self._on_scene_tilt_requested)
        self.scene.moveRequested.connect(self._on_scene_move_requested)
        self.scene.brakeRequested.connect(self.trigger_brake)

    # ------------------------------------------------------------------
    # 生命周期、失焦与切页保护
    # ------------------------------------------------------------------

    def _is_effectively_visible(self) -> bool:
        """当前页面是否实际可见且所属窗口未最小化、未处于关闭清理中。"""
        if self._shutting_down or not self.isVisible():
            return False
        win = self.window()
        if win is not None and win.isMinimized():
            return False
        return True

    def _can_run(self) -> bool:
        return self._page_active and self._is_effectively_visible()

    def _cancel_scene_drags(self) -> None:
        cancel_fn = getattr(self.scene, "_cancel_active_drags", None)
        if callable(cancel_fn):
            cancel_fn(emit_zero_move=False)

    def on_page_activated(self) -> None:
        """进入或恢复显示本页面时调用：同步时钟基准，不自动改变暂停状态，保证不偷跑。"""
        if not self._is_effectively_visible():
            self._page_active = False
            self._sync_timer_state()
            return
        was_active = self._page_active
        self._page_active = True
        if not was_active or not self._running:
            self._last_wall_s = time.perf_counter()
            self._accum_s = 0.0
        self._sync_timer_state()
        self._update_play_button_ui()
        self._render_current_frame(force_plot=True)

    def on_page_deactivated(self) -> None:
        """离开或隐藏本页面时调用：立即停止推进并释放推力/拖动，保留当前帧与历史状态。"""
        self._page_active = False
        self._release_push_thrust()
        self._cancel_scene_drags()
        self._manual_ax_g = 0.0
        self._manual_ay_g = 0.0
        self._running = False
        self._timer.stop()
        self._accum_s = 0.0
        self._update_play_button_ui()
        self._render_current_frame(force_plot=True)

    def shutdown(self) -> None:
        """主窗口关闭时清理计时器与交互状态。"""
        self._shutting_down = True
        self._page_active = False
        self._running = False
        self._release_push_thrust()
        self._cancel_scene_drags()
        self._timer.stop()
        self._accum_s = 0.0

    def showEvent(self, event) -> None:  # noqa: ANN001
        super().showEvent(event)
        if self._is_effectively_visible():
            self.on_page_activated()

    def hideEvent(self, event) -> None:  # noqa: ANN001
        if self._page_active or self._running or self._timer.isActive():
            self.on_page_deactivated()
        else:
            self._release_push_thrust()
            self._cancel_scene_drags()
            self._timer.stop()
        super().hideEvent(event)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched in self._push_button_vectors:
            if event.type() in (QEvent.FocusOut, QEvent.WindowDeactivate, QEvent.Hide):
                if self._active_push_btn is watched:
                    self._release_push_thrust()
        return super().eventFilter(watched, event)

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.ActivationChange and not self.isActiveWindow():
            self._release_push_thrust()
        super().changeEvent(event)

    # ------------------------------------------------------------------
    # 核心仿真控制公共 API（供 UI 与自动化测试调用）
    # ------------------------------------------------------------------

    @property
    def is_running(self) -> bool:
        return self._running and self._timer.isActive()

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def preset_name(self) -> str:
        return self._preset_name

    @property
    def adaptive_mode(self) -> bool:
        return self._adaptive

    @property
    def history(self) -> list[ImuFrame]:
        return [frame for frame, _mode_tag in self._history]

    @property
    def history_with_modes(self) -> list[tuple[ImuFrame, str]]:
        return list(self._history)

    def current_frame(self) -> ImuFrame:
        return self.engine.current()

    def current_mode_tag(self) -> str:
        return f"demo:{self._preset_name}" if self._mode == "demo" else "manual"

    def compute_gyro_peak_dps(self) -> float:
        """从当前实际历史缓存帧复算三轴陀螺模长峰值（°/s），不硬编码。"""
        if not self._history:
            return _gyro_mag_dps(self.engine.current())
        return max(_gyro_mag_dps(frame) for frame, _tag in self._history)

    def _reset_scene_trail(self) -> None:
        """兼容调用场景尾迹清理接口，防止不同实验间蓝色轨迹串用。"""
        reset_fn = getattr(self.scene, "reset_trail", None)
        if callable(reset_fn):
            reset_fn()

    def set_running(self, running: bool) -> None:
        want = bool(running) and self._can_run()
        if want == self._running and self._timer.isActive() == want:
            return
        self._running = want
        self._last_wall_s = time.perf_counter()
        self._accum_s = 0.0
        self._sync_timer_state()
        self._update_play_button_ui()
        # 暂停或切换运行态时始终同步曲线，确保最后一帧曲线与读数完全一致
        self._render_current_frame(force_plot=True)

    def toggle_play_pause(self) -> None:
        if (
            not self._running
            and self._mode == "demo"
            and self.engine.current().t_s >= DEMO_DURATION_S - 1e-9
        ):
            # 演示已到末尾时点播放，自动从头重播
            self.start_preset(self._preset_name, auto_play=True)
            return
        self.set_running(not self._running)

    def step_single(self) -> ImuFrame:
        """在暂停态精确推进 1 步（固定 dt = 0.01 s）；演示模式止于 DEMO_DURATION_S，手动模式不限。"""
        if self._running:
            self.set_running(False)
        cur = self.engine.current()
        if self._mode == "demo" and cur.t_s >= DEMO_DURATION_S - 1e-9:
            self._render_current_frame(force_plot=True)
            return cur
        frame = self._step_engine_once()
        self._render_current_frame(force_plot=True)
        return frame

    def start_preset(self, preset_name: str, *, auto_play: bool = True) -> ImuFrame:
        """重置并加载指定确定性预设（从 t = 0.00 s 开始）。"""
        if preset_name not in PRESET_LABELS:
            raise ValueError(f"未知预设: {preset_name}")
        self._release_push_thrust()
        self._preset_name = preset_name
        self._mode = "demo"
        self._manual_roll_deg = 0.0
        self._manual_pitch_deg = 0.0
        self._manual_ax_g = 0.0
        self._manual_ay_g = 0.0
        self._manual_brake = False
        self._sync_preset_buttons()
        self._sync_attitude_sliders(0.0, 0.0)

        self._reset_scene_trail()
        self.engine.reset()
        self._history.clear()
        first = self.engine.current()
        self._history.append((first, self.current_mode_tag()))
        self._accum_s = 0.0
        self._last_wall_s = time.perf_counter()

        self._running = bool(auto_play) and self._can_run()
        self._sync_timer_state()
        self._update_play_button_ui()
        self._render_current_frame(force_plot=True)
        return first

    def replay_current_preset(self) -> ImuFrame:
        """从头重播当前预设。"""
        return self.start_preset(self._preset_name, auto_play=True)

    def jump_to_compare_moment(
        self,
        *,
        preset_name: str | None = None,
        target_t_s: float = COMPARE_TIME_S,
    ) -> ImuFrame:
        """确定性重放预设到指定对照时刻（默认 2.50 s）并暂停定格，重建该实验对应轨迹且不串线。"""
        name = preset_name if preset_name is not None else self._preset_name
        if name not in PRESET_LABELS:
            name = "push"
        self._release_push_thrust()
        self._preset_name = name
        self._mode = "demo"
        self._manual_brake = False
        self._manual_ax_g = 0.0
        self._manual_ay_g = 0.0
        self._sync_preset_buttons()

        self._reset_scene_trail()
        self.engine.reset()
        self._history.clear()
        mode_tag = self.current_mode_tag()
        first = self.engine.current()
        self._history.append((first, mode_tag))
        self.scene.set_frame(first)

        clamped_t = min(max(float(target_t_s), 0.0), DEMO_DURATION_S)
        steps = max(0, int(round(clamped_t / self.dt)))
        for _ in range(steps):
            t_step = self.engine.current().t_s
            r_cmd, p_cmd, ax_cmd, ay_cmd, brk = demo_command(name, t_step)
            frame = self.engine.step(r_cmd, p_cmd, ax_cmd, ay_cmd, brake=brk)
            self._history.append((frame, mode_tag))
            self.scene.set_frame(frame)

        cur = self.engine.current()
        self._manual_roll_deg = cur.roll_deg
        self._manual_pitch_deg = cur.pitch_deg
        self._sync_attitude_sliders(cur.roll_deg, cur.pitch_deg)

        self._running = False
        self._accum_s = 0.0
        self._last_wall_s = time.perf_counter()
        self._update_play_button_ui()
        self._sync_timer_state()
        self._render_current_frame(force_plot=True)
        return cur

    def toggle_push_tilt_compare(self) -> ImuFrame:
        """在“水平前推 @ 2.50s”与“原地抬头 @ 2.50s”之间一键同刻切换定格。"""
        next_preset = "tilt" if self._preset_name == "push" else "push"
        return self.jump_to_compare_moment(preset_name=next_preset, target_t_s=COMPARE_TIME_S)

    def set_adaptive_mode(self, adaptive: bool) -> None:
        self._adaptive = bool(adaptive)
        self.btn_filter_adaptive.setChecked(self._adaptive)
        self.btn_filter_basic.setChecked(not self._adaptive)
        self._apply_scene_options()
        self._render_current_frame(force_plot=True)

    def trigger_brake(self) -> None:
        """切入手动模式并施加刹车（清零水平推力）。"""
        self._enter_manual_mode()
        self._release_push_thrust()
        self._manual_ax_g = 0.0
        self._manual_ay_g = 0.0
        self._manual_brake = True
        if not self._running:
            self.set_running(True)
        else:
            self._render_current_frame(force_plot=True)

    def level_attitude(self) -> None:
        """手动姿态回平（目标横滚与俯仰归零）。"""
        self._enter_manual_mode()
        self._manual_roll_deg = 0.0
        self._manual_pitch_deg = 0.0
        self._sync_attitude_sliders(0.0, 0.0)
        if not self._running:
            self.set_running(True)
        else:
            self._render_current_frame(force_plot=True)

    def reset_all(self) -> ImuFrame:
        """重置虚拟四轴至初始水平静止状态并暂停，清空历史缓存与尾迹。"""
        self._release_push_thrust()
        self._mode = "manual"
        self._manual_roll_deg = 0.0
        self._manual_pitch_deg = 0.0
        self._manual_ax_g = 0.0
        self._manual_ay_g = 0.0
        self._manual_brake = False
        self._sync_attitude_sliders(0.0, 0.0)

        self._reset_scene_trail()
        self.engine.reset()
        self._history.clear()
        frame = self.engine.current()
        self._history.append((frame, "manual"))

        self._running = False
        self._accum_s = 0.0
        self._last_wall_s = time.perf_counter()
        self._update_play_button_ui()
        self._sync_timer_state()
        self._render_current_frame(force_plot=True)
        return frame

    def export_csv(self, file_path: Path | str) -> int:
        """将当前缓存中的纯仿真帧数据导出为 CSV，每行 mode 以采集时刻为准，返回写入行数。"""
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = list(self._history)
        if not rows:
            rows = [(self.engine.current(), self.current_mode_tag())]

        with path.open("w", encoding="utf-8", newline="") as fp:
            writer = csv.writer(fp)
            writer.writerow(CSV_COLUMNS)
            for f, mode_tag in rows:
                writer.writerow(
                    [
                        "pure_simulation",
                        mode_tag,
                        f"{f.t_s:.4f}",
                        f"{f.roll_deg:.6f}",
                        f"{f.pitch_deg:.6f}",
                        f"{f.x_m:.6f}",
                        f"{f.y_m:.6f}",
                        f"{f.vx_ms:.6f}",
                        f"{f.vy_ms:.6f}",
                        f"{f.ax_g:.6f}",
                        f"{f.ay_g:.6f}",
                        f"{f.fx_g:.6f}",
                        f"{f.fy_g:.6f}",
                        f"{f.fz_g:.6f}",
                        f"{f.gx_dps:.6f}",
                        f"{f.gy_dps:.6f}",
                        f"{f.gz_dps:.6f}",
                        f"{f.acc_roll_deg:.6f}",
                        f"{f.acc_pitch_deg:.6f}",
                        f"{f.est_roll_deg:.6f}",
                        f"{f.est_pitch_deg:.6f}",
                        f"{f.adaptive_roll_deg:.6f}",
                        f"{f.adaptive_pitch_deg:.6f}",
                        f"{f.trust:.6f}",
                    ]
                )
        return len(rows)

    def export_csv_dialog(self) -> None:
        default_dir = Path(__file__).resolve().parent.parent / "exports"
        default_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_file = default_dir / f"visual_imu_{self._preset_name}_{stamp}.csv"

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "导出传感器 3D 纯仿真数据 (CSV)",
            str(default_file),
            "CSV 文件 (*.csv)",
        )
        if not file_path:
            return
        try:
            count = self.export_csv(file_path)
        except OSError as exc:
            QMessageBox.warning(self, "导出失败", f"无法写入 CSV 文件：\n{exc}")
            return
        QMessageBox.information(
            self,
            "导出成功",
            f"已导出 {count} 帧纯仿真数据（含真值、IMU 读数与滤波估计）：\n{file_path}",
        )

    # ------------------------------------------------------------------
    # 内部槽函数与时钟推进
    # ------------------------------------------------------------------

    def _sync_timer_state(self) -> None:
        if self._running and self._can_run():
            if not self._timer.isActive():
                self._last_wall_s = time.perf_counter()
                self._timer.start()
        else:
            self._running = False
            if self._timer.isActive():
                self._timer.stop()

    def _on_tick(self) -> None:
        if not self._running or not self._can_run():
            was_running = self._running
            self._running = False
            self._timer.stop()
            if was_running:
                self._update_play_button_ui()
                self._render_current_frame(force_plot=True)
            return

        now = time.perf_counter()
        real_dt = min(max(now - self._last_wall_s, 0.0), MAX_REAL_DT_CLAMP_S)
        self._last_wall_s = now
        self._accum_s += real_dt

        steps = 0
        while self._accum_s >= self.dt and self._running:
            self._accum_s -= self.dt
            cur = self.engine.current()
            if self._mode == "demo" and cur.t_s >= DEMO_DURATION_S - 1e-9:
                self._running = False
                self._accum_s = 0.0
                self._update_play_button_ui()
                self._timer.stop()
                break
            frame = self._step_engine_once()
            steps += 1
            if self._mode == "demo" and frame.t_s >= DEMO_DURATION_S - 1e-9:
                self._running = False
                self._accum_s = 0.0
                self._update_play_button_ui()
                self._timer.stop()
                break

        if steps > 0 or not self._running:
            self._render_tick_count += 1
            self._render_current_frame(force_plot=(self._render_tick_count % 2 == 0 or not self._running))

    def _step_engine_once(self) -> ImuFrame:
        cur = self.engine.current()
        if self._mode == "demo":
            if cur.t_s >= DEMO_DURATION_S - 1e-9:
                return cur
            r_cmd, p_cmd, ax_cmd, ay_cmd, brk = demo_command(self._preset_name, cur.t_s)
            frame = self.engine.step(r_cmd, p_cmd, ax_cmd, ay_cmd, brake=brk)
            self._manual_roll_deg = frame.roll_deg
            self._manual_pitch_deg = frame.pitch_deg
            self._history.append((frame, f"demo:{self._preset_name}"))
        else:
            frame = self.engine.step(
                self._manual_roll_deg,
                self._manual_pitch_deg,
                self._manual_ax_g,
                self._manual_ay_g,
                brake=self._manual_brake,
            )
            if self._manual_brake and math.hypot(frame.vx_ms, frame.vy_ms) < 1e-3:
                self._manual_brake = False
            self._history.append((frame, "manual"))
        return frame

    def _enter_manual_mode(self) -> None:
        if self._mode != "manual":
            cur = self.engine.current()
            self._mode = "manual"
            self._manual_roll_deg = float(np.clip(cur.roll_deg, -MAX_MANUAL_ANGLE_DEG, MAX_MANUAL_ANGLE_DEG))
            self._manual_pitch_deg = float(np.clip(cur.pitch_deg, -MAX_MANUAL_ANGLE_DEG, MAX_MANUAL_ANGLE_DEG))
            self._sync_attitude_sliders(self._manual_roll_deg, self._manual_pitch_deg)

    def _on_scene_tilt_requested(self, roll_deg: float, pitch_deg: float) -> None:
        self._enter_manual_mode()
        self._manual_roll_deg = float(np.clip(roll_deg, -MAX_MANUAL_ANGLE_DEG, MAX_MANUAL_ANGLE_DEG))
        self._manual_pitch_deg = float(np.clip(pitch_deg, -MAX_MANUAL_ANGLE_DEG, MAX_MANUAL_ANGLE_DEG))
        self._sync_attitude_sliders(self._manual_roll_deg, self._manual_pitch_deg)
        if not self._running:
            self.set_running(True)

    def _on_scene_move_requested(self, ax_g: float, ay_g: float) -> None:
        is_zero = abs(ax_g) < 1e-9 and abs(ay_g) < 1e-9
        if is_zero:
            # 松开右键归零：不强行唤醒暂停态
            self._manual_ax_g = 0.0
            self._manual_ay_g = 0.0
            return
        self._enter_manual_mode()
        self._manual_brake = False
        self._manual_ax_g = float(ax_g)
        self._manual_ay_g = float(ay_g)
        if not self._running:
            self.set_running(True)

    def _on_attitude_slider_changed(self, _value: int) -> None:
        if self._syncing_controls:
            return
        self._enter_manual_mode()
        self._manual_pitch_deg = self.slider_pitch.value() / 10.0
        self._manual_roll_deg = self.slider_roll.value() / 10.0
        self.lbl_pitch_cmd.setText(f"{self._manual_pitch_deg:+.1f}°")
        self.lbl_roll_cmd.setText(f"{self._manual_roll_deg:+.1f}°")
        if not self._running:
            self.set_running(True)

    def _on_push_button_pressed(self, btn: QPushButton, ax_g: float, ay_g: float) -> None:
        self._enter_manual_mode()
        self._active_push_btn = btn
        self._manual_brake = False
        self._manual_ax_g = ax_g
        self._manual_ay_g = ay_g
        if not self._running:
            self.set_running(True)

    def _release_push_thrust(self) -> None:
        if self._active_push_btn is not None:
            self._active_push_btn.setDown(False)
            self._active_push_btn = None
        self._manual_ax_g = 0.0
        self._manual_ay_g = 0.0

    def _on_scene_options_changed(self, _checked: bool) -> None:
        self._show_vectors = self.chk_show_vectors.isChecked()
        self._show_estimate = self.chk_show_estimate.isChecked()
        self._apply_scene_options()

    def _apply_scene_options(self) -> None:
        self.scene.set_options(
            show_vectors=self._show_vectors,
            show_estimate=self._show_estimate,
            adaptive=self._adaptive,
        )

    def _set_plot_axis(self, axis: str) -> None:
        self._plot_axis = "roll" if axis == "roll" else "pitch"
        self.lbl_plot_title.setText(
            "横滚角实时对比 (°)" if self._plot_axis == "roll" else "俯仰角实时对比 (°)"
        )
        self._update_plot()

    def _on_toggle_details(self, expanded: bool) -> None:
        self.details_box.setVisible(expanded)
        self.btn_toggle_details.setText(
            "▾ 收起传感器与运动详情" if expanded else "▸ 展开传感器与运动详情"
        )

    # ------------------------------------------------------------------
    # 视图刷新
    # ------------------------------------------------------------------

    def _sync_preset_buttons(self) -> None:
        btn = self._preset_buttons.get(self._preset_name)
        if btn is not None:
            btn.setChecked(True)

    def _sync_attitude_sliders(self, roll_deg: float, pitch_deg: float) -> None:
        self._syncing_controls = True
        try:
            p_clamped = float(np.clip(pitch_deg, -MAX_MANUAL_ANGLE_DEG, MAX_MANUAL_ANGLE_DEG))
            r_clamped = float(np.clip(roll_deg, -MAX_MANUAL_ANGLE_DEG, MAX_MANUAL_ANGLE_DEG))
            self.slider_pitch.setValue(int(round(p_clamped * 10.0)))
            self.slider_roll.setValue(int(round(r_clamped * 10.0)))
            self.lbl_pitch_cmd.setText(f"{p_clamped:+.1f}°")
            self.lbl_roll_cmd.setText(f"{r_clamped:+.1f}°")
        finally:
            self._syncing_controls = False

    def _update_play_button_ui(self) -> None:
        if self.is_running:
            self.btn_play_pause.setText("⏸ 暂停 (Space)")
            self.btn_play_pause.setStyleSheet(
                "QPushButton { background-color:#B45309; color:#FFFFFF; border:1px solid #F59E0B; }"
                "QPushButton:hover { background-color:#D97706; }"
            )
        else:
            self.btn_play_pause.setText("▶ 播放 (Space)")
            self.btn_play_pause.setStyleSheet(
                "QPushButton { background-color:#0284C7; color:#FFFFFF; border:1px solid #22D3EE; }"
                "QPushButton:hover { background-color:#0EA5E9; }"
            )

    def _build_guide_message(self, f: ImuFrame) -> str:
        est_p = f.adaptive_pitch_deg if self._adaptive else f.est_pitch_deg
        est_r = f.adaptive_roll_deg if self._adaptive else f.est_roll_deg
        flt_name = "自适应互补" if self._adaptive else "普通互补"
        acc_err_p = abs(f.acc_pitch_deg - f.pitch_deg)
        acc_err_r = abs(f.acc_roll_deg - f.roll_deg)
        horiz_g = math.hypot(f.ax_g, f.ay_g)
        speed_ms = math.hypot(f.vx_ms, f.vy_ms)
        has_ax = abs(f.ax_g) > 0.05
        has_ay = abs(f.ay_g) > 0.05
        # 判断是否处于减速刹车阶段（加速度与速度反向）
        is_braking = horiz_g > 0.05 and (
            (f.ax_g * f.vx_ms + f.ay_g * f.vy_ms) < -0.01
            or (self._mode == "demo" and self._preset_name == "push" and f.ax_g < -0.05)
        )

        if is_braking:
            if has_ay and not has_ax:
                return (
                    f"【横向减速刹车】反向减速（ay={f.ay_g:+.2f}g）使横滚加计出现反向误差"
                    f"（横滚推算 {f.acc_roll_deg:+.1f}°，真实 {f.roll_deg:+.1f}°）；{flt_name}横滚当前估计 {est_r:+.1f}°。"
                )
            if has_ax and has_ay:
                return (
                    f"【双轴减速刹车】减速（ax={f.ax_g:+.2f}g, ay={f.ay_g:+.2f}g）使俯仰与横滚加计均出现反向误差"
                    f"（俯仰推算 {f.acc_pitch_deg:+.1f}°、横滚推算 {f.acc_roll_deg:+.1f}°）。"
                )
            return (
                f"【减速刹车】反向减速（ax={f.ax_g:+.2f}g）使加速度计出现反向假倾角误差"
                f"（俯仰推算 {f.acc_pitch_deg:+.1f}°，真实 {f.pitch_deg:+.1f}°）；{flt_name}当前估计 {est_p:+.1f}°。"
            )
        if self._mode == "demo" and self._preset_name == "push" and horiz_g > 0.05:
            if self._adaptive:
                return (
                    f"机身水平（{f.pitch_deg:+.1f}°），加速度计推算 {f.acc_pitch_deg:+.1f}°；"
                    f"自适应参考权重降至 {f.trust * 100:.0f}%，当前估计 {est_p:+.1f}°（长时加速仍可能漂移）。"
                )
            return (
                f"机身水平（{f.pitch_deg:+.1f}°），加速度计却推算出 {f.acc_pitch_deg:+.1f}°。"
                "点「自适应互补」看估计怎样变，再按 T 对比真抬头。"
            )
        if self._mode == "demo" and self._preset_name == "tilt" and abs(f.pitch_deg) > 2.0:
            return (
                f"【原地抬头】真实俯仰 {f.pitch_deg:+.1f}°、无水平加速，"
                f"加计推算 {f.acc_pitch_deg:+.1f}° 与{flt_name}当前估计 {est_p:+.1f}° 一致；留意右侧转动历史峰值。"
            )
        if horiz_g > 0.05 and (acc_err_p > 3.0 or acc_err_r > 3.0):
            if has_ay and not has_ax:
                return (
                    f"横向加速（ay={f.ay_g:+.2f}g）让横滚加计误判为 {f.acc_roll_deg:+.1f}°（真实 {f.roll_deg:+.1f}°），"
                    "请观察横滚读数或切换下方横滚曲线。"
                )
            if has_ax and has_ay:
                return (
                    f"双轴水平加速（ax={f.ax_g:+.2f}g, ay={f.ay_g:+.2f}g）同时干扰俯仰与横滚加计"
                    f"（俯仰 {f.acc_pitch_deg:+.1f}°、横滚 {f.acc_roll_deg:+.1f}°），松手滑行后将恢复准确。"
                )
            return (
                f"水平加速（ax={f.ax_g:+.2f}g）让俯仰加计误判为 {f.acc_pitch_deg:+.1f}°（真实 {f.pitch_deg:+.1f}°）；"
                "松手匀速滑行后加速度归零，推算将恢复准确。"
            )
        if speed_ms > 0.05 and horiz_g < 0.02:
            return (
                f"匀速滑行中（速度 {speed_ms:.2f} m/s，水平加速度≈0）："
                "只要不加速也不刹车，加速度计就不会被平移速度欺骗。"
            )
        return (
            "左键拖动倾斜机身，右键拖动水平推力（松手滑行），或按 T 在 2.50s 对比前推与真抬头。"
        )

    def _build_gyro_hint(self, now_dps: float, peak_dps: float) -> str:
        if peak_dps < 0.5:
            return "本段几乎没有转动。直线加速也能让加速度计误判抬头。"
        if now_dps < 1.0:
            return "现在几乎不转，刚才转过。要看前面的记录。"
        return "机身正在转动，累积角速度可以估算姿态变化。"

    def _render_current_frame(self, *, force_plot: bool) -> None:
        f = self.engine.current()

        # 1. 更新 3D 场景（只读消费，不推进物理）
        self._apply_scene_options()
        self.scene.set_frame(f)

        # 2. 更新顶部时间与状态
        mode_str = PRESET_LABELS.get(self._preset_name, "演示") if self._mode == "demo" else "手动"
        state_str = "运行中" if self.is_running else "已暂停"
        self.lbl_time_badge.setText(f"{mode_str} · t = {f.t_s:5.2f} s · {state_str}")

        # 3. 更新核心三角度卡片
        est_pitch = f.adaptive_pitch_deg if self._adaptive else f.est_pitch_deg
        est_roll = f.adaptive_roll_deg if self._adaptive else f.est_roll_deg
        self.lbl_val_true_pitch.setText(f"{f.pitch_deg:+.1f}°")
        self.lbl_val_acc_pitch.setText(f"{f.acc_pitch_deg:+.1f}°")
        self.lbl_val_est_pitch.setText(f"{est_pitch:+.1f}°")
        if self.lbl_est_pitch_title is not None:
            self.lbl_est_pitch_title.setText("自适应融合" if self._adaptive else "普通融合")

        self.lbl_roll_summary.setText(
            f"横滚 Roll：真实 {f.roll_deg:+.1f}° ｜ 加计 {f.acc_roll_deg:+.1f}° ｜ 融合 {est_roll:+.1f}°"
        )

        # 4. 更新自适应加计相对权重（普通模式清晰标示“未使用”，仅自适应模式显示动态进度条）
        trust_pct = int(round(max(0.0, min(1.0, f.trust)) * 100.0))
        if self._adaptive:
            self.bar_trust.setVisible(True)
            self.bar_trust.setValue(trust_pct)
            self.lbl_trust_val.setText(f"{trust_pct}%")
            if trust_pct >= 70:
                bar_color = "#10B981"
            elif trust_pct >= 30:
                bar_color = "#F59E0B"
            else:
                bar_color = "#EF4444"
            self.bar_trust.setStyleSheet(
                "QProgressBar { background-color:#0F172A; border:1px solid #26354B; border-radius:4px; }"
                f"QProgressBar::chunk {{ background-color:{bar_color}; border-radius:3px; }}"
            )
            self.lbl_trust_val.setStyleSheet(
                f"font-family:'Consolas',monospace; font-size:11px; font-weight:700; color:{bar_color};"
            )
        else:
            self.bar_trust.setVisible(False)
            self.lbl_trust_val.setText("未使用（普通模式固定权重）")
            self.lbl_trust_val.setStyleSheet("font-size:11px; color:#94A3B8;")

        # 5. 更新“陀螺仪刚才转过吗？”实时对照块（峰值严格从实际缓存帧复算）
        gyro_now = _gyro_mag_dps(f)
        gyro_peak = self.compute_gyro_peak_dps()
        self.lbl_gyro_now.setText(f"当前 {gyro_now:.1f}°/s")
        self.lbl_gyro_peak.setText(f"本段峰值 {gyro_peak:.1f}°/s")
        peak_color = "#22D3EE" if gyro_peak >= 5.0 else "#94A3B8"
        self.lbl_gyro_peak.setStyleSheet(
            f"font-family:'Consolas','Cascadia Mono',monospace; font-size:11px; font-weight:700; "
            f"color:{peak_color}; border:none; background:transparent;"
        )
        self.lbl_gyro_hint.setText(self._build_gyro_hint(gyro_now, gyro_peak))

        # 6. 更新动态新手引导
        self.lbl_guide.setText(self._build_guide_message(f))

        # 7. 更新折叠详情数值
        self.lbl_imu_acc.setText(f"比力 f: ({f.fx_g:+.2f}, {f.fy_g:+.2f}, {f.fz_g:+.2f}) g")
        self.lbl_imu_gyro.setText(f"陀螺 g: ({f.gx_dps:+.1f}, {f.gy_dps:+.1f}, {f.gz_dps:+.1f}) °/s")
        self.lbl_motion_acc_vel.setText(
            f"水平 a: ({f.ax_g:+.2f}, {f.ay_g:+.2f}) g | v: ({f.vx_ms:+.2f}, {f.vy_ms:+.2f}) m/s"
        )
        self.lbl_motion_pos.setText(f"位置 p: ({f.x_m:+.2f}, {f.y_m:+.2f}) m")
        self.lbl_est_compare.setText(
            f"俯仰 普通/自适应: {f.est_pitch_deg:+.2f}° / {f.adaptive_pitch_deg:+.2f}°"
        )

        # 8. 更新短动态对比曲线
        if force_plot:
            self._update_plot()

    def _update_plot(self) -> None:
        if not self._history:
            self._curve_true.setData([], [])
            self._curve_acc.setData([], [])
            self._curve_est.setData([], [])
            return

        frames = [fr for fr, _tag in self._history]
        t_end = frames[-1].t_s
        t_min = max(0.0, t_end - PLOT_WINDOW_S)
        vis = [fr for fr in frames if fr.t_s >= t_min - 1e-9]
        if not vis:
            vis = [frames[-1]]

        ts = np.fromiter((fr.t_s for fr in vis), dtype=float, count=len(vis))
        if self._plot_axis == "roll":
            y_true = np.fromiter((fr.roll_deg for fr in vis), dtype=float, count=len(vis))
            y_acc = np.fromiter((fr.acc_roll_deg for fr in vis), dtype=float, count=len(vis))
            y_est = np.fromiter(
                (fr.adaptive_roll_deg if self._adaptive else fr.est_roll_deg for fr in vis),
                dtype=float,
                count=len(vis),
            )
        else:
            y_true = np.fromiter((fr.pitch_deg for fr in vis), dtype=float, count=len(vis))
            y_acc = np.fromiter((fr.acc_pitch_deg for fr in vis), dtype=float, count=len(vis))
            y_est = np.fromiter(
                (fr.adaptive_pitch_deg if self._adaptive else fr.est_pitch_deg for fr in vis),
                dtype=float,
                count=len(vis),
            )

        self._curve_true.setData(ts, y_true)
        self._curve_acc.setData(ts, y_acc)
        self._curve_est.setData(ts, y_est)

        x_hi = max(PLOT_WINDOW_S, t_end + 0.15)
        x_lo = max(0.0, x_hi - PLOT_WINDOW_S)
        self.plot_widget.setXRange(x_lo, x_hi, padding=0.0)

        y_all_min = float(min(np.min(y_true), np.min(y_acc), np.min(y_est), -15.0))
        y_all_max = float(max(np.max(y_true), np.max(y_acc), np.max(y_est), 15.0))
        pad = max(2.0, (y_all_max - y_all_min) * 0.12)
        self.plot_widget.setYRange(y_all_min - pad, y_all_max + pad, padding=0.0)

        est_label = "自适应融合" if self._adaptive else "普通融合"
        self.lbl_plot_legend.setText(
            f"<span style='color:#F8FAFC;'>━━ 真实</span> &nbsp; "
            f"<span style='color:#F59E0B;'>╌╌ 加速度计推算</span> &nbsp; "
            f"<span style='color:#22D3EE;'>━━ {est_label}</span>"
        )
