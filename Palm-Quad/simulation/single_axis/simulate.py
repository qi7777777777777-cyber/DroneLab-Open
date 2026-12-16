r"""
Palm Quad 单轴 PID 控制仿真统一入口。

运行本脚本将依次完成：
1. 自动化物理与控制正确性验证（全部通过后继续）；
2. 六组核心仿真实验（A~F）及附加对比（微分滤波、PID 参数灵敏度、抗积分饱和）；
3. 导出所有关键时序 CSV、量化指标总表 summary_metrics.csv 与高清 PNG 图表至 results/。

用法：
    python simulation/single_axis/simulate.py
"""

from __future__ import annotations

import csv
from dataclasses import replace
from pathlib import Path
from typing import Callable

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from config import (
    DEFAULT_CONTROL,
    DEFAULT_GAINS,
    DEFAULT_PLANT,
    DEFAULT_SIM,
    PlantParams,
)
from controller import (
    BaseController,
    NoController,
    PController,
    PDController,
    PIDController,
)
from metrics import SimMetrics, compute_metrics
from model import SimResult, run_closed_loop
from verify import run_all_verifications


RESULTS_DIR = Path(__file__).resolve().parent / "results"

# 配色方案（色盲友好、高对比度）
STYLE_MAP: dict[str, dict[str, object]] = {
    "无控制器": {"color": "#7f7f7f", "linestyle": "--", "linewidth": 1.6},
    "P": {"color": "#e69f00", "linestyle": "-.", "linewidth": 1.8},
    "PD": {"color": "#0072b2", "linestyle": "-", "linewidth": 1.9},
    "PID": {"color": "#d55e00", "linestyle": "-", "linewidth": 2.2},
}


def setup_matplotlib() -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans SC", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.dpi"] = 150
    plt.rcParams["axes.grid"] = True
    plt.rcParams["grid.alpha"] = 0.3


def make_standard_controllers(
    plant: PlantParams = DEFAULT_PLANT,
) -> list[tuple[str, BaseController]]:
    return [
        ("无控制器", NoController()),
        ("P", PController(DEFAULT_GAINS.kp, plant.torque_limit_nm)),
        (
            "PD",
            PDController(
                DEFAULT_GAINS.kp,
                DEFAULT_GAINS.kd,
                plant.torque_limit_nm,
                d_filter_cutoff_hz=DEFAULT_CONTROL.d_filter_cutoff_hz,
                derivative_on_measurement=DEFAULT_CONTROL.derivative_on_measurement,
            ),
        ),
        (
            "PID",
            PIDController(
                DEFAULT_GAINS.kp,
                DEFAULT_GAINS.ki,
                DEFAULT_GAINS.kd,
                plant.torque_limit_nm,
                d_filter_cutoff_hz=DEFAULT_CONTROL.d_filter_cutoff_hz,
                derivative_on_measurement=DEFAULT_CONTROL.derivative_on_measurement,
                anti_windup=DEFAULT_CONTROL.anti_windup,
            ),
        ),
    ]


def save_timeseries_csv(
    path: Path,
    runs: dict[str, SimResult],
) -> None:
    """将同一实验下多个对比运行的时序数据以长表形式保存为 CSV。"""
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "case",
            "t_s",
            "setpoint_deg",
            "theta_deg",
            "theta_meas_deg",
            "omega_deg_s",
            "torque_sat_mnm",
            "torque_unsat_mnm",
            "torque_dist_mnm",
            "p_term_mnm",
            "i_term_mnm",
            "d_term_mnm",
            "saturated",
        ])
        for label, r in runs.items():
            for i in range(len(r.t_s)):
                writer.writerow([
                    label,
                    f"{r.t_s[i]:.4f}",
                    f"{r.setpoint_deg[i]:.4f}",
                    f"{r.theta_deg[i]:.4f}",
                    f"{r.theta_meas_deg[i]:.4f}",
                    f"{r.omega_deg_s[i]:.4f}",
                    f"{r.torque_sat_nm[i] * 1e3:.4f}",
                    f"{r.torque_unsat_nm[i] * 1e3:.4f}",
                    f"{r.torque_dist_nm[i] * 1e3:.4f}",
                    f"{r.p_term_nm[i] * 1e3:.4f}",
                    f"{r.i_term_nm[i] * 1e3:.4f}",
                    f"{r.d_term_nm[i] * 1e3:.4f}",
                    int(r.saturated[i]),
                ])


def fmt_opt(val: float | None, digits: int = 3, suffix: str = "", na: str = "N/A") -> str:
    if val is None:
        return na
    return f"{val:.{digits}f}{suffix}"


def save_summary_metrics_csv(path: Path, metrics_list: list[SimMetrics]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "experiment",
            "controller",
            "rise_time_s",
            "overshoot_pct",
            "overshoot_deg",
            "settling_time_s",
            "steady_state_error_deg",
            "steady_state_mae_deg",
            "peak_error_deg",
            "max_omega_deg_s",
            "peak_torque_mnm",
            "saturation_time_s",
            "iae_deg_s",
        ])
        for m in metrics_list:
            writer.writerow([
                m.experiment,
                m.label,
                "" if m.rise_time_s is None else f"{m.rise_time_s:.4f}",
                "" if m.overshoot_pct is None else f"{m.overshoot_pct:.2f}",
                "" if m.overshoot_deg is None else f"{m.overshoot_deg:.3f}",
                "" if m.settling_time_s is None else f"{m.settling_time_s:.4f}",
                f"{m.steady_state_error_deg:.4f}",
                f"{m.steady_state_mae_deg:.4f}",
                f"{m.peak_error_deg:.4f}",
                f"{m.max_omega_deg_s:.2f}",
                f"{m.peak_torque_mnm:.3f}",
                f"{m.saturation_time_s:.4f}",
                f"{m.iae_deg_s:.3f}",
            ])


def plot_three_panel(
    path: Path,
    title: str,
    runs: dict[str, SimResult],
    show_disturbance: bool = False,
    dist_window: tuple[float, float] | None = None,
    theta_ylim: tuple[float, float] | None = None,
) -> None:
    """绘制标准三联图：角度、角速度、控制输出力矩。"""
    fig, axes = plt.subplots(3, 1, figsize=(9.5, 8.2), sharex=True)
    first_run = next(iter(runs.values()))

    # Panel 1: 角度响应
    ax = axes[0]
    ax.plot(first_run.t_s, first_run.setpoint_deg, color="#222222", linestyle=":", linewidth=1.4, label="目标角度")
    for label, r in runs.items():
        st = STYLE_MAP.get(label, {"linewidth": 1.8})
        ax.plot(r.t_s, r.theta_deg, label=label, **st)
    if dist_window is not None:
        ax.axvspan(dist_window[0], dist_window[1], color="#f0e442", alpha=0.25, label="外部扰动时段")
    if theta_ylim is not None:
        ax.set_ylim(*theta_ylim)
    ax.set_ylabel("角度 θ (°)")
    ax.set_title(title)
    ax.legend(loc="best", ncol=3, fontsize=8.5)

    # Panel 2: 角速度
    ax = axes[1]
    for label, r in runs.items():
        st = STYLE_MAP.get(label, {"linewidth": 1.8})
        ax.plot(r.t_s, r.omega_deg_s, label=label, **st)
    if dist_window is not None:
        ax.axvspan(dist_window[0], dist_window[1], color="#f0e442", alpha=0.25)
    ax.set_ylabel("角速度 ω (°/s)")

    # Panel 3: 控制输出力矩（与饱和限幅、扰动力矩）
    ax = axes[2]
    lim_mnm = DEFAULT_PLANT.torque_limit_nm * 1e3
    ax.axhline(lim_mnm, color="#999999", linestyle=":", linewidth=1.0, label=f"饱和限幅 ±{lim_mnm:.1f} mN·m")
    ax.axhline(-lim_mnm, color="#999999", linestyle=":", linewidth=1.0)
    for label, r in runs.items():
        st = STYLE_MAP.get(label, {"linewidth": 1.8})
        ax.plot(r.t_s, r.torque_sat_nm * 1e3, label=label, **st)
    if show_disturbance:
        ax.plot(
            first_run.t_s,
            first_run.torque_dist_nm * 1e3,
            color="#cc79a7",
            linestyle="--",
            linewidth=1.5,
            label="外部扰动力矩",
        )
    ax.set_ylabel("力矩 τ (mN·m)")
    ax.set_xlabel("时间 t (s)")
    ax.legend(loc="best", ncol=3, fontsize=8.5)

    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def plot_exp_d(path: Path, runs: dict[str, SimResult]) -> None:
    """实验 D 专用图：展示无控制器发散之外，重点对比 P/PD 稳态静差与 PID 积分项抵消机制。"""
    fig, axes = plt.subplots(3, 1, figsize=(9.5, 8.4), sharex=True)
    pid_r = runs["PID"]

    # Panel 1: 角度响应（裁剪视角聚焦闭环控制器，并文字标注无控制器发散）
    ax = axes[0]
    ax.plot(pid_r.t_s, pid_r.setpoint_deg, color="#222222", linestyle=":", linewidth=1.4, label="目标角度 (0°)")
    for label in ("P", "PD", "PID"):
        r = runs[label]
        ax.plot(r.t_s, r.theta_deg, label=label, **STYLE_MAP[label])
    ax.axvline(0.5, color="#cc79a7", linestyle="--", linewidth=1.2, label="偏置力矩投入 (t=0.5s)")
    no_ctrl_end = runs["无控制器"].theta_deg[-1]
    ax.text(
        0.02, 0.92,
        f"注：无控制器在持续偏置力矩下持续加速发散（t=4s 时达 {no_ctrl_end:.0f}°），未同轴绘制以免压缩闭环细节。",
        transform=ax.transAxes, fontsize=8.5, color="#555555",
        bbox=dict(boxstyle="round,pad=0.3", facecolor="#f8f8f8", edgecolor="#cccccc"),
    )
    ax.set_ylabel("角度 θ (°)")
    ax.set_title("实验 D：持续外部偏置力矩 (+1.0 mN·m，约相当于 2 mm 重心偏移)")
    ax.legend(loc="lower right", ncol=3, fontsize=8.5)

    # Panel 2: 控制力矩 vs 偏置力矩
    ax = axes[1]
    for label in ("P", "PD", "PID"):
        r = runs[label]
        ax.plot(r.t_s, r.torque_sat_nm * 1e3, label=f"{label} 输出", **STYLE_MAP[label])
    ax.plot(pid_r.t_s, -pid_r.torque_dist_nm * 1e3, color="#009e73", linestyle=":", linewidth=1.6, label="理想平衡力矩 (-τ_dist)")
    ax.set_ylabel("控制力矩 (mN·m)")
    ax.legend(loc="best", ncol=4, fontsize=8.5)

    # Panel 3: PID 内部 P / I / D 分量演化
    ax = axes[2]
    ax.plot(pid_r.t_s, pid_r.p_term_nm * 1e3, color="#e69f00", linewidth=1.6, label="P 项")
    ax.plot(pid_r.t_s, pid_r.i_term_nm * 1e3, color="#d55e00", linewidth=2.0, label="I 项（自动接管常值偏置）")
    ax.plot(pid_r.t_s, pid_r.d_term_nm * 1e3, color="#0072b2", linewidth=1.5, label="D 项")
    ax.axhline(-1.0, color="#009e73", linestyle=":", linewidth=1.2, label="-τ_dist = -1.0 mN·m")
    ax.set_ylabel("PID 分量 (mN·m)")
    ax.set_xlabel("时间 t (s)")
    ax.legend(loc="best", ncol=4, fontsize=8.5)

    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def plot_exp_e(path: Path, runs: dict[str, SimResult]) -> None:
    """实验 E 专用图：传感器噪声（σ=0.25°）下各控制器及微分低通滤波的作用。"""
    fig, axes = plt.subplots(3, 1, figsize=(9.5, 8.8))
    pid_r = runs["PID"]

    # Panel 1: 真实角度响应（全程 0~4 s）
    ax = axes[0]
    ax.plot(pid_r.t_s, pid_r.setpoint_deg, color="#222222", linestyle=":", linewidth=1.4, label="目标角度")
    ax.plot(pid_r.t_s, pid_r.theta_meas_deg, color="#bbbbbb", linewidth=0.7, alpha=0.65, label="含噪测量值 (σ=0.25°)")
    custom_styles = {
        "P": STYLE_MAP["P"],
        "PD": STYLE_MAP["PD"],
        "PID": STYLE_MAP["PID"],
        "PID(无D滤波)": {"color": "#cc79a7", "linestyle": "--", "linewidth": 1.6},
    }
    for label in ("P", "PD", "PID", "PID(无D滤波)"):
        ax.plot(runs[label].t_s, runs[label].theta_deg, label=label, **custom_styles[label])
    ax.set_xlim(0.0, 4.0)
    ax.set_ylabel("真实角度 θ (°)")
    ax.set_title("实验 E：传感器测量噪声下的 0°→10° 阶跃响应（固定种子 seed=20261211）")
    ax.legend(loc="lower right", ncol=3, fontsize=8.5)

    # Panel 2: 稳态段局部放大（独立横轴 2.2~4.0 s）
    ax = axes[1]
    zoom = pid_r.t_s >= 2.2
    ax.plot(pid_r.t_s[zoom], pid_r.setpoint_deg[zoom], color="#222222", linestyle=":", linewidth=1.3, label="目标 (10°)")
    for label in ("PD", "PID", "PID(无D滤波)"):
        ax.plot(runs[label].t_s[zoom], runs[label].theta_deg[zoom], label=label, **custom_styles[label])
    ax.set_xlim(2.2, 4.0)
    ax.set_ylabel("稳态角度放大 (°)")
    ax.set_xlabel("时间 t (s)（稳态局部放大：2.2~4.0 s）")
    ax.legend(loc="upper left", ncol=4, fontsize=8.5)

    # Panel 3: 控制力矩抖动对比（凸显微分低通滤波的抑噪价值）
    ax = axes[2]
    std_raw = float(np.std(runs["PID(无D滤波)"].torque_sat_nm[zoom] * 1e3))
    std_lpf = float(np.std(runs["PID"].torque_sat_nm[zoom] * 1e3))
    ax.plot(
        runs["PID(无D滤波)"].t_s,
        runs["PID(无D滤波)"].torque_sat_nm * 1e3,
        color="#cc79a7",
        linewidth=1.1,
        alpha=0.85,
        label=f"PID(无D滤波) 稳态σ={std_raw:.3f} mN·m",
    )
    ax.plot(
        runs["PID"].t_s,
        runs["PID"].torque_sat_nm * 1e3,
        color="#d55e00",
        linewidth=1.6,
        label=f"PID(15 Hz D滤波) 稳态σ={std_lpf:.3f} mN·m",
    )
    ax.plot(
        runs["PD"].t_s,
        runs["PD"].torque_sat_nm * 1e3,
        color="#0072b2",
        linewidth=1.1,
        alpha=0.75,
        linestyle="--",
        label="PD(15 Hz D滤波)",
    )
    ax.set_xlim(0.0, 4.0)
    ax.set_ylabel("控制力矩 τ (mN·m)")
    ax.set_xlabel("时间 t (s)")
    ax.legend(loc="upper right", ncol=3, fontsize=8.5)

    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def plot_exp_f(
    path: Path,
    dt_runs: dict[str, SimResult],
    inertia_runs: dict[str, SimResult],
    damping_runs: dict[str, SimResult],
) -> None:
    """实验 F：控制周期与模型参数变化对 PID 闭环鲁棒性的影响。"""
    fig, axes = plt.subplots(2, 2, figsize=(11.5, 7.6))
    palette = ["#0072b2", "#d55e00", "#009e73", "#cc79a7"]

    # (0, 0) 控制周期对比 - 角度
    ax = axes[0, 0]
    first = next(iter(dt_runs.values()))
    ax.plot(first.t_s, first.setpoint_deg, color="#222222", linestyle=":", linewidth=1.3, label="目标 (10°)")
    for (label, r), col in zip(dt_runs.items(), palette):
        ax.plot(r.t_s, r.theta_deg, color=col, linewidth=1.8, label=label)
    ax.set_title("F1：控制周期 dt 变化对 PID 角度响应的影响")
    ax.set_ylabel("角度 θ (°)")
    ax.legend(loc="lower right", fontsize=8.5)

    # (0, 1) 控制周期对比 - 扭矩
    ax = axes[0, 1]
    for (label, r), col in zip(dt_runs.items(), palette):
        ax.step(r.t_s, r.torque_sat_nm * 1e3, where="post", color=col, linewidth=1.4, label=label)
    ax.set_title("F1：不同控制周期下的零阶保持控制力矩")
    ax.set_ylabel("力矩 τ (mN·m)")
    ax.set_xlim(0.4, 2.0)
    ax.legend(loc="upper right", fontsize=8.5)

    # (1, 0) 转动惯量摄动
    ax = axes[1, 0]
    ax.plot(first.t_s, first.setpoint_deg, color="#222222", linestyle=":", linewidth=1.3, label="目标 (10°)")
    for (label, r), col in zip(inertia_runs.items(), palette):
        ax.plot(r.t_s, r.theta_deg, color=col, linewidth=1.9, label=label)
    ax.set_title("F2：转动惯量 I 变化（0.5× / 1.0× / 2.0×）")
    ax.set_xlabel("时间 t (s)")
    ax.set_ylabel("角度 θ (°)")
    ax.legend(loc="lower right", fontsize=8.5)

    # (1, 1) 粘性阻尼摄动
    ax = axes[1, 1]
    ax.plot(first.t_s, first.setpoint_deg, color="#222222", linestyle=":", linewidth=1.3, label="目标 (10°)")
    for (label, r), col in zip(damping_runs.items(), palette):
        ax.plot(r.t_s, r.theta_deg, color=col, linewidth=1.9, label=label)
    ax.set_title("F3：粘性阻尼 c 变化（0.2× / 1.0× / 3.0×）")
    ax.set_xlabel("时间 t (s)")
    ax.set_ylabel("角度 θ (°)")
    ax.legend(loc="lower right", fontsize=8.5)

    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def plot_pid_param_sweep(
    path: Path,
    kp_runs: dict[str, SimResult],
    kd_runs: dict[str, SimResult],
    ki_runs: dict[str, SimResult],
) -> None:
    """PID 参数变化（Kp / Kd / Ki 单因素扫描）对 0°→10° 阶跃响应的影响。"""
    fig, axes = plt.subplots(1, 3, figsize=(13.2, 4.3), sharey=True)
    palette = ["#0072b2", "#d55e00", "#009e73", "#cc79a7"]

    panels = [
        (axes[0], "改变比例增益 Kp（固定 Ki, Kd）", kp_runs),
        (axes[1], "改变微分增益 Kd（固定 Kp, Ki）", kd_runs),
        (axes[2], "改变积分增益 Ki（固定 Kp, Kd）", ki_runs),
    ]
    for ax, title, group in panels:
        first = next(iter(group.values()))
        ax.plot(first.t_s, first.setpoint_deg, color="#222222", linestyle=":", linewidth=1.3, label="目标 (10°)")
        for (label, r), col in zip(group.items(), palette):
            ax.plot(r.t_s, r.theta_deg, color=col, linewidth=1.9, label=label)
        ax.set_title(title, fontsize=10)
        ax.set_xlabel("时间 t (s)")
        ax.set_xlim(0.0, 3.0)
        ax.legend(loc="lower right", fontsize=8.5)

    axes[0].set_ylabel("角度 θ (°)")
    fig.suptitle("PID 单参数灵敏度分析（0° → 10° 阶跃响应）", fontsize=11.5)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def plot_anti_windup(path: Path, runs: dict[str, SimResult]) -> None:
    """超限扰动下抗积分饱和（Clamping）与无抗饱和的对比。"""
    fig, axes = plt.subplots(2, 1, figsize=(9.5, 6.2), sharex=True)
    first = next(iter(runs.values()))

    ax = axes[0]
    ax.plot(first.t_s, first.setpoint_deg, color="#222222", linestyle=":", linewidth=1.3, label="目标 (0°)")
    ax.axvspan(0.30, 0.52, color="#f0e442", alpha=0.25, label="超限扰动 +9.0 mN·m (>8.0 mN·m限幅)")
    ax.plot(runs["PID(开启抗饱和)"].t_s, runs["PID(开启抗饱和)"].theta_deg, color="#0072b2", linewidth=2.0, label="PID(开启抗饱和)")
    ax.plot(runs["PID(关闭抗饱和)"].t_s, runs["PID(关闭抗饱和)"].theta_deg, color="#d55e00", linestyle="--", linewidth=2.0, label="PID(关闭抗饱和)")
    ax.set_ylabel("角度 θ (°)")
    ax.set_title("输出饱和与抗积分饱和效果验证（超限外扰 0.30~0.52 s）")
    ax.legend(loc="upper right", fontsize=8.5)

    ax = axes[1]
    lim = DEFAULT_PLANT.torque_limit_nm * 1e3
    ax.axhline(-lim, color="#999999", linestyle=":", linewidth=1.1, label=f"执行器下限 -{lim:.1f} mN·m")
    ax.plot(runs["PID(开启抗饱和)"].t_s, runs["PID(开启抗饱和)"].i_term_nm * 1e3, color="#0072b2", linewidth=1.9, label="I项(开启抗饱和)")
    ax.plot(runs["PID(关闭抗饱和)"].t_s, runs["PID(关闭抗饱和)"].i_term_nm * 1e3, color="#d55e00", linestyle="--", linewidth=1.9, label="I项(关闭抗饱和，过度累积)")
    ax.plot(runs["PID(开启抗饱和)"].t_s, runs["PID(开启抗饱和)"].torque_sat_nm * 1e3, color="#009e73", linewidth=1.2, alpha=0.75, label="实际输出力矩(开启抗饱和)")
    ax.set_ylabel("力矩 / 积分项 (mN·m)")
    ax.set_xlabel("时间 t (s)")
    ax.legend(loc="lower right", fontsize=8.5)

    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def main() -> None:
    setup_matplotlib()
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    # 0. 先运行自动化正确性检查
    print("=== 1. 运行物理与控制正确性验证 ===")
    checks = run_all_verifications()
    for c in checks:
        print(f"  [{'PASS' if c.passed else 'FAIL'}] {c.name}: {c.detail}")
    if not all(c.passed for c in checks):
        raise SystemExit("验证失败，已中止仿真导出。")

    all_metrics: list[SimMetrics] = []
    dt_ctrl = DEFAULT_CONTROL.dt_ctrl_s
    dt_sim = DEFAULT_SIM.dt_sim_s
    dur = DEFAULT_SIM.duration_s

    # --- 实验 A：初始倾斜 15°，目标回到 0° ---
    print("\n=== 2. 运行实验 A：初始倾斜 15° 归零 ===")
    runs_a: dict[str, SimResult] = {}
    for label, ctrl in make_standard_controllers():
        r = run_closed_loop(DEFAULT_PLANT, ctrl, dur, dt_ctrl, dt_sim, theta0_deg=15.0)
        runs_a[label] = r
        all_metrics.append(
            compute_metrics("A_初始15度归零", label, r.t_s, r.theta_deg, r.omega_deg_s, r.setpoint_deg, r.torque_sat_nm, r.saturated, 0.0, True)
        )
    save_timeseries_csv(RESULTS_DIR / "exp_a_timeseries.csv", runs_a)
    plot_three_panel(RESULTS_DIR / "exp_a_initial_tilt_15deg.png", "实验 A：初始倾斜 15° 归零响应对比（dt=10 ms）", runs_a)

    # --- 实验 B：目标角度从 0° 阶跃至 10° ---
    print("=== 3. 运行实验 B：0° -> 10° 目标阶跃 ===")
    step_fn: Callable[[float], float] = lambda t: 10.0 if t >= 0.5 else 0.0
    runs_b: dict[str, SimResult] = {}
    for label, ctrl in make_standard_controllers():
        r = run_closed_loop(DEFAULT_PLANT, ctrl, dur, dt_ctrl, dt_sim, setpoint_deg_fn=step_fn)
        runs_b[label] = r
        all_metrics.append(
            compute_metrics("B_阶跃0到10度", label, r.t_s, r.theta_deg, r.omega_deg_s, r.setpoint_deg, r.torque_sat_nm, r.saturated, 0.5, True)
        )
    save_timeseries_csv(RESULTS_DIR / "exp_b_timeseries.csv", runs_b)
    plot_three_panel(RESULTS_DIR / "exp_b_step_10deg.png", "实验 B：目标角度 0° → 10° 阶跃响应对比（t=0.5 s 施加）", runs_b)

    # --- 实验 C：短时外部扰动力矩（+4.0 mN·m，持续 0.15 s）---
    print("=== 4. 运行实验 C：短时外部脉冲扰动 ===")
    pulse_fn: Callable[[float], float] = lambda t: 0.004 if 1.0 <= t < 1.15 else 0.0
    runs_c: dict[str, SimResult] = {}
    for label, ctrl in make_standard_controllers():
        r = run_closed_loop(DEFAULT_PLANT, ctrl, dur, dt_ctrl, dt_sim, torque_dist_fn=pulse_fn)
        runs_c[label] = r
        all_metrics.append(
            compute_metrics("C_短时脉冲扰动", label, r.t_s, r.theta_deg, r.omega_deg_s, r.setpoint_deg, r.torque_sat_nm, r.saturated, 1.0, False)
        )
    save_timeseries_csv(RESULTS_DIR / "exp_c_timeseries.csv", runs_c)
    plot_three_panel(
        RESULTS_DIR / "exp_c_impulse_disturbance.png",
        "实验 C：短时外部扰动力矩恢复对比（+4.0 mN·m，1.00~1.15 s）",
        runs_c,
        show_disturbance=True,
        dist_window=(1.0, 1.15),
        theta_ylim=(-20.0, 50.0),
    )

    # --- 实验 D：持续外部偏置力矩（+1.0 mN·m，t >= 0.5 s）---
    print("=== 5. 运行实验 D：持续外部偏置力矩 ===")
    bias_fn: Callable[[float], float] = lambda t: 0.001 if t >= 0.5 else 0.0
    runs_d: dict[str, SimResult] = {}
    for label, ctrl in make_standard_controllers():
        r = run_closed_loop(DEFAULT_PLANT, ctrl, dur, dt_ctrl, dt_sim, torque_dist_fn=bias_fn)
        runs_d[label] = r
        all_metrics.append(
            compute_metrics("D_持续偏置力矩", label, r.t_s, r.theta_deg, r.omega_deg_s, r.setpoint_deg, r.torque_sat_nm, r.saturated, 0.5, False)
        )
    save_timeseries_csv(RESULTS_DIR / "exp_d_timeseries.csv", runs_d)
    plot_exp_d(RESULTS_DIR / "exp_d_bias_disturbance.png", runs_d)

    # --- 实验 E：传感器测量噪声（σ = 0.25°，含无D滤波对照）---
    print("=== 6. 运行实验 E：传感器测量噪声 ===")
    e_controllers: list[tuple[str, BaseController]] = make_standard_controllers() + [
        (
            "PID(无D滤波)",
            PIDController(
                DEFAULT_GAINS.kp,
                DEFAULT_GAINS.ki,
                DEFAULT_GAINS.kd,
                DEFAULT_PLANT.torque_limit_nm,
                d_filter_cutoff_hz=None,
                derivative_on_measurement=True,
                anti_windup="clamping",
                name="PID(无D滤波)",
            ),
        ),
    ]
    runs_e: dict[str, SimResult] = {}
    for label, ctrl in e_controllers:
        r = run_closed_loop(
            DEFAULT_PLANT,
            ctrl,
            dur,
            dt_ctrl,
            dt_sim,
            setpoint_deg_fn=step_fn,
            sensor_noise_std_rad=DEFAULT_SIM.sensor_noise_std_rad,
            random_seed=DEFAULT_SIM.random_seed,
        )
        runs_e[label] = r
        all_metrics.append(
            compute_metrics("E_传感器噪声0.25度", label, r.t_s, r.theta_deg, r.omega_deg_s, r.setpoint_deg, r.torque_sat_nm, r.saturated, 0.5, True)
        )
    save_timeseries_csv(RESULTS_DIR / "exp_e_timeseries.csv", runs_e)
    plot_exp_e(RESULTS_DIR / "exp_e_sensor_noise.png", runs_e)

    # --- 实验 F：控制周期与模型参数变化（均以基准 PID 评估）---
    print("=== 7. 运行实验 F：控制周期与模型参数摄动 ===")
    dt_runs: dict[str, SimResult] = {}
    for dt_ms in (5, 10, 20, 40):
        lbl = f"dt={dt_ms}ms"
        ctrl = PIDController(
            DEFAULT_GAINS.kp, DEFAULT_GAINS.ki, DEFAULT_GAINS.kd, DEFAULT_PLANT.torque_limit_nm,
            d_filter_cutoff_hz=DEFAULT_CONTROL.d_filter_cutoff_hz,
        )
        r = run_closed_loop(DEFAULT_PLANT, ctrl, dur, dt_ms / 1000.0, dt_sim, setpoint_deg_fn=step_fn)
        dt_runs[lbl] = r
        all_metrics.append(
            compute_metrics("F1_控制周期变化", lbl, r.t_s, r.theta_deg, r.omega_deg_s, r.setpoint_deg, r.torque_sat_nm, r.saturated, 0.5, True)
        )

    inertia_runs: dict[str, SimResult] = {}
    for scale in (0.5, 1.0, 2.0):
        lbl = f"I={scale:.1f}x"
        p_mod = replace(DEFAULT_PLANT, inertia_kg_m2=DEFAULT_PLANT.inertia_kg_m2 * scale)
        ctrl = PIDController(
            DEFAULT_GAINS.kp, DEFAULT_GAINS.ki, DEFAULT_GAINS.kd, p_mod.torque_limit_nm,
            d_filter_cutoff_hz=DEFAULT_CONTROL.d_filter_cutoff_hz,
        )
        r = run_closed_loop(p_mod, ctrl, dur, dt_ctrl, dt_sim, setpoint_deg_fn=step_fn)
        inertia_runs[lbl] = r
        all_metrics.append(
            compute_metrics("F2_转动惯量摄动", lbl, r.t_s, r.theta_deg, r.omega_deg_s, r.setpoint_deg, r.torque_sat_nm, r.saturated, 0.5, True)
        )

    damping_runs: dict[str, SimResult] = {}
    for scale in (0.2, 1.0, 3.0):
        lbl = f"c={scale:.1f}x"
        p_mod = replace(DEFAULT_PLANT, damping_nm_s_rad=DEFAULT_PLANT.damping_nm_s_rad * scale)
        ctrl = PIDController(
            DEFAULT_GAINS.kp, DEFAULT_GAINS.ki, DEFAULT_GAINS.kd, p_mod.torque_limit_nm,
            d_filter_cutoff_hz=DEFAULT_CONTROL.d_filter_cutoff_hz,
        )
        r = run_closed_loop(p_mod, ctrl, dur, dt_ctrl, dt_sim, setpoint_deg_fn=step_fn)
        damping_runs[lbl] = r
        all_metrics.append(
            compute_metrics("F3_阻尼系数摄动", lbl, r.t_s, r.theta_deg, r.omega_deg_s, r.setpoint_deg, r.torque_sat_nm, r.saturated, 0.5, True)
        )

    save_timeseries_csv(
        RESULTS_DIR / "exp_f_timeseries.csv",
        {**dt_runs, **inertia_runs, **damping_runs},
    )
    plot_exp_f(RESULTS_DIR / "exp_f_robustness.png", dt_runs, inertia_runs, damping_runs)

    # --- 附加图 1：PID 参数灵敏度分析 ---
    print("=== 8. 运行 PID 参数灵敏度扫描 ===")
    kp_runs: dict[str, SimResult] = {}
    for s in (0.5, 1.0, 2.0, 3.0):
        c = PIDController(DEFAULT_GAINS.kp * s, DEFAULT_GAINS.ki, DEFAULT_GAINS.kd, DEFAULT_PLANT.torque_limit_nm)
        kp_runs[f"Kp={s:.1f}x"] = run_closed_loop(DEFAULT_PLANT, c, dur, dt_ctrl, dt_sim, setpoint_deg_fn=step_fn)

    kd_runs: dict[str, SimResult] = {}
    for s in (0.25, 0.5, 1.0, 2.0):
        c = PIDController(DEFAULT_GAINS.kp, DEFAULT_GAINS.ki, DEFAULT_GAINS.kd * s, DEFAULT_PLANT.torque_limit_nm)
        kd_runs[f"Kd={s:.2f}x"] = run_closed_loop(DEFAULT_PLANT, c, dur, dt_ctrl, dt_sim, setpoint_deg_fn=step_fn)

    ki_runs: dict[str, SimResult] = {}
    for s in (0.0, 0.5, 1.0, 3.0):
        c = PIDController(DEFAULT_GAINS.kp, DEFAULT_GAINS.ki * s, DEFAULT_GAINS.kd, DEFAULT_PLANT.torque_limit_nm)
        ki_runs[f"Ki={s:.1f}x"] = run_closed_loop(DEFAULT_PLANT, c, dur, dt_ctrl, dt_sim, setpoint_deg_fn=step_fn)

    plot_pid_param_sweep(RESULTS_DIR / "pid_param_sweep.png", kp_runs, kd_runs, ki_runs)

    # --- 附加图 2：输出饱和与抗积分饱和对比 ---
    print("=== 9. 运行输出饱和与抗积分饱和对比 ===")
    overload_dist: Callable[[float], float] = lambda t: 0.009 if 0.30 <= t < 0.52 else 0.0
    aw_runs = {
        "PID(开启抗饱和)": run_closed_loop(
            DEFAULT_PLANT,
            PIDController(DEFAULT_GAINS.kp, DEFAULT_GAINS.ki, DEFAULT_GAINS.kd, DEFAULT_PLANT.torque_limit_nm, anti_windup="clamping"),
            3.5, dt_ctrl, dt_sim, torque_dist_fn=overload_dist,
        ),
        "PID(关闭抗饱和)": run_closed_loop(
            DEFAULT_PLANT,
            PIDController(DEFAULT_GAINS.kp, DEFAULT_GAINS.ki, DEFAULT_GAINS.kd, DEFAULT_PLANT.torque_limit_nm, anti_windup="none"),
            3.5, dt_ctrl, dt_sim, torque_dist_fn=overload_dist,
        ),
    }
    for label, r in aw_runs.items():
        all_metrics.append(
            compute_metrics("G_超限扰动抗饱和", label, r.t_s, r.theta_deg, r.omega_deg_s, r.setpoint_deg, r.torque_sat_nm, r.saturated, 0.30, False)
        )
    plot_anti_windup(RESULTS_DIR / "anti_windup_comparison.png", aw_runs)

    # 保存指标汇总表并打印摘要
    save_summary_metrics_csv(RESULTS_DIR / "summary_metrics.csv", all_metrics)

    print("\n=== 量化指标汇总 ===")
    header = (
        f"{'实验':<16} {'方案':<14} {'上升(s)':>8} {'超调(%)':>8} {'稳定(s)':>8} "
        f"{'稳态MAE(°)':>10} {'最大ω(°/s)':>10} {'峰值τ(mNm)':>10} {'饱和(s)':>8} {'IAE(°·s)':>9}"
    )
    print(header)
    print("-" * len(header))
    for m in all_metrics:
        print(
            f"{m.experiment:<16} {m.label:<14} "
            f"{fmt_opt(m.rise_time_s, 3):>8} "
            f"{fmt_opt(m.overshoot_pct, 1):>8} "
            f"{fmt_opt(m.settling_time_s, 3, na='未稳定'):>8} "
            f"{m.steady_state_mae_deg:>10.3f} "
            f"{m.max_omega_deg_s:>10.1f} "
            f"{m.peak_torque_mnm:>10.3f} "
            f"{m.saturation_time_s:>8.3f} "
            f"{m.iae_deg_s:>9.3f}"
        )
    print(f"\n所有数据与图表已输出至：{RESULTS_DIR}")


if __name__ == "__main__":
    main()
