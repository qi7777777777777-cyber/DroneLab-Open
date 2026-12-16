"""
实验录制、持久化（JSON）、真时间戳回放（BaseDataSource）与参数摘要模型。

设计要点：
1. ExperimentRecord 内部所有 NumPy 数组均为只读（writeable=False），回放与多组对比绝不污染原记录。
2. ExperimentRecorder 通过采样回调独立记录完整时序，可超越 12,000 点环形缓存；
   达到明确上限（默认 30,000 点）时自动封存并上报上限提示，杜绝静默截断。
3. 支持记录中途参数变更与控制周期 dt 变化事件，回放严格依据真实采样时间戳二分定位。
4. PlaybackDataSource 继承 BaseDataSource，与 SimulationEngine 完全隔离，
   同时为未来 V0.3 虚拟串口数据源与 V0.4 姿态显示保留统一数据通道与扩展字段。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
import csv
import json
import math
import uuid

import numpy as np

from data_source import BaseDataSource, TelemetrySample
from simulation_engine import CONTROLLER_LABELS, LiveMetricsSnapshot
from metrics import compute_metrics


RECORD_SCHEMA_VERSION = "palm_quad_lab_record_v1"
DEFAULT_MAX_RECORD_SAMPLES = 30_000

# 深色主题高对比度实验对比色板
COMPARE_PALETTE: tuple[str, ...] = (
    "#22D3EE",  # 青蓝
    "#F59E0B",  # 琥珀橙
    "#34D399",  # 翠绿
    "#F472B6",  # 玫粉
    "#A78BFA",  # 淡紫
    "#FB7185",  # 珊瑚红
    "#60A5FA",  # 天蓝
    "#FACC15",  # 明黄
)

REQUIRED_NUMERIC_CHANNELS: tuple[str, ...] = (
    "t_s",
    "setpoint_deg",
    "theta_deg",
    "theta_meas_deg",
    "omega_deg_s",
    "torque_cmd_mnm",
    "torque_sat_mnm",
    "torque_unsat_mnm",
    "torque_dist_mnm",
    "p_mnm",
    "i_mnm",
    "d_mnm",
)


class RecordFormatError(ValueError):
    """实验记录文件格式不合法、缺失关键字段或时序异常时抛出。"""


@dataclass(frozen=True)
class ParamChangeEvent:
    """录制期间发生的参数、模式、控制周期或外扰变更事件。"""

    rel_t_s: float
    sim_t_s: float
    kind: str  # "mode" | "controller" | "environment" | "impulse" | "manual_drag"
    summary: str
    changes: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "rel_t_s": round(float(self.rel_t_s), 6),
            "sim_t_s": round(float(self.sim_t_s), 6),
            "kind": str(self.kind),
            "summary": str(self.summary),
            "changes": dict(self.changes),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> ParamChangeEvent:
        if not isinstance(raw, dict):
            raise RecordFormatError("参数变更事件项必须为对象。")
        try:
            rel_t = float(raw["rel_t_s"])
            sim_t = float(raw["sim_t_s"])
            kind = str(raw["kind"])
            summary = str(raw["summary"])
            changes = raw.get("changes", {})
        except (KeyError, TypeError, ValueError) as exc:
            raise RecordFormatError(f"参数变更事件字段缺失或无效：{exc}") from exc
        if not (math.isfinite(rel_t) and math.isfinite(sim_t)):
            raise RecordFormatError("参数变更事件时间戳包含非有限数值。")
        if not isinstance(changes, dict):
            raise RecordFormatError("参数变更事件 changes 字段必须为对象。")
        return cls(
            rel_t_s=rel_t,
            sim_t_s=sim_t,
            kind=kind,
            summary=summary,
            changes=dict(changes),
        )


def _freeze_f64(arr: np.ndarray) -> np.ndarray:
    out = np.array(arr, dtype=np.float64, copy=True)
    out.setflags(write=False)
    return out


def _freeze_bool(arr: np.ndarray) -> np.ndarray:
    out = np.array(arr, dtype=bool, copy=True)
    out.setflags(write=False)
    return out


@dataclass(frozen=True)
class ExperimentRecord:
    """不可变实验录制数据对象（含只读时序数组、参数快照与变更事件）。"""

    record_id: str
    name: str
    created_at: str
    schema_version: str
    source_type: str
    preset_tag: str
    initial_params: dict[str, Any]
    param_events: tuple[ParamChangeEvent, ...]
    hit_sample_limit: bool
    sample_limit: int
    t_s: np.ndarray
    rel_t_s: np.ndarray
    setpoint_deg: np.ndarray
    theta_deg: np.ndarray
    theta_meas_deg: np.ndarray
    omega_deg_s: np.ndarray
    torque_cmd_mnm: np.ndarray
    torque_sat_mnm: np.ndarray
    torque_unsat_mnm: np.ndarray
    torque_dist_mnm: np.ndarray
    p_mnm: np.ndarray
    i_mnm: np.ndarray
    d_mnm: np.ndarray
    saturated: np.ndarray
    controller_modes: tuple[str, ...]
    extra_meta: dict[str, Any]

    def __post_init__(self) -> None:
        # 强制冻结数组，防止回放或对比误修改原记录
        for field_name in (
            "t_s",
            "rel_t_s",
            "setpoint_deg",
            "theta_deg",
            "theta_meas_deg",
            "omega_deg_s",
            "torque_cmd_mnm",
            "torque_sat_mnm",
            "torque_unsat_mnm",
            "torque_dist_mnm",
            "p_mnm",
            "i_mnm",
            "d_mnm",
        ):
            arr = getattr(self, field_name)
            object.__setattr__(self, field_name, _freeze_f64(arr))
        object.__setattr__(self, "saturated", _freeze_bool(self.saturated))

    @property
    def sample_count(self) -> int:
        return int(len(self.t_s))

    @property
    def duration_s(self) -> float:
        if len(self.rel_t_s) == 0:
            return 0.0
        return float(self.rel_t_s[-1])

    @property
    def torque_limit_mnm(self) -> float:
        val = self.initial_params.get("torque_limit_nm", 0.008)
        try:
            fval = float(val)
            return max(0.1, fval * 1e3) if math.isfinite(fval) else 8.0
        except (TypeError, ValueError):
            return 8.0

    def dt_summary_text(self) -> str:
        """返回采样周期摘要（自动识别固定周期与中途变周期）。"""
        if len(self.rel_t_s) >= 2:
            diffs_ms = np.diff(self.rel_t_s) * 1e3
            dt_min = float(np.min(diffs_ms))
            dt_max = float(np.max(diffs_ms))
            if dt_max - dt_min <= 0.15:
                return f"dt={dt_min:.0f}ms"
            return f"dt={dt_min:.0f}~{dt_max:.0f}ms"
        dt_init = float(self.initial_params.get("dt_ctrl_s", 0.010)) * 1e3
        return f"dt={dt_init:.0f}ms"

    def has_param_changes(self) -> bool:
        return any(ev.kind in ("mode", "controller", "environment") for ev in self.param_events)

    def param_summary_text(self) -> str:
        """供列表与多组对比图例显示的控制器及主要参数摘要。"""
        p = self.initial_params
        mode = str(p.get("controller_mode", self.controller_modes[0] if self.controller_modes else "PID"))
        mode_label = CONTROLLER_LABELS.get(mode, mode)
        parts: list[str] = [mode_label]

        kp_m = float(p.get("kp", 0.0)) * 1e3
        ki_m = float(p.get("ki", 0.0)) * 1e3
        kd_m = float(p.get("kd", 0.0)) * 1e3
        if mode == "P":
            parts.append(f"Kp={kp_m:.2f}")
        elif mode == "PD":
            parts.append(f"Kp={kp_m:.2f} Kd={kd_m:.2f}")
        elif mode == "PID":
            parts.append(f"Kp={kp_m:.2f} Ki={ki_m:.1f} Kd={kd_m:.2f}")
            if not bool(p.get("anti_windup_enabled", True)):
                parts.append("无抗饱和")

        parts.append(self.dt_summary_text())

        bias_m = float(p.get("bias_torque_nm", 0.0)) * 1e3
        if abs(bias_m) >= 0.05:
            parts.append(f"偏置{bias_m:+.1f}")
        noise = float(p.get("sensor_noise_std_deg", 0.0))
        if noise >= 0.01:
            parts.append(f"σ={noise:.2f}°")
        if self.has_param_changes():
            parts.append("中途调参")
        if self.hit_sample_limit:
            parts.append("达上限")
        return " | ".join(parts)

    def legend_label(self) -> str:
        return f"{self.name} [{self.param_summary_text()}]"

    def sample_at(self, index: int) -> TelemetrySample:
        n = len(self.t_s)
        if n == 0:
            return TelemetrySample(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, False, "NONE")
        idx = max(0, min(n - 1, int(index)))
        return TelemetrySample(
            t_s=float(self.rel_t_s[idx]),
            setpoint_deg=float(self.setpoint_deg[idx]),
            theta_deg=float(self.theta_deg[idx]),
            theta_meas_deg=float(self.theta_meas_deg[idx]),
            omega_deg_s=float(self.omega_deg_s[idx]),
            torque_cmd_mnm=float(self.torque_cmd_mnm[idx]),
            torque_sat_mnm=float(self.torque_sat_mnm[idx]),
            torque_unsat_mnm=float(self.torque_unsat_mnm[idx]),
            torque_dist_mnm=float(self.torque_dist_mnm[idx]),
            p_term_mnm=float(self.p_mnm[idx]),
            i_term_mnm=float(self.i_mnm[idx]),
            d_term_mnm=float(self.d_mnm[idx]),
            saturated=bool(self.saturated[idx]),
            controller_mode=self.controller_modes[idx],
        )

    def index_at_rel_time(self, rel_t_s: float) -> int:
        """按真实记录时间戳二分查找对应的样本索引（支持变控制周期）。"""
        n = len(self.rel_t_s)
        if n <= 1:
            return 0
        t_clamped = max(0.0, min(float(self.rel_t_s[-1]), float(rel_t_s)))
        idx = int(np.searchsorted(self.rel_t_s, t_clamped, side="right")) - 1
        return max(0, min(n - 1, idx))

    def to_arrays(
        self,
        use_relative_time: bool = True,
        end_index: int | None = None,
    ) -> dict[str, np.ndarray]:
        sl = slice(None, None if end_index is None else int(end_index) + 1)
        t_arr = self.rel_t_s if use_relative_time else self.t_s
        return {
            "t_s": t_arr[sl],
            "setpoint_deg": self.setpoint_deg[sl],
            "theta_deg": self.theta_deg[sl],
            "theta_meas_deg": self.theta_meas_deg[sl],
            "omega_deg_s": self.omega_deg_s[sl],
            "torque_cmd_mnm": self.torque_cmd_mnm[sl],
            "torque_sat_mnm": self.torque_sat_mnm[sl],
            "torque_unsat_mnm": self.torque_unsat_mnm[sl],
            "torque_dist_mnm": self.torque_dist_mnm[sl],
            "p_mnm": self.p_mnm[sl],
            "i_mnm": self.i_mnm[sl],
            "d_mnm": self.d_mnm[sl],
            "saturated": self.saturated[sl],
        }

    def compute_metrics_at(self, index: int, *, playing: bool = False) -> LiveMetricsSnapshot:
        """计算回放游标处的实时读数与累计响应指标（不修改原记录）。"""
        idx = max(0, min(len(self.t_s) - 1, int(index)))
        s = self.sample_at(idx)
        err_deg = s.theta_deg - s.setpoint_deg

        overshoot_pct: float | None = None
        overshoot_deg: float | None = None
        is_step_like = abs(float(self.setpoint_deg[0]) - float(self.theta_deg[0])) >= 1.0
        settling_time_s: float | None = None
        steady_mae: float | None = None
        sat_time_s = 0.0

        elapsed = float(self.rel_t_s[idx])
        if idx >= 4 and elapsed >= 0.05:
            sl = slice(0, idx + 1)
            m = compute_metrics(
                experiment="REPLAY",
                label=s.controller_mode,
                t_s=self.rel_t_s[sl],
                theta_deg=self.theta_deg[sl],
                omega_deg_s=self.omega_deg_s[sl],
                setpoint_deg=self.setpoint_deg[sl],
                torque_sat_nm=self.torque_sat_mnm[sl] * 1e-3,
                saturated=self.saturated[sl],
                event_time_s=0.0,
                is_step_like=is_step_like,
            )
            overshoot_pct = m.overshoot_pct
            overshoot_deg = m.overshoot_deg
            sat_time_s = m.saturation_time_s
            if elapsed >= 0.35:
                settling_time_s = m.settling_time_s
            if elapsed >= 0.60:
                steady_mae = m.steady_state_mae_deg

        status_text = "实验回放中" if playing else "回放已暂停"
        return LiveMetricsSnapshot(
            theta_deg=s.theta_deg,
            omega_deg_s=s.omega_deg_s,
            error_deg=err_deg,
            overshoot_pct=overshoot_pct,
            overshoot_deg=overshoot_deg,
            overshoot_applicable=is_step_like,
            settling_time_s=settling_time_s,
            steady_state_mae_deg=steady_mae,
            saturated=s.saturated,
            saturation_time_s=sat_time_s,
            torque_sat_mnm=s.torque_sat_mnm,
            status_code="REPLAY",
            status_text=status_text,
        )

    def export_csv(self, path: Path | str) -> int:
        """导出该条实验记录为标准 CSV，返回导出行数。"""
        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        n = self.sample_count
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
                    f"{self.t_s[i]:.4f}",
                    f"{self.setpoint_deg[i]:.4f}",
                    f"{self.theta_deg[i]:.4f}",
                    f"{self.theta_meas_deg[i]:.4f}",
                    f"{self.omega_deg_s[i]:.4f}",
                    f"{self.torque_sat_mnm[i]:.4f}",
                    f"{self.torque_unsat_mnm[i]:.4f}",
                    f"{self.torque_dist_mnm[i]:.4f}",
                    f"{self.p_mnm[i]:.4f}",
                    f"{self.i_mnm[i]:.4f}",
                    f"{self.d_mnm[i]:.4f}",
                    int(self.saturated[i]),
                ])
        return n

    def to_json_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "record_id": self.record_id,
            "name": self.name,
            "created_at": self.created_at,
            "source_type": self.source_type,
            "preset_tag": self.preset_tag,
            "initial_params": dict(self.initial_params),
            "param_events": [ev.to_dict() for ev in self.param_events],
            "hit_sample_limit": bool(self.hit_sample_limit),
            "sample_limit": int(self.sample_limit),
            "extra_meta": dict(self.extra_meta),
            "samples": {
                "t_s": self.t_s.tolist(),
                "setpoint_deg": self.setpoint_deg.tolist(),
                "theta_deg": self.theta_deg.tolist(),
                "theta_meas_deg": self.theta_meas_deg.tolist(),
                "omega_deg_s": self.omega_deg_s.tolist(),
                "torque_cmd_mnm": self.torque_cmd_mnm.tolist(),
                "torque_sat_mnm": self.torque_sat_mnm.tolist(),
                "torque_unsat_mnm": self.torque_unsat_mnm.tolist(),
                "torque_dist_mnm": self.torque_dist_mnm.tolist(),
                "p_mnm": self.p_mnm.tolist(),
                "i_mnm": self.i_mnm.tolist(),
                "d_mnm": self.d_mnm.tolist(),
                "saturated": [bool(v) for v in self.saturated.tolist()],
                "controller_mode": list(self.controller_modes),
            },
        }

    def save_json(self, path: Path | str) -> Path:
        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = self.to_json_dict()
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        out_path.write_text(text, encoding="utf-8")
        return out_path

    @classmethod
    def load_json(cls, path: Path | str) -> ExperimentRecord:
        in_path = Path(path)
        if not in_path.exists() or not in_path.is_file():
            raise RecordFormatError(f"文件不存在：{in_path}")
        try:
            raw_text = in_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise RecordFormatError(f"无法以 UTF-8 读取文件：{exc}") from exc

        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise RecordFormatError(f"JSON 语法解析失败（第 {exc.lineno} 行）：{exc.msg}") from exc

        return cls.from_json_dict(data, fallback_name=in_path.stem)

    @classmethod
    def from_json_dict(cls, data: Any, fallback_name: str = "导入实验") -> ExperimentRecord:
        if not isinstance(data, dict):
            raise RecordFormatError("记录文件根节点必须为 JSON 对象。")

        version = data.get("schema_version")
        if version != RECORD_SCHEMA_VERSION:
            raise RecordFormatError(
                f"不支持的记录格式版本：{version!r}（期望 {RECORD_SCHEMA_VERSION!r}）。"
            )

        initial_params = data.get("initial_params")
        if not isinstance(initial_params, dict):
            raise RecordFormatError("缺少合法的 initial_params 参数快照对象。")

        raw_samples = data.get("samples")
        if not isinstance(raw_samples, dict):
            raise RecordFormatError("缺少 samples 采样数据对象。")

        # 校验全部数值通道
        parsed_num: dict[str, np.ndarray] = {}
        expected_len: int | None = None
        for ch in REQUIRED_NUMERIC_CHANNELS:
            if ch not in raw_samples:
                raise RecordFormatError(f"采样数据缺少必填通道：{ch}")
            vals = raw_samples[ch]
            if not isinstance(vals, list):
                raise RecordFormatError(f"通道 {ch} 必须为数组。")
            if expected_len is None:
                expected_len = len(vals)
                if expected_len == 0:
                    raise RecordFormatError("采样数据为空（0 帧），无法加载。")
            elif len(vals) != expected_len:
                raise RecordFormatError(
                    f"通道 {ch} 长度 ({len(vals)}) 与 t_s 长度 ({expected_len}) 不一致。"
                )
            try:
                arr = np.asarray(vals, dtype=np.float64)
            except (TypeError, ValueError) as exc:
                raise RecordFormatError(f"通道 {ch} 包含非数值数据：{exc}") from exc
            if arr.ndim != 1 or not np.all(np.isfinite(arr)):
                raise RecordFormatError(f"通道 {ch} 包含 NaN/Inf 或非法维度。")
            parsed_num[ch] = arr

        assert expected_len is not None

        # 校验时间戳严格递增
        t_s = parsed_num["t_s"]
        if expected_len >= 2 and bool(np.any(np.diff(t_s) <= 0.0)):
            raise RecordFormatError("时间戳 t_s 未严格递增，存在倒退或重复时间戳。")

        # 校验饱和标志数组
        raw_sat = raw_samples.get("saturated")
        if not isinstance(raw_sat, list) or len(raw_sat) != expected_len:
            raise RecordFormatError("通道 saturated 缺失或长度不匹配。")
        sat_arr = np.asarray([bool(v) for v in raw_sat], dtype=bool)

        # 校验控制器模式数组（可选兼容：缺失时按 initial_params 回退）
        raw_modes = raw_samples.get("controller_mode")
        if raw_modes is None:
            default_mode = str(initial_params.get("controller_mode", "PID"))
            modes = tuple(default_mode for _ in range(expected_len))
        else:
            if not isinstance(raw_modes, list) or len(raw_modes) != expected_len:
                raise RecordFormatError("通道 controller_mode 长度不匹配。")
            modes = tuple(str(m) for m in raw_modes)

        # 校验参数变更事件
        raw_events = data.get("param_events", [])
        if not isinstance(raw_events, list):
            raise RecordFormatError("param_events 必须为数组。")
        events = tuple(ParamChangeEvent.from_dict(ev) for ev in raw_events)

        extra_meta = data.get("extra_meta", {})
        if not isinstance(extra_meta, dict):
            raise RecordFormatError("extra_meta 必须为对象。")

        rel_t_s = t_s - float(t_s[0])
        name = str(data.get("name") or fallback_name).strip() or fallback_name
        record_id = str(data.get("record_id") or uuid.uuid4().hex[:12])
        created_at = str(data.get("created_at") or datetime.now().isoformat(timespec="seconds"))
        source_type = str(data.get("source_type") or "simulation")
        preset_tag = str(data.get("preset_tag") or "自定义实验")
        hit_limit = bool(data.get("hit_sample_limit", False))
        sample_limit = int(data.get("sample_limit", DEFAULT_MAX_RECORD_SAMPLES))

        return cls(
            record_id=record_id,
            name=name,
            created_at=created_at,
            schema_version=RECORD_SCHEMA_VERSION,
            source_type=source_type,
            preset_tag=preset_tag,
            initial_params=dict(initial_params),
            param_events=events,
            hit_sample_limit=hit_limit,
            sample_limit=sample_limit,
            t_s=t_s,
            rel_t_s=rel_t_s,
            setpoint_deg=parsed_num["setpoint_deg"],
            theta_deg=parsed_num["theta_deg"],
            theta_meas_deg=parsed_num["theta_meas_deg"],
            omega_deg_s=parsed_num["omega_deg_s"],
            torque_cmd_mnm=parsed_num["torque_cmd_mnm"],
            torque_sat_mnm=parsed_num["torque_sat_mnm"],
            torque_unsat_mnm=parsed_num["torque_unsat_mnm"],
            torque_dist_mnm=parsed_num["torque_dist_mnm"],
            p_mnm=parsed_num["p_mnm"],
            i_mnm=parsed_num["i_mnm"],
            d_mnm=parsed_num["d_mnm"],
            saturated=sat_arr,
            controller_modes=modes,
            extra_meta=dict(extra_meta),
        )


class ExperimentRecorder:
    """
    实时实验录制器。

    独立于 12,000 点环形缓存收集真实采样帧，支持设定显式上限（默认 30,000 点）。
    到达上限时立刻返回 limit_reached=True 并拒绝继续静默覆盖/截断，交由上层自动封存并提示用户。
    """

    def __init__(self, max_samples: int = DEFAULT_MAX_RECORD_SAMPLES) -> None:
        if max_samples < 2:
            raise ValueError("录制上限 max_samples 至少为 2。")
        self.max_samples: int = int(max_samples)
        self._active: bool = False
        self._hit_limit: bool = False
        self._name: str = ""
        self._preset_tag: str = "自定义实验"
        self._source_type: str = "simulation"
        self._initial_params: dict[str, Any] = {}
        self._extra_meta: dict[str, Any] = {}
        self._events: list[ParamChangeEvent] = []
        self._t_start_s: float | None = None

        self._t_s: list[float] = []
        self._setpoint_deg: list[float] = []
        self._theta_deg: list[float] = []
        self._theta_meas_deg: list[float] = []
        self._omega_deg_s: list[float] = []
        self._torque_cmd_mnm: list[float] = []
        self._torque_sat_mnm: list[float] = []
        self._torque_unsat_mnm: list[float] = []
        self._torque_dist_mnm: list[float] = []
        self._p_mnm: list[float] = []
        self._i_mnm: list[float] = []
        self._d_mnm: list[float] = []
        self._saturated: list[bool] = []
        self._modes: list[str] = []

    @property
    def active(self) -> bool:
        return self._active

    @property
    def hit_limit(self) -> bool:
        return self._hit_limit

    @property
    def sample_count(self) -> int:
        return len(self._t_s)

    @property
    def duration_s(self) -> float:
        if len(self._t_s) < 2:
            return 0.0
        return self._t_s[-1] - self._t_s[0]

    def exceeds_ring_buffer(self, ring_capacity: int = 12_000) -> bool:
        return len(self._t_s) > ring_capacity

    def start(
        self,
        *,
        name: str,
        preset_tag: str,
        initial_params: dict[str, Any],
        source_type: str = "simulation",
        extra_meta: dict[str, Any] | None = None,
    ) -> None:
        self.cancel()
        self._active = True
        self._hit_limit = False
        self._name = str(name).strip() or "未命名实验"
        self._preset_tag = str(preset_tag)
        self._source_type = str(source_type)
        self._initial_params = dict(initial_params)
        self._extra_meta = dict(extra_meta) if extra_meta else {}

    def on_sample(self, sample: TelemetrySample) -> bool:
        """
        写入一帧真实遥测采样。
        返回 True 表示仍在上限内可继续录制；返回 False 表示已触发显式上限（需要封存并提示）。
        """
        if not self._active:
            return True
        if len(self._t_s) >= self.max_samples:
            self._hit_limit = True
            return False
        if self._t_s and sample.t_s <= self._t_s[-1]:
            # 防御性保护：绝不混入非递增时间戳（例如未妥善处理的外部重置）
            raise ValueError(
                f"录制检测到非递增时间戳：{sample.t_s:.6f} <= {self._t_s[-1]:.6f}"
            )

        if self._t_start_s is None:
            self._t_start_s = float(sample.t_s)

        self._t_s.append(float(sample.t_s))
        self._setpoint_deg.append(float(sample.setpoint_deg))
        self._theta_deg.append(float(sample.theta_deg))
        self._theta_meas_deg.append(float(sample.theta_meas_deg))
        self._omega_deg_s.append(float(sample.omega_deg_s))
        self._torque_cmd_mnm.append(float(sample.torque_cmd_mnm))
        self._torque_sat_mnm.append(float(sample.torque_sat_mnm))
        self._torque_unsat_mnm.append(float(sample.torque_unsat_mnm))
        self._torque_dist_mnm.append(float(sample.torque_dist_mnm))
        self._p_mnm.append(float(sample.p_term_mnm))
        self._i_mnm.append(float(sample.i_term_mnm))
        self._d_mnm.append(float(sample.d_term_mnm))
        self._saturated.append(bool(sample.saturated))
        self._modes.append(str(sample.controller_mode))

        if len(self._t_s) >= self.max_samples:
            self._hit_limit = True
            return False
        return True

    def record_param_event(
        self,
        *,
        sim_t_s: float,
        kind: str,
        summary: str,
        changes: dict[str, Any],
    ) -> None:
        if not self._active:
            return
        base_t = self._t_start_s if self._t_start_s is not None else float(sim_t_s)
        rel_t = max(0.0, float(sim_t_s) - base_t)
        self._events.append(
            ParamChangeEvent(
                rel_t_s=rel_t,
                sim_t_s=float(sim_t_s),
                kind=kind,
                summary=summary,
                changes=dict(changes),
            )
        )

    def stop(self) -> ExperimentRecord | None:
        """结束录制并封存不可变 ExperimentRecord；若 0 帧则返回 None。"""
        if not self._active:
            return None
        self._active = False
        if not self._t_s:
            self._clear_buffers()
            return None

        t_arr = np.asarray(self._t_s, dtype=np.float64)
        rel_arr = t_arr - float(t_arr[0])
        rec = ExperimentRecord(
            record_id=uuid.uuid4().hex[:12],
            name=self._name,
            created_at=datetime.now().isoformat(timespec="seconds"),
            schema_version=RECORD_SCHEMA_VERSION,
            source_type=self._source_type,
            preset_tag=self._preset_tag,
            initial_params=dict(self._initial_params),
            param_events=tuple(self._events),
            hit_sample_limit=self._hit_limit,
            sample_limit=self.max_samples,
            t_s=t_arr,
            rel_t_s=rel_arr,
            setpoint_deg=np.asarray(self._setpoint_deg, dtype=np.float64),
            theta_deg=np.asarray(self._theta_deg, dtype=np.float64),
            theta_meas_deg=np.asarray(self._theta_meas_deg, dtype=np.float64),
            omega_deg_s=np.asarray(self._omega_deg_s, dtype=np.float64),
            torque_cmd_mnm=np.asarray(self._torque_cmd_mnm, dtype=np.float64),
            torque_sat_mnm=np.asarray(self._torque_sat_mnm, dtype=np.float64),
            torque_unsat_mnm=np.asarray(self._torque_unsat_mnm, dtype=np.float64),
            torque_dist_mnm=np.asarray(self._torque_dist_mnm, dtype=np.float64),
            p_mnm=np.asarray(self._p_mnm, dtype=np.float64),
            i_mnm=np.asarray(self._i_mnm, dtype=np.float64),
            d_mnm=np.asarray(self._d_mnm, dtype=np.float64),
            saturated=np.asarray(self._saturated, dtype=bool),
            controller_modes=tuple(self._modes),
            extra_meta=dict(self._extra_meta),
        )
        self._clear_buffers()
        return rec

    def cancel(self) -> None:
        self._active = False
        self._hit_limit = False
        self._clear_buffers()

    def _clear_buffers(self) -> None:
        self._t_start_s = None
        self._events.clear()
        self._t_s.clear()
        self._setpoint_deg.clear()
        self._theta_deg.clear()
        self._theta_meas_deg.clear()
        self._omega_deg_s.clear()
        self._torque_cmd_mnm.clear()
        self._torque_sat_mnm.clear()
        self._torque_unsat_mnm.clear()
        self._torque_dist_mnm.clear()
        self._p_mnm.clear()
        self._i_mnm.clear()
        self._d_mnm.clear()
        self._saturated.clear()
        self._modes.clear()


class PlaybackDataSource(BaseDataSource):
    """
    基于真实记录时间戳的独立回放数据源（实现 BaseDataSource）。

    与 SimulationEngine 物理隔离，只读访问 ExperimentRecord。
    """

    def __init__(self, record: ExperimentRecord) -> None:
        if record.sample_count == 0:
            raise ValueError("无法回放空实验记录。")
        self.record = record
        self._cursor_t_s: float = 0.0
        self._cursor_idx: int = 0
        self._playing: bool = False
        self._speed: float = 1.0

    def source_kind(self) -> str:
        return "replay"

    @property
    def cursor_t_s(self) -> float:
        return self._cursor_t_s

    @property
    def cursor_index(self) -> int:
        return self._cursor_idx

    @property
    def duration_s(self) -> float:
        return self.record.duration_s

    @property
    def playing(self) -> bool:
        return self._playing

    @property
    def speed(self) -> float:
        return self._speed

    @property
    def at_end(self) -> bool:
        return self._cursor_t_s >= self.duration_s - 1e-12

    def play(self) -> None:
        if self.at_end and self.duration_s > 0.0:
            self.seek_time(0.0)
        self._playing = True

    def pause(self) -> None:
        self._playing = False

    def toggle_play(self) -> None:
        if self._playing:
            self.pause()
        else:
            self.play()

    def set_speed(self, speed: float) -> None:
        if speed <= 0.0:
            raise ValueError("回放速度必须大于 0。")
        self._speed = float(speed)

    def seek_time(self, rel_t_s: float) -> None:
        self._cursor_t_s = max(0.0, min(self.duration_s, float(rel_t_s)))
        self._cursor_idx = self.record.index_at_rel_time(self._cursor_t_s)

    def seek_index(self, index: int) -> None:
        idx = max(0, min(self.record.sample_count - 1, int(index)))
        self._cursor_idx = idx
        self._cursor_t_s = float(self.record.rel_t_s[idx])

    def step_frame(self, delta: int = 1) -> None:
        self._playing = False
        self.seek_index(self._cursor_idx + int(delta))

    def advance_real_time(self, real_dt_s: float) -> bool:
        """按墙钟时间与回放倍率推进真实时间戳游标，到达末尾自动暂停。"""
        if not self._playing:
            return False
        clamped_dt = min(max(0.0, float(real_dt_s)), 0.05)
        if clamped_dt <= 0.0:
            return False
        new_t = self._cursor_t_s + clamped_dt * self._speed
        if new_t >= self.duration_s:
            self._cursor_t_s = self.duration_s
            self._cursor_idx = self.record.sample_count - 1
            self._playing = False
            return True
        self._cursor_t_s = new_t
        self._cursor_idx = self.record.index_at_rel_time(new_t)
        return True

    def compute_metrics(self) -> LiveMetricsSnapshot:
        return self.record.compute_metrics_at(self._cursor_idx, playing=self._playing)

    # --- BaseDataSource 接口 ---

    def latest_sample(self) -> TelemetrySample:
        return self.record.sample_at(self._cursor_idx)

    def history_arrays(self, window_s: float | None = None) -> dict[str, np.ndarray]:
        del window_s
        return self.record.to_arrays(use_relative_time=True)

    def export_csv(self, path: Path | str) -> int:
        return self.record.export_csv(path)

    def reset(self) -> None:
        self._playing = False
        self.seek_time(0.0)
