"""
Palm Quad Lab — V0.5 传感器噪声、漂移与滤波算法教学实验核心引擎。

工程定位与边界：
- 纯软件单轴倾角教学模拟，与 `attitude_bench` 固件实测严格区分。
- 严格分离“数据生成（SensorSimParams -> SensorDataset）”与“滤波评估（FilterParams -> FilterRunResult）”，
  调节滤波参数时共享同一份传感器采样输入，确保同条件公平对比。
- 所有滤波器（因果滑动平均、一阶低通、互补滤波）严格因果，仅使用当前及历史传感器输入；
  真值仅用于生成模拟传感器数据与离线误差/指标评估，绝不泄漏到滤波器中。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import csv
import math
import numpy as np


TRAJECTORY_LABELS: dict[str, str] = {
    "stationary": "静止水平",
    "smooth_step": "平滑阶跃",
    "step": "理想阶跃",
    "sine": "正弦摆动",
}

ESTIMATOR_KEYS: tuple[str, ...] = ("acc", "gyro_int", "ma", "lpf", "cf")

ESTIMATOR_LABELS: dict[str, str] = {
    "acc": "加速度计原始",
    "gyro_int": "陀螺仪积分",
    "ma": "因果滑动平均 (MA)",
    "lpf": "一阶低通 (LPF)",
    "cf": "互补滤波 (CF)",
}


def clamp_float(value: float, lo: float, hi: float) -> float:
    if not math.isfinite(value):
        return lo
    return max(lo, min(hi, float(value)))


def clamp_int(value: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(value)))


@dataclass(frozen=True)
class SensorSimParams:
    """传感器模拟与真值轨迹参数（修改后重新生成采样数据）。"""

    trajectory: str = "stationary"  # stationary | smooth_step | step | sine
    amplitude_deg: float = 0.0  # 静止偏置角或运动幅值 (°)
    sine_freq_hz: float = 0.5  # 正弦频率 (Hz)
    step_time_s: float = 2.0  # 阶跃起始时刻 (s)
    step_rise_s: float = 0.40  # 平滑阶跃过渡时长 (s)
    sample_rate_hz: float = 100.0  # 采样率 (Hz)，默认 100 Hz (dt = 10 ms)
    duration_s: float = 10.0  # 实验总时长 (s)
    random_seed: int = 20260501  # 固定可见随机种子，确保可复现

    acc_noise_std_deg: float = 2.0  # 加速度计等效倾角高斯噪声 σ (°)
    gyro_noise_std_deg_s: float = 0.4  # 陀螺仪角速度高斯白噪声 σ (°/s)
    gyro_bias_deg_s: float = 0.0  # 陀螺仪固定零偏 (°/s，可正可负)
    gyro_rw_std_deg_s_sqrt_s: float = 0.0  # 陀螺仪慢变随机游走系数 (°/s/√s)

    def clamped_individual(self) -> "SensorSimParams":
        """仅按各字段自身静态合法边界钳位，不做跨字段（duration 耦合）压缩，以保留用户/预设期望意图。"""
        traj = self.trajectory if self.trajectory in TRAJECTORY_LABELS else "stationary"
        return SensorSimParams(
            trajectory=traj,
            amplitude_deg=clamp_float(self.amplitude_deg, -90.0, 90.0),
            sine_freq_hz=clamp_float(self.sine_freq_hz, 0.05, 5.0),
            step_time_s=clamp_float(self.step_time_s, 0.2, 59.5),
            step_rise_s=clamp_float(self.step_rise_s, 0.05, 3.0),
            sample_rate_hz=clamp_float(self.sample_rate_hz, 10.0, 1000.0),
            duration_s=clamp_float(self.duration_s, 1.0, 60.0),
            random_seed=clamp_int(self.random_seed, 0, 2_147_483_647),
            acc_noise_std_deg=clamp_float(self.acc_noise_std_deg, 0.0, 20.0),
            gyro_noise_std_deg_s=clamp_float(self.gyro_noise_std_deg_s, 0.0, 20.0),
            gyro_bias_deg_s=clamp_float(self.gyro_bias_deg_s, -20.0, 20.0),
            gyro_rw_std_deg_s_sqrt_s=clamp_float(self.gyro_rw_std_deg_s_sqrt_s, 0.0, 5.0),
        )

    def validated(self) -> "SensorSimParams":
        base = self.clamped_individual()
        dur = base.duration_s
        step_t = clamp_float(base.step_time_s, 0.2, max(0.2, dur - 0.5))
        rise_max = max(0.05, min(3.0, dur - step_t - 0.2))
        rise_s = clamp_float(base.step_rise_s, 0.05, rise_max)
        return replace(base, step_time_s=step_t, step_rise_s=rise_s)

    def effective_step_rise_max(self) -> float:
        eff = self.validated()
        return max(0.05, min(3.0, eff.duration_s - eff.step_time_s - 0.2))

    @property
    def dt_s(self) -> float:
        return 1.0 / self.validated().sample_rate_hz


@dataclass(frozen=True)
class FilterParams:
    """滤波算法参数（修改时复用现有采样数据，不重新抽样）。"""

    ma_window: int = 15  # 因果滑动平均窗口点数 N (>=1)
    lpf_cutoff_hz: float = 2.0  # 一阶低通截止频率 fc (Hz)
    cf_alpha: float = 0.98  # 互补滤波陀螺权重 α ∈ [0, 0.9995]

    def validated(self) -> "FilterParams":
        return FilterParams(
            ma_window=clamp_int(self.ma_window, 1, 200),
            lpf_cutoff_hz=clamp_float(self.lpf_cutoff_hz, 0.05, 50.0),
            cf_alpha=clamp_float(self.cf_alpha, 0.0, 0.9995),
        )

    def lpf_alpha(self, dt_s: float) -> float:
        p = self.validated()
        w_dt = 2.0 * math.pi * p.lpf_cutoff_hz * max(dt_s, 1e-6)
        return w_dt / (1.0 + w_dt)

    def cf_time_constant_s(self, dt_s: float) -> float:
        p = self.validated()
        if p.cf_alpha >= 0.999999:
            return float("inf")
        return (p.cf_alpha * max(dt_s, 1e-6)) / (1.0 - p.cf_alpha)


@dataclass(frozen=True)
class SensorDataset:
    """一次固定随机种子生成的传感器原始采样集合（只读共享输入）。"""

    sim_params: SensorSimParams
    dt_s: float
    t_s: np.ndarray
    theta_true_deg: np.ndarray
    omega_true_deg_s: np.ndarray
    acc_angle_deg: np.ndarray
    gyro_rate_deg_s: np.ndarray
    gyro_bias_rw_deg_s: np.ndarray
    gyro_int_deg: np.ndarray


@dataclass(frozen=True)
class EstimatorMetrics:
    """单个估计算法在同一次采样上的量化指标。"""

    key: str
    label: str
    rmse_deg: float
    max_abs_error_deg: float
    end_error_deg: float  # 末点有符号误差 θ_est(T) - θ_true(T)
    lag_ms: float | None  # 适用动态场景的响应滞后 (ms)；无法定义时为 None（界面显示 "—"）


@dataclass(frozen=True)
class FilterRunResult:
    """同一次采样下各滤波器的估计轨迹、误差曲线与量化指标。"""

    dataset: SensorDataset
    filter_params: FilterParams
    estimates: dict[str, np.ndarray]  # key in ESTIMATOR_KEYS -> angle (deg)
    errors: dict[str, np.ndarray]  # key in ESTIMATOR_KEYS -> est - true (deg)
    metrics: dict[str, EstimatorMetrics]


@dataclass(frozen=True)
class SensorFilterPreset:
    """V0.5 一键教学实验预设。"""

    preset_id: str
    title: str
    short_tag: str
    sim_params: SensorSimParams
    filter_params: FilterParams
    observation_tip: str


def build_sensor_filter_presets() -> list[SensorFilterPreset]:
    """构建 5 组面向初学者的传感器噪声、漂移与滤波教学预设。"""
    return [
        SensorFilterPreset(
            preset_id="stationary_noise",
            title="1. 静止抖动（加速度计噪声）",
            short_tag="静止噪声",
            sim_params=SensorSimParams(
                trajectory="stationary",
                amplitude_deg=0.0,
                sample_rate_hz=100.0,
                duration_s=10.0,
                random_seed=20260501,
                acc_noise_std_deg=2.0,
                gyro_noise_std_deg_s=0.3,
                gyro_bias_deg_s=0.0,
                gyro_rw_std_deg_s_sqrt_s=0.0,
            ),
            filter_params=FilterParams(ma_window=15, lpf_cutoff_hz=2.0, cf_alpha=0.98),
            observation_tip=(
                "预设观察：默认静止 0° 且加速度计存在测量噪声。"
                "试拖动滑动平均窗口 N 或低通 fc 滑块（同采样输入），观察静止抖动与 RMSE 如何变化。"
            ),
        ),
        SensorFilterPreset(
            preset_id="gyro_drift",
            title="2. 零偏漂移（陀螺为何越积越偏）",
            short_tag="零偏漂移",
            sim_params=SensorSimParams(
                trajectory="stationary",
                amplitude_deg=0.0,
                sample_rate_hz=100.0,
                duration_s=10.0,
                random_seed=20260502,
                acc_noise_std_deg=0.6,
                gyro_noise_std_deg_s=0.25,
                gyro_bias_deg_s=1.5,
                gyro_rw_std_deg_s_sqrt_s=0.20,
            ),
            filter_params=FilterParams(ma_window=15, lpf_cutoff_hz=2.0, cf_alpha=0.98),
            observation_tip=(
                "预设观察：默认静止 0° 下叠加固定零偏与慢变游走，陀螺积分随时间累积漂移，而加速度计与互补滤波保持有界。"
                "试把零偏改为负值或换种子，观察漂移方向与幅度变化。"
            ),
        ),
        SensorFilterPreset(
            preset_id="dynamic_lag",
            title="3. 动态平滑与滞后取舍（平滑阶跃）",
            short_tag="动态滞后",
            sim_params=SensorSimParams(
                trajectory="smooth_step",
                amplitude_deg=25.0,
                step_time_s=2.0,
                step_rise_s=0.40,
                sample_rate_hz=100.0,
                duration_s=10.0,
                random_seed=20260503,
                acc_noise_std_deg=1.5,
                gyro_noise_std_deg_s=0.35,
                gyro_bias_deg_s=0.0,
                gyro_rw_std_deg_s_sqrt_s=0.0,
            ),
            filter_params=FilterParams(ma_window=30, lpf_cutoff_hz=1.2, cf_alpha=0.98),
            observation_tip=(
                "预设观察：默认平滑阶跃 0°→25°。"
                "试增大滑动平均窗口 N 或降低低通 fc，感受静态更平滑与上升段滞后及误差尖峰增大的取舍。"
            ),
        ),
        SensorFilterPreset(
            preset_id="complementary_fusion",
            title="4. 互补融合（噪声+漂移下的正弦运动）",
            short_tag="互补融合",
            sim_params=SensorSimParams(
                trajectory="sine",
                amplitude_deg=20.0,
                sine_freq_hz=0.5,
                sample_rate_hz=100.0,
                duration_s=10.0,
                random_seed=20260504,
                acc_noise_std_deg=2.0,
                gyro_noise_std_deg_s=0.4,
                gyro_bias_deg_s=1.0,
                gyro_rw_std_deg_s_sqrt_s=0.15,
            ),
            filter_params=FilterParams(ma_window=20, lpf_cutoff_hz=1.5, cf_alpha=0.98),
            observation_tip=(
                "预设观察：默认 0.5 Hz 正弦下同时存在加速度计噪声与陀螺漂移。"
                "试改变互补滤波的陀螺权重 α，观察曲线跟随速度、抗噪效果与末端误差怎么变。"
            ),
        ),
        SensorFilterPreset(
            preset_id="ideal_bias_check",
            title="5. 纯恒偏理论校验（bias × t）",
            short_tag="恒偏校验",
            sim_params=SensorSimParams(
                trajectory="stationary",
                amplitude_deg=0.0,
                sample_rate_hz=100.0,
                duration_s=10.0,
                random_seed=20260505,
                acc_noise_std_deg=0.0,
                gyro_noise_std_deg_s=0.0,
                gyro_bias_deg_s=2.0,
                gyro_rw_std_deg_s_sqrt_s=0.0,
            ),
            filter_params=FilterParams(ma_window=15, lpf_cutoff_hz=2.0, cf_alpha=0.98),
            observation_tip=(
                "预设观察：默认无噪静止 +2 °/s × 10 s = +20°，互补滤波收敛于有界稳态偏差。"
                "试把零偏改为负值，观察积分漂移与稳态偏差方向如何反向。"
            ),
        ),
    ]


# --- 1. 真值轨迹与传感器采样生成 ---


def generate_ground_truth(params: SensorSimParams) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """生成时间轴 t_s、真值角度 theta_true_deg 与与离散积分一致的真实角速度 omega_true_deg_s。"""
    p = params.validated()
    dt_s = 1.0 / p.sample_rate_hz
    n_samples = int(round(p.duration_s * p.sample_rate_hz)) + 1
    t_s = np.arange(n_samples, dtype=np.float64) * dt_s

    if p.trajectory == "stationary":
        theta = np.full(n_samples, p.amplitude_deg, dtype=np.float64)
        omega0 = 0.0
    elif p.trajectory == "smooth_step":
        u = np.clip((t_s - p.step_time_s) / p.step_rise_s, 0.0, 1.0)
        # C^2 五次平滑阶跃：起点与终点速度、加速度均为 0，50% 跃变点严格位于 t_step + 0.5*rise_s
        s = u * u * u * (10.0 + u * (-15.0 + 6.0 * u))
        theta = p.amplitude_deg * s
        omega0 = 0.0
    elif p.trajectory == "step":
        theta = np.where(t_s >= p.step_time_s - 1e-12, p.amplitude_deg, 0.0).astype(np.float64)
        omega0 = 0.0
    elif p.trajectory == "sine":
        w = 2.0 * math.pi * p.sine_freq_hz
        theta = p.amplitude_deg * np.sin(w * t_s)
        omega0 = p.amplitude_deg * w
    else:
        theta = np.zeros(n_samples, dtype=np.float64)
        omega0 = 0.0

    # 使用离散步间平均角速度，确保无噪无偏无漂移时离散积分精确还原 theta_true，
    # 且纯恒偏时积分误差严格等于 bias * t。
    omega = np.empty(n_samples, dtype=np.float64)
    omega[0] = omega0
    if n_samples > 1:
        omega[1:] = np.diff(theta) / dt_s
    return t_s, theta, omega


def generate_sensor_dataset(params: SensorSimParams) -> SensorDataset:
    """按固定随机种子生成单轴加速度计倾角、陀螺角速度与陀螺积分数据。"""
    p = params.validated()
    dt_s = 1.0 / p.sample_rate_hz
    t_s, theta_true, omega_true = generate_ground_truth(p)
    n = len(t_s)

    rng = np.random.default_rng(p.random_seed)

    # 无论各噪声项是否为 0，均按固定顺序生成标准正态序列，保证不同参数间随机流隔离清晰
    z_acc = rng.standard_normal(n)
    z_gyro = rng.standard_normal(n)
    z_rw = rng.standard_normal(n)

    if p.acc_noise_std_deg > 0.0:
        acc_angle = theta_true + p.acc_noise_std_deg * z_acc
    else:
        acc_angle = theta_true.copy()

    if p.gyro_rw_std_deg_s_sqrt_s > 0.0 and n > 1:
        rw_steps = p.gyro_rw_std_deg_s_sqrt_s * math.sqrt(dt_s) * z_rw
        rw_steps[0] = 0.0
        bias_rw = np.cumsum(rw_steps)
    else:
        bias_rw = np.zeros(n, dtype=np.float64)

    gyro_noise = (p.gyro_noise_std_deg_s * z_gyro) if p.gyro_noise_std_deg_s > 0.0 else np.zeros(n, dtype=np.float64)
    gyro_rate = omega_true + p.gyro_bias_deg_s + bias_rw + gyro_noise

    # 按 dt 积分得到陀螺角度（起点对齐初始真值角度，避免人为初值跳变）
    gyro_int = np.empty(n, dtype=np.float64)
    gyro_int[0] = theta_true[0]
    if n > 1:
        gyro_int[1:] = theta_true[0] + np.cumsum(gyro_rate[1:] * dt_s)

    return SensorDataset(
        sim_params=p,
        dt_s=dt_s,
        t_s=t_s,
        theta_true_deg=theta_true,
        omega_true_deg_s=omega_true,
        acc_angle_deg=acc_angle,
        gyro_rate_deg_s=gyro_rate,
        gyro_bias_rw_deg_s=bias_rw,
        gyro_int_deg=gyro_int,
    )


# --- 2. 严格因果滤波器（仅使用当前及历史传感器输入） ---


def causal_moving_average(signal: np.ndarray, window: int) -> np.ndarray:
    """严格因果滑动平均：k 时刻仅平均 [max(0, k-N+1) .. k]，起始瞬态用已有样本数平均无零填充偏差。"""
    n = len(signal)
    w = clamp_int(window, 1, max(1, n))
    if n == 0 or w == 1:
        return np.array(signal, dtype=np.float64, copy=True)
    csum = np.cumsum(np.asarray(signal, dtype=np.float64))
    out = np.empty(n, dtype=np.float64)
    # 起始瞬态 k = 0 .. w-1
    idx_init = np.arange(1, w + 1, dtype=np.float64)
    out[:w] = csum[:w] / idx_init
    # 满窗口 k = w .. n-1
    if n > w:
        out[w:] = (csum[w:] - csum[:-w]) / float(w)
    return out


def first_order_low_pass(signal: np.ndarray, dt_s: float, cutoff_hz: float) -> np.ndarray:
    """严格因果一阶指数低通滤波：y[0]=x[0], y[k]=(1-α)y[k-1]+αx[k]。"""
    x = np.asarray(signal, dtype=np.float64)
    n = len(x)
    if n == 0:
        return np.array([], dtype=np.float64)
    fc = clamp_float(cutoff_hz, 0.05, 50.0)
    w_dt = 2.0 * math.pi * fc * max(dt_s, 1e-6)
    alpha = w_dt / (1.0 + w_dt)
    one_minus = 1.0 - alpha

    out = np.empty(n, dtype=np.float64)
    out[0] = x[0]
    y_prev = float(x[0])
    for k in range(1, n):
        y_prev = one_minus * y_prev + alpha * float(x[k])
        out[k] = y_prev
    return out


def complementary_filter(
    acc_angle_deg: np.ndarray,
    gyro_rate_deg_s: np.ndarray,
    dt_s: float,
    alpha: float,
) -> np.ndarray:
    """严格因果互补滤波：θ[0]=acc[0], θ[k]=α(θ[k-1]+ω[k]dt)+(1-α)acc[k]。"""
    acc = np.asarray(acc_angle_deg, dtype=np.float64)
    gyro = np.asarray(gyro_rate_deg_s, dtype=np.float64)
    n = min(len(acc), len(gyro))
    if n == 0:
        return np.array([], dtype=np.float64)
    a = clamp_float(alpha, 0.0, 0.9995)
    one_minus = 1.0 - a
    dt = max(dt_s, 1e-6)

    out = np.empty(n, dtype=np.float64)
    out[0] = acc[0]
    prev = float(acc[0])
    for k in range(1, n):
        prev = a * (prev + float(gyro[k]) * dt) + one_minus * float(acc[k])
        out[k] = prev
    return out


# --- 3. 响应滞后与量化指标评估 ---


def _estimate_sine_lag_ms(
    t_s: np.ndarray,
    theta_true: np.ndarray,
    est: np.ndarray,
    freq_hz: float,
    amplitude_deg: float,
) -> float | None:
    """正弦轨迹基波锁相滞后（ms）：在稳态整数周期窗口内去直流后投影基波，避免把稳态偏差当延迟。"""
    if abs(amplitude_deg) < 1.0 or freq_hz <= 0.0 or len(t_s) < 16:
        return None
    period_s = 1.0 / freq_hz
    t_end = float(t_s[-1])
    if t_end < 1.2 * period_s:
        return None

    # 跳过前端瞬态（至少跳过 20% 时长，且保留完整整数周期以保证直流与基波严格正交）
    usable_s = t_end * 0.8
    n_cycles = int(math.floor(usable_s / period_s))
    if n_cycles < 1:
        n_cycles = 1
    t_start = max(0.0, t_end - n_cycles * period_s)
    mask = t_s >= (t_start - 1e-12)
    t_w = t_s[mask]
    if len(t_w) < 10:
        return None

    ref_w = theta_true[mask] - float(np.mean(theta_true[mask]))
    est_w = est[mask] - float(np.mean(est[mask]))
    var_est = float(np.var(est_w))
    if var_est < 1e-12:
        return None

    w = 2.0 * math.pi * freq_hz
    c = np.cos(w * t_w)
    s = np.sin(w * t_w)

    a_ref = 2.0 * float(np.mean(ref_w * c))
    b_ref = 2.0 * float(np.mean(ref_w * s))
    amp_ref = math.hypot(a_ref, b_ref)
    if amp_ref < 0.5:
        return None

    a_est = 2.0 * float(np.mean(est_w * c))
    b_est = 2.0 * float(np.mean(est_w * s))
    amp_est = math.hypot(a_est, b_est)
    if amp_est < 0.2 * amp_ref:
        return None

    # 检查基波能量占比（防止严重漂移或纯噪声给出无意义相位）
    fund = a_est * c + b_est * s
    r2 = 1.0 - float(np.var(est_w - fund)) / var_est
    if r2 < 0.50:
        return None

    phi_ref = math.atan2(b_ref, a_ref)
    phi_est = math.atan2(b_est, a_est)
    # 包裹到 (-pi, pi]
    dphi = math.atan2(math.sin(phi_est - phi_ref), math.cos(phi_est - phi_ref))
    return (dphi / w) * 1000.0


def _first_crossing_time(
    t_s: np.ndarray,
    y: np.ndarray,
    target: float,
    rising: bool,
    start_idx: int,
) -> float | None:
    """在 start_idx 之后寻找首次穿越 target 的线性插值时刻。"""
    n = len(t_s)
    if start_idx >= n - 1:
        return None
    for k in range(max(1, start_idx), n):
        y0 = float(y[k - 1])
        y1 = float(y[k])
        if rising:
            crossed = (y0 < target <= y1) or (k == start_idx and y0 >= target)
        else:
            crossed = (y0 > target >= y1) or (k == start_idx and y0 <= target)
        if crossed:
            if abs(y1 - y0) < 1e-12:
                return float(t_s[k])
            frac = (target - y0) / (y1 - y0)
            frac = max(0.0, min(1.0, frac))
            return float(t_s[k - 1] + frac * (t_s[k] - t_s[k - 1]))
    return None


def _estimate_step_lag_ms(
    t_s: np.ndarray,
    theta_true: np.ndarray,
    est: np.ndarray,
    params: SensorSimParams,
) -> float | None:
    """阶跃/平滑阶跃响应滞后（ms）：参考采样轨迹与估计轨迹采用完全相同的自身 50% 过点线性插值口径。"""
    amp = params.amplitude_deg
    if abs(amp) < 1.0 or len(t_s) < 20:
        return None

    dt_s = float(t_s[1] - t_s[0]) if len(t_s) > 1 else (1.0 / params.sample_rate_hz)
    t_end = float(t_s[-1])
    pre_mask = t_s < (params.step_time_s - max(0.02, dt_s * 0.5))
    if int(np.sum(pre_mask)) < 5:
        pre_mask = t_s < (params.step_time_s - 1e-12)
    if int(np.sum(pre_mask)) < 3:
        return None

    post_start = max(
        params.step_time_s + (params.step_rise_s if params.trajectory == "smooth_step" else 0.0) + max(0.3, 3.0 * dt_s),
        t_end - max(0.8, 0.25 * (t_end - params.step_time_s)),
    )
    post_mask = t_s >= (post_start - 1e-12)
    if int(np.sum(post_mask)) < 5:
        return None

    t_post = t_s[post_mask]
    y_post_arr = est[post_mask]
    # 检验后段是否存在持续单调漂移（若漂移显著，则无稳态平台，滞后无定义 -> None）
    if len(t_post) >= 5 and (t_post[-1] - t_post[0]) > 1e-6:
        t_rel = t_post - float(np.mean(t_post))
        denom = float(np.dot(t_rel, t_rel))
        if denom > 1e-12:
            slope = float(np.dot(t_rel, y_post_arr - float(np.mean(y_post_arr)))) / denom
            drift_span = abs(slope) * float(t_post[-1] - t_post[0])
            if drift_span > 0.15 * abs(amp):
                return None

    if float(np.std(y_post_arr)) > 0.35 * abs(amp):
        return None

    # 估计曲线自身前后基线（避免把稳态偏差当成时间延迟）
    y_pre = float(np.median(est[pre_mask]))
    y_post = float(np.mean(y_post_arr))
    dy = y_post - y_pre
    ratio = dy / amp
    if ratio < 0.5 or ratio > 1.5:
        return None
    y_mid = y_pre + 0.5 * dy

    # 参考采样轨迹采用同一前后基线与 50% 过点插值口径（消除理想阶跃半采样偏差）
    true_pre = float(np.median(theta_true[pre_mask]))
    true_post = float(np.mean(theta_true[post_mask]))
    true_mid = true_pre + 0.5 * (true_post - true_pre)

    search_start_t = max(0.0, params.step_time_s - max(0.05, 2.0 * dt_s))
    start_idx = max(1, int(np.searchsorted(t_s, search_start_t, side="left")))
    rising = amp > 0.0
    t_true_50 = _first_crossing_time(t_s, theta_true, true_mid, rising=rising, start_idx=start_idx)
    t_est_50 = _first_crossing_time(t_s, est, y_mid, rising=rising, start_idx=start_idx)
    if t_true_50 is None or t_est_50 is None:
        return None

    return (t_est_50 - t_true_50) * 1000.0


def compute_response_lag_ms(
    dataset: SensorDataset,
    est: np.ndarray,
) -> float | None:
    """按轨迹类型计算响应滞后（ms）；静止或发散漂移无法定义时返回 None。"""
    p = dataset.sim_params
    if p.trajectory == "stationary":
        return None
    if p.trajectory == "sine":
        return _estimate_sine_lag_ms(
            dataset.t_s,
            dataset.theta_true_deg,
            est,
            freq_hz=p.sine_freq_hz,
            amplitude_deg=p.amplitude_deg,
        )
    if p.trajectory in ("smooth_step", "step"):
        return _estimate_step_lag_ms(dataset.t_s, dataset.theta_true_deg, est, p)
    return None


def evaluate_filters(dataset: SensorDataset, filter_params: FilterParams) -> FilterRunResult:
    """在共享传感器采样 dataset 上运行全部滤波器并计算同条件量化指标。"""
    fp = filter_params.validated()
    est_ma = causal_moving_average(dataset.acc_angle_deg, fp.ma_window)
    est_lpf = first_order_low_pass(dataset.acc_angle_deg, dataset.dt_s, fp.lpf_cutoff_hz)
    est_cf = complementary_filter(dataset.acc_angle_deg, dataset.gyro_rate_deg_s, dataset.dt_s, fp.cf_alpha)

    estimates: dict[str, np.ndarray] = {
        "acc": dataset.acc_angle_deg,
        "gyro_int": dataset.gyro_int_deg,
        "ma": est_ma,
        "lpf": est_lpf,
        "cf": est_cf,
    }

    errors: dict[str, np.ndarray] = {}
    metrics: dict[str, EstimatorMetrics] = {}
    true_arr = dataset.theta_true_deg

    for key in ESTIMATOR_KEYS:
        est = estimates[key]
        err = est - true_arr
        errors[key] = err
        rmse = float(np.sqrt(np.mean(err * err))) if len(err) > 0 else 0.0
        max_abs = float(np.max(np.abs(err))) if len(err) > 0 else 0.0
        end_err = float(err[-1]) if len(err) > 0 else 0.0
        lag_ms = compute_response_lag_ms(dataset, est)
        metrics[key] = EstimatorMetrics(
            key=key,
            label=ESTIMATOR_LABELS[key],
            rmse_deg=rmse,
            max_abs_error_deg=max_abs,
            end_error_deg=end_err,
            lag_ms=lag_ms,
        )

    return FilterRunResult(
        dataset=dataset,
        filter_params=fp,
        estimates=estimates,
        errors=errors,
        metrics=metrics,
    )


def export_filter_result_csv(result: FilterRunResult, file_path: Path | str) -> Path:
    """导出含时间、参考真值、原始传感、各估计及误差的 UTF-8 CSV，便于独立复核。"""
    out_path = Path(file_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ds = result.dataset
    est = result.estimates
    err = result.errors

    header = [
        "t_s",
        "theta_true_deg",
        "omega_true_deg_s",
        "acc_angle_deg",
        "gyro_rate_deg_s",
        "gyro_int_deg",
        "ma_deg",
        "lpf_deg",
        "cf_deg",
        "err_acc_deg",
        "err_gyro_int_deg",
        "err_ma_deg",
        "err_lpf_deg",
        "err_cf_deg",
    ]

    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        n = len(ds.t_s)
        for i in range(n):
            writer.writerow(
                [
                    f"{ds.t_s[i]:.6f}",
                    f"{ds.theta_true_deg[i]:.6f}",
                    f"{ds.omega_true_deg_s[i]:.6f}",
                    f"{ds.acc_angle_deg[i]:.6f}",
                    f"{ds.gyro_rate_deg_s[i]:.6f}",
                    f"{est['gyro_int'][i]:.6f}",
                    f"{est['ma'][i]:.6f}",
                    f"{est['lpf'][i]:.6f}",
                    f"{est['cf'][i]:.6f}",
                    f"{err['acc'][i]:.6f}",
                    f"{err['gyro_int'][i]:.6f}",
                    f"{err['ma'][i]:.6f}",
                    f"{err['lpf'][i]:.6f}",
                    f"{err['cf'][i]:.6f}",
                ]
            )
    return out_path


class SensorFilterExperiment:
    """状态化封装：严格隔离传感器采样生成与滤波参数重算，并保留期望参数防止短时长夹取污染。"""

    def __init__(
        self,
        sim_params: SensorSimParams | None = None,
        filter_params: FilterParams | None = None,
    ) -> None:
        self._requested_sim_params: SensorSimParams = (sim_params or SensorSimParams()).clamped_individual()
        self._sim_params: SensorSimParams = self._requested_sim_params.validated()
        self._filter_params: FilterParams = (filter_params or FilterParams()).validated()
        self._generation_count: int = 0
        self._dataset: SensorDataset = generate_sensor_dataset(self._sim_params)
        self._generation_count = 1
        self._result: FilterRunResult = evaluate_filters(self._dataset, self._filter_params)

    @property
    def requested_sim_params(self) -> SensorSimParams:
        """用户/预设期望参数（未受临时短时长跨字段压缩污染）。"""
        return self._requested_sim_params

    @property
    def sim_params(self) -> SensorSimParams:
        """当前实际生效的参数（与 dataset.sim_params 严格一致）。"""
        return self._sim_params

    @property
    def filter_params(self) -> FilterParams:
        return self._filter_params

    @property
    def dataset(self) -> SensorDataset:
        return self._dataset

    @property
    def result(self) -> FilterRunResult:
        return self._result

    @property
    def generation_count(self) -> int:
        """记录传感器采样被重新生成的次数（用于验证调滤波参数时不重抽样）。"""
        return self._generation_count

    def regenerate(self, sim_params: SensorSimParams | None = None) -> FilterRunResult:
        if sim_params is not None:
            self._requested_sim_params = sim_params.clamped_individual()
        self._sim_params = self._requested_sim_params.validated()
        self._dataset = generate_sensor_dataset(self._sim_params)
        self._generation_count += 1
        self._result = evaluate_filters(self._dataset, self._filter_params)
        return self._result

    def update_sim_params(self, **kwargs) -> FilterRunResult:
        new_req = replace(self._requested_sim_params, **kwargs).clamped_individual()
        return self.regenerate(new_req)

    def update_filter_params(self, **kwargs) -> FilterRunResult:
        """仅更新滤波参数并在同一份 SensorDataset 上重算，绝不重新生成传感器采样。"""
        self._filter_params = replace(self._filter_params, **kwargs).validated()
        self._result = evaluate_filters(self._dataset, self._filter_params)
        return self._result

    def load_preset(self, preset: SensorFilterPreset) -> FilterRunResult:
        self._requested_sim_params = preset.sim_params.clamped_individual()
        self._filter_params = preset.filter_params.validated()
        return self.regenerate(self._requested_sim_params)

    def export_csv(self, file_path: Path | str) -> Path:
        return export_filter_result_csv(self._result, file_path)
