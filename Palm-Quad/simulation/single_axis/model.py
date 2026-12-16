"""
单自由度旋转刚体动力学模型（SI 单位，内部角度采用弧度）。

动力学微分方程：
    d(theta)/dt = omega
    d(omega)/dt = (tau_ctrl_sat + tau_dist(t) - c * omega) / I

其中：
    theta        : 刚体转角 (rad)
    omega        : 角速度 (rad/s)
    I            : 转动惯量 (kg·m^2)
    c            : 粘性阻尼系数 (N·m·s/rad)
    tau_ctrl_sat : 经执行器限幅后的实际控制力矩 (N·m)，满足 |tau_ctrl_sat| <= tau_max
    tau_dist(t)  : 外部扰动力矩 (N·m)

数值积分方法：经典四阶龙格-库塔法（RK4），控制力矩在一个控制周期内保持零阶保持（ZOH）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, TYPE_CHECKING
import math
import numpy as np

from config import PlantParams

if TYPE_CHECKING:
    from controller import BaseController


@dataclass
class SimResult:
    """一次完整闭环仿真的时序记录（同时保留角度制与 SI 输出）。"""

    t_s: np.ndarray
    theta_rad: np.ndarray
    theta_deg: np.ndarray
    theta_meas_deg: np.ndarray
    omega_rad_s: np.ndarray
    omega_deg_s: np.ndarray
    setpoint_deg: np.ndarray
    torque_cmd_nm: np.ndarray
    torque_sat_nm: np.ndarray
    torque_unsat_nm: np.ndarray
    torque_dist_nm: np.ndarray
    p_term_nm: np.ndarray
    i_term_nm: np.ndarray
    d_term_nm: np.ndarray
    saturated: np.ndarray


def run_closed_loop(
    plant_params: PlantParams,
    controller: BaseController,
    duration_s: float,
    dt_ctrl_s: float,
    dt_sim_s: float,
    theta0_deg: float = 0.0,
    omega0_deg_s: float = 0.0,
    setpoint_deg_fn: Callable[[float], float] | None = None,
    torque_dist_fn: Callable[[float], float] | None = None,
    sensor_noise_std_rad: float = 0.0,
    random_seed: int | None = None,
) -> SimResult:
    """
    运行离散控制器 + 连续 RK4 单轴对象的闭环仿真（零阶保持 ZOH）。
    """
    if dt_ctrl_s <= 0.0 or dt_sim_s <= 0.0:
        raise ValueError("dt_ctrl_s 和 dt_sim_s 必须大于 0。")
    if duration_s <= 0.0:
        raise ValueError("duration_s 必须大于 0。")

    sp_fn = setpoint_deg_fn if setpoint_deg_fn is not None else (lambda _t: 0.0)
    dist_fn = torque_dist_fn if torque_dist_fn is not None else (lambda _t: 0.0)

    n_steps = int(round(duration_s / dt_ctrl_s))
    n_sub = max(1, int(round(dt_ctrl_s / dt_sim_s)))
    sub_dt = dt_ctrl_s / n_sub

    rng = np.random.default_rng(random_seed) if sensor_noise_std_rad > 0.0 else None

    plant = SingleAxisPlant(plant_params)
    theta0_rad = math.radians(theta0_deg)
    omega0_rad_s = math.radians(omega0_deg_s)
    plant.reset(theta0_rad, omega0_rad_s)

    # 首个采样时刻测量值用于初始化控制器（避免首拍出现虚假微分跳变）
    first_noise = float(rng.normal(0.0, sensor_noise_std_rad)) if rng is not None else 0.0
    controller.reset(initial_measurement_rad=theta0_rad + first_noise)

    n_log = n_steps + 1
    t_arr = np.zeros(n_log, dtype=float)
    th_rad_arr = np.zeros(n_log, dtype=float)
    th_meas_rad_arr = np.zeros(n_log, dtype=float)
    om_rad_arr = np.zeros(n_log, dtype=float)
    sp_deg_arr = np.zeros(n_log, dtype=float)
    tau_cmd_arr = np.zeros(n_log, dtype=float)
    tau_sat_arr = np.zeros(n_log, dtype=float)
    tau_unsat_arr = np.zeros(n_log, dtype=float)
    tau_dist_arr = np.zeros(n_log, dtype=float)
    p_arr = np.zeros(n_log, dtype=float)
    i_arr = np.zeros(n_log, dtype=float)
    d_arr = np.zeros(n_log, dtype=float)
    sat_arr = np.zeros(n_log, dtype=bool)

    for k in range(n_log):
        t_k = k * dt_ctrl_s
        t_arr[k] = t_k
        th_rad_arr[k] = plant.theta_rad
        om_rad_arr[k] = plant.omega_rad_s

        if k == 0:
            meas_rad = plant.theta_rad + first_noise
        else:
            noise = float(rng.normal(0.0, sensor_noise_std_rad)) if rng is not None else 0.0
            meas_rad = plant.theta_rad + noise
        th_meas_rad_arr[k] = meas_rad

        sp_deg = float(sp_fn(t_k))
        sp_deg_arr[k] = sp_deg
        out = controller.update(math.radians(sp_deg), meas_rad, dt_ctrl_s)

        tau_sat, is_plant_sat = plant.saturate_torque(out.torque_cmd_nm)
        tau_cmd_arr[k] = out.torque_cmd_nm
        tau_sat_arr[k] = tau_sat
        tau_unsat_arr[k] = out.torque_unsat_nm
        tau_dist_arr[k] = float(dist_fn(t_k))
        p_arr[k] = out.p_term_nm
        i_arr[k] = out.i_term_nm
        d_arr[k] = out.d_term_nm
        sat_arr[k] = bool(out.saturated or is_plant_sat)

        if k < n_steps:
            t_sub = t_k
            for _ in range(n_sub):
                plant.step_rk4(out.torque_cmd_nm, dist_fn, t_sub, sub_dt)
                t_sub += sub_dt

    return SimResult(
        t_s=t_arr,
        theta_rad=th_rad_arr,
        theta_deg=np.degrees(th_rad_arr),
        theta_meas_deg=np.degrees(th_meas_rad_arr),
        omega_rad_s=om_rad_arr,
        omega_deg_s=np.degrees(om_rad_arr),
        setpoint_deg=sp_deg_arr,
        torque_cmd_nm=tau_cmd_arr,
        torque_sat_nm=tau_sat_arr,
        torque_unsat_nm=tau_unsat_arr,
        torque_dist_nm=tau_dist_arr,
        p_term_nm=p_arr,
        i_term_nm=i_arr,
        d_term_nm=d_arr,
        saturated=sat_arr,
    )


class SingleAxisPlant:
    """单轴旋转刚体仿真对象。"""

    def __init__(self, params: PlantParams) -> None:
        if params.inertia_kg_m2 <= 0.0:
            raise ValueError("转动惯量 I 必须大于 0。")
        if params.damping_nm_s_rad < 0.0:
            raise ValueError("粘性阻尼系数 c 不能为负。")
        if params.torque_limit_nm <= 0.0:
            raise ValueError("执行器力矩上限 tau_max 必须大于 0。")

        self.params = params
        self.theta_rad: float = 0.0
        self.omega_rad_s: float = 0.0

    def reset(self, theta_rad: float = 0.0, omega_rad_s: float = 0.0) -> None:
        """重置刚体角度与角速度状态。"""
        self.theta_rad = float(theta_rad)
        self.omega_rad_s = float(omega_rad_s)

    def saturate_torque(self, torque_cmd_nm: float) -> tuple[float, bool]:
        """执行器输出限幅，返回 (限幅后力矩, 是否发生限幅)。"""
        limit = self.params.torque_limit_nm
        sat = float(np.clip(torque_cmd_nm, -limit, limit))
        is_sat = abs(torque_cmd_nm) >= limit - 1e-12
        return sat, is_sat

    def derivatives(
        self,
        theta_rad: float,
        omega_rad_s: float,
        torque_ctrl_sat_nm: float,
        torque_dist_nm: float,
    ) -> tuple[float, float]:
        """计算状态导数 (dtheta/dt, domega/dt)。"""
        del theta_rad  # 刚体无重力回复项时，导数不直接依赖 theta
        dtheta = omega_rad_s
        domega = (
            torque_ctrl_sat_nm
            + torque_dist_nm
            - self.params.damping_nm_s_rad * omega_rad_s
        ) / self.params.inertia_kg_m2
        return dtheta, domega

    def step_rk4(
        self,
        torque_ctrl_cmd_nm: float,
        torque_dist_fn: Callable[[float], float],
        t_s: float,
        dt_s: float,
    ) -> tuple[float, bool]:
        """
        使用经典四阶龙格-库塔（RK4）推进单个物理子步。

        参数：
            torque_ctrl_cmd_nm : 本子步内保持不变的控制力矩指令 (N·m)
            torque_dist_fn     : 外部扰动力矩函数 tau_dist(t) -> N·m
            t_s                : 当前子步起始时间 (s)
            dt_s               : 物理积分步长 (s)

        返回：
            (实际施加的限幅控制力矩 N·m, 是否触及饱和上限)
        """
        tau_sat, is_sat = self.saturate_torque(torque_ctrl_cmd_nm)

        th0 = self.theta_rad
        om0 = self.omega_rad_s

        k1_th, k1_om = self.derivatives(th0, om0, tau_sat, torque_dist_fn(t_s))
        k2_th, k2_om = self.derivatives(
            th0 + 0.5 * dt_s * k1_th,
            om0 + 0.5 * dt_s * k1_om,
            tau_sat,
            torque_dist_fn(t_s + 0.5 * dt_s),
        )
        k3_th, k3_om = self.derivatives(
            th0 + 0.5 * dt_s * k2_th,
            om0 + 0.5 * dt_s * k2_om,
            tau_sat,
            torque_dist_fn(t_s + 0.5 * dt_s),
        )
        k4_th, k4_om = self.derivatives(
            th0 + dt_s * k3_th,
            om0 + dt_s * k3_om,
            tau_sat,
            torque_dist_fn(t_s + dt_s),
        )

        self.theta_rad = th0 + (dt_s / 6.0) * (k1_th + 2.0 * k2_th + 2.0 * k3_th + k4_th)
        self.omega_rad_s = om0 + (dt_s / 6.0) * (k1_om + 2.0 * k2_om + 2.0 * k3_om + k4_om)
        return tau_sat, is_sat
