"""
Palm Quad Lab — V0.8 可视化传感器 3D 实验室自动化测试（Qt 交互 + 关键数值 + 快捷键 + CSV 导出）。

运行方式（使用项目 .venv）：
    .venv/Scripts/python.exe simulation/lab/verify_visual_imu.py
"""

from __future__ import annotations

import csv
import math
import os
from pathlib import Path
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_LAB_DIR = str(Path(__file__).resolve().parent)
if _LAB_DIR not in sys.path:
    sys.path.insert(0, _LAB_DIR)

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFocusEvent
from PySide6.QtTest import QTest

from main import create_application
from main_window import MainWindow
from visual_imu import DEMO_DURATION_S
from widgets.visual_imu_page import COMPARE_TIME_S, MAX_HISTORY_FRAMES


def _process_for(app, duration_ms: int) -> None:  # noqa: ANN001
    deadline = time.perf_counter() + duration_ms / 1000.0
    while time.perf_counter() < deadline:
        app.processEvents()
        QTest.qWait(15)
    app.processEvents()


def run_all_checks() -> int:
    app = create_application(["verify_visual_imu.py"])
    window = MainWindow()
    window.resize(1280, 720)
    window.show()
    app.processEvents()

    passed = 0
    total = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal passed, total
        total += 1
        if cond:
            passed += 1
            print(f"[PASS] {name}")
        else:
            msg = f"[FAIL] {name}" + (f" — {detail}" if detail else "")
            print(msg)
            raise AssertionError(msg)

    try:
        # 1. 原入口默认行为保留 & 新页按钮/属性完整
        check(
            "默认入口仍停留在单轴控制仿真页 (index=0)",
            window.workspace_stack.currentIndex() == 0 and window.btn_view_sim.isChecked(),
        )
        check(
            "顶栏最右存在「传感器 3D」入口与 visual_imu_page 实例",
            hasattr(window, "btn_view_visual_imu")
            and window.btn_view_visual_imu.text() == "传感器 3D"
            and hasattr(window, "visual_imu_page"),
        )

        # 2. 点击切换到「传感器 3D」页
        QTest.mouseClick(window.btn_view_visual_imu, Qt.LeftButton)
        app.processEvents()
        page = window.visual_imu_page
        check(
            "点击「传感器 3D」切至 workspace index 4",
            window.workspace_stack.currentIndex() == 4 and window.btn_view_visual_imu.isChecked(),
        )

        # 3. 初始默认展示“水平前推 @ 2.50s”定格态
        f_push = page.current_frame()
        expected_acc_pitch = math.degrees(math.atan(0.2))  # +11.3099°
        check(
            "初始定格在水平前推 2.50 s（非空白、非运行中）",
            (not page.is_running)
            and page.preset_name == "push"
            and page.mode == "demo"
            and abs(f_push.t_s - COMPARE_TIME_S) < 1e-6
            and len(page.history) == 251,
            f"t={f_push.t_s}, running={page.is_running}, hist={len(page.history)}",
        )
        check(
            "水平前推 2.50 s 关键物理/IMU 数值正确（机身水平、加计误判约 +11.31°）",
            abs(f_push.pitch_deg) < 0.5
            and abs(f_push.ax_g - 0.20) < 0.02
            and abs(f_push.acc_pitch_deg - expected_acc_pitch) < 0.35,
            f"pitch={f_push.pitch_deg:.3f}, ax={f_push.ax_g:.3f}, acc_pitch={f_push.acc_pitch_deg:.3f}",
        )
        check(
            "1280×720 下 3D 场景主视觉区域占比合理（>58% 宽且非零高）",
            page.scene.width() >= int(window.width() * 0.58) and page.scene.height() >= 220,
            f"scene={page.scene.width()}x{page.scene.height()}, win={window.width()}x{window.height()}",
        )

        # 4. 教学关键控件：“陀螺仪刚才转过吗？”默认本屏可见 & 加计权重普通/自适应区分
        check(
            "普通模式下加计权重标示“未使用”且隐藏自适应进度条",
            (not page.adaptive_mode)
            and (not page.bar_trust.isVisible())
            and ("未使用" in page.lbl_trust_val.text()),
            f"bar_vis={page.bar_trust.isVisible()}, text={page.lbl_trust_val.text()!r}",
        )
        push_peak = page.compute_gyro_peak_dps()
        check(
            "水平前推 2.50 s 陀螺仪对照块可见、峰值近 0°/s 且不误称平动中的机身“静止”",
            page.lbl_gyro_peak.isVisible()
            and push_peak < 0.5
            and "0.0°/s" in page.lbl_gyro_peak.text()
            and ("静止" not in page.lbl_gyro_hint.text())
            and ("转动" in page.lbl_gyro_hint.text()),
            f"peak={push_peak:.3f}, hint={page.lbl_gyro_hint.text()!r}",
        )

        # 5. 一键同刻对比：push @ 2.50s <-> tilt @ 2.50s（含陀螺历史峰值动态复算）
        QTest.mouseClick(page.btn_toggle_compare_pair, Qt.LeftButton)
        app.processEvents()
        f_tilt = page.current_frame()
        tilt_peak = page.compute_gyro_peak_dps()
        expected_peak_from_frames = max(
            math.sqrt(fr.gx_dps**2 + fr.gy_dps**2 + fr.gz_dps**2) for fr in page.history
        )
        check(
            "一键切换至原地抬头 2.50 s 定格（机身真抬头约 +11.31°、无水平加速度）",
            (not page.is_running)
            and page.preset_name == "tilt"
            and abs(f_tilt.t_s - COMPARE_TIME_S) < 1e-6
            and abs(f_tilt.pitch_deg - expected_acc_pitch) < 0.8
            and abs(f_tilt.ax_g) < 1e-3
            and abs(f_tilt.acc_pitch_deg - expected_acc_pitch) < 0.8,
            f"t={f_tilt.t_s}, pitch={f_tilt.pitch_deg:.3f}, ax={f_tilt.ax_g:.3f}, acc_pitch={f_tilt.acc_pitch_deg:.3f}",
        )
        check(
            "原地抬头 2.50 s 陀螺仪瞬时近零但本段峰值从实际缓存帧复算（>20°/s）",
            math.sqrt(f_tilt.gx_dps**2 + f_tilt.gy_dps**2 + f_tilt.gz_dps**2) < 1.0
            and tilt_peak > 20.0
            and abs(tilt_peak - expected_peak_from_frames) < 1e-6
            and f"{tilt_peak:.1f}°/s" in page.lbl_gyro_peak.text(),
            f"tilt_peak={tilt_peak:.2f}, lbl={page.lbl_gyro_peak.text()!r}",
        )

        # 6. 顶栏焦点下快捷键 T / K / Space 响应与防跨页争抢
        window.btn_view_visual_imu.setFocus()
        app.processEvents()
        QTest.keyClick(window.btn_view_visual_imu, Qt.Key_T)
        app.processEvents()
        check(
            "焦点停在顶栏「传感器 3D」按钮时按 T 可切换回水平前推 2.50 s",
            page.preset_name == "push" and abs(page.current_frame().t_s - COMPARE_TIME_S) < 1e-6,
            f"preset={page.preset_name}, t={page.current_frame().t_s}",
        )

        QTest.keyClick(window.btn_view_visual_imu, Qt.Key_Space)
        _process_for(app, 60)
        check("焦点停在顶栏时按 Space 启动播放", page.is_running and page.current_frame().t_s > COMPARE_TIME_S)

        QTest.keyClick(window.btn_view_visual_imu, Qt.Key_Space)
        app.processEvents()
        check("再次按 Space 暂停且曲线末点与当前帧读数完全一致", not page.is_running)
        cur_paused = page.current_frame()
        xs_t, ys_t = page._curve_true.getData()
        xs_a, ys_a = page._curve_acc.getData()
        xs_e, ys_e = page._curve_est.getData()
        check(
            "暂停时最后一帧曲线点与当前帧真值/加计/融合读数一致",
            abs(float(xs_t[-1]) - cur_paused.t_s) < 1e-6
            and abs(float(ys_t[-1]) - cur_paused.pitch_deg) < 1e-6
            and abs(float(ys_a[-1]) - cur_paused.acc_pitch_deg) < 1e-6
            and abs(float(ys_e[-1]) - cur_paused.est_pitch_deg) < 1e-6,
            f"curve_t={xs_t[-1]}, frame_t={cur_paused.t_s}",
        )

        QTest.keyClick(window.btn_view_visual_imu, Qt.Key_K)
        app.processEvents()
        check(
            "焦点停在顶栏时按 K 精确跳回 2.50 s 定格",
            (not page.is_running) and abs(page.current_frame().t_s - COMPARE_TIME_S) < 1e-6,
        )

        # 7. 滤波模式切换、刹车提示语严谨性、显隐开关
        QTest.mouseClick(page.btn_filter_adaptive, Qt.LeftButton)
        app.processEvents()
        check(
            "切换至自适应互补后显示动态权重进度条且文案严谨（不含“稳在”）",
            page.adaptive_mode
            and page.bar_trust.isVisible()
            and "%" in page.lbl_trust_val.text()
            and ("稳在" not in page.lbl_guide.text())
            and (page.lbl_est_pitch_title is None or "自适应" in page.lbl_est_pitch_title.text()),
            f"trust={page.lbl_trust_val.text()!r}, guide={page.lbl_guide.text()!r}",
        )

        page.jump_to_compare_moment(preset_name="push", target_t_s=5.50)
        app.processEvents()
        check(
            "演示刹车阶段（5.50s）观察提示明确说明减速造成反向误差",
            ("减速" in page.lbl_guide.text() or "刹车" in page.lbl_guide.text())
            and ("反向" in page.lbl_guide.text()),
            f"guide={page.lbl_guide.text()!r}",
        )

        page.jump_to_compare_moment(preset_name="push", target_t_s=COMPARE_TIME_S)
        page.chk_show_vectors.click()
        page.chk_show_estimate.click()
        app.processEvents()
        check(
            "矢量与估计轮廓显隐复选框可正常切换",
            (not page.chk_show_vectors.isChecked())
            and (not page.chk_show_estimate.isChecked())
            and (not page._show_vectors)
            and (not page._show_estimate),
        )
        page.chk_show_vectors.click()
        page.chk_show_estimate.click()
        QTest.mouseClick(page.btn_filter_basic, Qt.LeftButton)
        app.processEvents()

        # 8. 8.00s 演示末端单步限制 vs 手动模式不限
        page.jump_to_compare_moment(preset_name="push", target_t_s=DEMO_DURATION_S)
        app.processEvents()
        QTest.mouseClick(page.btn_step, Qt.LeftButton)
        app.processEvents()
        check(
            "演示模式到达 8.00 s 末端后单步不再继续到 8.01 s",
            (not page.is_running) and abs(page.current_frame().t_s - DEMO_DURATION_S) < 1e-6,
            f"t={page.current_frame().t_s:.4f}",
        )
        # 切入手动模式后单步不受 8.00 s 限制
        page.scene.tiltRequested.emit(0.0, 5.0)
        page.set_running(False)
        t_manual_start = page.current_frame().t_s
        QTest.mouseClick(page.btn_step, Qt.LeftButton)
        app.processEvents()
        check(
            "手动模式下单步不受 8.00 s 演示时长限制（正常 +0.01 s）",
            page.mode == "manual" and abs((page.current_frame().t_s - t_manual_start) - 0.01) < 1e-6,
            f"before={t_manual_start:.4f}, after={page.current_frame().t_s:.4f}",
        )

        # 9. 切页不偷跑、不丢状态，且切走后 T/K/Space 不争抢旧页
        page.jump_to_compare_moment(preset_name="push", target_t_s=COMPARE_TIME_S)
        QTest.mouseClick(page.btn_play_pause, Qt.LeftButton)
        _process_for(app, 80)
        QTest.mouseClick(window.btn_view_sim, Qt.LeftButton)
        app.processEvents()
        t_left = page.current_frame().t_s
        h_left = len(page.history)
        preset_left = page.preset_name
        _process_for(app, 100)
        # 在单轴仿真页发 T / K 不应影响 visual_imu_page
        QTest.keyClick(window, Qt.Key_T)
        QTest.keyClick(window, Qt.Key_K)
        app.processEvents()
        check(
            "离开「传感器 3D」页后自动停跑不偷跑不丢历史，且 T/K 不误触本页",
            (not page.is_running)
            and abs(page.current_frame().t_s - t_left) < 1e-9
            and len(page.history) == h_left
            and page.preset_name == preset_left,
            f"t_left={t_left}, t_now={page.current_frame().t_s}, preset={page.preset_name}",
        )

        # 验证旧页（虚拟串口 / 传感器滤波 / 闭环实验）切页保持正常
        for mode_name, expected_idx in (
            ("virtual_serial", 1),
            ("sensor_filter", 2),
            ("closed_loop", 3),
            ("simulation", 0),
            ("visual_imu", 4),
        ):
            window.set_workspace_mode(mode_name)
            app.processEvents()
            assert window.workspace_stack.currentIndex() == expected_idx
        check("全部 5 个工作页往返切换正常且无异常", window.workspace_stack.currentIndex() == 4)

        _process_for(app, 60)
        check(
            "切回「传感器 3D」页仍保持原时刻与暂停状态不偷跑",
            (not page.is_running) and abs(page.current_frame().t_s - t_left) < 1e-9,
        )

        # 10. 场景尾迹清理兼容调用（reset_trail）验证
        trail_reset_calls = 0
        orig_reset_trail = getattr(page.scene, "reset_trail", None)

        def _wrapped_reset_trail() -> None:
            nonlocal trail_reset_calls
            trail_reset_calls += 1
            if callable(orig_reset_trail):
                orig_reset_trail()

        page.scene.reset_trail = _wrapped_reset_trail
        try:
            page.jump_to_compare_moment(preset_name="push", target_t_s=COMPARE_TIME_S)
            page.toggle_push_tilt_compare()
            page.reset_all()
            check(
                "定格切换与重置均触发场景 reset_trail() 清理尾迹（防止不同实验串线）",
                trail_reset_calls == 3,
                f"calls={trail_reset_calls}",
            )
            check(
                "重置后陀螺仪历史峰值同步归零",
                page.compute_gyro_peak_dps() < 1e-6 and "0.0°/s" in page.lbl_gyro_peak.text(),
            )
        finally:
            if orig_reset_trail is None:
                delattr(page.scene, "reset_trail")
            else:
                page.scene.reset_trail = orig_reset_trail

        # 11. 预设中途切手动：推力失焦保护 + CSV 每行按采集时 mode 精确记录
        page.jump_to_compare_moment(preset_name="push", target_t_s=COMPARE_TIME_S)
        demo_count = len(page.history)
        page.scene.tiltRequested.emit(12.0, -8.5)
        page.set_running(False)
        for _ in range(5):
            page.step_single()
        app.processEvents()
        check(
            "3D 场景拖动平滑切入手动模式并同步滑块",
            page.mode == "manual"
            and abs(page.slider_roll.value() - 120) <= 1
            and abs(page.slider_pitch.value() - (-85)) <= 1,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = Path(tmpdir) / "visual_imu_mixed_mode.csv"
            n_rows = page.export_csv(csv_path)
            with csv_path.open("r", encoding="utf-8", newline="") as fp:
                reader = list(csv.DictReader(fp))
            demo_modes = {row["mode"] for row in reader[:demo_count]}
            manual_modes = {row["mode"] for row in reader[demo_count:]}
            last_row = reader[-1]
            cur = page.current_frame()
            check(
                "CSV 导出每行 mode 按采集时刻记录（旧预设帧不改写为 manual）且末行数值一致",
                n_rows == demo_count + 5
                and len(reader) == n_rows
                and demo_modes == {"demo:push"}
                and manual_modes == {"manual"}
                and last_row["source"] == "pure_simulation"
                and abs(float(last_row["t_s"]) - cur.t_s) < 1e-4
                and abs(float(last_row["acc_pitch_deg"]) - cur.acc_pitch_deg) < 1e-4
                and abs(float(last_row["est_pitch_deg"]) - cur.est_pitch_deg) < 1e-4
                and abs(float(last_row["adaptive_pitch_deg"]) - cur.adaptive_pitch_deg) < 1e-4
                and abs(float(last_row["trust"]) - cur.trust) < 1e-4,
                f"demo_modes={demo_modes}, manual_modes={manual_modes}, rows={n_rows}",
            )

        # 12. 推力按钮失焦保护、右键松开归零、刹车/回平、折叠详情、有界缓存
        page.btn_push_fwd.pressed.emit()
        app.processEvents()
        check("按住前推按钮立即施加正向水平加速度目标", page._manual_ax_g > 0.15)
        app.sendEvent(page.btn_push_fwd, QFocusEvent(QEvent.FocusOut))
        app.processEvents()
        check("推力按钮失焦时自动归零推力不卡键", abs(page._manual_ax_g) < 1e-9 and abs(page._manual_ay_g) < 1e-9)

        page.scene.moveRequested.emit(0.0, 0.20)
        page.set_running(False)
        for _ in range(5):
            page.step_single()
        app.processEvents()
        check(
            "手动纯横向加速时观察提示明确提醒观察横滚",
            "横滚" in page.lbl_guide.text(),
            f"guide={page.lbl_guide.text()!r}",
        )
        page.scene.moveRequested.emit(0.0, 0.0)
        app.processEvents()
        check("3D 场景右键拖动松开后推力归零", abs(page._manual_ax_g) < 1e-9 and abs(page._manual_ay_g) < 1e-9)

        QTest.mouseClick(page.btn_brake, Qt.LeftButton)
        QTest.mouseClick(page.btn_level, Qt.LeftButton)
        QTest.mouseClick(page.btn_toggle_details, Qt.LeftButton)
        QTest.mouseClick(page.btn_axis_roll, Qt.LeftButton)
        app.processEvents()
        check(
            "姿态回平、详情折叠展开、横滚曲线切换与有界缓存均正常",
            abs(page._manual_roll_deg) < 1e-9
            and abs(page._manual_pitch_deg) < 1e-9
            and page.details_box.isVisible()
            and page.btn_axis_roll.isChecked()
            and page._history.maxlen == MAX_HISTORY_FRAMES,
        )

        # 13. 实际 Qt 计时生命周期回归：直达、最小化后还原、hide/show、切页后后台不偷跑与关闭清理
        direct_win = MainWindow()
        direct_win.resize(1280, 720)
        try:
            direct_win.set_workspace_mode("visual_imu")
            dp = direct_win.visual_imu_page
            check(
                "直达切页在 show() 前保持非激活暂停，不会在不可见时后台启动",
                (not dp._page_active)
                and (not dp.is_running)
                and (not dp._timer.isActive()),
                f"active={dp._page_active}, running={dp.is_running}, timer={dp._timer.isActive()}",
            )

            direct_win.show()
            app.processEvents()
            check(
                "直达模式 show() 后对称激活且未开始保持暂停（t=2.50s）",
                dp._page_active
                and (not dp.is_running)
                and (not dp._timer.isActive())
                and abs(dp.current_frame().t_s - COMPARE_TIME_S) < 1e-6,
                f"active={dp._page_active}, running={dp.is_running}, t={dp.current_frame().t_s}",
            )

            # 启动前推并在运行态执行最小化
            dp.btn_push_fwd.pressed.emit()
            _process_for(app, 80)
            check(
                "直达页按住前推立即驱动真实 Qt 计时推进",
                dp.is_running and dp._timer.isActive() and dp.current_frame().t_s > COMPARE_TIME_S,
                f"running={dp.is_running}, timer={dp._timer.isActive()}, t={dp.current_frame().t_s}",
            )

            direct_win.showMinimized()
            app.processEvents()
            t_min = dp.current_frame().t_s
            h_min = len(dp.history)
            check(
                "最小化后立即暂停、保留帧、释放推力并如实显示已暂停",
                (not dp._page_active)
                and (not dp.is_running)
                and (not dp._timer.isActive())
                and abs(dp._manual_ax_g) < 1e-9
                and abs(dp._manual_ay_g) < 1e-9
                and ("已暂停" in dp.lbl_time_badge.text()),
                f"active={dp._page_active}, running={dp.is_running}, ax={dp._manual_ax_g}, badge={dp.lbl_time_badge.text()!r}",
            )

            # 最小化期间尝试启动也不得误报“运行中”或后台偷跑
            dp.set_running(True)
            _process_for(app, 220)
            check(
                "最小化期间不偷跑且绝不误报运行中",
                (not dp.is_running)
                and (not dp._timer.isActive())
                and ("已暂停" in dp.lbl_time_badge.text())
                and abs(dp.current_frame().t_s - t_min) < 1e-9
                and len(dp.history) == h_min,
                f"running={dp.is_running}, t={dp.current_frame().t_s}, t_min={t_min}, badge={dp.lbl_time_badge.text()!r}",
            )

            # 最小化还原：恢复激活但不自动偷跑，且后续播放不补算隐藏时间
            direct_win.showNormal()
            app.processEvents()
            check(
                "最小化还原后对称恢复激活、保持暂停且保留原帧",
                dp._page_active
                and (not dp.is_running)
                and (not dp._timer.isActive())
                and abs(dp.current_frame().t_s - t_min) < 1e-9,
                f"active={dp._page_active}, running={dp.is_running}, t={dp.current_frame().t_s}, t_min={t_min}",
            )

            QTest.mouseClick(dp.btn_play_pause, Qt.LeftButton)
            _process_for(app, 100)
            dt_after_restore = dp.current_frame().t_s - t_min
            check(
                "最小化还原后点击播放立即推进且不补算隐藏时间",
                dp.is_running
                and dp._timer.isActive()
                and (0.02 <= dt_after_restore < 0.25),
                f"dt_after_restore={dt_after_restore:.3f}, running={dp.is_running}",
            )

            # 用户复现路径：全部重置 + 俯仰滑块 -300 + 等待 320ms
            QTest.mouseClick(dp.btn_reset, Qt.LeftButton)
            app.processEvents()
            dp.slider_pitch.setValue(-300)
            _process_for(app, 320)
            f_after_slider = dp.current_frame()
            check(
                "最小化还原后全部重置再拖俯仰滑块 -30°，真实 Qt 计时推进且真值跟随俯仰",
                dp._page_active
                and dp.is_running
                and dp._timer.isActive()
                and ("运行中" in dp.lbl_time_badge.text())
                and f_after_slider.t_s >= 0.15
                and f_after_slider.pitch_deg < -10.0,
                f"active={dp._page_active}, running={dp.is_running}, timer={dp._timer.isActive()}, "
                f"t={f_after_slider.t_s:.3f}, pitch={f_after_slider.pitch_deg:.2f}",
            )

            # 还原后预设与按住前推均立即有效
            QTest.mouseClick(dp.btn_preset_tilt, Qt.LeftButton)
            _process_for(app, 120)
            check(
                "最小化还原后点击预设立即从 0 播放推进",
                dp.mode == "demo"
                and dp.preset_name == "tilt"
                and dp.is_running
                and dp._timer.isActive()
                and dp.current_frame().t_s >= 0.05,
                f"mode={dp.mode}, preset={dp.preset_name}, t={dp.current_frame().t_s:.3f}",
            )

            dp.btn_push_fwd.pressed.emit()
            _process_for(app, 120)
            f_push_hold = dp.current_frame()
            dp.btn_push_fwd.released.emit()
            app.processEvents()
            check(
                "最小化还原后按住前推按钮立即产生正向水平加速度并推进",
                dp.mode == "manual"
                and dp.is_running
                and dp._timer.isActive()
                and f_push_hold.ax_g > 0.10,
                f"mode={dp.mode}, running={dp.is_running}, ax={f_push_hold.ax_g:.3f}",
            )

            # hide -> show 回归
            direct_win.hide()
            app.processEvents()
            t_hide = dp.current_frame().t_s
            _process_for(app, 150)
            check(
                "窗口 hide 后立即暂停且不偷跑",
                (not dp._page_active)
                and (not dp.is_running)
                and (not dp._timer.isActive())
                and abs(dp.current_frame().t_s - t_hide) < 1e-9,
                f"active={dp._page_active}, running={dp.is_running}, t={dp.current_frame().t_s}, t_hide={t_hide}",
            )

            direct_win.show()
            app.processEvents()
            check(
                "窗口 hide 后重新 show 对称恢复激活并保持暂停不偷跑",
                dp._page_active
                and (not dp.is_running)
                and (not dp._timer.isActive())
                and abs(dp.current_frame().t_s - t_hide) < 1e-9,
                f"active={dp._page_active}, running={dp.is_running}, t={dp.current_frame().t_s}",
            )

            QTest.mouseClick(dp.btn_reset, Qt.LeftButton)
            app.processEvents()
            dp.slider_pitch.setValue(-300)
            _process_for(app, 320)
            f_after_show_slider = dp.current_frame()
            check(
                "hide->show 后全部重置并设俯仰 -30°，计时与姿态真值均立即响应",
                dp._page_active
                and dp.is_running
                and dp._timer.isActive()
                and f_after_show_slider.t_s >= 0.15
                and f_after_show_slider.pitch_deg < -10.0,
                f"t={f_after_show_slider.t_s:.3f}, pitch={f_after_show_slider.pitch_deg:.2f}",
            )

            # 切页后即使发生最小化/还原也不偷跑，不误激活
            direct_win.set_workspace_mode("simulation")
            app.processEvents()
            t_sw = dp.current_frame().t_s
            direct_win.showMinimized()
            app.processEvents()
            direct_win.showNormal()
            _process_for(app, 150)
            check(
                "切离传感器 3D 页后即使窗口最小化/还原也保持非激活不偷跑",
                (not dp._page_active)
                and (not dp.is_running)
                and (not dp._timer.isActive())
                and abs(dp.current_frame().t_s - t_sw) < 1e-9,
                f"active={dp._page_active}, running={dp.is_running}, t={dp.current_frame().t_s}, t_sw={t_sw}",
            )
        finally:
            direct_win.close()
            app.processEvents()

        check(
            "直达窗口关闭后计时器与激活状态清理干净",
            (not dp._page_active) and (not dp.is_running) and (not dp._timer.isActive()),
        )

        print(f"\nALL CHECKS PASSED: {passed}/{total}")
        return 0
    finally:
        window.close()
        app.processEvents()


if __name__ == "__main__":
    raise SystemExit(run_all_checks())
