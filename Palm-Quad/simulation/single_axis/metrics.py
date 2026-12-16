"""
单轴仿真性能指标计算。

所有指标均基于角度制（deg、deg/s）、毫牛·米（mN·m）与秒（s）汇报，
当控制器未稳定或某指标对当前实验场景不适用时，返回 None（导出表格中标为 N/A 或 未稳定）。
"""

from __future__ import annotations

from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class SimMetrics:
    """单次仿真运行的量化性能指标。"""

    experiment: str
    label: str
    rise_time_s: float | None
    overshoot_pct: float | None
    overshoot_deg: float | None
    settling_time_s: float | None
    steady_state_error_deg: float
    steady_state_mae_deg: float
    peak_error_deg: float
    max_omega_deg_s: float
    peak_torque_mnm: float
    saturation_time_s: float
    iae_deg_s: float


def _first_crossing_time(t: np.ndarray, y: np.ndarray, threshold: float) -> float | None:
    """线性插值求 y(t) 首次达到或超过 threshold 的时刻（假设目标朝正方向增加）。"""
    idx = np.where(y >= threshold)[0]
    if len(idx) == 0:
        return None
    i = int(idx[0])
    if i == 0:
        return float(t[0])
    y0, y1 = float(y[i - 1]), float(y[i])
    t0, t1 = float(t[i - 1]), float(t[i])
    if abs(y1 - y0) < 1e-12:
        return t1
    frac = (threshold - y0) / (y1 - y0)
    return t0 + frac * (t1 - t0)


def compute_metrics(
    experiment: str,
    label: str,
    t_s: np.ndarray,
    theta_deg: np.ndarray,
    omega_deg_s: np.ndarray,
    setpoint_deg: np.ndarray,
    torque_sat_nm: np.ndarray,
    saturated: np.ndarray,
    event_time_s: float,
    is_step_like: bool,
    settling_band_deg: float | None = None,
) -> SimMetrics:
    """
    计算 8 项核心指标（并附带峰值误差与稳态均值误差）。

    指标定义：
    - 上升时间 rise_time_s：仅对存在明确初始/目标跃变（|Δθ| >= 1°）的阶跃/归零实验计算，
      定义为响应进度从 10% 上升至 90% 所用时间；扰动抑制类实验记为 None（不适用）。
    - 超调量 overshoot_pct / overshoot_deg：仅对阶跃/归零类实验计算，定义为越过目标值的
      最大反向偏移量占总跃变量 |Δθ| 的百分比；未越过目标则为 0%。
    - 稳定时间 settling_time_s：从事件起始时刻 event_time_s 算起，误差 |θ - θ_ref|
      进入并此后全程保持在容差带内（阶跃类为 max(2%*|Δθ|, 0.5°)，扰动类为 0.5°）的时刻；
      若仿真结束时仍未进入并保持在容差带内，则为 None（未稳定）。
    - 稳态误差 steady_state_error_deg / steady_state_mae_deg：事件发生后最后 20% 时段内的
      有符号平均误差 (θ - θ_ref) 与平均绝对误差 |θ - θ_ref|。
    - 最大角速度 max_omega_deg_s：全程 max|ω(t)| (deg/s)。
    - 控制输出峰值 peak_torque_mnm：全程 max|τ_sat(t)| (mN·m)。
    - 输出饱和持续时间 saturation_time_s：触及执行器饱和的累计时长 (s)。
    - 积分绝对误差 IAE：事件发生后 ∫|θ_ref(t) - θ(t)| dt (deg·s)。
    """
    mask = t_s >= event_time_s - 1e-9
    t_ev = t_s[mask] - event_time_s
    th_ev = theta_deg[mask]
    sp_ev = setpoint_deg[mask]
    err_ev = th_ev - sp_ev
    abs_err_ev = np.abs(err_ev)

    # 1. 上升时间与超调量（阶跃/归零类实验）
    rise_time: float | None = None
    overshoot_pct: float | None = None
    overshoot_deg: float | None = None

    delta = float(sp_ev[-1] - th_ev[0])
    if is_step_like and abs(delta) >= 1.0:
        # 归一化进度 p(t) = (θ(t) - θ_start) / (θ_ref - θ_start)，从 0 走向 1
        progress = (th_ev - th_ev[0]) / delta
        t10 = _first_crossing_time(t_ev, progress, 0.10)
        t90 = _first_crossing_time(t_ev, progress, 0.90)
        if t10 is not None and t90 is not None and t90 >= t10:
            rise_time = t90 - t10

        max_prog = float(np.max(progress))
        overshoot_frac = max(0.0, max_prog - 1.0)
        overshoot_pct = overshoot_frac * 100.0
        overshoot_deg = overshoot_frac * abs(delta)

    # 2. 稳定时间
    if settling_band_deg is None:
        band = max(0.02 * abs(delta), 0.5) if (is_step_like and abs(delta) >= 1.0) else 0.5
    else:
        band = float(settling_band_deg)

    outside = np.where(abs_err_ev > band)[0]
    if len(outside) == 0:
        settling_time: float | None = 0.0
    elif int(outside[-1]) < len(t_ev) - 1:
        settling_time = float(t_ev[int(outside[-1]) + 1])
    else:
        settling_time = None

    # 3. 稳态误差（后 20% 窗口）
    tail_start = max(1, int(0.8 * len(err_ev)))
    steady_signed = float(np.mean(err_ev[tail_start:]))
    steady_mae = float(np.mean(abs_err_ev[tail_start:]))

    # 4. 峰值误差、最大角速度、峰值控制力矩
    peak_err = float(np.max(abs_err_ev))
    max_omega = float(np.max(np.abs(omega_deg_s)))
    peak_torque_mnm = float(np.max(np.abs(torque_sat_nm)) * 1000.0)

    # 5. 输出饱和持续时间（按相邻采样时间间隔累计）
    if len(t_s) >= 2:
        dt_arr = np.diff(t_s)
        sat_time = float(np.sum(dt_arr[saturated[:-1]]))
    else:
        sat_time = 0.0

    # 6. IAE（梯形数值积分）
    iae = float(np.trapezoid(abs_err_ev, t_ev))

    return SimMetrics(
        experiment=experiment,
        label=label,
        rise_time_s=rise_time,
        overshoot_pct=overshoot_pct,
        overshoot_deg=overshoot_deg,
        settling_time_s=settling_time,
        steady_state_error_deg=steady_signed,
        steady_state_mae_deg=steady_mae,
        peak_error_deg=peak_err,
        max_omega_deg_s=max_omega,
        peak_torque_mnm=peak_torque_mnm,
        saturation_time_s=sat_time,
        iae_deg_s=iae,
    )
