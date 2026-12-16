"""
离散单轴姿态控制器：无控制器、P、PD、PID。

特性：
- 离散控制周期 dt（默认 10 ms，可配置）
- 输出限幅 [-torque_limit_nm, +torque_limit_nm]
- 微分项一阶低通滤波（默认截止频率 15 Hz，可关闭以观察噪声放大）
- 测量值微分（Derivative-on-Measurement），避免阶跃目标引发微分冲击
- 条件积分抗饱和（Clamping Anti-Windup），可关闭以对比积分饱和效应
- 明确的内部状态初始化与重置接口
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np


@dataclass(frozen=True)
class ControllerOutput:
    """单个控制周期的输出与内部项快照。"""

    torque_cmd_nm: float
    torque_unsat_nm: float
    p_term_nm: float
    i_term_nm: float
    d_term_nm: float
    saturated: bool


class BaseController:
    """控制器基类。"""

    name: str = "Base"

    def reset(self, initial_measurement_rad: float | None = None) -> None:
        """重置控制器内部状态。"""
        del initial_measurement_rad

    def update(
        self,
        setpoint_rad: float,
        measurement_rad: float,
        dt_s: float,
    ) -> ControllerOutput:
        raise NotImplementedError


class NoController(BaseController):
    """无控制器（开环，输出恒为 0）。"""

    name = "无控制器"

    def update(
        self,
        setpoint_rad: float,
        measurement_rad: float,
        dt_s: float,
    ) -> ControllerOutput:
        del setpoint_rad, measurement_rad, dt_s
        return ControllerOutput(0.0, 0.0, 0.0, 0.0, 0.0, False)


class PIDController(BaseController):
    """通用离散 PID 控制器（P / PD 为其特例）。"""

    def __init__(
        self,
        kp: float,
        ki: float,
        kd: float,
        torque_limit_nm: float,
        d_filter_cutoff_hz: float | None = 15.0,
        derivative_on_measurement: bool = True,
        anti_windup: str = "clamping",
        name: str = "PID",
        integral_limit_nm: float | None = None,
    ) -> None:
        if torque_limit_nm <= 0.0:
            raise ValueError("torque_limit_nm 必须大于 0。")
        if integral_limit_nm is not None and integral_limit_nm < 0.0:
            raise ValueError("integral_limit_nm 不能为负。")
        if anti_windup not in ("clamping", "none"):
            raise ValueError(f"不支持的 anti_windup 模式：{anti_windup}")

        self.kp = float(kp)
        self.ki = float(ki)
        self.kd = float(kd)
        self.torque_limit_nm = float(torque_limit_nm)
        self.integral_limit_nm = None if integral_limit_nm is None else float(integral_limit_nm)
        self.d_filter_cutoff_hz = d_filter_cutoff_hz
        self.derivative_on_measurement = bool(derivative_on_measurement)
        self.anti_windup = anti_windup
        self.name = name

        self._initialized: bool = False
        self._prev_measurement: float = 0.0
        self._prev_error: float = 0.0
        self._d_filtered: float = 0.0
        self._integral_nm: float = 0.0

    def reset(self, initial_measurement_rad: float | None = None) -> None:
        """初始化/清零积分项与微分滤波器状态。"""
        self._integral_nm = 0.0
        self._d_filtered = 0.0
        self._prev_error = 0.0
        if initial_measurement_rad is not None:
            self._prev_measurement = float(initial_measurement_rad)
            self._initialized = True
        else:
            self._prev_measurement = 0.0
            self._initialized = False

    def update(
        self,
        setpoint_rad: float,
        measurement_rad: float,
        dt_s: float,
    ) -> ControllerOutput:
        if dt_s <= 0.0:
            raise ValueError("控制周期 dt_s 必须大于 0。")

        error = float(setpoint_rad - measurement_rad)
        p_term = self.kp * error

        # 1. 微分项计算（首拍避免未初始化跳变）
        if not self._initialized:
            raw_deriv = 0.0
            self._prev_measurement = float(measurement_rad)
            self._prev_error = error
            self._initialized = True
        else:
            if self.derivative_on_measurement:
                raw_deriv = -(float(measurement_rad) - self._prev_measurement) / dt_s
            else:
                raw_deriv = (error - self._prev_error) / dt_s

        if self.d_filter_cutoff_hz is not None and self.d_filter_cutoff_hz > 0.0:
            tau_f = 1.0 / (2.0 * math.pi * self.d_filter_cutoff_hz)
            alpha = dt_s / (tau_f + dt_s)
            self._d_filtered = (1.0 - alpha) * self._d_filtered + alpha * raw_deriv
        else:
            self._d_filtered = raw_deriv

        d_term = self.kd * self._d_filtered

        # 2. 积分项与抗积分饱和
        i_candidate = self._integral_nm + self.ki * error * dt_s
        u_unsat = p_term + i_candidate + d_term
        limit = self.torque_limit_nm
        saturated = abs(u_unsat) >= limit - 1e-12

        if self.ki != 0.0:
            if self.anti_windup == "clamping":
                i_lim = limit if self.integral_limit_nm is None else float(self.integral_limit_nm)
                pushing_high = (u_unsat > limit) and (error > 0.0)
                pushing_low = (u_unsat < -limit) and (error < 0.0)
                if not (pushing_high or pushing_low):
                    self._integral_nm = float(np.clip(i_candidate, -i_lim, i_lim))
            else:
                # 关闭抗饱和：允许积分自由累积（若显式设置积分限幅则作为上限保护）
                if self.integral_limit_nm is not None:
                    self._integral_nm = float(
                        np.clip(i_candidate, -self.integral_limit_nm, self.integral_limit_nm)
                    )
                else:
                    self._integral_nm = i_candidate
        else:
            self._integral_nm = 0.0

        u_cmd = float(np.clip(p_term + self._integral_nm + d_term, -limit, limit))

        self._prev_measurement = float(measurement_rad)
        self._prev_error = error

        return ControllerOutput(
            torque_cmd_nm=u_cmd,
            torque_unsat_nm=float(u_unsat),
            p_term_nm=float(p_term),
            i_term_nm=float(self._integral_nm),
            d_term_nm=float(d_term),
            saturated=bool(saturated),
        )


class PController(PIDController):
    """纯比例（P）控制器。"""

    def __init__(self, kp: float, torque_limit_nm: float, name: str = "P") -> None:
        super().__init__(
            kp=kp,
            ki=0.0,
            kd=0.0,
            torque_limit_nm=torque_limit_nm,
            d_filter_cutoff_hz=None,
            derivative_on_measurement=True,
            anti_windup="clamping",
            name=name,
        )


class PDController(PIDController):
    """比例-微分（PD）控制器。"""

    def __init__(
        self,
        kp: float,
        kd: float,
        torque_limit_nm: float,
        d_filter_cutoff_hz: float | None = 15.0,
        derivative_on_measurement: bool = True,
        name: str = "PD",
    ) -> None:
        super().__init__(
            kp=kp,
            ki=0.0,
            kd=kd,
            torque_limit_nm=torque_limit_nm,
            d_filter_cutoff_hz=d_filter_cutoff_hz,
            derivative_on_measurement=derivative_on_measurement,
            anti_windup="clamping",
            name=name,
        )
