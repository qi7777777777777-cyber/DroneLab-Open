"""
单轴 PID 仿真平台正确性自动化验证套件。

覆盖 6 项核心检查：
1. 基本物理规律：恒定力矩、无阻尼条件下的解析解对照 (θ = 0.5*α*t^2, ω = α*t)。
2. 控制方向正确性：正向偏斜产生负向回复力矩，负向偏斜产生正向回复力矩，且闭环收敛。
3. 惯性守恒检查：无外力、无阻尼时角速度保持恒定。
4. 数值积分步长敏感性：对比 dt_sim = 2 ms, 1 ms, 0.2 ms, 0.1 ms 的最大偏差。
5. 输出限幅与抗积分饱和有效性：超限扰动下限幅严格成立，且抗积分饱和显著减少恢复超调与稳定时间。
6. 统一入口可复现性：带噪声实验重复运行结果完全一致。
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np

from config import DEFAULT_CONTROL, DEFAULT_GAINS, DEFAULT_PLANT, DEFAULT_SIM, PlantParams
from controller import NoController, PController, PDController, PIDController
from metrics import compute_metrics
from model import SingleAxisPlant, run_closed_loop


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    detail: str


def run_all_verifications() -> list[CheckResult]:
    results: list[CheckResult] = []

    # 1. 基本物理规律：恒定外力矩、零阻尼解析解验证
    zero_damp_plant = PlantParams(
        inertia_kg_m2=DEFAULT_PLANT.inertia_kg_m2,
        damping_nm_s_rad=0.0,
        torque_limit_nm=DEFAULT_PLANT.torque_limit_nm,
    )
    tau_const = 0.002  # 2 mN·m
    duration = 1.0
    res_const = run_closed_loop(
        plant_params=zero_damp_plant,
        controller=NoController(),
        duration_s=duration,
        dt_ctrl_s=0.010,
        dt_sim_s=0.001,
        torque_dist_fn=lambda _t: tau_const,
    )
    alpha = tau_const / zero_damp_plant.inertia_kg_m2
    expected_omega = alpha * res_const.t_s
    expected_theta = 0.5 * alpha * (res_const.t_s ** 2)
    max_th_err = float(np.max(np.abs(res_const.theta_rad - expected_theta)))
    max_om_err = float(np.max(np.abs(res_const.omega_rad_s - expected_omega)))
    results.append(
        CheckResult(
            name="1. 恒定力矩零阻尼解析解验证",
            passed=(max_th_err < 1e-10 and max_om_err < 1e-10),
            detail=f"max|Δθ|={max_th_err:.2e} rad, max|Δω|={max_om_err:.2e} rad/s",
        )
    )

    # 2. 控制方向正确性
    pid_dir = PIDController(
        kp=DEFAULT_GAINS.kp,
        ki=DEFAULT_GAINS.ki,
        kd=DEFAULT_GAINS.kd,
        torque_limit_nm=DEFAULT_PLANT.torque_limit_nm,
    )
    pid_dir.reset(initial_measurement_rad=math.radians(15.0))
    out_pos = pid_dir.update(0.0, math.radians(15.0), 0.010)
    pid_dir.reset(initial_measurement_rad=math.radians(-15.0))
    out_neg = pid_dir.update(0.0, math.radians(-15.0), 0.010)
    res_conv = run_closed_loop(
        plant_params=DEFAULT_PLANT,
        controller=PIDController(
            DEFAULT_GAINS.kp, DEFAULT_GAINS.ki, DEFAULT_GAINS.kd, DEFAULT_PLANT.torque_limit_nm
        ),
        duration_s=2.0,
        dt_ctrl_s=0.010,
        dt_sim_s=0.001,
        theta0_deg=15.0,
    )
    dir_ok = (out_pos.torque_cmd_nm < 0.0) and (out_neg.torque_cmd_nm > 0.0) and (abs(res_conv.theta_deg[-1]) < 0.05)
    results.append(
        CheckResult(
            name="2. 控制方向与收敛性检查",
            passed=dir_ok,
            detail=(
                f"+15°->τ={out_pos.torque_cmd_nm*1e3:+.3f} mN·m, "
                f"-15°->τ={out_neg.torque_cmd_nm*1e3:+.3f} mN·m, "
                f"2s末角={res_conv.theta_deg[-1]:+.4f}°"
            ),
        )
    )

    # 3. 无外力、无阻尼时角速度守恒
    omega0_deg_s = 45.0
    res_free = run_closed_loop(
        plant_params=zero_damp_plant,
        controller=NoController(),
        duration_s=2.0,
        dt_ctrl_s=0.010,
        dt_sim_s=0.001,
        theta0_deg=5.0,
        omega0_deg_s=omega0_deg_s,
    )
    omega_drift = float(np.max(np.abs(res_free.omega_deg_s - omega0_deg_s)))
    theta_err_free = float(np.max(np.abs(res_free.theta_deg - (5.0 + omega0_deg_s * res_free.t_s))))
    results.append(
        CheckResult(
            name="3. 无外力无阻尼角速度守恒检查",
            passed=(omega_drift < 1e-12 and theta_err_free < 1e-10),
            detail=f"max|Δω|={omega_drift:.2e} deg/s, max|Δθ|={theta_err_free:.2e} deg",
        )
    )

    # 4. 数值积分步长敏感性检查（固定 10 ms 控制周期，改变 RK4 子步长）
    step_sizes = [0.002, 0.001, 0.0002, 0.0001]
    step_runs = {}
    for dt_s in step_sizes:
        ctrl = PIDController(
            DEFAULT_GAINS.kp,
            DEFAULT_GAINS.ki,
            DEFAULT_GAINS.kd,
            DEFAULT_PLANT.torque_limit_nm,
            d_filter_cutoff_hz=DEFAULT_CONTROL.d_filter_cutoff_hz,
        )
        step_runs[dt_s] = run_closed_loop(
            plant_params=DEFAULT_PLANT,
            controller=ctrl,
            duration_s=3.0,
            dt_ctrl_s=0.010,
            dt_sim_s=dt_s,
            theta0_deg=15.0,
        )
    ref_run = step_runs[0.0001]
    diff_1ms = float(np.max(np.abs(step_runs[0.001].theta_deg - ref_run.theta_deg)))
    diff_2ms = float(np.max(np.abs(step_runs[0.002].theta_deg - ref_run.theta_deg)))
    diff_02ms = float(np.max(np.abs(step_runs[0.0002].theta_deg - ref_run.theta_deg)))
    results.append(
        CheckResult(
            name="4. RK4 数值积分步长敏感性检查",
            passed=(diff_1ms < 1e-5 and diff_2ms < 1e-4),
            detail=(
                f"相对 0.1ms 参考：2ms最大差={diff_2ms:.2e}°, "
                f"1ms最大差={diff_1ms:.2e}°, 0.2ms最大差={diff_02ms:.2e}°"
            ),
        )
    )

    # 5. 输出限幅与抗积分饱和有效性验证
    # 施加短暂超额扰动（9.0 mN·m > 8.0 mN·m 上限，持续 0.22 s），迫使执行器进入饱和
    overload_dist = lambda t: 0.009 if 0.30 <= t < 0.52 else 0.0
    res_aw = run_closed_loop(
        plant_params=DEFAULT_PLANT,
        controller=PIDController(
            DEFAULT_GAINS.kp,
            DEFAULT_GAINS.ki,
            DEFAULT_GAINS.kd,
            DEFAULT_PLANT.torque_limit_nm,
            anti_windup="clamping",
            name="PID(抗饱和)",
        ),
        duration_s=3.5,
        dt_ctrl_s=0.010,
        dt_sim_s=0.001,
        torque_dist_fn=overload_dist,
    )
    res_noaw = run_closed_loop(
        plant_params=DEFAULT_PLANT,
        controller=PIDController(
            DEFAULT_GAINS.kp,
            DEFAULT_GAINS.ki,
            DEFAULT_GAINS.kd,
            DEFAULT_PLANT.torque_limit_nm,
            anti_windup="none",
            name="PID(无抗饱和)",
        ),
        duration_s=3.5,
        dt_ctrl_s=0.010,
        dt_sim_s=0.001,
        torque_dist_fn=overload_dist,
    )
    sat_bound_ok = (
        float(np.max(np.abs(res_aw.torque_sat_nm))) <= DEFAULT_PLANT.torque_limit_nm + 1e-12
        and float(np.max(np.abs(res_noaw.torque_sat_nm))) <= DEFAULT_PLANT.torque_limit_nm + 1e-12
        and bool(np.any(res_aw.saturated))
    )
    # 扰动撤除后（t > 0.52 s），抗饱和的反向超调与 IAE 应显著小于无抗饱和
    post = res_aw.t_s >= 0.52
    undershoot_aw = float(np.min(res_aw.theta_deg[post]))  # 越过 0° 的负向过冲
    undershoot_noaw = float(np.min(res_noaw.theta_deg[post]))
    m_aw = compute_metrics(
        "AW_CHECK", "clamping", res_aw.t_s, res_aw.theta_deg, res_aw.omega_deg_s,
        res_aw.setpoint_deg, res_aw.torque_sat_nm, res_aw.saturated, 0.30, False
    )
    m_noaw = compute_metrics(
        "AW_CHECK", "none", res_noaw.t_s, res_noaw.theta_deg, res_noaw.omega_deg_s,
        res_noaw.setpoint_deg, res_noaw.torque_sat_nm, res_noaw.saturated, 0.30, False
    )
    aw_effective = (
        sat_bound_ok
        and abs(undershoot_aw) < abs(undershoot_noaw)
        and m_aw.iae_deg_s < m_noaw.iae_deg_s
    )
    results.append(
        CheckResult(
            name="5. 输出限幅与抗积分饱和有效性检查",
            passed=aw_effective,
            detail=(
                f"峰值限幅={np.max(np.abs(res_aw.torque_sat_nm))*1e3:.2f} mN·m; "
                f"反向过冲: 抗饱和 {undershoot_aw:.2f}° vs 无抗饱和 {undershoot_noaw:.2f}°; "
                f"IAE: {m_aw.iae_deg_s:.2f} vs {m_noaw.iae_deg_s:.2f} deg·s"
            ),
        )
    )

    # 6. 随机实验可复现性验证
    def _run_noisy() -> np.ndarray:
        return run_closed_loop(
            plant_params=DEFAULT_PLANT,
            controller=PIDController(
                DEFAULT_GAINS.kp, DEFAULT_GAINS.ki, DEFAULT_GAINS.kd, DEFAULT_PLANT.torque_limit_nm
            ),
            duration_s=2.0,
            dt_ctrl_s=0.010,
            dt_sim_s=0.001,
            setpoint_deg_fn=lambda t: 10.0 if t >= 0.5 else 0.0,
            sensor_noise_std_rad=DEFAULT_SIM.sensor_noise_std_rad,
            random_seed=DEFAULT_SIM.random_seed,
        ).theta_deg

    r1 = _run_noisy()
    r2 = _run_noisy()
    exact_match = bool(np.array_equal(r1, r2))
    results.append(
        CheckResult(
            name="6. 随机实验固定种子可复现性检查",
            passed=exact_match,
            detail=f"两次带噪声运行最大差={float(np.max(np.abs(r1 - r2))):.2e}° (seed={DEFAULT_SIM.random_seed})",
        )
    )

    # 额外保护：确认非物理参数会被拒绝
    bad_rejected = False
    try:
        SingleAxisPlant(PlantParams(inertia_kg_m2=0.0))
    except ValueError:
        bad_rejected = True
    results.append(
        CheckResult(
            name="7. 非法物理参数边界保护检查",
            passed=bad_rejected,
            detail="inertia_kg_m2 <= 0 触发 ValueError",
        )
    )

    return results


if __name__ == "__main__":
    checks = run_all_verifications()
    all_ok = True
    for c in checks:
        tag = "PASS" if c.passed else "FAIL"
        print(f"[{tag}] {c.name}: {c.detail}")
        if not c.passed:
            all_ok = False
    if not all_ok:
        raise SystemExit(1)
