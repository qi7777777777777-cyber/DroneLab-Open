"""
Palm Quad Lab V0.9「部件图鉴」独立工作页。

布局：
- 顶条：纯离线认知科普边界提示 + 分类筛选（全部 14 / 核心 8 / 选配 6）+ 上/下一个巡览
- 主体三栏 QSplitter（适配 1366×768 及紧凑屏幕）：
  - 左栏：可滚动部件目录列表（核心 / 选配徽章标识）
  - 中栏：自绘可点击掌心四轴顶视示意图（编号引线 + 中心分层电子栈 + 选配虚线示意）
  - 右栏：可滚动中文详解区（位置、作用、通俗类比、关键参数名称/单位/通俗意义、项目计划提示）
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from parts_atlas_3d_data import get_parts_3d_map
from parts_atlas_data import ATLAS_DISCLAIMER, QuadPartInfo, build_parts_catalog
from widgets.parts_atlas_3d_view import PartsAtlas3DView
from widgets.parts_atlas_canvas import PartsAtlasCanvas
from widgets.rotor_calc_window import RotorCalcWindow


class PartsAtlasPage(QWidget):
    """V1.0 掌心四轴部件认知图鉴与三维交互式部件实验室工作页（纯离线科普 UI）。"""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        force_3d_fallback_reason: str | None = None,
        quiz_seed: int | None = None,
    ) -> None:
        super().__init__(parent)
        self._parts: tuple[QuadPartInfo, ...] = build_parts_catalog()
        self._parts_by_id: dict[str, QuadPartInfo] = {p.part_id: p for p in self._parts}
        self._meta_3d = get_parts_3d_map()
        self._filter_mode: str = "all"
        self._view_mode: str = "3d"
        self._selected_id: str = "fc"
        self._syncing: bool = False
        self._force_3d_fallback_reason: str | None = force_3d_fallback_reason
        self._quiz_seed: int | None = quiz_seed
        self._rotor_calc_window: RotorCalcWindow | None = None

        self._build_ui()
        self._connect_signals()
        self._populate_list()
        if self.view_3d.is_available:
            self.set_view_mode("3d")
        else:
            self._handle_3d_fallback(self.view_3d.init_error or "三维引擎不可用")
        self.select_part("fc")

    # ------------------------------------------------------------------
    # UI 构建
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(8)

        # --- 1. 顶部声明与筛选控制条 ---
        top_bar = QFrame()
        top_bar.setObjectName("CardFrame")
        top_lay = QHBoxLayout(top_bar)
        top_lay.setContentsMargins(10, 6, 10, 6)
        top_lay.setSpacing(8)

        badge = QLabel("V1.0 离线科普 · 示意")
        badge.setStyleSheet(
            "background-color:#0C4A6E; color:#7DD3FC; border:1px solid #0EA5E9; "
            "border-radius:10px; padding:2px 9px; font-size:11px; font-weight:700;"
        )
        badge.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        top_lay.addWidget(badge)

        # 显眼的 2D / 3D 视图切换按钮组
        view_switch = QFrame()
        view_switch.setStyleSheet(
            "QFrame { background-color:#0F172A; border:1px solid #0EA5E9; border-radius:6px; }"
        )
        vs_lay = QHBoxLayout(view_switch)
        vs_lay.setContentsMargins(2, 2, 2, 2)
        vs_lay.setSpacing(2)

        self._view_mode_group = QButtonGroup(self)
        self._view_mode_group.setExclusive(True)

        self.btn_mode_3d = QPushButton("🧊 3D 实验室")
        self.btn_mode_2d = QPushButton("🗺 2D 图鉴")
        for btn, vmode in ((self.btn_mode_3d, "3d"), (self.btn_mode_2d, "2d")):
            btn.setCheckable(True)
            btn.setFixedHeight(24)
            btn.setProperty("view_mode", vmode)
            btn.setStyleSheet(
                "QPushButton { background-color:transparent; color:#CBD5E1; border:none; "
                "border-radius:4px; padding:2px 9px; font-size:11px; font-weight:700; }"
                "QPushButton:checked { background-color:#0284C7; color:#F8FAFC; }"
                "QPushButton:disabled { color:#64748B; }"
            )
            self._view_mode_group.addButton(btn)
            vs_lay.addWidget(btn)
        self.btn_mode_3d.setToolTip("切换到 V1.0 三维交互式部件实验室（旋转/爆炸/隔离/透明/装配演示/测验）")
        self.btn_mode_2d.setToolTip("切换到 V0.9 二维掌心四轴顶视编号图鉴")
        top_lay.addWidget(view_switch)

        self.btn_open_rotor_calc = QPushButton("🌀 旋翼计算")
        self.btn_open_rotor_calc.setFixedHeight(26)
        self.btn_open_rotor_calc.setToolTip(
            "打开独立非模态窗口：Palm Quad Lab 旋翼计算（含 V1.1 四桨静态推力与 V1.2 双方案理想悬停功率对比，纯离线教学）"
        )
        self.btn_open_rotor_calc.setStyleSheet(
            "QPushButton { background-color:#065F46; color:#ECFDF5; border:1px solid #10B981; "
            "border-radius:6px; padding:2px 11px; font-size:11px; font-weight:700; }"
            "QPushButton:hover { background-color:#047857; border-color:#34D399; }"
            "QPushButton:pressed { background-color:#064E3B; }"
        )
        top_lay.addWidget(self.btn_open_rotor_calc)

        self.lbl_disclaimer = QLabel(ATLAS_DISCLAIMER)
        self.lbl_disclaimer.setWordWrap(True)
        self.lbl_disclaimer.setStyleSheet("color:#94A3B8; font-size:11px; background:transparent;")
        self.lbl_disclaimer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        top_lay.addWidget(self.lbl_disclaimer, stretch=1)

        # 过滤按钮组
        self._filter_group = QButtonGroup(self)
        self._filter_group.setExclusive(True)

        self.btn_filter_all = QPushButton("全部 (14)")
        self.btn_filter_core = QPushButton("核心 (8)")
        self.btn_filter_opt = QPushButton("选配 (6)")
        for btn, mode in (
            (self.btn_filter_all, "all"),
            (self.btn_filter_core, "core"),
            (self.btn_filter_opt, "optional"),
        ):
            btn.setObjectName("ModeButton")
            btn.setCheckable(True)
            btn.setProperty("filter_mode", mode)
            btn.setFixedHeight(26)
            self._filter_group.addButton(btn)
            top_lay.addWidget(btn)
        self.btn_filter_all.setChecked(True)

        self.btn_prev = QPushButton("◀ 上一项")
        self.btn_prev.setFixedHeight(26)
        self.btn_prev.setToolTip("切换到列表中的上一个部件")
        top_lay.addWidget(self.btn_prev)

        self.btn_next = QPushButton("下一项 ▶")
        self.btn_next.setFixedHeight(26)
        self.btn_next.setToolTip("切换到列表中的下一个部件")
        top_lay.addWidget(self.btn_next)

        root.addWidget(top_bar)

        # --- 2. 主体三栏水平分隔器 ---
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        # 左栏：部件目录列表
        list_card = QFrame()
        list_card.setObjectName("CardFrame")
        list_card.setMinimumWidth(180)
        list_lay = QVBoxLayout(list_card)
        list_lay.setContentsMargins(8, 8, 8, 8)
        list_lay.setSpacing(6)

        list_hdr = QHBoxLayout()
        list_title = QLabel("部件目录")
        list_title.setStyleSheet("font-size:13px; font-weight:700; color:#E2E8F0; background:transparent;")
        self.lbl_list_count = QLabel("14 项")
        self.lbl_list_count.setStyleSheet("font-size:11px; color:#94A3B8; background:transparent;")
        list_hdr.addWidget(list_title)
        list_hdr.addStretch(1)
        list_hdr.addWidget(self.lbl_list_count)
        list_lay.addLayout(list_hdr)

        self.part_list = QListWidget()
        self.part_list.setUniformItemSizes(True)
        list_lay.addWidget(self.part_list, stretch=1)

        list_tip = QLabel("提示：点击目录或示意图上的部件/编号，右侧同步显示详解。")
        list_tip.setWordWrap(True)
        list_tip.setStyleSheet("font-size:11px; color:#64748B; background:transparent;")
        list_lay.addWidget(list_tip)

        # 中栏：2D 图鉴与 3D 交互实验室堆栈（3D 不可用时自动退回 2D）
        canvas_card = QFrame()
        canvas_card.setObjectName("CardFrame")
        canvas_lay = QVBoxLayout(canvas_card)
        canvas_lay.setContentsMargins(4, 4, 4, 4)
        canvas_lay.setSpacing(4)

        self.lbl_fallback_banner = QLabel("")
        self.lbl_fallback_banner.setWordWrap(True)
        self.lbl_fallback_banner.setVisible(False)
        self.lbl_fallback_banner.setStyleSheet(
            "background-color:#451A03; color:#FDE68A; border:1px solid #D97706; "
            "border-radius:5px; padding:5px 8px; font-size:11px;"
        )
        canvas_lay.addWidget(self.lbl_fallback_banner)

        self.view_stack = QStackedWidget()
        self.canvas = PartsAtlasCanvas(self._parts)
        self.view_3d = PartsAtlas3DView(
            self._parts,
            force_fallback_reason=self._force_3d_fallback_reason,
            quiz_seed=self._quiz_seed,
        )
        self.view_stack.addWidget(self.canvas)   # index 0 = 2D
        self.view_stack.addWidget(self.view_3d)  # index 1 = 3D
        canvas_lay.addWidget(self.view_stack, stretch=1)

        # 右栏：可滚动中文详解区
        detail_card = QFrame()
        detail_card.setObjectName("CardFrame")
        detail_card.setMinimumWidth(300)
        detail_outer = QVBoxLayout(detail_card)
        detail_outer.setContentsMargins(6, 6, 6, 6)
        detail_outer.setSpacing(0)

        self.detail_scroll = QScrollArea()
        self.detail_scroll.setWidgetResizable(True)
        self.detail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.detail_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)

        self._detail_container = QWidget()
        self._detail_container.setStyleSheet("background-color: transparent;")
        self._detail_lay = QVBoxLayout(self._detail_container)
        self._detail_lay.setContentsMargins(6, 4, 10, 10)
        self._detail_lay.setSpacing(10)

        # 标题头
        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(8)
        self.lbl_part_num = QLabel("05")
        self.lbl_part_num.setAlignment(Qt.AlignCenter)
        self.lbl_part_num.setFixedSize(30, 30)
        hdr_row.addWidget(self.lbl_part_num)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.lbl_part_title = QLabel("飞控（飞行控制器）")
        self.lbl_part_title.setWordWrap(True)
        self.lbl_part_title.setStyleSheet("font-size:16px; font-weight:700; color:#F8FAFC; background:transparent;")
        self.lbl_part_en = QLabel("Flight Controller")
        self.lbl_part_en.setStyleSheet("font-size:11px; color:#94A3B8; font-family:Consolas, monospace; background:transparent;")
        title_col.addWidget(self.lbl_part_title)
        title_col.addWidget(self.lbl_part_en)
        hdr_row.addLayout(title_col, stretch=1)
        self._detail_lay.addLayout(hdr_row)

        # 标签徽章行（核心/选配 + 层次）
        tag_row = QHBoxLayout()
        tag_row.setSpacing(6)
        self.lbl_category_badge = QLabel("核心部件")
        self.lbl_layer_badge = QLabel("中心电子栈 · 中层")
        self.lbl_layer_badge.setStyleSheet(
            "background-color:#1E293B; color:#CBD5E1; border:1px solid #334155; "
            "border-radius:9px; padding:2px 8px; font-size:11px;"
        )
        tag_row.addWidget(self.lbl_category_badge)
        tag_row.addWidget(self.lbl_layer_badge)
        tag_row.addStretch(1)
        self._detail_lay.addLayout(tag_row)

        # 三维呈现方式标签（明确区分真实复用网格 / 板载集成示意 / 选配示意）
        self.lbl_3d_repr_badge = QLabel("")
        self.lbl_3d_repr_badge.setWordWrap(True)
        self.lbl_3d_repr_badge.setStyleSheet(
            "background-color:#0C2D48; color:#BAE6FD; border:1px solid #1D4E73; "
            "border-radius:6px; padding:4px 8px; font-size:11px; font-weight:600;"
        )
        self._detail_lay.addWidget(self.lbl_3d_repr_badge)

        # 项目关联提示条
        self.lbl_project_note = QLabel("")
        self.lbl_project_note.setWordWrap(True)
        self._detail_lay.addWidget(self.lbl_project_note)

        # 位置卡片
        self.lbl_position = self._add_section_card("📍 位置（它在哪里）")

        # 作用卡片 + 通俗类比
        self.lbl_function = self._add_section_card("⚙ 作用（它做什么）")
        self.lbl_analogy = QLabel("")
        self.lbl_analogy.setWordWrap(True)
        self.lbl_analogy.setStyleSheet(
            "background-color:#132337; color:#BAE6FD; border-left:3px solid #22D3EE; "
            "border-radius:4px; padding:7px 9px; font-size:12px;"
        )
        self._detail_lay.addWidget(self.lbl_analogy)

        # 关键参数卡片区
        param_box = QFrame()
        param_box.setStyleSheet(
            "QFrame { background-color:#101926; border:1px solid #24344D; border-radius:7px; }"
        )
        param_outer = QVBoxLayout(param_box)
        param_outer.setContentsMargins(10, 8, 10, 10)
        param_outer.setSpacing(7)

        param_hdr = QLabel("📐 关键参数怎么看（名称 · 单位 · 通俗意义）")
        param_hdr.setStyleSheet("font-size:12px; font-weight:700; color:#93C5FD; border:none; background:transparent;")
        param_outer.addWidget(param_hdr)

        self._params_layout = QVBoxLayout()
        self._params_layout.setContentsMargins(0, 0, 0, 0)
        self._params_layout.setSpacing(6)
        param_outer.addLayout(self._params_layout)
        self._detail_lay.addWidget(param_box)

        # 底部科普边界小字
        footer_note = QLabel(
            "科普边界：本页仅说明部件名称、相对位置、功能与常见参数概念，"
            "不包含型号参数数值、选型推荐、引脚接线或上电/装桨操作步骤。"
        )
        footer_note.setWordWrap(True)
        footer_note.setStyleSheet("font-size:11px; color:#64748B; background:transparent; padding-top:2px;")
        self._detail_lay.addWidget(footer_note)
        self._detail_lay.addStretch(1)

        self.detail_scroll.setWidget(self._detail_container)
        detail_outer.addWidget(self.detail_scroll)

        self.splitter.addWidget(list_card)
        self.splitter.addWidget(canvas_card)
        self.splitter.addWidget(detail_card)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([206, 740, 380])

        root.addWidget(self.splitter, stretch=1)

    def _add_section_card(self, title: str) -> QLabel:
        box = QFrame()
        box.setStyleSheet(
            "QFrame { background-color:#101926; border:1px solid #24344D; border-radius:7px; }"
        )
        lay = QVBoxLayout(box)
        lay.setContentsMargins(10, 8, 10, 9)
        lay.setSpacing(5)

        hdr = QLabel(title)
        hdr.setStyleSheet("font-size:12px; font-weight:700; color:#93C5FD; border:none; background:transparent;")
        lay.addWidget(hdr)

        body = QLabel("")
        body.setWordWrap(True)
        body.setStyleSheet("font-size:12px; color:#E2E8F0; line-height:1.45; border:none; background:transparent;")
        lay.addWidget(body)

        self._detail_lay.addWidget(box)
        return body

    # ------------------------------------------------------------------
    # 信号与交互联动
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        self.part_list.currentItemChanged.connect(self._on_list_current_changed)
        self.canvas.partSelected.connect(self._on_canvas_part_selected)
        self.view_3d.partSelected.connect(self._on_3d_part_selected)
        self.view_3d.fallbackRequested.connect(self._handle_3d_fallback)
        self.btn_mode_3d.clicked.connect(lambda: self.set_view_mode("3d"))
        self.btn_mode_2d.clicked.connect(lambda: self.set_view_mode("2d"))
        self.btn_open_rotor_calc.clicked.connect(self.open_rotor_calc_window)
        self.btn_filter_all.clicked.connect(lambda: self.set_filter_mode("all"))
        self.btn_filter_core.clicked.connect(lambda: self.set_filter_mode("core"))
        self.btn_filter_opt.clicked.connect(lambda: self.set_filter_mode("optional"))
        self.btn_prev.clicked.connect(lambda: self.step_selection(-1))
        self.btn_next.clicked.connect(lambda: self.step_selection(+1))

    @property
    def view_mode(self) -> str:
        return self._view_mode

    @property
    def rotor_calc_window(self) -> RotorCalcWindow | None:
        return self._rotor_calc_window

    def open_rotor_calc_window(self) -> RotorCalcWindow:
        """以独立非模态窗口打开 V1.1「旋翼计算」，若已打开则置前激活。"""
        if self._rotor_calc_window is None:
            self._rotor_calc_window = RotorCalcWindow(None)
        win = self._rotor_calc_window
        if win.isMinimized():
            win.showNormal()
        else:
            win.show()
        win.raise_()
        win.activateWindow()
        return win

    def close_child_windows(self) -> None:
        if self._rotor_calc_window is not None:
            self._rotor_calc_window.close()

    def set_view_mode(self, mode: str) -> None:
        if mode == "3d" and not self.view_3d.is_available:
            self._handle_3d_fallback(self.view_3d.init_error or "三维引擎不可用")
            return
        if mode not in ("2d", "3d"):
            return
        self._view_mode = mode
        if mode == "3d":
            self.view_stack.setCurrentIndex(1)
            self.btn_mode_3d.setChecked(True)
            self.view_3d.select_part(self._selected_id, emit=False, focus_if_isolated=False)
        else:
            self.view_3d.stop_assembly_demo()
            self.view_stack.setCurrentIndex(0)
            self.btn_mode_2d.setChecked(True)
            self.canvas.select_part(self._selected_id, emit=False)

    def _handle_3d_fallback(self, reason: str) -> None:
        self._view_mode = "2d"
        self.view_stack.setCurrentIndex(0)
        self.btn_mode_2d.setChecked(True)
        self.btn_mode_3d.setEnabled(False)
        self.lbl_fallback_banner.setText(f"⚠ 三维实验室不可用，已自动退回二维图鉴：{reason}")
        self.lbl_fallback_banner.setVisible(True)

    @property
    def selected_part_id(self) -> str:
        return self._selected_id

    @property
    def parts_catalog(self) -> tuple[QuadPartInfo, ...]:
        return self._parts

    def _visible_parts(self) -> list[QuadPartInfo]:
        if self._filter_mode == "core":
            return [p for p in self._parts if p.category == "core"]
        if self._filter_mode == "optional":
            return [p for p in self._parts if p.category == "optional"]
        return list(self._parts)

    def _populate_list(self) -> None:
        self._syncing = True
        try:
            self.part_list.clear()
            visible = self._visible_parts()
            self.lbl_list_count.setText(f"{len(visible)} 项")
            for part in visible:
                tag = "核心" if part.category == "core" else "选配"
                item = QListWidgetItem(f"{part.number:02d}  {part.short_label}  ·  {tag}")
                item.setData(Qt.UserRole, part.part_id)
                item.setToolTip(f"{part.name_zh}（{part.category_label}）")
                self.part_list.addItem(item)
        finally:
            self._syncing = False

    def set_filter_mode(self, mode: str) -> None:
        if mode not in ("all", "core", "optional"):
            return
        self._filter_mode = mode
        self.canvas.set_filter_mode(mode)
        self.view_3d.set_filter_mode(mode)
        self._populate_list()

        visible_ids = [p.part_id for p in self._visible_parts()]
        if self._selected_id not in visible_ids and visible_ids:
            self.select_part(visible_ids[0])
        else:
            self.select_part(self._selected_id)

    def step_selection(self, delta: int) -> None:
        visible = self._visible_parts()
        if not visible:
            return
        ids = [p.part_id for p in visible]
        try:
            idx = ids.index(self._selected_id)
        except ValueError:
            idx = 0
        next_idx = (idx + delta) % len(ids)
        self.select_part(ids[next_idx])

    def select_part(self, part_id: str) -> None:
        part = self._parts_by_id.get(part_id)
        if part is None:
            return
        self._selected_id = part_id

        self._syncing = True
        try:
            self.canvas.select_part(part_id, emit=False)
            self.view_3d.select_part(part_id, emit=False)
            for row in range(self.part_list.count()):
                item = self.part_list.item(row)
                if item is not None and item.data(Qt.UserRole) == part_id:
                    self.part_list.setCurrentRow(row)
                    self.part_list.scrollToItem(item)
                    break
        finally:
            self._syncing = False

        self._render_detail(part)

    def _on_list_current_changed(self, current: QListWidgetItem | None, _prev: QListWidgetItem | None) -> None:
        if self._syncing or current is None:
            return
        pid = current.data(Qt.UserRole)
        if isinstance(pid, str):
            self.select_part(pid)

    def _on_canvas_part_selected(self, part_id: str) -> None:
        if self._syncing:
            return
        self.select_part(part_id)

    def _on_3d_part_selected(self, part_id: str) -> None:
        if self._syncing:
            return
        self.select_part(part_id)

    def _render_detail(self, part: QuadPartInfo) -> None:
        self.lbl_part_num.setText(f"{part.number:02d}")
        self.lbl_part_num.setStyleSheet(
            f"background-color:{part.accent_hex}; color:#0B111B; "
            f"border-radius:15px; font-family:Consolas, monospace; font-size:13px; font-weight:700;"
        )
        self.lbl_part_title.setText(part.name_zh)
        self.lbl_part_en.setText(part.name_en)

        if part.category == "core":
            self.lbl_category_badge.setText("核心部件")
            self.lbl_category_badge.setStyleSheet(
                "background-color:#064E3B; color:#6EE7B7; border:1px solid #10B981; "
                "border-radius:9px; padding:2px 8px; font-size:11px; font-weight:700;"
            )
        else:
            self.lbl_category_badge.setText("选配 / 示意")
            self.lbl_category_badge.setStyleSheet(
                "background-color:#3B1F70; color:#DDD6FE; border:1px solid #8B5CF6; "
                "border-radius:9px; padding:2px 8px; font-size:11px; font-weight:700;"
            )
        self.lbl_layer_badge.setText(part.layer_label)

        meta3d = self._meta_3d.get(part.part_id)
        if meta3d is not None:
            self.lbl_3d_repr_badge.setText(f"三维呈现：{meta3d.representation_label}")
            self.lbl_3d_repr_badge.setVisible(True)
        else:
            self.lbl_3d_repr_badge.setVisible(False)

        is_planned_device = ("ESP32-S3" in part.project_note) or ("MPU6050" in part.project_note)
        if is_planned_device:
            self.lbl_project_note.setStyleSheet(
                "background-color:#451A03; color:#FDE68A; border:1px solid #D97706; "
                "border-radius:6px; padding:7px 9px; font-size:11px; font-weight:600;"
            )
        else:
            self.lbl_project_note.setStyleSheet(
                "background-color:#152032; color:#94A3B8; border:1px solid #26354B; "
                "border-radius:6px; padding:6px 9px; font-size:11px;"
            )
        self.lbl_project_note.setText(part.project_note)

        self.lbl_position.setText(part.position_text)
        self.lbl_function.setText(part.function_text)
        self.lbl_analogy.setText(f"💡 通俗理解：{part.analogy_text}")

        # 重建参数卡片列表（立即脱离父级并隐藏，杜绝切换瞬间残影）
        while self._params_layout.count():
            child = self._params_layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

        for spec in part.parameters:
            row_card = QFrame()
            row_card.setStyleSheet(
                "QFrame { background-color:#152032; border:1px solid #24344D; border-radius:5px; }"
            )
            r_lay = QVBoxLayout(row_card)
            r_lay.setContentsMargins(8, 6, 8, 6)
            r_lay.setSpacing(4)

            lbl_name = QLabel(spec.name)
            lbl_name.setWordWrap(True)
            lbl_name.setStyleSheet("font-size:12px; font-weight:700; color:#F1F5F9; border:none; background:transparent;")
            r_lay.addWidget(lbl_name)

            lbl_unit = QLabel(f"常见单位：{spec.unit}")
            lbl_unit.setWordWrap(True)
            lbl_unit.setStyleSheet(
                "font-size:11px; color:#7DD3FC; background-color:#0C334E; "
                "border:1px solid #1D4E73; border-radius:4px; padding:2px 6px;"
            )
            r_lay.addWidget(lbl_unit)

            lbl_meaning = QLabel(spec.meaning)
            lbl_meaning.setWordWrap(True)
            lbl_meaning.setStyleSheet("font-size:11px; color:#CBD5E1; border:none; background:transparent;")
            r_lay.addWidget(lbl_meaning)

            self._params_layout.addWidget(row_card)

        # 切换部件后回到详情顶部，避免停留在上一项底部
        self.detail_scroll.verticalScrollBar().setValue(0)
