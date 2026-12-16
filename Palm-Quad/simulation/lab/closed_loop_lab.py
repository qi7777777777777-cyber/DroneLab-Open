"""
Palm Quad Lab — V0.7 传感滤波与单轴反馈闭环教学实验核心引擎。

工程定位与边界：
- 纯软件、离线、非动力单轴闭环仿真教学模块，严禁连接或输出到任何真实硬件，不提供真机飞行增益。
- 复用 simulation/single_axis/ 的 SingleAxisPlant (RK4 + ZOH)、PID/PD/P/NoController 与 compute_metrics，
  并复用 V0.5 严格因果滤波算法（MA / LPF / CF / Gyro 积分 / Acc 原始）。
- 6 条对比分支（理想真值基线、原始观测、滑动平均、一阶低通、陀螺积分、互补滤波）各自拥有独立的
  SingleAxisPlant、控制器实例与在线估计器，在固定随机种子下共享同一参考输入、初始状态、外部扰动与
  归一化噪声序列，绝不以单条既定真值回放冒充闭环。
- 非真值分支仅接收当前与历史带噪传感器观测（SensorObservation），零真值泄漏。
- 传感器冻结/掉线故障触发安全保护锁存后立即停用控制输出（0 mN·m），且故障解除后绝不自动恢复。
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
import csv
import math
import sys
import numpy as np

_SINGLE_AXIS_DIR = str(Path(__file__).resolve().parent.parent / "single_axis")
if _SINGLE_AXIS_DIR not in sys.path:
    sys.path.insert(0, _SINGLE_AXIS_DIR)

from config import DEFAULT_CONTROL, DEFAULT_GAINS, DEFAULT_PLANT, DEFAULT_SIM, PlantParams
from controller import (
    BaseController,
    NoController,
    PController,
    PDController,
    PIDController,
)
from metrics import compute_metrics
from model import SingleAxisPlant

from sensor_filter_lab import clamp_float, clamp_int


BRANCH_KEYS: tuple[str, ...] = ("truth", "raw_acc", "ma", "lpf", "gyro_int", "cf")

BRANCH_LABELS: dict[str, str] = {
    "truth": "理想真值基线",
    "raw_acc": "原始观测 (Acc)",
    "ma": "滑动平均 (MA)",
    "lpf": "一阶低通 (LPF)",
    "gyro_int": "陀螺积分 (Gyro)",
    "cf": "互补滤波 (CF)",
}

CONTROLLER_MODES: tuple[str, ...] = ("PID", "PD", "P", "NONE")

SCENARIO_LABELS: dict[str, str] = {
    "initial_recovery": "初始偏角回正",
    "step_ref": "阶跃目标跟踪",
    "disturbance_reject": "水平扰动抑制",
}

FAULT_MODE_LABELS: dict[str, str] = {
    "none": "无故障",
    "freeze": "传感器冻结",
    "dropout": "数据掉线",
}

# 故障状态编码（便于 CSV 导出与核验）
FAULT_STATE_NORMAL = 0
FAULT_STATE_DETECTING = 1
FAULT_STATE_LATCHED_FREEZE = 2
FAULT_STATE_LATCHED_DROPOUT = 3

# V0.7 保守教学稳定判据：进入容差带后须在仿真末端持续保持至少 0.50 s 方可确认“已稳定”，
# 避免噪声导致末 1~2 帧偶然落入带内被误判为已稳定（保留 V0.1~V0.5 single_axis.metrics 原语义不变）。
SETTLING_HOLD_MIN_S: float = 0.50


@dataclass(frozen=True)
class ClosedLoopParams:
    """V0.7 闭环对比实验参数（修改后按固定种子对全部独立分支重跑闭环仿真）。"""

    # 1. 场景、参考与步长
    scenario: str = "initial_recovery"  # initial_recovery | step_ref | disturbance_reject
    initial_theta_deg: float = 15.0
    initial_omega_deg_s: float = 0.0
    setpoint_deg: float = 0.0
    step_time_s: float = 0.5
    duration_s: float = 6.0
    dt_ctrl_s: float = DEFAULT_CONTROL.dt_ctrl_s
    dt_sim_s: float = DEFAULT_SIM.dt_sim_s
    random_seed: int = 20260701

    # 2. 物理对象与外部扰动（均为离线假设参数）
    inertia_kg_m2: float = DEFAULT_PLANT.inertia_kg_m2
    damping_nm_s_rad: float = DEFAULT_PLANT.damping_nm_s_rad
    torque_limit_nm: float = DEFAULT_PLANT.torque_limit_nm
    bias_torque_nm: float = 0.0
    impulse_torque_nm: float = 0.0
    impulse_start_s: float = 2.5
    impulse_duration_s: float = 0.25

    # 3. 控制器参数（离线教学参数，非真机增益）
    controller_mode: str = "PID"
    kp: float = DEFAULT_GAINS.kp
    ki: float = DEFAULT_GAINS.ki
    kd: float = DEFAULT_GAINS.kd
    integral_limit_nm: float = DEFAULT_PLANT.torque_limit_nm
    anti_windup_enabled: bool = True
    d_filter_enabled: bool = True
    d_filter_cutoff_hz: float = float(DEFAULT_CONTROL.d_filter_cutoff_hz or 15.0)
    derivative_on_measurement: bool = True

    # 4. 传感器噪声与漂移（合成模拟数据）
    acc_noise_std_deg: float = 1.5
    gyro_noise_std_deg_s: float = 0.35
    gyro_bias_deg_s: float = 0.0
    gyro_rw_std_deg_s_sqrt_s: float = 0.0

    # 5. 滤波参数（复用 V0.5 严格因果定义）
    ma_window: int = 15
    lpf_cutoff_hz: float = 2.0
    cf_alpha: float = 0.98

    # 6. 传感器故障注入与保护
    fault_mode: str = "none"  # none | freeze | dropout
    fault_start_s: float = 2.0
    fault_duration_s: float = 1.5
    fault_detect_s: float = 0.10

    def validated(self) -> "ClosedLoopParams":
        scen = self.scenario if self.scenario in SCENARIO_LABELS else "initial_recovery"
        mode = self.controller_mode if self.controller_mode in CONTROLLER_MODES else "PID"
        fmode = self.fault_mode if self.fault_mode in FAULT_MODE_LABELS else "none"
        dur = clamp_float(self.duration_s, 1.0, 20.0)
        dt_ctrl = clamp_float(self.dt_ctrl_s, 0.002, 0.050)
        dt_sim = clamp_float(self.dt_sim_s, 0.0002, min(0.005, dt_ctrl))
        step_t = clamp_float(self.step_time_s, 0.0, max(0.0, dur - 0.5))
        imp_start = clamp_float(self.impulse_start_s, 0.0, max(0.0, dur - 0.1))
        imp_dur = clamp_float(self.impulse_duration_s, 0.0, max(0.0, dur - imp_start))
        fault_start = clamp_float(self.fault_start_s, 0.1, max(0.1, dur - 0.5))
        fault_dur = clamp_float(self.fault_duration_s, 0.1, max(0.1, dur - fault_start))
        fault_det = clamp_float(self.fault_detect_s, dt_ctrl, 1.0)
        tau_lim = clamp_float(self.torque_limit_nm, 0.001, 0.050)

        return ClosedLoopParams(
            scenario=scen,
            initial_theta_deg=clamp_float(self.initial_theta_deg, -45.0, 45.0),
            initial_omega_deg_s=clamp_float(self.initial_omega_deg_s, -180.0, 180.0),
            setpoint_deg=clamp_float(self.setpoint_deg, -45.0, 45.0),
            step_time_s=step_t,
            duration_s=dur,
            dt_ctrl_s=dt_ctrl,
            dt_sim_s=dt_sim,
            random_seed=clamp_int(self.random_seed, 0, 2_147_483_647),
            inertia_kg_m2=clamp_float(self.inertia_kg_m2, 1e-5, 5e-3),
            damping_nm_s_rad=clamp_float(self.damping_nm_s_rad, 0.0, 0.02),
            torque_limit_nm=tau_lim,
            bias_torque_nm=clamp_float(self.bias_torque_nm, -0.020, 0.020),
            impulse_torque_nm=clamp_float(self.impulse_torque_nm, -0.020, 0.020),
            impulse_start_s=imp_start,
            impulse_duration_s=imp_dur,
            controller_mode=mode,
            kp=clamp_float(self.kp, 0.0, 0.050),
            ki=clamp_float(self.ki, 0.0, 0.080),
            kd=clamp_float(self.kd, 0.0, 0.010),
            integral_limit_nm=clamp_float(self.integral_limit_nm, 0.0, 0.050),
            anti_windup_enabled=bool(self.anti_windup_enabled),
            d_filter_enabled=bool(self.d_filter_enabled),
            d_filter_cutoff_hz=clamp_float(self.d_filter_cutoff_hz, 1.0, 100.0),
            derivative_on_measurement=bool(self.derivative_on_measurement),
            acc_noise_std_deg=clamp_float(self.acc_noise_std_deg, 0.0, 15.0),
            gyro_noise_std_deg_s=clamp_float(self.gyro_noise_std_deg_s, 0.0, 20.0),
            gyro_bias_deg_s=clamp_float(self.gyro_bias_deg_s, -15.0, 15.0),
            gyro_rw_std_deg_s_sqrt_s=clamp_float(self.gyro_rw_std_deg_s_sqrt_s, 0.0, 5.0),
            ma_window=clamp_int(self.ma_window, 1, 100),
            lpf_cutoff_hz=clamp_float(self.lpf_cutoff_hz, 0.1, 30.0),
            cf_alpha=clamp_float(self.cf_alpha, 0.0, 0.9995),
            fault_mode=fmode,
            fault_start_s=fault_start,
            fault_duration_s=fault_dur,
            fault_detect_s=fault_det,
        )


@dataclass(frozen=True)
class SensorObservation:
    """单个控制周期传感器输出数据包（非真值分支的唯一允许输入，严格隔绝真值）。"""

    t_s: float
    acc_deg: float
    gyro_deg_s: float
    valid: bool
    stale: bool


@dataclass(frozen=True)
class BranchTrace:
    """单条独立闭环仿真分支的完整时序记录。"""

    key: str
    label: str
    theta_true_deg: np.ndarray
    omega_true_deg_s: np.ndarray
    theta_est_deg: np.ndarray
    acc_meas_deg: np.ndarray
    gyro_meas_deg_s: np.ndarray
    torque_cmd_mnm: np.ndarray
    torque_sat_mnm: np.ndarray
    torque_unsat_mnm: np.ndarray
    saturated: np.ndarray
    fault_state: np.ndarray  # int8: 0=正常, 1=检测中, 2=冻结锁存, 3=掉线锁存


@dataclass(frozen=True)
class BranchMetrics:
    """单条闭环分支的量化性能与教学状态指标（可由 CSV 独立复算）。"""

    key: str
    label: str
    tracking_rmse_deg: float
    est_rmse_deg: float
    end_tracking_error_deg: float
    saturation_ratio_pct: float
    peak_torque_mnm: float
    overshoot_pct: float | None
    settling_time_s: float | None
    fault_latched: bool
    fault_trip_time_s: float | None
    status_code: str
    status_text: str


@dataclass(frozen=True)
class ClosedLoopRunResult:
    """同一种子与同一激励下 6 条独立闭环分支的完整仿真与指标结果。"""

    params: ClosedLoopParams
    t_s: np.ndarray
    setpoint_deg: np.ndarray
    torque_dist_mnm: np.ndarray
    branches: dict[str, BranchTrace]
    metrics: dict[str, BranchMetrics]


@dataclass(frozen=True)
class ClosedLoopPreset:
    """V0.7 一键教学预设（含引导问题与观察提示）。"""

    preset_id: str
    title: str
    short_tag: str
    params: ClosedLoopParams
    guided_question: str
    observation_tip: str


def build_closed_loop_presets() -> list[ClosedLoopPreset]:
    """构建 5 组面向中文初学者的滤波-闭环教学预设（全部为离线合成模拟参数）。"""
    return [
        ClosedLoopPreset(
            preset_id="disturbance_recovery",
            title="1. 扰动回正与噪声放大（Acc vs CF）",
            short_tag="扰动回正",
            params=ClosedLoopParams(
                scenario="initial_recovery",
                initial_theta_deg=15.0,
                initial_omega_deg_s=0.0,
                setpoint_deg=0.0,
                duration_s=6.0,
                dt_ctrl_s=0.01,
                random_seed=20260701,
                impulse_torque_nm=0.0020,
                impulse_start_s=2.5,
                impulse_duration_s=0.15,
                controller_mode="PID",
                kp=DEFAULT_GAINS.kp,
                ki=DEFAULT_GAINS.ki,
                kd=DEFAULT_GAINS.kd,
                acc_noise_std_deg=2.5,
                gyro_noise_std_deg_s=0.4,
                gyro_bias_deg_s=0.0,
                gyro_rw_std_deg_s_sqrt_s=0.0,
                ma_window=3,
                lpf_cutoff_hz=10.0,
                cf_alpha=0.98,
                fault_mode="none",
            ),
            guided_question="引导问题：把未滤波的加速度计原始角直接送入 PID，和互补滤波相比，为什么控制力矩抖动和饱和比例明显变大？",
            observation_tip="观察提示：对比“原始观测(Acc)”与“互补滤波(CF)”两条控制力矩曲线和饱和比例；在 t=2.5 s 脉冲扰动后观察 CF 是否最接近理想真值基线。",
        ),
        ClosedLoopPreset(
            preset_id="long_window_lag",
            title="2. 长窗口平滑滞后引发振荡（MA/LPF）",
            short_tag="长窗滞后",
            params=ClosedLoopParams(
                scenario="step_ref",
                initial_theta_deg=0.0,
                initial_omega_deg_s=0.0,
                setpoint_deg=20.0,
                step_time_s=0.5,
                duration_s=6.0,
                dt_ctrl_s=0.01,
                random_seed=20260702,
                controller_mode="PID",
                kp=DEFAULT_GAINS.kp,
                ki=DEFAULT_GAINS.ki,
                kd=DEFAULT_GAINS.kd,
                acc_noise_std_deg=1.5,
                gyro_noise_std_deg_s=0.3,
                gyro_bias_deg_s=0.0,
                ma_window=10,
                lpf_cutoff_hz=3.0,
                cf_alpha=0.98,
                fault_mode="none",
            ),
            guided_question="引导问题：V0.5 里大窗口 MA 看起来很平滑，为什么放进闭环反馈后，真实角度反而出现大幅超调甚至持续振荡？",
            observation_tip="观察提示：将 MA 窗口 N 从 10 逐步调小到 3，观察超调量与稳定时间变化；对比同条件下的 CF 曲线，体会“相位滞后会吃掉闭环阻尼”。",
        ),
        ClosedLoopPreset(
            preset_id="bias_and_fusion",
            title="3. 陀螺零偏与互补滤波",
            short_tag="零偏与互补",
            params=ClosedLoopParams(
                scenario="initial_recovery",
                initial_theta_deg=10.0,
                initial_omega_deg_s=0.0,
                setpoint_deg=0.0,
                duration_s=8.0,
                dt_ctrl_s=0.01,
                random_seed=20260703,
                controller_mode="PID",
                kp=DEFAULT_GAINS.kp,
                ki=DEFAULT_GAINS.ki,
                kd=DEFAULT_GAINS.kd,
                acc_noise_std_deg=1.2,
                gyro_noise_std_deg_s=0.3,
                gyro_bias_deg_s=2.5,
                gyro_rw_std_deg_s_sqrt_s=0.15,
                ma_window=3,
                lpf_cutoff_hz=10.0,
                cf_alpha=0.98,
                fault_mode="none",
            ),
            guided_question="引导问题：陀螺存在 +2.5 °/s 恒定零偏时，为什么“陀螺积分”分支的估计角停在 0° 附近，模拟机身真实角却被反向拖偏到约 -20.5°？",
            observation_tip="观察提示：对照图 1（真实角）与图 2（估计角）的橙色“陀螺积分”和青色“互补滤波(CF)”；在右侧“传感器与故障”中把“陀螺恒定零偏”依次改为 0 与 -2.5 °/s 观察正负号翻转与残差。",
        ),
        ClosedLoopPreset(
            preset_id="sensor_freeze_protect",
            title="4. 传感器冻结故障与安全停用保护",
            short_tag="冻结保护",
            params=ClosedLoopParams(
                scenario="step_ref",
                initial_theta_deg=0.0,
                initial_omega_deg_s=0.0,
                setpoint_deg=15.0,
                step_time_s=0.5,
                duration_s=6.0,
                dt_ctrl_s=0.01,
                random_seed=20260704,
                impulse_torque_nm=0.00006,
                impulse_start_s=2.6,
                impulse_duration_s=0.20,
                controller_mode="PID",
                kp=DEFAULT_GAINS.kp,
                ki=DEFAULT_GAINS.ki,
                kd=DEFAULT_GAINS.kd,
                acc_noise_std_deg=1.0,
                gyro_noise_std_deg_s=0.3,
                ma_window=3,
                lpf_cutoff_hz=10.0,
                cf_alpha=0.98,
                fault_mode="freeze",
                fault_start_s=2.0,
                fault_duration_s=1.5,
                fault_detect_s=0.10,
            ),
            guided_question="引导问题：t=2.00 s 注入冻结故障、连续 10 帧至 t=2.09 s 触发保护后，为什么 t=3.50 s 故障结束仍须保持停用而不自动恢复？",
            observation_tip="观察提示：本页曲线为离线预计算，冻结由仿真注入的 stale 标志按连续 N 帧判定（非首帧立判，不可视为已验证硬件保护）；t=2.09 s 起输出锁存 0 mN·m，超调与稳定时间记为“—”。",
        ),
        ClosedLoopPreset(
            preset_id="sensor_dropout_protect",
            title="5. 数据掉线中断与防自动恢复保护",
            short_tag="掉线保护",
            params=ClosedLoopParams(
                scenario="initial_recovery",
                initial_theta_deg=15.0,
                initial_omega_deg_s=0.0,
                setpoint_deg=0.0,
                duration_s=6.0,
                dt_ctrl_s=0.01,
                random_seed=20260705,
                bias_torque_nm=0.00001,
                controller_mode="PID",
                kp=DEFAULT_GAINS.kp,
                ki=DEFAULT_GAINS.ki,
                kd=DEFAULT_GAINS.kd,
                acc_noise_std_deg=1.0,
                gyro_noise_std_deg_s=0.3,
                ma_window=3,
                lpf_cutoff_hz=10.0,
                cf_alpha=0.98,
                fault_mode="dropout",
                fault_start_s=2.2,
                fault_duration_s=1.2,
                fault_detect_s=0.05,
            ),
            guided_question="引导问题：t=2.20 s 数据流中断、连续 5 帧至 t=2.24 s 触发保护后，为什么不能用旧估计盲控，也不能在 t=3.40 s 信号恢复后自动上电？",
            observation_tip="观察提示：掉线按连续 N 帧无效包判定（非首帧立判），t=2.24 s 锁存停用输出（0 mN·m）且 t>3.40 s 不自动恢复；此为离线教学仿真保护逻辑，不等同已验证硬件保护。",
        ),
    ]


# --- 严格因果在线估计器（绝不接触真值或未来样本） ---


class _OnlineEstimator:
    """严格因果在线姿态估计器：仅接收当前 SensorObservation 与 dt_s。"""

    def __init__(self, kind: str, ma_window: int, lpf_cutoff_hz: float, cf_alpha: float) -> None:
        self.kind = kind
        self._ma_buf: deque[float] = deque(maxlen=max(1, int(ma_window)))
        self._lpf_fc = float(lpf_cutoff_hz)
        self._cf_alpha = float(cf_alpha)
        self._initialized: bool = False
        self._est_deg: float = 0.0

    def update(self, obs: SensorObservation, dt_s: float) -> float:
        if not obs.valid:
            return self._est_deg

        acc = float(obs.acc_deg)
        gyro = float(obs.gyro_deg_s)
        dt = max(float(dt_s), 1e-6)

        if not self._initialized:
            self._initialized = True
            self._ma_buf.clear()
            self._ma_buf.append(acc)
            self._est_deg = acc
            return self._est_deg

        if self.kind == "raw_acc":
            self._est_deg = acc
        elif self.kind == "ma":
            self._ma_buf.append(acc)
            self._est_deg = float(sum(self._ma_buf)) / float(len(self._ma_buf))
        elif self.kind == "lpf":
            w_dt = 2.0 * math.pi * self._lpf_fc * dt
            alpha = w_dt / (1.0 + w_dt)
            self._est_deg = (1.0 - alpha) * self._est_deg + alpha * acc
        elif self.kind == "gyro_int":
            self._est_deg = self._est_deg + gyro * dt
        elif self.kind == "cf":
            a = self._cf_alpha
            self._est_deg = a * (self._est_deg + gyro * dt) + (1.0 - a) * acc
        else:
            self._est_deg = acc
        return self._est_deg


class _SensorFaultMonitor:
    """传感器冻结/掉线保护状态机：触发后永久锁存，不自动恢复。"""

    def __init__(self, detect_s: float, dt_ctrl_s: float) -> None:
        self._dropout_ticks = max(1, int(round(detect_s / max(dt_ctrl_s, 1e-6))))
        self._freeze_ticks = max(2, int(round(detect_s / max(dt_ctrl_s, 1e-6))))
        self._bad_dropout: int = 0
        self._bad_freeze: int = 0
        self.latched: bool = False
        self.latched_reason: str | None = None  # "freeze" | "dropout"
        self.trip_time_s: float | None = None

    def update(self, obs: SensorObservation) -> int:
        if self.latched:
            return (
                FAULT_STATE_LATCHED_DROPOUT
                if self.latched_reason == "dropout"
                else FAULT_STATE_LATCHED_FREEZE
            )

        if not obs.valid:
            self._bad_dropout += 1
            self._bad_freeze = 0
            if self._bad_dropout >= self._dropout_ticks:
                self.latched = True
                self.latched_reason = "dropout"
                self.trip_time_s = obs.t_s
                return FAULT_STATE_LATCHED_DROPOUT
            return FAULT_STATE_DETECTING

        if obs.stale:
            self._bad_freeze += 1
            self._bad_dropout = 0
            if self._bad_freeze >= self._freeze_ticks:
                self.latched = True
                self.latched_reason = "freeze"
                self.trip_time_s = obs.t_s
                return FAULT_STATE_LATCHED_FREEZE
            return FAULT_STATE_DETECTING

        self._bad_dropout = 0
        self._bad_freeze = 0
        return FAULT_STATE_NORMAL


# --- 辅助构造 ---


def _build_controller(p: ClosedLoopParams) -> BaseController:
    d_fc = p.d_filter_cutoff_hz if p.d_filter_enabled else None
    aw = "clamping" if p.anti_windup_enabled else "none"
    if p.controller_mode == "NONE":
        return NoController()
    if p.controller_mode == "P":
        return PController(kp=p.kp, torque_limit_nm=p.torque_limit_nm, name="P")
    if p.controller_mode == "PD":
        return PDController(
            kp=p.kp,
            kd=p.kd,
            torque_limit_nm=p.torque_limit_nm,
            d_filter_cutoff_hz=d_fc,
            derivative_on_measurement=p.derivative_on_measurement,
            name="PD",
        )
    return PIDController(
        kp=p.kp,
        ki=p.ki,
        kd=p.kd,
        torque_limit_nm=p.torque_limit_nm,
        integral_limit_nm=p.integral_limit_nm,
        d_filter_cutoff_hz=d_fc,
        derivative_on_measurement=p.derivative_on_measurement,
        anti_windup=aw,
        name="PID",
    )


def _setpoint_at(p: ClosedLoopParams, t_s: float) -> float:
    if p.scenario == "step_ref":
        return p.setpoint_deg if t_s >= p.step_time_s - 1e-12 else p.initial_theta_deg
    return p.setpoint_deg


def _disturbance_at(p: ClosedLoopParams, t_s: float) -> float:
    total = p.bias_torque_nm
    if p.impulse_duration_s > 0.0 and p.impulse_torque_nm != 0.0:
        if p.impulse_start_s - 1e-12 <= t_s < p.impulse_start_s + p.impulse_duration_s - 1e-12:
            total += p.impulse_torque_nm
    return total


def _run_single_branch(
    branch_key: str,
    p: ClosedLoopParams,
    t_s: np.ndarray,
    sp_arr: np.ndarray,
    z_acc: np.ndarray,
    z_gyro: np.ndarray,
    bias_rw: np.ndarray,
) -> tuple[BranchTrace, BranchMetrics]:
    """运行单条完全独立的闭环分支（独立物理对象 + 独立控制器 + 独立估计器/故障监控）。"""
    n = len(t_s)
    dt_ctrl = p.dt_ctrl_s
    n_sub = max(1, int(round(dt_ctrl / p.dt_sim_s)))
    sub_dt = dt_ctrl / n_sub

    plant_params = PlantParams(
        inertia_kg_m2=p.inertia_kg_m2,
        damping_nm_s_rad=p.damping_nm_s_rad,
        torque_limit_nm=p.torque_limit_nm,
    )
    plant = SingleAxisPlant(plant_params)
    plant.reset(math.radians(p.initial_theta_deg), math.radians(p.initial_omega_deg_s))

    controller = _build_controller(p)
    is_truth = branch_key == "truth"
    estimator = (
        None
        if is_truth
        else _OnlineEstimator(
            kind=branch_key,
            ma_window=p.ma_window,
            lpf_cutoff_hz=p.lpf_cutoff_hz,
            cf_alpha=p.cf_alpha,
        )
    )
    fault_monitor = None if is_truth else _SensorFaultMonitor(p.fault_detect_s, dt_ctrl)

    theta_true = np.zeros(n, dtype=np.float64)
    omega_true = np.zeros(n, dtype=np.float64)
    theta_est = np.zeros(n, dtype=np.float64)
    acc_meas = np.zeros(n, dtype=np.float64)
    gyro_meas = np.zeros(n, dtype=np.float64)
    tau_cmd = np.zeros(n, dtype=np.float64)
    tau_sat = np.zeros(n, dtype=np.float64)
    tau_unsat = np.zeros(n, dtype=np.float64)
    sat_flags = np.zeros(n, dtype=bool)
    fault_states = np.zeros(n, dtype=np.int8)

    prev_theta_deg = p.initial_theta_deg
    last_good_acc = p.initial_theta_deg
    last_good_gyro = p.initial_omega_deg_s

    def dist_fn(t_val: float) -> float:
        return _disturbance_at(p, t_val)

    for k in range(n):
        t_k = float(t_s[k])
        th_deg = math.degrees(plant.theta_rad)
        om_deg_s = math.degrees(plant.omega_rad_s)
        theta_true[k] = th_deg
        omega_true[k] = om_deg_s

        # 离散步间平均角速度（与 V0.5 约定一致，无噪无偏时积分精确还原真值）
        omega_step_deg_s = om_deg_s if k == 0 else (th_deg - prev_theta_deg) / dt_ctrl
        prev_theta_deg = th_deg

        if is_truth:
            est_deg = th_deg
            acc_meas[k] = th_deg
            gyro_meas[k] = omega_step_deg_s
            f_state = FAULT_STATE_NORMAL
        else:
            raw_acc = th_deg + (p.acc_noise_std_deg * float(z_acc[k]) if p.acc_noise_std_deg > 0.0 else 0.0)
            raw_gyro = (
                omega_step_deg_s
                + p.gyro_bias_deg_s
                + float(bias_rw[k])
                + (p.gyro_noise_std_deg_s * float(z_gyro[k]) if p.gyro_noise_std_deg_s > 0.0 else 0.0)
            )

            in_fault_window = (
                p.fault_mode != "none"
                and (p.fault_start_s - 1e-12 <= t_k < p.fault_start_s + p.fault_duration_s - 1e-12)
            )
            if in_fault_window and p.fault_mode == "dropout":
                obs = SensorObservation(
                    t_s=t_k,
                    acc_deg=float("nan"),
                    gyro_deg_s=float("nan"),
                    valid=False,
                    stale=False,
                )
            elif in_fault_window and p.fault_mode == "freeze":
                obs = SensorObservation(
                    t_s=t_k,
                    acc_deg=last_good_acc,
                    gyro_deg_s=last_good_gyro,
                    valid=True,
                    stale=True,
                )
            else:
                last_good_acc = raw_acc
                last_good_gyro = raw_gyro
                obs = SensorObservation(
                    t_s=t_k,
                    acc_deg=raw_acc,
                    gyro_deg_s=raw_gyro,
                    valid=True,
                    stale=False,
                )

            acc_meas[k] = obs.acc_deg
            gyro_meas[k] = obs.gyro_deg_s
            assert estimator is not None and fault_monitor is not None
            f_state = fault_monitor.update(obs)
            est_deg = estimator.update(obs, dt_ctrl)

        theta_est[k] = est_deg
        fault_states[k] = f_state

        if k == 0:
            controller.reset(initial_measurement_rad=math.radians(est_deg))

        if (fault_monitor is not None) and fault_monitor.latched:
            cmd_nm = 0.0
            sat_nm = 0.0
            unsat_nm = 0.0
            is_sat = False
        else:
            out = controller.update(
                math.radians(float(sp_arr[k])),
                math.radians(est_deg),
                dt_ctrl,
            )
            sat_nm, plant_sat = plant.saturate_torque(out.torque_cmd_nm)
            cmd_nm = out.torque_cmd_nm
            unsat_nm = out.torque_unsat_nm
            is_sat = bool(out.saturated or plant_sat)

        tau_cmd[k] = cmd_nm * 1e3
        tau_sat[k] = sat_nm * 1e3
        tau_unsat[k] = unsat_nm * 1e3
        sat_flags[k] = is_sat

        if k < n - 1:
            t_sub = t_k
            for _ in range(n_sub):
                plant.step_rk4(cmd_nm, dist_fn, t_sub, sub_dt)
                t_sub += sub_dt

    trace = BranchTrace(
        key=branch_key,
        label=BRANCH_LABELS[branch_key],
        theta_true_deg=theta_true,
        omega_true_deg_s=omega_true,
        theta_est_deg=theta_est,
        acc_meas_deg=acc_meas,
        gyro_meas_deg_s=gyro_meas,
        torque_cmd_mnm=tau_cmd,
        torque_sat_mnm=tau_sat,
        torque_unsat_mnm=tau_unsat,
        saturated=sat_flags,
        fault_state=fault_states,
    )

    # 指标计算（复用 single_axis.metrics.compute_metrics 口径）
    track_err = theta_true - sp_arr
    est_err = theta_est - theta_true
    tracking_rmse = float(np.sqrt(np.mean(track_err * track_err)))
    est_rmse = float(np.sqrt(np.mean(est_err * est_err)))
    end_err = float(track_err[-1])
    sat_ratio_pct = float(np.mean(sat_flags) * 100.0)
    peak_torque = float(np.max(np.abs(tau_sat)))

    latched = bool(fault_monitor is not None and fault_monitor.latched)
    trip_time = fault_monitor.trip_time_s if (fault_monitor is not None and fault_monitor.latched) else None

    if p.scenario == "step_ref":
        event_t = p.step_time_s
        is_step_like = abs(p.setpoint_deg - p.initial_theta_deg) >= 1.0
    elif p.scenario == "initial_recovery":
        event_t = 0.0
        is_step_like = abs(p.setpoint_deg - p.initial_theta_deg) >= 1.0
    else:
        event_t = p.impulse_start_s if p.impulse_torque_nm != 0.0 else 0.0
        is_step_like = False

    if latched or p.controller_mode == "NONE":
        overshoot_pct: float | None = None
        settling_time_s: float | None = None
    else:
        sm = compute_metrics(
            experiment="v07_closed_loop",
            label=branch_key,
            t_s=t_s,
            theta_deg=theta_true,
            omega_deg_s=omega_true,
            setpoint_deg=sp_arr,
            torque_sat_nm=tau_sat * 1e-3,
            saturated=sat_flags,
            event_time_s=event_t,
            is_step_like=is_step_like,
        )
        overshoot_pct = sm.overshoot_pct
        settling_time_s = sm.settling_time_s
        # V0.7 保守教学判据：末端在容差带内持续时长须 >= SETTLING_HOLD_MIN_S (0.50 s)，
        # 否则视为未确认（返回 None -> 界面显示 "—" / "未确认"），避免末 1~2 帧偶然落入带内误判已稳定。
        if settling_time_s is not None:
            t_settle_abs = event_t + settling_time_s
            hold_s = float(t_s[-1]) - t_settle_abs
            if hold_s < SETTLING_HOLD_MIN_S - 1e-9:
                settling_time_s = None

    # 教学状态判定
    if latched:
        assert fault_monitor is not None
        if fault_monitor.latched_reason == "dropout":
            status_code = "FAULT_DROPOUT"
            status_text = "掉线保护(停用)"
        else:
            status_code = "FAULT_FREEZE"
            status_text = "冻结保护(停用)"
    elif p.controller_mode == "NONE":
        status_code = "OPEN_LOOP"
        status_text = "开环无控"
    elif is_truth:
        status_code = "IDEAL"
        status_text = "理想基线" if settling_time_s is not None else "基线未确认"
    elif settling_time_s is not None:
        status_code = "STABLE"
        status_text = "已稳定"
    else:
        tail_start = int(0.6 * n)
        tail_std = float(np.std(track_err[tail_start:])) if tail_start < n else 0.0
        if tail_std > 2.5:
            status_code = "OSCILLATING"
            status_text = "持续振荡"
        else:
            status_code = "REGULATING"
            status_text = "未确认"

    metrics = BranchMetrics(
        key=branch_key,
        label=BRANCH_LABELS[branch_key],
        tracking_rmse_deg=tracking_rmse,
        est_rmse_deg=est_rmse,
        end_tracking_error_deg=end_err,
        saturation_ratio_pct=sat_ratio_pct,
        peak_torque_mnm=peak_torque,
        overshoot_pct=overshoot_pct,
        settling_time_s=settling_time_s,
        fault_latched=latched,
        fault_trip_time_s=trip_time,
        status_code=status_code,
        status_text=status_text,
    )
    return trace, metrics


def run_closed_loop_comparison(params: ClosedLoopParams) -> ClosedLoopRunResult:
    """
    在固定随机种子、同一参考输入/初始状态/外部扰动及同一归一化噪声序列下，
    独立运行全部 6 条单轴闭环对比分支并返回轨迹与可复算指标。
    """
    p = params.validated()
    n_steps = int(round(p.duration_s / p.dt_ctrl_s))
    n = n_steps + 1
    t_s = np.arange(n, dtype=np.float64) * p.dt_ctrl_s
    sp_arr = np.array([_setpoint_at(p, float(tk)) for tk in t_s], dtype=np.float64)
    dist_mnm = np.array([_disturbance_at(p, float(tk)) * 1e3 for tk in t_s], dtype=np.float64)

    # 固定随机种子预先生成归一化噪声序列，保证全部独立分支在每个时刻遭遇同源随机扰动
    rng = np.random.default_rng(p.random_seed)
    z_acc = rng.standard_normal(n)
    z_gyro = rng.standard_normal(n)
    z_rw = rng.standard_normal(n)

    if p.gyro_rw_std_deg_s_sqrt_s > 0.0 and n > 1:
        rw_steps = p.gyro_rw_std_deg_s_sqrt_s * math.sqrt(p.dt_ctrl_s) * z_rw
        rw_steps[0] = 0.0
        bias_rw = np.cumsum(rw_steps)
    else:
        bias_rw = np.zeros(n, dtype=np.float64)

    branches: dict[str, BranchTrace] = {}
    metrics: dict[str, BranchMetrics] = {}
    for key in BRANCH_KEYS:
        tr, mt = _run_single_branch(key, p, t_s, sp_arr, z_acc, z_gyro, bias_rw)
        branches[key] = tr
        metrics[key] = mt

    return ClosedLoopRunResult(
        params=p,
        t_s=t_s,
        setpoint_deg=sp_arr,
        torque_dist_mnm=dist_mnm,
        branches=branches,
        metrics=metrics,
    )


def export_closed_loop_csv(result: ClosedLoopRunResult, file_path: Path | str) -> Path:
    """导出全部独立闭环分支的真实角、估计角、控制力矩、饱和标志与故障状态（UTF-8 CSV）。"""
    out_path = Path(file_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    header = ["t_s", "setpoint_deg", "torque_dist_mnm"]
    for key in BRANCH_KEYS:
        header.extend(
            [
                f"{key}_theta_true_deg",
                f"{key}_theta_est_deg",
                f"{key}_torque_sat_mnm",
                f"{key}_saturated",
                f"{key}_fault_state",
            ]
        )

    n = len(result.t_s)
    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        for i in range(n):
            row: list[str] = [
                f"{result.t_s[i]:.6f}",
                f"{result.setpoint_deg[i]:.6f}",
                f"{result.torque_dist_mnm[i]:.6f}",
            ]
            for key in BRANCH_KEYS:
                tr = result.branches[key]
                row.extend(
                    [
                        f"{tr.theta_true_deg[i]:.6f}",
                        f"{tr.theta_est_deg[i]:.6f}",
                        f"{tr.torque_sat_mnm[i]:.6f}",
                        "1" if bool(tr.saturated[i]) else "0",
                        str(int(tr.fault_state[i])),
                    ]
                )
            writer.writerow(row)
    return out_path


class ClosedLoopExperiment:
    """状态化封装：管理当前参数、运行结果、预设加载与 CSV 导出。"""

    def __init__(self, params: ClosedLoopParams | None = None) -> None:
        self._params: ClosedLoopParams = (params or ClosedLoopParams()).validated()
        self._run_count: int = 0
        self._result: ClosedLoopRunResult = self._execute()

    def _execute(self) -> ClosedLoopRunResult:
        self._run_count += 1
        return run_closed_loop_comparison(self._params)

    @property
    def params(self) -> ClosedLoopParams:
        return self._params

    @property
    def result(self) -> ClosedLoopRunResult:
        return self._result

    @property
    def run_count(self) -> int:
        return self._run_count

    def rerun(self, params: ClosedLoopParams | None = None) -> ClosedLoopRunResult:
        if params is not None:
            self._params = params.validated()
        self._result = self._execute()
        return self._result

    def update_params(self, **kwargs) -> ClosedLoopRunResult:
        self._params = replace(self._params, **kwargs).validated()
        self._result = self._execute()
        return self._result

    def load_preset(self, preset: ClosedLoopPreset) -> ClosedLoopRunResult:
        self._params = preset.params.validated()
        self._result = self._execute()
        return self._result

    def export_csv(self, file_path: Path | str) -> Path:
        return export_closed_loop_csv(self._result, file_path)
