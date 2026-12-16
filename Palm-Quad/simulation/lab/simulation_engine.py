"""
Palm Quad Lab 核心仿真引擎（与 GUI 完全解耦）。

关键架构特性：
1. 直接复用 simulation/single_axis/ 中的 SingleAxisPlant、PID/PD/P/NoController、
   PlantParams 与 compute_metrics，确保与离线仿真数学完全一致。
2. 固定仿真步长 + 时间累积机制：
   - 物理子步长 dt_sim_s（默认 1 ms，RK4）与控制周期 dt_ctrl_s（默认 10 ms，ZOH）
     均完全独立于 GUI 刷新帧率。
   - 改变播放速度（0.25× ~ 4×）只改变每个墙钟周期推进的离散控制步数，
     因此相同仿真时刻 t_k 的状态在任意播放速度下严格比特一致。
3. 清晰区分“手动设定姿态（拖动横杆）”与“施加物理扰动（脉冲/偏置力矩）”。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Callable
import math
import sys
import numpy as np

# 将 simulation/single_axis 加入模块搜索路径以直接复用离线仿真核心
_SINGLE_AXIS_DIR = str(Path(__file__).resolve().parent.parent / "single_axis")
if _SINGLE_AXIS_DIR not in sys.path:
    sys.path.insert(0, _SINGLE_AXIS_DIR)

from config import DEFAULT_CONTROL, DEFAULT_GAINS, DEFAULT_PLANT, DEFAULT_SIM, PlantParams
from controller import (
    BaseController,
    ControllerOutput,
    NoController,
    PController,
    PDController,
    PIDController,
)
from metrics import compute_metrics
from model import SingleAxisPlant

from data_source import BaseDataSource, TelemetryRingBuffer, TelemetrySample


CONTROLLER_MODES = ("NONE", "P", "PD", "PID")
CONTROLLER_LABELS = {
    "NONE": "无控制",
    "P": "P 控",
    "PD": "PD 控",
    "PID": "PID 控",
}


@dataclass
class ScheduledDisturbance:
    """定时外部脉冲扰动（由按钮或教学预设触发，纯物理外力矩）。"""

    start_s: float
    end_s: float
    torque_nm: float


@dataclass(frozen=True)
class LiveMetricsSnapshot:
    """面向 UI 实时显示的指标快照（复用离线指标定义）。"""

    theta_deg: float
    omega_deg_s: float
    error_deg: float
    overshoot_pct: float | None
    overshoot_deg: float | None
    overshoot_applicable: bool
    settling_time_s: float | None
    steady_state_mae_deg: float | None
    saturated: bool
    saturation_time_s: float
    torque_sat_mnm: float
    status_code: str  # "STABLE" | "REGULATING" | "OPEN_LOOP" | "SATURATED" | "PAUSED" | "DRAGGING" | "UNSTABLE"
    status_text: str


@dataclass
class LabParameters:
    """Palm Quad Lab 全部可调参数（集中校验与同步）。"""

    controller_mode: str = "PID"
    kp: float = DEFAULT_GAINS.kp
    ki: float = DEFAULT_GAINS.ki
    kd: float = DEFAULT_GAINS.kd
    setpoint_deg: float = 0.0
    torque_limit_nm: float = DEFAULT_PLANT.torque_limit_nm
    integral_limit_nm: float = DEFAULT_PLANT.torque_limit_nm
    anti_windup_enabled: bool = True
    d_filter_enabled: bool = True
    d_filter_cutoff_hz: float = float(DEFAULT_CONTROL.d_filter_cutoff_hz or 15.0)
    derivative_on_measurement: bool = True

    inertia_kg_m2: float = DEFAULT_PLANT.inertia_kg_m2
    damping_nm_s_rad: float = DEFAULT_PLANT.damping_nm_s_rad
    sensor_noise_std_deg: float = 0.0
    dt_ctrl_s: float = DEFAULT_CONTROL.dt_ctrl_s
    dt_sim_s: float = DEFAULT_SIM.dt_sim_s
    bias_torque_nm: float = 0.0

    initial_theta_deg: float = 15.0
    initial_omega_deg_s: float = 0.0
    random_seed: int = DEFAULT_SIM.random_seed

    def validate(self) -> None:
        if self.controller_mode not in CONTROLLER_MODES:
            raise ValueError(f"无效的控制器模式：{self.controller_mode}")
        if self.inertia_kg_m2 <= 0.0:
            raise ValueError("转动惯量 I 必须大于 0。")
        if self.damping_nm_s_rad < 0.0:
            raise ValueError("阻尼系数 c 不能为负。")
        if self.torque_limit_nm <= 0.0:
            raise ValueError("输出限幅 τ_max 必须大于 0。")
        if self.integral_limit_nm < 0.0:
            raise ValueError("积分限幅 I_max 不能为负。")
        if self.kp < 0.0 or self.ki < 0.0 or self.kd < 0.0:
            raise ValueError("Kp、Ki、Kd 增益不能为负。")
        if self.sensor_noise_std_deg < 0.0:
            raise ValueError("传感器噪声标准差不能为负。")
        if not (0.001 <= self.dt_ctrl_s <= 0.100):
            raise ValueError("控制周期 dt 必须在 1 ms ~ 100 ms 之间。")
        if self.dt_sim_s <= 0.0:
            raise ValueError("物理积分步长 dt_sim 必须大于 0。")
        if self.d_filter_enabled and self.d_filter_cutoff_hz <= 0.0:
            raise ValueError("微分低通滤波截止频率必须大于 0 Hz。")

    def to_dict(self) -> dict[str, Any]:
        """导出可 JSON 序列化的完整参数快照。"""
        return asdict(self)


class SimulationEngine(BaseDataSource):
    """固定步长实时交互单轴仿真引擎。"""

    def __init__(
        self,
        params: LabParameters | None = None,
        buffer_capacity: int = 12_000,
    ) -> None:
        self.params = replace(params) if params is not None else LabParameters()
        self.params.validate()

        self.buffer = TelemetryRingBuffer(capacity=buffer_capacity)
        self.running: bool = False
        self.playback_speed: float = 1.0
        self.manual_dragging: bool = False

        self._accumulator_s: float = 0.0
        self._tick_index: int = 0
        self._segment_start_time_s: float = 0.0
        self._segment_ticks: int = 0
        self._sim_time_s: float = 0.0
        self._pulses: list[ScheduledDisturbance] = []
        self._rng: np.random.Generator = np.random.default_rng(self.params.random_seed)

        self._epoch_start_s: float = 0.0
        self._epoch_is_step_like: bool = True
        self._epoch_start_theta_deg: float = self.params.initial_theta_deg

        self._plant: SingleAxisPlant = self._build_plant()
        self._controller: BaseController = self._build_controller()
        self._latest_sample: TelemetrySample = TelemetrySample(
            0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, False, "PID"
        )
        self._next_noise_rad: float = 0.0
        self._has_primed_tick: bool = False
        self._sample_listeners: list[Callable[[TelemetrySample], None]] = []

        self.reset()

    def source_kind(self) -> str:
        return "simulation"

    def add_sample_listener(self, callback: Callable[[TelemetrySample], None]) -> None:
        """注册采样帧监听器（供实验录制器及未来 V0.3/V0.4 模块订阅）。"""
        if callback not in self._sample_listeners:
            self._sample_listeners.append(callback)

    def remove_sample_listener(self, callback: Callable[[TelemetrySample], None]) -> None:
        if callback in self._sample_listeners:
            self._sample_listeners.remove(callback)

    @property
    def sim_time_s(self) -> float:
        return self._sim_time_s

    @property
    def tick_index(self) -> int:
        return self._tick_index

    def _build_plant(self) -> SingleAxisPlant:
        return SingleAxisPlant(
            PlantParams(
                inertia_kg_m2=self.params.inertia_kg_m2,
                damping_nm_s_rad=self.params.damping_nm_s_rad,
                torque_limit_nm=self.params.torque_limit_nm,
            )
        )

    def _build_controller(self) -> BaseController:
        mode = self.params.controller_mode
        d_fc = self.params.d_filter_cutoff_hz if self.params.d_filter_enabled else None
        aw = "clamping" if self.params.anti_windup_enabled else "none"
        if mode == "NONE":
            return NoController()
        if mode == "P":
            return PController(
                kp=self.params.kp,
                torque_limit_nm=self.params.torque_limit_nm,
                name="P",
            )
        if mode == "PD":
            return PDController(
                kp=self.params.kp,
                kd=self.params.kd,
                torque_limit_nm=self.params.torque_limit_nm,
                d_filter_cutoff_hz=d_fc,
                derivative_on_measurement=self.params.derivative_on_measurement,
                name="PD",
            )
        return PIDController(
            kp=self.params.kp,
            ki=self.params.ki,
            kd=self.params.kd,
            torque_limit_nm=self.params.torque_limit_nm,
            integral_limit_nm=self.params.integral_limit_nm,
            d_filter_cutoff_hz=d_fc,
            derivative_on_measurement=self.params.derivative_on_measurement,
            anti_windup=aw,
            name="PID",
        )

    def _sample_noise_rad(self) -> float:
        if self.params.sensor_noise_std_deg <= 0.0:
            return 0.0
        return float(self._rng.normal(0.0, math.radians(self.params.sensor_noise_std_deg)))

    def disturbance_torque_at(self, t_s: float) -> float:
        """任意时刻 t 的总外部扰动力矩（持续偏置 + 激活中的短时脉冲）。"""
        total = self.params.bias_torque_nm
        for p in self._pulses:
            if p.start_s <= t_s < p.end_s:
                total += p.torque_nm
        return total

    def _prune_expired_pulses(self) -> None:
        cutoff = self._sim_time_s - 0.1
        self._pulses = [p for p in self._pulses if p.end_s > cutoff]

    def reset(
        self,
        clear_pulses: bool = True,
        scheduled_pulses: list[ScheduledDisturbance] | None = None,
    ) -> None:
        """
        完全重置物理状态、控制器内部状态、随机流与历史缓存。
        注意：重置后处于 t=0 初始状态，并将首帧快照写入缓存以便画布立即显示。
        """
        self.params.validate()
        self._accumulator_s = 0.0
        self._tick_index = 0
        self._segment_start_time_s = 0.0
        self._segment_ticks = 0
        self._sim_time_s = 0.0
        self.manual_dragging = False
        self._rng = np.random.default_rng(self.params.random_seed)

        if clear_pulses:
            self._pulses = list(scheduled_pulses) if scheduled_pulses else []
        elif scheduled_pulses:
            self._pulses.extend(scheduled_pulses)

        self._plant = self._build_plant()
        theta0_rad = math.radians(self.params.initial_theta_deg)
        omega0_rad = math.radians(self.params.initial_omega_deg_s)
        self._plant.reset(theta0_rad, omega0_rad)

        self._controller = self._build_controller()
        first_noise = self._sample_noise_rad()
        self._next_noise_rad = first_noise
        self._controller.reset(initial_measurement_rad=theta0_rad + first_noise)
        self._has_primed_tick = False

        self.buffer.clear()
        self._epoch_start_s = 0.0
        self._epoch_start_theta_deg = self.params.initial_theta_deg
        self._epoch_is_step_like = (
            abs(self.params.setpoint_deg - self.params.initial_theta_deg) >= 1.0
        )

        # 写入 t=0 预览帧（尚未调用 update，严格保持与离线循环首拍一致）
        dist0 = self.disturbance_torque_at(0.0)
        self._latest_sample = TelemetrySample(
            t_s=0.0,
            setpoint_deg=self.params.setpoint_deg,
            theta_deg=self.params.initial_theta_deg,
            theta_meas_deg=math.degrees(theta0_rad + first_noise),
            omega_deg_s=self.params.initial_omega_deg_s,
            torque_cmd_mnm=0.0,
            torque_sat_mnm=0.0,
            torque_unsat_mnm=0.0,
            torque_dist_mnm=dist0 * 1e3,
            p_term_mnm=0.0,
            i_term_mnm=0.0,
            d_term_mnm=0.0,
            saturated=False,
            controller_mode=self.params.controller_mode,
        )

    def _compute_control_and_log(self, t_k: float, noise_rad: float) -> ControllerOutput:
        meas_rad = self._plant.theta_rad + noise_rad
        out = self._controller.update(
            math.radians(self.params.setpoint_deg),
            meas_rad,
            self.params.dt_ctrl_s,
        )
        tau_sat, is_plant_sat = self._plant.saturate_torque(out.torque_cmd_nm)
        dist_nm = self.disturbance_torque_at(t_k)
        sample = TelemetrySample(
            t_s=t_k,
            setpoint_deg=self.params.setpoint_deg,
            theta_deg=math.degrees(self._plant.theta_rad),
            theta_meas_deg=math.degrees(meas_rad),
            omega_deg_s=math.degrees(self._plant.omega_rad_s),
            torque_cmd_mnm=out.torque_cmd_nm * 1e3,
            torque_sat_mnm=tau_sat * 1e3,
            torque_unsat_mnm=out.torque_unsat_nm * 1e3,
            torque_dist_mnm=dist_nm * 1e3,
            p_term_mnm=out.p_term_nm * 1e3,
            i_term_mnm=out.i_term_nm * 1e3,
            d_term_mnm=out.d_term_nm * 1e3,
            saturated=bool(out.saturated or is_plant_sat),
            controller_mode=self.params.controller_mode,
        )
        self._latest_sample = sample
        self.buffer.append(sample)
        for listener in list(self._sample_listeners):
            listener(sample)
        return out

    def step_once(self) -> TelemetrySample:
        """
        推进严格一个离散控制周期 dt_ctrl_s（内部按固定子步长 RK4 积分）。
        该单步逻辑与 simulation/single_axis/model.py::run_closed_loop 完全等价。
        """
        t_k = self._sim_time_s
        if not self._has_primed_tick:
            noise_rad = self._next_noise_rad
            self._has_primed_tick = True
        else:
            noise_rad = self._sample_noise_rad()

        out = self._compute_control_and_log(t_k, noise_rad)

        dt_ctrl = self.params.dt_ctrl_s
        n_sub = max(1, int(round(dt_ctrl / self.params.dt_sim_s)))
        sub_dt = dt_ctrl / n_sub

        t_sub = t_k
        for _ in range(n_sub):
            self._plant.step_rk4(out.torque_cmd_nm, self.disturbance_torque_at, t_sub, sub_dt)
            t_sub += sub_dt

        self._tick_index += 1
        self._segment_ticks += 1
        self._sim_time_s = self._segment_start_time_s + self._segment_ticks * dt_ctrl
        self._prune_expired_pulses()

        # 更新最新实时状态预览（t = t_{k+1} 的真实姿态与角速度，用于画布 60 FPS 显示）
        dist_next = self.disturbance_torque_at(self._sim_time_s)
        self._latest_sample = TelemetrySample(
            t_s=self._sim_time_s,
            setpoint_deg=self.params.setpoint_deg,
            theta_deg=math.degrees(self._plant.theta_rad),
            theta_meas_deg=self._latest_sample.theta_meas_deg,
            omega_deg_s=math.degrees(self._plant.omega_rad_s),
            torque_cmd_mnm=self._latest_sample.torque_cmd_mnm,
            torque_sat_mnm=self._latest_sample.torque_sat_mnm,
            torque_unsat_mnm=self._latest_sample.torque_unsat_mnm,
            torque_dist_mnm=dist_next * 1e3,
            p_term_mnm=self._latest_sample.p_term_mnm,
            i_term_mnm=self._latest_sample.i_term_mnm,
            d_term_mnm=self._latest_sample.d_term_mnm,
            saturated=self._latest_sample.saturated,
            controller_mode=self.params.controller_mode,
        )
        return self._latest_sample

    def advance_real_time(self, real_dt_s: float) -> int:
        """
        根据 GUI 帧间隔与播放速度倍率推进仿真（固定步长时间累积器）。
        返回本帧实际推进的控制步数。
        """
        if not self.running or self.manual_dragging:
            return 0

        clamped_dt = min(max(0.0, float(real_dt_s)), 0.05)
        self._accumulator_s += clamped_dt * self.playback_speed

        steps = 0
        max_steps_per_frame = 40
        while self._accumulator_s >= self.params.dt_ctrl_s - 1e-12 and steps < max_steps_per_frame:
            self.step_once()
            self._accumulator_s -= self.params.dt_ctrl_s
            steps += 1

        # 避免极慢卡顿时无限累积
        if steps == max_steps_per_frame and self._accumulator_s > self.params.dt_ctrl_s:
            self._accumulator_s = 0.0
        return steps

    # --- 实时参数更新（平滑生效，不意外重置仿真时间） ---

    def set_playback_speed(self, speed: float) -> None:
        if speed <= 0.0:
            raise ValueError("仿真速度必须大于 0。")
        self.playback_speed = float(speed)

    def set_controller_mode(self, mode: str) -> None:
        if mode not in CONTROLLER_MODES:
            raise ValueError(f"不支持的控制器模式：{mode}")
        if mode == self.params.controller_mode:
            return
        self.params.controller_mode = mode
        self._controller = self._build_controller()
        self._controller.reset(initial_measurement_rad=self._plant.theta_rad)
        self._start_new_epoch(is_step_like=(abs(self.params.setpoint_deg - math.degrees(self._plant.theta_rad)) >= 1.0))
        self._refresh_preview_sample()

    def update_controller_params(
        self,
        *,
        kp: float | None = None,
        ki: float | None = None,
        kd: float | None = None,
        setpoint_deg: float | None = None,
        torque_limit_nm: float | None = None,
        integral_limit_nm: float | None = None,
        anti_windup_enabled: bool | None = None,
        d_filter_enabled: bool | None = None,
        d_filter_cutoff_hz: float | None = None,
    ) -> None:
        old_sp = self.params.setpoint_deg
        if kp is not None:
            self.params.kp = max(0.0, float(kp))
        if ki is not None:
            self.params.ki = max(0.0, float(ki))
        if kd is not None:
            self.params.kd = max(0.0, float(kd))
        if setpoint_deg is not None:
            self.params.setpoint_deg = float(np.clip(setpoint_deg, -90.0, 90.0))
        if torque_limit_nm is not None:
            self.params.torque_limit_nm = max(1e-4, float(torque_limit_nm))
        if integral_limit_nm is not None:
            self.params.integral_limit_nm = max(0.0, float(integral_limit_nm))
        if anti_windup_enabled is not None:
            self.params.anti_windup_enabled = bool(anti_windup_enabled)
        if d_filter_enabled is not None:
            self.params.d_filter_enabled = bool(d_filter_enabled)
        if d_filter_cutoff_hz is not None:
            self.params.d_filter_cutoff_hz = max(0.5, float(d_filter_cutoff_hz))

        self.params.validate()
        # 同步对象限幅
        self._plant.params = PlantParams(
            inertia_kg_m2=self.params.inertia_kg_m2,
            damping_nm_s_rad=self.params.damping_nm_s_rad,
            torque_limit_nm=self.params.torque_limit_nm,
        )
        # 在线热更新控制器参数，不丢失积分器与滤波历史
        if isinstance(self._controller, PIDController):
            if self.params.controller_mode in ("P", "PD", "PID"):
                self._controller.kp = self.params.kp
            if self.params.controller_mode == "PID":
                self._controller.ki = self.params.ki
            if self.params.controller_mode in ("PD", "PID"):
                self._controller.kd = self.params.kd
            self._controller.torque_limit_nm = self.params.torque_limit_nm
            self._controller.integral_limit_nm = self.params.integral_limit_nm
            self._controller.anti_windup = "clamping" if self.params.anti_windup_enabled else "none"
            self._controller.d_filter_cutoff_hz = (
                self.params.d_filter_cutoff_hz if self.params.d_filter_enabled else None
            )

        if setpoint_deg is not None and abs(self.params.setpoint_deg - old_sp) > 1e-9:
            is_step_like = abs(self.params.setpoint_deg - math.degrees(self._plant.theta_rad)) >= 1.0
            self._start_new_epoch(is_step_like=is_step_like)
            # 暂停或运行状态下均即时刷新最新样本中的目标角度（含 <1° 微调）
            self._refresh_preview_sample()

    def update_environment_params(
        self,
        *,
        inertia_kg_m2: float | None = None,
        damping_nm_s_rad: float | None = None,
        sensor_noise_std_deg: float | None = None,
        dt_ctrl_s: float | None = None,
        bias_torque_nm: float | None = None,
    ) -> None:
        old_bias = self.params.bias_torque_nm
        if inertia_kg_m2 is not None:
            self.params.inertia_kg_m2 = max(1e-6, float(inertia_kg_m2))
        if damping_nm_s_rad is not None:
            self.params.damping_nm_s_rad = max(0.0, float(damping_nm_s_rad))
        if sensor_noise_std_deg is not None:
            self.params.sensor_noise_std_deg = max(0.0, float(sensor_noise_std_deg))
        if dt_ctrl_s is not None:
            new_dt = float(np.clip(dt_ctrl_s, 0.001, 0.100))
            if abs(new_dt - self.params.dt_ctrl_s) > 1e-12:
                # 保留当前物理时刻、控制器状态与脉冲定时，开启新计步段以确保时间严格递增
                self._segment_start_time_s = self._sim_time_s
                self._segment_ticks = 0
                self.params.dt_ctrl_s = new_dt
                self._accumulator_s = 0.0
        if bias_torque_nm is not None:
            self.params.bias_torque_nm = float(bias_torque_nm)

        self.params.validate()
        self._plant.params = PlantParams(
            inertia_kg_m2=self.params.inertia_kg_m2,
            damping_nm_s_rad=self.params.damping_nm_s_rad,
            torque_limit_nm=self.params.torque_limit_nm,
        )
        if bias_torque_nm is not None and abs(self.params.bias_torque_nm - old_bias) > 1e-6:
            self._start_new_epoch(is_step_like=False)
            self._refresh_preview_sample()

    # --- 鼠标交互：明确区分“手动设定姿态”与“物理外力扰动” ---

    def begin_manual_drag(self, angle_deg: float) -> None:
        """开始手动拖动横杆（设置姿态，而非施加外力扰动）。"""
        self.manual_dragging = True
        self._accumulator_s = 0.0
        self.set_manual_angle(angle_deg)

    def set_manual_angle(self, angle_deg: float) -> None:
        """手动拖动过程中实时设定横杆角度并清零角速度。"""
        clamped = float(np.clip(angle_deg, -85.0, 85.0))
        rad = math.radians(clamped)
        self._plant.reset(rad, 0.0)
        self._controller.reset(initial_measurement_rad=rad)
        self._refresh_preview_sample()

    def end_manual_drag(self) -> None:
        """松开横杆后恢复物理演化，并从释放时刻重新统计响应指标。"""
        self.manual_dragging = False
        self._accumulator_s = 0.0
        curr_deg = math.degrees(self._plant.theta_rad)
        self._start_new_epoch(is_step_like=(abs(self.params.setpoint_deg - curr_deg) >= 1.0))

    def trigger_impulse_disturbance(self, torque_nm: float, duration_s: float = 0.15) -> None:
        """向物理系统注入短时外部扰动力矩脉冲（真实动力学外力）。"""
        start = self._sim_time_s
        self._pulses.append(ScheduledDisturbance(start, start + max(0.02, float(duration_s)), float(torque_nm)))
        self._start_new_epoch(is_step_like=False)
        self._refresh_preview_sample()

    def _start_new_epoch(self, is_step_like: bool) -> None:
        self._epoch_start_s = self._sim_time_s
        self._epoch_is_step_like = is_step_like
        self._epoch_start_theta_deg = math.degrees(self._plant.theta_rad)

    def _refresh_preview_sample(self) -> None:
        s = self._latest_sample
        self._latest_sample = TelemetrySample(
            t_s=self._sim_time_s,
            setpoint_deg=self.params.setpoint_deg,
            theta_deg=math.degrees(self._plant.theta_rad),
            theta_meas_deg=math.degrees(self._plant.theta_rad),
            omega_deg_s=math.degrees(self._plant.omega_rad_s),
            torque_cmd_mnm=s.torque_cmd_mnm,
            torque_sat_mnm=s.torque_sat_mnm,
            torque_unsat_mnm=s.torque_unsat_mnm,
            torque_dist_mnm=self.disturbance_torque_at(self._sim_time_s) * 1e3,
            p_term_mnm=s.p_term_mnm,
            i_term_mnm=s.i_term_mnm,
            d_term_mnm=s.d_term_mnm,
            saturated=s.saturated,
            controller_mode=self.params.controller_mode,
        )

    # --- 实时性能指标计算（沿用 simulation/single_axis/metrics.py 定义） ---

    def compute_live_metrics(self) -> LiveMetricsSnapshot:
        s = self._latest_sample
        err_deg = s.theta_deg - s.setpoint_deg
        data = self.buffer.get_arrays(window_s=None)
        t_arr = data["t_s"]

        overshoot_pct: float | None = None
        overshoot_deg: float | None = None
        overshoot_applicable = self._epoch_is_step_like
        settling_time_s: float | None = None
        steady_mae: float | None = None
        sat_time_s = 0.0

        elapsed = self._sim_time_s - self._epoch_start_s

        if len(t_arr) >= 5 and elapsed >= 0.05:
            ev_idx = int(np.searchsorted(t_arr, self._epoch_start_s - 1e-9, side="left"))
            if len(t_arr) - ev_idx >= 5:
                m = compute_metrics(
                    experiment="LIVE",
                    label=self.params.controller_mode,
                    t_s=t_arr[ev_idx:],
                    theta_deg=data["theta_deg"][ev_idx:],
                    omega_deg_s=data["omega_deg_s"][ev_idx:],
                    setpoint_deg=data["setpoint_deg"][ev_idx:],
                    torque_sat_nm=data["torque_sat_mnm"][ev_idx:] * 1e-3,
                    saturated=data["saturated"][ev_idx:],
                    event_time_s=float(t_arr[ev_idx]),
                    is_step_like=self._epoch_is_step_like,
                )
                overshoot_pct = m.overshoot_pct
                overshoot_deg = m.overshoot_deg
                sat_time_s = m.saturation_time_s
                # 补齐最近已完成步长 [t_arr[-1], _sim_time_s] 的饱和持续时间
                if bool(data["saturated"][-1]) and self._sim_time_s > float(t_arr[-1]):
                    sat_time_s += self._sim_time_s - float(t_arr[-1])
                if elapsed >= 0.35:
                    settling_time_s = m.settling_time_s
                if elapsed >= 0.60:
                    steady_mae = m.steady_state_mae_deg

        # 顶栏运行状态语义判断
        if self.manual_dragging:
            code, text = "DRAGGING", "手动设定姿态"
        elif not self.running:
            code, text = "PAUSED", "已暂停"
        elif self.params.controller_mode == "NONE":
            code, text = "OPEN_LOOP", "开环自由演化"
        elif s.saturated:
            code, text = "SATURATED", "输出饱和限幅"
        elif abs(s.theta_deg) > 120.0 or abs(s.omega_deg_s) > 900.0:
            code, text = "UNSTABLE", "剧烈振荡/失稳"
        elif settling_time_s is not None and elapsed >= max(0.5, settling_time_s + 0.25) and abs(err_deg) <= 0.6:
            code, text = "STABLE", "已稳定"
        else:
            code, text = "REGULATING", "闭环调节中"

        return LiveMetricsSnapshot(
            theta_deg=s.theta_deg,
            omega_deg_s=s.omega_deg_s,
            error_deg=err_deg,
            overshoot_pct=overshoot_pct,
            overshoot_deg=overshoot_deg,
            overshoot_applicable=overshoot_applicable,
            settling_time_s=settling_time_s,
            steady_state_mae_deg=steady_mae,
            saturated=s.saturated,
            saturation_time_s=sat_time_s,
            torque_sat_mnm=s.torque_sat_mnm,
            status_code=code,
            status_text=text,
        )

    # --- BaseDataSource 接口实现 ---

    def latest_sample(self) -> TelemetrySample:
        return self._latest_sample

    def history_arrays(self, window_s: float | None = None) -> dict[str, np.ndarray]:
        return self.buffer.get_arrays(window_s=window_s)

    def export_csv(self, path: Path | str) -> int:
        return self.buffer.export_csv(path)
