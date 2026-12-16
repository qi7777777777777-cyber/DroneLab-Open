"""
Palm Quad Lab V1.2「理想悬停功率对比」纯 PySide6 矢量可视化画布。

无新增第三方依赖，纯 QPainter 抗锯齿自绘：
- 上半区：方案 A / B 旋翼扫掠面积等比俯视阵列 + 理想功率对比条（直观体现「直径翻倍、面积变四倍」）。
- 下半区：理想悬停功率 P理想(D) 随单桨直径变化连续曲线，实时标出方案 A / B 工作点与功率差。
- 兼顾 1366×768 紧凑窗口与 1920×1080 大屏自适应排版。
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from rotor_momentum import (
    _MAX_SAFE_DIAMETER_M,
    _MIN_SAFE_POSITIVE,
    MomentumCompareResult,
    MomentumSchemeResult,
    evaluate_momentum_comparison,
    sample_power_vs_diameter_curve,
)

_COLOR_A = QColor("#38BDF8")      # 方案 A：天青
_COLOR_B = QColor("#34D399")      # 方案 B：翠绿
_COLOR_WARN = QColor("#EF4444")   # 无效：红
_COLOR_ZERO = QColor("#94A3B8")   # 零推力：灰


def _nice_axis_max(raw_max: float) -> float:
    """将曲线纵轴上限向上规整为整洁刻度。"""
    if not math.isfinite(raw_max) or raw_max <= 0.0:
        return 100.0
    exp = math.floor(math.log10(raw_max))
    base = 10.0 ** exp
    frac = raw_max / base
    if frac <= 1.2:
        nice = 1.2
    elif frac <= 1.5:
        nice = 1.5
    elif frac <= 2.0:
        nice = 2.0
    elif frac <= 2.5:
        nice = 2.5
    elif frac <= 3.0:
        nice = 3.0
    elif frac <= 4.0:
        nice = 4.0
    elif frac <= 5.0:
        nice = 5.0
    elif frac <= 6.0:
        nice = 6.0
    elif frac <= 8.0:
        nice = 8.0
    else:
        nice = 10.0
    return nice * base


def _fmt_power_short(p: float) -> str:
    if abs(p) >= 10000.0:
        return f"{p / 1000.0:.2f} kW"
    if abs(p) >= 100.0:
        return f"{p:.1f} W"
    return f"{p:.2f} W"


def _fmt_tick(val: float) -> str:
    if abs(val) >= 10000.0:
        return f"{val / 1000.0:.1f}k"
    if abs(val) >= 100.0 or abs(val - round(val)) < 1e-6:
        return f"{val:.0f}"
    if abs(val) >= 10.0:
        return f"{val:.1f}"
    return f"{val:.2f}"


class RotorMomentumCanvas(QWidget):
    """V1.2 双方案旋翼扫掠面积对比 + P理想(D) 曲线联动画布。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._result: MomentumCompareResult = evaluate_momentum_comparison()
        self.setMinimumSize(420, 360)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_result(self, result: MomentumCompareResult) -> None:
        self._result = result
        self.update()

    @property
    def current_result(self) -> MomentumCompareResult:
        return self._result

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        w = float(self.width())
        h = float(self.height())
        rect = QRectF(0.0, 0.0, w, h)

        # 1. 背景与细网格
        bg = QLinearGradient(0.0, 0.0, 0.0, h)
        bg.setColorAt(0.0, QColor("#0E1520"))
        bg.setColorAt(1.0, QColor("#121C2B"))
        painter.fillRect(rect, bg)
        self._draw_subtle_grid(painter, w, h)

        pad = 10.0
        gap = 8.0
        top_h = max(145.0, (h - pad * 2.0 - gap) * 0.45)
        top_rect = QRectF(pad, pad, w - pad * 2.0, top_h)
        bot_rect = QRectF(pad, top_rect.bottom() + gap, w - pad * 2.0, max(140.0, h - top_rect.bottom() - gap - pad))

        # 2. 上半区：双方案等比旋翼盘对比
        self._draw_schemes_comparison(painter, top_rect)

        # 3. 下半区：P理想(D) 连续曲线与当前工作点
        self._draw_power_curve(painter, bot_rect)

    # ------------------------------------------------------------------
    # 背景与上半区：等比旋翼盘对比
    # ------------------------------------------------------------------

    def _draw_subtle_grid(self, painter: QPainter, w: float, h: float) -> None:
        painter.save()
        painter.setPen(QPen(QColor(36, 50, 71, 65), 1.0))
        step = 32.0
        x = step
        while x < w:
            painter.drawLine(QPointF(x, 0.0), QPointF(x, h))
            x += step
        y = step
        while y < h:
            painter.drawLine(QPointF(0.0, y), QPointF(w, y))
            y += step
        painter.restore()

    def _draw_schemes_comparison(self, painter: QPainter, area: QRectF) -> None:
        painter.save()
        # 卡片底框
        painter.setPen(QPen(QColor("#233247"), 1.0))
        painter.setBrush(QColor(17, 25, 39, 210))
        painter.drawRoundedRect(area, 8.0, 8.0)

        # 标题行
        hdr_h = 24.0
        hdr_rect = QRectF(area.left() + 10.0, area.top() + 4.0, area.width() - 20.0, hdr_h)
        painter.setFont(QFont("Microsoft YaHei UI", 9, QFont.Bold))
        painter.setPen(QColor("#E2E8F0"))
        painter.drawText(hdr_rect, Qt.AlignLeft | Qt.AlignVCenter, "双方案旋翼扫掠盘等比示意（同比例尺）")

        # 右上角面积比徽章
        if self._result.area_ratio_b_over_a is not None:
            ratio_txt = f"总面积比 A_B / A_A = {self._result.area_ratio_b_over_a:.2f}×"
            painter.setFont(QFont("Consolas", 8, QFont.Bold))
            painter.setPen(QColor("#93C5FD"))
            painter.drawText(hdr_rect, Qt.AlignRight | Qt.AlignVCenter, ratio_txt)

        # 左右两个子区域
        inner = QRectF(area.left() + 8.0, area.top() + hdr_h + 4.0, area.width() - 16.0, area.height() - hdr_h - 10.0)
        sub_gap = 8.0
        sub_w = (inner.width() - sub_gap) * 0.5
        rect_a = QRectF(inner.left(), inner.top(), sub_w, inner.height())
        rect_b = QRectF(rect_a.right() + sub_gap, inner.top(), sub_w, inner.height())

        # 统一几何比例尺：找出两方案中“最大外包络直径”（米）
        env_a = self._scheme_envelope_m(self._result.scheme_a)
        env_b = self._scheme_envelope_m(self._result.scheme_b)
        max_env = max([v for v in (env_a, env_b) if v is not None], default=1.0)
        max_env = max(max_env, 1e-6)

        # 统一功率条上限
        p_vals = [
            s.ideal_power_w
            for s in (self._result.scheme_a, self._result.scheme_b)
            if s.valid and s.ideal_power_w is not None and s.ideal_power_w > 0.0
        ]
        max_p = max(p_vals) if p_vals else 1.0

        self._draw_single_scheme_box(painter, rect_a, self._result.scheme_a, _COLOR_A, max_env, max_p)
        self._draw_single_scheme_box(painter, rect_b, self._result.scheme_b, _COLOR_B, max_env, max_p)
        painter.restore()

    def _scheme_envelope_m(self, sc: MomentumSchemeResult) -> float | None:
        """计算 N 副直径为 D 的旋翼环形排布时的外包络尺寸（米），用于统一比例尺。"""
        if sc.rotor_count is None or sc.diameter_m is None:
            return None
        n_draw = min(sc.rotor_count, 12)
        d = sc.diameter_m
        if n_draw == 1:
            return d
        if n_draw == 2:
            return d * 2.18
        # 环形排布：相邻圆盘中心距 >= 1.12 * D
        ring_r = (0.56 * d) / math.sin(math.pi / float(n_draw))
        return 2.0 * ring_r + d

    def _draw_single_scheme_box(
        self,
        painter: QPainter,
        box: QRectF,
        sc: MomentumSchemeResult,
        accent: QColor,
        max_env_m: float,
        max_power_w: float,
    ) -> None:
        painter.save()
        border_color = accent if sc.valid else _COLOR_WARN
        border_soft = QColor(border_color)
        border_soft.setAlpha(140)
        painter.setPen(QPen(border_soft, 1.1))
        painter.setBrush(QColor("#0F172A"))
        painter.drawRoundedRect(box, 6.0, 6.0)

        # 顶部方案标签与参数
        top_bar = QRectF(box.left() + 8.0, box.top() + 4.0, box.width() - 16.0, 18.0)
        painter.setFont(QFont("Microsoft YaHei UI", 8, QFont.Bold))
        painter.setPen(accent if sc.valid else _COLOR_WARN)
        if sc.rotor_count is not None and sc.diameter_m is not None:
            hdr_txt = f"{sc.label} · {sc.rotor_count} 桨 · D={sc.diameter_m:g} m"
        else:
            hdr_txt = f"{sc.label} · 输入无效"
        painter.drawText(top_bar, Qt.AlignLeft | Qt.AlignVCenter, hdr_txt)

        if sc.total_disk_area_m2 is not None:
            painter.setFont(QFont("Consolas", 8))
            painter.setPen(QColor("#94A3B8"))
            painter.drawText(top_bar, Qt.AlignRight | Qt.AlignVCenter, f"A={sc.total_disk_area_m2:.3f}m²")

        # 底部功率条区域
        bar_zone_h = 30.0
        disc_zone = QRectF(
            box.left() + 8.0,
            top_bar.bottom() + 2.0,
            box.width() - 16.0,
            max(36.0, box.height() - 24.0 - bar_zone_h),
        )

        # 中央等比旋翼盘绘制
        if sc.rotor_count is not None and sc.diameter_m is not None:
            usable_px = min(disc_zone.width(), disc_zone.height()) * 0.88
            px_per_m = usable_px / max_env_m
            n_draw = min(sc.rotor_count, 12)
            r_px = max(3.5, 0.5 * sc.diameter_m * px_per_m)

            cx = disc_zone.center().x()
            cy = disc_zone.center().y()

            centers: list[QPointF] = []
            if n_draw == 1:
                centers.append(QPointF(cx, cy))
            elif n_draw == 2:
                offset = max(r_px * 1.09, 5.0)
                centers.append(QPointF(cx - offset, cy))
                centers.append(QPointF(cx + offset, cy))
            else:
                ring_r = max(r_px * 1.12 / math.sin(math.pi / float(n_draw)), r_px * 1.2)
                # 防止在极端比例下超出 disc_zone
                max_ring = max(4.0, usable_px * 0.5 - r_px)
                ring_r = min(ring_r, max_ring)
                start_deg = -45.0 if n_draw == 4 else -90.0
                for i in range(n_draw):
                    ang = math.radians(start_deg + 360.0 * i / float(n_draw))
                    centers.append(QPointF(cx + ring_r * math.cos(ang), cy + ring_r * math.sin(ang)))

            # 中心机臂连线
            if n_draw > 1:
                painter.setPen(QPen(QColor("#334155"), 2.0))
                for pt in centers:
                    painter.drawLine(QPointF(cx, cy), pt)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor("#475569"))
                painter.drawEllipse(QPointF(cx, cy), 3.0, 3.0)

            # 旋翼圆盘
            for pt in centers:
                grad = QRadialGradient(pt, r_px)
                c0 = QColor(accent if sc.valid else _COLOR_WARN)
                c0.setAlpha(75 if sc.status_code != "ZERO_THRUST" else 28)
                c1 = QColor(accent if sc.valid else _COLOR_WARN)
                c1.setAlpha(18)
                grad.setColorAt(0.0, c0)
                grad.setColorAt(1.0, c1)
                painter.setBrush(QBrush(grad))
                pen_style = Qt.DashLine if sc.status_code == "ZERO_THRUST" else Qt.SolidLine
                painter.setPen(QPen(accent if sc.valid else _COLOR_WARN, 1.4, pen_style))
                painter.drawEllipse(pt, r_px, r_px)

                # 中心小轴点
                painter.setPen(Qt.NoPen)
                painter.setBrush(accent if sc.valid else _COLOR_WARN)
                painter.drawEllipse(pt, max(1.6, min(3.0, r_px * 0.14)), max(1.6, min(3.0, r_px * 0.14)))

            if sc.rotor_count > 12:
                painter.setFont(QFont("Microsoft YaHei UI", 7))
                painter.setPen(QColor("#94A3B8"))
                painter.drawText(
                    QRectF(disc_zone.left(), disc_zone.bottom() - 13.0, disc_zone.width(), 13.0),
                    Qt.AlignRight | Qt.AlignVCenter,
                    f"示意 12/{sc.rotor_count} 桨",
                )
        else:
            painter.setFont(QFont("Microsoft YaHei UI", 9, QFont.Bold))
            painter.setPen(QColor("#FCA5A5"))
            msg = "参数无效，已拒绝计算"
            painter.drawText(disc_zone, Qt.AlignCenter, msg)

        # 底部理想功率条与数值
        bar_top = box.bottom() - bar_zone_h + 2.0
        lbl_rect = QRectF(box.left() + 8.0, bar_top, box.width() - 16.0, 14.0)
        painter.setFont(QFont("Consolas", 8, QFont.Bold))
        if sc.valid and sc.ideal_power_w is not None:
            p_txt = f"P理想 = {_fmt_power_short(sc.ideal_power_w)}"
            vi_txt = f"vi={sc.induced_velocity_mps:.2f} m/s" if sc.induced_velocity_mps is not None else ""
            painter.setPen(QColor("#F8FAFC"))
            painter.drawText(lbl_rect, Qt.AlignLeft | Qt.AlignVCenter, p_txt)
            painter.setPen(QColor("#94A3B8"))
            painter.drawText(lbl_rect, Qt.AlignRight | Qt.AlignVCenter, vi_txt)
        else:
            painter.setPen(QColor("#FCA5A5"))
            painter.drawText(lbl_rect, Qt.AlignLeft | Qt.AlignVCenter, "P理想 = —")

        bar_rect = QRectF(box.left() + 8.0, bar_top + 16.0, box.width() - 16.0, 8.0)
        painter.setPen(QPen(QColor("#24344D"), 1.0))
        painter.setBrush(QColor("#0B111B"))
        painter.drawRoundedRect(bar_rect, 4.0, 4.0)

        if sc.valid and sc.ideal_power_w is not None and sc.ideal_power_w > 0.0 and max_power_w > 0.0:
            ratio = max(0.0, min(1.0, sc.ideal_power_w / max_power_w))
            fill_w = max(4.0, bar_rect.width() * ratio)
            painter.setPen(Qt.NoPen)
            painter.setBrush(accent)
            painter.drawRoundedRect(
                QRectF(bar_rect.left(), bar_rect.top(), fill_w, bar_rect.height()),
                4.0,
                4.0,
            )

        painter.restore()

    # ------------------------------------------------------------------
    # 下半区：P理想(D) 连续曲线与当前工作点
    # ------------------------------------------------------------------

    def _draw_power_curve(self, painter: QPainter, area: QRectF) -> None:
        painter.save()
        painter.setPen(QPen(QColor("#233247"), 1.0))
        painter.setBrush(QColor(17, 25, 39, 210))
        painter.drawRoundedRect(area, 8.0, 8.0)

        # 标题与右上角图例
        hdr_rect = QRectF(area.left() + 10.0, area.top() + 4.0, area.width() - 20.0, 20.0)
        painter.setFont(QFont("Microsoft YaHei UI", 9, QFont.Bold))
        painter.setPen(QColor("#E2E8F0"))
        painter.drawText(hdr_rect, Qt.AlignLeft | Qt.AlignVCenter, "理想悬停功率 (W) 随单桨直径的变化")

        res = self._result
        if not res.thrust_valid or not res.density_valid or (not res.scheme_a.valid and not res.scheme_b.valid):
            painter.setFont(QFont("Microsoft YaHei UI", 10, QFont.Bold))
            painter.setPen(QColor("#FCA5A5"))
            painter.drawText(
                area.adjusted(16.0, 28.0, -16.0, -12.0),
                Qt.AlignCenter,
                "存在无效输入，暂不绘制 P理想(D) 曲线（请先修正右侧标红参数）",
            )
            painter.restore()
            return

        assert res.total_thrust_n is not None and res.air_density_kg_m3 is not None

        # 确定横轴直径范围
        valid_ds = [
            s.diameter_m
            for s in (res.scheme_a, res.scheme_b)
            if s.valid and s.diameter_m is not None
        ]
        min_d = min(valid_ds)
        max_d = max(valid_ds)
        # 曲线两端也必须留在计算域内，且覆盖用户输入的两个点。
        d_lo = max(_MIN_SAFE_POSITIVE, min_d * 0.45)
        d_hi = min(_MAX_SAFE_DIAMETER_M, max(max_d * 1.35, min_d * 2.2))

        # 确定纵轴功率范围
        valid_ps = [
            s.ideal_power_w
            for s in (res.scheme_a, res.scheme_b)
            if s.valid and s.ideal_power_w is not None
        ]
        peak_pt_p = max(valid_ps) if valid_ps else 0.0
        if peak_pt_p <= 0.0:
            y_max = 100.0
        else:
            y_max = _nice_axis_max(peak_pt_p * 1.65)

        # 绘图坐标区
        pad_l = 58.0
        pad_r = 18.0
        pad_t = 30.0
        pad_b = 30.0
        plot = QRectF(
            area.left() + pad_l,
            area.top() + pad_t,
            max(80.0, area.width() - pad_l - pad_r),
            max(60.0, area.height() - pad_t - pad_b),
        )

        def map_x(d: float) -> float:
            return plot.left() + (d - d_lo) / (d_hi - d_lo) * plot.width()

        def map_y(p: float) -> float:
            clamped = max(0.0, min(y_max, p))
            return plot.bottom() - (clamped / y_max) * plot.height()

        # 网格线与坐标刻度
        painter.setFont(QFont("Consolas", 8))
        y_ticks = 4
        for i in range(y_ticks + 1):
            frac = i / float(y_ticks)
            yv = y_max * frac
            py = plot.bottom() - frac * plot.height()
            painter.setPen(QPen(QColor(51, 65, 85, 110), 1.0, Qt.DotLine if i > 0 else Qt.SolidLine))
            painter.drawLine(QPointF(plot.left(), py), QPointF(plot.right(), py))
            painter.setPen(QColor("#94A3B8"))
            painter.drawText(
                QRectF(area.left() + 4.0, py - 8.0, pad_l - 8.0, 16.0),
                Qt.AlignRight | Qt.AlignVCenter,
                _fmt_tick(yv),
            )

        x_ticks = 5
        for i in range(x_ticks + 1):
            frac = i / float(x_ticks)
            xv = d_lo + frac * (d_hi - d_lo)
            px = plot.left() + frac * plot.width()
            painter.setPen(QPen(QColor(51, 65, 85, 110), 1.0, Qt.DotLine if i > 0 else Qt.SolidLine))
            painter.drawLine(QPointF(px, plot.top()), QPointF(px, plot.bottom()))
            painter.setPen(QColor("#94A3B8"))
            painter.drawText(
                QRectF(px - 24.0, plot.bottom() + 2.0, 48.0, 14.0),
                Qt.AlignCenter,
                f"{xv:.2g}",
            )

        # 轴标签
        painter.setFont(QFont("Microsoft YaHei UI", 8))
        painter.setPen(QColor("#CBD5E1"))
        painter.drawText(
            QRectF(plot.left(), area.bottom() - 16.0, plot.width(), 14.0),
            Qt.AlignCenter,
            "单桨直径 D (m)",
        )

        # 绘制曲线（裁剪在 plot 内，防止极小直径端溢出顶部）
        painter.save()
        painter.setClipRect(plot.adjusted(-1.0, -1.0, 1.0, 1.0))

        same_n = (
            res.scheme_a.valid
            and res.scheme_b.valid
            and res.scheme_a.rotor_count == res.scheme_b.rotor_count
        )

        curves_to_draw: list[tuple[int, QColor, Qt.PenStyle]] = []
        if same_n and res.scheme_a.rotor_count is not None:
            curves_to_draw.append((res.scheme_a.rotor_count, QColor("#60A5FA"), Qt.SolidLine))
        else:
            if res.scheme_a.valid and res.scheme_a.rotor_count is not None:
                curves_to_draw.append((res.scheme_a.rotor_count, _COLOR_A, Qt.SolidLine))
            if res.scheme_b.valid and res.scheme_b.rotor_count is not None:
                curves_to_draw.append((res.scheme_b.rotor_count, _COLOR_B, Qt.DashLine))

        for n_cnt, color, pen_style in curves_to_draw:
            pts = sample_power_vs_diameter_curve(
                res.total_thrust_n,
                n_cnt,
                res.air_density_kg_m3,
                d_lo,
                d_hi,
                num_points=96,
            )
            if len(pts) >= 2:
                path = QPainterPath()
                started = False
                for d_val, p_val in pts:
                    px = map_x(d_val)
                    # 允许略超出 top 再裁剪，避免直线截断失真
                    py = plot.bottom() - (p_val / y_max) * plot.height()
                    if not started:
                        path.moveTo(px, py)
                        started = True
                    else:
                        path.lineTo(px, py)
                painter.setPen(QPen(color, 2.2, pen_style))
                painter.setBrush(Qt.NoBrush)
                painter.drawPath(path)

        painter.restore()

        # 标记当前工作点 A 与 B（含虚线垂线和防重叠标签）
        marker_items: list[tuple[MomentumSchemeResult, QColor]] = []
        if res.scheme_a.valid:
            marker_items.append((res.scheme_a, _COLOR_A))
        if res.scheme_b.valid:
            marker_items.append((res.scheme_b, _COLOR_B))

        placed_labels: list[QRectF] = []
        for sc, color in marker_items:
            if sc.diameter_m is None or sc.ideal_power_w is None:
                continue
            px = map_x(sc.diameter_m)
            py = map_y(sc.ideal_power_w)

            # 垂线与水平辅助线
            guide_c = QColor(color)
            guide_c.setAlpha(120)
            painter.setPen(QPen(guide_c, 1.0, Qt.DashLine))
            painter.drawLine(QPointF(px, py), QPointF(px, plot.bottom()))
            painter.drawLine(QPointF(plot.left(), py), QPointF(px, py))

            # 圆点
            painter.setPen(QPen(QColor("#0B111B"), 1.6))
            painter.setBrush(color)
            painter.drawEllipse(QPointF(px, py), 5.2, 5.2)

            # 标签气泡
            tag = f"{sc.scheme_id}: {sc.diameter_m:g}m, {_fmt_power_short(sc.ideal_power_w)}"
            painter.setFont(QFont("Consolas", 8, QFont.Bold))
            fm = painter.fontMetrics()
            tw = fm.horizontalAdvance(tag) + 12.0
            th = 18.0

            lx = px + 8.0
            if lx + tw > plot.right() - 2.0:
                lx = px - tw - 8.0
            lx = max(plot.left() + 2.0, min(lx, plot.right() - tw - 2.0))
            ly = py - th - 6.0
            if ly < plot.top() + 2.0:
                ly = py + 8.0

            lbl_box = QRectF(lx, ly, tw, th)
            for prev in placed_labels:
                if lbl_box.intersects(prev):
                    lbl_box.moveTop(prev.bottom() + 4.0)
                    if lbl_box.bottom() > plot.bottom() - 2.0:
                        lbl_box.moveTop(max(plot.top() + 2.0, prev.top() - th - 4.0))
            placed_labels.append(lbl_box)

            painter.setPen(QPen(color, 1.0))
            painter.setBrush(QColor(15, 23, 42, 230))
            painter.drawRoundedRect(lbl_box, 4.0, 4.0)
            painter.setPen(QColor("#F8FAFC"))
            painter.drawText(lbl_box, Qt.AlignCenter, tag)

        # 右上角曲线图例 / 零推力提示
        if res.solve_status_code == "ZERO_THRUST":
            badge = QRectF(plot.right() - 220.0, plot.top() + 6.0, 214.0, 22.0)
            painter.setPen(QPen(_COLOR_ZERO, 1.0))
            painter.setBrush(QColor(30, 41, 59, 220))
            painter.drawRoundedRect(badge, 5.0, 5.0)
            painter.setFont(QFont("Microsoft YaHei UI", 8, QFont.Bold))
            painter.setPen(QColor("#E2E8F0"))
            painter.drawText(badge, Qt.AlignCenter, "T = 0 N · 理想功率归零 (0 W)")
        elif res.power_ratio_a_over_b is not None and res.power_diff_b_minus_a_w is not None:
            legend_txt = (
                f"P_A / P_B = {res.power_ratio_a_over_b:.3f}×  |  "
                f"ΔP = {res.power_diff_b_minus_a_w:+.1f} W"
            )
            painter.setFont(QFont("Consolas", 8, QFont.Bold))
            tw = painter.fontMetrics().horizontalAdvance(legend_txt) + 16.0
            badge = QRectF(plot.right() - tw - 4.0, plot.top() + 4.0, tw, 20.0)
            painter.setPen(QPen(QColor("#0EA5E9"), 1.0))
            painter.setBrush(QColor(12, 42, 66, 225))
            painter.drawRoundedRect(badge, 5.0, 5.0)
            painter.setPen(QColor("#7DD3FC"))
            painter.drawText(badge, Qt.AlignCenter, legend_txt)

        painter.restore()
