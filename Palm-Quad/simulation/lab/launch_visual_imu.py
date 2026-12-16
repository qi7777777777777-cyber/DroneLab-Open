"""
Palm Quad Lab — V0.8 可视化传感器 3D 实验室直达启动入口。

复用 simulation/lab/main.py 中的 create_application 与 MainWindow，
启动后直接切入「传感器 3D」工作页（默认展示“水平前推” 2.50 s 定格对照），
保留原入口 launch_palm_quad_lab.bat 的默认行为不变。
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

_LAB_DIR = str(Path(__file__).resolve().parent)
if _LAB_DIR not in sys.path:
    sys.path.insert(0, _LAB_DIR)

from main import create_application  # noqa: E402
from main_window import MainWindow  # noqa: E402


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Palm Quad Lab V0.8 可视化传感器 3D 实验室启动入口")
    parser.add_argument(
        "--check-and-exit",
        action="store_true",
        help="完成窗口初始化、切页与初始 2.50s 对照态校验后立即退出（用于批处理与自动化冒烟验证）",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    args = parse_args(raw_argv)

    app = create_application([sys.argv[0]])
    window = MainWindow()
    window.set_workspace_mode("visual_imu")
    window.show()

    if args.check_and_exit:
        app.processEvents()
        page = window.visual_imu_page
        frame = page.current_frame()
        assert window.workspace_stack.currentIndex() == 4
        assert window.btn_view_visual_imu.isChecked()
        assert not page.is_running
        assert page.preset_name == "push"
        assert abs(frame.t_s - 2.50) < 1e-6
        print(
            f"VISUAL_IMU_LAUNCH_OK t={frame.t_s:.2f}s "
            f"pitch={frame.pitch_deg:+.2f} acc_pitch={frame.acc_pitch_deg:+.2f}"
        )
        window.close()
        return 0

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
