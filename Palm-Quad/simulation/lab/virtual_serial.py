"""
Palm Quad Lab — V0.3 虚拟串口（pyserial loop://）与双轴姿态数据流模块。

设计目标：
1. 纯软件本地串口回环（强制仅使用 pyserial ``loop://``，不安装虚拟 COM 驱动、不访问真实 COM 口）；
2. 复用 ``attitude_bench/tools/attitude_csv.py`` 的表头与样本解析/校验逻辑，默认播放
   ``attitude_bench/artifacts/SYNTHETIC_attitude.csv``（1,300 条模拟双轴姿态样本）；
3. 完整处理启动日志、CSV 表头、分包/粘包、坏行、重复时间戳、回退时间戳、末尾截断帧，
   并清晰区分新会话（连接重播或流中再次出现表头时开启新会话，避免污染显示与导出）；
4. 提供清晰的双轴姿态样本数据契约 ``AttitudeSample``（严格仅含 roll/pitch，不伪造 yaw）
   及订阅接口 ``subscribe`` / ``unsubscribe``，供 V0.4 3D 视图直接订阅。
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence
import csv
import math
import sys
import threading
import time

import numpy as np
import serial

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_ATTITUDE_TOOLS_DIR = str(REPO_ROOT / "attitude_bench" / "tools")
if _ATTITUDE_TOOLS_DIR not in sys.path:
    sys.path.insert(0, _ATTITUDE_TOOLS_DIR)

import attitude_csv  # noqa: E402  # 复用 attitude_bench/tools/attitude_csv.py

CSV_HEADER: tuple[str, str, str] = attitude_csv.HEADER
CSV_HEADER_LINE: str = ",".join(CSV_HEADER)
DEFAULT_SYNTHETIC_CSV: Path = REPO_ROOT / "attitude_bench" / "artifacts" / "SYNTHETIC_attitude.csv"
VIRTUAL_SERIAL_URL: str = "loop://"
DEFAULT_MAX_SESSION_SAMPLES: int = 200_000

_BOOT_LOG_PREFIXES = (
    "I (",
    "W (",
    "E (",
    "D (",
    "V (",
    "ets ",
    "rst:",
    "boot:",
    "---",
    "===",
    "#",
    "[BOOT]",
    "[INFO]",
    "[WARN]",
    "[LOG]",
)


@dataclass(frozen=True)
class AttitudeSample:
    """
    双轴姿态遥测帧（V0.3 / V0.4 标准数据契约）。

    约定与 ``attitude_bench`` 保持一致：
    - ``t_us``：原始微秒时间戳（单调递增，导出 CSV 时原样保留）
    - ``rel_t_s``：相对本会话首帧的时间（秒）
    - ``roll_deg``：横滚角（度，右倾为正）
    - ``pitch_deg``：俯仰角（度，抬头为正）
    - 严格不包含无传感器来源的航向角（yaw）。
    """

    t_us: int
    rel_t_s: float
    roll_deg: float
    pitch_deg: float
    session_id: int
    source_label: str
    is_simulated: bool = True


@dataclass(frozen=True)
class AttitudeStreamStats:
    """当前虚拟串口会话的统计与异常计数快照。"""

    state: str
    session_id: int
    source_label: str
    is_simulated: bool
    valid_frames: int
    total_source_frames: int
    bytes_sent: int
    bytes_received: int
    header_count: int
    session_resets: int
    log_lines: int
    malformed_lines: int
    duplicate_timestamps: int
    rollback_timestamps: int
    truncated_frames: int
    hit_sample_limit: bool
    sample_limit: int
    last_error: str = ""

    @property
    def anomaly_count(self) -> int:
        return (
            self.malformed_lines
            + self.duplicate_timestamps
            + self.rollback_timestamps
            + self.truncated_frames
        )


@dataclass(frozen=True)
class StreamEvent:
    """流解析器产生的事件（样本、会话切换或日志/异常消息）。"""

    kind: str  # "sample" | "session_reset" | "log" | "anomaly"
    sample: AttitudeSample | None = None
    session_id: int = 0
    message: str = ""


class AttitudeStreamParser:
    """
    面向串口字节流的双轴姿态帧解析器。

    负责：
    - 字节级分包缓存与粘包拆行（支持 ``\\r\\n`` 与 ``\\n``）
    - 识别启动日志与 ``t_us,roll_deg,pitch_deg`` 表头
    - 流中再次出现表头时判定为新会话并重置单调时间基线
    - 复用 ``attitude_csv.parse_sample`` 过滤坏行、非 ASCII、NaN/Inf、负时间戳
    - 丢弃重复时间戳与回退时间戳，防止污染显示与导出
    - 在流结束时检测并统计未闭合的末尾截断帧
    """

    def __init__(
        self,
        *,
        session_id: int = 1,
        source_label: str = "虚拟串口 loop://",
        is_simulated: bool = True,
    ) -> None:
        self.session_id = int(session_id)
        self.source_label = source_label
        self.is_simulated = bool(is_simulated)

        self._pending: bytes = b""
        self._first_t_us: int | None = None
        self._last_t_us: int | None = None
        self._session_valid_count: int = 0

        self.header_count: int = 0
        self.session_resets: int = 0
        self.log_lines: int = 0
        self.malformed_lines: int = 0
        self.duplicate_timestamps: int = 0
        self.rollback_timestamps: int = 0
        self.truncated_frames: int = 0

    def _is_boot_log(self, text: str) -> bool:
        if text.startswith(_BOOT_LOG_PREFIXES):
            return True
        if "," not in text and " " in text and any(ch.isalpha() for ch in text):
            return True
        return False

    def feed_bytes(self, chunk: bytes) -> list[StreamEvent]:
        if not chunk:
            return []
        events: list[StreamEvent] = []
        raw_lines = (self._pending + chunk).split(b"\n")
        self._pending = raw_lines.pop()

        for raw_line in raw_lines:
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                text = stripped.decode("ascii")
            except UnicodeDecodeError:
                self.malformed_lines += 1
                events.append(
                    StreamEvent(
                        kind="anomaly",
                        session_id=self.session_id,
                        message=f"坏行（非 ASCII 字节，{len(stripped)} B）",
                    )
                )
                continue

            if text == CSV_HEADER_LINE:
                self.header_count += 1
                if self._session_valid_count > 0:
                    self.session_id += 1
                    self.session_resets += 1
                    self._first_t_us = None
                    self._last_t_us = None
                    self._session_valid_count = 0
                    events.append(
                        StreamEvent(
                            kind="session_reset",
                            session_id=self.session_id,
                            message=f"检测到新 CSV 表头，已切换为会话 #{self.session_id}",
                        )
                    )
                else:
                    events.append(
                        StreamEvent(
                            kind="log",
                            session_id=self.session_id,
                            message=f"识别表头：{CSV_HEADER_LINE}",
                        )
                    )
                continue

            if self._is_boot_log(text):
                self.log_lines += 1
                events.append(
                    StreamEvent(
                        kind="log",
                        session_id=self.session_id,
                        message=f"启动/设备日志：{text[:72]}",
                    )
                )
                continue

            fields = [item.strip() for item in text.split(",")]
            if len(fields) != len(CSV_HEADER):
                self.malformed_lines += 1
                events.append(
                    StreamEvent(
                        kind="anomaly",
                        session_id=self.session_id,
                        message=f"坏行（列数={len(fields)}≠3）：{text[:64]}",
                    )
                )
                continue

            try:
                t_us, roll_deg, pitch_deg = attitude_csv.parse_sample(fields)
            except ValueError:
                self.malformed_lines += 1
                events.append(
                    StreamEvent(
                        kind="anomaly",
                        session_id=self.session_id,
                        message=f"坏行（数值无效）：{text[:64]}",
                    )
                )
                continue

            if self._last_t_us is not None:
                if t_us == self._last_t_us:
                    self.duplicate_timestamps += 1
                    events.append(
                        StreamEvent(
                            kind="anomaly",
                            session_id=self.session_id,
                            message=f"重复时间戳已丢弃：t_us={t_us}",
                        )
                    )
                    continue
                if t_us < self._last_t_us:
                    self.rollback_timestamps += 1
                    events.append(
                        StreamEvent(
                            kind="anomaly",
                            session_id=self.session_id,
                            message=f"回退时间戳已丢弃：{t_us} < {self._last_t_us}",
                        )
                    )
                    continue

            if self._first_t_us is None:
                self._first_t_us = t_us
            self._last_t_us = t_us
            self._session_valid_count += 1
            rel_t_s = (t_us - self._first_t_us) / 1_000_000.0
            sample = AttitudeSample(
                t_us=t_us,
                rel_t_s=rel_t_s,
                roll_deg=roll_deg,
                pitch_deg=pitch_deg,
                session_id=self.session_id,
                source_label=self.source_label,
                is_simulated=self.is_simulated,
            )
            events.append(StreamEvent(kind="sample", sample=sample, session_id=self.session_id))

        return events

    def flush_eof(self) -> list[StreamEvent]:
        """流结束时清理残留未换行字节，若非空则计为截断帧。"""
        events: list[StreamEvent] = []
        if self._pending.strip():
            self.truncated_frames += 1
            preview = self._pending[:48].decode("ascii", errors="replace").strip()
            events.append(
                StreamEvent(
                    kind="anomaly",
                    session_id=self.session_id,
                    message=f"末尾截断帧已丢弃（{len(self._pending)} B）：{preview}",
                )
            )
        self._pending = b""
        return events


def format_sample_csv_line(t_us: int, roll_deg: float, pitch_deg: float) -> bytes:
    """将单帧双轴姿态编码为兼容 attitude_bench 的 ASCII CSV 字节行。"""
    return f"{t_us},{roll_deg!r},{pitch_deg!r}\r\n".encode("ascii")


def build_default_boot_banner(csv_name: str, total_rows: int) -> list[bytes]:
    """构造模拟 ESP32-S3 attitude_bench 启动日志与 CSV 表头字节序列。"""
    return [
        b"I (120) attitude_bench: [SIMULATED] Virtual serial loopback (loop://) ready\r\n",
        f"I (240) attitude_bench: [SIMULATED] Source={csv_name}, samples={total_rows}, axes=roll/pitch\r\n".encode(
            "ascii", errors="replace"
        ),
        f"{CSV_HEADER_LINE}\r\n".encode("ascii"),
    ]


class VirtualSerialAttitudeSource:
    """
    基于 ``pyserial`` ``loop://`` 的虚拟串口姿态数据源。

    特点：
    - 强制仅使用 ``loop://`` 串口回环，真实执行串口 ``write()`` / ``read()`` 字节收发；
    - 后台线程按 CSV 原始微秒时序（可倍率调节）发送并读取解析，绝不阻塞 Qt 主线程；
    - 完整保留当前会话有效样本以支持无静默截断 CSV 导出（可被 ``attitude_csv.load_samples`` 读回）；
    - 提供 ``subscribe(callback)`` / ``unsubscribe(callback)`` / ``latest_attitude()`` 双轴订阅接口。
    """

    def __init__(
        self,
        csv_path: Path | str | None = None,
        *,
        max_samples: int = DEFAULT_MAX_SESSION_SAMPLES,
    ) -> None:
        if max_samples < 10:
            raise ValueError("最大会话样本上限至少为 10。")
        self._max_samples = int(max_samples)
        self._lock = threading.RLock()

        self._csv_path: Path = Path(csv_path) if csv_path is not None else DEFAULT_SYNTHETIC_CSV
        self._source_samples: list[tuple[int, float, float]] = []
        self._is_simulated: bool = True
        self._source_label: str = ""

        self._state: str = "DISCONNECTED"
        self._last_error: str = ""
        self._session_seq: int = 0
        self._active_session_id: int = 0

        self._samples: list[AttitudeSample] = []
        self._pending_ui_samples: deque[AttitudeSample] = deque()
        self._event_log: deque[tuple[str, str]] = deque(maxlen=200)
        self._hit_sample_limit: bool = False

        self._bytes_sent: int = 0
        self._bytes_received: int = 0
        self._parser: AttitudeStreamParser = AttitudeStreamParser(session_id=0)

        self._subscribers: list[Callable[[AttitudeSample], None]] = []
        self._speed: float = 1.0

        self._port: serial.SerialBase | None = None
        self._worker: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()

        # 若默认合成 CSV 存在，启动即预加载，做到开箱即连
        if self._csv_path.exists():
            self.load_csv(self._csv_path, is_simulated=True)

    # --- 公共属性与状态查询 ---

    @property
    def csv_path(self) -> Path:
        with self._lock:
            return self._csv_path

    @property
    def source_sample_count(self) -> int:
        with self._lock:
            return len(self._source_samples)

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    @property
    def speed(self) -> float:
        with self._lock:
            return self._speed

    @property
    def is_port_open(self) -> bool:
        with self._lock:
            return self._port is not None and bool(self._port.is_open)

    @property
    def is_worker_alive(self) -> bool:
        worker = self._worker
        return worker is not None and worker.is_alive()

    def set_speed(self, speed: float) -> None:
        val = float(speed)
        if not math.isfinite(val) or val <= 0.0:
            raise ValueError("回放速度倍率必须为正数。")
        with self._lock:
            self._speed = val

    # --- CSV 输入源加载（复用 attitude_csv.load_samples） ---

    def load_csv(self, path: Path | str, *, is_simulated: bool | None = None) -> int:
        target = Path(path)
        if not target.exists():
            raise FileNotFoundError(f"未找到姿态 CSV 文件：{target}")
        # 先完整校验新 CSV；若失败直接抛错，不中断、不清空现有数据源与已接收数据
        samples = attitude_csv.load_samples(target)
        sim_flag = True if is_simulated is None else bool(is_simulated)
        is_default = target.resolve() == DEFAULT_SYNTHETIC_CSV.resolve() if DEFAULT_SYNTHETIC_CSV.exists() else False
        tag = "模拟数据" if (sim_flag or is_default) else "本地 CSV 测试源"
        label = f"虚拟串口 loop:// · {tag} ({target.name})"

        if self._state in ("STREAMING", "PAUSED") or self.is_port_open or self.is_worker_alive:
            self.disconnect(reason="切换 CSV 数据源")

        with self._lock:
            had_old_samples = len(self._samples) > 0
            self._csv_path = target
            self._source_samples = samples
            self._is_simulated = True  # V0.3 全程为纯软件虚拟串口模拟
            self._source_label = label
            # 切换新源成功后隔离清空上一批接收缓存，避免新源名配旧样本/旧曲线/旧导出产生歧义
            self._samples = []
            self._pending_ui_samples.clear()
            self._hit_sample_limit = False
            self._bytes_sent = 0
            self._bytes_received = 0
            self._last_error = ""
            self._state = "DISCONNECTED"
            self._parser = AttitudeStreamParser(
                session_id=self._active_session_id,
                source_label=label,
                is_simulated=True,
            )
            if had_old_samples:
                self._event_log.append(
                    (
                        "info",
                        f"已切换数据源为 {target.name}（{len(samples):,} 帧），已清空上一批接收缓存，等待连接开始",
                    )
                )
        return len(samples)

    # --- 双轴姿态订阅接口（供 V0.4 3D 视图等订阅） ---

    def subscribe(self, callback: Callable[[AttitudeSample], None]) -> Callable[[], None]:
        """订阅双轴姿态样本，返回取消订阅函数。"""
        with self._lock:
            if callback not in self._subscribers:
                self._subscribers.append(callback)
        return lambda: self.unsubscribe(callback)

    def unsubscribe(self, callback: Callable[[AttitudeSample], None]) -> None:
        with self._lock:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

    def latest_attitude(self) -> AttitudeSample | None:
        with self._lock:
            return self._samples[-1] if self._samples else None

    # --- 会话生命周期控制 ---

    def connect_and_start(
        self,
        *,
        speed: float | None = None,
        emit_boot_log: bool = True,
        raw_byte_chunks: Sequence[bytes] | None = None,
        chunk_delay_s: float = 0.0,
        chunk_size_limit: int = 512,
    ) -> int:
        """
        打开 ``loop://`` 虚拟串口并开始在后台线程发送与接收解析。

        返回新开启的会话编号 ``session_id``。
        """
        self.disconnect()

        with self._lock:
            if speed is not None:
                self.set_speed(speed)
            if raw_byte_chunks is None and not self._source_samples:
                if self._csv_path.exists():
                    self.load_csv(self._csv_path, is_simulated=True)
                else:
                    raise FileNotFoundError(f"未找到默认 CSV 数据源：{self._csv_path}")

            self._session_seq += 1
            sid = self._session_seq
            self._active_session_id = sid
            self._samples = []
            self._pending_ui_samples.clear()
            self._event_log.clear()
            self._hit_sample_limit = False
            self._bytes_sent = 0
            self._bytes_received = 0
            self._last_error = ""

            label = self._source_label or f"虚拟串口 loop:// · 模拟数据 ({self._csv_path.name})"
            if raw_byte_chunks is not None:
                label = "虚拟串口 loop:// · 自定义字节流测试"
            self._parser = AttitudeStreamParser(
                session_id=sid,
                source_label=label,
                is_simulated=True,
            )
            self._stop_event.clear()
            self._pause_event.clear()

            # 强制仅使用 pyserial loop://，绝不触碰真实 COM 口
            port = serial.serial_for_url(VIRTUAL_SERIAL_URL, baudrate=115200, timeout=0.02)
            self._port = port
            self._state = "STREAMING"
            self._event_log.append(("info", f"已连接 {VIRTUAL_SERIAL_URL}，开启会话 #{sid}"))

            source_copy = list(self._source_samples)
            csv_name = self._csv_path.name

        worker = threading.Thread(
            target=self._run_loop_worker,
            name=f"PalmQuadVirtualSerial-{sid}",
            args=(port, source_copy, csv_name, emit_boot_log, raw_byte_chunks, chunk_delay_s, chunk_size_limit),
            daemon=True,
        )
        self._worker = worker
        worker.start()
        return sid

    def pause(self) -> None:
        with self._lock:
            if self._state == "STREAMING":
                self._pause_event.set()
                self._state = "PAUSED"
                self._event_log.append(("info", "已暂停虚拟串口发送"))

    def resume(self) -> None:
        with self._lock:
            if self._state == "PAUSED":
                self._pause_event.clear()
                self._state = "STREAMING"
                self._event_log.append(("info", "已继续虚拟串口发送"))

    def toggle_pause(self) -> None:
        with self._lock:
            if self._state == "STREAMING":
                self.pause()
            elif self._state == "PAUSED":
                self.resume()

    def disconnect(self, reason: str = "") -> None:
        """停止后台线程并释放 ``loop://`` 串口资源，不丢失已接收的有效样本。"""
        self._stop_event.set()
        self._pause_event.clear()

        worker = self._worker
        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=2.0)
        self._worker = None

        with self._lock:
            port = self._port
            self._port = None
            if port is not None:
                try:
                    if port.is_open:
                        port.close()
                except Exception:
                    pass
            if self._state in ("STREAMING", "PAUSED"):
                self._state = "DISCONNECTED"
                note = f"已断开连接（{reason}）" if reason else "已断开连接并释放虚拟串口资源"
                self._event_log.append(("info", note))

    def reconnect_and_replay(self, *, speed: float | None = None, emit_boot_log: bool = True) -> int:
        """重新连接并从第 1 条开始重播（新会话编号）。"""
        return self.connect_and_start(speed=speed, emit_boot_log=emit_boot_log)

    def wait_until_done(self, timeout_s: float = 10.0) -> bool:
        """等待后台流自然结束（主要供自动化测试使用）。"""
        worker = self._worker
        if worker is None:
            return True
        worker.join(timeout=timeout_s)
        return not worker.is_alive()

    # --- 后台收发工作线程 ---

    def _write_and_drain(self, port: serial.SerialBase, data: bytes, chunk_size_limit: int) -> None:
        """按小块写入 loop:// 并立即读回解析，防止 4096 B 内部队列写满阻塞。"""
        step = max(1, min(int(chunk_size_limit), 1024))
        for offset in range(0, len(data), step):
            if self._stop_event.is_set():
                return
            piece = data[offset : offset + step]
            written = port.write(piece)
            with self._lock:
                self._bytes_sent += int(written)
            self._drain_rx_once(port)

    def _drain_rx_once(self, port: serial.SerialBase) -> None:
        while not self._stop_event.is_set():
            waiting = port.in_waiting
            if waiting <= 0:
                break
            chunk = port.read(waiting)
            if not chunk:
                break
            with self._lock:
                self._bytes_received += len(chunk)
                events = self._parser.feed_bytes(chunk)
            self._handle_parser_events(events)

    def _handle_parser_events(self, events: list[StreamEvent]) -> None:
        notify_samples: list[AttitudeSample] = []
        with self._lock:
            for ev in events:
                if ev.kind == "session_reset":
                    self._active_session_id = ev.session_id
                    self._samples = []
                    self._pending_ui_samples.clear()
                    self._hit_sample_limit = False
                    self._event_log.append(("session", ev.message))
                elif ev.kind == "log":
                    self._event_log.append(("log", ev.message))
                elif ev.kind == "anomaly":
                    self._event_log.append(("anomaly", ev.message))
                elif ev.kind == "sample" and ev.sample is not None:
                    if len(self._samples) < self._max_samples:
                        self._samples.append(ev.sample)
                        self._pending_ui_samples.append(ev.sample)
                        notify_samples.append(ev.sample)
                    elif not self._hit_sample_limit:
                        self._hit_sample_limit = True
                        self._event_log.append(
                            (
                                "anomaly",
                                f"已达单会话存储上限（{self._max_samples:,} 帧），停止追加以防静默截断",
                            )
                        )
            subscribers = list(self._subscribers)

        for sample in notify_samples:
            for cb in subscribers:
                try:
                    cb(sample)
                except Exception:
                    # 单个订阅者异常不影响串口接收主流程
                    pass

    def _sleep_interruptible(self, duration_s: float) -> bool:
        """可被停止或暂停打断的精确等待（基于 Event.wait，避免忙等）；返回 False 表示收到停止信号。"""
        if duration_s <= 0.0:
            return not self._stop_event.is_set()
        deadline = time.perf_counter() + duration_s
        while not self._stop_event.is_set():
            if self._pause_event.is_set():
                pause_start = time.perf_counter()
                while self._pause_event.is_set() and not self._stop_event.is_set():
                    self._stop_event.wait(0.01)
                if self._stop_event.is_set():
                    return False
                deadline += time.perf_counter() - pause_start
                continue
            remaining = deadline - time.perf_counter()
            if remaining <= 0.0:
                return True
            self._stop_event.wait(min(remaining, 0.01))
        return False

    def _wait_until_data_time(
        self,
        data_s: float,
        anchor_wall_s: float,
        anchor_data_s: float,
        anchor_speed: float,
    ) -> tuple[float, float, float] | None:
        """
        按真实时间戳与单调时钟绝对期限调度，消除逐帧相对 sleep 的线性累积漂移。

        - 暂停期间冻结绝对期限（平滑累加暂停时长，恢复时不突刺补帧）；
        - 中途变速时在当前时刻重设数据时间锚点，使新倍速即时生效；
        - 长间隔内通过 ``Event.wait(min(remaining, 0.01))`` 兼顾零忙等与毫秒级快速中断；
        - 保留 ``speed >= 1000`` 加速测试入口。
        """
        while not self._stop_event.is_set():
            if self._pause_event.is_set():
                pause_start = time.perf_counter()
                while self._pause_event.is_set() and not self._stop_event.is_set():
                    self._stop_event.wait(0.01)
                if self._stop_event.is_set():
                    return None
                anchor_wall_s += time.perf_counter() - pause_start
                continue

            now = time.perf_counter()
            cur_speed = self.speed
            if cur_speed >= 1_000.0:
                return now, data_s, cur_speed

            if cur_speed != anchor_speed:
                if anchor_speed < 1_000.0:
                    elapsed_data_s = max(0.0, (now - anchor_wall_s) * anchor_speed)
                    anchor_data_s = min(data_s, anchor_data_s + elapsed_data_s)
                anchor_wall_s = now
                anchor_speed = cur_speed

            deadline = anchor_wall_s + (data_s - anchor_data_s) / anchor_speed
            remaining = deadline - now
            if remaining <= 0.0:
                return anchor_wall_s, anchor_data_s, anchor_speed

            self._stop_event.wait(min(remaining, 0.01))
        return None

    def _run_loop_worker(
        self,
        port: serial.SerialBase,
        source_samples: list[tuple[int, float, float]],
        csv_name: str,
        emit_boot_log: bool,
        raw_byte_chunks: Sequence[bytes] | None,
        chunk_delay_s: float,
        chunk_size_limit: int,
    ) -> None:
        try:
            if raw_byte_chunks is not None:
                for raw_chunk in raw_byte_chunks:
                    if self._stop_event.is_set():
                        return
                    while self._pause_event.is_set() and not self._stop_event.is_set():
                        self._stop_event.wait(0.01)
                    if self._stop_event.is_set():
                        return
                    self._write_and_drain(port, raw_chunk, chunk_size_limit)
                    if chunk_delay_s > 0.0 and not self._sleep_interruptible(chunk_delay_s):
                        return
            else:
                if emit_boot_log:
                    for banner_line in build_default_boot_banner(csv_name, len(source_samples)):
                        self._write_and_drain(port, banner_line, chunk_size_limit)
                else:
                    self._write_and_drain(port, f"{CSV_HEADER_LINE}\r\n".encode("ascii"), chunk_size_limit)

                first_t_us: int | None = None
                anchor_wall_s: float = time.perf_counter()
                anchor_data_s: float = 0.0
                anchor_speed: float = self.speed

                for t_us, roll_deg, pitch_deg in source_samples:
                    if self._stop_event.is_set():
                        return
                    if self._pause_event.is_set():
                        pause_start = time.perf_counter()
                        while self._pause_event.is_set() and not self._stop_event.is_set():
                            self._stop_event.wait(0.01)
                        if self._stop_event.is_set():
                            return
                        anchor_wall_s += time.perf_counter() - pause_start

                    if first_t_us is None:
                        first_t_us = t_us
                        anchor_wall_s = time.perf_counter()
                        anchor_data_s = 0.0
                        anchor_speed = self.speed
                    else:
                        data_s = max(0.0, (t_us - first_t_us) / 1_000_000.0)
                        if data_s > anchor_data_s:
                            res = self._wait_until_data_time(
                                data_s, anchor_wall_s, anchor_data_s, anchor_speed
                            )
                            if res is None:
                                return
                            anchor_wall_s, anchor_data_s, anchor_speed = res

                    line_bytes = format_sample_csv_line(t_us, roll_deg, pitch_deg)
                    self._write_and_drain(port, line_bytes, chunk_size_limit)

            # 完整排空剩余字节并处理末尾截断帧
            self._drain_rx_once(port)
            if not self._stop_event.is_set():
                with self._lock:
                    eof_events = self._parser.flush_eof()
                self._handle_parser_events(eof_events)
                with self._lock:
                    self._state = "COMPLETED"
                    self._event_log.append(
                        (
                            "info",
                            f"传输完成：本会话共收到 {len(self._samples):,} 条有效姿态帧",
                        )
                    )
        except Exception as exc:
            with self._lock:
                self._state = "ERROR"
                self._last_error = str(exc)
                self._event_log.append(("anomaly", f"虚拟串口异常：{exc}"))
        finally:
            try:
                if port.is_open:
                    port.close()
            except Exception:
                pass
            with self._lock:
                if self._port is port:
                    self._port = None

    # --- 数据查询、统计与 CSV 导出 ---

    def drain_pending_samples(self) -> list[AttitudeSample]:
        with self._lock:
            if not self._pending_ui_samples:
                return []
            items = list(self._pending_ui_samples)
            self._pending_ui_samples.clear()
            return items

    def get_samples(self) -> list[AttitudeSample]:
        with self._lock:
            return list(self._samples)

    def get_stats(self) -> AttitudeStreamStats:
        with self._lock:
            p = self._parser
            return AttitudeStreamStats(
                state=self._state,
                session_id=self._active_session_id,
                source_label=p.source_label or self._source_label,
                is_simulated=p.is_simulated,
                valid_frames=len(self._samples),
                total_source_frames=len(self._source_samples),
                bytes_sent=self._bytes_sent,
                bytes_received=self._bytes_received,
                header_count=p.header_count,
                session_resets=p.session_resets,
                log_lines=p.log_lines,
                malformed_lines=p.malformed_lines,
                duplicate_timestamps=p.duplicate_timestamps,
                rollback_timestamps=p.rollback_timestamps,
                truncated_frames=p.truncated_frames,
                hit_sample_limit=self._hit_sample_limit,
                sample_limit=self._max_samples,
                last_error=self._last_error,
            )

    def get_event_log(self, limit: int = 80) -> list[tuple[str, str]]:
        with self._lock:
            items = list(self._event_log)
            return items[-limit:] if limit > 0 else items

    def history_arrays(self, window_s: float | None = None) -> dict[str, np.ndarray]:
        """返回用于曲线绘制的有序 NumPy 数组字典（保留微秒与秒双时间戳）。"""
        with self._lock:
            samples = list(self._samples)

        if not samples:
            empty_f = np.zeros(0, dtype=np.float64)
            empty_i = np.zeros(0, dtype=np.int64)
            return {
                "t_s": empty_f,
                "t_us": empty_i,
                "roll_deg": empty_f,
                "pitch_deg": empty_f,
            }

        t_s = np.fromiter((s.rel_t_s for s in samples), dtype=np.float64, count=len(samples))
        t_us = np.fromiter((s.t_us for s in samples), dtype=np.int64, count=len(samples))
        roll = np.fromiter((s.roll_deg for s in samples), dtype=np.float64, count=len(samples))
        pitch = np.fromiter((s.pitch_deg for s in samples), dtype=np.float64, count=len(samples))

        if window_s is not None and window_s > 0.0:
            t_min = float(t_s[-1]) - float(window_s)
            start_pos = int(np.searchsorted(t_s, t_min, side="left"))
            sl = slice(start_pos, None)
            return {
                "t_s": t_s[sl],
                "t_us": t_us[sl],
                "roll_deg": roll[sl],
                "pitch_deg": pitch[sl],
            }
        return {"t_s": t_s, "t_us": t_us, "roll_deg": roll, "pitch_deg": pitch}

    def export_valid_csv(self, path: Path | str, *, overwrite: bool = False) -> int:
        """
        将当前会话收到的全部有效双轴姿态帧导出为 ``t_us,roll_deg,pitch_deg`` CSV。

        - 默认 ``overwrite=False`` 使用独占创建模式 ``'x'``，防止静默覆盖已有文件；
        - 保留原始 ``t_us`` 顺序与完整精度，输出可直接被 ``attitude_bench/tools/attitude_csv.py`` 读回。
        """
        samples = self.get_samples()
        if not samples:
            raise ValueError("当前会话暂无可导出的有效姿态样本。")

        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        mode = "w" if overwrite else "x"
        with out_path.open(mode, newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(CSV_HEADER)
            for s in samples:
                writer.writerow((s.t_us, repr(s.roll_deg), repr(s.pitch_deg)))
        return len(samples)
