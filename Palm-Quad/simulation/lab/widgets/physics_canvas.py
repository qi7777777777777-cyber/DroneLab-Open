"""
二维单轴物理仿真画布（QPainter 高 DPI 矢量绘制 + 鼠标直接交互）。

视觉元素（均由真实仿真状态驱动）：
- 角度刻度盘与水平 0° 参考线（顺时针/右侧下沉为正角 +θ，对齐 FRD 横滚定义）
- 目标角度虚线与可拖拽橙色圆柄（鼠标拖动直接修改目标角 θ_ref）
- 中心支点与刚性四旋翼横杆（鼠标拖动直接设定初始姿态，松开后由控制器恢复）
- 左右两端差动推力箭头与中心控制力矩弧形箭头（饱和时高亮红色告警）
- 外部扰动力矩橙黄色弧形矢量指示
- 旋转方向与角速度弧形动效指示
"""

from __future__ import annotations

import math
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from data_source import TelemetrySample


class PhysicsCanvas(QWidget):
    """支持鼠标直接交互的单轴刚体二维物理画布。"""

    manualDragStarted = Signal(float)
    manualAngleChanged = Signal(float)
    manualDragEnded = Signal()
    setpointDragged = Signal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(380, 220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)

        self._sample = TelemetrySample(
            0.0, 0.0, 15.0, 15.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, False, "PID"
        )
        self._torque_limit_mnm: float = 8.0
        self._status_code: str = "PAUSED"
        self._drag_mode: str | None = None  # "beam" | "target" | None
        self._hover_part: str | None = None
        self._interactive: bool = True

    def set_interactive(self, enabled: bool) -> None:
        """回放只读模式时禁用鼠标拖杆/拖目标，避免误操作。"""
        self._interactive = bool(enabled)
        if not self._interactive:
            self._drag_mode = None
            self._hover_part = None
            self.setCursor(Qt.ArrowCursor)
        self.update()

    def update_state(
        self,
        sample: TelemetrySample,
        torque_limit_mnm: float,
        status_code: str,
    ) -> None:
        self._sample = sample
        self._torque_limit_mnm = max(0.1, float(torque_limit_mnm))
        self._status_code = status_code
        self.update()

    # --- 几何辅助 ---

    def _geometry_metrics(self) -> tuple[QPointF, float, float]:
        w = float(self.width())
        h = float(self.height())
        cx = w * 0.50
        cy = (h - 24.0) * 0.51
        radius = min(w * 0.36, (h - 46.0) * 0.42)
        radius = max(72.0, radius)
        beam_half = radius * 0.80
        return QPointF(cx, cy), radius, beam_half

    def _target_handle_points(self, center: QPointF, radius: float) -> tuple[QPointF, QPointF]:
        rad = math.radians(self._sample.setpoint_deg)
        r = radius * 0.96
        dx = r * math.cos(rad)
        dy = r * math.sin(rad)
        p_right = QPointF(center.x() + dx, center.y() + dy)
        p_left = QPointF(center.x() - dx, center.y() - dy)
        return p_left, p_right

    @staticmethod
    def _point_to_segment_dist(p: QPointF, a: QPointF, b: QPointF) -> float:
        abx = b.x() - a.x()
        aby = b.y() - a.y()
        apx = p.x() - a.x()
        apy = p.y() - a.y()
        ab_len_sq = abx * abx + aby * aby
        if ab_len_sq < 1e-6:
            return math.hypot(apx, apy)
        t = max(0.0, min(1.0, (apx * abx + apy * aby) / ab_len_sq))
        proj_x = a.x() + t * abx
        proj_y = a.y() + t * aby
        return math.hypot(p.x() - proj_x, p.y() - proj_y)

    def _pointer_angle_deg(self, pos: QPointF, center: QPointF) -> float:
        dx = pos.x() - center.x()
        dy = pos.y() - center.y()
        if abs(dx) < 1e-4 and abs(dy) < 1e-4:
            return 0.0
        # 无论拖拽左臂还是右臂，都平滑映射到 [-85°, +85°] 且无翻转跳变
        if dx >= 0.0:
            ang = math.degrees(math.atan2(dy, dx))
        else:
            ang = math.degrees(math.atan2(-dy, -dx))
        return max(-85.0, min(85.0, ang))

    def _hit_test(self, pos: QPointF) -> str | None:
        center, radius, beam_half = self._geometry_metrics()
        p_left, p_right = self._target_handle_points(center, radius)

        # 优先命中目标角度拖拽手柄（左右两端均可拖）
        if math.hypot(pos.x() - p_right.x(), pos.y() - p_right.y()) <= 16.0:
            return "target"
        if math.hypot(pos.x() - p_left.x(), pos.y() - p_left.y()) <= 16.0:
            return "target"

        # 其次命中刚性横杆本体
        rad = math.radians(self._sample.theta_deg)
        bx = beam_half * math.cos(rad)
        by = beam_half * math.sin(rad)
        b_left = QPointF(center.x() - bx, center.y() - by)
        b_right = QPointF(center.x() + bx, center.y() + by)
        if self._point_to_segment_dist(pos, b_left, b_right) <= 22.0:
            return "beam"
        return None

    # --- 鼠标事件 ---

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self._interactive or event.button() != Qt.LeftButton:
            return
        pos = event.position()
        hit = self._hit_test(pos)
        center, _, _ = self._geometry_metrics()
        if hit == "target":
            self._drag_mode = "target"
            self.setCursor(Qt.ClosedHandCursor)
            ang = round(max(-60.0, min(60.0, self._pointer_angle_deg(pos, center))) * 2.0) / 2.0
            self.setpointDragged.emit(ang)
        elif hit == "beam":
            self._drag_mode = "beam"
            self.setCursor(Qt.ClosedHandCursor)
            ang = self._pointer_angle_deg(pos, center)
            self.manualDragStarted.emit(ang)
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self._interactive:
            return
        pos = event.position()
        center, _, _ = self._geometry_metrics()
        if self._drag_mode == "beam":
            ang = self._pointer_angle_deg(pos, center)
            self.manualAngleChanged.emit(ang)
            self.update()
            return
        if self._drag_mode == "target":
            ang = round(max(-60.0, min(60.0, self._pointer_angle_deg(pos, center))) * 2.0) / 2.0
            self.setpointDragged.emit(ang)
            self.update()
            return

        hit = self._hit_test(pos)
        if hit != self._hover_part:
            self._hover_part = hit
            self.setCursor(Qt.OpenHandCursor if hit is not None else Qt.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if not self._interactive or event.button() != Qt.LeftButton or self._drag_mode is None:
            return
        prev = self._drag_mode
        self._drag_mode = None
        self.setCursor(Qt.OpenHandCursor if self._hover_part else Qt.ArrowCursor)
        if prev == "beam":
            self.manualDragEnded.emit()
        self.update()

    # --- 矢量绘制辅助 ---

    @staticmethod
    def _draw_arrow_head(
        painter: QPainter,
        tip: QPointF,
        angle_rad: float,
        size: float,
        color: QColor,
    ) -> None:
        p1 = QPointF(
            tip.x() - size * math.cos(angle_rad - 0.45),
            tip.y() - size * math.sin(angle_rad - 0.45),
        )
        p2 = QPointF(
            tip.x() - size * math.cos(angle_rad + 0.45),
            tip.y() - size * math.sin(angle_rad + 0.45),
        )
        painter.save()
        painter.setBrush(QBrush(color))
        painter.setPen(Qt.NoPen)
        painter.drawPolygon(QPolygonF([tip, p1, p2]))
        painter.restore()

    def _draw_arc_vector(
        self,
        painter: QPainter,
        center: QPointF,
        arc_radius: float,
        start_deg_cw: float,
        sweep_deg_cw: float,
        color: QColor,
        pen_width: float = 3.0,
    ) -> None:
        """
        沿圆弧绘制方向箭头（顺时针角度为正，与屏幕坐标及横滚角一致）。
        注：Qt drawArc 采用逆时针角度，起点 0° 为 3 点钟方向，故 qt_angle = -cw_angle。
        """
        if abs(sweep_deg_cw) < 2.0:
            return
        rect = QRectF(
            center.x() - arc_radius,
            center.y() - arc_radius,
            2.0 * arc_radius,
            2.0 * arc_radius,
        )
        painter.save()
        pen = QPen(color, pen_width, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawArc(rect, int(round(-start_deg_cw * 16)), int(round(-sweep_deg_cw * 16)))

        end_cw = start_deg_cw + sweep_deg_cw
        end_rad = math.radians(end_cw)
        tip = QPointF(
            center.x() + arc_radius * math.cos(end_rad),
            center.y() + arc_radius * math.sin(end_rad),
        )
        tangent_rad = end_rad + (math.pi / 2.0 if sweep_deg_cw > 0 else -math.pi / 2.0)
        self._draw_arrow_head(painter, tip, tangent_rad, 8.5, color)
        painter.restore()

    def paintEvent(self, event) -> None:  # noqa: ANN001
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        w = float(self.width())
        h = float(self.height())
        center, radius, beam_half = self._geometry_metrics()

        # 1. 背景渐变与轻微工程网格
        bg = QLinearGradient(0, 0, 0, h)
        bg.setColorAt(0.0, QColor("#0E1522"))
        bg.setColorAt(1.0, QColor("#121C2C"))
        painter.fillRect(self.rect(), bg)

        grid_pen = QPen(QColor("#1B283C"), 1.0)
        painter.setPen(grid_pen)
        step = 32
        for x in range(step, int(w), step):
            painter.drawLine(x, 0, x, int(h))
        for y in range(step, int(h), step):
            painter.drawLine(0, y, int(w), y)

        # 2. 底部试验台底座支架
        stand_top = QPointF(center.x(), center.y() + 8)
        stand_bottom = min(h - 14.0, center.y() + radius * 0.92)
        base_half = max(36.0, radius * 0.36)
        stand_path = QPainterPath()
        stand_path.moveTo(center.x() - 7, stand_top.y())
        stand_path.lineTo(center.x() - 18, stand_bottom)
        stand_path.lineTo(center.x() + 18, stand_bottom)
        stand_path.lineTo(center.x() + 7, stand_top.y())
        stand_path.closeSubpath()
        painter.setPen(QPen(QColor("#334155"), 1.2))
        painter.setBrush(QColor("#1B2638"))
        painter.drawPath(stand_path)
        painter.setBrush(QColor("#243247"))
        painter.drawRoundedRect(
            QRectF(center.x() - base_half, stand_bottom - 4, base_half * 2, 10), 4, 4
        )

        # 3. 水平 0° 参考线与角度刻度盘（左右对称 -60° ~ +60° 刻度）
        painter.setPen(QPen(QColor("#334155"), 1.2, Qt.DashLine))
        painter.drawLine(
            QPointF(center.x() - radius * 1.08, center.y()),
            QPointF(center.x() + radius * 1.08, center.y()),
        )

        arc_rect = QRectF(center.x() - radius, center.y() - radius, 2 * radius, 2 * radius)
        painter.setPen(QPen(QColor("#28374E"), 1.4))
        # 右侧圆弧 (-60° ~ +60°) 与左侧圆弧
        painter.drawArc(arc_rect, -65 * 16, 130 * 16)
        painter.drawArc(arc_rect, 115 * 16, 130 * 16)

        tick_font = QFont("Consolas", 8)
        painter.setFont(tick_font)
        for deg in range(-60, 61, 5):
            is_major = deg % 15 == 0
            tick_len = 9.0 if is_major else 4.5
            rad = math.radians(deg)
            for side in (1.0, -1.0):
                c_val = side * math.cos(rad)
                s_val = side * math.sin(rad)
                p1 = QPointF(center.x() + (radius - tick_len) * c_val, center.y() + (radius - tick_len) * s_val)
                p2 = QPointF(center.x() + radius * c_val, center.y() + radius * s_val)
                painter.setPen(QPen(QColor("#475569" if is_major else "#2E3F57"), 1.3 if is_major else 1.0))
                painter.drawLine(p1, p2)

            if is_major and deg % 30 == 0 or deg in (-15, 15):
                lbl_r = radius + 18.0
                tx = center.x() + lbl_r * math.cos(rad)
                ty = center.y() + lbl_r * math.sin(rad)
                painter.setPen(QColor("#64748B"))
                sign = "+" if deg > 0 else ""
                painter.drawText(
                    QRectF(tx - 20, ty - 8, 40, 16), Qt.AlignCenter, f"{sign}{deg}°"
                )

        # 4. 目标角度虚线与可拖拽手柄（橙黄色）
        p_t_left, p_t_right = self._target_handle_points(center, radius)
        target_color = QColor("#F59E0B")
        target_pen = QPen(target_color, 2.0 if self._hover_part == "target" else 1.6, Qt.DashLine)
        painter.setPen(target_pen)
        painter.drawLine(p_t_left, p_t_right)

        for handle_pt in (p_t_left, p_t_right):
            is_active = self._drag_mode == "target" or self._hover_part == "target"
            hr = 7.5 if is_active else 5.5
            painter.setPen(QPen(QColor("#FEF3C7"), 1.6))
            painter.setBrush(QColor("#F59E0B"))
            painter.drawEllipse(handle_pt, hr, hr)

        # 5. 外部扰动力矩矢量（橙黄，置于上方外环，显式区分控制力矩）
        dist_mnm = self._sample.torque_dist_mnm
        if abs(dist_mnm) > 0.02:
            ratio_d = max(-1.0, min(1.0, dist_mnm / max(1.0, self._torque_limit_mnm)))
            sweep_d = ratio_d * 56.0
            if abs(sweep_d) < 10.0:
                sweep_d = math.copysign(10.0, dist_mnm)
            self._draw_arc_vector(
                painter,
                center,
                radius * 0.62,
                -90.0,
                sweep_d,
                QColor("#F59E0B"),
                pen_width=3.2,
            )
            painter.setPen(QColor("#FBBF24"))
            painter.setFont(QFont("Microsoft YaHei UI", 8, QFont.Bold))
            painter.drawText(
                QRectF(center.x() - 80, center.y() - radius * 0.62 - 22, 160, 18),
                Qt.AlignCenter,
                f"外扰 {dist_mnm:+.2f} mN·m",
            )

        # 6. 控制力矩弧形指示（青蓝 / 饱和时红，置于上方内环，完全避开底部底座支架）
        ctrl_mnm = self._sample.torque_sat_mnm
        ctrl_color = QColor("#EF4444") if self._sample.saturated else QColor("#22D3EE")
        if abs(ctrl_mnm) > 0.02:
            ratio_c = max(-1.0, min(1.0, ctrl_mnm / self._torque_limit_mnm))
            sweep_c = ratio_c * 62.0
            if abs(sweep_c) < 10.0:
                sweep_c = math.copysign(10.0, ctrl_mnm)
            self._draw_arc_vector(
                painter,
                center,
                radius * 0.40,
                -90.0,
                sweep_c,
                ctrl_color,
                pen_width=3.0,
            )

        # 7. 旋转方向与角速度弧形指示（淡紫/青绿）
        omega = self._sample.omega_deg_s
        if abs(omega) > 2.0:
            ratio_w = max(-1.0, min(1.0, omega / 260.0))
            sweep_w = ratio_w * 48.0
            if abs(sweep_w) < 8.0:
                sweep_w = math.copysign(8.0, omega)
            self._draw_arc_vector(
                painter,
                center,
                radius * 0.72,
                -25.0 if omega > 0 else 25.0,
                sweep_w,
                QColor("#A78BFA"),
                pen_width=2.2,
            )

        # 8. 刚性旋转横杆 + 左右模拟旋翼（由真实角度 theta_deg 驱动）
        painter.save()
        painter.translate(center)
        painter.rotate(self._sample.theta_deg)

        # 稳定状态用翠绿描边、回放用淡紫、饱和用红、拖动/常态用青蓝
        if self._drag_mode == "beam":
            accent = QColor("#67E8F9")
        elif self._sample.saturated:
            accent = QColor("#EF4444")
        elif self._status_code == "REPLAY":
            accent = QColor("#A78BFA")
        elif self._status_code == "STABLE":
            accent = QColor("#10B981")
        else:
            accent = QColor("#22D3EE")

        # 碳纤风主横杆
        beam_h = 10.0
        beam_rect = QRectF(-beam_half, -beam_h * 0.5, beam_half * 2.0, beam_h)
        beam_grad = QLinearGradient(0, -beam_h * 0.5, 0, beam_h * 0.5)
        beam_grad.setColorAt(0.0, QColor("#334155"))
        beam_grad.setColorAt(0.5, QColor("#1E293B"))
        beam_grad.setColorAt(1.0, QColor("#0F172A"))
        painter.setBrush(beam_grad)
        painter.setPen(QPen(accent, 2.0 if self._hover_part == "beam" else 1.5))
        painter.drawRoundedRect(beam_rect, 4.0, 4.0)

        # 中央飞控板模块示意
        fc_rect = QRectF(-22.0, -11.0, 44.0, 22.0)
        painter.setBrush(QColor("#162336"))
        painter.setPen(QPen(accent, 1.6))
        painter.drawRoundedRect(fc_rect, 5.0, 5.0)

        # 左右电机座与桨叶剪影
        for sign in (-1.0, 1.0):
            mx = sign * (beam_half - 6.0)
            painter.setBrush(QColor("#24344D"))
            painter.setPen(QPen(QColor("#64748B"), 1.2))
            painter.drawRoundedRect(QRectF(mx - 8.0, -13.0, 16.0, 15.0), 3.0, 3.0)
            # 桨盘线条
            painter.setPen(QPen(QColor("#94A3B8"), 2.2, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(QPointF(mx - 22.0, -15.0), QPointF(mx + 22.0, -15.0))

        # 差动控制推力矢量（与控制力矩物理一致：τ<0 逆时针 -> 右桨向上升力更强、左桨向下差动）
        if abs(ctrl_mnm) > 0.02:
            norm = min(1.0, abs(ctrl_mnm) / self._torque_limit_mnm)
            arrow_len = 14.0 + norm * (radius * 0.36)
            # 顺时针力矩 (+τ) 对应左端向上 (-y) 与右端向下 (+y)
            dir_left_y = -1.0 if ctrl_mnm > 0 else 1.0
            dir_right_y = 1.0 if ctrl_mnm > 0 else -1.0
            for mx, dy_sign in ((-(beam_half - 6.0), dir_left_y), (beam_half - 6.0, dir_right_y)):
                start = QPointF(mx, -17.0 if dy_sign < 0 else 6.0)
                end = QPointF(mx, start.y() + dy_sign * arrow_len)
                painter.setPen(QPen(ctrl_color, 2.8, Qt.SolidLine, Qt.RoundCap))
                painter.drawLine(start, end)
                self._draw_arrow_head(
                    painter, end, math.pi / 2.0 if dy_sign > 0 else -math.pi / 2.0, 8.0, ctrl_color
                )

        # 中心轴承圆点
        painter.setBrush(QColor("#0F172A"))
        painter.setPen(QPen(accent, 2.2))
        painter.drawEllipse(QPointF(0, 0), 6.5, 6.5)
        painter.setBrush(accent)
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(0, 0), 2.5, 2.5)
        painter.restore()

        # 9. 左上角与底部精简 HUD 信息层
        hud_font = QFont("Consolas", 9)
        painter.setFont(hud_font)
        hud_lines = [
            (f"θ = {self._sample.theta_deg:+6.2f}°", QColor("#22D3EE")),
            (f"θ_ref = {self._sample.setpoint_deg:+5.1f}°", QColor("#F59E0B")),
            (f"ω = {self._sample.omega_deg_s:+6.1f} °/s", QColor("#A78BFA")),
            (f"τ_ctrl = {ctrl_mnm:+5.2f} mN·m", ctrl_color),
        ]
        y_off = 12
        for text, col in hud_lines:
            painter.setPen(col)
            painter.drawText(14, y_off + 12, text)
            y_off += 17

        # 右上角当前交互反馈或饱和告警胶囊
        if self._status_code == "REPLAY":
            self._draw_pill(painter, w - 156, 10, 144, 24, "▶ 实验回放（只读）", "#4C1D95", "#EDE9FE")
        elif self._drag_mode == "beam":
            self._draw_pill(painter, w - 188, 10, 176, 24, f"手动设定姿态 {self._sample.theta_deg:+.1f}°", "#0E7490", "#E0F2FE")
        elif self._drag_mode == "target":
            self._draw_pill(painter, w - 188, 10, 176, 24, f"拖动目标角度 {self._sample.setpoint_deg:+.1f}°", "#B45309", "#FEF3C7")
        elif self._sample.saturated:
            self._draw_pill(painter, w - 142, 10, 130, 24, "⚠ 执行器饱和限幅", "#991B1B", "#FEE2E2")
        else:
            painter.setPen(QColor("#64748B"))
            painter.setFont(QFont("Microsoft YaHei UI", 8))
            painter.drawText(QRectF(w - 165, 10, 153, 18), Qt.AlignRight | Qt.AlignVCenter, "右侧下沉为正 (+θ)")

        # 底部一行鼠标操作提示
        painter.setPen(QColor("#64748B"))
        painter.setFont(QFont("Microsoft YaHei UI", 8))
        bottom_hint = (
            "回放模式：只读复现真实记录时间戳与状态，不影响实时仿真 ｜ 可通过下方进度条拖动定位"
            if not self._interactive
            else "鼠标交互：拖动蓝色横杆 = 手动设定初始姿态（松开后恢复） ｜ 拖动橙色端点 = 调整目标角度"
        )
        painter.drawText(
            QRectF(12, h - 22, w - 24, 18),
            Qt.AlignLeft | Qt.AlignVCenter,
            bottom_hint,
        )

    @staticmethod
    def _draw_pill(
        painter: QPainter,
        x: float,
        y: float,
        w: float,
        h: float,
        text: str,
        bg_hex: str,
        fg_hex: str,
    ) -> None:
        painter.save()
        painter.setBrush(QColor(bg_hex))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(QRectF(x, y, w, h), 10, 10)
        painter.setPen(QColor(fg_hex))
        painter.setFont(QFont("Microsoft YaHei UI", 8, QFont.Bold))
        painter.drawText(QRectF(x, y, w, h), Qt.AlignCenter, text)
        painter.restore()
