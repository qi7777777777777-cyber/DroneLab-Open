"""
Palm Quad Lab 内置 8 个一键加载教学实验预设。

每个预设均包含完整参数配置、可选定时物理扰动及面向初学者的中文实验指导：
- 实验目的
- 当前参数设置
- 应当观察的现象
- 相关控制理论
"""

from __future__ import annotations

from dataclasses import dataclass, field
from simulation_engine import LabParameters, ScheduledDisturbance


@dataclass(frozen=True)
class TeachingPreset:
    id: str
    title: str
    short_tag: str
    purpose: str
    param_summary: str
    observations: str
    theory: str
    params: LabParameters
    scheduled_pulses: tuple[ScheduledDisturbance, ...] = field(default_factory=tuple)
    recommended_speed: float = 1.0


def build_teaching_presets() -> list[TeachingPreset]:
    return [
        TeachingPreset(
            id="free_rotation",
            title="1. 自由旋转（无控制器）",
            short_tag="自由旋转",
            purpose="建立对单轴刚体惯性与粘性阻尼的直观物理认知，作为闭环控制的开环基准。",
            param_summary="控制器=无控制；初始角度 15°、初始角速度 +90°/s；I=2.5e-5 kg·m²，c=2.0e-5 N·m·s/rad。",
            observations="横杆靠惯性继续朝正方向转动，角速度受微弱空气/轴承阻尼指数衰减，最终停在任意角度而不会回到 0°；控制力矩始终为 0。",
            theory="牛顿旋转定律 I·ω' = -c·ω。无反馈控制力矩时，姿态是中性稳定的——系统没有“目标概念”，任意扰动都会留下永久角度漂移。",
            params=LabParameters(
                controller_mode="NONE",
                initial_theta_deg=15.0,
                initial_omega_deg_s=90.0,
                setpoint_deg=0.0,
            ),
        ),
        TeachingPreset(
            id="p_oscillation",
            title="2. 纯 P 控制振荡",
            short_tag="纯 P 振荡",
            purpose="观察仅用比例项（虚拟弹簧）且缺乏阻尼时，离散控制闭环如何产生等幅甚至增幅振荡。",
            param_summary="控制器=P；Kp=5.625 mN·m/rad，Ki=0，Kd=0；dt=10 ms；初始倾斜 15°，目标 0°。",
            observations="横杆迅速冲过 0° 并来回剧烈摆动，振幅随时间缓慢增大（永不收敛）；角速度与角度相位相差约 90°。",
            theory="纯 P 仅提供回复刚度、不消耗动能。更关键的是 10 ms 零阶保持（ZOH）引入等效负阻尼 -0.5·Kp·dt = -2.81e-5，超过对象自身阻尼 c=2.0e-5，导致离散闭环失稳。",
            params=LabParameters(
                controller_mode="P",
                initial_theta_deg=15.0,
                initial_omega_deg_s=0.0,
                setpoint_deg=0.0,
            ),
        ),
        TeachingPreset(
            id="pd_fast_recovery",
            title="3. PD 快速回正",
            short_tag="PD 快速回正",
            purpose="体验微分项 D 作为“主动减震器”对消除振荡、实现干脆无超调回正的决定性作用。",
            param_summary="控制器=PD；Kp=5.625 mN·m/rad，Kd=0.5425 mN·m·s/rad（15 Hz 滤波）；初始 15° → 目标 0°。",
            observations="与实验 2 相比，加入 D 项后横杆在约 0.24 s 内干脆平滑地回到 0°，几乎零超调；可尝试用鼠标反复拨动横杆观察刹停手感。",
            theory="二阶极点配置：Kp 决定自然频率 ωn=15 rad/s，Kd 主动提供阻尼使阻尼比 ζ≈0.75。在无持续外力偏置时，PD 往往拥有最优瞬态品质。",
            params=LabParameters(
                controller_mode="PD",
                initial_theta_deg=15.0,
                initial_omega_deg_s=0.0,
                setpoint_deg=0.0,
            ),
        ),
        TeachingPreset(
            id="pid_bias_rejection",
            title="4. PID 消除持续偏差",
            short_tag="PID 消偏置",
            purpose="理解积分项 I 如何自动“记住并抵消”重心偏移或电机推力不一致造成的常值偏置力矩。",
            param_summary="控制器=PID；持续外扰偏置 +1.0 mN·m（相当于 50 g 机身重心偏 2 mm）；目标 0°。建议中途切换到 PD 对比！",
            observations="PID 初始短暂偏斜约 8.8° 后稳步拉回 0.0°；观察下方控制曲线可见 I 项自动爬升至 -1.0 mN·m 接管外扰，P/D 项回零。若切换为 PD，机身将永久歪在约 +10.2°。",
            theory="内模原理：常值扰动在拉氏域含 1/s 极点，只有控制器包含积分环节 Ki/s 才能实现零稳态静差（无静差跟踪）。",
            params=LabParameters(
                controller_mode="PID",
                initial_theta_deg=0.0,
                initial_omega_deg_s=0.0,
                setpoint_deg=0.0,
                bias_torque_nm=0.001,
            ),
        ),
        TeachingPreset(
            id="integral_windup",
            title="5. 积分饱和（关闭抗饱和）",
            short_tag="积分饱和",
            purpose="观察当外力超过执行器最大力矩且未做抗积分饱和防护时，积分器过度累积引发的剧烈甩尾过冲。",
            param_summary="控制器=PID；抗积分饱和=关闭，积分限幅放宽至 50 mN·m；0.30~0.52 s 施加 +9.0 mN·m 超限外扰（>8.0 mN·m 限幅）。",
            observations="扰动期间控制输出顶死在 -8.0 mN·m（红灯报警），而 I 项曲线一路疯涨超过限幅；扰动撤除后横杆反向猛甩约 -84° 才慢慢刹住。",
            theory="积分饱和（Integrator Windup）：执行器饱和时反馈环路等效断开，积分项持续累加无法生效的“欠账”，恢复时必须靠巨大的反向误差才能把积分退清。",
            params=LabParameters(
                controller_mode="PID",
                initial_theta_deg=0.0,
                initial_omega_deg_s=0.0,
                setpoint_deg=0.0,
                torque_limit_nm=0.008,
                integral_limit_nm=0.050,
                anti_windup_enabled=False,
            ),
            scheduled_pulses=(ScheduledDisturbance(0.30, 0.52, 0.009),),
            recommended_speed=0.5,
        ),
        TeachingPreset(
            id="anti_windup",
            title="6. 抗积分饱和（条件钳位）",
            short_tag="抗积分饱和",
            purpose="在与实验 5 完全相同的超限外扰下，验证条件积分钳位（Clamping）如何大幅抑制恢复过冲。",
            param_summary="控制器=PID；抗积分饱和=开启，积分限幅=8.0 mN·m；同样在 0.30~0.52 s 施加 +9.0 mN·m 超限外扰。",
            observations="输出触及 -8.0 mN·m 饱和线期间，I 项自动冻结不再飙升；扰动撤除后反向过冲从 -84° 骤降至约 -19°（降低 77%），更快回归平稳。",
            theory="条件积分钳位：检测到输出饱和且当前误差仍朝饱和方向推动时暂停积分，既保留正常工况下的消静差能力，又避免失控甩尾。",
            params=LabParameters(
                controller_mode="PID",
                initial_theta_deg=0.0,
                initial_omega_deg_s=0.0,
                setpoint_deg=0.0,
                torque_limit_nm=0.008,
                integral_limit_nm=0.008,
                anti_windup_enabled=True,
            ),
            scheduled_pulses=(ScheduledDisturbance(0.30, 0.52, 0.009),),
            recommended_speed=0.5,
        ),
        TeachingPreset(
            id="noise_and_d_filter",
            title="7. 传感器噪声与微分放大",
            short_tag="噪声与D滤波",
            purpose="观察真实 IMU 测量噪声如何经微分项被高频放大成执行器抖动，并对比开启/关闭微分低通滤波的效果。",
            param_summary="控制器=PID；传感器角度噪声 σ=0.25°；初始先关闭微分低通滤波；目标 10°。运行中可勾选“微分低通滤波 15 Hz”即时对比！",
            observations="关闭滤波时，下方控制力矩曲线与 D 项剧烈毛刺抖动（标准差约 0.37 mN·m），电机箭头高频闪烁；勾选 15 Hz 滤波后力矩抖动立刻减半以上而角度同样平稳。",
            theory="离散差分 Δθ/Δt 在 100 Hz 下将高频噪声放大百倍；一阶低通滤波在保证主频段相位裕度的同时，大幅衰减高频噪声、保护真实电机不过热。",
            params=LabParameters(
                controller_mode="PID",
                initial_theta_deg=0.0,
                initial_omega_deg_s=0.0,
                setpoint_deg=10.0,
                sensor_noise_std_deg=0.25,
                d_filter_enabled=False,
                d_filter_cutoff_hz=15.0,
            ),
        ),
        TeachingPreset(
            id="control_period_effect",
            title="8. 控制周期变化（采样滞后）",
            short_tag="控制周期影响",
            purpose="验证离散控制周期过慢（如 40 ms / 25 Hz）如何降低相位裕度、恶化超调与振荡。",
            param_summary="控制器=PID（保持基准增益）；控制周期设为 40 ms（25 Hz）；初始 0° → 目标 10°。可在“环境与模型”页切换 5/10/20/40 ms 对比。",
            observations="在 40 ms 周期下，控制力矩呈现明显阶梯状，角度超调飙升至约 35% 并伴随多次明显抖振；切回 10 ms（100 Hz）后立刻恢复平滑收敛。",
            theory="数字控制中，零阶保持引入约 Δt/2 的纯延迟，对应相位滞后 Δφ = ω·Δt/2。飞行器姿态环通常要求采样频率至少为闭环带宽的 10~20 倍以上。",
            params=LabParameters(
                controller_mode="PID",
                initial_theta_deg=0.0,
                initial_omega_deg_s=0.0,
                setpoint_deg=10.0,
                dt_ctrl_s=0.040,
            ),
        ),
    ]
