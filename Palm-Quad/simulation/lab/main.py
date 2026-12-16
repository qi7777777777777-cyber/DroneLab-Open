"""
Palm Quad Lab 启动入口。

支持 Windows 高 DPI 显示，加载深色工程主题并启动主窗口。
"""

from __future__ import annotations

from pathlib import Path
import sys

# 确保可直接通过 `python simulation/lab/main.py` 启动
_LAB_DIR = str(Path(__file__).resolve().parent)
if _LAB_DIR not in sys.path:
    sys.path.insert(0, _LAB_DIR)

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from main_window import MainWindow


def create_application(argv: list[str] | None = None) -> QApplication:
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("Palm Quad Lab")
    app.setOrganizationName("Palm Quad")

    font = QFont("Microsoft YaHei UI", 9)
    app.setFont(font)

    qss_path = Path(__file__).resolve().parent / "styles" / "dark_theme.qss"
    if qss_path.exists():
        styles_dir = qss_path.parent.as_posix()
        qss_text = qss_path.read_text(encoding="utf-8").replace("__STYLES_DIR__", styles_dir)
        app.setStyleSheet(qss_text)
    return app


def main() -> int:
    app = create_application(sys.argv)
    if "--engineering" in sys.argv:
        from widgets.engineering import EngineeringLab
        window = EngineeringLab(None)
        window.setCurrentWidget(window.vehicle)
    else:
        window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
