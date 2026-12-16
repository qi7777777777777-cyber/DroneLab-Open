"""
Palm Quad Lab V1.0「三维交互式部件实验室」PySide6 + QtQuick3D 视图组件。

功能：
- 嵌入 QQuickWidget 加载纯离线 PartsAtlas3DScene.qml（复用 Bitcraze MIT 网格 + 清晰板载/选配示意）。
- 支持左键旋转、右键/Shift+左键平移、滚轮缩放、点击部件拾取并同步高亮详情。
- 提供爆炸分离滑块、隔离放大、半透明透视、选配显示开关、装配空间演示动画、一键复原视角。
- 内置离线随机点击测验与即时反馈（支持仅核心 8 项或全部 14 项）。
- 若 QtQuick3D 或离线网格加载失败，优雅退化并发出 fallbackRequested 信号，不崩溃。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from parts_atlas_3d_data import (
    Part3DMetadata,
    PartsQuizEngine,
    QML_SCENE_PATH,
    get_parts_3d_map,
    verify_offline_3d_assets,
)
from parts_atlas_data import QuadPartInfo


class PartsAtlas3DView(QWidget):
    """V1.0 三维交互式掌心四轴部件实验室视口与工具条。"""

    partSelected = Signal(str)
    fallbackRequested = Signal(str)

    def __init__(
        self,
        catalog: tuple[QuadPartInfo, ...],
        parent: QWidget | None = None,
        *,
        force_fallback_reason: str | None = None,
        quiz_seed: int | None = None,
    ) -> None:
        super().__init__(parent)
        self._catalog: tuple[QuadPartInfo, ...] = catalog
        self._by_id: dict[str, QuadPartInfo] = {p.part_id: p for p in catalog}
        self._meta_map: dict[str, Part3DMetadata] = get_parts_3d_map()
        self._ordered_meta: list[Part3DMetadata] = sorted(
            self._meta_map.values(), key=lambda m: m.assembly_order
        )

        self._selected_id: str = "fc"
        self._hovered_id: str = ""
        self._quick_widget = None
        self._root_obj = None
        self._available: bool = False
        self._init_error: str = ""

        # 装配空间演示动画状态
        self._assembly_timer = QTimer(self)
        self._assembly_timer.setInterval(33)
        self._assembly_timer.timeout.connect(self._on_assembly_tick)
        self._assembly_running: bool = False
        self._assembly_progress: float = 1.0
        self._assembly_total_steps: int = 8

        # 随机点击测验引擎
        self.quiz = PartsQuizEngine(catalog, seed=quiz_seed)

        self._build_ui()
        self._init_3d_engine(force_fallback_reason=force_fallback_reason)
        self._connect_signals()
        self._refresh_hud()

    # ------------------------------------------------------------------
    # 属性与可用性查询
    # ------------------------------------------------------------------

    @property
    def is_available(self) -> bool:
        return self._available

    @property
    def init_error(self) -> str:
        return self._init_error

    @property
    def selected_part_id(self) -> str:
        return self._selected_id

    @property
    def quick_widget(self):
        return self._quick_widget

    @property
    def root_object(self):
        return self._root_obj

    # ------------------------------------------------------------------
    # UI 构建
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(6)

        # --- 1. 顶部三维交互控制条（紧凑两行，适配 1366x768） ---
        ctrl_frame = QFrame()
        ctrl_frame.setStyleSheet(
            "QFrame { background-color:#111B2B; border:1px solid #24344D; border-radius:6px; }"
        )
        ctrl_v = QVBoxLayout(ctrl_frame)
        ctrl_v.setContentsMargins(8, 5, 8, 5)
        ctrl_v.setSpacing(5)

        row1 = QHBoxLayout()
        row1.setSpacing(6)

        lbl_exp = QLabel("爆炸分离")
        lbl_exp.setStyleSheet("color:#CBD5E1; font-size:11px; font-weight:700; border:none; background:transparent;")
        row1.addWidget(lbl_exp)

        self.slider_explode = QSlider(Qt.Horizontal)
        self.slider_explode.setRange(0, 100)
        self.slider_explode.setValue(0)
        self.slider_explode.setMinimumWidth(90)
        self.slider_explode.setMaximumWidth(180)
        self.slider_explode.setToolTip("拖动将整机各部件按装配空间方向逐步分离/复原")
        row1.addWidget(self.slider_explode, stretch=1)

        self.lbl_explode_val = QLabel("0%")
        self.lbl_explode_val.setFixedWidth(34)
        self.lbl_explode_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.lbl_explode_val.setStyleSheet(
            "color:#7DD3FC; font-family:Consolas, monospace; font-size:11px; font-weight:700; border:none; background:transparent;"
        )
        row1.addWidget(self.lbl_explode_val)

        self.btn_isolate = self._make_tool_btn("隔离放大", checkable=True, tip="仅显示并拉近聚焦当前选中部件")
        self.btn_xray = self._make_tool_btn("半透明", checkable=True, tip="半透明化机架与外壳，透视主板内部集成部件")
        self.btn_show_optional = self._make_tool_btn("选配示意", checkable=True, tip="显示/隐藏 6 项选配扩展模块示意（非默认标配）")
        self.btn_assembly = self._make_tool_btn("装配演示", checkable=True, tip="播放/暂停三维装配空间演示动画")
        self.btn_reset_view = self._make_tool_btn("复原视角", checkable=False, tip="一键复原相机角度、爆炸滑块、隔离与半透明状态")
        self.btn_quiz = self._make_tool_btn("随机测验", checkable=True, tip="开启离线随机点击测验，在 3D 模型中找出指定部件")

        for btn in (
            self.btn_isolate,
            self.btn_xray,
            self.btn_show_optional,
            self.btn_assembly,
            self.btn_reset_view,
            self.btn_quiz,
        ):
            row1.addWidget(btn)

        ctrl_v.addLayout(row1)
        root.addWidget(ctrl_frame)

        # --- 2. 随机点击测验面板（默认折叠，开启测验时显示） ---
        self.quiz_frame = QFrame()
        self.quiz_frame.setStyleSheet(
            "QFrame { background-color:#132136; border:1px solid #0EA5E9; border-radius:6px; }"
        )
        self.quiz_frame.setVisible(False)
        q_lay = QVBoxLayout(self.quiz_frame)
        q_lay.setContentsMargins(9, 6, 9, 6)
        q_lay.setSpacing(4)

        q_top = QHBoxLayout()
        q_top.setSpacing(6)
        self.lbl_quiz_prompt = QLabel("🎯 准备开始随机点击测验")
        self.lbl_quiz_prompt.setWordWrap(True)
        self.lbl_quiz_prompt.setStyleSheet("color:#F8FAFC; font-size:12px; font-weight:700; border:none; background:transparent;")
        q_top.addWidget(self.lbl_quiz_prompt, stretch=1)

        self.lbl_quiz_score = QLabel("得分 0/0 · 连对 0")
        self.lbl_quiz_score.setStyleSheet(
            "color:#7DD3FC; background-color:#0C334E; border:1px solid #1D4E73; "
            "border-radius:8px; padding:2px 8px; font-size:11px; font-weight:700;"
        )
        q_top.addWidget(self.lbl_quiz_score)

        self.btn_quiz_scope = self._make_tool_btn("范围: 全部14", checkable=False, tip="切换测验范围：全部 14 项 / 仅核心 8 项")
        self.btn_quiz_reveal = self._make_tool_btn("显示答案", checkable=False, tip="高亮并聚焦当前题目答案")
        self.btn_quiz_next = self._make_tool_btn("下一题 ▶", checkable=False, tip="随机抽取下一个部件题目")
        for btn in (self.btn_quiz_scope, self.btn_quiz_reveal, self.btn_quiz_next):
            q_top.addWidget(btn)
        q_lay.addLayout(q_top)

        self.lbl_quiz_feedback = QLabel("请直接在下方 3D 模型中点击对应部件；可自由旋转、拖动爆炸滑块或开启半透明查找内部芯片。")
        self.lbl_quiz_feedback.setWordWrap(True)
        self.lbl_quiz_feedback.setStyleSheet("color:#CBD5E1; font-size:11px; border:none; background:transparent;")
        q_lay.addWidget(self.lbl_quiz_feedback)

        root.addWidget(self.quiz_frame)

        # --- 3. 3D 渲染视口容器 ---
        self.viewport_host = QFrame()
        self.viewport_host.setStyleSheet("QFrame { background-color:#0B1324; border:1px solid #1E293B; border-radius:6px; }")
        self.viewport_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._viewport_lay = QVBoxLayout(self.viewport_host)
        self._viewport_lay.setContentsMargins(1, 1, 1, 1)
        self._viewport_lay.setSpacing(0)

        self.lbl_fallback = QLabel("")
        self.lbl_fallback.setAlignment(Qt.AlignCenter)
        self.lbl_fallback.setWordWrap(True)
        self.lbl_fallback.setStyleSheet("color:#FDE68A; font-size:12px; padding:18px; background:transparent; border:none;")
        self.lbl_fallback.setVisible(False)
        self._viewport_lay.addWidget(self.lbl_fallback)

        root.addWidget(self.viewport_host, stretch=1)

        # --- 4. 底部紧凑状态与操作提示条 ---
        hud_frame = QFrame()
        hud_frame.setStyleSheet(
            "QFrame { background-color:#0F1827; border:1px solid #1E2D42; border-radius:5px; }"
        )
        hud_lay = QHBoxLayout(hud_frame)
        hud_lay.setContentsMargins(8, 4, 8, 4)
        hud_lay.setSpacing(8)

        self.lbl_hud_part = QLabel("当前选中：飞控")
        self.lbl_hud_part.setStyleSheet("color:#E2E8F0; font-size:11px; font-weight:700; border:none; background:transparent;")
        hud_lay.addWidget(self.lbl_hud_part)

        self.lbl_hud_repr = QLabel("板载集成示意")
        self.lbl_hud_repr.setStyleSheet(
            "color:#BAE6FD; background-color:#0C334E; border:1px solid #1D4E73; "
            "border-radius:8px; padding:1px 7px; font-size:10px; font-weight:600;"
        )
        hud_lay.addWidget(self.lbl_hud_repr)

        self.lbl_hud_hint = QLabel("左键拖动旋转 · 右键/Shift拖动平移 · 滚轮缩放 · 单击选部件")
        self.lbl_hud_hint.setStyleSheet("color:#94A3B8; font-size:11px; border:none; background:transparent;")
        self.lbl_hud_hint.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        hud_lay.addWidget(self.lbl_hud_hint, stretch=1)

        root.addWidget(hud_frame)

    def _make_tool_btn(self, text: str, *, checkable: bool, tip: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setObjectName("ModeButton")
        btn.setCheckable(checkable)
        btn.setFixedHeight(25)
        btn.setToolTip(tip)
        btn.setStyleSheet(
            "QPushButton { padding: 2px 7px; font-size: 11px; }"
        )
        return btn

    # ------------------------------------------------------------------
    # 3D 引擎加载与容错退化
    # ------------------------------------------------------------------

    def _init_3d_engine(self, *, force_fallback_reason: str | None = None) -> None:
        if force_fallback_reason:
            self._set_unavailable(force_fallback_reason)
            return

        assets_ok, missing = verify_offline_3d_assets()
        if not assets_ok:
            self._set_unavailable(f"离线三维资产缺失：{', '.join(missing[:3])}")
            return

        try:
            from PySide6.QtQuickWidgets import QQuickWidget
            import PySide6.QtQuick3D  # noqa: F401
        except Exception as exc:
            self._set_unavailable(f"QtQuick3D 模块不可用：{exc}")
            return

        try:
            qw = QQuickWidget(self.viewport_host)
            qw.setResizeMode(QQuickWidget.SizeRootObjectToView)
            qw.setClearColor(Qt.transparent)
            qw.setSource(QUrl.fromLocalFile(str(QML_SCENE_PATH)))

            if qw.status() == QQuickWidget.Error or qw.rootObject() is None:
                err_txt = "; ".join(e.toString() for e in qw.errors()) or "QML 根对象加载失败"
                qw.deleteLater()
                self._set_unavailable(f"三维场景加载失败：{err_txt}")
                return

            self._quick_widget = qw
            self._root_obj = qw.rootObject()
            self._viewport_lay.addWidget(qw, stretch=1)
            self._available = True

            self._root_obj.partClicked.connect(self._on_3d_part_clicked)
            self._root_obj.partHovered.connect(self._on_3d_part_hovered)
            self._sync_root_state()
        except Exception as exc:
            self._set_unavailable(f"三维视图初始化异常：{exc}")

    def _set_unavailable(self, reason: str) -> None:
        self._available = False
        self._init_error = reason
        self.lbl_fallback.setText(f"三维视图当前不可用，已支持退回二维图鉴。\n原因：{reason}")
        self.lbl_fallback.setVisible(True)
        for w in (
            self.slider_explode,
            self.btn_isolate,
            self.btn_xray,
            self.btn_show_optional,
            self.btn_assembly,
            self.btn_reset_view,
            self.btn_quiz,
        ):
            w.setEnabled(False)

    # ------------------------------------------------------------------
    # 信号绑定与状态同步
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        self.slider_explode.valueChanged.connect(self._on_explode_slider_changed)
        self.btn_isolate.toggled.connect(self._on_isolate_toggled)
        self.btn_xray.toggled.connect(self._on_xray_toggled)
        self.btn_show_optional.toggled.connect(self._on_show_optional_toggled)
        self.btn_assembly.toggled.connect(self._on_assembly_toggled)
        self.btn_reset_view.clicked.connect(self.reset_view)
        self.btn_quiz.toggled.connect(self._on_quiz_toggled)
        self.btn_quiz_scope.clicked.connect(self._on_quiz_scope_toggle)
        self.btn_quiz_reveal.clicked.connect(self._on_quiz_reveal)
        self.btn_quiz_next.clicked.connect(self._on_quiz_next)

    def _sync_root_state(self) -> None:
        if not self._available or self._root_obj is None:
            return
        self._root_obj.setProperty("selectedPartId", self._selected_id)
        self._root_obj.setProperty("explodeAmount", self.slider_explode.value() / 100.0)
        self._root_obj.setProperty("isolateMode", self.btn_isolate.isChecked())
        self._root_obj.setProperty("xrayMode", self.btn_xray.isChecked())
        self._root_obj.setProperty("showOptional", self.btn_show_optional.isChecked())
        self._root_obj.setProperty("assemblyActive", self._assembly_running)
        self._root_obj.setProperty("assemblyProgress", self._assembly_progress)
        self._root_obj.setProperty("assemblyTotalSteps", self._assembly_total_steps)

    # ------------------------------------------------------------------
    # 公共控制接口（供 PartsAtlasPage 与自动化测试调用）
    # ------------------------------------------------------------------

    def select_part(self, part_id: str, *, emit: bool = False, focus_if_isolated: bool = True) -> None:
        if part_id not in self._by_id:
            return
        self._selected_id = part_id
        if self._available and self._root_obj is not None:
            self._root_obj.setProperty("selectedPartId", part_id)
            if focus_if_isolated and self.btn_isolate.isChecked():
                self._root_obj.focusOnPart(part_id)
        self._refresh_hud()
        if emit:
            self.partSelected.emit(part_id)

    def set_filter_mode(self, mode: str) -> None:
        """与顶栏 全部/核心/选配 筛选联动：选到选配筛选时自动开启选配显示。"""
        if mode == "optional" and not self.btn_show_optional.isChecked():
            self.btn_show_optional.setChecked(True)
        elif mode == "core" and not self.quiz.active and self.btn_show_optional.isChecked():
            self.btn_show_optional.setChecked(False)

    def set_explode_percent(self, percent: int) -> None:
        clamped = max(0, min(100, int(percent)))
        self.slider_explode.setValue(clamped)

    def set_isolate(self, enabled: bool) -> None:
        self.btn_isolate.setChecked(bool(enabled))

    def set_xray(self, enabled: bool) -> None:
        self.btn_xray.setChecked(bool(enabled))

    def set_show_optional(self, enabled: bool) -> None:
        self.btn_show_optional.setChecked(bool(enabled))

    def start_assembly_demo(self) -> None:
        if not self._available:
            return
        if not self.btn_assembly.isChecked():
            self.btn_assembly.setChecked(True)

    def hideEvent(self, event) -> None:
        if self._assembly_running:
            self.stop_assembly_demo()
        super().hideEvent(event)

    def stop_assembly_demo(self) -> None:
        if self.btn_assembly.isChecked():
            self.btn_assembly.setChecked(False)
        else:
            self._stop_assembly_internal()

    def reset_view(self) -> None:
        """一键复原视角与展示状态。"""
        self._stop_assembly_internal()
        self.btn_assembly.blockSignals(True)
        self.btn_assembly.setChecked(False)
        self.btn_assembly.blockSignals(False)

        self.btn_isolate.setChecked(False)
        self.btn_xray.setChecked(False)
        self.slider_explode.setValue(0)
        if self._available and self._root_obj is not None:
            self._root_obj.setProperty("quizHighlightAnswer", False)
            self._root_obj.resetCamera()
        self._refresh_hud()

    def set_quiz_active(self, active: bool) -> None:
        self.btn_quiz.setChecked(bool(active))

    def project_part_to_widget(self, part_id: str) -> tuple[float, float, bool]:
        """将指定部件的 3D 中心点投影到 QQuickWidget 局部坐标（供离线点击验收使用）。"""
        if not self._available or self._root_obj is None:
            return (-1.0, -1.0, False)
        proj = self._root_obj.projectPartToScreen(part_id)
        if hasattr(proj, "toVariant"):
            proj = proj.toVariant()
        return (float(proj["x"]), float(proj["y"]), bool(proj["valid"]))

    def pick_at_widget_pos(self, x: float, y: float) -> str:
        """在 QQuickWidget 局部像素坐标执行真实 QtQuick3D View3D.pick 拾取。"""
        if not self._available or self._root_obj is None:
            return ""
        res = self._root_obj.pickAt(float(x), float(y))
        return str(res) if res else ""

    # ------------------------------------------------------------------
    # 内部槽函数
    # ------------------------------------------------------------------

    def _on_explode_slider_changed(self, value: int) -> None:
        self.lbl_explode_val.setText(f"{value}%")
        if self._assembly_running:
            self.stop_assembly_demo()
        if self._available and self._root_obj is not None:
            self._root_obj.setProperty("explodeAmount", value / 100.0)
            if self.btn_isolate.isChecked():
                self._root_obj.focusOnPart(self._selected_id)

    def _on_isolate_toggled(self, checked: bool) -> None:
        if self._available and self._root_obj is not None:
            self._root_obj.setProperty("isolateMode", checked)
            if checked:
                self._root_obj.focusOnPart(self._selected_id)
            else:
                self._root_obj.resetCamera()
        self._refresh_hud()

    def _on_xray_toggled(self, checked: bool) -> None:
        if self._available and self._root_obj is not None:
            self._root_obj.setProperty("xrayMode", checked)
        self._refresh_hud()

    def _on_show_optional_toggled(self, checked: bool) -> None:
        if self._available and self._root_obj is not None:
            self._root_obj.setProperty("showOptional", checked)
        self._refresh_hud()

    def _on_assembly_toggled(self, checked: bool) -> None:
        if not self._available or self._root_obj is None:
            return
        if checked:
            self.btn_quiz.setChecked(False)
            if self.btn_isolate.isChecked():
                self.btn_isolate.setChecked(False)
            self._assembly_total_steps = 14 if self.btn_show_optional.isChecked() else 8
            self._assembly_progress = 0.0
            self._assembly_running = True
            self._root_obj.setProperty("assemblyTotalSteps", self._assembly_total_steps)
            self._root_obj.setProperty("assemblyProgress", 0.0)
            self._root_obj.setProperty("assemblyActive", True)
            self._root_obj.resetCamera()
            self._assembly_timer.start()
            self._update_assembly_hud()
        else:
            self._stop_assembly_internal()
            self._refresh_hud()

    def _stop_assembly_internal(self) -> None:
        self._assembly_timer.stop()
        self._assembly_running = False
        if self._available and self._root_obj is not None:
            self._root_obj.setProperty("assemblyActive", False)
            self._root_obj.setProperty("assemblyProgress", 1.0)

    def _on_assembly_tick(self) -> None:
        if not self._assembly_running:
            self._assembly_timer.stop()
            return
        # 约 7.5 秒完成完整装配演示
        step_inc = 0.0045 if self._assembly_total_steps <= 8 else 0.0032
        self._assembly_progress = min(1.0, self._assembly_progress + step_inc)
        if self._available and self._root_obj is not None:
            self._root_obj.setProperty("assemblyProgress", self._assembly_progress)
        self._update_assembly_hud()
        if self._assembly_progress >= 1.0:
            self._root_obj.setProperty("explodeAmount", 0.0)
            self._stop_assembly_internal()
            self.btn_assembly.blockSignals(True)
            self.btn_assembly.setChecked(False)
            self.btn_assembly.blockSignals(False)
            self.slider_explode.blockSignals(True)
            self.slider_explode.setValue(0)
            self.slider_explode.blockSignals(False)
            self.lbl_explode_val.setText("0%")
            self.lbl_hud_hint.setText("装配空间演示完成 · 可拖动爆炸滑块或再次点击「装配演示」重播")

    def _update_assembly_hud(self) -> None:
        step_idx = min(
            self._assembly_total_steps,
            max(1, int(self._assembly_progress * self._assembly_total_steps) + 1),
        )
        meta = self._ordered_meta[step_idx - 1]
        part = self._by_id[meta.part_id]
        self._selected_id = meta.part_id
        if self._available and self._root_obj is not None:
            self._root_obj.setProperty("selectedPartId", meta.part_id)
        self.lbl_hud_part.setText(f"装配演示 ({step_idx}/{self._assembly_total_steps})：{part.short_label}")
        self.lbl_hud_repr.setText(meta.representation_label)
        self.lbl_hud_hint.setText(meta.assembly_caption)

    def _on_3d_part_hovered(self, part_id: str) -> None:
        self._hovered_id = part_id
        if not self._assembly_running:
            self._refresh_hud()

    def _on_3d_part_clicked(self, part_id: str) -> None:
        if part_id not in self._by_id:
            return
        if self.quiz.active:
            res = self.quiz.submit_click(part_id)
            if res is not None:
                self._update_quiz_score_label()
                self.lbl_quiz_feedback.setText(res.feedback_text)
                if res.correct:
                    self.lbl_quiz_feedback.setStyleSheet(
                        "color:#6EE7B7; font-size:11px; font-weight:700; border:none; background:transparent;"
                    )
                    if self._root_obj is not None:
                        self._root_obj.setProperty("quizHighlightAnswer", True)
                    self.select_part(part_id, emit=True, focus_if_isolated=False)
                else:
                    self.lbl_quiz_feedback.setStyleSheet(
                        "color:#FCA5A5; font-size:11px; font-weight:600; border:none; background:transparent;"
                    )
                    self.select_part(part_id, emit=False, focus_if_isolated=False)
            return

        self.select_part(part_id, emit=True)

    # ------------------------------------------------------------------
    # 测验槽函数
    # ------------------------------------------------------------------

    def _on_quiz_toggled(self, checked: bool) -> None:
        self.quiz_frame.setVisible(checked)
        if checked:
            self.stop_assembly_demo()
            if self.btn_isolate.isChecked():
                self.btn_isolate.setChecked(False)
            if self.quiz.scope == "all" and not self.btn_show_optional.isChecked():
                self.btn_show_optional.setChecked(True)
            target = self.quiz.start(scope=self.quiz.scope)
            self._show_quiz_target(target)
        else:
            if self.quiz.revealed:
                self.btn_isolate.setChecked(False)
                if self._root_obj is not None:
                    self._root_obj.resetCamera()
            self.quiz.stop()
            if self._root_obj is not None:
                self._root_obj.setProperty("quizTargetId", "")
                self._root_obj.setProperty("quizHighlightAnswer", False)
            self._refresh_hud()

    def _on_quiz_scope_toggle(self) -> None:
        next_scope = "core" if self.quiz.scope == "all" else "all"
        self.btn_quiz_scope.setText("范围: 仅核心8" if next_scope == "core" else "范围: 全部14")
        if next_scope == "all" and not self.btn_show_optional.isChecked():
            self.btn_show_optional.setChecked(True)
        if self.quiz.active:
            target = self.quiz.start(scope=next_scope)
            self._show_quiz_target(target)

    def _on_quiz_reveal(self) -> None:
        target = self.quiz.reveal_answer()
        if target is None:
            return
        if target.category == "optional" and not self.btn_show_optional.isChecked():
            self.btn_show_optional.setChecked(True)
        if self._root_obj is not None:
            self._root_obj.setProperty("quizTargetId", target.part_id)
            self._root_obj.setProperty("quizHighlightAnswer", True)
            self._root_obj.focusOnPart(target.part_id)
        self.select_part(target.part_id, emit=True, focus_if_isolated=False)
        self.btn_isolate.setChecked(True)
        self._update_quiz_score_label()
        self.lbl_quiz_feedback.setStyleSheet(
            "color:#FDE68A; font-size:11px; font-weight:600; border:none; background:transparent;"
        )
        self.lbl_quiz_feedback.setText(
            f"💡 答案已高亮并聚焦：【{target.name_zh}】（{target.layer_label}）。点击“下一题”继续。"
        )

    def _on_quiz_next(self) -> None:
        if not self.quiz.active:
            return
        target = self.quiz.next_question()
        self._show_quiz_target(target)

    def _show_quiz_target(self, target: QuadPartInfo) -> None:
        self.btn_isolate.setChecked(False)
        if target.category == "optional" and not self.btn_show_optional.isChecked():
            self.btn_show_optional.setChecked(True)
        if self._root_obj is not None:
            self._root_obj.resetCamera()
            self._root_obj.setProperty("quizTargetId", target.part_id)
            self._root_obj.setProperty("quizHighlightAnswer", False)
        self.lbl_quiz_prompt.setText(
            f"🎯 请在 3D 模型中找出并点击：【{target.name_zh}】（{target.category_label}）"
        )
        self.lbl_quiz_feedback.setStyleSheet(
            "color:#CBD5E1; font-size:11px; border:none; background:transparent;"
        )
        self.lbl_quiz_feedback.setText(
            f"线索：{target.layer_label} · 可旋转/爆炸分离/半透明查找。"
        )
        self._update_quiz_score_label()

    def _update_quiz_score_label(self) -> None:
        self.lbl_quiz_score.setText(
            f"得分 {self.quiz.score_correct}/{self.quiz.score_total} · 连对 {self.quiz.streak}"
        )

    def _refresh_hud(self) -> None:
        active_id = self._hovered_id if self._hovered_id in self._by_id else self._selected_id
        part = self._by_id.get(active_id)
        meta = self._meta_map.get(active_id)
        if part is not None and meta is not None:
            prefix = "悬停预览" if self._hovered_id == active_id else "当前选中"
            self.lbl_hud_part.setText(f"{prefix}：{part.number:02d} {part.short_label}")
            self.lbl_hud_repr.setText(meta.representation_label)
        if not self._assembly_running:
            self.lbl_hud_hint.setText("左键拖动旋转 · 右键/Shift拖动平移 · 滚轮缩放 · 单击选部件")
