"""
Palm Quad Lab 综合自动化验收测试与真实界面截图采集脚本。

覆盖全部 10 项验收标准：
1. 界面正常启动与关闭
2. 所有滑块、输入框、按钮双向同步与生效
3. 鼠标拖动横杆、拖动目标角与物理脉冲/偏置扰动
4. 暂停、单步、重置与控制器状态清零
5. 实时曲线与物理状态严格同步
6. 与 simulation/single_axis 离线仿真结果逐点一致（含带噪声随机种子）
7. 不同播放速度（0.25× / 1× / 4×）在相同仿真时刻结果比特一致
8. 长期连续运行（超越缓存上限）帧耗时与内存平稳性
9. 原有 7 项离线自动验证全部通过
10. 多窗口尺寸（1280×720、1440×860、1600×920）真实界面截图供视觉检查
"""

from __future__ import annotations

from pathlib import Path
import os
import sys
import tempfile
import time
import tracemalloc
import math

import numpy as np

_LAB_DIR = str(Path(__file__).resolve().parent)
_SINGLE_AXIS_DIR = str(Path(__file__).resolve().parent.parent / "single_axis")
for p in (_LAB_DIR, _SINGLE_AXIS_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from config import DEFAULT_CONTROL, DEFAULT_GAINS, DEFAULT_PLANT, DEFAULT_SIM
from controller import PIDController
from model import run_closed_loop
from verify import run_all_verifications

from experiment_record import ExperimentRecord, ExperimentRecorder, RecordFormatError
from main import create_application
from main_window import MainWindow
from presets import build_teaching_presets
from sensor_filter_lab import (
    ESTIMATOR_KEYS,
    FilterParams,
    SensorFilterExperiment,
    SensorSimParams,
    causal_moving_average,
    complementary_filter,
    evaluate_filters,
    first_order_low_pass,
    generate_sensor_dataset,
)
from simulation_engine import LabParameters, ScheduledDisturbance, SimulationEngine
from virtual_serial import (
    AttitudeSample,
    DEFAULT_SYNTHETIC_CSV,
    VirtualSerialAttitudeSource,
)
from widgets.attitude_3d_widget import (
    DEFAULT_CAMERA_AZIM_DEG,
    DEFAULT_CAMERA_DISTANCE,
    DEFAULT_CAMERA_ELEV_DEG,
    CameraState,
    rotation_matrix_frd,
)
import attitude_csv


SCREENSHOTS_DIR = Path(__file__).resolve().parent / "screenshots"


def _pump(app: QApplication, rounds: int = 4) -> None:
    for _ in range(rounds):
        app.processEvents()


def check_offline_consistency() -> tuple[bool, str]:
    """检查 6：与原有离线仿真逐点一致（覆盖初始倾斜、持续偏置与固定种子噪声）。"""
    # 场景 A：初始 15° 归零 + 持续偏置 + 噪声
    noise_deg = 0.25
    bias_nm = 0.001
    dur = 2.0
    dt_ctrl = DEFAULT_CONTROL.dt_ctrl_s
    dt_sim = DEFAULT_SIM.dt_sim_s
    seed = DEFAULT_SIM.random_seed

    offline = run_closed_loop(
        plant_params=DEFAULT_PLANT,
        controller=PIDController(
            DEFAULT_GAINS.kp,
            DEFAULT_GAINS.ki,
            DEFAULT_GAINS.kd,
            DEFAULT_PLANT.torque_limit_nm,
            d_filter_cutoff_hz=DEFAULT_CONTROL.d_filter_cutoff_hz,
            derivative_on_measurement=True,
            anti_windup="clamping",
        ),
        duration_s=dur,
        dt_ctrl_s=dt_ctrl,
        dt_sim_s=dt_sim,
        theta0_deg=15.0,
        torque_dist_fn=lambda _t: bias_nm,
        sensor_noise_std_rad=math.radians(noise_deg),
        random_seed=seed,
    )

    eng = SimulationEngine(
        LabParameters(
            controller_mode="PID",
            initial_theta_deg=15.0,
            setpoint_deg=0.0,
            bias_torque_nm=bias_nm,
            sensor_noise_std_deg=noise_deg,
            random_seed=seed,
        )
    )
    n_steps = int(round(dur / dt_ctrl))
    for _ in range(n_steps + 1):
        eng.step_once()

    hist = eng.history_arrays(window_s=None)
    # 对比 t=0..2.0 共 n_steps+1 个离散控制采样点
    n = len(offline.t_s)
    max_th_diff = float(np.max(np.abs(hist["theta_deg"][:n] - offline.theta_deg)))
    max_om_diff = float(np.max(np.abs(hist["omega_deg_s"][:n] - offline.omega_deg_s)))
    max_tau_diff = float(np.max(np.abs(hist["torque_sat_mnm"][:n] - offline.torque_sat_nm * 1e3)))
    ok = (max_th_diff < 1e-11) and (max_om_diff < 1e-10) and (max_tau_diff < 1e-11)
    return ok, f"max|Δθ|={max_th_diff:.2e}°, max|Δω|={max_om_diff:.2e}°/s, max|Δτ|={max_tau_diff:.2e} mN·m"


def check_speed_invariance() -> tuple[bool, str]:
    """检查 7：0.25×、1×、4× 播放速度下，到达相同仿真时刻 t=2.0 s 的轨迹完全一致。"""
    target_ticks = 200  # 2.0 s
    trajectories: dict[float, tuple[np.ndarray, np.ndarray]] = {}
    for speed in (0.25, 1.0, 4.0):
        eng = SimulationEngine(
            LabParameters(
                controller_mode="PID",
                initial_theta_deg=15.0,
                bias_torque_nm=0.001,
                sensor_noise_std_deg=0.15,
                random_seed=20261211,
            )
        )
        eng.running = True
        eng.set_playback_speed(speed)
        # 模拟 60 Hz GUI 帧间隔推进，直到精确达到 target_ticks 步
        guard = 0
        while eng.tick_index < target_ticks and guard < 10_000:
            eng.advance_real_time(1.0 / 60.0)
            guard += 1
        hist = eng.history_arrays(window_s=None)
        trajectories[speed] = (hist["theta_deg"][:target_ticks], hist["torque_sat_mnm"][:target_ticks])

    ref_th, ref_tau = trajectories[1.0]
    d_025 = float(np.max(np.abs(trajectories[0.25][0] - ref_th)))
    d_400 = float(np.max(np.abs(trajectories[4.0][0] - ref_th)))
    t_400 = float(np.max(np.abs(trajectories[4.0][1] - ref_tau)))
    ok = (d_025 == 0.0) and (d_400 == 0.0) and (t_400 == 0.0)
    return ok, f"0.25× vs 1×: max|Δθ|={d_025:.2e}°; 4× vs 1×: max|Δθ|={d_400:.2e}°, max|Δτ|={t_400:.2e} mN·m"


def check_v01_regressions() -> tuple[bool, str]:
    """检查 11：V0.1 验收回归项（切 dt 连续性/饱和时长、微调刷新与清旧指标、开环状态、params 隔离、启动脚本 CRLF）。"""
    # 11a. 4 步 10ms 后切 30ms：保留时刻/积分态/脉冲定时，时间严格递增，饱和时长与真实区间一致
    eng_dt = SimulationEngine(
        LabParameters(
            controller_mode="PID",
            initial_theta_deg=15.0,
            setpoint_deg=0.0,
            dt_ctrl_s=0.010,
            torque_limit_nm=0.0005,
        )
    )
    eng_dt.reset(clear_pulses=True, scheduled_pulses=[ScheduledDisturbance(0.06, 0.12, 0.003)])
    for _ in range(4):
        eng_dt.step_once()
    t_at_switch = eng_dt.sim_time_s
    i_before_switch = eng_dt._controller._integral_nm
    eng_dt.update_environment_params(dt_ctrl_s=0.030)
    t_after_switch = eng_dt.sim_time_s
    i_after_switch = eng_dt._controller._integral_nm
    eng_dt.step_once()
    t_next = eng_dt.sim_time_s
    pulse_at_007 = eng_dt.disturbance_torque_at(0.070)
    eng_dt.step_once()
    t_arr = eng_dt.history_arrays(window_s=None)["t_s"]
    sat_time = eng_dt.compute_live_metrics().saturation_time_s

    dt_ok = (
        abs(t_at_switch - 0.040) < 1e-12
        and abs(t_after_switch - 0.040) < 1e-12
        and abs(t_next - 0.070) < 1e-12
        and abs(eng_dt.sim_time_s - 0.100) < 1e-12
        and abs(i_before_switch - i_after_switch) < 1e-12
        and abs(pulse_at_007 - 0.003) < 1e-12
        and bool(np.all(np.diff(t_arr) > 0.0))
        and abs(sat_time - 0.100) < 1e-9
    )

    # 11b. 暂停态切换模式与 <1° 连续微调目标：立即更新预览样本且不累积过期指标
    eng_sp = SimulationEngine(LabParameters(controller_mode="PID", initial_theta_deg=15.0, setpoint_deg=0.0))
    for _ in range(100):
        eng_sp.step_once()
    eng_sp.running = False
    eng_sp.set_controller_mode("PD")
    mode_preview_ok = eng_sp.latest_sample().controller_mode == "PD"

    eng_sp.update_controller_params(setpoint_deg=0.4)
    sp_small_ok = abs(eng_sp.latest_sample().setpoint_deg - 0.4) < 1e-9
    m_small = eng_sp.compute_live_metrics()
    no_stale_ok = (
        m_small.overshoot_pct is None
        and m_small.settling_time_s is None
        and m_small.steady_state_mae_deg is None
    )
    eng_sp.update_controller_params(setpoint_deg=0.8)
    eng_sp.update_controller_params(setpoint_deg=1.2)
    sp_cont_ok = abs(eng_sp.latest_sample().setpoint_deg - 1.2) < 1e-9 and abs(eng_sp._epoch_start_s - eng_sp.sim_time_s) < 1e-12

    # 11c. 自由旋转预设（无控制）不误报闭环失稳
    presets = build_teaching_presets()
    eng_free = SimulationEngine(presets[0].params)
    eng_free.running = True
    for _ in range(400):
        eng_free.step_once()
    m_free = eng_free.compute_live_metrics()
    free_ok = (m_free.theta_deg > 120.0) and (m_free.status_code == "OPEN_LOOP")

    # 11d. 构造器传入 params 隔离（不原地篡改预设对象）
    orig_kp = presets[2].params.kp
    eng_iso = SimulationEngine(presets[2].params)
    eng_iso.update_controller_params(kp=0.099)
    iso_ok = abs(presets[2].params.kp - orig_kp) < 1e-12

    # 11e. Windows 启动脚本 CRLF、无 BOM、无阻塞 pause
    bat_path = Path(__file__).resolve().parent.parent.parent / "launch_palm_quad_lab.bat"
    bat_raw = bat_path.read_bytes()
    bat_lines = [ln.strip().lower() for ln in bat_raw.decode("utf-8").splitlines()]
    bat_ok = (
        (b"\r\n" in bat_raw)
        and (bat_raw.count(b"\n") == bat_raw.count(b"\r\n"))
        and (not bat_raw.startswith(b"\xef\xbb\xbf"))
        and ("pause" not in bat_lines)
    )

    ok = dt_ok and mode_preview_ok and sp_small_ok and no_stale_ok and sp_cont_ok and free_ok and iso_ok and bat_ok
    return ok, (
        f"dt连续+饱和={dt_ok}(sat={sat_time:.3f}s), 暂停刷新+清旧指标={mode_preview_ok and sp_small_ok and no_stale_ok and sp_cont_ok}, "
        f"开环状态={m_free.status_code}({free_ok}), params隔离={iso_ok}, bat_CRLF={bat_ok}"
    )


def _check_v02_gui_and_capture(
    app: QApplication, win: MainWindow
) -> list[tuple[str, bool, str]]:
    """检查 12~14：V0.2 实验录制/上限/保存加载、真实时间戳独立回放、多组对比及代表截图。"""
    import json

    out: list[tuple[str, bool, str]] = []
    ep = win.control_panel.experiment_panel

    # --- Check 12: 录制入口、暂停单步、中途调参+变dt、重置/换预设封存、超环形缓存与上限提示、保存/加载/非法文件 ---
    win.load_preset(2, auto_start=False)  # 实验 3: PD 快速回正 (dt=10ms)
    win.btn_record.click()  # 主界面底部明显录制入口
    rec_started_ok = win.recorder.active and win.lbl_rec_badge.isVisible()

    # 暂停态单步推进 3 步 (0.00, 0.01, 0.02)
    for _ in range(3):
        win.btn_step.click()
    step_rec_ok = win.recorder.sample_count == 3

    # 中途改 Kp 与控制周期 dt (10ms -> 30ms)，再推进 4 步
    win.control_panel.row_kp.spin.setValue(8.0)
    win.control_panel.row_dt.spin.setValue(30.0)
    for _ in range(4):
        win.btn_step.click()

    # 录制中点击重置：必须自动封存，不混淆实验、不静默丢记录
    count_before_reset = len(win._records)
    win.btn_reset.click()
    reset_auto_save_ok = (
        (not win.recorder.active)
        and (len(win._records) == count_before_reset + 1)
        and win.engine.sim_time_s == 0.0
    )
    rec_var = list(win._records.values())[-1]
    dt_diffs_ms = np.diff(rec_var.rel_t_s) * 1e3
    var_dt_ok = (
        rec_var.sample_count == 7
        and abs(float(dt_diffs_ms[0]) - 10.0) < 1e-6
        and abs(float(dt_diffs_ms[-1]) - 30.0) < 1e-6
        and rec_var.has_param_changes()
        and ("~" in rec_var.dt_summary_text())
    )

    # 录制中切换预设：同样自动封存不丢记录
    win.btn_record.click()
    for _ in range(15):
        win.engine.step_once()
    count_before_preset = len(win._records)
    win.load_preset(3, auto_start=False)
    preset_auto_save_ok = (not win.recorder.active) and (len(win._records) == count_before_preset + 1)

    # 超越环形缓存 + 显式上限自动封存（无静默截断）
    eng_small = SimulationEngine(LabParameters(), buffer_capacity=80)
    rec_lim = ExperimentRecorder(max_samples=120)
    rec_lim.start(name="上限测试", preset_tag="测试", initial_params=eng_small.params.to_dict())
    eng_small.add_sample_listener(lambda s: rec_lim.on_sample(s))
    for _ in range(140):
        eng_small.step_once()
    exceed_ring_ok = rec_lim.exceeds_ring_buffer(eng_small.buffer.capacity)
    hit_limit_ok = rec_lim.hit_limit and rec_lim.sample_count == 120
    rec_lim_obj = rec_lim.stop()
    limit_obj_ok = (
        rec_lim_obj is not None
        and rec_lim_obj.sample_count == 120
        and rec_lim_obj.hit_sample_limit
        and len(eng_small.buffer) == 80
    )

    # 本地保存 + 重新加载 + 非法文件明确拒绝
    with tempfile.TemporaryDirectory() as tmpd:
        tmp_dir = Path(tmpd)
        good_path = tmp_dir / "valid_record.json"
        win.save_record_to_file(rec_var.record_id, good_path)
        reloaded = win.load_record_from_file(good_path, auto_check=False)
        roundtrip_ok = (
            reloaded.sample_count == rec_var.sample_count
            and float(np.max(np.abs(reloaded.t_s - rec_var.t_s))) < 1e-12
            and float(np.max(np.abs(reloaded.theta_deg - rec_var.theta_deg))) < 1e-12
            and float(np.max(np.abs(reloaded.torque_sat_mnm - rec_var.torque_sat_mnm))) < 1e-12
            and len(reloaded.param_events) == len(rec_var.param_events)
        )

        # 7 类非法文件逐一验证明确抛出 RecordFormatError
        bad_cases: list[tuple[str, str]] = [
            ("bad_syntax.json", "{not valid json"),
            ("bad_ver.json", json.dumps({"schema_version": "unknown_v99", "initial_params": {}, "samples": {}})),
            ("empty_samples.json", json.dumps({
                "schema_version": "palm_quad_lab_record_v1",
                "initial_params": {},
                "samples": {k: [] for k in (
                    "t_s", "setpoint_deg", "theta_deg", "theta_meas_deg", "omega_deg_s",
                    "torque_cmd_mnm", "torque_sat_mnm", "torque_unsat_mnm", "torque_dist_mnm",
                    "p_mnm", "i_mnm", "d_mnm", "saturated"
                )},
            })),
        ]
        good_dict = rec_var.to_json_dict()
        # 长度不一致
        d_mismatch = json.loads(json.dumps(good_dict))
        d_mismatch["samples"]["theta_deg"].pop()
        bad_cases.append(("len_mismatch.json", json.dumps(d_mismatch)))
        # 非单调时间戳
        d_nonmono = json.loads(json.dumps(good_dict))
        d_nonmono["samples"]["t_s"][2] = d_nonmono["samples"]["t_s"][1]
        bad_cases.append(("non_mono.json", json.dumps(d_nonmono)))
        # NaN 数值
        d_nan = json.loads(json.dumps(good_dict))
        d_nan["samples"]["theta_deg"][0] = float("nan")
        bad_cases.append(("nan_val.json", json.dumps(d_nan, allow_nan=True)))

        rejected_count = 0
        for fname, content in bad_cases:
            p = tmp_dir / fname
            p.write_text(content, encoding="utf-8")
            try:
                ExperimentRecord.load_json(p)
            except RecordFormatError:
                rejected_count += 1
        try:
            ExperimentRecord.load_json(tmp_dir / "not_exists.json")
        except RecordFormatError:
            rejected_count += 1
        invalid_reject_ok = rejected_count == len(bad_cases) + 1

    c12_ok = (
        rec_started_ok and step_rec_ok and reset_auto_save_ok and var_dt_ok
        and preset_auto_save_ok and exceed_ring_ok and hit_limit_ok and limit_obj_ok
        and roundtrip_ok and invalid_reject_ok
    )
    out.append((
        "12. V0.2 录制/单步/变dt/重置封存/上限防截断/保存加载与非法文件校验",
        c12_ok,
        f"单步变dt={var_dt_ok}, 重置/切预设封存={reset_auto_save_ok and preset_auto_save_ok}, "
        f"超缓存+上限={exceed_ring_ok and limit_obj_ok}, 存取一致={roundtrip_ok}, 非法拒绝={rejected_count}/7",
    ))

    # 清理前面临时记录，准备录制 3 组代表性实验用于回放、多组对比和 V0.2 截图
    for rid in list(win._records.keys()):
        win.delete_record(rid)

    # 实验 A：PD 快速回正（dt=10ms, 1.8s, 180点）
    win.load_preset(2, auto_start=False)
    win.start_recording("实验A: PD 10ms")
    for _ in range(180):
        win.engine.step_once()
    rec_a = win.stop_recording("manual")

    # 实验 B：PID 消除持续偏置（dt=10ms, 3.0s, 300点）
    win.load_preset(3, auto_start=False)
    win.start_recording("实验B: PID 10ms 偏置")
    for _ in range(300):
        win.engine.step_once()
    rec_b = win.stop_recording("manual")

    # 实验 C：控制周期 40ms 滞后（dt=40ms, 2.4s, 60点）
    win.load_preset(7, auto_start=False)
    win.start_recording("实验C: PID 40ms 滞后")
    for _ in range(60):
        win.engine.step_once()
    rec_c = win.stop_recording("manual")

    assert rec_a is not None and rec_b is not None and rec_c is not None

    # --- Check 13: 独立真实时间戳回放（播放/暂停/拖动/变速/单帧/退出返回实时 + 隔离性） ---
    # 先把实时仿真推进到明确状态，用于检验回放结束零污染
    win.load_preset(2, auto_start=False)
    for _ in range(25):
        win.engine.step_once()
    live_t_before = win.engine.sim_time_s
    live_th_before = win.engine.latest_sample().theta_deg
    live_buf_before = len(win.engine.buffer)

    # 只读数组防污染验证
    readonly_ok = False
    try:
        rec_b.theta_deg[0] = 999.0
    except ValueError:
        readonly_ok = True

    # 选中实验 B 并通过按钮进入回放
    ep.record_list.setCurrentRow(1)
    ep.btn_replay.click()
    _pump(app, 4)
    entered_replay_ok = win.in_replay_mode and win.replay_bar.isVisible() and (not win.canvas._interactive)

    # 播放 + 2× 变速推进真实时间戳
    win.replay_bar.speed_combo.setCurrentIndex(3)  # 2×
    win.replay_bar.btn_play_pause.click()
    assert win._playback is not None
    for _ in range(10):
        win._playback.advance_real_time(0.05)  # 10 * 0.05 * 2 = 1.00 s
    win._refresh_replay_views(fit_full_range=False)
    speed_replay_ok = abs(win._playback.cursor_t_s - 1.0) < 0.02

    # 暂停 + 单帧步进 + 进度条拖动定位 + 视图同步验证
    win.replay_bar.btn_play_pause.click()
    idx_before_step = win._playback.cursor_index
    win.replay_bar.btn_next.click()
    idx_after_next = win._playback.cursor_index
    win.replay_bar.btn_prev.click()
    step_frame_ok = (idx_after_next == idx_before_step + 1) and (win._playback.cursor_index == idx_before_step)

    # 拖动滑块至约 25% 位置（0.75 s）并在 1280×720 下采集 V0.2 回放代表截图
    win.replay_bar.slider.setValue(2500)
    _pump(app, 4)
    pb_sample = win._playback.latest_sample()
    sync_replay_ok = (
        abs(win.canvas._sample.theta_deg - pb_sample.theta_deg) < 1e-9
        and abs(float(win.plot_widget.playhead_angle.value()) - win._playback.cursor_t_s) < 1e-6
    )

    # 截图 6：1280×720（紧凑屏）V0.2 独立回放模式（仅缺失或显式 --recapture-v02 时重采，避免旧图无关差异）
    v02_replay_path = SCREENSHOTS_DIR / "06_v02_replay_1280x720.png"
    if ("--recapture-v02" in sys.argv) or (not v02_replay_path.exists()):
        win.resize(1280, 720)
        win.control_panel.tabs.setCurrentIndex(3)
        win._refresh_replay_views(fit_full_range=True)
        _pump(app, 6)
        win.grab().save(str(v02_replay_path))

    # 退出回放回到实时仿真，校验实时仿真状态完全未受污染
    win.replay_bar.btn_exit.click()
    _pump(app, 4)
    exited_replay_ok = (
        (not win.in_replay_mode)
        and (not win.replay_bar.isVisible())
        and win.canvas._interactive
        and abs(win.engine.sim_time_s - live_t_before) < 1e-12
        and abs(win.engine.latest_sample().theta_deg - live_th_before) < 1e-12
        and len(win.engine.buffer) == live_buf_before
    )

    c13_ok = readonly_ok and entered_replay_ok and speed_replay_ok and step_frame_ok and sync_replay_ok and exited_replay_ok
    out.append((
        "13. V0.2 真实时间戳独立回放（播停/拖动/变速/单帧/退出与零污染）",
        c13_ok,
        f"只读保护={readonly_ok}, 2×变速={speed_replay_ok}, 单帧={step_frame_ok}, "
        f"画布曲线同步={sync_replay_ok}, 退出零污染={exited_replay_ok}",
    ))

    # --- Check 14: 多组实验同轴叠加对比（起点对齐、不同长度与采样间隔、选择/取消/删除） ---
    win.resize(1440, 860)
    win.control_panel.tabs.setCurrentIndex(3)
    ep.btn_compare.click()
    _pump(app, 6)

    cp_plot = win.comparison_plot
    curves_3_ok = (win.plot_stack.currentIndex() == 1) and (cp_plot.curve_count == 3)
    # 校验各自起点对齐 t=0、长度不同(180/300/60)、采样间隔不同(10ms/10ms/40ms)
    lens = []
    starts = []
    dts_ms = []
    for c in cp_plot._theta_curves:
        x_d, _y_d = c.getData()
        lens.append(len(x_d))
        starts.append(float(x_d[0]))
        dts_ms.append(float(np.median(np.diff(x_d)) * 1e3))
    align_diff_ok = (
        lens == [180, 300, 60]
        and all(abs(s) < 1e-12 for s in starts)
        and abs(dts_ms[0] - 10.0) < 1e-3
        and abs(dts_ms[2] - 40.0) < 1e-3
    )
    legend_txt = cp_plot.lbl_legend.text()
    legend_ok = ("PD 控" in legend_txt) and ("PID 控" in legend_txt) and ("dt=10ms" in legend_txt) and ("dt=40ms" in legend_txt)

    # 截图 5：1440×860 V0.2 多组实验同轴叠加对比（仅缺失或显式 --recapture-v02 时重采）
    v02_compare_path = SCREENSHOTS_DIR / "05_v02_compare_1440x860.png"
    if ("--recapture-v02" in sys.argv) or (not v02_compare_path.exists()):
        win.grab().save(str(v02_compare_path))

    # 取消勾选 1 组、取消全选、重新勾选 2 组并删除 1 组
    ep.set_record_checked(rec_c.record_id, False)
    uncheck_ok = cp_plot.curve_count == 2
    ep.btn_clear_checks.click()
    clear_ok = cp_plot.curve_count == 0
    ep.set_record_checked(rec_a.record_id, True)
    ep.set_record_checked(rec_b.record_id, True)
    ep.record_list.setCurrentRow(0)
    ep.btn_delete.click()
    delete_ok = (len(win._records) == 2) and (cp_plot.curve_count == 1)

    # 退出对比视图并清理测试记录，恢复干净环境给后续长期运行检查
    cp_plot.btn_back.click()
    back_live_ok = win.plot_stack.currentIndex() == 0
    for rid in list(win._records.keys()):
        win.delete_record(rid)

    c14_ok = curves_3_ok and align_diff_ok and legend_ok and uncheck_ok and clear_ok and delete_ok and back_live_ok
    out.append((
        "14. V0.2 多组对比（起点对齐/不同长度与dt/图例/选择取消删除）",
        c14_ok,
        f"3组叠加={curves_3_ok}, 长度{lens}+dt{[round(d) for d in dts_ms]}ms={align_diff_ok}, "
        f"图例={legend_ok}, 取消/清空/删除/返回={uncheck_ok and clear_ok and delete_ok and back_live_ok}",
    ))
    return out


def check_gui_and_capture() -> list[tuple[str, bool, str]]:
    """检查 1~5、8、10：启动真实 GUI，验证全部交互、同步、性能与多尺寸截图。"""
    results: list[tuple[str, bool, str]] = []
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)

    app = create_application(["verify_lab"])
    win = MainWindow()
    win._timer.stop()  # 测试中由脚本精确控制步进，避免计时竞态
    win.show()
    _pump(app, 6)

    # Check 1: 启动正常
    results.append(("1. 界面正常启动与渲染", win.isVisible() and win.width() >= 1080, f"尺寸 {win.width()}×{win.height()}"))

    # Check 2: 滑块/输入框/按钮双向同步
    cp = win.control_panel
    cp.row_kp.spin.setValue(9.5)
    kp_slider_ok = abs(cp.row_kp.value() - 9.5) < 1e-6 and abs(win.engine.params.kp * 1e3 - 9.5) < 1e-6
    cp.row_setpoint.slider.setValue(125)  # scale=10 -> 12.5°
    sp_sync_ok = abs(cp.row_setpoint.value() - 12.5) < 1e-6 and abs(win.engine.params.setpoint_deg - 12.5) < 1e-6
    cp.row_i_lim.spin.setValue(4.5)
    ilim_ok = abs(win.engine.params.integral_limit_nm * 1e3 - 4.5) < 1e-6
    cp.chk_anti_windup.setChecked(False)
    aw_ok = win.engine.params.anti_windup_enabled is False
    cp.row_inertia.spin.setValue(4.0)
    env_ok = abs(win.engine.params.inertia_kg_m2 * 1e5 - 4.0) < 1e-6
    cp.restoreDefaultControllerRequested.emit()
    cp.restoreDefaultEnvRequested.emit()
    restore_ok = abs(win.engine.params.kp * 1e3 - 5.625) < 1e-6 and abs(win.engine.params.inertia_kg_m2 * 1e5 - 2.5) < 1e-6
    all_ctrl_ok = kp_slider_ok and sp_sync_ok and ilim_ok and aw_ok and env_ok and restore_ok
    results.append((
        "2. 滑块/输入框/开关/恢复默认双向同步",
        all_ctrl_ok,
        f"Kp={kp_slider_ok}, Setpoint={sp_sync_ok}, I_lim={ilim_ok}, AW={aw_ok}, Env={env_ok}, Restore={restore_ok}",
    ))

    # Check 4: 暂停、单步、重置与状态清零
    win.pause_sim()
    t_before = win.engine.sim_time_s
    win.engine.advance_real_time(0.5)  # 暂停状态下必须不推进时间
    pause_ok = win.engine.sim_time_s == t_before

    win.step_sim()
    step_ok = abs(win.engine.sim_time_s - 0.010) < 1e-9 and len(win.engine.buffer) == 1

    # 多步推进并加载有偏置的 PID 使积分项非零，然后测试重置清零
    win.engine.update_environment_params(bias_torque_nm=0.002)
    for _ in range(80):
        win.engine.step_once()
    i_before_reset = win.engine.latest_sample().i_term_mnm
    win.reset_sim()
    reset_ok = (
        win.engine.sim_time_s == 0.0
        and len(win.engine.buffer) == 0
        and abs(win.engine.latest_sample().i_term_mnm) < 1e-9
        and abs(i_before_reset) > 0.1
    )
    results.append((
        "4. 暂停、单步与重置状态清零",
        pause_ok and step_ok and reset_ok,
        f"暂停停表={pause_ok}, 单步+10ms={step_ok}, 重置前I={i_before_reset:.2f}mNm->重置后清零={reset_ok}",
    ))

    # Check 3: 鼠标拖动横杆、拖动目标虚线与外力脉冲扰动
    win.load_preset(2, auto_start=False)  # PD 快速回正 (0°目标, 15°初始)
    _pump(app, 4)
    center, radius, beam_half = win.canvas._geometry_metrics()
    rad_now = math.radians(win.engine.latest_sample().theta_deg)
    grab_pt = QPointF(center.x() + beam_half * 0.6 * math.cos(rad_now), center.y() + beam_half * 0.6 * math.sin(rad_now))
    # 目标拖动到约 +35°
    drag_rad = math.radians(35.0)
    drag_pt = QPointF(center.x() + beam_half * 0.7 * math.cos(drag_rad), center.y() + beam_half * 0.7 * math.sin(drag_rad))

    ev_press = QMouseEvent(QMouseEvent.MouseButtonPress, grab_pt, grab_pt, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    ev_move = QMouseEvent(QMouseEvent.MouseMove, drag_pt, drag_pt, Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
    ev_rel = QMouseEvent(QMouseEvent.MouseButtonRelease, drag_pt, drag_pt, Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
    win.canvas.mousePressEvent(ev_press)
    win.canvas.mouseMoveEvent(ev_move)
    dragged_angle = win.engine.latest_sample().theta_deg
    is_manual_mode = win.engine.manual_dragging
    win.canvas.mouseReleaseEvent(ev_rel)
    _pump(app, 2)
    # 释放后推进 60 步（0.6 s）验证 PD 恢复至 0°
    for _ in range(60):
        win.engine.step_once()
    recovered_angle = win.engine.latest_sample().theta_deg

    # 拖动目标角度手柄至 -20°
    _, p_t_right = win.canvas._target_handle_points(center, radius)
    t_drag_rad = math.radians(-20.0)
    t_drag_pt = QPointF(center.x() + radius * 0.96 * math.cos(t_drag_rad), center.y() + radius * 0.96 * math.sin(t_drag_rad))
    win.canvas.mousePressEvent(QMouseEvent(QMouseEvent.MouseButtonPress, p_t_right, p_t_right, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    win.canvas.mouseMoveEvent(QMouseEvent(QMouseEvent.MouseMove, t_drag_pt, t_drag_pt, Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
    win.canvas.mouseReleaseEvent(QMouseEvent(QMouseEvent.MouseButtonRelease, t_drag_pt, t_drag_pt, Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
    dragged_sp = win.engine.params.setpoint_deg

    # 物理脉冲扰动验证
    win.load_preset(3, auto_start=False)  # PID 偏置
    win.engine.update_environment_params(bias_torque_nm=0.0)
    win.engine.trigger_impulse_disturbance(0.005, 0.15)
    win.engine.step_once()
    pulse_active_dist = win.engine.latest_sample().torque_dist_mnm

    drag_ok = is_manual_mode and (30.0 <= dragged_angle <= 40.0) and (abs(recovered_angle) < 1.0)
    sp_drag_ok = abs(dragged_sp - (-20.0)) <= 1.0
    pulse_ok = abs(pulse_active_dist - 5.0) < 1e-3
    results.append((
        "3. 鼠标拖杆/拖目标线/物理脉冲扰动",
        drag_ok and sp_drag_ok and pulse_ok,
        f"拖杆->{dragged_angle:.1f}°->0.6s恢复->{recovered_angle:.2f}°; 拖目标->{dragged_sp:.1f}°; 脉冲外扰={pulse_active_dist:.1f} mN·m",
    ))

    # Check 5: 实时曲线与物理状态同步 + CSV 导出
    win.load_preset(3, auto_start=False)  # 实验 4: PID 消除持续偏置
    for _ in range(300):  # 3.0 s
        win.engine.step_once()
    win._refresh_all_views(update_plot=True, force_metrics=True)
    _pump(app, 4)

    x_th, y_th = win.plot_widget.curve_theta.getData()
    x_tq, y_tq = win.plot_widget.curve_torque.getData()
    hist = win.engine.history_arrays(window_s=None)
    sync_ok = (
        len(y_th) == len(hist["theta_deg"])
        and abs(float(y_th[-1]) - float(hist["theta_deg"][-1])) < 1e-9
        and abs(float(y_tq[-1]) - float(hist["torque_sat_mnm"][-1])) < 1e-9
    )
    with tempfile.TemporaryDirectory() as tmpd:
        csv_file = Path(tmpd) / "test_export.csv"
        exported_rows = win.engine.export_csv(csv_file)
        csv_ok = csv_file.exists() and exported_rows == 300
    results.append((
        "5. 实时曲线与状态同步及 CSV 导出",
        sync_ok and csv_ok,
        f"曲线点数={len(y_th)}, 末点θ={y_th[-1]:+.4f}°, 导出CSV={exported_rows}行",
    ))

    # --- Check 10: 保留旧版 V0.1 截图不产生无关差异（仅缺失或显式 --recapture-v01 时重采） ---
    v01_files = (
        "01_main_1440x860_pid_bias.png",
        "02_presets_1440x860_windup.png",
        "03_compact_1280x720_noise_env.png",
        "04_wide_1600x920_p_oscillation.png",
    )
    need_v01 = ("--recapture-v01" in sys.argv) or any(not (SCREENSHOTS_DIR / fn).exists() for fn in v01_files)
    if need_v01:
        # 截图 1：1440×860 — 实验 4（PID 消除持续偏置，已稳定绿标 + I 项自动接管偏置曲线）
        win.resize(1440, 860)
        win.control_panel.tabs.setCurrentIndex(0)
        win.engine.running = True
        win._update_run_button_ui()
        win._refresh_all_views(update_plot=True, force_metrics=True)
        _pump(app, 6)
        win.grab().save(str(SCREENSHOTS_DIR / "01_main_1440x860_pid_bias.png"))

        # 截图 2：1440×860 — 教学实验预设标签页（实验 5：积分饱和）
        win.load_preset(4, auto_start=False)
        for _ in range(50):
            win.engine.step_once()
        win.engine.running = True
        win._update_run_button_ui()
        win.control_panel.tabs.setCurrentIndex(1)
        win._refresh_all_views(update_plot=True, force_metrics=True)
        _pump(app, 6)
        win.grab().save(str(SCREENSHOTS_DIR / "02_presets_1440x860_windup.png"))

        # 截图 3：1280×720（紧凑笔记本屏）— 实验 7（传感器噪声与微分放大）
        win.resize(1280, 720)
        win.load_preset(6, auto_start=False)
        for _ in range(250):
            win.engine.step_once()
        win.engine.running = True
        win._update_run_button_ui()
        win.control_panel.tabs.setCurrentIndex(2)
        win._refresh_all_views(update_plot=True, force_metrics=True)
        _pump(app, 6)
        win.grab().save(str(SCREENSHOTS_DIR / "03_compact_1280x720_noise_env.png"))

        # 截图 4：1600×920（大屏）— 实验 2（纯 P 振荡 + 控制器面板）
        win.resize(1600, 920)
        win.load_preset(1, auto_start=False)
        for _ in range(320):
            win.engine.step_once()
        win.engine.running = True
        win._update_run_button_ui()
        win.control_panel.tabs.setCurrentIndex(0)
        win._refresh_all_views(update_plot=True, force_metrics=True)
        _pump(app, 6)
        win.grab().save(str(SCREENSHOTS_DIR / "04_wide_1600x920_p_oscillation.png"))

    # --- Check 12, 13, 14: V0.2 录制 / 保存加载 / 独立回放 / 多组对比 ---
    results.extend(_check_v02_gui_and_capture(app, win))

    # --- Check 17: V0.3 主窗口虚拟串口入口、交互按钮路径、资源释放与代表截图 ---
    results.append(_check_v03_gui_and_capture(app, win))

    # --- Check 20: V0.4 三维姿态联动、视图切换连续性、相机恢复、切源/暂停/末帧/长时渲染与代表截图 ---
    results.append(_check_v04_gui_and_capture(app, win))

    # --- Check 22: V0.5 主界面传感器与滤波入口、控件隔离、读数/导出一致、切页释放与代表截图 ---
    results.append(_check_v05_gui_and_capture(app, win))

    # --- Check 24: V0.7 闭环实验入口、切页兼容、曲线/表/CSV 一致、高 DPI 截图 ---
    results.append(_check_v07_gui_and_capture(app, win))

    v02_files = (
        "05_v02_compare_1440x860.png",
        "06_v02_replay_1280x720.png",
    )
    v03_files = (
        "07_v03_virtual_serial_1440x860.png",
        "08_v03_virtual_serial_1280x720.png",
    )
    v04_files = (
        "09_v04_3d_attitude_1440x860.png",
        "10_v04_3d_attitude_1280x720.png",
    )
    v05_files = (
        "11_v05_sensor_filter_1440x860.png",
        "12_v05_sensor_filter_1280x720.png",
    )
    v07_files = (
        "13_v07_closed_loop_1440x860.png",
        "14_v07_closed_loop_1280x720.png",
    )
    shots_ok = all(
        (SCREENSHOTS_DIR / fn).exists() and (SCREENSHOTS_DIR / fn).stat().st_size > 20_000
        for fn in (v01_files + v02_files + v03_files + v04_files + v05_files + v07_files)
    )
    results.append((
        "10. 多窗口尺寸（1280/1440/1600）及 V0.2~V0.7 代表截图检查",
        shots_ok,
        f"V0.1(4) + V0.2(2) + V0.3(2) + V0.4(2) + V0.5(2) + V0.7(2) 完好存于 {SCREENSHOTS_DIR}",
    ))

    # Check 8: 持续运行（15,000 步 > 12,000 有界缓存容量）性能与内存稳定性
    win.load_preset(3, auto_start=False)
    tracemalloc.start()
    _, mem_before = tracemalloc.get_traced_memory()
    t0 = time.perf_counter()
    for step_i in range(15_000):
        win.engine.step_once()
        if step_i % 250 == 0:
            win._refresh_all_views(update_plot=True, force_metrics=(step_i % 500 == 0))
            _pump(app, 1)
    elapsed_s = time.perf_counter() - t0
    curr_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    buf_bounded = len(win.engine.buffer) == win.engine.buffer.capacity == 12_000
    avg_ms_per_render = (elapsed_s / 60.0) * 1000.0  # 60 次完整曲线+画布重绘+15000步物理
    mem_growth_mb = (curr_mem - mem_before) / (1024 * 1024)
    # Shared CI runners render in software and vary widely in speed; they may set
    # DRONELAB_PERF_SCALE (1 to 2) to widen only this wall-clock limit. Default 1 = 10 s.
    try:
        perf_scale = float(os.environ.get("DRONELAB_PERF_SCALE", "1"))
    except ValueError:
        perf_scale = 1.0
    if not math.isfinite(perf_scale) or not 1.0 <= perf_scale <= 2.0:
        perf_scale = 1.0
    time_limit_s = 10.0 * perf_scale
    perf_ok = buf_bounded and (elapsed_s < time_limit_s) and (mem_growth_mb < 15.0)
    results.append((
        "8. 长期连续运行有界缓存与流畅度检查",
        perf_ok,
        f"15,000步+60次全量重绘耗时 {elapsed_s:.2f}s/限{time_limit_s:g}s (均{avg_ms_per_render:.1f}ms/次), 缓存={len(win.engine.buffer)}/12000, 净增内存={mem_growth_mb:.2f} MB (峰值{peak_mem/1024/1024:.2f} MB)",
    ))

    # 正常关闭窗口并确认虚拟串口后台资源彻底释放
    win.close()
    _pump(app, 4)
    if win.virtual_serial_source.is_port_open or win.virtual_serial_source.is_worker_alive:
        results.append(("99. 关闭窗口后虚拟串口资源释放异常", False, "port或worker未释放"))
    return results


def check_v03_loopback_full_1300() -> tuple[bool, str]:
    """检查 15：真实 pyserial loop:// 全量 1,300 样本逐点一致、导出读回防覆盖与双轴订阅接口。"""
    orig = attitude_csv.load_samples(DEFAULT_SYNTHETIC_CSV)
    src = VirtualSerialAttitudeSource(DEFAULT_SYNTHETIC_CSV)

    received_sub: list[AttitudeSample] = []
    unsub = src.subscribe(received_sub.append)

    sid = src.connect_and_start(speed=2000.0, emit_boot_log=True)
    finished = src.wait_until_done(timeout_s=10.0)
    st = src.get_stats()
    got = src.get_samples()

    exact_len = len(got) == len(orig) == 1300
    max_dt = max((abs(g.t_us - o[0]) for g, o in zip(got, orig)), default=-1)
    max_dr = max((abs(g.roll_deg - o[1]) for g, o in zip(got, orig)), default=-1.0)
    max_dp = max((abs(g.pitch_deg - o[2]) for g, o in zip(got, orig)), default=-1.0)
    exact_vals = exact_len and (max_dt == 0) and (max_dr == 0.0) and (max_dp == 0.0)

    # 双轴订阅接口校验：严格不含 yaw_deg，支持取消订阅
    sub_ok = (
        len(received_sub) == 1300
        and received_sub[0].session_id == sid
        and received_sub[-1].t_us == orig[-1][0]
        and all((not hasattr(s, "yaw_deg")) and s.is_simulated for s in (received_sub[0], received_sub[-1]))
    )
    unsub()
    unsub_ok = len(src._subscribers) == 0

    # 导出 CSV 可被 attitude_csv.load_samples 原工具逐点读回，且默认拒绝静默覆盖
    with tempfile.TemporaryDirectory() as tmpd:
        out_csv = Path(tmpd) / "v03_exported.csv"
        exported = src.export_valid_csv(out_csv, overwrite=False)
        reloaded = attitude_csv.load_samples(out_csv)
        export_ok = (exported == 1300) and (reloaded == orig)
        no_overwrite_ok = False
        try:
            src.export_valid_csv(out_csv, overwrite=False)
        except FileExistsError:
            no_overwrite_ok = True

    released_ok = (not src.is_port_open) and (not src.is_worker_alive)
    bytes_ok = (st.bytes_sent > 25_000) and (st.bytes_sent == st.bytes_received)
    ok = (
        finished
        and st.state == "COMPLETED"
        and exact_vals
        and sub_ok
        and unsub_ok
        and export_ok
        and no_overwrite_ok
        and released_ok
        and bytes_ok
        and st.anomaly_count == 0
    )
    return ok, (
        f"1300帧一致={exact_vals}(Δt={max_dt},Δr={max_dr:.1e},Δp={max_dp:.1e}), "
        f"loop字节={st.bytes_received}B, 订阅无Yaw={sub_ok and unsub_ok}, 导出读回+防覆盖={export_ok and no_overwrite_ok}"
    )


def check_v03_anomaly_stream() -> tuple[bool, str]:
    """检查 16：真实 loop:// 异常字节流（启动日志/表头/分包粘包/坏行/重复与回退时间/末尾截断/新会话分离）。"""
    src = VirtualSerialAttitudeSource(DEFAULT_SYNTHETIC_CSV)
    raw_chunks = [
        b"I (100) attitude_bench: Calibrating MPU6050, x=0.01, y=0.02\r\n",
        b"t_us,roll_deg,pitch_deg\r\n",
        # 分包（3 段拼成 1 帧）
        b"10000,1.",
        b"50,-2",
        b".25\r\n",
        # 粘包（2 帧有效 + 1 帧 NaN 坏行）
        b"20000,2.50,-1.25\r\n25000,NaN,0.0\r\n30000,3.00,-0.50\r\n",
        # 坏行：列数错、负时间戳、非 ASCII
        b"35000,1.0\r\n-100,1.0,2.0\r\n\xff\xfe,1.0,2.0\r\n",
        # 重复时间戳 & 回退时间戳
        b"30000,9.99,9.99\r\n25000,8.88,8.88\r\n",
        # 流中再次出现表头 -> 区分新会话，避免旧会话数据污染
        b"t_us,roll_deg,pitch_deg\r\n",
        b"10000,-4.0,5.0\r\n20000,-3.5,4.5\r\n",
        # 末尾截断帧（无换行符）
        b"30000,-3.0",
    ]
    sid0 = src.connect_and_start(raw_byte_chunks=raw_chunks, chunk_size_limit=64)
    done = src.wait_until_done(timeout_s=5.0)
    st = src.get_stats()
    samples = src.get_samples()

    counts_ok = (
        st.session_id == sid0 + 1
        and st.session_resets == 1
        and st.header_count == 2
        and st.log_lines == 1
        and st.malformed_lines == 4
        and st.duplicate_timestamps == 1
        and st.rollback_timestamps == 1
        and st.truncated_frames == 1
    )
    clean_session_ok = (
        len(samples) == 2
        and [s.t_us for s in samples] == [10000, 20000]
        and [s.roll_deg for s in samples] == [-4.0, -3.5]
        and [s.pitch_deg for s in samples] == [5.0, 4.5]
        and all(s.session_id == sid0 + 1 for s in samples)
    )
    released_ok = (not src.is_port_open) and (not src.is_worker_alive)
    ok = done and st.state == "COMPLETED" and counts_ok and clean_session_ok and released_ok
    return ok, (
        f"新会话={st.session_resets}, 日志={st.log_lines}, 坏行={st.malformed_lines}, "
        f"重复={st.duplicate_timestamps}, 回退={st.rollback_timestamps}, 截断={st.truncated_frames}, "
        f"净有效帧={len(samples)}({clean_session_ok})"
    )


def _check_v03_gui_and_capture(app: QApplication, win: MainWindow) -> tuple[str, bool, str]:
    """检查 17：V0.3 主界面虚拟串口入口、按钮路径、切页释放资源、不破坏仿真/录制/回放状态及代表截图。"""
    # 先建立既有仿真与录制状态，验证切入/切出虚拟串口页完全不破坏原状态
    win.load_preset(2, auto_start=False)
    win.start_recording("V0.3隔离保护测试")
    for _ in range(20):
        win.engine.step_once()
    sim_t_before = win.engine.sim_time_s
    rec_active_before = win.recorder.active
    rec_cnt_before = win.recorder.sample_count

    # 通过主界面顶栏“虚拟串口”入口切换
    win.btn_view_vserial.click()
    _pump(app, 4)
    vs_page = win.virtual_serial_page
    entered_ok = (win.workspace_stack.currentIndex() == 1) and vs_page.isVisible()

    # 连接 -> 暂停 -> 继续 -> 停止按钮路径（1× 实时速率，确保状态转换清晰可测）
    vs_page.speed_combo.setCurrentIndex(1)  # 1×
    vs_page.btn_connect.click()
    _pump(app, 4)
    streaming_ok = vs_page.source.state == "STREAMING"
    vs_page.btn_pause.click()
    _pump(app, 2)
    paused_ok = vs_page.source.state == "PAUSED"
    vs_page.btn_pause.click()
    _pump(app, 2)
    resumed_ok = vs_page.source.state == "STREAMING"
    vs_page.btn_stop.click()
    _pump(app, 4)
    stopped_ok = (
        vs_page.source.state == "DISCONNECTED"
        and (not vs_page.source.is_port_open)
        and (not vs_page.source.is_worker_alive)
    )

    # 重播 / 重连跑完完整 1,300 帧并验证 Qt 信号与双轴曲线同步（通过 UI 下拉框切至 10× 约 1.3s 完成）
    qt_sig_samples: list[AttitudeSample] = []
    vs_page.attitudeSampleReceived.connect(qt_sig_samples.append)
    sid_before_replay = vs_page.source.get_stats().session_id
    vs_page.speed_combo.setCurrentIndex(4)  # 10× 极速
    vs_page.btn_replay.click()
    done = vs_page.source.wait_until_done(timeout_s=10.0)
    vs_page.refresh_from_source(force_plot=True)
    _pump(app, 6)
    vs_page.attitudeSampleReceived.disconnect(qt_sig_samples.append)

    st = vs_page.source.get_stats()
    rx_x, rx_roll = vs_page.curve_roll.getData()
    _px, rx_pitch = vs_page.curve_pitch.getData()
    replay_1300_ok = (
        done
        and st.state == "COMPLETED"
        and st.session_id == sid_before_replay + 1
        and st.valid_frames == 1300
        and len(rx_roll) == 1300
        and len(rx_pitch) == 1300
        and len(qt_sig_samples) == 1300
        and ("1,300" in vs_page.stat_labels["valid"].text())
    )

    # 采集 V0.3 代表截图（仅缺失或显式 --recapture-v03 时重采，避免无关二进制差异）
    v03_1440 = SCREENSHOTS_DIR / "07_v03_virtual_serial_1440x860.png"
    v03_1280 = SCREENSHOTS_DIR / "08_v03_virtual_serial_1280x720.png"
    if ("--recapture-v03" in sys.argv) or (not v03_1440.exists()) or (not v03_1280.exists()):
        win.lbl_rec_badge.setVisible(False)
        win.resize(1440, 860)
        _pump(app, 6)
        win.grab().save(str(v03_1440))

        win.resize(1280, 720)
        _pump(app, 6)
        win.grab().save(str(v03_1280))
        win.lbl_rec_badge.setVisible(rec_active_before)

    # 自定义本地 CSV 切换隔离验证：
    # 1) 加载非法 CSV 时必须保持旧源、旧有效样本、旧曲线与导出按钮完全可用；
    # 2) 成功切换至不同 CSV（3 帧）后、未点击连接前，必须清空旧样本/旧曲线/旧读数并禁用导出，消除“新源名配旧数据”歧义；
    # 3) 对新 CSV 点击连接/重播可完整收发 3 帧并重新启用导出；恢复默认源同样隔离清空。
    with tempfile.TemporaryDirectory() as tmpd:
        custom_ok_csv = Path(tmpd) / "custom_3.csv"
        custom_ok_csv.write_text(
            "t_us,roll_deg,pitch_deg\n10000,1.2,-0.8\n20000,1.5,-0.5\n30000,1.8,-0.2\n",
            encoding="utf-8",
        )
        custom_bad_csv = Path(tmpd) / "custom_bad.csv"
        custom_bad_csv.write_text("wrong,header,only\n1,2,3\n", encoding="utf-8")

        # 1) 非法 CSV 失败保留旧 1,300 帧数据可用
        bad_rejected = not vs_page.load_csv_file(custom_bad_csv)
        bad_kept_old_ok = (
            bad_rejected
            and vs_page.source.source_sample_count == 1300
            and vs_page.source.get_stats().valid_frames == 1300
            and len(vs_page.curve_roll.getData()[1]) == 1300
            and vs_page.btn_export_csv.isEnabled()
        )

        # 2) 切换至 3 帧有效 CSV（未连接前）：隔离旧数据，清曲线/读数，禁导出
        load_good_ok = vs_page.load_csv_file(custom_ok_csv)
        _pump(app, 2)
        c_roll_after = vs_page.curve_roll.getData()[1]
        c_pitch_after = vs_page.curve_pitch.getData()[1]
        isolated_before_connect_ok = (
            load_good_ok
            and vs_page.source.source_sample_count == 3
            and vs_page.source.get_stats().valid_frames == 0
            and (c_roll_after is None or len(c_roll_after) == 0)
            and (c_pitch_after is None or len(c_pitch_after) == 0)
            and vs_page.lbl_roll_val.text() == "--.--°"
            and (not vs_page.btn_export_csv.isEnabled())
            and ("0 / 3" in vs_page.stat_labels["valid"].text())
        )

        # 3) 对新 3 帧 CSV 连接重播并验证来源与帧数
        vs_page.btn_replay.click()
        done_3 = vs_page.source.wait_until_done(timeout_s=5.0)
        vs_page.refresh_from_source(force_plot=True)
        _pump(app, 2)
        st_3 = vs_page.source.get_stats()
        replay_3_ok = (
            done_3
            and st_3.state == "COMPLETED"
            and st_3.valid_frames == 3
            and ("custom_3.csv" in st_3.source_label)
            and vs_page.btn_export_csv.isEnabled()
        )

        # 4) 恢复默认模拟源并确认再次清空旧 3 帧
        restore_def_ok = (
            vs_page.restore_default_csv()
            and vs_page.source.source_sample_count == 1300
            and vs_page.source.get_stats().valid_frames == 0
            and (not vs_page.btn_export_csv.isEnabled())
        )
        load_bad_reject = bad_kept_old_ok and isolated_before_connect_ok and replay_3_ok

    # 启动实时流后切换回仿真页，验证立即释放 loop:// 资源且原仿真/录制状态零破坏
    vs_page.speed_combo.setCurrentIndex(1)  # 1×
    vs_page.btn_connect.click()
    _pump(app, 3)
    win.btn_view_sim.click()
    _pump(app, 4)
    switch_release_ok = (
        win.workspace_stack.currentIndex() == 0
        and (not vs_page.source.is_port_open)
        and (not vs_page.source.is_worker_alive)
        and abs(win.engine.sim_time_s - sim_t_before) < 1e-12
        and win.recorder.active == rec_active_before
        and win.recorder.sample_count == rec_cnt_before
    )

    # 清理临时录制并恢复默认窗口尺寸
    win.stop_recording("manual")
    for rid in list(win._records.keys()):
        win.delete_record(rid)
    win.resize(1440, 860)

    ok = (
        entered_ok
        and streaming_ok
        and paused_ok
        and resumed_ok
        and stopped_ok
        and replay_1300_ok
        and load_good_ok
        and load_bad_reject
        and restore_def_ok
        and switch_release_ok
    )
    return (
        "17. V0.3 主界面虚拟串口入口/按钮路径/本地CSV隔离/切页释放与状态隔离",
        ok,
        f"入口={entered_ok}, 连/停/续/断={streaming_ok and paused_ok and resumed_ok and stopped_ok}, "
        f"重播1300+曲线+信号={replay_1300_ok}, CSV失败保旧/切源隔离/重播3帧/恢复={load_bad_reject and restore_def_ok}, "
        f"切页释放+零破坏={switch_release_ok}",
    )


def check_v03_absolute_pacing() -> tuple[bool, str]:
    """检查 18：V0.3 绝对单调时钟调度（4× 1300 帧无累积漂移、暂停冻结、中途变速、长间隔快速中断）。"""
    # 18a. 4× 回环实测 1,300 帧总时长应接近 3.2475 s（原相对 sleep 漂移至 ~3.95 s）
    src = VirtualSerialAttitudeSource(DEFAULT_SYNTHETIC_CSV)
    arrivals: list[float] = []
    src.subscribe(lambda _s: arrivals.append(time.perf_counter()))
    src.connect_and_start(speed=4.0, emit_boot_log=True)
    done_4x = src.wait_until_done(timeout_s=8.0)
    elapsed_4x = (arrivals[-1] - arrivals[0]) if len(arrivals) == 1300 else -1.0
    pacing_4x_ok = done_4x and len(arrivals) == 1300 and abs(elapsed_4x - 3.2475) < 0.15

    with tempfile.TemporaryDirectory() as tmpd:
        tmp_dir = Path(tmpd)
        # 18b. 暂停时长冻结 + 中途变速验证（21 帧，总数据跨度 0.20 s）
        short_csv = tmp_dir / "short_200ms.csv"
        rows = ["t_us,roll_deg,pitch_deg"] + [f"{i * 10_000},{i * 0.1:.2f},0.0" for i in range(21)]
        short_csv.write_text("\n".join(rows) + "\n", encoding="utf-8")

        src_p = VirtualSerialAttitudeSource(short_csv)
        ts_p: list[float] = []
        src_p.subscribe(lambda _s: ts_p.append(time.perf_counter()))
        src_p.connect_and_start(speed=1.0, emit_boot_log=False)
        time.sleep(0.05)
        src_p.pause()
        time.sleep(0.15)
        src_p.resume()
        done_p = src_p.wait_until_done(timeout_s=3.0)
        dur_p = (ts_p[-1] - ts_p[0]) if len(ts_p) == 21 else -1.0
        # 0.20 s 数据 + 0.15 s 暂停 ≈ 0.35 s
        pause_ok = done_p and len(ts_p) == 21 and (0.31 <= dur_p <= 0.50)

        # 中途变速：0.5× 起步（理论 0.40 s），0.06 s 后切 4×（剩余约 0.17 s / 4 ≈ 0.043 s，总计 ≈ 0.10 s）
        src_s = VirtualSerialAttitudeSource(short_csv)
        ts_s: list[float] = []
        src_s.subscribe(lambda _s: ts_s.append(time.perf_counter()))
        src_s.connect_and_start(speed=0.5, emit_boot_log=False)
        time.sleep(0.06)
        src_s.set_speed(4.0)
        done_s = src_s.wait_until_done(timeout_s=3.0)
        dur_s = (ts_s[-1] - ts_s[0]) if len(ts_s) == 21 else -1.0
        mid_speed_ok = done_s and len(ts_s) == 21 and (0.07 <= dur_s <= 0.22)

        # 18c. 长间隔（10 s）快速中断验证
        gap_csv = tmp_dir / "long_gap.csv"
        gap_csv.write_text("t_us,roll_deg,pitch_deg\n0,0.0,0.0\n10000000,1.0,1.0\n", encoding="utf-8")
        src_g = VirtualSerialAttitudeSource(gap_csv)
        got_first = []
        src_g.subscribe(lambda s: got_first.append(s))
        src_g.connect_and_start(speed=1.0, emit_boot_log=False)
        t_wait = time.perf_counter()
        while not got_first and (time.perf_counter() - t_wait) < 1.0:
            time.sleep(0.005)
        t_disc = time.perf_counter()
        src_g.disconnect(reason="长间隔中断测试")
        disc_ms = (time.perf_counter() - t_disc) * 1000.0
        interrupt_ok = (len(got_first) == 1) and (disc_ms < 150.0) and (not src_g.is_port_open) and (not src_g.is_worker_alive)

    ok = pacing_4x_ok and pause_ok and mid_speed_ok and interrupt_ok
    return ok, (
        f"4×1300帧={elapsed_4x:.4f}s(目标3.2475s,{pacing_4x_ok}), "
        f"暂停冻结={dur_p:.3f}s({pause_ok}), 中途变速={dur_s:.3f}s({mid_speed_ok}), 长间隔中断={disc_ms:.1f}ms({interrupt_ok})"
    )


def check_v04_frd_geometry() -> tuple[bool, str]:
    """检查 19：V0.4 FRD 右手系几何变换（零位、双轴正负、复合角 Rz(0)Ry(p)Rx(r) 与屏幕投影方向）。"""
    # 19a. 零位恒等矩阵与正交性
    r0 = rotation_matrix_frd(0.0, 0.0)
    zero_ok = bool(np.allclose(r0, np.eye(3), atol=1e-12))

    # 19b. +roll (+30°) 右侧下沉 (+Z 增大)，-roll (-30°) 右侧抬起 (-Z 方向)
    v_right = np.array([0.0, 1.0, 0.0])
    v_left = np.array([0.0, -1.0, 0.0])
    v_nose = np.array([1.0, 0.0, 0.0])
    v_tail = np.array([-1.0, 0.0, 0.0])

    r_pos_roll = rotation_matrix_frd(30.0, 0.0)
    r_neg_roll = rotation_matrix_frd(-30.0, 0.0)
    pr_right = r_pos_roll @ v_right
    pr_left = r_pos_roll @ v_left
    nr_right = r_neg_roll @ v_right
    roll_ok = (
        abs(pr_right[2] - 0.5) < 1e-12  # +Z 向下 -> 右侧下沉
        and abs(pr_left[2] + 0.5) < 1e-12  # -Z 向上 -> 左侧抬起
        and abs(nr_right[2] + 0.5) < 1e-12  # -roll 右侧抬起
        and bool(np.allclose(r_pos_roll @ v_nose, v_nose, atol=1e-12))
    )

    # 19c. +pitch (+25°) 机头抬起 (-Z 方向)，-pitch (-25°) 机头下压 (+Z 方向)
    r_pos_pitch = rotation_matrix_frd(0.0, 25.0)
    r_neg_pitch = rotation_matrix_frd(0.0, -25.0)
    pp_nose = r_pos_pitch @ v_nose
    pp_tail = r_pos_pitch @ v_tail
    np_nose = r_neg_pitch @ v_nose
    s25 = math.sin(math.radians(25.0))
    pitch_ok = (
        abs(pp_nose[2] + s25) < 1e-12  # -Z 向上 -> 机头抬起
        and abs(pp_tail[2] - s25) < 1e-12  # +Z 向下 -> 机尾下沉
        and abs(np_nose[2] - s25) < 1e-12  # -pitch 机头下压
        and bool(np.allclose(r_pos_pitch @ v_right, v_right, atol=1e-12))
    )

    # 19d. 复合角 (+22°, -18°) 与 (-30°, +25°) 严格满足 Rz(0) @ Ry(p) @ Rx(r) 及 SO(3)
    comp_ok = True
    for r_deg, p_deg in ((22.0, -18.0), (-30.0, 25.0), (15.5, 12.25)):
        rr = rotation_matrix_frd(r_deg, p_deg)
        ref = rotation_matrix_frd(0.0, p_deg) @ rotation_matrix_frd(r_deg, 0.0)
        det = float(np.linalg.det(rr))
        ortho = bool(np.allclose(rr.T @ rr, np.eye(3), atol=1e-12))
        comp_ok = comp_ok and bool(np.allclose(rr, ref, atol=1e-12)) and abs(det - 1.0) < 1e-12 and ortho

    # 19e. 屏幕投影方向验证（正后上方相机 azim=0, elev=26）：
    #      +roll 时右侧屏幕 y 更大（更低），+pitch 时机头屏幕 y 更小（更高）
    cam = CameraState(azim_deg=0.0, elev_deg=26.0, distance=4.0)
    pts_roll = np.array([v_left, v_right]) @ rotation_matrix_frd(30.0, 0.0).T
    _sx_r, sy_r, _zc_r = cam.project_points(pts_roll, 800.0, 600.0)
    pts_pitch = np.array([v_nose, v_tail]) @ rotation_matrix_frd(0.0, 25.0).T
    _sx_p, sy_p, _zc_p = cam.project_points(pts_pitch, 800.0, 600.0)
    proj_ok = bool(sy_r[1] > sy_r[0]) and bool(sy_p[0] < sy_p[1])

    ok = zero_ok and roll_ok and pitch_ok and comp_ok and proj_ok
    return ok, (
        f"零位={zero_ok}, ±Roll={roll_ok}, ±Pitch={pitch_ok}, "
        f"复合角Rz(0)Ry(p)Rx(r)+SO(3)={comp_ok}, 投影方向={proj_ok}"
    )


def _check_v04_gui_and_capture(app: QApplication, win: MainWindow) -> tuple[str, bool, str]:
    """检查 20：V0.4 3D 姿态同流联动、视图切换连续性、相机交互/恢复、切源/暂停/末帧、长时渲染与代表截图。"""
    win.btn_view_vserial.click()
    _pump(app, 4)
    vs_page = win.virtual_serial_page
    a3d = vs_page.attitude_3d
    # 恢复干净默认模拟源等待态（隔离前序 Check 17 的残留帧）
    vs_page.restore_default_csv()
    _pump(app, 2)

    # 默认处于 3D + 曲线联动视图，等待态显示 0°/0° 且 Yaw 固定 0° 参考
    default_view_ok = (
        vs_page.view_mode == "split"
        and vs_page.attitude_3d_card.isVisible()
        and vs_page.plot_card.isVisible()
        and (not a3d.has_data)
        and a3d.yaw_ref_deg == 0.0
        and ("0.00" in vs_page.lbl_yaw_ref_val.text())
    )

    # 启动默认模拟源（10× 快速推进至显著复合倾角区间：SYNTHETIC_attitude.csv 约 t=10s 处 roll≈+22°, pitch≈-18°）
    vs_page.speed_combo.setCurrentIndex(4)  # 10×
    vs_page.btn_connect.click()
    t_start = time.perf_counter()
    tilted_reached = False
    while (time.perf_counter() - t_start) < 6.0:
        _pump(app, 2)
        vs_page.refresh_from_source(force_plot=False)
        lat = vs_page.source.latest_attitude()
        if lat is not None and abs(lat.roll_deg) >= 18.0 and abs(lat.pitch_deg) >= 14.0:
            vs_page.btn_pause.click()
            vs_page.refresh_from_source(force_plot=True)
            _pump(app, 4)
            tilted_reached = True
            break
        if vs_page.source.state == "COMPLETED":
            break
        time.sleep(0.01)

    lat_paused = vs_page.source.latest_attitude()
    rx_t, rx_r = vs_page.curve_roll.getData()
    _pt, rx_p = vs_page.curve_pitch.getData()
    sync_paused_ok = (
        tilted_reached
        and vs_page.source.state == "PAUSED"
        and lat_paused is not None
        and a3d.has_data
        and abs(a3d.roll_deg - lat_paused.roll_deg) < 1e-9
        and abs(a3d.pitch_deg - lat_paused.pitch_deg) < 1e-9
        and len(rx_r) > 0
        and abs(float(rx_r[-1]) - lat_paused.roll_deg) < 1e-9
        and abs(float(rx_p[-1]) - lat_paused.pitch_deg) < 1e-9
        and (f"{lat_paused.roll_deg:+7.2f}°" == vs_page.lbl_roll_val.text())
        and (f"{lat_paused.pitch_deg:+7.2f}°" == vs_page.lbl_pitch_val.text())
    )

    # 采集 V0.4 显著复合倾角代表截图（1440×860 与 1280×720，含真实 Windows 字体）
    v04_1440 = SCREENSHOTS_DIR / "09_v04_3d_attitude_1440x860.png"
    v04_1280 = SCREENSHOTS_DIR / "10_v04_3d_attitude_1280x720.png"
    if ("--recapture-v04" in sys.argv) or (not v04_1440.exists()) or (not v04_1280.exists()):
        a3d.reset_camera()
        vs_page.set_view_mode("split")
        win.resize(1440, 860)
        _pump(app, 6)
        win.grab().save(str(v04_1440))

        win.resize(1280, 720)
        _pump(app, 6)
        win.grab().save(str(v04_1280))
        win.resize(1440, 860)
        _pump(app, 4)

    # 视图切换连续性验证（3D+曲线 -> 3D姿态 -> 双轴曲线 -> 3D+曲线）：会话/暂停/时钟/帧数零中断
    sid_before = vs_page.source.get_stats().session_id
    cnt_before = vs_page.source.get_stats().valid_frames
    vs_page.btn_mode_3d.click()
    _pump(app, 2)
    mode_3d_ok = (vs_page.view_mode == "3d") and vs_page.attitude_3d_card.isVisible() and (not vs_page.plot_card.isVisible())
    vs_page.btn_mode_plot.click()
    _pump(app, 2)
    mode_plot_ok = (vs_page.view_mode == "plot") and (not vs_page.attitude_3d_card.isVisible()) and vs_page.plot_card.isVisible()
    vs_page.btn_mode_split.click()
    _pump(app, 2)
    switch_cont_ok = (
        mode_3d_ok
        and mode_plot_ok
        and vs_page.view_mode == "split"
        and vs_page.source.state == "PAUSED"
        and vs_page.source.get_stats().session_id == sid_before
        and vs_page.source.get_stats().valid_frames == cnt_before
    )

    # 相机拖拽绕看、滚轮缩放与一键恢复视角（绝不改动姿态数据）
    roll_before_cam = a3d.roll_deg
    pitch_before_cam = a3d.pitch_deg
    p_press = QPointF(a3d.width() * 0.5, a3d.height() * 0.5)
    p_drag = QPointF(a3d.width() * 0.5 + 80.0, a3d.height() * 0.5 - 40.0)
    a3d.mousePressEvent(QMouseEvent(QMouseEvent.MouseButtonPress, p_press, p_press, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    a3d.mouseMoveEvent(QMouseEvent(QMouseEvent.MouseMove, p_drag, p_drag, Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
    a3d.mouseReleaseEvent(QMouseEvent(QMouseEvent.MouseButtonRelease, p_drag, p_drag, Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
    from PySide6.QtCore import QPoint
    a3d.wheelEvent(QWheelEvent(p_press, p_press, QPoint(0, 0), QPoint(0, 120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
    _pump(app, 2)
    cam_moved = (
        abs(a3d.camera.azim_deg - DEFAULT_CAMERA_AZIM_DEG) > 5.0
        and abs(a3d.camera.elev_deg - DEFAULT_CAMERA_ELEV_DEG) > 5.0
        and abs(a3d.camera.distance - DEFAULT_CAMERA_DISTANCE) > 0.1
        and abs(a3d.roll_deg - roll_before_cam) < 1e-12
        and abs(a3d.pitch_deg - pitch_before_cam) < 1e-12
    )
    vs_page.btn_reset_camera.click()
    _pump(app, 2)
    cam_reset_ok = (
        cam_moved
        and abs(a3d.camera.azim_deg - DEFAULT_CAMERA_AZIM_DEG) < 1e-9
        and abs(a3d.camera.elev_deg - DEFAULT_CAMERA_ELEV_DEG) < 1e-9
        and abs(a3d.camera.distance - DEFAULT_CAMERA_DISTANCE) < 1e-9
        and abs(a3d.roll_deg - roll_before_cam) < 1e-12
        and abs(a3d.pitch_deg - pitch_before_cam) < 1e-12
    )

    # 恢复播放至自然结束：保留末帧
    vs_page.btn_pause.click()
    done_all = vs_page.source.wait_until_done(timeout_s=8.0)
    vs_page.refresh_from_source(force_plot=True)
    _pump(app, 3)
    lat_end = vs_page.source.latest_attitude()
    end_hold_ok = (
        done_all
        and vs_page.source.state == "COMPLETED"
        and lat_end is not None
        and a3d.has_data
        and abs(a3d.roll_deg - lat_end.roll_deg) < 1e-9
        and abs(a3d.pitch_deg - lat_end.pitch_deg) < 1e-9
    )

    # 切换自定义 CSV：切源立即清空 3D 与曲线，连接重播后 3D 与自定义大倾角严格一致
    with tempfile.TemporaryDirectory() as tmpd:
        custom_csv = Path(tmpd) / "v04_tilt.csv"
        custom_csv.write_text(
            "t_us,roll_deg,pitch_deg\n"
            "0,0.0,0.0\n"
            "10000,-15.0,10.5\n"
            "20000,-28.5,21.0\n",
            encoding="utf-8",
        )
        loaded_ok = vs_page.load_csv_file(custom_csv)
        _pump(app, 2)
        cleared_ok = loaded_ok and (not a3d.has_data) and (a3d.roll_deg == 0.0) and (a3d.pitch_deg == 0.0)

        vs_page.btn_replay.click()
        done_c = vs_page.source.wait_until_done(timeout_s=5.0)
        vs_page.refresh_from_source(force_plot=True)
        _pump(app, 2)
        custom_sync_ok = (
            done_c
            and a3d.has_data
            and abs(a3d.roll_deg - (-28.5)) < 1e-9
            and abs(a3d.pitch_deg - 21.0) < 1e-9
        )
        vs_page.restore_default_csv()
        _pump(app, 2)
        restored_clear_ok = (not a3d.has_data) and (a3d.roll_deg == 0.0)

    # 长时高频 3D 重绘性能与内存平稳性（200 帧连续姿态变化 + 完整重绘；测速与内存分步避免 tracemalloc 拖慢计时）
    t_r0 = time.perf_counter()
    for i in range(200):
        ang = i * 0.12
        a3d.set_pose_direct(25.0 * math.sin(ang), 20.0 * math.cos(ang))
        a3d.repaint()
    render_s = time.perf_counter() - t_r0
    render_ms = (render_s / 200.0) * 1000.0

    tracemalloc.start()
    _, m0 = tracemalloc.get_traced_memory()
    for i in range(40):
        ang = i * 0.25
        a3d.set_pose_direct(25.0 * math.sin(ang), 20.0 * math.cos(ang))
        a3d.repaint()
    m1, _mp = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    mem_delta_mb = (m1 - m0) / (1024 * 1024)
    long_3d_ok = (render_s < 4.0) and (mem_delta_mb < 5.0)

    # 切回仿真页并恢复等待态，不留后台线程
    a3d.set_attitude_sample(None, stream_state="DISCONNECTED")
    win.btn_view_sim.click()
    _pump(app, 3)

    ok = (
        default_view_ok
        and sync_paused_ok
        and switch_cont_ok
        and cam_reset_ok
        and end_hold_ok
        and cleared_ok
        and custom_sync_ok
        and restored_clear_ok
        and long_3d_ok
    )
    return (
        "20. V0.4 三维姿态联动/视图切换连续性/相机恢复/自定义CSV/长时重绘与截图",
        ok,
        f"默认联动={default_view_ok}, 暂停同步(R={lat_paused.roll_deg if lat_paused else 0:+.1f}°,P={lat_paused.pitch_deg if lat_paused else 0:+.1f}°)={sync_paused_ok}, "
        f"切视图连续={switch_cont_ok}, 相机恢复隔离={cam_reset_ok}, 末帧保持={end_hold_ok}, "
        f"切源清空+自定义CSV={cleared_ok and custom_sync_ok and restored_clear_ok}, "
        f"200帧3D重绘={render_ms:.2f}ms/帧(Δmem={mem_delta_mb:.2f}MB,{long_3d_ok})",
    )


def check_v05_sensor_filter_math() -> tuple[bool, str]:
    """检查 21：V0.5 理想无噪静止、纯恒偏 bias×t、种子/参数隔离、静态降噪与动态滞后取舍、因果性与互补滤波。"""
    # 21a. 理想无噪静止（12.5°）：全零误差、静止滞后无定义 (None)
    ds_ideal = generate_sensor_dataset(
        SensorSimParams(
            trajectory="stationary",
            amplitude_deg=12.5,
            sample_rate_hz=100.0,
            duration_s=10.0,
            acc_noise_std_deg=0.0,
            gyro_noise_std_deg_s=0.0,
            gyro_bias_deg_s=0.0,
            gyro_rw_std_deg_s_sqrt_s=0.0,
        )
    )
    res_ideal = evaluate_filters(ds_ideal, FilterParams(ma_window=15, lpf_cutoff_hz=2.0, cf_alpha=0.98))
    ideal_ok = all(
        m.rmse_deg < 1e-12 and abs(m.end_error_deg) < 1e-12 and m.lag_ms is None
        for m in res_ideal.metrics.values()
    )

    # 21b. 纯恒偏（正偏 +2.0 °/s 与负偏 -1.5 °/s，10 s）：陀螺积分误差精确等于 bias × t，互补滤波有界
    bias_checks = []
    for bias in (2.0, -1.5):
        ds_b = generate_sensor_dataset(
            SensorSimParams(
                trajectory="stationary",
                amplitude_deg=0.0,
                sample_rate_hz=100.0,
                duration_s=10.0,
                acc_noise_std_deg=0.0,
                gyro_noise_std_deg_s=0.0,
                gyro_bias_deg_s=bias,
                gyro_rw_std_deg_s_sqrt_s=0.0,
            )
        )
        res_b = evaluate_filters(ds_b, FilterParams(ma_window=15, lpf_cutoff_hz=2.0, cf_alpha=0.98))
        expected_end = bias * 10.0
        max_lin_err = float(np.max(np.abs(res_b.errors["gyro_int"] - bias * ds_b.t_s)))
        tau_cf = res_b.filter_params.cf_time_constant_s(ds_b.dt_s)
        cf_end = res_b.metrics["cf"].end_error_deg
        # 10 s >> τ_cf (0.49 s)，互补滤波稳态偏差应逼近 bias * τ_cf 且远小于陀螺积分
        bias_checks.append(
            abs(res_b.metrics["gyro_int"].end_error_deg - expected_end) < 1e-9
            and max_lin_err < 1e-9
            and abs(cf_end - bias * tau_cf) < 0.05
            and abs(cf_end) < abs(expected_end) * 0.1
        )
    bias_ok = all(bias_checks)

    # 21c. 随机种子复现性与滤波参数隔离（调滤波参数不重抽样）
    sp_s = SensorSimParams(
        trajectory="sine",
        amplitude_deg=20.0,
        sine_freq_hz=0.5,
        random_seed=20260504,
        acc_noise_std_deg=2.0,
        gyro_noise_std_deg_s=0.4,
        gyro_bias_deg_s=1.0,
        gyro_rw_std_deg_s_sqrt_s=0.15,
    )
    ds_a = generate_sensor_dataset(sp_s)
    ds_a2 = generate_sensor_dataset(sp_s)
    ds_diff = generate_sensor_dataset(SensorSimParams(**{**sp_s.__dict__, "random_seed": 20260599}))
    seed_repro_ok = (
        bool(np.array_equal(ds_a.acc_angle_deg, ds_a2.acc_angle_deg))
        and bool(np.array_equal(ds_a.gyro_rate_deg_s, ds_a2.gyro_rate_deg_s))
        and (not bool(np.array_equal(ds_a.acc_angle_deg, ds_diff.acc_angle_deg)))
    )

    exp = SensorFilterExperiment(sim_params=sp_s, filter_params=FilterParams(ma_window=10, lpf_cutoff_hz=2.0, cf_alpha=0.98))
    gen_before = exp.generation_count
    acc_before = exp.dataset.acc_angle_deg.copy()
    gyro_before = exp.dataset.gyro_rate_deg_s.copy()
    exp.update_filter_params(ma_window=40, lpf_cutoff_hz=0.8, cf_alpha=0.95)
    iso_ok = (
        exp.generation_count == gen_before
        and bool(np.array_equal(exp.dataset.acc_angle_deg, acc_before))
        and bool(np.array_equal(exp.dataset.gyro_rate_deg_s, gyro_before))
    )

    # 21d. 静态降噪 vs 动态滞后取舍 + 不把稳态偏差当延迟
    ds_stat = generate_sensor_dataset(
        SensorSimParams(
            trajectory="stationary",
            amplitude_deg=0.0,
            random_seed=20260501,
            acc_noise_std_deg=2.5,
            gyro_noise_std_deg_s=0.3,
        )
    )
    r_stat_fast = evaluate_filters(ds_stat, FilterParams(ma_window=5, lpf_cutoff_hz=6.0, cf_alpha=0.98))
    r_stat_slow = evaluate_filters(ds_stat, FilterParams(ma_window=35, lpf_cutoff_hz=0.8, cf_alpha=0.98))
    static_denoise_ok = (
        r_stat_slow.metrics["ma"].rmse_deg < r_stat_fast.metrics["ma"].rmse_deg < r_stat_fast.metrics["acc"].rmse_deg
        and r_stat_slow.metrics["lpf"].rmse_deg < r_stat_fast.metrics["lpf"].rmse_deg < r_stat_fast.metrics["acc"].rmse_deg
    )

    ds_step = generate_sensor_dataset(
        SensorSimParams(
            trajectory="smooth_step",
            amplitude_deg=25.0,
            step_time_s=2.0,
            step_rise_s=0.40,
            random_seed=20260503,
            acc_noise_std_deg=0.0,
            gyro_noise_std_deg_s=0.0,
            gyro_bias_deg_s=2.0,  # 故意叠加恒偏检验“稳态偏差不当延迟”
            gyro_rw_std_deg_s_sqrt_s=0.0,
        )
    )
    r_step_fast = evaluate_filters(ds_step, FilterParams(ma_window=5, lpf_cutoff_hz=6.0, cf_alpha=0.98))
    r_step_slow = evaluate_filters(ds_step, FilterParams(ma_window=35, lpf_cutoff_hz=0.8, cf_alpha=0.98))
    lag_ma_f = r_step_fast.metrics["ma"].lag_ms
    lag_ma_s = r_step_slow.metrics["ma"].lag_ms
    lag_lpf_f = r_step_fast.metrics["lpf"].lag_ms
    lag_lpf_s = r_step_slow.metrics["lpf"].lag_ms
    lag_cf = r_step_slow.metrics["cf"].lag_ms
    lag_gyro_drift = r_step_slow.metrics["gyro_int"].lag_ms
    dynamic_tradeoff_ok = (
        lag_ma_f is not None
        and lag_ma_s is not None
        and lag_lpf_f is not None
        and lag_lpf_s is not None
        and lag_ma_s > lag_ma_f + 80.0
        and lag_lpf_s > lag_lpf_f + 80.0
        # 互补滤波虽有约 +0.98° 稳态偏差，但响应滞后接近 0 ms，绝不把稳态偏差当延迟
        and lag_cf is not None
        and abs(lag_cf) < 15.0
        # 持续线性漂移的陀螺积分无稳态平台，必须返回 None (—)
        and lag_gyro_drift is None
    )

    # 21e. 互补滤波综合优势（正弦 + 噪声 + 零偏/游走）
    r_sine = evaluate_filters(ds_a, FilterParams(ma_window=20, lpf_cutoff_hz=1.5, cf_alpha=0.98))
    cf_m = r_sine.metrics["cf"]
    acc_m = r_sine.metrics["acc"]
    gyro_m = r_sine.metrics["gyro_int"]
    lpf_m = r_sine.metrics["lpf"]
    cf_adv_ok = (
        cf_m.rmse_deg < acc_m.rmse_deg
        and cf_m.rmse_deg < gyro_m.rmse_deg
        and cf_m.lag_ms is not None
        and lpf_m.lag_ms is not None
        and abs(cf_m.lag_ms) < abs(lpf_m.lag_ms) * 0.25
    )

    # 21f. 严格因果性与边界条件（修改未来样本 k>200 绝不影响 k<=200；N=1/α=0 退化）
    acc_mod = ds_a.acc_angle_deg.copy()
    gyro_mod = ds_a.gyro_rate_deg_s.copy()
    acc_mod[201:] += 999.0
    gyro_mod[201:] -= 500.0
    ma_1 = causal_moving_average(ds_a.acc_angle_deg, 25)
    ma_2 = causal_moving_average(acc_mod, 25)
    lpf_1 = first_order_low_pass(ds_a.acc_angle_deg, ds_a.dt_s, 1.5)
    lpf_2 = first_order_low_pass(acc_mod, ds_a.dt_s, 1.5)
    cf_1 = complementary_filter(ds_a.acc_angle_deg, ds_a.gyro_rate_deg_s, ds_a.dt_s, 0.98)
    cf_2 = complementary_filter(acc_mod, gyro_mod, ds_a.dt_s, 0.98)
    causal_ok = (
        float(np.max(np.abs(ma_1[:201] - ma_2[:201]))) == 0.0
        and float(np.max(np.abs(lpf_1[:201] - lpf_2[:201]))) == 0.0
        and float(np.max(np.abs(cf_1[:201] - cf_2[:201]))) == 0.0
        and bool(np.array_equal(causal_moving_average(ds_a.acc_angle_deg, 1), ds_a.acc_angle_deg))
        and bool(np.array_equal(complementary_filter(ds_a.acc_angle_deg, ds_a.gyro_rate_deg_s, ds_a.dt_s, 0.0), ds_a.acc_angle_deg))
    )

    # 21g. 阶跃/平滑阶跃同口径 50% 过点零偏差回归（100Hz/20Hz、非对齐时刻、负幅值、15点MA≈70ms、不截断负值）
    from sensor_filter_lab import compute_response_lag_ms
    zero_lag_cases = [
        SensorSimParams(trajectory="step", amplitude_deg=25.0, step_time_s=2.0, sample_rate_hz=100.0, acc_noise_std_deg=0.0, gyro_noise_std_deg_s=0.0, gyro_bias_deg_s=0.0, gyro_rw_std_deg_s_sqrt_s=0.0),
        SensorSimParams(trajectory="step", amplitude_deg=25.0, step_time_s=2.0, sample_rate_hz=20.0, acc_noise_std_deg=0.0, gyro_noise_std_deg_s=0.0, gyro_bias_deg_s=0.0, gyro_rw_std_deg_s_sqrt_s=0.0),
        SensorSimParams(trajectory="step", amplitude_deg=-25.0, step_time_s=2.003, sample_rate_hz=100.0, acc_noise_std_deg=0.0, gyro_noise_std_deg_s=0.0, gyro_bias_deg_s=0.0, gyro_rw_std_deg_s_sqrt_s=0.0),
        SensorSimParams(trajectory="smooth_step", amplitude_deg=-20.0, step_time_s=2.004, step_rise_s=0.40, sample_rate_hz=100.0, acc_noise_std_deg=0.0, gyro_noise_std_deg_s=0.0, gyro_bias_deg_s=0.0, gyro_rw_std_deg_s_sqrt_s=0.0),
    ]
    step_zero_ok = True
    ma15_lag_ms = None
    for idx_c, sp_c in enumerate(zero_lag_cases):
        ds_c = generate_sensor_dataset(sp_c)
        res_c = evaluate_filters(ds_c, FilterParams(ma_window=15, lpf_cutoff_hz=2.0, cf_alpha=0.98))
        for k in ("acc", "gyro_int", "cf"):
            lg = res_c.metrics[k].lag_ms
            if lg is None or abs(lg) > 1e-9:
                step_zero_ok = False
        if idx_c == 0:
            ma15_lag_ms = res_c.metrics["ma"].lag_ms
            # 确认不靠截断负数掩盖：提前 1 步的人工曲线应如实返回约 -10 ms
            lead_est = np.roll(ds_c.theta_true_deg, -1)
            lead_est[-1] = ds_c.theta_true_deg[-1]
            lead_lag = compute_response_lag_ms(ds_c, lead_est)
            if lead_lag is None or abs(lead_lag - (-10.0)) > 1e-6:
                step_zero_ok = False
    ma15_70ms_ok = (ma15_lag_ms is not None) and (abs(ma15_lag_ms - 70.0) < 1.0)

    ok = (
        ideal_ok
        and bias_ok
        and seed_repro_ok
        and iso_ok
        and static_denoise_ok
        and dynamic_tradeoff_ok
        and cf_adv_ok
        and causal_ok
        and step_zero_ok
        and ma15_70ms_ok
    )
    return (
        ok,
        f"无噪静止={ideal_ok}, 纯恒偏bias×t={bias_ok}, 种子/隔离={seed_repro_ok and iso_ok}, "
        f"静降噪/动滞后/无偏误判={static_denoise_ok and dynamic_tradeoff_ok}"
        f"(MA滞后 {lag_ma_f:.0f}->{lag_ma_s:.0f}ms, CF滞后 {lag_cf:+.1f}ms), "
        f"理想阶跃零延迟+MA15={ma15_lag_ms:.1f}ms({step_zero_ok and ma15_70ms_ok}), "
        f"互补优势(CF={cf_m.rmse_deg:.2f}° vs Acc={acc_m.rmse_deg:.2f}°/Gyro={gyro_m.rmse_deg:.2f}°)={cf_adv_ok}, "
        f"因果边界={causal_ok}",
    )


def _check_v05_gui_and_capture(app: QApplication, win: MainWindow) -> tuple[str, bool, str]:
    """检查 22：V0.5 主窗口入口、切页释放虚拟串口、控件同步/采样隔离、GUI读数与CSV一致、代表截图。"""
    import csv

    # 记录仿真页状态以确认切页零破坏
    win.btn_view_sim.click()
    _pump(app, 2)
    sim_t_before = win.engine.sim_time_s
    sim_buf_before = len(win.engine.buffer)

    # 先进入虚拟串口页并连接，再切到传感器与滤波页，确认虚拟串口被自动释放
    win.btn_view_vserial.click()
    _pump(app, 2)
    win.virtual_serial_page.btn_connect.click()
    _pump(app, 4)
    vserial_was_active = win.virtual_serial_page.source.state in ("STREAMING", "COMPLETED")

    win.btn_view_filter.click()
    _pump(app, 4)
    sf = win.sensor_filter_page
    entry_and_release_ok = (
        vserial_was_active
        and win.workspace_stack.currentIndex() == 2
        and win.btn_view_filter.isChecked()
        and win.virtual_serial_page.source.state == "DISCONNECTED"
        and abs(win.engine.sim_time_s - sim_t_before) < 1e-12
        and len(win.engine.buffer) == sim_buf_before
    )

    # 采集 V0.5 1440×860（预设 4 互补融合）与 1280×720（预设 3 动态滞后阶跃）代表截图（不覆写旧版截图）
    v05_1440 = SCREENSHOTS_DIR / "11_v05_sensor_filter_1440x860.png"
    v05_1280 = SCREENSHOTS_DIR / "12_v05_sensor_filter_1280x720.png"
    if ("--recapture-v05" in sys.argv) or (not v05_1440.exists()) or (not v05_1280.exists()):
        sf.combo_preset.setCurrentIndex(3)  # 4. 互补融合（正弦）
        win.resize(1440, 860)
        _pump(app, 6)
        win.grab().save(str(v05_1440))

        sf.combo_preset.setCurrentIndex(2)  # 3. 动态平滑与滞后取舍（平滑阶跃）
        win.resize(1280, 720)
        _pump(app, 6)
        win.grab().save(str(v05_1280))

        win.resize(1440, 860)
        _pump(app, 4)

    # 交互检查：切预设 1 (静止) -> 核验静止滞后显示 "—"，再切预设 4 并调滤波滑块验证输入不重抽样
    sf.combo_preset.setCurrentIndex(0)
    _pump(app, 3)
    stat_texts = sf.metrics_table_texts()
    stat_lag_dash_ok = all(stat_texts[k]["lag"] == "—" for k in ESTIMATOR_KEYS)

    sf.combo_preset.setCurrentIndex(3)
    _pump(app, 3)
    gen_before = sf.experiment.generation_count
    acc_before = sf.experiment.dataset.acc_angle_deg.copy()
    sf.row_ma_window.spin.setValue(35)
    sf.row_lpf_cutoff.spin.setValue(0.80)
    sf.row_cf_alpha.spin.setValue(0.960)
    _pump(app, 3)
    filter_iso_gui_ok = (
        sf.experiment.generation_count == gen_before
        and bool(np.array_equal(sf.experiment.dataset.acc_angle_deg, acc_before))
        and sf.experiment.filter_params.ma_window == 35
        and abs(sf.experiment.filter_params.lpf_cutoff_hz - 0.80) < 1e-6
        and abs(sf.experiment.filter_params.cf_alpha - 0.960) < 1e-6
    )

    # 曲线显隐切换、无图内重复图例、短->长时长往返不污染参数、换种子、恢复预设
    no_inplot_legend_ok = sf.angle_plot.plotItem.legend is None

    sf.combo_preset.setCurrentIndex(2)  # 预设 3: 平滑阶跃 (step_time_s=2.0, duration=10.0)
    sf.row_step_rise.spin.setValue(1.80)
    _pump(app, 2)
    base_theta_10s = sf.experiment.dataset.theta_true_deg.copy()
    base_acc_10s = sf.experiment.dataset.acc_angle_deg.copy()

    sf.spin_duration.setValue(2.0)
    _pump(app, 2)
    clamped_sync_ok = (
        abs(sf.experiment.sim_params.step_time_s - 1.50) < 1e-6
        and abs(sf.experiment.sim_params.step_rise_s - 0.30) < 1e-6
        and abs(sf.row_step_rise.value() - 0.30) < 1e-6
    )

    sf.spin_duration.setValue(10.0)
    _pump(app, 2)
    roundtrip_ok = (
        clamped_sync_ok
        and abs(sf.experiment.sim_params.step_time_s - 2.00) < 1e-6
        and abs(sf.experiment.sim_params.step_rise_s - 1.80) < 1e-6
        and abs(sf.row_step_rise.value() - 1.80) < 1e-6
        and bool(np.array_equal(sf.experiment.dataset.theta_true_deg, base_theta_10s))
        and bool(np.array_equal(sf.experiment.dataset.acc_angle_deg, base_acc_10s))
    )

    sf.combo_preset.setCurrentIndex(3)
    _pump(app, 2)

    sf.curve_checks["acc"].setChecked(False)
    _pump(app, 2)
    curve_toggle_ok = (not sf.angle_curves["acc"].isVisible()) and (not sf.error_curves["acc"].isVisible())
    sf.curve_checks["acc"].setChecked(True)
    _pump(app, 2)

    seed_before = sf.experiment.sim_params.random_seed
    sf.btn_next_seed.click()
    _pump(app, 2)
    seed_changed_ok = sf.experiment.sim_params.random_seed == seed_before + 1
    sf.btn_restore_preset.click()
    _pump(app, 3)
    restore_ok = sf.experiment.sim_params.random_seed == sf.presets[3].sim_params.random_seed

    # GUI 指标表读数与内存结果完全一致
    res = sf.experiment.result
    tbl = sf.metrics_table_texts()
    table_sync_ok = True
    for k in ESTIMATOR_KEYS:
        m = res.metrics[k]
        exp_lag = f"{m.lag_ms:+.1f}" if m.lag_ms is not None else "—"
        if (
            tbl[k]["rmse"] != f"{m.rmse_deg:.3f}"
            or tbl[k]["end_err"] != f"{m.end_error_deg:+.3f}"
            or tbl[k]["lag"] != exp_lag
        ):
            table_sync_ok = False
            break

    # CSV 导出与读回逐行核验
    with tempfile.TemporaryDirectory() as tmpd:
        csv_path = Path(tmpd) / "v05_check.csv"
        sf.export_csv_to_file(csv_path)
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        ds = res.dataset
        csv_ok = len(rows) == len(ds.t_s) and len(rows) == 1001
        if csv_ok:
            for idx in (0, 250, 500, len(rows) - 1):
                r = rows[idx]
                if (
                    abs(float(r["t_s"]) - ds.t_s[idx]) > 1e-5
                    or abs(float(r["theta_true_deg"]) - ds.theta_true_deg[idx]) > 1e-5
                    or abs(float(r["acc_angle_deg"]) - ds.acc_angle_deg[idx]) > 1e-5
                    or abs(float(r["gyro_int_deg"]) - res.estimates["gyro_int"][idx]) > 1e-5
                    or abs(float(r["ma_deg"]) - res.estimates["ma"][idx]) > 1e-5
                    or abs(float(r["lpf_deg"]) - res.estimates["lpf"][idx]) > 1e-5
                    or abs(float(r["cf_deg"]) - res.estimates["cf"][idx]) > 1e-5
                ):
                    csv_ok = False
                    break

    # 切回单轴仿真页
    win.btn_view_sim.click()
    _pump(app, 2)
    back_sim_ok = (
        win.workspace_stack.currentIndex() == 0
        and abs(win.engine.sim_time_s - sim_t_before) < 1e-12
        and len(win.engine.buffer) == sim_buf_before
    )

    ok = (
        entry_and_release_ok
        and stat_lag_dash_ok
        and filter_iso_gui_ok
        and no_inplot_legend_ok
        and roundtrip_ok
        and curve_toggle_ok
        and seed_changed_ok
        and restore_ok
        and table_sync_ok
        and csv_ok
        and back_sim_ok
    )
    return (
        "22. V0.5 主界面传感器与滤波入口/切页释放/滑块隔离/读数CSV一致与截图",
        ok,
        f"入口+释串口={entry_and_release_ok}, 静止滞后—={stat_lag_dash_ok}, "
        f"调滤波不重采样={filter_iso_gui_ok}, 无重复图例={no_inplot_legend_ok}, 短长往返同步={roundtrip_ok}, "
        f"曲线开关/种子/恢复={curve_toggle_ok and seed_changed_ok and restore_ok}, "
        f"GUI表同步={table_sync_ok}, CSV1001行一致={csv_ok}, 回仿真零破坏={back_sim_ok}",
    )


def check_v07_closed_loop_math() -> tuple[bool, str]:
    """检查 23：V0.7 多分支独立闭环、同种子可复现、零真值泄漏、多 dt 与边界参数、故障不自动恢复。"""
    from dataclasses import replace as dc_replace
    from closed_loop_lab import (
        BRANCH_KEYS,
        ClosedLoopParams,
        FAULT_STATE_LATCHED_DROPOUT,
        FAULT_STATE_LATCHED_FREEZE,
        build_closed_loop_presets,
        run_closed_loop_comparison,
    )

    presets = build_closed_loop_presets()
    p_dist, p_lag, p_bias, p_freeze, p_drop = presets[0], presets[1], presets[2], presets[3], presets[4]

    # 1. 同种子比特一致可复现
    r_lag_1 = run_closed_loop_comparison(p_lag.params)
    r_lag_2 = run_closed_loop_comparison(p_lag.params)
    repro_ok = all(
        np.array_equal(r_lag_1.branches[k].theta_true_deg, r_lag_2.branches[k].theta_true_deg)
        and np.array_equal(r_lag_1.branches[k].theta_est_deg, r_lag_2.branches[k].theta_est_deg)
        and np.array_equal(r_lag_1.branches[k].torque_sat_mnm, r_lag_2.branches[k].torque_sat_mnm)
        for k in BRANCH_KEYS
    )

    # 2. 独立闭环分支（非单条真值回放）：各分支真实角度显著分化
    indep_ok = (
        float(np.max(np.abs(r_lag_1.branches["ma"].theta_true_deg - r_lag_1.branches["truth"].theta_true_deg))) > 20.0
        and float(np.max(np.abs(r_lag_1.branches["raw_acc"].theta_true_deg - r_lag_1.branches["truth"].theta_true_deg))) > 0.5
        and float(np.max(np.abs(r_lag_1.branches["cf"].theta_true_deg - r_lag_1.branches["ma"].theta_true_deg))) > 20.0
    )

    # 3. 零真值泄漏 & 严格因果性：
    #    (a) t=0 时非真值分支仅使用带噪观测 acc[0]，绝不等于真值 theta_true[0]；
    #    (b) 在 t=3.0 s 注入未来外力脉冲，不得影响 t < 3.0 s 的任何估计/控制/状态。
    leak_t0_ok = True
    for k in BRANCH_KEYS:
        if k == "truth":
            continue
        tr = r_lag_1.branches[k]
        if abs(tr.theta_est_deg[0] - tr.acc_meas_deg[0]) > 1e-12:
            leak_t0_ok = False
        if abs(tr.theta_est_deg[0] - tr.theta_true_deg[0]) < 1e-6:
            leak_t0_ok = False

    r_base = run_closed_loop_comparison(p_lag.params)
    r_fut = run_closed_loop_comparison(
        dc_replace(p_lag.params, impulse_torque_nm=0.004, impulse_start_s=3.0, impulse_duration_s=0.3)
    )
    pre_mask = r_base.t_s < 3.0 - 1e-9
    causal_ok = all(
        np.array_equal(r_base.branches[k].theta_true_deg[pre_mask], r_fut.branches[k].theta_true_deg[pre_mask])
        and np.array_equal(r_base.branches[k].theta_est_deg[pre_mask], r_fut.branches[k].theta_est_deg[pre_mask])
        and np.array_equal(r_base.branches[k].torque_sat_mnm[pre_mask], r_fut.branches[k].torque_sat_mnm[pre_mask])
        for k in BRANCH_KEYS
    )

    # 4. 物理教学规律：长窗 MA 滞后振荡 vs CF 稳定；恒偏拖偏 gyro_int 真实角 vs CF 有界
    lag_physics_ok = (
        r_lag_1.metrics["ma"].tracking_rmse_deg > 15.0
        and r_lag_1.metrics["ma"].saturation_ratio_pct > 20.0
        and r_lag_1.metrics["cf"].settling_time_s is not None
        and r_lag_1.metrics["cf"].tracking_rmse_deg < 4.0
    )

    r_bias = run_closed_loop_comparison(p_bias.params)
    r_bias_0 = run_closed_loop_comparison(dc_replace(p_bias.params, gyro_bias_deg_s=0.0))
    r_bias_neg = run_closed_loop_comparison(dc_replace(p_bias.params, gyro_bias_deg_s=-2.5))
    bias_physics_ok = (
        r_bias.metrics["gyro_int"].end_tracking_error_deg < -15.0
        and abs(float(r_bias.branches["gyro_int"].theta_est_deg[-1])) < 0.1
        and abs(r_bias.metrics["cf"].end_tracking_error_deg) < 3.0
        and abs(r_bias_0.metrics["gyro_int"].end_tracking_error_deg - (-0.501)) < 0.05
        and abs(r_bias_neg.metrics["gyro_int"].end_tracking_error_deg - 19.499) < 0.05
        and abs(r_bias_neg.metrics["cf"].end_tracking_error_deg - 1.176) < 0.05
        and all("实机" not in pr.title for pr in presets)
    )

    # 4b. 保守末端持续 ≥0.50 s 稳定判据回归（保留 V0.1~V0.5 原语义，仅 V0.7 保守过滤末帧偶然回带）
    r_p1_25 = run_closed_loop_comparison(p_dist.params)
    r_p1_50 = run_closed_loop_comparison(dc_replace(p_dist.params, acc_noise_std_deg=5.0))
    settle_hold_ok = (
        r_p1_25.metrics["raw_acc"].settling_time_s is None
        and r_p1_25.metrics["raw_acc"].status_text == "未确认"
        and r_p1_50.metrics["raw_acc"].settling_time_s is None
        and r_p1_50.metrics["raw_acc"].status_text == "未确认"
        and r_p1_25.metrics["truth"].settling_time_s is not None
        and r_p1_25.metrics["cf"].settling_time_s is not None
        and r_p1_25.metrics["cf"].status_text == "已稳定"
    )

    # 5. 传感器冻结与掉线故障：停用输出（0 mN·m）、连续N帧精确触发时刻(2.09s/2.24s)、动态指标无意义（None）、解除后绝不自动恢复
    r_frz = run_closed_loop_comparison(p_freeze.params)
    r_drp = run_closed_loop_comparison(p_drop.params)
    fault_ok = True
    for res_f, expected_code, expected_trip_s in (
        (r_frz, FAULT_STATE_LATCHED_FREEZE, 2.09),
        (r_drp, FAULT_STATE_LATCHED_DROPOUT, 2.24),
    ):
        if res_f.metrics["truth"].fault_latched:
            fault_ok = False
        f_end = res_f.params.fault_start_s + res_f.params.fault_duration_s
        after_mask = res_f.t_s >= f_end + 0.05
        for k in BRANCH_KEYS:
            if k == "truth":
                continue
            m = res_f.metrics[k]
            tr = res_f.branches[k]
            if (
                not m.fault_latched
                or m.fault_trip_time_s is None
                or abs(m.fault_trip_time_s - expected_trip_s) > 1e-6
            ):
                fault_ok = False
                break
            if m.overshoot_pct is not None or m.settling_time_s is not None:
                fault_ok = False
                break
            trip_mask = res_f.t_s >= m.fault_trip_time_s - 1e-9
            if float(np.max(np.abs(tr.torque_sat_mnm[trip_mask]))) > 1e-12:
                fault_ok = False
                break
            # 故障窗结束后依然锁存且保持 0 输出（绝不自动恢复）
            if not bool(np.all(tr.fault_state[after_mask] == expected_code)):
                fault_ok = False
                break

    # 6. 多步长 dt (5/10/20/40 ms) 与边界参数（限幅、MA=1、CF α=0/0.999、NONE 模式、抗饱和开关）
    dt_boundary_ok = True
    for dt_s in (0.005, 0.010, 0.020, 0.040):
        rdt = run_closed_loop_comparison(dc_replace(p_dist.params, dt_ctrl_s=dt_s, duration_s=2.0))
        expected_len = int(round(2.0 / dt_s)) + 1
        tau_lim = rdt.params.torque_limit_nm * 1e3
        if len(rdt.t_s) != expected_len:
            dt_boundary_ok = False
        for k in BRANCH_KEYS:
            tr = rdt.branches[k]
            if not (np.all(np.isfinite(tr.theta_true_deg)) and float(np.max(np.abs(tr.torque_sat_mnm))) <= tau_lim + 1e-6):
                dt_boundary_ok = False

    r_edge = run_closed_loop_comparison(
        ClosedLoopParams(
            scenario="initial_recovery",
            initial_theta_deg=10.0,
            setpoint_deg=0.0,
            duration_s=2.0,
            ma_window=1,
            cf_alpha=0.0,
            controller_mode="NONE",
        )
    )
    if not (
        np.array_equal(r_edge.branches["ma"].theta_est_deg, r_edge.branches["raw_acc"].theta_est_deg)
        and np.array_equal(r_edge.branches["cf"].theta_est_deg, r_edge.branches["raw_acc"].theta_est_deg)
        and all(
            float(np.max(np.abs(r_edge.branches[k].torque_sat_mnm))) == 0.0
            and r_edge.metrics[k].overshoot_pct is None
            and r_edge.metrics[k].settling_time_s is None
            for k in BRANCH_KEYS
        )
    ):
        dt_boundary_ok = False

    # 抗饱和开/关差异校验（大偏置+小限幅场景）
    p_aw_base = ClosedLoopParams(
        scenario="initial_recovery",
        initial_theta_deg=35.0,
        setpoint_deg=0.0,
        duration_s=3.0,
        torque_limit_nm=0.002,
        integral_limit_nm=0.020,
        acc_noise_std_deg=0.0,
        gyro_noise_std_deg_s=0.0,
    )
    r_aw_on = run_closed_loop_comparison(dc_replace(p_aw_base, anti_windup_enabled=True))
    r_aw_off = run_closed_loop_comparison(dc_replace(p_aw_base, anti_windup_enabled=False))
    aw_ok = float(np.max(np.abs(r_aw_on.branches["truth"].theta_true_deg - r_aw_off.branches["truth"].theta_true_deg))) > 1.0

    ok = (
        repro_ok
        and indep_ok
        and leak_t0_ok
        and causal_ok
        and lag_physics_ok
        and bias_physics_ok
        and settle_hold_ok
        and fault_ok
        and dt_boundary_ok
        and aw_ok
    )
    return ok, (
        f"可复现={repro_ok}, 独立闭环={indep_ok}, 零真值泄漏+因果={leak_t0_ok and causal_ok}, "
        f"滞后/零偏对照={lag_physics_ok and bias_physics_ok}, 末段0.5s保守稳态={settle_hold_ok}, "
        f"故障锁存(2.09/2.24s)={fault_ok}, 多dt/边界/抗饱和={dt_boundary_ok and aw_ok}"
    )


def _check_v07_gui_and_capture(app: QApplication, win: MainWindow) -> tuple[str, bool, str]:
    """检查 24：V0.7 闭环实验入口、切页兼容、曲线/表/CSV 一致、交互与 1440×860 / 1280×720 截图。"""
    import csv
    from closed_loop_lab import BRANCH_KEYS

    # 记录旧页状态确保切页零破坏
    win.btn_view_sim.click()
    _pump(app, 2)
    sim_t_before = win.engine.sim_time_s
    sim_buf_before = len(win.engine.buffer)
    v05_gen_before = win.sensor_filter_page.experiment.generation_count

    # 先激活虚拟串口再切入 V0.7 闭环实验页，验证自动释放
    win.btn_view_vserial.click()
    _pump(app, 2)
    win.virtual_serial_page.btn_connect.click()
    _pump(app, 4)
    vserial_was_active = win.virtual_serial_page.source.state in ("STREAMING", "COMPLETED")

    win.btn_view_closed_loop.click()
    _pump(app, 4)
    cl = win.closed_loop_page
    entry_and_release_ok = (
        vserial_was_active
        and win.workspace_stack.currentIndex() == 3
        and win.btn_view_closed_loop.isChecked()
        and win.virtual_serial_page.source.state == "DISCONNECTED"
        and abs(win.engine.sim_time_s - sim_t_before) < 1e-12
        and len(win.engine.buffer) == sim_buf_before
        and win.sensor_filter_page.experiment.generation_count == v05_gen_before
    )

    # 采集 V0.7 代表截图（只新增该版，绝不动旧版 01~12 截图）
    v07_1440 = SCREENSHOTS_DIR / "13_v07_closed_loop_1440x860.png"
    v07_1280 = SCREENSHOTS_DIR / "14_v07_closed_loop_1280x720.png"
    if ("--recapture-v07" in sys.argv) or (not v07_1440.exists()) or (not v07_1280.exists()):
        cl.combo_preset.setCurrentIndex(1)  # 2. 长窗口平滑滞后引发振荡
        win.resize(1440, 860)
        _pump(app, 6)
        win.grab().save(str(v07_1440))

        cl.combo_preset.setCurrentIndex(3)  # 4. 传感器冻结故障与安全停用保护
        win.resize(1280, 720)
        _pump(app, 6)
        win.grab().save(str(v07_1280))

        win.resize(1440, 860)
        _pump(app, 4)

    # 检查无图内重复图例、故障横幅显隐与无意义指标显示 "—"
    no_inplot_legend_ok = (
        cl.true_plot.plotItem.legend is None
        and cl.est_plot.plotItem.legend is None
        and cl.torque_plot.plotItem.legend is None
    )

    cl.combo_preset.setCurrentIndex(3)  # 冻结保护
    _pump(app, 3)
    tbl_frz = cl.metrics_table_texts()
    fault_ui_ok = (
        cl.fault_banner.isVisible()
        and "2.09 s" in cl.fault_banner.text()
        and all(
            tbl_frz[k]["overshoot"] == "—"
            and tbl_frz[k]["settling"] == "—"
            and "停用" in tbl_frz[k]["status"]
            for k in BRANCH_KEYS
            if k != "truth"
        )
    )

    # 检查预设 1 raw_acc 在 0.5 s 保守稳定判据下显示 "—" 与 "未确认"
    cl.combo_preset.setCurrentIndex(0)
    _pump(app, 3)
    tbl_p1 = cl.metrics_table_texts()
    p1_conservative_ui_ok = (
        tbl_p1["raw_acc"]["settling"] == "—"
        and tbl_p1["raw_acc"]["status"] == "未确认"
        and tbl_p1["cf"]["status"] == "已稳定"
    )
    fault_ui_ok = fault_ui_ok and p1_conservative_ui_ok

    # 切到预设 2，测试调参、中图切换、分支显隐、换种子与恢复预设
    cl.combo_preset.setCurrentIndex(1)
    _pump(app, 3)
    banner_hidden_ok = not cl.fault_banner.isVisible()
    cl.row_ma_window.spin.setValue(4)
    cl.spin_dt_ms.setValue(20.0)
    _pump(app, 3)
    param_edit_ok = cl.experiment.params.ma_window == 4 and abs(cl.experiment.params.dt_ctrl_s - 0.020) < 1e-6

    cl.btn_restore_preset.click()
    _pump(app, 3)
    restore_ok = cl.experiment.params.ma_window == 10 and abs(cl.experiment.params.dt_ctrl_s - 0.010) < 1e-6

    cl.branch_checks["ma"].setChecked(False)
    _pump(app, 2)
    toggle_ok = (
        (not cl.true_curves["ma"].isVisible())
        and (not cl.est_curves["ma"].isVisible())
        and (not cl.torque_curves["ma"].isVisible())
    )
    cl.branch_checks["ma"].setChecked(True)
    cl.btn_est_mode.setChecked(True)
    _pump(app, 2)
    est_err_x, est_err_y = cl.est_curves["cf"].getData()
    res_now = cl.experiment.result
    est_mode_ok = bool(
        np.allclose(
            est_err_y,
            res_now.branches["cf"].theta_est_deg - res_now.branches["cf"].theta_true_deg,
            atol=1e-9,
        )
    )
    cl.btn_est_mode.setChecked(False)
    _pump(app, 2)

    # 曲线数据 == 内存结果 == GUI 指标表 == CSV 导出独立复算
    res = cl.experiment.result
    tbl = cl.metrics_table_texts()
    plot_sync_ok = True
    for k in BRANCH_KEYS:
        _, y_true = cl.true_curves[k].getData()
        _, y_est = cl.est_curves[k].getData()
        _, y_tau = cl.torque_curves[k].getData()
        tr = res.branches[k]
        if not (
            np.allclose(y_true, tr.theta_true_deg, atol=1e-9)
            and np.allclose(y_est, tr.theta_est_deg, atol=1e-9)
            and np.allclose(y_tau, tr.torque_sat_mnm, atol=1e-9)
        ):
            plot_sync_ok = False
            break

    csv_recompute_ok = True
    with tempfile.TemporaryDirectory() as tmpd:
        csv_path = Path(tmpd) / "v07_check.csv"
        cl.export_csv_to_file(csv_path)
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        if len(rows) != len(res.t_s):
            csv_recompute_ok = False
        else:
            sp_csv = np.array([float(r["setpoint_deg"]) for r in rows], dtype=np.float64)
            for k in BRANCH_KEYS:
                th_csv = np.array([float(r[f"{k}_theta_true_deg"]) for r in rows], dtype=np.float64)
                es_csv = np.array([float(r[f"{k}_theta_est_deg"]) for r in rows], dtype=np.float64)
                sat_csv = np.array([int(r[f"{k}_saturated"]) for r in rows], dtype=np.float64)
                trk_rmse = float(np.sqrt(np.mean((th_csv - sp_csv) ** 2)))
                est_rmse = float(np.sqrt(np.mean((es_csv - th_csv) ** 2)))
                end_err = float(th_csv[-1] - sp_csv[-1])
                sat_pct = float(np.mean(sat_csv) * 100.0)
                if (
                    tbl[k]["tracking_rmse"] != f"{trk_rmse:.3f}"
                    or tbl[k]["est_rmse"] != f"{est_rmse:.3f}"
                    or tbl[k]["end_err"] != f"{end_err:+.3f}"
                    or tbl[k]["sat_ratio"] != f"{sat_pct:.1f}"
                ):
                    csv_recompute_ok = False
                    break

    # 切回旧页验证兼容性
    win.btn_view_filter.click()
    _pump(app, 2)
    back_v05_ok = win.workspace_stack.currentIndex() == 2 and win.sensor_filter_page.experiment.generation_count == v05_gen_before
    win.btn_view_sim.click()
    _pump(app, 2)
    back_sim_ok = (
        win.workspace_stack.currentIndex() == 0
        and abs(win.engine.sim_time_s - sim_t_before) < 1e-12
        and len(win.engine.buffer) == sim_buf_before
    )

    ok = (
        entry_and_release_ok
        and no_inplot_legend_ok
        and fault_ui_ok
        and banner_hidden_ok
        and param_edit_ok
        and restore_ok
        and toggle_ok
        and est_mode_ok
        and plot_sync_ok
        and csv_recompute_ok
        and back_v05_ok
        and back_sim_ok
    )
    return (
        "24. V0.7 闭环实验入口/切页兼容/曲线表格CSV一致与高DPI截图",
        ok,
        f"入口+释串口={entry_and_release_ok}, 故障UI+—={fault_ui_ok and banner_hidden_ok}, "
        f"调参/恢复/开关={param_edit_ok and restore_ok and toggle_ok and est_mode_ok}, "
        f"曲线=表=CSV复算={plot_sync_ok and csv_recompute_ok}, 旧页兼容={back_v05_ok and back_sim_ok}",
    )


def main() -> int:
    print("=== Palm Quad Lab 自动化验收测试 ===")
    all_checks: list[tuple[str, bool, str]] = []

    # 6 & 7: 数学一致性与速度不变性
    ok6, d6 = check_offline_consistency()
    all_checks.append(("6. 与原有离线仿真结果一致性", ok6, d6))

    ok7, d7 = check_speed_invariance()
    all_checks.append(("7. 不同播放速度（0.25×/1×/4×）同刻一致性", ok7, d7))

    # 9: 原有 7 项离线验证
    orig_checks = run_all_verifications()
    orig_ok = all(c.passed for c in orig_checks)
    all_checks.append(("9. 原有 7 项离线仿真自动验证", orig_ok, f"{sum(c.passed for c in orig_checks)}/{len(orig_checks)} PASS"))

    # 1~5, 8, 10: 真实 GUI 测试与多尺寸截图
    all_checks.extend(check_gui_and_capture())

    # 11: V0.1 验收回归检查
    ok11, d11 = check_v01_regressions()
    all_checks.append(("11. V0.1 验收回归（切dt/微调刷新/开环状态/隔离/启动脚本）", ok11, d11))

    # 15 & 16: V0.3 虚拟串口 loop:// 1,300 帧一致性与异常流鲁棒性
    ok15, d15 = check_v03_loopback_full_1300()
    all_checks.append(("15. V0.3 真实 loop:// 1300样本一致性/导出读回防覆盖/双轴订阅", ok15, d15))

    ok16, d16 = check_v03_anomaly_stream()
    all_checks.append(("16. V0.3 真实 loop:// 异常字节流与新会话分离", ok16, d16))

    ok18, d18 = check_v03_absolute_pacing()
    all_checks.append(("18. V0.3 绝对时钟调度（4×1300帧/暂停冻结/中途变速/长间隔中断）", ok18, d18))

    ok19, d19 = check_v04_frd_geometry()
    all_checks.append(("19. V0.4 FRD 右手系几何变换（零位/±Roll/±Pitch/复合角/投影方向）", ok19, d19))

    ok21, d21 = check_v05_sensor_filter_math()
    all_checks.append(("21. V0.5 传感器噪声/纯恒偏bias×t/种子隔离/静噪动滞取舍与互补滤波", ok21, d21))

    ok23, d23 = check_v07_closed_loop_math()
    all_checks.append(("23. V0.7 闭环独立分支/零真值泄漏/多dt边界与故障不自动恢复", ok23, d23))

    # 按编号排序打印
    def _sort_key(item: tuple[str, bool, str]) -> int:
        return int(item[0].split(".")[0])

    all_checks.sort(key=_sort_key)
    all_pass = True
    for name, passed, detail in all_checks:
        tag = "PASS" if passed else "FAIL"
        print(f"  [{tag}] {name}: {detail}")
        if not passed:
            all_pass = False

    if not all_pass:
        print("\n存在未通过项，请检查！")
        return 1
    print(f"\n全部 {len(all_checks)} 项验收检查通过！")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
