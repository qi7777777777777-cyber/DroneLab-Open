"""Palm Quad Lab V2.5「FLOWUnsteady 上游单桨低分辨率算例」PySide6 中文页。"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from widgets.solver_job import SolverJob

_STYLE = """
QWidget#FlowPage {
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
    padding: 5px 12px;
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

FLOW_SCRIPT = Path(__file__).resolve().parents[1] / "flow_run.py"
TIMEOUT_MS = 1_200_000
_REQUIRED_KEYS = ("example", "seconds", "memory_mb", "frames", "path", "revision", "steps")


def _finite_float(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
        return float(val)
    return None


def _nonneg_int(val: Any) -> int | None:
    if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
        return val
    return None


class FlowPage(QWidget):
    """V2.5 异步实跑 FLOWUnsteady 上游单桨低分辨率算例页面（禁止自动运行）。"""

    def __init__(self, owner: Any = None) -> None:
        super().__init__()
        self.owner = owner
        self.job = SolverJob(self, self._on_job_failed)
        self.last: dict[str, Any] | None = None

        self.setObjectName("FlowPage")
        self.setStyleSheet(_STYLE)

        self._build_ui()
        self.clear()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # 顶栏：标题、手动运行与取消按钮
        ctrl_card = QFrame()
        ctrl_card.setObjectName("Card")
        ctrl_layout = QHBoxLayout(ctrl_card)
        ctrl_layout.setContentsMargins(10, 8, 10, 8)
        ctrl_layout.setSpacing(8)

        title = QLabel("FLOWUnsteady 上游单桨低分辨率算例实跑（未实测）")
        title.setObjectName("SectionTitle")
        ctrl_layout.addWidget(title, 1)

        self.run_btn = QPushButton("运行单桨算例")
        self.run_btn.setObjectName("PrimaryBtn")
        self.run_btn.clicked.connect(self.run)
        ctrl_layout.addWidget(self.run_btn)

        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(lambda: self.clear("已取消运行，旧结果已清除。"))
        ctrl_layout.addWidget(self.cancel_btn)

        root.addWidget(ctrl_card)

        # 状态提示条
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(Qt.PlainText)
        root.addWidget(self.status_label)

        # 算例运行结果卡片
        meta_card = QFrame()
        meta_card.setObjectName("Card")
        meta_grid = QGridLayout(meta_card)
        meta_grid.setContentsMargins(10, 8, 10, 8)
        meta_grid.setHorizontalSpacing(12)
        meta_grid.setVerticalSpacing(6)

        self.val_example = self._make_value_label()
        self.val_revision = self._make_value_label()
        self.val_seconds = self._make_value_label()
        self.val_memory = self._make_value_label()
        self.val_steps = self._make_value_label()
        self.val_frames = self._make_value_label()
        self.val_path = self._make_value_label(wrap=True)

        meta_grid.addWidget(QLabel("算例名称："), 0, 0)
        meta_grid.addWidget(self.val_example, 0, 1)
        meta_grid.addWidget(QLabel("上游版本："), 0, 2)
        meta_grid.addWidget(self.val_revision, 0, 3)

        meta_grid.addWidget(QLabel("运行耗时："), 1, 0)
        meta_grid.addWidget(self.val_seconds, 1, 1)
        meta_grid.addWidget(QLabel("进程组峰值提交内存："), 1, 2)
        meta_grid.addWidget(self.val_memory, 1, 3)

        meta_grid.addWidget(QLabel("时间步数："), 2, 0)
        meta_grid.addWidget(self.val_steps, 2, 1)
        meta_grid.addWidget(QLabel("输出帧数："), 2, 2)
        meta_grid.addWidget(self.val_frames, 2, 3)

        meta_grid.addWidget(QLabel("输出目录："), 3, 0)
        meta_grid.addWidget(self.val_path, 3, 1, 1, 3)

        meta_grid.setColumnStretch(1, 1)
        meta_grid.setColumnStretch(3, 1)

        root.addWidget(meta_card)

        # 说明卡片
        note_card = QFrame()
        note_card.setObjectName("Card")
        note_layout = QVBoxLayout(note_card)
        note_layout.setContentsMargins(10, 8, 10, 8)
        note_layout.setSpacing(4)

        note_title = QLabel("运行说明与边界声明")
        note_title.setObjectName("SectionTitle")
        note_layout.addWidget(note_title)

        note_body = QLabel(
            "1. 本页仅在手动点击「运行单桨算例」时异步调用本地隔离脚本 flow_run.py，绝不自动运行。\n"
            "2. 运行内容为 FLOWUnsteady 上游单桨低分辨率算例实跑；首次运行需经历 Julia 编译，耗时较慢，最长允许 1200 秒。\n"
            "3. 取消或运行失败会自动终止子进程并清除旧结果，不影响其余离线基础课程。\n"
            "4. 本页结果仅为上游低分辨率数值算例输出，未实测，不作为实机气动或飞行依据。"
        )
        note_body.setObjectName("NoteText")
        note_body.setWordWrap(True)
        note_layout.addWidget(note_body)

        root.addWidget(note_card)
        root.addStretch(1)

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
        style = {
            "ok": _BANNER_OK,
            "warn": _BANNER_WARN,
            "err": _BANNER_ERR,
        }.get(level, _BANNER_INFO)
        self.status_label.setStyleSheet(style)

    def _on_job_failed(self, error: str) -> None:
        self.clear(f"FLOWUnsteady 算例运行失败：{error}", level="err")

    def clear(
        self,
        message: str = "点击「运行单桨算例」手动启动 FLOWUnsteady 上游单桨低分辨率算例实跑（首次编译较慢，最长 1200 秒；未实测）。",
        level: str = "info",
    ) -> None:
        """停止进行中的子进程并清除旧结果。"""
        self.job.stop()
        self.last = None
        self.run_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)

        for lbl in (
            self.val_example,
            self.val_revision,
            self.val_seconds,
            self.val_memory,
            self.val_steps,
            self.val_frames,
            self.val_path,
        ):
            lbl.setText("—")

        self._set_status(message, level)

    def run(self) -> None:
        """异步启动 simulation/lab/flow_run.py（stdin 为 {}，超时 1200 秒）。"""
        self.clear(
            "正在异步运行 FLOWUnsteady 上游单桨低分辨率算例（首次编译较慢，最长允许 1200 秒），请稍候…",
            level="info",
        )
        self.run_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)

        data = json.dumps({}).encode("utf-8")
        self.job.run(
            sys.executable,
            [str(FLOW_SCRIPT)],
            data,
            self._show_result,
            timeout=TIMEOUT_MS,
        )

    def _show_result(self, result: Any) -> None:
        self.run_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)

        if not isinstance(result, dict):
            self.clear("返回结果格式无效，已清除旧结果。", level="err")
            return

        missing = [k for k in _REQUIRED_KEYS if k not in result]
        if missing:
            self.clear(f"返回结果缺少必需字段（{', '.join(missing)}），已清除旧结果。", level="err")
            return

        example = result["example"]
        revision = result["revision"]
        path = result["path"]
        seconds = _finite_float(result["seconds"])
        memory_mb = _finite_float(result["memory_mb"])
        steps = _nonneg_int(result["steps"])
        frames = _nonneg_int(result["frames"])

        if (
            not isinstance(example, str)
            or not isinstance(revision, str)
            or not isinstance(path, str)
            or seconds is None
            or memory_mb is None
            or steps is None
            or frames is None
        ):
            self.clear("返回结果字段类型无效，已清除旧结果。", level="err")
            return

        self.val_example.setText(example or "—")
        self.val_revision.setText(revision or "—")
        self.val_seconds.setText(f"{seconds:.2f} s")
        self.val_memory.setText(f"{memory_mb:.1f} MiB")
        self.val_steps.setText(f"{steps} 步")
        self.val_frames.setText(f"{frames} 帧")
        self.val_path.setText(path or "—")

        self.last = result
        self._set_status(
            f"运行完成 · {example} · 耗时 {seconds:.2f} s · 进程组峰值提交内存 {memory_mb:.1f} MiB · "
            f"{steps} 步 / {frames} 帧 · FLOWUnsteady 上游单桨低分辨率算例实跑，未实测。",
            level="ok",
        )
