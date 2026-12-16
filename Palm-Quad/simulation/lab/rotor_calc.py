"""
Palm Quad Lab V1.1「旋翼计算」纯离线教学计算内核（无 GUI 依赖）。

物理与教学边界说明：
- 纯软件静态简化教学模型：T = Tref * (RPM / RPMref)^2，四桨完全相同、直驱假设（电机转速 = 桨转速）。
- 输入为带桨转速 (RPM)，并非油门百分比或 PWM 占空比。
- 默认参考点与质量均为整齐的虚拟教学假设（RPMref=10000 RPM, Tref=10.0 gf, 质量=40.0 g），
  明确标注【非 8520+48mm 实测】，不作为硬件选型依据，不接任何硬件或修改固件。
- 明确处理缺数据、负数、非有限数、零转速、零质量（推重比无定义）等全部边界情况。
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

STANDARD_GRAVITY_MPS2: float = 9.80665
GF_TO_NEWTON: float = STANDARD_GRAVITY_MPS2 / 1000.0

# 整齐的虚拟教学默认假设（非 8520+48mm 实测）
DEFAULT_REF_RPM: float = 10000.0
DEFAULT_REF_THRUST_GF: float = 10.0
DEFAULT_MASS_G: float = 40.0
DEFAULT_ROTOR_RPMS: tuple[float, float, float, float] = (
    10000.0,
    10000.0,
    10000.0,
    10000.0,
)
ROTOR_SLIDER_MAX_RPM: int = 30000

ROTOR_SPECS: tuple[tuple[str, str, str], ...] = (
    ("M1", "前右 (FR)", "CCW"),
    ("M2", "后右 (RR)", "CW"),
    ("M3", "后左 (RL)", "CCW"),
    ("M4", "前左 (FL)", "CW"),
)

VIRTUAL_ASSUMPTION_BANNER: str = (
    "教学假设 · 非 8520+48mm 实测。直驱时电机与桨同速。RPM 是带桨转速（每分钟转数），gf 是克力。"
)

STABILITY_NOTE_TEXT: str = (
    "试一试：把 M1 转速减半，观察它的推力还剩多少。再点「对齐均分悬停」比较。\n"
    "即使四桨推力相同、总推力等于重力，也不能保证姿态稳定。这里仅计算水平静止时的竖直受力。"
)


@dataclass(frozen=True)
class RotorCalculation:
    """单个旋翼的计算结果。"""

    rotor_id: str
    position_label: str
    spin_dir: str
    rpm: float | None
    rpm_valid: bool
    rpm_error: str | None
    thrust_gf: float | None
    thrust_n: float | None


@dataclass(frozen=True)
class QuadRotorResult:
    """四轴旋翼静态推力与重力对比的完整计算结果。"""

    rotors: tuple[RotorCalculation, ...]
    ref_rpm: float | None
    ref_thrust_gf: float | None
    reference_valid: bool
    reference_error: str | None
    k_t_gf_per_rpm2: float | None

    mass_g: float | None
    mass_valid: bool
    mass_error: str | None
    weight_gf: float | None
    weight_n: float | None

    total_thrust_gf: float | None
    total_thrust_n: float | None
    thrust_minus_weight_gf: float | None
    thrust_minus_weight_n: float | None
    twr: float | None
    twr_undefined_reason: str | None

    hover_thrust_per_rotor_gf: float | None
    hover_thrust_per_rotor_n: float | None
    hover_rpm_per_rotor: float | None

    min_rpm: float | None
    max_rpm: float | None
    rpm_spread: float | None
    min_thrust_gf: float | None
    max_thrust_gf: float | None
    thrust_spread_gf: float | None
    rotors_equal: bool | None

    balance_status_code: str
    balance_status_text: str
    warnings: tuple[str, ...]


def _safe_number(value: float) -> bool:
    # Leave room for squared ratios and further division without float overflow or underflow.
    return not isinstance(value, bool) and (value == 0 or 1e-30 <= abs(value) <= 1e30)


def parse_optional_float(raw: str | float | int | None) -> tuple[float | None, str | None]:
    """将用户输入安全解析为有限浮点数，明确区分缺数据与格式无效。"""
    if raw is None:
        return None, "缺数据"
    if isinstance(raw, bool):
        return None, "格式无效"
    if isinstance(raw, (int, float)):
        try:
            val = float(raw)
        except OverflowError:
            return None, "超出计算范围"
        if not math.isfinite(val):
            return None, "非有限数值"
        return val, None

    text = str(raw).strip()
    if not text:
        return None, "缺数据"
    try:
        val = float(text)
    except ValueError:
        return None, "格式无效"
    if not math.isfinite(val):
        return None, "非有限数值"
    return val, None


def compute_single_rotor_thrust_gf(
    rpm: float,
    ref_rpm: float,
    ref_thrust_gf: float,
) -> float:
    """静态二次推力公式：T = Tref * (RPM / RPMref)^2。"""
    if not all(map(_safe_number, (rpm, ref_rpm, ref_thrust_gf))):
        raise ValueError("输入必须为计算范围内的有限数值")
    if ref_rpm <= 0.0:
        raise ValueError("参考转速 RPMref 必须大于 0")
    if ref_thrust_gf <= 0.0:
        raise ValueError("参考推力 Tref 必须大于 0")
    if rpm < 0.0:
        raise ValueError("转速 RPM 不能为负数")
    ratio = rpm / ref_rpm
    return ref_thrust_gf * ratio * ratio


def compute_hover_rpm_per_rotor(
    hover_thrust_per_rotor_gf: float,
    ref_rpm: float,
    ref_thrust_gf: float,
) -> float:
    """根据四桨均分单桨所需推力反推参考转速：RPM = RPMref * sqrt(T_req / Tref)。"""
    if not all(map(_safe_number, (hover_thrust_per_rotor_gf, ref_rpm, ref_thrust_gf))):
        raise ValueError("输入必须为计算范围内的有限数值")
    if ref_rpm <= 0.0:
        raise ValueError("参考转速 RPMref 必须大于 0")
    if ref_thrust_gf <= 0.0:
        raise ValueError("参考推力 Tref 必须大于 0")
    if hover_thrust_per_rotor_gf < 0.0:
        raise ValueError("单桨所需推力不能为负数")
    if hover_thrust_per_rotor_gf == 0.0:
        return 0.0
    return ref_rpm * math.sqrt(hover_thrust_per_rotor_gf / ref_thrust_gf)


def evaluate_quad_rotors(
    rotor_rpms: Sequence[float | None],
    ref_rpm: float | None = DEFAULT_REF_RPM,
    ref_thrust_gf: float | None = DEFAULT_REF_THRUST_GF,
    mass_g: float | None = DEFAULT_MASS_G,
    *,
    rpm_errors: Sequence[str | None] | None = None,
    ref_rpm_error: str | None = None,
    ref_thrust_error: str | None = None,
    mass_error: str | None = None,
) -> QuadRotorResult:
    """执行四轴旋翼静态推力与重力平衡完整计算，并输出全部边界诊断信息。"""
    if len(rotor_rpms) != 4:
        raise ValueError(f"必须提供 4 个旋翼转速，当前收到 {len(rotor_rpms)} 个")
    if rpm_errors is not None and len(rpm_errors) != 4:
        raise ValueError(f"rpm_errors 长度必须为 4，当前收到 {len(rpm_errors)}")

    warnings: list[str] = []

    # 1. 校验参考点 (RPMref, Tref)
    ref_err_parts: list[str] = []
    clean_ref_rpm: float | None = None
    if ref_rpm_error:
        ref_err_parts.append(f"RPMref {ref_rpm_error}")
    elif ref_rpm is None:
        ref_err_parts.append("RPMref 缺数据")
    elif not _safe_number(ref_rpm):
        ref_err_parts.append("RPMref 非有限数值或超出计算范围")
    elif ref_rpm <= 0.0:
        ref_err_parts.append("RPMref 必须大于 0")
    else:
        clean_ref_rpm = float(ref_rpm)

    clean_ref_thrust: float | None = None
    if ref_thrust_error:
        ref_err_parts.append(f"Tref {ref_thrust_error}")
    elif ref_thrust_gf is None:
        ref_err_parts.append("Tref 缺数据")
    elif not _safe_number(ref_thrust_gf):
        ref_err_parts.append("Tref 非有限数值或超出计算范围")
    elif ref_thrust_gf <= 0.0:
        ref_err_parts.append("Tref 必须大于 0")
    else:
        clean_ref_thrust = float(ref_thrust_gf)

    reference_valid = (clean_ref_rpm is not None) and (clean_ref_thrust is not None)
    reference_error = "；".join(ref_err_parts) if ref_err_parts else None
    k_t = (
        clean_ref_thrust / (clean_ref_rpm * clean_ref_rpm)
        if reference_valid and clean_ref_rpm is not None and clean_ref_thrust is not None
        else None
    )
    if reference_error:
        warnings.append(f"参考点边界：{reference_error}，无法换算各桨推力与参考悬停转速。")

    # 2. 校验整机质量并计算重力、四桨均分单桨需求
    clean_mass_g: float | None = None
    final_mass_error: str | None = None
    if mass_error:
        final_mass_error = f"整机质量 {mass_error}"
    elif mass_g is None:
        final_mass_error = "整机质量 缺数据"
    elif not _safe_number(mass_g) or 0 < mass_g < 4e-30:
        final_mass_error = "整机质量 非有限数值或超出计算范围"
    elif mass_g < 0.0:
        final_mass_error = "整机质量 不能为负数"
    else:
        clean_mass_g = float(mass_g)

    mass_valid = clean_mass_g is not None
    weight_gf: float | None = clean_mass_g if mass_valid else None
    weight_n: float | None = (
        clean_mass_g * GF_TO_NEWTON if clean_mass_g is not None else None
    )
    hover_thrust_per_rotor_gf: float | None = (
        weight_gf / 4.0 if weight_gf is not None else None
    )
    hover_thrust_per_rotor_n: float | None = (
        weight_n / 4.0 if weight_n is not None else None
    )
    hover_rpm_per_rotor: float | None = (
        compute_hover_rpm_per_rotor(
            hover_thrust_per_rotor_gf, clean_ref_rpm, clean_ref_thrust
        )
        if (
            hover_thrust_per_rotor_gf is not None
            and reference_valid
            and clean_ref_rpm is not None
            and clean_ref_thrust is not None
        )
        else None
    )
    if final_mass_error:
        warnings.append(f"质量边界：{final_mass_error}，无法计算重力、推重比与均分需求。")

    # 3. 逐桨校验转速并计算单桨推力
    rotor_results: list[RotorCalculation] = []
    invalid_rotor_msgs: list[str] = []
    for idx, (rid, pos_label, spin_dir) in enumerate(ROTOR_SPECS):
        raw_rpm = rotor_rpms[idx]
        err_hint = rpm_errors[idx] if rpm_errors is not None else None

        clean_rpm: float | None = None
        r_err: str | None = None
        if err_hint:
            r_err = err_hint
        elif raw_rpm is None:
            r_err = "缺数据"
        elif not _safe_number(raw_rpm):
            r_err = "非有限数值或超出计算范围"
        elif raw_rpm < 0.0:
            r_err = "不能为负"
        else:
            clean_rpm = float(raw_rpm)

        rpm_valid = clean_rpm is not None
        if not rpm_valid:
            invalid_rotor_msgs.append(f"{rid}({r_err})")

        if (
            rpm_valid
            and reference_valid
            and clean_rpm is not None
            and clean_ref_rpm is not None
            and clean_ref_thrust is not None
        ):
            t_gf = compute_single_rotor_thrust_gf(
                clean_rpm, clean_ref_rpm, clean_ref_thrust
            )
            t_n = t_gf * GF_TO_NEWTON
        else:
            t_gf = None
            t_n = None

        rotor_results.append(
            RotorCalculation(
                rotor_id=rid,
                position_label=pos_label,
                spin_dir=spin_dir,
                rpm=clean_rpm,
                rpm_valid=rpm_valid,
                rpm_error=r_err,
                thrust_gf=t_gf,
                thrust_n=t_n,
            )
        )

    if invalid_rotor_msgs:
        warnings.append(
            f"转速边界：{', '.join(invalid_rotor_msgs)}；缺数据时不静默补零，总推力暂停汇总。"
        )

    # 4. 汇总四桨推力与转速离散度
    all_rpms_valid = all(r.rpm_valid and r.rpm is not None for r in rotor_results)
    all_thrusts_valid = all(r.thrust_gf is not None for r in rotor_results)

    if all_rpms_valid:
        rpm_vals = [float(r.rpm) for r in rotor_results if r.rpm is not None]
        min_rpm: float | None = min(rpm_vals)
        max_rpm: float | None = max(rpm_vals)
        rpm_spread: float | None = max_rpm - min_rpm
        rotors_equal: bool | None = rpm_spread <= 1e-6
    else:
        min_rpm = None
        max_rpm = None
        rpm_spread = None
        rotors_equal = None

    if all_thrusts_valid:
        thrust_vals = [float(r.thrust_gf) for r in rotor_results if r.thrust_gf is not None]
        total_thrust_gf: float | None = sum(thrust_vals)
        total_thrust_n: float | None = total_thrust_gf * GF_TO_NEWTON
        min_thrust_gf: float | None = min(thrust_vals)
        max_thrust_gf: float | None = max(thrust_vals)
        thrust_spread_gf: float | None = max_thrust_gf - min_thrust_gf
    else:
        total_thrust_gf = None
        total_thrust_n = None
        min_thrust_gf = None
        max_thrust_gf = None
        thrust_spread_gf = None

    # 5. 与重力对比（推重比、差值、状态）
    thrust_minus_weight_gf: float | None = None
    thrust_minus_weight_n: float | None = None
    twr: float | None = None
    twr_undefined_reason: str | None = None

    if total_thrust_gf is not None and weight_gf is not None:
        thrust_minus_weight_gf = total_thrust_gf - weight_gf
        thrust_minus_weight_n = (total_thrust_n or 0.0) - (weight_n or 0.0)
        if weight_gf > 0.0:
            twr = total_thrust_gf / weight_gf
        else:
            twr = None
            twr_undefined_reason = "整机质量为 0 g，推重比（总推力/重力）无定义"
            warnings.append("零质量边界：整机质量为 0 g，推重比无定义，四桨均分悬停需求为 0 gf / 0 RPM。")
    elif weight_gf == 0.0:
        twr_undefined_reason = "整机质量为 0 g，推重比无定义"
        warnings.append("零质量边界：整机质量为 0 g，推重比无定义，四桨均分悬停需求为 0 gf / 0 RPM。")

    # 6. 状态判定与教学提示
    if total_thrust_gf is None or weight_gf is None:
        balance_status_code = "INCOMPLETE"
        balance_status_text = "数据缺失或无效（部分指标暂不可算）"
    elif weight_gf == 0.0:
        balance_status_code = "ZERO_MASS"
        balance_status_text = "零质量边界（推重比无定义）"
    elif total_thrust_gf <= 1e-9:
        balance_status_code = "ZERO_THRUST"
        balance_status_text = "零推力（全部停转，低于重力）"
        warnings.append("零转速边界：当前四桨均为 0 RPM，总推力为 0 gf。")
    elif thrust_minus_weight_gf is not None and abs(thrust_minus_weight_gf) <= 1e-4:
        balance_status_code = "BALANCED"
        balance_status_text = "总推力 ≈ 整机重力（静态垂直合力近似平衡，仍不代表姿态稳定）"
    elif thrust_minus_weight_gf is not None and thrust_minus_weight_gf > 0.0:
        balance_status_code = "EXCESS"
        balance_status_text = "总推力大于重力（净向上合力，不代表姿态稳定）"
    else:
        balance_status_code = "DEFICIT"
        balance_status_text = "总推力小于重力（垂直推力不足以抵消重力）"

    if rotors_equal is False and rpm_spread is not None:
        spread_t_str = (
            f"{thrust_spread_gf:.2f} gf" if thrust_spread_gf is not None else "—"
        )
        warnings.append(
            f"四桨转速不一致（最大差 {rpm_spread:.0f} RPM，推力差 {spread_t_str}）："
            "可能出现倾斜力矩，本页未计算姿态变化。"
        )

    return QuadRotorResult(
        rotors=tuple(rotor_results),
        ref_rpm=clean_ref_rpm,
        ref_thrust_gf=clean_ref_thrust,
        reference_valid=reference_valid,
        reference_error=reference_error,
        k_t_gf_per_rpm2=k_t,
        mass_g=clean_mass_g,
        mass_valid=mass_valid,
        mass_error=final_mass_error,
        weight_gf=weight_gf,
        weight_n=weight_n,
        total_thrust_gf=total_thrust_gf,
        total_thrust_n=total_thrust_n,
        thrust_minus_weight_gf=thrust_minus_weight_gf,
        thrust_minus_weight_n=thrust_minus_weight_n,
        twr=twr,
        twr_undefined_reason=twr_undefined_reason,
        hover_thrust_per_rotor_gf=hover_thrust_per_rotor_gf,
        hover_thrust_per_rotor_n=hover_thrust_per_rotor_n,
        hover_rpm_per_rotor=hover_rpm_per_rotor,
        min_rpm=min_rpm,
        max_rpm=max_rpm,
        rpm_spread=rpm_spread,
        min_thrust_gf=min_thrust_gf,
        max_thrust_gf=max_thrust_gf,
        thrust_spread_gf=thrust_spread_gf,
        rotors_equal=rotors_equal,
        balance_status_code=balance_status_code,
        balance_status_text=balance_status_text,
        warnings=tuple(warnings),
    )
