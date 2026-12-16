"""
单轴 PID 控制仿真平台的集中配置参数（国际单位制 SI）。

重要声明：
当前尚无 Palm Quad 实测转动惯量、阻尼与电机推力数据，
本文件中的所有物理参数均属于基于掌心尺寸（~50 g、轴距 ~90 mm）
四旋翼的合理工程假设，后续需通过实物台架测量重新标定。
"""

from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class PlantParams:
    """单自由度旋转刚体假设物理参数（SI 单位）。"""

    # [假设参数] 单轴转动惯量 I (kg·m^2)
    # 估算依据：~50 g 掌心机，4 颗 ~5 g 电机分布在有效力臂 ~32 mm 处，
    # 电机贡献约 4 * 0.005 * 0.032^2 ≈ 2.05e-5，加上机身/电池约 2.5e-5 kg·m^2。
    inertia_kg_m2: float = 2.5e-5

    # [假设参数] 粘性阻尼系数 c (N·m·s/rad)
    # 估算依据：空气阻力与单轴试验台轴承摩擦，对应开环时间常数 I/c = 1.25 s。
    damping_nm_s_rad: float = 2.0e-5

    # [假设参数] 执行器对称控制力矩上限 tau_max (N·m)
    # 估算依据：50 g 整机按推重比 ~2.0，单侧最大差动推力约 0.25 N，
    # 作用在有效力臂 0.032 m 上产生约 8.0 mN·m 最大控制力矩（最大角加速度 320 rad/s^2）。
    torque_limit_nm: float = 0.008


@dataclass(frozen=True)
class ControllerGains:
    """
    基准控制器增益（SI 单位）。

    设计依据（二阶闭环极点配置）：
    对理想线性化对象 I*theta'' + (c + Kd)*theta' + Kp*theta = Kp*theta_ref，
    选取目标自然频率 omega_n = 15.0 rad/s (~2.39 Hz，远低于 100 Hz 采样率)、
    阻尼比 zeta = 0.75（响应迅速且超调小）：
      Kp = I * omega_n^2 = 2.5e-5 * 225 = 5.625e-3 N·m/rad
      Kd = 2 * zeta * I * omega_n - c = 5.625e-4 - 2.0e-5 = 5.425e-4 N·m·s/rad
    在此基础上为 PID 引入积分时间常数 Ti ≈ 0.47 s（对应较慢积分极点 ~2.8 rad/s），
    得到 Ki = 1.20e-2 N·m/(rad·s)，满足三阶闭环稳定且可快速消除常值偏置。
    """

    kp: float = 5.625e-3
    ki: float = 1.20e-2
    kd: float = 5.425e-4


@dataclass(frozen=True)
class ControlConfig:
    """离散控制器默认运行参数。"""

    # 默认离散控制周期 10 ms（100 Hz），与 attitude_bench 标称采样周期一致
    dt_ctrl_s: float = 0.010

    # 微分项一阶低通滤波截止频率 (Hz)；None 表示关闭滤波
    d_filter_cutoff_hz: float | None = 15.0

    # 采用“测量值微分（Derivative-on-Measurement）”，避免设定值阶跃引发微分冲击
    derivative_on_measurement: bool = True

    # 抗积分饱和策略："clamping"（条件积分钳位）或 "none"（关闭，仅作对比验证）
    anti_windup: str = "clamping"


@dataclass(frozen=True)
class SimConfig:
    """数值仿真默认参数。"""

    # 连续动力学 RK4 内部积分步长 1 ms（每 10 ms 控制周期内执行 10 次 RK4 子步）
    dt_sim_s: float = 0.001

    # 默认单次实验总时长 (s)
    duration_s: float = 4.0

    # 随机实验固定种子，保证完全可复现
    random_seed: int = 20261211

    # 实验 E 传感器角度测量高斯白噪声标准差（0.25° -> rad）
    sensor_noise_std_rad: float = math.radians(0.25)


DEFAULT_PLANT = PlantParams()
DEFAULT_GAINS = ControllerGains()
DEFAULT_CONTROL = ControlConfig()
DEFAULT_SIM = SimConfig()
