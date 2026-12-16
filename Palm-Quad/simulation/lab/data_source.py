"""
抽象遥测数据源接口与有界环形缓存。

设计目的：
- 将 GUI 画布、实时曲线、指标显示与底层数据生成彻底解耦；
- 本轮由 SimulationEngine（纯软件单轴刚体仿真）实现该接口；
- 后续阶段可直接新增 SerialHardwareDataSource（接入 ESP32-S3 / MPU6050 串口流），
  复用同一套可视化画布、实时曲线与 CSV 导出能力。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
import csv
import numpy as np


@dataclass(frozen=True)
class TelemetrySample:
    """单个采样时刻的完整遥测帧（角度制 + 毫牛·米，便于显示与导出）。"""

    t_s: float
    setpoint_deg: float
    theta_deg: float
    theta_meas_deg: float
    omega_deg_s: float
    torque_cmd_mnm: float
    torque_sat_mnm: float
    torque_unsat_mnm: float
    torque_dist_mnm: float
    p_term_mnm: float
    i_term_mnm: float
    d_term_mnm: float
    saturated: bool
    controller_mode: str


class TelemetryRingBuffer:
    """
    固定容量的 NumPy 环形缓存（O(1) 内存占用，长期运行不膨胀）。
    """

    def __init__(self, capacity: int = 12_000) -> None:
        if capacity < 10:
            raise ValueError("环形缓存容量至少为 10。")
        self.capacity = int(capacity)
        self._size = 0
        self._write_idx = 0

        self._t_s = np.zeros(self.capacity, dtype=np.float64)
        self._setpoint_deg = np.zeros(self.capacity, dtype=np.float64)
        self._theta_deg = np.zeros(self.capacity, dtype=np.float64)
        self._theta_meas_deg = np.zeros(self.capacity, dtype=np.float64)
        self._omega_deg_s = np.zeros(self.capacity, dtype=np.float64)
        self._torque_sat_mnm = np.zeros(self.capacity, dtype=np.float64)
        self._torque_unsat_mnm = np.zeros(self.capacity, dtype=np.float64)
        self._torque_dist_mnm = np.zeros(self.capacity, dtype=np.float64)
        self._p_mnm = np.zeros(self.capacity, dtype=np.float64)
        self._i_mnm = np.zeros(self.capacity, dtype=np.float64)
        self._d_mnm = np.zeros(self.capacity, dtype=np.float64)
        self._saturated = np.zeros(self.capacity, dtype=bool)

    def clear(self) -> None:
        self._size = 0
        self._write_idx = 0

    def __len__(self) -> int:
        return self._size

    def append(self, sample: TelemetrySample) -> None:
        idx = self._write_idx
        self._t_s[idx] = sample.t_s
        self._setpoint_deg[idx] = sample.setpoint_deg
        self._theta_deg[idx] = sample.theta_deg
        self._theta_meas_deg[idx] = sample.theta_meas_deg
        self._omega_deg_s[idx] = sample.omega_deg_s
        self._torque_sat_mnm[idx] = sample.torque_sat_mnm
        self._torque_unsat_mnm[idx] = sample.torque_unsat_mnm
        self._torque_dist_mnm[idx] = sample.torque_dist_mnm
        self._p_mnm[idx] = sample.p_term_mnm
        self._i_mnm[idx] = sample.i_term_mnm
        self._d_mnm[idx] = sample.d_term_mnm
        self._saturated[idx] = sample.saturated

        self._write_idx = (idx + 1) % self.capacity
        if self._size < self.capacity:
            self._size += 1

    def _ordered(self, arr: np.ndarray) -> np.ndarray:
        if self._size == 0:
            return arr[:0]
        if self._size < self.capacity:
            return arr[: self._size]
        start = self._write_idx
        return np.concatenate((arr[start:], arr[:start]))

    def get_arrays(self, window_s: float | None = None) -> dict[str, np.ndarray]:
        """按时间顺序返回数组字典；可选按最近 window_s 秒切片。"""
        t = self._ordered(self._t_s)
        if len(t) == 0:
            empty_f = np.zeros(0, dtype=np.float64)
            empty_b = np.zeros(0, dtype=bool)
            return {
                "t_s": empty_f,
                "setpoint_deg": empty_f,
                "theta_deg": empty_f,
                "theta_meas_deg": empty_f,
                "omega_deg_s": empty_f,
                "torque_sat_mnm": empty_f,
                "torque_unsat_mnm": empty_f,
                "torque_dist_mnm": empty_f,
                "p_mnm": empty_f,
                "i_mnm": empty_f,
                "d_mnm": empty_f,
                "saturated": empty_b,
            }

        if window_s is not None and window_s > 0.0:
            t_min = t[-1] - window_s
            start_pos = int(np.searchsorted(t, t_min, side="left"))
        else:
            start_pos = 0

        sl = slice(start_pos, None)
        return {
            "t_s": t[sl],
            "setpoint_deg": self._ordered(self._setpoint_deg)[sl],
            "theta_deg": self._ordered(self._theta_deg)[sl],
            "theta_meas_deg": self._ordered(self._theta_meas_deg)[sl],
            "omega_deg_s": self._ordered(self._omega_deg_s)[sl],
            "torque_sat_mnm": self._ordered(self._torque_sat_mnm)[sl],
            "torque_unsat_mnm": self._ordered(self._torque_unsat_mnm)[sl],
            "torque_dist_mnm": self._ordered(self._torque_dist_mnm)[sl],
            "p_mnm": self._ordered(self._p_mnm)[sl],
            "i_mnm": self._ordered(self._i_mnm)[sl],
            "d_mnm": self._ordered(self._d_mnm)[sl],
            "saturated": self._ordered(self._saturated)[sl],
        }

    def export_csv(self, path: Path | str) -> int:
        """导出当前缓存中的全部有序历史数据至 CSV，返回导出行数。"""
        data = self.get_arrays(window_s=None)
        n = len(data["t_s"])
        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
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
            for i in range(n):
                writer.writerow([
                    f"{data['t_s'][i]:.4f}",
                    f"{data['setpoint_deg'][i]:.4f}",
                    f"{data['theta_deg'][i]:.4f}",
                    f"{data['theta_meas_deg'][i]:.4f}",
                    f"{data['omega_deg_s'][i]:.4f}",
                    f"{data['torque_sat_mnm'][i]:.4f}",
                    f"{data['torque_unsat_mnm'][i]:.4f}",
                    f"{data['torque_dist_mnm'][i]:.4f}",
                    f"{data['p_mnm'][i]:.4f}",
                    f"{data['i_mnm'][i]:.4f}",
                    f"{data['d_mnm'][i]:.4f}",
                    int(data["saturated"][i]),
                ])
        return n


class BaseDataSource(ABC):
    """实时遥测数据源抽象基类（软件仿真、实验回放与未来虚拟/硬件串口共用接口）。"""

    def source_kind(self) -> str:
        """返回数据源类型标识（如 simulation / replay / virtual_serial / hardware_serial）。"""
        return "generic"

    @abstractmethod
    def latest_sample(self) -> TelemetrySample:
        """返回最新一帧遥测数据。"""

    @abstractmethod
    def history_arrays(self, window_s: float | None = None) -> dict[str, np.ndarray]:
        """返回历史曲线数组字典。"""

    @abstractmethod
    def export_csv(self, path: Path | str) -> int:
        """导出当前数据为 CSV。"""

    @abstractmethod
    def reset(self) -> None:
        """重置数据源与缓存。"""
