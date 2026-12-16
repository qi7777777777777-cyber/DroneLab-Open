"""
Palm Quad Lab V1.1「旋翼计算」四轴俯视示意图与推力可视化控件。

纯 PySide6 QPainter 矢量抗锯齿自绘（无新增依赖）：
- 展示 X 型掌心四轴俯视示意（机头朝上）、四桨转向示意（M1/M3 CCW，M2/M4 CW）。
- 四角独立卡片标注各桨转速 (RPM) 与推力 (gf)，内置按比例缩放的推力条与四桨均分悬停参考刻线。
- 每个旋翼上方绘制按推力比例伸缩的推力可视化箭头，零推力/缺数据状态清晰区分。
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
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from rotor_calc import (
    DEFAULT_MASS_G,
    DEFAULT_REF_RPM,
    DEFAULT_REF_THRUST_GF,
    DEFAULT_ROTOR_RPMS,
    QuadRotorResult,
    RotorCalculation,
    evaluate_quad_rotors,
)

# 四桨方位角（屏幕坐标系：X 向右、Y 向下，机头朝上 -90°）
_ROTOR_ANGLES_DEG: dict[str, float] = {
    "M1": -45.0,   # 前右 (FR)
    "M2": 45.0,    # 后右 (RR)
    "M3": 135.0,   # 后左 (RL)
    "M4": -135.0,  # 前左 (FL)
}

_ROTOR_ACCENTS: dict[str, QColor] = {
    "M1": QColor("#38BDF8"),  # 天青
    "M2": QColor("#34D399"),  # 翠绿
    "M3": QColor("#A78BFA"),  # 靛紫
    "M4": QColor("#FBBF24"),  # 琥珀
}


def _nice_scale_max(raw_max: float) -> float:
    """将量程上限向上规整为易读刻度，避免推力条跳变刺眼。"""
    if not math.isfinite(raw_max) or raw_max <= 10.0:
        return 20.0
    if raw_max <= 50.0:
        return math.ceil(raw_max / 10.0) * 10.0
    if raw_max <= 200.0:
        return math.ceil(raw_max / 25.0) * 25.0
    return math.ceil(raw_max / 50.0) * 50.0


class RotorCalcCanvas(QWidget):
    """四轴俯视旋翼转速与推力条/箭头可视化画布。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._result: QuadRotorResult = evaluate_quad_rotors(
            DEFAULT_ROTOR_RPMS,
            DEFAULT_REF_RPM,
            DEFAULT_REF_THRUST_GF,
            DEFAULT_MASS_G,
        )
        self.setMinimumSize(430, 390)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_result(self, result: QuadRotorResult) -> None:
        self._result = result
        self.update()

    @property
    def current_result(self) -> QuadRotorResult:
        return self._result

    def _compute_scale_max_gf(self) -> float:
        candidates = [20.0]
        if self._result.ref_thrust_gf is not None:
            candidates.append(self._result.ref_thrust_gf * 2.0)
        if self._result.hover_thrust_per_rotor_gf is not None:
            candidates.append(self._result.hover_thrust_per_rotor_gf * 2.0)
        for r in self._result.rotors:
            if r.thrust_gf is not None:
                candidates.append(r.thrust_gf * 1.15)
        return _nice_scale_max(max(candidates))

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        w = float(self.width())
        h = float(self.height())
        rect = QRectF(0.0, 0.0, w, h)

        # 1. 背景与网格
        bg = QLinearGradient(0.0, 0.0, 0.0, h)
        bg.setColorAt(0.0, QColor("#0E1520"))
        bg.setColorAt(1.0, QColor("#121C2B"))
        painter.fillRect(rect, bg)
        self._draw_subtle_grid(painter, w, h)

        scale_max_gf = self._compute_scale_max_gf()

        # 2. 顶部机头标识与底部说明留白
        top_margin = 34.0
        bottom_margin = 36.0
        usable_h = max(240.0, h - top_margin - bottom_margin)
        cx = w * 0.5
        cy = top_margin + usable_h * 0.52

        card_w = min(168.0, max(132.0, w * 0.27))
        card_h = 74.0
        card_pad_x = 12.0
        card_pad_y = top_margin + 8.0

        # 中央四轴尺寸自适应，保证与四角卡片留有清晰间距
        inner_half_w = max(86.0, w * 0.5 - card_w - card_pad_x - 10.0)
        inner_half_h = max(86.0, usable_h * 0.42)
        arm_len = min(inner_half_w * 0.86, inner_half_h * 0.78, 118.0)
        arm_len = max(arm_len, 68.0)
        prop_r = arm_len * 0.42

        # 顶部机头方向徽章
        self._draw_nose_header(painter, cx, 18.0)

        # 3. 预计算四桨中心点与四角卡片位置
        rotor_centers: dict[str, QPointF] = {}
        for r in self._result.rotors:
            ang = math.radians(_ROTOR_ANGLES_DEG[r.rotor_id])
            rx = cx + arm_len * math.cos(ang)
            ry = cy + arm_len * math.sin(ang)
            rotor_centers[r.rotor_id] = QPointF(rx, ry)

        card_rects: dict[str, QRectF] = {
            "M1": QRectF(w - card_pad_x - card_w, card_pad_y, card_w, card_h),
            "M2": QRectF(
                w - card_pad_x - card_w,
                h - bottom_margin - card_h - 6.0,
                card_w,
                card_h,
            ),
            "M3": QRectF(
                card_pad_x,
                h - bottom_margin - card_h - 6.0,
                card_w,
                card_h,
            ),
            "M4": QRectF(card_pad_x, card_pad_y, card_w, card_h),
        }

        # 4. 绘制机臂、中心机身
        self._draw_frame_and_hub(painter, cx, cy, arm_len, rotor_centers)

        # 5. 绘制四个旋翼圆盘、转向弧、推力箭头与四角卡片
        for r in self._result.rotors:
            center = rotor_centers[r.rotor_id]
            accent = _ROTOR_ACCENTS[r.rotor_id]
            self._draw_rotor_disc(painter, r, center, prop_r, accent, scale_max_gf)

        for r in self._result.rotors:
            center = rotor_centers[r.rotor_id]
            accent = _ROTOR_ACCENTS[r.rotor_id]
            self._draw_thrust_arrow(painter, r, center, prop_r, accent, scale_max_gf)

        for r in self._result.rotors:
            center = rotor_centers[r.rotor_id]
            card = card_rects[r.rotor_id]
            accent = _ROTOR_ACCENTS[r.rotor_id]
            self._draw_leader_and_card(
                painter, r, center, card, accent, scale_max_gf
            )

        # 6. 底部量程图例与物理方向提示
        self._draw_bottom_legend(painter, w, h, scale_max_gf)

    # ------------------------------------------------------------------
    # 子绘制方法
    # ------------------------------------------------------------------

    def _draw_subtle_grid(self, painter: QPainter, w: float, h: float) -> None:
        painter.save()
        pen = QPen(QColor(36, 50, 71, 80), 1.0)
        painter.setPen(pen)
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

    def _draw_nose_header(self, painter: QPainter, cx: float, y: float) -> None:
        painter.save()
        badge = QRectF(cx - 105.0, y - 11.0, 210.0, 22.0)
        painter.setPen(QPen(QColor("#0EA5E9"), 1.0))
        painter.setBrush(QColor("#0C2A42"))
        painter.drawRoundedRect(badge, 11.0, 11.0)

        font = QFont("Microsoft YaHei UI", 9, QFont.Bold)
        painter.setFont(font)
        painter.setPen(QColor("#7DD3FC"))
        painter.drawText(badge, Qt.AlignCenter, "▲ 机头 / 前方（X 型四轴俯视示意）")
        painter.restore()

    def _draw_frame_and_hub(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        arm_len: float,
        rotor_centers: dict[str, QPointF],
    ) -> None:
        painter.save()
        # 机臂外轮廓 + 中心结构线
        arm_pen = QPen(QColor("#334155"), 11.0, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(arm_pen)
        for pt in rotor_centers.values():
            painter.drawLine(QPointF(cx, cy), pt)

        arm_inner = QPen(QColor("#475569"), 5.0, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(arm_inner)
        for pt in rotor_centers.values():
            painter.drawLine(QPointF(cx, cy), pt)

        # 中心机身板
        hub_r = max(28.0, arm_len * 0.30)
        hub_rect = QRectF(cx - hub_r, cy - hub_r, hub_r * 2.0, hub_r * 2.0)
        painter.setPen(QPen(QColor("#64748B"), 1.6))
        painter.setBrush(QColor("#162133"))
        painter.drawRoundedRect(hub_rect, 10.0, 10.0)

        # 机头指向小三角
        tri_h = 9.0
        tri_w = 7.0
        nose_poly = QPolygonF(
            [
                QPointF(cx, cy - hub_r - tri_h + 1.0),
                QPointF(cx - tri_w, cy - hub_r + 2.0),
                QPointF(cx + tri_w, cy - hub_r + 2.0),
            ]
        )
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#F59E0B"))
        painter.drawPolygon(nose_poly)

        # 中心摘要文字：总推力与状态
        f_small = QFont("Microsoft YaHei UI", 8)
        painter.setFont(f_small)
        painter.setPen(QColor("#94A3B8"))
        painter.drawText(
            QRectF(cx - hub_r, cy - hub_r + 6.0, hub_r * 2.0, 16.0),
            Qt.AlignCenter,
            "总推力",
        )

        f_val = QFont("Consolas", 10, QFont.Bold)
        painter.setFont(f_val)
        if self._result.total_thrust_gf is not None:
            val_text = f"{self._result.total_thrust_gf:.1f} gf"
            painter.setPen(QColor("#F8FAFC"))
        else:
            val_text = "—"
            painter.setPen(QColor("#F59E0B"))
        painter.drawText(
            QRectF(cx - hub_r, cy - 5.0, hub_r * 2.0, 18.0),
            Qt.AlignCenter,
            val_text,
        )

        f_twr = QFont("Consolas", 8)
        painter.setFont(f_twr)
        if self._result.twr is not None:
            twr_text = f"TWR {self._result.twr:.2f}"
            painter.setPen(QColor("#38BDF8"))
        else:
            twr_text = "TWR —"
            painter.setPen(QColor("#94A3B8"))
        painter.drawText(
            QRectF(cx - hub_r, cy + 12.0, hub_r * 2.0, 14.0),
            Qt.AlignCenter,
            twr_text,
        )
        painter.restore()

    def _draw_rotor_disc(
        self,
        painter: QPainter,
        rotor: RotorCalculation,
        center: QPointF,
        prop_r: float,
        accent: QColor,
        scale_max_gf: float,
    ) -> None:
        painter.save()
        ratio = 0.0
        if rotor.thrust_gf is not None and scale_max_gf > 0.0:
            ratio = max(0.0, min(1.0, rotor.thrust_gf / scale_max_gf))

        # 推力光晕圆盘
        grad = QRadialGradient(center, prop_r)
        if rotor.thrust_gf is None:
            c_center = QColor("#EF4444")
            c_center.setAlpha(45)
            c_edge = QColor("#EF4444")
            c_edge.setAlpha(10)
        else:
            alpha_center = int(28 + 125 * ratio)
            alpha_edge = int(12 + 45 * ratio)
            c_center = QColor(accent)
            c_center.setAlpha(alpha_center)
            c_edge = QColor(accent)
            c_edge.setAlpha(alpha_edge)
        grad.setColorAt(0.0, c_center)
        grad.setColorAt(1.0, c_edge)

        painter.setBrush(QBrush(grad))
        ring_color = QColor("#EF4444") if rotor.thrust_gf is None else accent
        ring_style = Qt.DashLine if (rotor.thrust_gf is None or rotor.thrust_gf <= 0.0) else Qt.SolidLine
        painter.setPen(QPen(ring_color, 1.8, ring_style))
        painter.drawEllipse(center, prop_r, prop_r)

        # 桨叶示意线（交叉双叶）
        blade_r = prop_r * 0.82
        blade_pen = QPen(QColor(226, 232, 240, 120 if rotor.thrust_gf is not None else 60), 2.4, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(blade_pen)
        ang0 = math.radians(28.0 if rotor.spin_dir == "CW" else -28.0)
        dx = blade_r * math.cos(ang0)
        dy = blade_r * math.sin(ang0)
        painter.drawLine(QPointF(center.x() - dx, center.y() - dy), QPointF(center.x() + dx, center.y() + dy))

        # 转向指示小弧（CCW / CW）
        arc_r = prop_r * 0.66
        arc_rect = QRectF(center.x() - arc_r, center.y() - arc_r, arc_r * 2.0, arc_r * 2.0)
        arc_pen = QPen(QColor(148, 163, 184, 150), 1.3)
        painter.setPen(arc_pen)
        if rotor.spin_dir == "CCW":
            painter.drawArc(arc_rect, 25 * 16, 110 * 16)
        else:
            painter.drawArc(arc_rect, 45 * 16, -110 * 16)

        # 电机中心座与编号
        motor_r = max(11.0, prop_r * 0.28)
        painter.setPen(QPen(ring_color, 1.5))
        painter.setBrush(QColor("#0F172A"))
        painter.drawEllipse(center, motor_r, motor_r)

        f_id = QFont("Consolas", 8, QFont.Bold)
        painter.setFont(f_id)
        painter.setPen(QColor("#F8FAFC"))
        painter.drawText(
            QRectF(center.x() - motor_r, center.y() - motor_r, motor_r * 2.0, motor_r * 2.0),
            Qt.AlignCenter,
            rotor.rotor_id,
        )
        painter.restore()

    def _draw_thrust_arrow(
        self,
        painter: QPainter,
        rotor: RotorCalculation,
        center: QPointF,
        prop_r: float,
        accent: QColor,
        scale_max_gf: float,
    ) -> None:
        """在旋翼盘侧旁绘制垂直向上的推力可视化箭头，长度与推力成正比。"""
        painter.save()
        # 箭头放在圆盘外侧偏一点，避免遮住电机编号
        side = 1.0 if rotor.rotor_id in ("M1", "M2") else -1.0
        ax = center.x() + side * (prop_r * 0.56)
        base_y = center.y() + prop_r * 0.35
        max_len = prop_r * 1.15

        # 灰色量程导轨
        painter.setPen(QPen(QColor(71, 85, 105, 150), 2.0, Qt.DotLine))
        painter.drawLine(QPointF(ax, base_y), QPointF(ax, base_y - max_len))

        if rotor.thrust_gf is None:
            # 缺数据：红叉
            painter.setPen(QPen(QColor("#EF4444"), 2.0))
            painter.drawLine(QPointF(ax - 4.0, base_y - 10.0), QPointF(ax + 4.0, base_y - 2.0))
            painter.drawLine(QPointF(ax + 4.0, base_y - 10.0), QPointF(ax - 4.0, base_y - 2.0))
            painter.restore()
            return

        if rotor.thrust_gf <= 1e-9:
            # 零推力：空心小圆点
            painter.setPen(QPen(QColor("#94A3B8"), 1.6))
            painter.setBrush(QColor("#0F172A"))
            painter.drawEllipse(QPointF(ax, base_y), 3.5, 3.5)
            painter.restore()
            return

        ratio = max(0.0, min(1.0, rotor.thrust_gf / scale_max_gf))
        arrow_len = max(10.0, max_len * ratio)
        tip_y = base_y - arrow_len

        # 箭杆
        pen = QPen(accent, 3.2, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(pen)
        painter.drawLine(QPointF(ax, base_y), QPointF(ax, tip_y + 4.0))

        # 箭头三角形
        head = QPolygonF(
            [
                QPointF(ax, tip_y - 2.0),
                QPointF(ax - 5.0, tip_y + 7.0),
                QPointF(ax + 5.0, tip_y + 7.0),
            ]
        )
        painter.setPen(Qt.NoPen)
        painter.setBrush(accent)
        painter.drawPolygon(head)
        painter.restore()

    def _draw_leader_and_card(
        self,
        painter: QPainter,
        rotor: RotorCalculation,
        center: QPointF,
        card: QRectF,
        accent: QColor,
        scale_max_gf: float,
    ) -> None:
        painter.save()

        # 引线（从卡片内侧中点连到旋翼中心方向边缘）
        if rotor.rotor_id in ("M1", "M2"):
            anchor = QPointF(card.left(), card.center().y())
        else:
            anchor = QPointF(card.right(), card.center().y())

        line_color = QColor("#EF4444") if rotor.thrust_gf is None else accent
        line_color_soft = QColor(line_color)
        line_color_soft.setAlpha(155)
        painter.setPen(QPen(line_color_soft, 1.3, Qt.DashLine))
        painter.drawLine(anchor, center)

        # 卡片背景
        painter.setPen(QPen(line_color if rotor.thrust_gf is None else QColor("#2B3D57"), 1.2))
        painter.setBrush(QColor("#141E2E"))
        painter.drawRoundedRect(card, 7.0, 7.0)

        # 左侧色条
        strip = QRectF(card.left() + 1.0, card.top() + 6.0, 3.0, card.height() - 12.0)
        painter.setPen(Qt.NoPen)
        painter.setBrush(line_color)
        painter.drawRoundedRect(strip, 1.5, 1.5)

        x0 = card.left() + 10.0
        cw = card.width() - 16.0

        # 标题行：M1 前右 · CCW
        f_title = QFont("Microsoft YaHei UI", 8, QFont.Bold)
        painter.setFont(f_title)
        painter.setPen(accent)
        painter.drawText(
            QRectF(x0, card.top() + 4.0, cw, 16.0),
            Qt.AlignLeft | Qt.AlignVCenter,
            f"{rotor.rotor_id} {rotor.position_label} · {rotor.spin_dir}",
        )

        # 转速行
        f_mono = QFont("Consolas", 9, QFont.Bold)
        painter.setFont(f_mono)
        if rotor.rpm_valid and rotor.rpm is not None:
            rpm_str = f"{rotor.rpm:,.0f} RPM"
            painter.setPen(QColor("#E2E8F0"))
        else:
            rpm_str = f"转速：{rotor.rpm_error or '缺数据'}"
            painter.setPen(QColor("#FCA5A5"))
        painter.drawText(
            QRectF(x0, card.top() + 21.0, cw, 16.0),
            Qt.AlignLeft | Qt.AlignVCenter,
            rpm_str,
        )

        # 推力行
        if rotor.thrust_gf is not None:
            t_str = f"推力 {rotor.thrust_gf:.2f} gf"
            painter.setPen(QColor("#7DD3FC"))
        else:
            t_str = "推力 —"
            painter.setPen(QColor("#FBBF24"))
        painter.drawText(
            QRectF(x0, card.top() + 38.0, cw, 16.0),
            Qt.AlignLeft | Qt.AlignVCenter,
            t_str,
        )

        # 底部推力条
        bar_rect = QRectF(x0, card.bottom() - 14.0, cw, 8.0)
        painter.setPen(QPen(QColor("#293952"), 1.0))
        painter.setBrush(QColor("#0B111B"))
        painter.drawRoundedRect(bar_rect, 4.0, 4.0)

        if rotor.thrust_gf is not None and scale_max_gf > 0.0 and rotor.thrust_gf > 0.0:
            ratio = max(0.0, min(1.0, rotor.thrust_gf / scale_max_gf))
            fill_w = max(3.0, bar_rect.width() * ratio)
            fill_rect = QRectF(bar_rect.left(), bar_rect.top(), fill_w, bar_rect.height())
            painter.setPen(Qt.NoPen)
            painter.setBrush(accent)
            painter.drawRoundedRect(fill_rect, 4.0, 4.0)

        # 悬停均分参考金色刻线
        h_gf = self._result.hover_thrust_per_rotor_gf
        if h_gf is not None and scale_max_gf > 0.0 and 0.0 < h_gf <= scale_max_gf:
            tick_x = bar_rect.left() + bar_rect.width() * (h_gf / scale_max_gf)
            painter.setPen(QPen(QColor("#F59E0B"), 1.8))
            painter.drawLine(
                QPointF(tick_x, bar_rect.top() - 2.0),
                QPointF(tick_x, bar_rect.bottom() + 2.0),
            )

        painter.restore()

    def _draw_bottom_legend(
        self, painter: QPainter, w: float, h: float, scale_max_gf: float
    ) -> None:
        painter.save()
        bar = QRectF(10.0, h - 28.0, w - 20.0, 22.0)
        painter.setPen(QPen(QColor("#233247"), 1.0))
        painter.setBrush(QColor("#111927"))
        painter.drawRoundedRect(bar, 5.0, 5.0)

        font = QFont("Microsoft YaHei UI", 8)
        painter.setFont(font)
        painter.setPen(QColor("#94A3B8"))
        text = (
            f"量程：0 ~ {scale_max_gf:.0f} gf  |  "
            "金色刻线 = 四桨均分悬停需求  |  "
            "箭头只表示大小，推力朝屏幕外"
        )
        painter.drawText(bar.adjusted(8.0, 0.0, -8.0, 0.0), Qt.AlignVCenter | Qt.AlignLeft, text)
        painter.restore()
