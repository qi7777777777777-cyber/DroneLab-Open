"""
Palm Quad V0.8 可视化传感器实验室 — 物理与 IMU 仿真内核（无 GUI 依赖）。

坐标系与符号约定（世界系与机体系均为 FRD：前 +X / 右 +Y / 下 +Z）：
- 固定 yaw = 0；右侧下沉为 roll+，机头抬起为 pitch+。
- 机体到世界旋转矩阵：R = Ry(pitch) @ Rx(roll)。
- 世界重力向量 g_w = [0, 0, +g]^T，水平外力加速度 a_w = [ax_g, ay_g, 0]^T * g。
- 加速度计比力（g 单位）：f_body = R^T @ (a_w / g - [0, 0, 1]^T)。
  静止水平时 f_body = (0, 0, -1)g；水平向前加速 +0.2g 时 acc_pitch_deg ≈ +11.31°。
- 陀螺仪输出机体角速度 omega_b = (gx_dps, gy_dps, gz_dps)，由真实 SO(3) 旋转增量
  R_prev^T @ R_curr 经对数映射求得，自然包含复合轴耦合（例如带滚转角俯仰时 gz_dps != 0）。
- 普通互补滤波（固定时间常数）与自适应互补滤波均严格只使用 IMU 读数与滤波器自身历史，
  绝不读取真实姿态或真实加速度。

模型范围与已知局限（教学隔离版）：
1. 理想无噪 IMU 且初始已知水平，用于隔离线性加速度对重力参考的污染效应；真实 IMU
   存在陀螺零偏与随机游走，若长时间低 trust 仅靠陀螺积分仍会累积漂移。
2. trust（0~1）是重力参考的相对权重，基于比力模长残差 |‖f‖ - 1| 与陀螺预测创新
   ‖f - f_pred‖ 的启发式衰减，不能保证在任意 3D 运动或大零偏下唯一识别真重力。
3. 平台仅做水平平移且倾角与水平加速度相互独立（模拟外力移动的传感器平台，非真实飞行），
   目标倾角限幅在 ±60° 以避开 pitch = ±90° 万向锁奇异点。
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Tuple


# ---------------------------------------------------------------------------
# 公共常量
# ---------------------------------------------------------------------------

DEMO_DURATION_S: float = 8.0

G_MPS2: float = 9.80665
MAX_ANGLE_DEG: float = 60.0
MAX_ACCEL_G: float = 2.0
BRAKE_MAX_G: float = 0.6

# 姿态平滑跟踪参数（时间常数 + 最大角速率，保证 dt 一致性）
ATTITUDE_TAU_S: float = 0.12
ATTITUDE_MAX_RATE_DPS: float = 90.0

# 滤波器参数
COMPLEMENTARY_TAU_S: float = 0.8
ADAPTIVE_NORM_SCALE_G: float = 0.02
ADAPTIVE_INNOV_SCALE_G: float = 0.03
ADAPTIVE_TRUST_TAU_DOWN_S: float = 0.02
ADAPTIVE_TRUST_TAU_UP_S: float = 0.15

# 预设演示参数
_TILT_TARGET_DEG: float = math.degrees(math.atan(0.2))  # ≈ 11.309932474°
_BOUNDARY_EPS_S: float = 1e-9

_Mat3 = Tuple[
    Tuple[float, float, float],
    Tuple[float, float, float],
    Tuple[float, float, float],
]
_Vec3 = Tuple[float, float, float]


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ImuFrame:
    """单步仿真与滤波快照，所有字段均为 float。"""

    t_s: float
    roll_deg: float
    pitch_deg: float
    x_m: float
    y_m: float
    vx_ms: float
    vy_ms: float
    ax_g: float
    ay_g: float
    fx_g: float
    fy_g: float
    fz_g: float
    gx_dps: float
    gy_dps: float
    gz_dps: float
    acc_roll_deg: float
    acc_pitch_deg: float
    est_roll_deg: float
    est_pitch_deg: float
    adaptive_roll_deg: float
    adaptive_pitch_deg: float
    trust: float


# ---------------------------------------------------------------------------
# SO(3) 与几何辅助函数（纯 math，零外部依赖）
# ---------------------------------------------------------------------------

def _clamp(value: float, lo: float, hi: float) -> float:
    if value < lo:
        return lo
    if value > hi:
        return hi
    return value


def _rot_rp(roll_rad: float, pitch_rad: float) -> _Mat3:
    """返回机体到世界的旋转矩阵 R = Ry(pitch) @ Rx(roll)。"""
    cr = math.cos(roll_rad)
    sr = math.sin(roll_rad)
    cp = math.cos(pitch_rad)
    sp = math.sin(pitch_rad)
    return (
        (cp, sp * sr, sp * cr),
        (0.0, cr, -sr),
        (-sp, cp * sr, cp * cr),
    )


def _mat3_transpose(m: _Mat3) -> _Mat3:
    return (
        (m[0][0], m[1][0], m[2][0]),
        (m[0][1], m[1][1], m[2][1]),
        (m[0][2], m[1][2], m[2][2]),
    )


def _mat3_mul(a: _Mat3, b: _Mat3) -> _Mat3:
    return (
        (
            a[0][0] * b[0][0] + a[0][1] * b[1][0] + a[0][2] * b[2][0],
            a[0][0] * b[0][1] + a[0][1] * b[1][1] + a[0][2] * b[2][1],
            a[0][0] * b[0][2] + a[0][1] * b[1][2] + a[0][2] * b[2][2],
        ),
        (
            a[1][0] * b[0][0] + a[1][1] * b[1][0] + a[1][2] * b[2][0],
            a[1][0] * b[0][1] + a[1][1] * b[1][1] + a[1][2] * b[2][1],
            a[1][0] * b[0][2] + a[1][1] * b[1][2] + a[1][2] * b[2][2],
        ),
        (
            a[2][0] * b[0][0] + a[2][1] * b[1][0] + a[2][2] * b[2][0],
            a[2][0] * b[0][1] + a[2][1] * b[1][1] + a[2][2] * b[2][1],
            a[2][0] * b[0][2] + a[2][1] * b[1][2] + a[2][2] * b[2][2],
        ),
    )


def _mat3_t_vec(m: _Mat3, v: _Vec3) -> _Vec3:
    """计算 m^T @ v。"""
    return (
        m[0][0] * v[0] + m[1][0] * v[1] + m[2][0] * v[2],
        m[0][1] * v[0] + m[1][1] * v[1] + m[2][1] * v[2],
        m[0][2] * v[0] + m[1][2] * v[1] + m[2][2] * v[2],
    )


def _so3_exp(rotvec: _Vec3) -> _Mat3:
    """Rodrigues 指数映射 exp([rotvec]_x)。"""
    wx, wy, wz = rotvec
    theta = math.sqrt(wx * wx + wy * wy + wz * wz)
    if theta < 1e-8:
        t2 = theta * theta
        a = 1.0 - t2 / 6.0 + (t2 * t2) / 120.0
        b = 0.5 - t2 / 24.0 + (t2 * t2) / 720.0
    else:
        a = math.sin(theta) / theta
        b = (1.0 - math.cos(theta)) / (theta * theta)

    # K = [w]_x, K^2 = w w^T - (w·w) I
    xx = wx * wx
    yy = wy * wy
    zz = wz * wz
    xy = wx * wy
    xz = wx * wz
    yz = wy * wz

    return (
        (1.0 - b * (yy + zz), -a * wz + b * xy, a * wy + b * xz),
        (a * wz + b * xy, 1.0 - b * (xx + zz), -a * wx + b * yz),
        (-a * wy + b * xz, a * wx + b * yz, 1.0 - b * (xx + yy)),
    )


def _so3_log(r: _Mat3) -> _Vec3:
    """SO(3) 对数映射，返回旋转向量 rotvec，使 exp([rotvec]_x) == r。"""
    trace = r[0][0] + r[1][1] + r[2][2]
    cos_theta = _clamp(0.5 * (trace - 1.0), -1.0, 1.0)
    theta = math.acos(cos_theta)

    vx = r[2][1] - r[1][2]
    vy = r[0][2] - r[2][0]
    vz = r[1][0] - r[0][1]

    if theta < 1e-7:
        scale = 0.5 + (theta * theta) / 12.0
        return (scale * vx, scale * vy, scale * vz)

    sin_theta = math.sin(theta)
    if abs(sin_theta) > 1e-7:
        scale = 0.5 * theta / sin_theta
        return (scale * vx, scale * vy, scale * vz)

    # theta 接近 pi 的兜底分支（本模块倾角限幅 ±60° 不会触发，仅保证数值完备）
    diag = (
        max(0.0, 0.5 * (r[0][0] + 1.0)),
        max(0.0, 0.5 * (r[1][1] + 1.0)),
        max(0.0, 0.5 * (r[2][2] + 1.0)),
    )
    ax = math.sqrt(diag[0])
    ay = math.sqrt(diag[1])
    az = math.sqrt(diag[2])
    if ax >= ay and ax >= az:
        ay = math.copysign(ay, r[0][1])
        az = math.copysign(az, r[0][2])
    elif ay >= az:
        ax = math.copysign(ax, r[0][1])
        az = math.copysign(az, r[1][2])
    else:
        ax = math.copysign(ax, r[0][2])
        ay = math.copysign(ay, r[1][2])
    norm = math.sqrt(ax * ax + ay * ay + az * az)
    if norm <= 1e-12:
        return (0.0, 0.0, 0.0)
    return (theta * ax / norm, theta * ay / norm, theta * az / norm)


def _rp_from_rot(r: _Mat3) -> Tuple[float, float]:
    """从旋转矩阵第 3 行提取 (roll_rad, pitch_rad)，与 yaw 无关。"""
    r20 = r[2][0]
    r21 = r[2][1]
    r22 = r[2][2]
    roll_rad = math.atan2(r21, r22)
    pitch_rad = math.atan2(-r20, math.hypot(r21, r22))
    return (roll_rad, pitch_rad)


def _predict_rp_with_gyro(
    roll_deg: float,
    pitch_deg: float,
    omega_b_rad: _Vec3,
    dt: float,
) -> Tuple[float, float]:
    """使用真实 SO(3) 机体角速度积分预测下一拍 (roll_deg, pitch_deg)。"""
    r_prev = _rot_rp(math.radians(roll_deg), math.radians(pitch_deg))
    d_rot = _so3_exp((omega_b_rad[0] * dt, omega_b_rad[1] * dt, omega_b_rad[2] * dt))
    r_pred = _mat3_mul(r_prev, d_rot)
    pred_roll_rad, pred_pitch_rad = _rp_from_rot(r_pred)
    return (math.degrees(pred_roll_rad), math.degrees(pred_pitch_rad))


def _wrap_angle_diff_deg(target_deg: float, current_deg: float) -> float:
    """将角度差归一到 (-180, 180]。"""
    diff = (target_deg - current_deg + 180.0) % 360.0 - 180.0
    if diff <= -180.0:
        diff += 360.0
    return diff


def _smooth_angle_step(current_deg: float, target_deg: float, dt: float) -> float:
    """一阶平滑 + 最大角速率限幅过渡。"""
    err = target_deg - current_deg
    if abs(err) <= 1e-9:
        return target_deg
    alpha = 1.0 - math.exp(-dt / ATTITUDE_TAU_S)
    delta = err * alpha
    max_delta = ATTITUDE_MAX_RATE_DPS * dt
    delta = _clamp(delta, -max_delta, max_delta)
    next_deg = current_deg + delta
    if abs(target_deg - next_deg) <= 1e-9:
        return target_deg
    return next_deg


# ---------------------------------------------------------------------------
# 预设演示命令（纯函数）
# ---------------------------------------------------------------------------

def demo_command(name: str, t_s: float) -> Tuple[float, float, float, float, bool]:
    """返回指定演示在步开始时刻 t_s 下的控制指令。

    参数：
        name: 'tilt'（原地抬头 atan(0.2)）、'push'（水平加速→匀速→刹车）或
              'mixed'（倾斜与水平平移混合）。
        t_s:  当前步开始时刻（秒），须为有限浮点数。

    返回：
        (roll_deg, pitch_deg, ax_g, ay_g, brake)

    时间分段（含浮点舍入容差 1e-9 s）：
        t < 1.0       : 静止水平
        1.0 <= t < 3.0: push +0.2g / tilt 抬头保持 / mixed 倾斜并加速
        3.0 <= t < 5.0: push 匀速 / tilt 保持抬头 / mixed 保持倾角并匀速
        5.0 <= t < 6.0: push 刹车 / tilt 回平 / mixed 回平并刹车
        t >= 6.0      : 均停稳水平
    """
    if not isinstance(name, str):
        raise ValueError(f"Unknown demo name: {name!r}")
    t_val = float(t_s)
    if not math.isfinite(t_val):
        raise ValueError(f"t_s must be finite, got {t_s!r}")

    if name not in ("tilt", "push", "mixed"):
        raise ValueError(f"Unknown demo name: {name!r}; expected 'tilt', 'push', or 'mixed'")

    t_adj = t_val + _BOUNDARY_EPS_S
    if t_adj < 1.0:
        return (0.0, 0.0, 0.0, 0.0, False)

    if name == "tilt":
        if t_adj < 5.0:
            return (0.0, float(_TILT_TARGET_DEG), 0.0, 0.0, False)
        return (0.0, 0.0, 0.0, 0.0, False)

    if name == "push":
        if t_adj < 3.0:
            return (0.0, 0.0, 0.2, 0.0, False)
        if t_adj < 5.0:
            return (0.0, 0.0, 0.0, 0.0, False)
        if t_adj < 6.0:
            return (0.0, 0.0, 0.0, 0.0, True)
        return (0.0, 0.0, 0.0, 0.0, False)

    # name == "mixed"
    if t_adj < 3.0:
        return (10.0, 8.0, 0.2, 0.15, False)
    if t_adj < 5.0:
        return (10.0, 8.0, 0.0, 0.0, False)
    if t_adj < 6.0:
        return (0.0, 0.0, 0.0, 0.0, True)
    return (0.0, 0.0, 0.0, 0.0, False)


# ---------------------------------------------------------------------------
# 核心仿真与估计引擎
# ---------------------------------------------------------------------------

class VisualImu:
    """无 GUI 依赖的 2 轴倾斜 + 水平平移 IMU 仿真与滤波内核。"""

    def __init__(self, dt: float = 0.01) -> None:
        dt_val = float(dt)
        if not math.isfinite(dt_val) or dt_val <= 0.0:
            raise ValueError(f"dt must be a positive finite float, got {dt!r}")
        self._dt: float = dt_val
        self._step_count: int = 0
        self._roll_deg: float = 0.0
        self._pitch_deg: float = 0.0
        self._x_m: float = 0.0
        self._y_m: float = 0.0
        self._vx_ms: float = 0.0
        self._vy_ms: float = 0.0
        self._est_roll_deg: float = 0.0
        self._est_pitch_deg: float = 0.0
        self._adaptive_roll_deg: float = 0.0
        self._adaptive_pitch_deg: float = 0.0
        self._trust: float = 1.0
        self._frame: ImuFrame = self._make_initial_frame()

    @property
    def dt(self) -> float:
        """仿真固定步长（秒）。"""
        return self._dt

    @staticmethod
    def _make_initial_frame() -> ImuFrame:
        return ImuFrame(
            t_s=0.0,
            roll_deg=0.0,
            pitch_deg=0.0,
            x_m=0.0,
            y_m=0.0,
            vx_ms=0.0,
            vy_ms=0.0,
            ax_g=0.0,
            ay_g=0.0,
            fx_g=0.0,
            fy_g=0.0,
            fz_g=-1.0,
            gx_dps=0.0,
            gy_dps=0.0,
            gz_dps=0.0,
            acc_roll_deg=0.0,
            acc_pitch_deg=0.0,
            est_roll_deg=0.0,
            est_pitch_deg=0.0,
            adaptive_roll_deg=0.0,
            adaptive_pitch_deg=0.0,
            trust=1.0,
        )

    def reset(self) -> ImuFrame:
        """重置到初始水平静止状态并返回初始帧。"""
        self._step_count = 0
        self._roll_deg = 0.0
        self._pitch_deg = 0.0
        self._x_m = 0.0
        self._y_m = 0.0
        self._vx_ms = 0.0
        self._vy_ms = 0.0
        self._est_roll_deg = 0.0
        self._est_pitch_deg = 0.0
        self._adaptive_roll_deg = 0.0
        self._adaptive_pitch_deg = 0.0
        self._trust = 1.0
        self._frame = self._make_initial_frame()
        return self._frame

    def current(self) -> ImuFrame:
        """返回最新一帧 ImuFrame。"""
        return self._frame

    def step(
        self,
        roll_deg: float,
        pitch_deg: float,
        ax_g: float,
        ay_g: float,
        *,
        brake: bool = False,
    ) -> ImuFrame:
        """按 dt 前进 1 步，返回更新后的 ImuFrame。

        若任一数值参数非有限（NaN/Inf），抛出 ValueError 且不污染内部状态。
        """
        target_roll = float(roll_deg)
        target_pitch = float(pitch_deg)
        cmd_ax_g = float(ax_g)
        cmd_ay_g = float(ay_g)
        if not (
            math.isfinite(target_roll)
            and math.isfinite(target_pitch)
            and math.isfinite(cmd_ax_g)
            and math.isfinite(cmd_ay_g)
        ):
            raise ValueError(
                "step inputs must be finite floats, got "
                f"roll_deg={roll_deg!r}, pitch_deg={pitch_deg!r}, "
                f"ax_g={ax_g!r}, ay_g={ay_g!r}"
            )

        dt = self._dt
        target_roll = _clamp(target_roll, -MAX_ANGLE_DEG, MAX_ANGLE_DEG)
        target_pitch = _clamp(target_pitch, -MAX_ANGLE_DEG, MAX_ANGLE_DEG)
        cmd_ax_g = _clamp(cmd_ax_g, -MAX_ACCEL_G, MAX_ACCEL_G)
        cmd_ay_g = _clamp(cmd_ay_g, -MAX_ACCEL_G, MAX_ACCEL_G)

        # 1. 姿态平滑过渡与真实 SO(3) 机体角速度计算
        prev_roll_deg = self._roll_deg
        prev_pitch_deg = self._pitch_deg
        next_roll_deg = _smooth_angle_step(prev_roll_deg, target_roll, dt)
        next_pitch_deg = _smooth_angle_step(prev_pitch_deg, target_pitch, dt)

        r_prev = _rot_rp(math.radians(prev_roll_deg), math.radians(prev_pitch_deg))
        r_next = _rot_rp(math.radians(next_roll_deg), math.radians(next_pitch_deg))
        d_rot = _mat3_mul(_mat3_transpose(r_prev), r_next)
        rotvec = _so3_log(d_rot)
        omega_b_rad: _Vec3 = (rotvec[0] / dt, rotvec[1] / dt, rotvec[2] / dt)
        gx_dps = math.degrees(omega_b_rad[0])
        gy_dps = math.degrees(omega_b_rad[1])
        gz_dps = math.degrees(omega_b_rad[2])

        # 2. 水平平移与刹车积分（不穿零）
        vx_prev = self._vx_ms
        vy_prev = self._vy_ms
        if brake:
            speed = math.hypot(vx_prev, vy_prev)
            if speed <= 1e-12:
                ax_eff_g = 0.0
                ay_eff_g = 0.0
                vx_next = 0.0
                vy_next = 0.0
            else:
                stop_decel = speed / dt
                max_decel = BRAKE_MAX_G * G_MPS2
                if stop_decel <= max_decel:
                    ax_eff_ms2 = -vx_prev / dt
                    ay_eff_ms2 = -vy_prev / dt
                    vx_next = 0.0
                    vy_next = 0.0
                else:
                    ax_eff_ms2 = -max_decel * (vx_prev / speed)
                    ay_eff_ms2 = -max_decel * (vy_prev / speed)
                    vx_next = vx_prev + ax_eff_ms2 * dt
                    vy_next = vy_prev + ay_eff_ms2 * dt
                ax_eff_g = ax_eff_ms2 / G_MPS2
                ay_eff_g = ay_eff_ms2 / G_MPS2
        else:
            ax_eff_g = cmd_ax_g
            ay_eff_g = cmd_ay_g
            vx_next = vx_prev + (ax_eff_g * G_MPS2) * dt
            vy_next = vy_prev + (ay_eff_g * G_MPS2) * dt

        x_next = self._x_m + 0.5 * (vx_prev + vx_next) * dt
        y_next = self._y_m + 0.5 * (vy_prev + vy_next) * dt

        # 3. 加速度计比力（机体系 FRD）：f_body = R^T @ (a_w / g - [0, 0, 1]^T)
        fx_g, fy_g, fz_g = _mat3_t_vec(r_next, (ax_eff_g, ay_eff_g, -1.0))

        # 仅由加速度计比力解算的表观倾角
        acc_roll_deg = math.degrees(math.atan2(-fy_g, -fz_g))
        acc_pitch_deg = math.degrees(math.atan2(fx_g, math.hypot(fy_g, fz_g)))

        # 4. 固定时间常数互补滤波（仅用 IMU 读数与滤波器历史）
        pred_est_roll, pred_est_pitch = _predict_rp_with_gyro(
            self._est_roll_deg,
            self._est_pitch_deg,
            omega_b_rad,
            dt,
        )
        base_gain = 1.0 - math.exp(-dt / COMPLEMENTARY_TAU_S)
        est_roll_deg = pred_est_roll + base_gain * _wrap_angle_diff_deg(acc_roll_deg, pred_est_roll)
        est_pitch_deg = pred_est_pitch + base_gain * _wrap_angle_diff_deg(acc_pitch_deg, pred_est_pitch)

        # 5. 自适应互补滤波（仅用 IMU 读数与滤波器自身预测残差）
        pred_adp_roll, pred_adp_pitch = _predict_rp_with_gyro(
            self._adaptive_roll_deg,
            self._adaptive_pitch_deg,
            omega_b_rad,
            dt,
        )
        r_adp_pred = _rot_rp(math.radians(pred_adp_roll), math.radians(pred_adp_pitch))
        # 若无线性加速度，预测的机体比力应为 R_pred^T @ [0, 0, -1]^T
        exp_fx, exp_fy, exp_fz = _mat3_t_vec(r_adp_pred, (0.0, 0.0, -1.0))

        f_norm = math.sqrt(fx_g * fx_g + fy_g * fy_g + fz_g * fz_g)
        e_norm = abs(f_norm - 1.0)
        e_innov = math.sqrt(
            (fx_g - exp_fx) ** 2 + (fy_g - exp_fy) ** 2 + (fz_g - exp_fz) ** 2
        )

        penalty = (e_norm / ADAPTIVE_NORM_SCALE_G) ** 2 + (e_innov / ADAPTIVE_INNOV_SCALE_G) ** 2
        trust_raw = 1.0 / (1.0 + penalty)
        tau_trust = ADAPTIVE_TRUST_TAU_DOWN_S if trust_raw < self._trust else ADAPTIVE_TRUST_TAU_UP_S
        alpha_trust = math.exp(-dt / tau_trust)
        trust = _clamp(alpha_trust * self._trust + (1.0 - alpha_trust) * trust_raw, 0.0, 1.0)

        adaptive_gain = base_gain * trust
        adaptive_roll_deg = pred_adp_roll + adaptive_gain * _wrap_angle_diff_deg(acc_roll_deg, pred_adp_roll)
        adaptive_pitch_deg = pred_adp_pitch + adaptive_gain * _wrap_angle_diff_deg(acc_pitch_deg, pred_adp_pitch)

        # 6. 提交状态
        self._step_count += 1
        self._roll_deg = next_roll_deg
        self._pitch_deg = next_pitch_deg
        self._x_m = x_next
        self._y_m = y_next
        self._vx_ms = vx_next
        self._vy_ms = vy_next
        self._est_roll_deg = est_roll_deg
        self._est_pitch_deg = est_pitch_deg
        self._adaptive_roll_deg = adaptive_roll_deg
        self._adaptive_pitch_deg = adaptive_pitch_deg
        self._trust = trust

        frame = ImuFrame(
            t_s=float(self._step_count * dt),
            roll_deg=float(next_roll_deg),
            pitch_deg=float(next_pitch_deg),
            x_m=float(x_next),
            y_m=float(y_next),
            vx_ms=float(vx_next),
            vy_ms=float(vy_next),
            ax_g=float(ax_eff_g),
            ay_g=float(ay_eff_g),
            fx_g=float(fx_g),
            fy_g=float(fy_g),
            fz_g=float(fz_g),
            gx_dps=float(gx_dps),
            gy_dps=float(gy_dps),
            gz_dps=float(gz_dps),
            acc_roll_deg=float(acc_roll_deg),
            acc_pitch_deg=float(acc_pitch_deg),
            est_roll_deg=float(est_roll_deg),
            est_pitch_deg=float(est_pitch_deg),
            adaptive_roll_deg=float(adaptive_roll_deg),
            adaptive_pitch_deg=float(adaptive_pitch_deg),
            trust=float(trust),
        )
        self._frame = frame
        return frame


__all__ = [
    "DEMO_DURATION_S",
    "ImuFrame",
    "VisualImu",
    "demo_command",
]
