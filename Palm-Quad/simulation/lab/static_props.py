"""
Palm Quad Lab V1.3「静态螺旋桨实验数据与平方律对照」纯离线计算与校验内核（无 GUI 依赖）。

物理模型与教学边界（严格对齐 rotor-engineering-plan.md V1.3）：
- 静态零来流（V∞ = 0）螺旋桨无量纲系数换算：
    n    = RPM / 60                          （每秒转数, rev/s）
    T    = C_T * rho * n^2 * D^4             （静推力, N）
    P轴  = C_P * rho * n^3 * D^5             （轴功率, W；不含电机/电调/电池损耗）
- 平方律（固定 C_T / C_P 标定模型）：
    选取标定点 i_cal（默认 len(rows) // 2），令 C_T,ref = C_T[i_cal]、C_P,ref = C_P[i_cal]；
    相对误差：err_CT(i) = 100 * (C_T,ref / C_T(i) - 1) (%)。
- 逐点隐藏留一对照（LOO）：
    排除两端点（0 与 N-1）及标定点 i_cal，在其余内部点上逐一隐藏目标行，
    使用左右相邻行按 RPM 线性插值预测 C_T 与 C_P，并对照固定 C_T 平方律误差。
- 严格校验与防误用：
    1. 仅接受单型号 UIUC 静态三列文本（RPM、CT、CP），保存型号、来源与 SHA-256 摘要。
    2. 拒绝混型号、混单位、非有限值、非正值、冲突重复 RPM 与越界外推。
    3. 内置虚构教学算例明确标注“虚构教学算例，非实测”，不下载也不打包任何真实 UIUC 数据。
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
import re
from statistics import mean
from typing import Sequence

MODEL_VERSION: str = "V1.3"
UIUC_VOLUME1_URL: str = "https://m-selig.ae.illinois.edu/props/volume-1/propDB-volume-1.html"
UIUC_CITATION_URL: str = "https://m-selig.ae.illinois.edu/props/propDB.html"

DEFAULT_AIR_DENSITY_KG_M3: float = 1.225
INCH_TO_METER: float = 0.0254
MM_TO_METER: float = 0.001

_MAX_SAFE_DIAMETER_M: float = 1e4
_MAX_SAFE_DENSITY: float = 1e4
_MIN_SAFE_POSITIVE: float = 1e-12
_RPM_DUP_EPS: float = 1e-9
_COEFF_DUP_EPS: float = 1e-12

STATIC_PROP_ASSUMPTIONS: tuple[str, ...] = (
    "静态零来流（V∞ = 0）：T = C_T ρ n² D⁴，P轴 = C_P ρ n³ D⁵，其中 n = RPM / 60。",
    "轴功率非电功率：P轴 仅为桨轴机械功率，不包含电机铜损/铁损、电调损耗与电池压降。",
    "单型号与来源隔离：每份数据集绑定唯一型号、来源说明与原始字节 SHA-256 摘要，禁止混用不同型号。",
    "禁止越界外推：分段线性插值仅在导入数据 [RPM_min, RPM_max] 内有效，严禁外推至区间外或其他直径/型号（如 48 mm 桨）。",
    "留一法含义：逐点隐藏留一对照仅衡量同型号曲线内部补点能力，不代表独立风洞试验精度。",
)

# 内置虚构教学算例（完全合成曲线，非任何真实 UIUC 实测文件）
FICTIONAL_MODEL_NAME: str = "SYNTH-DEMO 8x4.5（虚构教学算例，非实测）"
FICTIONAL_SOURCE_LABEL: str = "内置虚构教学算例（合成数据，非实测，未打包 UIUC 原库）"
FICTIONAL_DEFAULT_DIAMETER_M: float = 8.0 * INCH_TO_METER  # 0.2032 m (8 in)
FICTIONAL_STATIC_TEXT: str = (
    "# Model: SYNTH-DEMO 8x4.5 (Fictional Teaching Case, NOT real test data)\n"
    "RPM        CT        CP\n"
    "2000    0.0942    0.0456\n"
    "2500    0.0985    0.0468\n"
    "3000    0.1021    0.0479\n"
    "3500    0.1052    0.0489\n"
    "4000    0.1078    0.0498\n"
    "4500    0.1100    0.0506\n"
    "5000    0.1119    0.0513\n"
    "5500    0.1135    0.0519\n"
    "6000    0.1149    0.0524\n"
    "6500    0.1161    0.0529\n"
    "7000    0.1171    0.0533\n"
    "7500    0.1180    0.0536\n"
)

_UNIT_TOKEN_RE = re.compile(
    r"(rad/s|rps|hz|m/s|ft/s|km/h|mph|rpm|gf|kgf|lbf|oz|lb|in|inch|inches|mm|cm|m|w|kw|hp|n|j|eta)$",
    re.IGNORECASE,
)
_INLINE_NUM_UNIT_RE = re.compile(
    r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?([a-zA-Z/%][a-zA-Z0-9/%^²³]*)$"
)
_MODEL_META_RE = re.compile(
    r"^\s*(?:#|//)\s*(?:model|prop|propeller|型号)\s*[:=]\s*(.+?)\s*$",
    re.IGNORECASE,
)
_UNIT_META_RE = re.compile(
    r"^\s*(?:#|//)\s*(?:unit|units|单位)\s*[:=]\s*(.+?)\s*$",
    re.IGNORECASE,
)
_DIAMETER_NAME_RE = re.compile(r"(?:^|[_\-\s])(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)(?:$|[_\-\s.])", re.IGNORECASE)


class StaticPropError(ValueError):
    """V1.3 静态螺旋桨数据校验与计算基础异常。"""

    def __init__(self, message: str, *, code: str = "INVALID_INPUT") -> None:
        super().__init__(message)
        self.code = code


class MixedModelError(StaticPropError):
    """检测到混型号或多表拼接时抛出。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="MIXED_MODEL")


class MixedUnitError(StaticPropError):
    """检测到混单位或非静态 RPM/CT/CP 单位列时抛出。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="MIXED_UNIT")


class DuplicateConflictError(StaticPropError):
    """检测到相同 RPM 对应冲突 CT/CP 值时抛出。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="DUPLICATE_CONFLICT")


class ExtrapolationError(StaticPropError):
    """请求查询或预测超出数据集 [RPM_min, RPM_max] 区间时抛出。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="EXTRAPOLATION")


@dataclass(frozen=True)
class StaticPropPoint:
    """单个静态试验转速点（RPM、无量纲 CT、无量纲 CP）。"""

    rpm: float
    ct: float
    cp: float


@dataclass(frozen=True)
class StaticPropDataset:
    """经过单型号与数据完整性校验的静态螺旋桨数据集。"""

    model_name: str
    source_label: str
    source_url: str
    filename: str
    sha256: str
    is_fictional: bool
    default_diameter_m: float | None
    rows: tuple[StaticPropPoint, ...]
    duplicate_exact_count: int = 0

    @property
    def point_count(self) -> int:
        return len(self.rows)

    @property
    def rpm_min(self) -> float:
        return self.rows[0].rpm

    @property
    def rpm_max(self) -> float:
        return self.rows[-1].rpm

    @property
    def default_cal_index(self) -> int:
        return len(self.rows) // 2


@dataclass(frozen=True)
class PointAnalysis:
    """单个数据点的实测换算与平方律/固定 C_P 对照结果。"""

    index: int
    rpm: float
    ct: float
    cp: float
    thrust_n: float
    shaft_power_w: float
    square_law_thrust_n: float
    fixed_cp_power_w: float
    thrust_residual_n: float
    power_residual_w: float
    fixed_ct_rel_err_pct: float
    fixed_cp_rel_err_pct: float
    is_calibration: bool


@dataclass(frozen=True)
class LooPointResult:
    """单个内部点的逐点隐藏留一插值与固定 C_T 对照结果。"""

    index: int
    rpm: float
    ct_obs: float
    cp_obs: float
    ct_interp: float
    cp_interp: float
    thrust_obs_n: float
    thrust_interp_n: float
    thrust_fixed_n: float
    power_obs_w: float
    power_interp_w: float
    power_fixed_w: float
    fixed_ct_rel_err_pct: float
    fixed_ct_abs_err_pct: float
    interp_ct_rel_err_pct: float
    interp_ct_abs_err_pct: float
    interp_cp_rel_err_pct: float
    interp_cp_abs_err_pct: float


@dataclass(frozen=True)
class LooSummary:
    """逐点隐藏留一对照与全点平方律误差汇总。"""

    cal_index: int
    cal_rpm: float
    cal_ct: float
    cal_cp: float
    all_non_cal_count: int
    all_non_cal_fixed_ct_mape_pct: float
    low_end_fixed_ct_err_pct: float
    high_end_fixed_ct_err_pct: float
    loo_count: int
    fixed_ct_mape_pct: float | None
    fixed_ct_max_ape_pct: float | None
    interp_ct_mape_pct: float | None
    interp_ct_max_ape_pct: float | None
    interp_cp_mape_pct: float | None
    interp_cp_max_ape_pct: float | None
    points: tuple[LooPointResult, ...]


@dataclass(frozen=True)
class StaticPropAnalysis:
    """V1.3 静态螺旋桨完整分析结果（含元信息、逐点换算与留一对照）。"""

    version: str
    dataset: StaticPropDataset
    diameter_m: float
    air_density_kg_m3: float
    cal_index: int
    points: tuple[PointAnalysis, ...]
    loo: LooSummary
    assumptions: tuple[str, ...]


@dataclass(frozen=True)
class RpmQueryResult:
    """区间内单转速点分段线性插值与平方律对照结果。"""

    rpm: float
    diameter_m: float
    air_density_kg_m3: float
    ct_interp: float
    cp_interp: float
    thrust_interp_n: float
    shaft_power_interp_w: float
    thrust_square_law_n: float
    shaft_power_fixed_cp_w: float
    thrust_diff_pct: float
    power_diff_pct: float
    bracket_rpm_low: float
    bracket_rpm_high: float


def validate_diameter_m(diameter_m: float) -> float:
    """校验 SI 桨径 D (m)：必须为正有限数。"""
    if isinstance(diameter_m, bool) or not isinstance(diameter_m, (int, float)):
        raise StaticPropError("桨径必须为数值（单位 m）", code="INVALID_PARAMETER")
    val = float(diameter_m)
    if not math.isfinite(val):
        raise StaticPropError("桨径不能为 NaN 或 Inf", code="NON_FINITE")
    if val <= 0.0:
        raise StaticPropError("桨径必须大于 0 m", code="INVALID_PARAMETER")
    if val < _MIN_SAFE_POSITIVE or val > _MAX_SAFE_DIAMETER_M:
        raise StaticPropError("桨径超出允许计算范围", code="INVALID_PARAMETER")
    return val


def validate_air_density(air_density_kg_m3: float) -> float:
    """校验 SI 空气密度 ρ (kg/m³)：必须为正有限数。"""
    if isinstance(air_density_kg_m3, bool) or not isinstance(air_density_kg_m3, (int, float)):
        raise StaticPropError("空气密度必须为数值（单位 kg/m³）", code="INVALID_PARAMETER")
    val = float(air_density_kg_m3)
    if not math.isfinite(val):
        raise StaticPropError("空气密度不能为 NaN 或 Inf", code="NON_FINITE")
    if val <= 0.0:
        raise StaticPropError("空气密度必须大于 0 kg/m³", code="INVALID_PARAMETER")
    if val < _MIN_SAFE_POSITIVE or val > _MAX_SAFE_DENSITY:
        raise StaticPropError("空气密度超出允许计算范围", code="INVALID_PARAMETER")
    return val


def parse_diameter_to_m(raw_text: str, unit: str = "m") -> float:
    """按显式单位解析桨径并换算为 SI 米；拒绝混单位或内联冲突单位。"""
    unit_key = unit.strip().lower()
    if unit_key not in ("m", "mm", "in"):
        raise MixedUnitError(f"不支持的桨径单位：{unit!r}（仅支持 m / mm / in）")
    text = raw_text.strip()
    if not text:
        raise StaticPropError("请输入桨径数值", code="INVALID_PARAMETER")
    parts = text.split()
    if len(parts) > 1:
        raise MixedUnitError(f"桨径输入禁止混合单位或多段内容：{raw_text!r}")
    if _INLINE_NUM_UNIT_RE.match(text):
        raise MixedUnitError(f"桨径输入框禁止附带内联单位（请通过单位选择器指定）：{raw_text!r}")
    try:
        val = float(text)
    except ValueError as exc:
        raise StaticPropError(f"桨径格式无效：{raw_text!r}", code="INVALID_PARAMETER") from exc
    if not math.isfinite(val):
        raise StaticPropError("桨径不能为 NaN 或 Inf", code="NON_FINITE")
    if unit_key == "mm":
        val *= MM_TO_METER
    elif unit_key == "in":
        val *= INCH_TO_METER
    return validate_diameter_m(val)


def parse_density_kg_m3(raw_text: str) -> float:
    """解析空气密度文本（SI kg/m³），拒绝内联单位与非有限值。"""
    text = raw_text.strip()
    if not text:
        raise StaticPropError("请输入空气密度数值", code="INVALID_PARAMETER")
    if len(text.split()) > 1 or _INLINE_NUM_UNIT_RE.match(text):
        raise MixedUnitError(f"空气密度仅接受 SI 纯数值（kg/m³），拒绝混单位：{raw_text!r}")
    try:
        val = float(text)
    except ValueError as exc:
        raise StaticPropError(f"空气密度格式无效：{raw_text!r}", code="INVALID_PARAMETER") from exc
    return validate_air_density(val)


def infer_diameter_m_from_name(name: str) -> float | None:
    """从类似 'apcsf_10x4.7_static_kt0835.txt' 的文件名中推测英寸直径（仅作 UI 提示）。"""
    m = _DIAMETER_NAME_RE.search(name)
    if not m:
        return None
    try:
        inches = float(m.group(1))
    except ValueError:
        return None
    if not math.isfinite(inches) or inches <= 0.0 or inches > 200.0:
        return None
    return inches * INCH_TO_METER


def _is_header_tokens(tokens: list[str]) -> bool:
    return [t.lower() for t in tokens] == ["rpm", "ct", "cp"]


def _looks_like_header_or_unit_line(tokens: list[str]) -> bool:
    low = [t.lower() for t in tokens]
    if any(t in ("rpm", "ct", "cp", "j", "eta", "rad/s", "rps", "hz", "thrust", "power") for t in low):
        return True
    # 含任意非数值字母表头（排除 nan/inf，它们走非有限值检查）
    alpha_tokens = [
        t for t in low
        if any(c.isalpha() for c in t)
        and t not in ("nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity")
        and not re.match(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)[eE][+-]?\d+$", t)
    ]
    return bool(alpha_tokens)


def _check_header_valid(tokens: list[str], line_no: int) -> None:
    low = [t.lower() for t in tokens]
    if low == ["rpm", "ct", "cp"]:
        return
    # 明显混单位或非静态表头（如 J CT CP eta、rad/s、rps、N、W 等）
    if any(_UNIT_TOKEN_RE.search(t) for t in low) or any(
        t in ("j", "eta", "v", "rad/s", "rps", "hz", "thrust", "power", "cq", "torque")
        for t in low
    ):
        raise MixedUnitError(
            f"第 {line_no} 行表头不是标准静态三列 'RPM CT CP'（检测到混单位或非静态列）：{' '.join(tokens)!r}"
        )
    raise StaticPropError(
        f"第 {line_no} 行表头格式无效，须为 'RPM CT CP'：{' '.join(tokens)!r}",
        code="INVALID_FORMAT",
    )


def parse_uiuc_static_bytes(
    raw: bytes,
    *,
    model_name: str = "",
    source_label: str = "本地导入 UIUC 静态文本",
    source_url: str = "",
    filename: str = "",
    is_fictional: bool = False,
) -> StaticPropDataset:
    """
    严格解析 UIUC 单型号静态螺旋桨文本（字节流）。

    校验规则：
    - 保留原始字节 SHA-256 摘要，与上游文件逐字节对齐。
    - 必须包含且仅包含一个标准表头 `RPM CT CP`（拒绝多表拼接/混型号、拒绝 `J CT CP eta` 或其他单位表头）。
    - 注释中若声明多个不同型号则判定为混型号并拒绝；若声明非 RPM 单位则判定为混单位并拒绝。
    - 每行数据必须为 3 列纯有限正数（拒绝内联单位、NaN/Inf、<=0、错列）。
    - 相同 RPM 对应不同 CT/CP 立即抛出 DuplicateConflictError；完全一致的重复行去重并计数。
    """
    if not raw or not raw.strip():
        raise StaticPropError("静态数据内容为空", code="INVALID_FORMAT")

    digest = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("latin-1")
        except UnicodeDecodeError as exc:
            raise StaticPropError("无法解码文本文件（请提供 UTF-8 或 ASCII 文本）", code="INVALID_FORMAT") from exc

    header_seen = False
    data_started = False
    declared_models: list[str] = []
    parsed_points: list[StaticPropPoint] = []

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue

        # 注释行检查元信息（混型号 / 混单位）
        if stripped.startswith("#") or stripped.startswith("//"):
            m_model = _MODEL_META_RE.match(stripped)
            if m_model:
                val = m_model.group(1).strip()
                if val and val not in declared_models:
                    declared_models.append(val)
                    if len(declared_models) > 1:
                        raise MixedModelError(
                            f"第 {line_no} 行检测到多个螺旋桨型号声明（{declared_models[0]!r} vs {val!r}），禁止混型号导入"
                        )
            m_unit = _UNIT_META_RE.match(stripped)
            if m_unit:
                uval = m_unit.group(1).strip().lower()
                if uval and uval not in ("rpm", "rpm, ct, cp", "rpm ct cp", "si"):
                    raise MixedUnitError(f"第 {line_no} 行注释声明了不兼容单位：{m_unit.group(1)!r}")
            continue

        tokens = stripped.split()

        if not header_seen:
            if not _looks_like_header_or_unit_line(tokens):
                raise StaticPropError(
                    f"第 {line_no} 行缺少标准表头 'RPM CT CP'（无法确认列定义与单位）",
                    code="INVALID_FORMAT",
                )
            _check_header_valid(tokens, line_no)
            header_seen = True
            continue

        # 已经见到表头后，若再次出现表头，判定为多表拼接 / 混型号
        if _is_header_tokens(tokens):
            raise MixedModelError(
                f"第 {line_no} 行再次出现 'RPM CT CP' 表头，疑似多型号或多组试验拼接，已拒绝导入"
            )

        # 检查是否混入内联单位或非静态表头
        for tok in tokens:
            if _INLINE_NUM_UNIT_RE.match(tok):
                raise MixedUnitError(f"第 {line_no} 行数值混入单位后缀：{tok!r}")
        if _looks_like_header_or_unit_line(tokens):
            if any(_UNIT_TOKEN_RE.search(t) for t in tokens):
                raise MixedUnitError(f"第 {line_no} 行检测到混单位或非数值列：{stripped!r}")
            if data_started:
                raise MixedModelError(f"第 {line_no} 行在数据中间出现非数值文本（疑似混型号分段）：{stripped!r}")
            raise StaticPropError(f"第 {line_no} 行包含非数值内容：{stripped!r}", code="INVALID_FORMAT")

        if len(tokens) != 3:
            raise StaticPropError(
                f"第 {line_no} 行列数为 {len(tokens)}，标准静态表须为 3 列（RPM CT CP）",
                code="INVALID_FORMAT",
            )

        vals: list[float] = []
        for tok in tokens:
            try:
                v = float(tok)
            except ValueError as exc:
                raise StaticPropError(f"第 {line_no} 行无法解析为浮点数：{tok!r}", code="INVALID_FORMAT") from exc
            if not math.isfinite(v):
                raise StaticPropError(f"第 {line_no} 行包含非有限数值（NaN/Inf）：{tok!r}", code="NON_FINITE")
            vals.append(v)

        rpm, ct, cp = vals
        if rpm <= 0.0:
            raise StaticPropError(f"第 {line_no} 行 RPM 必须大于 0（当前 {rpm}）", code="INVALID_PARAMETER")
        if ct <= 0.0 or cp <= 0.0:
            raise StaticPropError(
                f"第 {line_no} 行静态系数 CT/CP 必须大于 0（当前 CT={ct}, CP={cp}）",
                code="INVALID_PARAMETER",
            )

        data_started = True
        parsed_points.append(StaticPropPoint(rpm=rpm, ct=ct, cp=cp))

    if not header_seen or len(parsed_points) < 2:
        raise StaticPropError("有效静态数据点不足（至少需要 2 个不同转速点）", code="INVALID_FORMAT")

    # 按 RPM 升序整理，并检查重复冲突
    parsed_points.sort(key=lambda p: p.rpm)
    unique_points: list[StaticPropPoint] = [parsed_points[0]]
    exact_dups = 0
    for pt in parsed_points[1:]:
        prev = unique_points[-1]
        if abs(pt.rpm - prev.rpm) <= _RPM_DUP_EPS:
            if abs(pt.ct - prev.ct) > _COEFF_DUP_EPS or abs(pt.cp - prev.cp) > _COEFF_DUP_EPS:
                raise DuplicateConflictError(
                    f"检测到重复转速 RPM={pt.rpm:g} 存在冲突值："
                    f"({prev.ct:.6g}, {prev.cp:.6g}) vs ({pt.ct:.6g}, {pt.cp:.6g})"
                )
            exact_dups += 1
        else:
            unique_points.append(pt)

    if len(unique_points) < 2:
        raise StaticPropError("去重后有效转速点不足 2 个，无法建立插值区间", code="INVALID_FORMAT")

    resolved_model = model_name.strip()
    if not resolved_model and declared_models:
        resolved_model = declared_models[0]
    if not resolved_model and filename:
        resolved_model = Path(filename).stem
    if not resolved_model:
        resolved_model = "未命名单型号螺旋桨"

    inferred_d = infer_diameter_m_from_name(filename or resolved_model)

    return StaticPropDataset(
        model_name=resolved_model,
        source_label=source_label.strip() or "本地导入 UIUC 静态文本",
        source_url=source_url.strip(),
        filename=filename,
        sha256=digest,
        is_fictional=is_fictional,
        default_diameter_m=inferred_d,
        rows=tuple(unique_points),
        duplicate_exact_count=exact_dups,
    )


def parse_uiuc_static_text(
    text: str,
    *,
    model_name: str = "",
    source_label: str = "本地导入 UIUC 静态文本",
    source_url: str = "",
    filename: str = "",
    is_fictional: bool = False,
) -> StaticPropDataset:
    """从字符串解析 UIUC 单型号静态文本（按 UTF-8 字节计算 SHA-256）。"""
    return parse_uiuc_static_bytes(
        text.encode("utf-8"),
        model_name=model_name,
        source_label=source_label,
        source_url=source_url,
        filename=filename,
        is_fictional=is_fictional,
    )


def load_uiuc_static_file(
    path: str | Path,
    *,
    model_name: str = "",
    source_label: str = "本地导入 UIUC 静态文本",
    source_url: str = "",
) -> StaticPropDataset:
    """离线读取本地 UIUC 静态文本文件并计算原始字节 SHA-256。"""
    file_path = Path(path)
    if not file_path.is_file():
        raise StaticPropError(f"找不到静态数据文件：{file_path}", code="INVALID_FORMAT")
    raw = file_path.read_bytes()
    return parse_uiuc_static_bytes(
        raw,
        model_name=model_name,
        source_label=source_label,
        source_url=source_url,
        filename=file_path.name,
        is_fictional=False,
    )


def ensure_single_model(datasets: Sequence[StaticPropDataset]) -> None:
    """隔离校验：禁止将不同型号或不同来源摘要的数据集混为一组分析。"""
    if len(datasets) <= 1:
        return
    ref = datasets[0]
    ref_key = ref.model_name.strip().lower()
    for ds in datasets[1:]:
        if ds.model_name.strip().lower() != ref_key or ds.sha256 != ref.sha256:
            raise MixedModelError(
                f"禁止混合不同型号或不同来源的数据集：{ref.model_name!r} vs {ds.model_name!r}"
            )


def build_fictional_teaching_dataset() -> StaticPropDataset:
    """构建内置虚构教学算例（非实测，不依赖网络，不含任何真实 UIUC 数据）。"""
    ds = parse_uiuc_static_text(
        FICTIONAL_STATIC_TEXT,
        model_name=FICTIONAL_MODEL_NAME,
        source_label=FICTIONAL_SOURCE_LABEL,
        source_url="",
        filename="synthetic_teaching_demo_8x4.5.txt",
        is_fictional=True,
    )
    return StaticPropDataset(
        model_name=ds.model_name,
        source_label=ds.source_label,
        source_url=ds.source_url,
        filename=ds.filename,
        sha256=ds.sha256,
        is_fictional=True,
        default_diameter_m=FICTIONAL_DEFAULT_DIAMETER_M,
        rows=ds.rows,
        duplicate_exact_count=ds.duplicate_exact_count,
    )


def compute_thrust_n(
    rpm: float,
    ct: float,
    diameter_m: float,
    air_density_kg_m3: float = DEFAULT_AIR_DENSITY_KG_M3,
) -> float:
    """静推力 T = C_T * rho * n^2 * D^4 (N)，n = RPM / 60。"""
    d = validate_diameter_m(diameter_m)
    rho = validate_air_density(air_density_kg_m3)
    if not (math.isfinite(rpm) and rpm > 0.0 and math.isfinite(ct) and ct > 0.0):
        raise StaticPropError("RPM 与 C_T 必须为正有限数", code="INVALID_PARAMETER")
    n = rpm / 60.0
    return ct * rho * (n * n) * (d ** 4)


def compute_shaft_power_w(
    rpm: float,
    cp: float,
    diameter_m: float,
    air_density_kg_m3: float = DEFAULT_AIR_DENSITY_KG_M3,
) -> float:
    """静轴功率 P轴 = C_P * rho * n^3 * D^5 (W)，n = RPM / 60（不含电机/电调损耗）。"""
    d = validate_diameter_m(diameter_m)
    rho = validate_air_density(air_density_kg_m3)
    if not (math.isfinite(rpm) and rpm > 0.0 and math.isfinite(cp) and cp > 0.0):
        raise StaticPropError("RPM 与 C_P 必须为正有限数", code="INVALID_PARAMETER")
    n = rpm / 60.0
    return cp * rho * (n * n * n) * (d ** 5)


def interpolate_ct_cp(dataset: StaticPropDataset, rpm: float) -> tuple[float, float, float, float]:
    """
    在 [dataset.rpm_min, dataset.rpm_max] 内按 RPM 分段线性插值返回 (ct, cp, bracket_lo, bracket_hi)。
    严禁外推：任何越界或非有限 RPM 均抛出 ExtrapolationError。
    """
    if isinstance(rpm, bool) or not isinstance(rpm, (int, float)) or not math.isfinite(float(rpm)):
        raise ExtrapolationError("查询转速必须为有限数值")
    r = float(rpm)
    if r < dataset.rpm_min or r > dataset.rpm_max:
        raise ExtrapolationError(
            f"禁止越界外推：查询转速 {r:g} RPM 超出数据有效区间 [{dataset.rpm_min:g}, {dataset.rpm_max:g}] RPM"
        )
    rows = dataset.rows
    if r == rows[0].rpm:
        return rows[0].ct, rows[0].cp, rows[0].rpm, rows[0].rpm
    if r == rows[-1].rpm:
        return rows[-1].ct, rows[-1].cp, rows[-1].rpm, rows[-1].rpm

    # 二分查找所在分段
    lo = 0
    hi = len(rows) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if rows[mid].rpm <= r:
            lo = mid
        else:
            hi = mid
    a = rows[lo]
    b = rows[hi]
    if r == a.rpm:
        return a.ct, a.cp, a.rpm, a.rpm
    if r == b.rpm:
        return b.ct, b.cp, b.rpm, b.rpm
    t = (r - a.rpm) / (b.rpm - a.rpm)
    ct = a.ct + (b.ct - a.ct) * t
    cp = a.cp + (b.cp - a.cp) * t
    return ct, cp, a.rpm, b.rpm


def query_rpm(
    dataset: StaticPropDataset,
    rpm: float,
    diameter_m: float,
    air_density_kg_m3: float = DEFAULT_AIR_DENSITY_KG_M3,
    *,
    cal_index: int | None = None,
) -> RpmQueryResult:
    """在有效 RPM 区间内查询插值推力/轴功率并与标定点平方律对照；区间外拒绝外推。"""
    d = validate_diameter_m(diameter_m)
    rho = validate_air_density(air_density_kg_m3)
    idx = dataset.default_cal_index if cal_index is None else cal_index
    if not isinstance(idx, int) or isinstance(idx, bool) or idx < 0 or idx >= dataset.point_count:
        raise StaticPropError(f"标定点索引越界：{idx}", code="INVALID_PARAMETER")

    ct_i, cp_i, b_lo, b_hi = interpolate_ct_cp(dataset, rpm)
    cal = dataset.rows[idx]

    t_interp = compute_thrust_n(rpm, ct_i, d, rho)
    p_interp = compute_shaft_power_w(rpm, cp_i, d, rho)
    t_sq = compute_thrust_n(rpm, cal.ct, d, rho)
    p_sq = compute_shaft_power_w(rpm, cal.cp, d, rho)

    return RpmQueryResult(
        rpm=float(rpm),
        diameter_m=d,
        air_density_kg_m3=rho,
        ct_interp=ct_i,
        cp_interp=cp_i,
        thrust_interp_n=t_interp,
        shaft_power_interp_w=p_interp,
        thrust_square_law_n=t_sq,
        shaft_power_fixed_cp_w=p_sq,
        thrust_diff_pct=100.0 * (cal.ct / ct_i - 1.0),
        power_diff_pct=100.0 * (cal.cp / cp_i - 1.0),
        bracket_rpm_low=b_lo,
        bracket_rpm_high=b_hi,
    )


def analyze_static_prop(
    dataset: StaticPropDataset,
    diameter_m: float,
    air_density_kg_m3: float = DEFAULT_AIR_DENSITY_KG_M3,
    *,
    cal_index: int | None = None,
) -> StaticPropAnalysis:
    """执行 V1.3 静态数据集全点物理换算、平方律残差与逐点隐藏留一对照。"""
    d = validate_diameter_m(diameter_m)
    rho = validate_air_density(air_density_kg_m3)
    n_pts = dataset.point_count
    idx = dataset.default_cal_index if cal_index is None else cal_index
    if not isinstance(idx, int) or isinstance(idx, bool) or idx < 0 or idx >= n_pts:
        raise StaticPropError(f"标定点索引越界：{idx}", code="INVALID_PARAMETER")

    rows = dataset.rows
    cal = rows[idx]

    point_results: list[PointAnalysis] = []
    for i, pt in enumerate(rows):
        t_obs = compute_thrust_n(pt.rpm, pt.ct, d, rho)
        p_obs = compute_shaft_power_w(pt.rpm, pt.cp, d, rho)
        t_sq = compute_thrust_n(pt.rpm, cal.ct, d, rho)
        p_sq = compute_shaft_power_w(pt.rpm, cal.cp, d, rho)
        err_ct = 100.0 * (cal.ct / pt.ct - 1.0)
        err_cp = 100.0 * (cal.cp / pt.cp - 1.0)
        point_results.append(
            PointAnalysis(
                index=i,
                rpm=pt.rpm,
                ct=pt.ct,
                cp=pt.cp,
                thrust_n=t_obs,
                shaft_power_w=p_obs,
                square_law_thrust_n=t_sq,
                fixed_cp_power_w=p_sq,
                thrust_residual_n=t_sq - t_obs,
                power_residual_w=p_sq - p_obs,
                fixed_ct_rel_err_pct=err_ct,
                fixed_cp_rel_err_pct=err_cp,
                is_calibration=(i == idx),
            )
        )

    non_cal_abs = [abs(p.fixed_ct_rel_err_pct) for p in point_results if not p.is_calibration]
    all_non_cal_mape = mean(non_cal_abs) if non_cal_abs else 0.0

    # 逐点隐藏留一对照（排除两端点 0、n_pts-1 及标定点 idx）
    loo_rows: list[LooPointResult] = []
    for i in range(1, n_pts - 1):
        if i == idx:
            continue
        a, b, c = rows[i - 1], rows[i], rows[i + 1]
        frac = (b.rpm - a.rpm) / (c.rpm - a.rpm)
        ct_hat = a.ct + (c.ct - a.ct) * frac
        cp_hat = a.cp + (c.cp - a.cp) * frac

        t_obs = point_results[i].thrust_n
        p_obs = point_results[i].shaft_power_w
        t_hat = compute_thrust_n(b.rpm, ct_hat, d, rho)
        p_hat = compute_shaft_power_w(b.rpm, cp_hat, d, rho)

        fixed_ct_rel = point_results[i].fixed_ct_rel_err_pct
        interp_ct_rel = 100.0 * (ct_hat / b.ct - 1.0)
        interp_cp_rel = 100.0 * (cp_hat / b.cp - 1.0)

        loo_rows.append(
            LooPointResult(
                index=i,
                rpm=b.rpm,
                ct_obs=b.ct,
                cp_obs=b.cp,
                ct_interp=ct_hat,
                cp_interp=cp_hat,
                thrust_obs_n=t_obs,
                thrust_interp_n=t_hat,
                thrust_fixed_n=point_results[i].square_law_thrust_n,
                power_obs_w=p_obs,
                power_interp_w=p_hat,
                power_fixed_w=point_results[i].fixed_cp_power_w,
                fixed_ct_rel_err_pct=fixed_ct_rel,
                fixed_ct_abs_err_pct=abs(fixed_ct_rel),
                interp_ct_rel_err_pct=interp_ct_rel,
                interp_ct_abs_err_pct=abs(interp_ct_rel),
                interp_cp_rel_err_pct=interp_cp_rel,
                interp_cp_abs_err_pct=abs(interp_cp_rel),
            )
        )

    if loo_rows:
        fixed_ct_errs = [r.fixed_ct_abs_err_pct for r in loo_rows]
        interp_ct_errs = [r.interp_ct_abs_err_pct for r in loo_rows]
        interp_cp_errs = [r.interp_cp_abs_err_pct for r in loo_rows]
        fixed_ct_mape: float | None = mean(fixed_ct_errs)
        fixed_ct_max: float | None = max(fixed_ct_errs)
        interp_ct_mape: float | None = mean(interp_ct_errs)
        interp_ct_max: float | None = max(interp_ct_errs)
        interp_cp_mape: float | None = mean(interp_cp_errs)
        interp_cp_max: float | None = max(interp_cp_errs)
    else:
        fixed_ct_mape = fixed_ct_max = None
        interp_ct_mape = interp_ct_max = None
        interp_cp_mape = interp_cp_max = None

    loo_summary = LooSummary(
        cal_index=idx,
        cal_rpm=cal.rpm,
        cal_ct=cal.ct,
        cal_cp=cal.cp,
        all_non_cal_count=len(non_cal_abs),
        all_non_cal_fixed_ct_mape_pct=all_non_cal_mape,
        low_end_fixed_ct_err_pct=point_results[0].fixed_ct_rel_err_pct,
        high_end_fixed_ct_err_pct=point_results[-1].fixed_ct_rel_err_pct,
        loo_count=len(loo_rows),
        fixed_ct_mape_pct=fixed_ct_mape,
        fixed_ct_max_ape_pct=fixed_ct_max,
        interp_ct_mape_pct=interp_ct_mape,
        interp_ct_max_ape_pct=interp_ct_max,
        interp_cp_mape_pct=interp_cp_mape,
        interp_cp_max_ape_pct=interp_cp_max,
        points=tuple(loo_rows),
    )

    return StaticPropAnalysis(
        version=MODEL_VERSION,
        dataset=dataset,
        diameter_m=d,
        air_density_kg_m3=rho,
        cal_index=idx,
        points=tuple(point_results),
        loo=loo_summary,
        assumptions=STATIC_PROP_ASSUMPTIONS,
    )


def sample_static_curves(
    analysis: StaticPropAnalysis,
    num_points: int = 120,
) -> dict[str, list[float]]:
    """
    在严格封闭区间 [rpm_min, rpm_max] 内采样插值曲线与平方律/固定 C_P 曲线，供绘图使用。
    绝不向区间外延伸。
    """
    ds = analysis.dataset
    n_samples = max(2, int(num_points))
    rpm_min = ds.rpm_min
    rpm_max = ds.rpm_max
    cal = ds.rows[analysis.cal_index]
    d = analysis.diameter_m
    rho = analysis.air_density_kg_m3

    rpms: list[float] = []
    t_interp: list[float] = []
    p_interp: list[float] = []
    t_sq: list[float] = []
    p_sq: list[float] = []

    step = (rpm_max - rpm_min) / float(n_samples - 1)
    for i in range(n_samples):
        r = rpm_max if i == n_samples - 1 else rpm_min + i * step
        ct_i, cp_i, _, _ = interpolate_ct_cp(ds, r)
        rpms.append(r)
        t_interp.append(compute_thrust_n(r, ct_i, d, rho))
        p_interp.append(compute_shaft_power_w(r, cp_i, d, rho))
        t_sq.append(compute_thrust_n(r, cal.ct, d, rho))
        p_sq.append(compute_shaft_power_w(r, cal.cp, d, rho))

    return {
        "rpm": rpms,
        "thrust_interp_n": t_interp,
        "power_interp_w": p_interp,
        "thrust_square_law_n": t_sq,
        "power_fixed_cp_w": p_sq,
    }
