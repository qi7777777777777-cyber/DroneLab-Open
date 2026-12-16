"""
Palm Quad Lab V1.2「理想悬停功率对比」纯离线动量理论计算内核（无 GUI 依赖）。

物理模型与教学边界（严格对齐 rotor-engineering-plan.md V1.2）：
- 隔离等载桨一维动量理论（致动盘理论，静态零来流悬停）：
    A1   = pi * D^2 / 4                      （单桨扫掠面积, m^2）
    A总  = N * A1 = N * pi * D^2 / 4         （总扫掠面积, m^2）
    T1   = T / N                             （单桨推力, N）
    DL   = T / A总                           （盘载荷, N/m^2）
    vi   = sqrt(T / (2 * rho * A总))         （理想诱导速度, m/s）
    P理想 = T * vi = T * sqrt(T / (2 * rho * A总))  （总理想悬停功率, W）
    P1   = P理想 / N                         （单桨理想悬停功率, W）
- 仅代表无粘、无型阻、无叶尖损失、无多桨干扰、无电机/电调损耗的理论下界，非实测功率。
- 零推力边界（T = 0 N）：单桨推力、盘载荷、诱导速度与理想功率均严格归零；
  理想力效 T/P 与功率比 P_A/P_B 在 0/0 处明确标为无定义（None），不返回 NaN/Inf。
- 拒绝无效输入：T < 0、rho <= 0、D <= 0、N 非正整数、空值、格式无效、非有限数或超范围值。
- 缺实测拉力系数 C_T 时，动量理论无法唯一确定转速 RPM，严格不推算/不显示猜测转速。
"""

from __future__ import annotations

from dataclasses import dataclass
import math

from rotor_calc import GF_TO_NEWTON, parse_optional_float

MODEL_VERSION: str = "V1.2"
MODEL_CATEGORY: str = "理论下界（一维动量理论 · 隔离等载桨，非实测）"
DATA_SOURCE_NOTE: str = "用户输入 SI 参数（默认海平面标准大气 ISA 15°C，ρ = 1.225 kg/m³）"
VALIDITY_RANGE_NOTE: str = (
    "适用区间：静态悬停（来流速度 V∞ = 0）、不可压缩定常空气（M << 1）、隔离等载旋翼；"
    "未计入桨叶型阻、叶尖损失、机架遮挡、多桨尾流干扰及电机/电调/电池损耗。"
)

# V1.2 默认教学对照示例
DEFAULT_TOTAL_THRUST_N: float = 100.0
DEFAULT_AIR_DENSITY_KG_M3: float = 1.225
DEFAULT_SCHEME_A_COUNT: int = 4
DEFAULT_SCHEME_A_DIAMETER_M: float = 0.5
DEFAULT_SCHEME_B_COUNT: int = 4
DEFAULT_SCHEME_B_DIAMETER_M: float = 1.0

# 滑杆推荐范围（输入框仍支持超出滑杆上限的合法精确数值）
THRUST_SLIDER_MAX_N: float = 200.0
DENSITY_SLIDER_MIN: float = 0.500
DENSITY_SLIDER_MAX: float = 1.500
ROTOR_COUNT_SLIDER_MIN: int = 1
ROTOR_COUNT_SLIDER_MAX: int = 12
DIAMETER_SLIDER_MIN_M: float = 0.04
DIAMETER_SLIDER_MAX_M: float = 2.00

NO_CT_RPM_NOTE: str = (
    "未提供实测拉力系数 C_T：动量理论只约束扫掠面积与诱导功率下界，无法唯一反推转速 (RPM)，"
    "故不显示猜测转速。真实转速需结合具体桨叶 C_T(RPM) 实测数据（计划 V1.3）。"
)

MOMENTUM_ASSUMPTIONS: tuple[str, ...] = (
    "隔离等载桨：N 副桨直径相同、各承担 T/N 推力，忽略多桨尾流干扰与机架遮挡。",
    "一维定常不可压缩滑流：空气密度 ρ 为常数，远场来流速度为 0（纯静态悬停）。",
    "理想功率下界：P理想 仅包含加速空气所需的最小诱导功率，不含桨叶型阻、叶尖损失与电机/电调损耗（实际电功率更高）。",
    "缺 C_T 不推唯一转速：相同推力与直径下，不同螺距/弦长/翼型的桨对应不同转速，不能仅由动量理论推出唯一 RPM。",
    "气动指标与结构强度分离：诱导速度或未来扩展的桨尖速度均不可直接等同于材料应力或安全结论。",
)

_MAX_SAFE_THRUST_N: float = 1e12
_MAX_SAFE_DENSITY: float = 1e9
_MAX_SAFE_DIAMETER_M: float = 1e6
_MIN_SAFE_POSITIVE: float = 1e-12
_MAX_SAFE_ROTOR_COUNT: int = 100_000


@dataclass(frozen=True)
class MomentumSchemeResult:
    """单个旋翼配置方案（方案 A 或方案 B）的理想悬停动量理论计算结果。"""

    scheme_id: str
    label: str

    rotor_count: int | None
    rotor_count_valid: bool
    rotor_count_error: str | None

    diameter_m: float | None
    diameter_valid: bool
    diameter_error: str | None

    single_disk_area_m2: float | None
    total_disk_area_m2: float | None
    thrust_per_rotor_n: float | None
    disk_loading_n_per_m2: float | None
    induced_velocity_mps: float | None
    ideal_power_w: float | None
    ideal_power_per_rotor_w: float | None
    power_loading_n_per_w: float | None
    power_loading_gf_per_w: float | None

    # 明确约束：无实测 CT 时恒为 None，绝不猜测唯一 RPM
    rpm_estimate: float | None
    rpm_unavailable_reason: str

    valid: bool
    status_code: str  # "OK" | "ZERO_THRUST" | "INVALID_INPUT"
    errors: tuple[str, ...]


@dataclass(frozen=True)
class MomentumCompareResult:
    """V1.2 双方案（方案 A vs 方案 B）理想悬停功率对比完整结果与元数据。"""

    version: str
    model_category: str
    data_source: str
    assumptions: tuple[str, ...]
    validity_range: str

    total_thrust_n: float | None
    thrust_valid: bool
    thrust_error: str | None

    air_density_kg_m3: float | None
    density_valid: bool
    density_error: str | None

    scheme_a: MomentumSchemeResult
    scheme_b: MomentumSchemeResult

    power_diff_b_minus_a_w: float | None
    power_ratio_a_over_b: float | None
    power_ratio_b_over_a: float | None
    power_change_pct_b_vs_a: float | None
    area_ratio_b_over_a: float | None
    disk_loading_ratio_a_over_b: float | None
    induced_vel_ratio_a_over_b: float | None

    solve_status_code: str  # "OK" | "ZERO_THRUST" | "PARTIAL_INVALID" | "INVALID_INPUT"
    solve_status_text: str
    comparison_summary_text: str
    no_ct_rpm_note: str
    warnings: tuple[str, ...]


def parse_positive_int(raw: str | int | float | None) -> tuple[int | None, str | None]:
    """严格解析正整数桨数 N：拒绝空值、小数、零、负数、布尔值与超范围值。"""
    if raw is None:
        return None, "缺数据"
    if isinstance(raw, bool):
        return None, "必须为正整数"
    if isinstance(raw, int):
        if raw <= 0:
            return None, "必须为正整数（≥ 1）"
        if raw > _MAX_SAFE_ROTOR_COUNT:
            return None, f"超出允许范围（≤ {_MAX_SAFE_ROTOR_COUNT}）"
        return raw, None
    if isinstance(raw, float):
        if not math.isfinite(raw):
            return None, "非有限数值"
        return None, "必须为正整数（不能输入小数）"

    text = str(raw).strip()
    if not text:
        return None, "缺数据"

    # 先判断是否为非有限或明显浮点格式
    low = text.lower()
    if low in ("nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"):
        return None, "非有限数值"

    try:
        val = int(text)
    except ValueError:
        # 尝试分辨小数与纯非法字符
        try:
            fval = float(text)
        except ValueError:
            return None, "格式无效（须为正整数）"
        if not math.isfinite(fval):
            return None, "非有限数值"
        return None, "必须为正整数（不能输入小数）"

    if val <= 0:
        return None, "必须为正整数（≥ 1）"
    if val > _MAX_SAFE_ROTOR_COUNT:
        return None, f"超出允许范围（≤ {_MAX_SAFE_ROTOR_COUNT}）"
    return val, None


def _validate_thrust(
    raw_thrust: float | None, err_hint: str | None = None
) -> tuple[float | None, str | None]:
    if err_hint:
        return None, err_hint
    if raw_thrust is None:
        return None, "缺数据"
    if isinstance(raw_thrust, bool):
        return None, "格式无效"
    val = float(raw_thrust)
    if not math.isfinite(val):
        return None, "非有限数值"
    if val < 0.0:
        return None, "不能为负数"
    if val > _MAX_SAFE_THRUST_N:
        return None, "超出计算范围"
    if 0.0 < val < _MIN_SAFE_POSITIVE:
        return None, "数值过小（超出计算下限）"
    return val, None


def _validate_positive_float(
    raw_val: float | None,
    *,
    max_val: float,
    err_hint: str | None = None,
) -> tuple[float | None, str | None]:
    if err_hint:
        return None, err_hint
    if raw_val is None:
        return None, "缺数据"
    if isinstance(raw_val, bool):
        return None, "格式无效"
    val = float(raw_val)
    if not math.isfinite(val):
        return None, "非有限数值"
    if val <= 0.0:
        return None, "必须大于 0"
    if val < _MIN_SAFE_POSITIVE or val > max_val:
        return None, "超出计算范围"
    return val, None


def compute_total_disk_area_m2(rotor_count: int, diameter_m: float) -> float:
    """总扫掠面积 A总 = N * pi * D^2 / 4 (m^2)。"""
    n_val, n_err = parse_positive_int(rotor_count)
    if n_err or n_val is None:
        raise ValueError(f"桨数无效：{n_err}")
    d_val, d_err = _validate_positive_float(diameter_m, max_val=_MAX_SAFE_DIAMETER_M)
    if d_err or d_val is None:
        raise ValueError(f"桨径无效：{d_err}")
    return n_val * math.pi * d_val * d_val * 0.25


def compute_ideal_hover_power_w(
    total_thrust_n: float,
    rotor_count: int,
    diameter_m: float,
    air_density_kg_m3: float = DEFAULT_AIR_DENSITY_KG_M3,
) -> float:
    """隔离等载桨总理想悬停功率：P理想 = T * sqrt(T / (2 * rho * A总)) (W)。"""
    t_val, t_err = _validate_thrust(total_thrust_n)
    if t_err or t_val is None:
        raise ValueError(f"总推力无效：{t_err}")
    rho_val, rho_err = _validate_positive_float(air_density_kg_m3, max_val=_MAX_SAFE_DENSITY)
    if rho_err or rho_val is None:
        raise ValueError(f"空气密度无效：{rho_err}")
    area_total = compute_total_disk_area_m2(rotor_count, diameter_m)
    if t_val == 0.0:
        return 0.0
    vi = math.sqrt(t_val / (2.0 * rho_val * area_total))
    power = t_val * vi
    if not math.isfinite(power):
        raise ValueError("计算结果超出有限范围")
    return power


def evaluate_momentum_scheme(
    scheme_id: str,
    label: str,
    *,
    total_thrust_n: float | None,
    air_density_kg_m3: float | None,
    rotor_count: int | str | float | None,
    diameter_m: float | None,
    thrust_error: str | None = None,
    density_error: str | None = None,
    rotor_count_error: str | None = None,
    diameter_error: str | None = None,
) -> MomentumSchemeResult:
    """计算单个旋翼方案的扫掠面积、盘载荷、诱导速度与理想悬停功率。"""
    errors: list[str] = []

    clean_t, t_err = _validate_thrust(total_thrust_n, thrust_error)
    clean_rho, rho_err = _validate_positive_float(
        air_density_kg_m3, max_val=_MAX_SAFE_DENSITY, err_hint=density_error
    )

    if rotor_count_error:
        clean_n, n_err = None, rotor_count_error
    else:
        clean_n, n_err = parse_positive_int(rotor_count)

    clean_d, d_err = _validate_positive_float(
        diameter_m, max_val=_MAX_SAFE_DIAMETER_M, err_hint=diameter_error
    )

    if t_err:
        errors.append(f"总推力 T：{t_err}")
    if rho_err:
        errors.append(f"空气密度 ρ：{rho_err}")
    if n_err:
        errors.append(f"{label}桨数 N：{n_err}")
    if d_err:
        errors.append(f"{label}直径 D：{d_err}")

    single_area: float | None = (
        math.pi * clean_d * clean_d * 0.25 if clean_d is not None else None
    )
    total_area: float | None = (
        clean_n * single_area if (clean_n is not None and single_area is not None) else None
    )
    thrust_per_rotor: float | None = (
        clean_t / clean_n if (clean_t is not None and clean_n is not None) else None
    )

    disk_loading: float | None = None
    induced_v: float | None = None
    ideal_p: float | None = None
    ideal_p_per_rotor: float | None = None
    power_loading_n_w: float | None = None
    power_loading_gf_w: float | None = None
    valid = False
    status_code = "INVALID_INPUT"

    if clean_t is not None and clean_rho is not None and clean_n is not None and total_area is not None:
        if clean_t == 0.0:
            disk_loading = 0.0
            induced_v = 0.0
            ideal_p = 0.0
            ideal_p_per_rotor = 0.0
            power_loading_n_w = None
            power_loading_gf_w = None
            valid = True
            status_code = "ZERO_THRUST"
        else:
            dl = clean_t / total_area
            vi = math.sqrt(clean_t / (2.0 * clean_rho * total_area))
            p_tot = clean_t * vi
            p_one = p_tot / clean_n
            pl_n_w = clean_t / p_tot if p_tot > 0.0 else None
            pl_gf_w = (pl_n_w / GF_TO_NEWTON) if pl_n_w is not None else None
            if all(
                math.isfinite(x)
                for x in (dl, vi, p_tot, p_one)
            ):
                disk_loading = dl
                induced_v = vi
                ideal_p = p_tot
                ideal_p_per_rotor = p_one
                power_loading_n_w = pl_n_w if (pl_n_w is not None and math.isfinite(pl_n_w)) else None
                power_loading_gf_w = pl_gf_w if (pl_gf_w is not None and math.isfinite(pl_gf_w)) else None
                valid = True
                status_code = "OK"
            else:
                errors.append(f"{label}计算结果超出有限数值范围")

    return MomentumSchemeResult(
        scheme_id=scheme_id,
        label=label,
        rotor_count=clean_n,
        rotor_count_valid=(clean_n is not None),
        rotor_count_error=n_err,
        diameter_m=clean_d,
        diameter_valid=(clean_d is not None),
        diameter_error=d_err,
        single_disk_area_m2=single_area,
        total_disk_area_m2=total_area,
        thrust_per_rotor_n=thrust_per_rotor,
        disk_loading_n_per_m2=disk_loading,
        induced_velocity_mps=induced_v,
        ideal_power_w=ideal_p,
        ideal_power_per_rotor_w=ideal_p_per_rotor,
        power_loading_n_per_w=power_loading_n_w,
        power_loading_gf_per_w=power_loading_gf_w,
        rpm_estimate=None,
        rpm_unavailable_reason="缺实测 C_T（动量理论不唯一确定转速）",
        valid=valid,
        status_code=status_code,
        errors=tuple(errors),
    )


def evaluate_momentum_comparison(
    total_thrust_n: float | None = DEFAULT_TOTAL_THRUST_N,
    air_density_kg_m3: float | None = DEFAULT_AIR_DENSITY_KG_M3,
    *,
    scheme_a_count: int | str | float | None = DEFAULT_SCHEME_A_COUNT,
    scheme_a_diameter_m: float | None = DEFAULT_SCHEME_A_DIAMETER_M,
    scheme_b_count: int | str | float | None = DEFAULT_SCHEME_B_COUNT,
    scheme_b_diameter_m: float | None = DEFAULT_SCHEME_B_DIAMETER_M,
    thrust_error: str | None = None,
    density_error: str | None = None,
    scheme_a_count_error: str | None = None,
    scheme_a_diameter_error: str | None = None,
    scheme_b_count_error: str | None = None,
    scheme_b_diameter_error: str | None = None,
) -> MomentumCompareResult:
    """执行 V1.2 双方案（方案 A vs 方案 B）理想悬停功率完整对比与边界诊断。"""
    clean_t, t_err = _validate_thrust(total_thrust_n, thrust_error)
    clean_rho, rho_err = _validate_positive_float(
        air_density_kg_m3, max_val=_MAX_SAFE_DENSITY, err_hint=density_error
    )

    scheme_a = evaluate_momentum_scheme(
        "A",
        "方案 A",
        total_thrust_n=clean_t,
        air_density_kg_m3=clean_rho,
        rotor_count=scheme_a_count,
        diameter_m=scheme_a_diameter_m,
        thrust_error=t_err,
        density_error=rho_err,
        rotor_count_error=scheme_a_count_error,
        diameter_error=scheme_a_diameter_error,
    )
    scheme_b = evaluate_momentum_scheme(
        "B",
        "方案 B",
        total_thrust_n=clean_t,
        air_density_kg_m3=clean_rho,
        rotor_count=scheme_b_count,
        diameter_m=scheme_b_diameter_m,
        thrust_error=t_err,
        density_error=rho_err,
        rotor_count_error=scheme_b_count_error,
        diameter_error=scheme_b_diameter_error,
    )

    warnings: list[str] = []
    if t_err:
        warnings.append(f"共享总推力 T 无效（{t_err}），双方案暂停计算理想功率。")
    if rho_err:
        warnings.append(f"共享空气密度 ρ 无效（{rho_err}），双方案暂停计算理想功率。")
    if scheme_a.rotor_count_error:
        warnings.append(f"方案 A 桨数 N 无效（{scheme_a.rotor_count_error}）。")
    if scheme_a.diameter_error:
        warnings.append(f"方案 A 直径 D 无效（{scheme_a.diameter_error}）。")
    if scheme_b.rotor_count_error:
        warnings.append(f"方案 B 桨数 N 无效（{scheme_b.rotor_count_error}）。")
    if scheme_b.diameter_error:
        warnings.append(f"方案 B 直径 D 无效（{scheme_b.diameter_error}）。")

    area_ratio_b_over_a: float | None = None
    if (
        scheme_a.total_disk_area_m2 is not None
        and scheme_b.total_disk_area_m2 is not None
        and scheme_a.total_disk_area_m2 > 0.0
    ):
        area_ratio_b_over_a = scheme_b.total_disk_area_m2 / scheme_a.total_disk_area_m2

    power_diff: float | None = None
    power_ratio_a_over_b: float | None = None
    power_ratio_b_over_a: float | None = None
    power_change_pct: float | None = None
    dl_ratio_a_over_b: float | None = None
    vi_ratio_a_over_b: float | None = None

    if scheme_a.valid and scheme_b.valid:
        assert scheme_a.ideal_power_w is not None and scheme_b.ideal_power_w is not None
        power_diff = scheme_b.ideal_power_w - scheme_a.ideal_power_w
        if scheme_a.status_code == "ZERO_THRUST":
            solve_status_code = "ZERO_THRUST"
            solve_status_text = "零推力边界（T = 0 N）：诱导速度与理想功率均归零，功率比值无定义"
            comparison_summary_text = (
                f"当前总推力为 0 N，方案 A 与方案 B 理想悬停功率均为 0.0 W（功率差 0.0 W，0/0 比值无定义）；"
                f"方案 B 总扫掠面积为方案 A 的 {area_ratio_b_over_a:.2f} 倍。"
                if area_ratio_b_over_a is not None
                else "当前总推力为 0 N，双方案理想悬停功率均归零。"
            )
            warnings.append("零推力边界：T = 0 N 时，诱导速度与理想功率归零，力效 (T/P) 与功率比 (P_A/P_B) 无定义。")
        else:
            solve_status_code = "OK"
            solve_status_text = "求解成功 · 理论下界对比有效（纯动量理论，不含真实损耗，缺 C_T 不推转速）"
            power_ratio_a_over_b = scheme_a.ideal_power_w / scheme_b.ideal_power_w
            power_ratio_b_over_a = scheme_b.ideal_power_w / scheme_a.ideal_power_w
            power_change_pct = (power_diff / scheme_a.ideal_power_w) * 100.0
            if (
                scheme_a.disk_loading_n_per_m2 is not None
                and scheme_b.disk_loading_n_per_m2 is not None
                and scheme_b.disk_loading_n_per_m2 > 0.0
            ):
                dl_ratio_a_over_b = scheme_a.disk_loading_n_per_m2 / scheme_b.disk_loading_n_per_m2
            if (
                scheme_a.induced_velocity_mps is not None
                and scheme_b.induced_velocity_mps is not None
                and scheme_b.induced_velocity_mps > 0.0
            ):
                vi_ratio_a_over_b = scheme_a.induced_velocity_mps / scheme_b.induced_velocity_mps

            if abs(power_diff) <= 1e-6:
                comparison_summary_text = (
                    f"方案 A 与方案 B 总扫掠面积相同（A总 = {scheme_a.total_disk_area_m2:.4f} m²），"
                    f"理想悬停功率完全相等（{scheme_a.ideal_power_w:.1f} W，比值 P_A / P_B = 1.000）。"
                )
            elif power_diff < 0.0:
                comparison_summary_text = (
                    f"相同 {clean_t:g} N 总推力下，方案 B 理想功率比方案 A 低 "
                    f"{abs(power_diff):.1f} W（节省 {abs(power_change_pct):.1f}%），"
                    f"功率比 P_A / P_B = {power_ratio_a_over_b:.3f}（扫掠面积 B/A = {area_ratio_b_over_a:.2f}×）。"
                )
            else:
                comparison_summary_text = (
                    f"相同 {clean_t:g} N 总推力下，方案 B 理想功率比方案 A 高 "
                    f"{abs(power_diff):.1f} W（增加 {abs(power_change_pct):.1f}%），"
                    f"功率比 P_A / P_B = {power_ratio_a_over_b:.3f}（扫掠面积 B/A = {area_ratio_b_over_a:.2f}×）。"
                )
    elif scheme_a.valid or scheme_b.valid:
        solve_status_code = "PARTIAL_INVALID"
        bad_name = "方案 B" if scheme_a.valid else "方案 A"
        solve_status_text = f"部分输入无效（{bad_name}参数待修正，双方案对比暂不可算）"
        comparison_summary_text = f"{bad_name}存在无效参数，已拒绝计算该方案及双方案差异。"
    else:
        solve_status_code = "INVALID_INPUT"
        solve_status_text = "输入无效（请修正标红项后重新计算）"
        comparison_summary_text = "共享参数或双方案输入无效，已拒绝计算。"

    return MomentumCompareResult(
        version=MODEL_VERSION,
        model_category=MODEL_CATEGORY,
        data_source=DATA_SOURCE_NOTE,
        assumptions=MOMENTUM_ASSUMPTIONS,
        validity_range=VALIDITY_RANGE_NOTE,
        total_thrust_n=clean_t,
        thrust_valid=(clean_t is not None),
        thrust_error=t_err,
        air_density_kg_m3=clean_rho,
        density_valid=(clean_rho is not None),
        density_error=rho_err,
        scheme_a=scheme_a,
        scheme_b=scheme_b,
        power_diff_b_minus_a_w=power_diff,
        power_ratio_a_over_b=power_ratio_a_over_b,
        power_ratio_b_over_a=power_ratio_b_over_a,
        power_change_pct_b_vs_a=power_change_pct,
        area_ratio_b_over_a=area_ratio_b_over_a,
        disk_loading_ratio_a_over_b=dl_ratio_a_over_b,
        induced_vel_ratio_a_over_b=vi_ratio_a_over_b,
        solve_status_code=solve_status_code,
        solve_status_text=solve_status_text,
        comparison_summary_text=comparison_summary_text,
        no_ct_rpm_note=NO_CT_RPM_NOTE,
        warnings=tuple(warnings),
    )


def evaluate_momentum_from_texts(
    thrust_text: str,
    density_text: str,
    count_a_text: str,
    diam_a_text: str,
    count_b_text: str,
    diam_b_text: str,
) -> MomentumCompareResult:
    """便捷封装：直接从 6 个文本输入解析并评估 V1.2 双方案对比。"""
    t_val, t_err = parse_optional_float(thrust_text)
    rho_val, rho_err = parse_optional_float(density_text)
    na_val, na_err = parse_positive_int(count_a_text)
    da_val, da_err = parse_optional_float(diam_a_text)
    nb_val, nb_err = parse_positive_int(count_b_text)
    db_val, db_err = parse_optional_float(diam_b_text)
    return evaluate_momentum_comparison(
        total_thrust_n=t_val,
        air_density_kg_m3=rho_val,
        scheme_a_count=na_val,
        scheme_a_diameter_m=da_val,
        scheme_b_count=nb_val,
        scheme_b_diameter_m=db_val,
        thrust_error=t_err,
        density_error=rho_err,
        scheme_a_count_error=na_err,
        scheme_a_diameter_error=da_err,
        scheme_b_count_error=nb_err,
        scheme_b_diameter_error=db_err,
    )


def sample_power_vs_diameter_curve(
    total_thrust_n: float,
    rotor_count: int,
    air_density_kg_m3: float,
    d_min: float,
    d_max: float,
    num_points: int = 80,
) -> list[tuple[float, float]]:
    """采样 P理想(D) 连续曲线点列，供离线可视化画布绘制。"""
    if num_points < 2 or d_min <= 0.0 or d_max <= d_min:
        return []
    t_val, t_err = _validate_thrust(total_thrust_n)
    rho_val, rho_err = _validate_positive_float(air_density_kg_m3, max_val=_MAX_SAFE_DENSITY)
    n_val, n_err = parse_positive_int(rotor_count)
    if t_err or rho_err or n_err or t_val is None or rho_val is None or n_val is None:
        return []

    pts: list[tuple[float, float]] = []
    step = (d_max - d_min) / float(num_points - 1)
    for i in range(num_points):
        d = d_max if i == num_points - 1 else d_min + i * step
        p = compute_ideal_hover_power_w(t_val, n_val, d, rho_val)
        pts.append((d, p))
    return pts


def _fmt_si(val: float | None, digits: int = 4) -> str:
    if val is None:
        return "—"
    if val == 0.0:
        return "0"
    if abs(val) >= 1000.0 or abs(val) < 1e-3:
        return f"{val:.{digits}g}"
    return f"{val:.{digits}f}".rstrip("0").rstrip(".")


def build_formula_breakdown_text(res: MomentumCompareResult) -> str:
    """生成可展开教学文本：包含版本、SI 输入、核心公式、当前数值代入、单位与模型假设。"""
    lines: list[str] = [
        f"【案例元信息】版本：{res.version} ｜ 类型：{res.model_category}",
        f"【求解状态】{res.solve_status_text}",
        f"【数据来源】{res.data_source}",
        f"【共享 SI 输入】总推力 T = {_fmt_si(res.total_thrust_n)} N ｜ 空气密度 ρ = {_fmt_si(res.air_density_kg_m3)} kg/m³",
        "",
        "【核心公式（隔离等载桨 · 动量理论）】",
        "  1) 总扫掠面积：A总 = N × (π D² / 4)        [单位：m²]",
        "  2) 盘载荷：    DL  = T / A总               [单位：N/m² = Pa]",
        "  3) 诱导速度：  vi  = √( T / (2 ρ A总) )    [单位：m/s]",
        "  4) 理想功率：  P理想 = T × vi = T × √( T / (2 ρ A总) )   [单位：W]",
        "  5) 双方案比值：P_A / P_B = √( A总,B / A总,A ) = (D_B / D_A) × √(N_B / N_A)  （相同 T、ρ 且 T > 0）",
        "",
        "【当前数值代入】",
    ]

    for sc in (res.scheme_a, res.scheme_b):
        if sc.valid and res.total_thrust_n is not None and res.air_density_kg_m3 is not None:
            assert (
                sc.rotor_count is not None
                and sc.diameter_m is not None
                and sc.total_disk_area_m2 is not None
                and sc.disk_loading_n_per_m2 is not None
                and sc.induced_velocity_mps is not None
                and sc.ideal_power_w is not None
                and sc.ideal_power_per_rotor_w is not None
            )
            lines.append(
                f"  • {sc.label}（N = {sc.rotor_count} 桨，D = {_fmt_si(sc.diameter_m)} m）："
            )
            lines.append(
                f"      A总 = {sc.rotor_count} × π × ({_fmt_si(sc.diameter_m)})² / 4 = {sc.total_disk_area_m2:.6f} m²"
            )
            if sc.status_code == "ZERO_THRUST":
                lines.append(
                    "      T = 0 N → DL = 0 N/m²，vi = 0 m/s，P理想 = 0 W（单桨 0 W），理想力效 T/P 无定义"
                )
            else:
                lines.append(
                    f"      DL  = {_fmt_si(res.total_thrust_n)} / {sc.total_disk_area_m2:.6f} = {sc.disk_loading_n_per_m2:.3f} N/m²"
                )
                lines.append(
                    f"      vi  = √( {_fmt_si(res.total_thrust_n)} / (2 × {_fmt_si(res.air_density_kg_m3)} × {sc.total_disk_area_m2:.6f}) ) = {sc.induced_velocity_mps:.4f} m/s"
                )
                lines.append(
                    f"      P理想 = {_fmt_si(res.total_thrust_n)} × {sc.induced_velocity_mps:.4f} = {sc.ideal_power_w:.2f} W（单桨 {sc.ideal_power_per_rotor_w:.2f} W）"
                )
            lines.append(f"      转速 RPM：—（{sc.rpm_unavailable_reason}）")
        else:
            err_msg = "；".join(sc.errors) if sc.errors else "参数不完整"
            lines.append(f"  • {sc.label}：输入无效（{err_msg}），未执行代入计算。")

    if res.power_ratio_a_over_b is not None and res.power_diff_b_minus_a_w is not None:
        lines.append(
            f"  • 双方案对比：ΔP (B−A) = {res.power_diff_b_minus_a_w:+.2f} W，"
            f"未取整功率比 P_A / P_B = {res.power_ratio_a_over_b:.6f}（P_B / P_A = {res.power_ratio_b_over_a:.6f}）"
        )
    elif res.solve_status_code == "ZERO_THRUST":
        lines.append("  • 双方案对比：T = 0 N 时 ΔP = 0.00 W，功率比 P_A / P_B 为 0/0 无定义。")

    lines.append("")
    lines.append("【模型假设与边界说明】")
    for idx, item in enumerate(res.assumptions, start=1):
        lines.append(f"  {idx}. {item}")
    lines.append(f"【适用区间】{res.validity_range}")
    return "\n".join(lines)
