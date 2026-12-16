"""
Palm Quad Lab V0.9「部件图鉴」自绘可点击掌心四轴顶视示意图控件。

特点：
- 纯 PySide6 QPainter 矢量抗锯齿绘制，无任何第三方绘图新依赖。
- 清晰展示四桨、四电机、X 型机架、中心分层电子栈（电池/电调/飞控/IMU/接收机）
  以及 6 类可选扩展部件（摄像头/测距/GPS/气压计/磁力计/光流，均用虚线标示意）。
- 左右两侧自适应排布 14 个编号引线标签，避免遮挡机身；
  同时支持点击机身部件本体或编号标签，均触发高亮并向外发出 partSelected 信号。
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
    QRadialGradient,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from parts_atlas_data import QuadPartInfo, build_parts_catalog


class PartsAtlasCanvas(QWidget):
    """可交互掌心四轴顶视示意图控件。"""

    partSelected = Signal(str)
    partHovered = Signal(str)

    def __init__(
        self,
        parts: tuple[QuadPartInfo, ...] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._parts: tuple[QuadPartInfo, ...] = parts if parts is not None else build_parts_catalog()
        self._parts_by_id: dict[str, QuadPartInfo] = {p.part_id: p for p in self._parts}
        self._selected_id: str = "fc"
        self._hovered_id: str | None = None
        self._filter_mode: str = "all"  # "all" | "core" | "optional"

        # 每次重算布局时缓存命中区与锚点
        self._callout_rects: dict[str, QRectF] = {}
        self._body_paths: dict[str, QPainterPath] = {}
        self._body_anchors: dict[str, QPointF] = {}
        self._body_click_points: dict[str, QPointF] = {}

        # 由顶层小件到底层大件的命中优先级，确保中心分层电子件精准点中
        self._hit_z_order: tuple[str, ...] = (
            "imu",
            "barometer",
            "camera",
            "rangefinder",
            "gps",
            "magnetometer",
            "optical_flow",
            "receiver",
            "motor",
            "fc",
            "esc",
            "battery",
            "frame",
            "propeller",
        )

        self.setMouseTracking(True)
        self.setMinimumSize(460, 420)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    # ------------------------------------------------------------------
    # 公共接口
    # ------------------------------------------------------------------

    @property
    def selected_part_id(self) -> str:
        return self._selected_id

    @property
    def filter_mode(self) -> str:
        return self._filter_mode

    def select_part(self, part_id: str, emit: bool = False) -> None:
        if part_id not in self._parts_by_id:
            return
        changed = (self._selected_id != part_id)
        self._selected_id = part_id
        self.update()
        if emit and changed:
            self.partSelected.emit(part_id)

    def set_filter_mode(self, mode: str) -> None:
        if mode not in ("all", "core", "optional"):
            return
        self._filter_mode = mode
        self._rebuild_geometry()
        self.update()

    def is_part_visible(self, part_id: str) -> bool:
        part = self._parts_by_id.get(part_id)
        if part is None:
            return False
        if self._filter_mode == "core":
            return part.category == "core"
        if self._filter_mode == "optional":
            return part.category == "optional"
        return True

    def part_hit_point(self, part_id: str) -> QPointF:
        """返回指定部件在机身示意图上的代表性可点击点（供交互与离线测试使用）。"""
        self._rebuild_geometry()
        return QPointF(self._body_click_points[part_id])

    def callout_hit_point(self, part_id: str) -> QPointF:
        """返回指定部件编号引线胶囊的中心点。"""
        self._rebuild_geometry()
        return self._callout_rects[part_id].center()

    def callout_rect(self, part_id: str) -> QRectF:
        """返回指定部件编号引线胶囊的矩形区域。"""
        self._rebuild_geometry()
        return QRectF(self._callout_rects[part_id])

    def hit_test(self, pos: QPointF) -> str | None:
        """测试画布坐标命中的部件 ID（优先编号胶囊，再按视觉层级测试机身部件）。"""
        self._rebuild_geometry()
        for part in self._parts:
            if not self.is_part_visible(part.part_id):
                continue
            rect = self._callout_rects.get(part.part_id)
            if rect is not None and rect.contains(pos):
                return part.part_id

        for pid in self._hit_z_order:
            if not self.is_part_visible(pid):
                continue
            path = self._body_paths.get(pid)
            if path is not None and path.contains(pos):
                return pid
        return None

    # ------------------------------------------------------------------
    # 几何计算
    # ------------------------------------------------------------------

    def _layout_metrics(self) -> tuple[float, float, float, float, float]:
        """返回 (cx, cy, R, badge_w, margin_x)。"""
        w = max(float(self.width()), 460.0)
        h = max(float(self.height()), 420.0)
        margin_x = 12.0
        badge_w = min(116.0, max(92.0, w * 0.165))
        usable_w = max(220.0, w - 2.0 * (margin_x + badge_w + 16.0))
        usable_h = max(240.0, h - 84.0)
        radius = min(usable_w, usable_h) * 0.44
        cx = w * 0.5
        cy = 40.0 + usable_h * 0.50
        return cx, cy, radius, badge_w, margin_x

    def _rebuild_geometry(self) -> None:
        cx, cy, r, badge_w, margin_x = self._layout_metrics()
        w = max(float(self.width()), 460.0)
        h = max(float(self.height()), 420.0)

        self._callout_rects.clear()
        self._body_paths.clear()
        self._body_anchors.clear()
        self._body_click_points.clear()

        # 1. 左右两侧编号标签排布（每侧 7 个，均匀纵向分布，绝不重叠）
        top_y = 44.0
        bot_y = h - 42.0
        slot_h = (bot_y - top_y) / 7.0
        badge_h = min(30.0, max(23.0, slot_h - 8.0))
        for part in self._parts:
            cy_slot = top_y + (part.callout_order + 0.5) * slot_h
            if part.callout_side == "left":
                bx = margin_x
            else:
                bx = w - margin_x - badge_w
            self._callout_rects[part.part_id] = QRectF(bx, cy_slot - badge_h * 0.5, badge_w, badge_h)

        # 2. 四角电机坐标
        arm_d = 0.62 * r
        motors = [
            QPointF(cx - arm_d, cy - arm_d),  # FL
            QPointF(cx + arm_d, cy - arm_d),  # FR
            QPointF(cx - arm_d, cy + arm_d),  # RL
            QPointF(cx + arm_d, cy + arm_d),  # RR
        ]
        prop_r = 0.34 * r
        motor_r = 0.125 * r

        # 螺旋桨命中路径（四个圆盘）
        prop_path = QPainterPath()
        for m in motors:
            prop_path.addEllipse(m, prop_r, prop_r)
        self._body_paths["propeller"] = prop_path
        self._body_anchors["propeller"] = QPointF(motors[0].x() - prop_r * 0.72, motors[0].y() - prop_r * 0.20)
        self._body_click_points["propeller"] = QPointF(motors[0].x() - prop_r * 0.62, motors[0].y() - prop_r * 0.55)

        # 电机命中路径（四个电机圆）
        motor_path = QPainterPath()
        for m in motors:
            motor_path.addEllipse(m, motor_r * 1.12, motor_r * 1.12)
        self._body_paths["motor"] = motor_path
        self._body_anchors["motor"] = QPointF(motors[2].x() - motor_r * 0.85, motors[2].y() - motor_r * 0.15)
        self._body_click_points["motor"] = QPointF(motors[2].x(), motors[2].y())

        # 机架命中路径（四条对角机臂 + 中心平台）
        frame_path = QPainterPath()
        arm_half = 0.068 * r
        for m in motors:
            dx = m.x() - cx
            dy = m.y() - cy
            length = math.hypot(dx, dy)
            nx = -dy / length * arm_half
            ny = dx / length * arm_half
            arm_poly = QPainterPath()
            arm_poly.moveTo(cx + nx, cy + ny)
            arm_poly.lineTo(m.x() + nx * 0.85, m.y() + ny * 0.85)
            arm_poly.lineTo(m.x() - nx * 0.85, m.y() - ny * 0.85)
            arm_poly.lineTo(cx - nx, cy - ny)
            arm_poly.closeSubpath()
            frame_path = frame_path.united(arm_poly)
        center_frame = QPainterPath()
        center_frame.addRoundedRect(QRectF(cx - 0.30 * r, cy - 0.33 * r, 0.60 * r, 0.66 * r), 0.10 * r, 0.10 * r)
        frame_path = frame_path.united(center_frame)
        self._body_paths["frame"] = frame_path
        self._body_anchors["frame"] = QPointF(cx - 0.38 * r, cy - 0.38 * r)
        self._body_click_points["frame"] = QPointF(cx - 0.36 * r, cy - 0.36 * r)

        # 电池（底层机腹轮廓，纵向略伸出机架上下边缘，清晰可点）
        bat_rect = QRectF(cx - 0.145 * r, cy - 0.43 * r, 0.29 * r, 0.86 * r)
        bat_path = QPainterPath()
        bat_path.addRoundedRect(bat_rect, 0.05 * r, 0.05 * r)
        self._body_paths["battery"] = bat_path
        self._body_anchors["battery"] = QPointF(cx - 0.145 * r, cy + 0.37 * r)
        self._body_click_points["battery"] = QPointF(cx - 0.04 * r, cy + 0.38 * r)

        # 电调（中心下层板，比飞控板略宽，四边露出）
        esc_rect = QRectF(cx - 0.255 * r, cy - 0.255 * r, 0.51 * r, 0.51 * r)
        esc_path = QPainterPath()
        esc_path.addRoundedRect(esc_rect, 0.055 * r, 0.055 * r)
        self._body_paths["esc"] = esc_path
        self._body_anchors["esc"] = QPointF(cx - 0.255 * r, cy - 0.11 * r)
        self._body_click_points["esc"] = QPointF(cx - 0.22 * r, cy - 0.11 * r)

        # 飞控（中心中层板）
        fc_rect = QRectF(cx - 0.185 * r, cy - 0.185 * r, 0.37 * r, 0.37 * r)
        fc_path = QPainterPath()
        fc_path.addRoundedRect(fc_rect, 0.045 * r, 0.045 * r)
        self._body_paths["fc"] = fc_path
        self._body_anchors["fc"] = QPointF(cx - 0.185 * r, cy + 0.04 * r)
        self._body_click_points["fc"] = QPointF(cx - 0.125 * r, cy - 0.08 * r)

        # IMU（中心顶层芯片）
        imu_rect = QRectF(cx - 0.072 * r, cy - 0.072 * r, 0.144 * r, 0.144 * r)
        imu_path = QPainterPath()
        imu_path.addRoundedRect(imu_rect, 0.022 * r, 0.022 * r)
        self._body_paths["imu"] = imu_path
        self._body_anchors["imu"] = QPointF(cx - 0.072 * r, cy + 0.02 * r)
        self._body_click_points["imu"] = QPointF(cx, cy)

        # 接收机（机身尾部偏左/中）
        rx_rect = QRectF(cx - 0.10 * r, cy + 0.26 * r, 0.20 * r, 0.11 * r)
        rx_path = QPainterPath()
        rx_path.addRoundedRect(rx_rect, 0.028 * r, 0.028 * r)
        self._body_paths["receiver"] = rx_path
        self._body_anchors["receiver"] = QPointF(cx + 0.10 * r, cy + 0.315 * r)
        self._body_click_points["receiver"] = rx_rect.center()

        # ---------------- 可选扩展模块（9 ~ 14） ----------------
        # 9. 摄像头（机头正前）
        cam_rect = QRectF(cx - 0.085 * r, cy - 0.39 * r, 0.17 * r, 0.115 * r)
        cam_path = QPainterPath()
        cam_path.addRoundedRect(cam_rect, 0.03 * r, 0.03 * r)
        self._body_paths["camera"] = cam_path
        self._body_anchors["camera"] = QPointF(cx + 0.085 * r, cy - 0.335 * r)
        self._body_click_points["camera"] = cam_rect.center()

        # 10. 测距传感器（机头右前侧）
        rng_rect = QRectF(cx + 0.135 * r, cy - 0.345 * r, 0.155 * r, 0.095 * r)
        rng_path = QPainterPath()
        rng_path.addRoundedRect(rng_rect, 0.025 * r, 0.025 * r)
        self._body_paths["rangefinder"] = rng_path
        self._body_anchors["rangefinder"] = QPointF(rng_rect.right(), rng_rect.center().y())
        self._body_click_points["rangefinder"] = rng_rect.center()

        # 11. GPS 模块（机身右侧靠前支架）
        gps_center = QPointF(cx + 0.38 * r, cy - 0.12 * r)
        gps_r = 0.098 * r
        gps_path = QPainterPath()
        gps_path.addEllipse(gps_center, gps_r, gps_r)
        self._body_paths["gps"] = gps_path
        self._body_anchors["gps"] = QPointF(gps_center.x() + gps_r, gps_center.y())
        self._body_click_points["gps"] = gps_center

        # 12. 气压计（飞控右侧小金属芯片）
        baro_rect = QRectF(cx + 0.095 * r, cy - 0.035 * r, 0.078 * r, 0.078 * r)
        baro_path = QPainterPath()
        baro_path.addRoundedRect(baro_rect, 0.015 * r, 0.015 * r)
        self._body_paths["barometer"] = baro_path
        self._body_anchors["barometer"] = QPointF(baro_rect.right(), baro_rect.center().y())
        self._body_click_points["barometer"] = baro_rect.center()

        # 13. 磁力计（机身右侧远离电源区）
        mag_center = QPointF(cx + 0.37 * r, cy + 0.14 * r)
        mag_r = 0.088 * r
        mag_path = QPainterPath()
        mag_path.addEllipse(mag_center, mag_r, mag_r)
        self._body_paths["magnetometer"] = mag_path
        self._body_anchors["magnetometer"] = QPointF(mag_center.x() + mag_r, mag_center.y())
        self._body_click_points["magnetometer"] = mag_center

        # 14. 光流传感器（机腹右后透视圈）
        flow_center = QPointF(cx + 0.21 * r, cy + 0.35 * r)
        flow_r = 0.085 * r
        flow_path = QPainterPath()
        flow_path.addEllipse(flow_center, flow_r, flow_r)
        self._body_paths["optical_flow"] = flow_path
        self._body_anchors["optical_flow"] = QPointF(flow_center.x() + flow_r, flow_center.y())
        self._body_click_points["optical_flow"] = flow_center

    # ------------------------------------------------------------------
    # 鼠标交互
    # ------------------------------------------------------------------

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        hit = self.hit_test(event.position())
        if hit != self._hovered_id:
            self._hovered_id = hit
            self.setCursor(Qt.PointingHandCursor if hit else Qt.ArrowCursor)
            self.partHovered.emit(hit or "")
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hovered_id is not None:
            self._hovered_id = None
            self.setCursor(Qt.ArrowCursor)
            self.partHovered.emit("")
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            hit = self.hit_test(event.position())
            if hit is not None:
                self._selected_id = hit
                self.update()
                self.partSelected.emit(hit)
                event.accept()
                return
        super().mousePressEvent(event)

    def resizeEvent(self, event) -> None:
        self._rebuild_geometry()
        super().resizeEvent(event)

    # ------------------------------------------------------------------
    # 绘制辅助
    # ------------------------------------------------------------------

    def _state_alpha(self, part_id: str) -> float:
        """返回部件当前可见强调度：选中=1.0，悬停=0.95，未选中略降暗以突出层次。"""
        if not self.is_part_visible(part_id):
            return 0.14
        if part_id == self._selected_id:
            return 1.0
        if part_id == self._hovered_id:
            return 0.94
        return 0.72

    def _accent(self, part_id: str, alpha: int = 255) -> QColor:
        c = QColor(self._parts_by_id[part_id].accent_hex)
        c.setAlpha(alpha)
        return c

    def _draw_glow(self, painter: QPainter, path: QPainterPath, part_id: str) -> None:
        """为选中或悬停的部件绘制柔和外发光轮廓。"""
        is_sel = (part_id == self._selected_id)
        is_hov = (part_id == self._hovered_id)
        if not (is_sel or is_hov) or not self.is_part_visible(part_id):
            return
        color = self._accent(part_id, 95 if is_sel else 55)
        painter.save()
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(color, 8.0 if is_sel else 5.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(path)
        painter.setPen(QPen(self._accent(part_id, 240 if is_sel else 170), 2.2))
        painter.drawPath(path)
        painter.restore()

    def paintEvent(self, event) -> None:
        del event
        self._rebuild_geometry()
        cx, cy, r, _badge_w, _margin_x = self._layout_metrics()
        w = float(self.width())
        h = float(self.height())

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        # 1. 深色工程背景 + 径向柔光 + 细格线
        self._paint_background(painter, w, h, cx, cy, r)

        # 2. 顶视方向标与底部图例
        self._paint_headers_and_legend(painter, w, h, cx)

        # 3. 掌心四轴各层（从底层到顶层）
        self._paint_battery(painter, cx, cy, r)
        self._paint_propellers(painter, cx, cy, r)
        self._paint_frame(painter, cx, cy, r)
        self._paint_motors(painter, cx, cy, r)
        self._paint_esc(painter, cx, cy, r)
        self._paint_fc(painter, cx, cy, r)
        self._paint_imu(painter, cx, cy, r)
        self._paint_receiver(painter, cx, cy, r)
        self._paint_optional_modules(painter, cx, cy, r)

        # 4. 折线引线与编号标签（非选中先画，选中最后置顶）
        self._paint_callouts(painter)

        painter.end()

    def _paint_background(
        self,
        painter: QPainter,
        w: float,
        h: float,
        cx: float,
        cy: float,
        r: float,
    ) -> None:
        bg_grad = QRadialGradient(cx, cy, max(w, h) * 0.65)
        bg_grad.setColorAt(0.0, QColor("#121C2C"))
        bg_grad.setColorAt(0.65, QColor("#0D1522"))
        bg_grad.setColorAt(1.0, QColor("#0A101A"))
        painter.fillRect(QRectF(0, 0, w, h), bg_grad)

        # 工程背景细格线
        grid_step = 28.0
        painter.setPen(QPen(QColor(34, 52, 78, 55), 1.0))
        x = (cx % grid_step)
        while x < w:
            painter.drawLine(QPointF(x, 0), QPointF(x, h))
            x += grid_step
        y = (cy % grid_step)
        while y < h:
            painter.drawLine(QPointF(0, y), QPointF(w, y))
            y += grid_step

        # 中心参考虚线圆与十字轴
        painter.setPen(QPen(QColor(56, 189, 248, 32), 1.0, Qt.DashLine))
        painter.drawEllipse(QPointF(cx, cy), r * 0.96, r * 0.96)
        painter.setPen(QPen(QColor(148, 163, 184, 30), 1.0, Qt.DotLine))
        painter.drawLine(QPointF(cx, cy - r * 1.02), QPointF(cx, cy + r * 1.02))
        painter.drawLine(QPointF(cx - r * 1.02, cy), QPointF(cx + r * 1.02, cy))

    def _paint_headers_and_legend(self, painter: QPainter, w: float, h: float, cx: float) -> None:
        # 机头方向胶囊
        pill_w = 166.0
        pill_h = 22.0
        pill = QRectF(cx - pill_w * 0.5, 10.0, pill_w, pill_h)
        painter.setBrush(QColor(22, 33, 50, 220))
        painter.setPen(QPen(QColor("#334155"), 1.0))
        painter.drawRoundedRect(pill, 11.0, 11.0)
        font_hdr = QFont("Microsoft YaHei UI", 8)
        font_hdr.setBold(True)
        painter.setFont(font_hdr)
        painter.setPen(QColor("#FBBF24"))
        painter.drawText(pill, Qt.AlignCenter, "▲ 机头方向（顶视示意）")

        # 底部状态/图例条
        leg_rect = QRectF(14.0, h - 28.0, w - 28.0, 20.0)
        font_leg = QFont("Microsoft YaHei UI", 8)
        painter.setFont(font_leg)
        painter.setPen(QColor("#94A3B8"))
        painter.drawText(
            leg_rect,
            Qt.AlignVCenter | Qt.AlignLeft,
            "实线框  核心部件      虚线框  选配部件",
        )
        painter.setPen(QColor("#64748B"))
        painter.drawText(
            leg_rect,
            Qt.AlignVCenter | Qt.AlignRight,
            "点击部件或编号查看详情",
        )

    def _paint_battery(self, painter: QPainter, cx: float, cy: float, r: float) -> None:
        a = self._state_alpha("battery")
        path = self._body_paths["battery"]
        self._draw_glow(painter, path, "battery")

        painter.save()
        painter.setOpacity(a)
        rect = QRectF(cx - 0.145 * r, cy - 0.43 * r, 0.29 * r, 0.86 * r)
        painter.setBrush(QColor(16, 185, 129, 36))
        painter.setPen(QPen(QColor("#10B981"), 1.6, Qt.DashLine))
        painter.drawRoundedRect(rect, 0.05 * r, 0.05 * r)

        # 电池绑带与机腹标识
        painter.setPen(QPen(QColor(16, 185, 129, 130), 1.2))
        painter.drawLine(QPointF(rect.left() + 4, cy + 0.36 * r), QPointF(rect.right() - 4, cy + 0.36 * r))
        f = QFont("Microsoft YaHei UI", 7)
        f.setBold(True)
        painter.setFont(f)
        painter.setPen(QColor("#6EE7B7"))
        painter.drawText(
            QRectF(rect.left(), cy + 0.355 * r, rect.width(), 0.075 * r),
            Qt.AlignCenter,
            "电池" if r >= 210 else "",
        )
        painter.restore()

    def _paint_propellers(self, painter: QPainter, cx: float, cy: float, r: float) -> None:
        a = self._state_alpha("propeller")
        arm_d = 0.62 * r
        prop_r = 0.34 * r
        motors = [
            (QPointF(cx - arm_d, cy - arm_d), True, True),    # FL, CW, front
            (QPointF(cx + arm_d, cy - arm_d), False, True),   # FR, CCW, front
            (QPointF(cx - arm_d, cy + arm_d), False, False),  # RL, CCW, rear
            (QPointF(cx + arm_d, cy + arm_d), True, False),   # RR, CW, rear
        ]

        self._draw_glow(painter, self._body_paths["propeller"], "propeller")

        painter.save()
        painter.setOpacity(a)
        for center, is_cw, is_front in motors:
            # 旋翼扫掠圆盘
            ring_col = QColor("#22D3EE") if is_front else QColor("#38BDF8")
            disc_grad = QRadialGradient(center, prop_r)
            disc_grad.setColorAt(0.0, QColor(ring_col.red(), ring_col.green(), ring_col.blue(), 14))
            disc_grad.setColorAt(0.75, QColor(ring_col.red(), ring_col.green(), ring_col.blue(), 34))
            disc_grad.setColorAt(1.0, QColor(ring_col.red(), ring_col.green(), ring_col.blue(), 70))
            painter.setBrush(disc_grad)
            painter.setPen(QPen(QColor(ring_col.red(), ring_col.green(), ring_col.blue(), 150), 1.4))
            painter.drawEllipse(center, prop_r, prop_r)

            # 双叶优雅螺旋桨轮廓
            painter.save()
            painter.translate(center)
            painter.rotate(28.0 if is_cw else -28.0)
            blade_grad = QLinearGradient(-prop_r * 0.9, 0, prop_r * 0.9, 0)
            blade_grad.setColorAt(0.0, QColor(103, 232, 249, 150))
            blade_grad.setColorAt(0.5, QColor(14, 165, 233, 200))
            blade_grad.setColorAt(1.0, QColor(103, 232, 249, 150))
            painter.setBrush(blade_grad)
            painter.setPen(QPen(QColor("#BAE6FD"), 1.0))

            for deg in (0.0, 180.0):
                painter.save()
                painter.rotate(deg)
                blade = QPainterPath()
                blade.moveTo(0.0, 0.0)
                blade.cubicTo(
                    prop_r * 0.25, -prop_r * 0.16,
                    prop_r * 0.72, -prop_r * 0.14,
                    prop_r * 0.92, -prop_r * 0.02,
                )
                blade.cubicTo(
                    prop_r * 0.95, prop_r * 0.06,
                    prop_r * 0.50, prop_r * 0.10,
                    0.0, 0.0,
                )
                painter.drawPath(blade)
                painter.restore()
            painter.restore()

            # 转向弧线示意（CW / CCW）
            arc_r = prop_r * 0.84
            arc_rect = QRectF(center.x() - arc_r, center.y() - arc_r, arc_r * 2, arc_r * 2)
            painter.setPen(QPen(QColor(186, 230, 253, 145), 1.2, Qt.DashLine))
            painter.drawArc(arc_rect, 30 * 16, 65 * 16)

        painter.restore()

    def _paint_frame(self, painter: QPainter, cx: float, cy: float, r: float) -> None:
        a = self._state_alpha("frame")
        path = self._body_paths["frame"]
        self._draw_glow(painter, path, "frame")

        painter.save()
        painter.setOpacity(a)
        grad = QLinearGradient(cx - r * 0.6, cy - r * 0.6, cx + r * 0.6, cy + r * 0.6)
        grad.setColorAt(0.0, QColor("#29374C"))
        grad.setColorAt(0.5, QColor("#1D283A"))
        grad.setColorAt(1.0, QColor("#151F2E"))
        painter.setBrush(grad)
        painter.setPen(QPen(QColor("#64748B"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(path)

        # 机臂减重装饰槽
        arm_d = 0.62 * r
        painter.setPen(QPen(QColor("#0F172A"), 2.4, Qt.SolidLine, Qt.RoundCap))
        for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            p1 = QPointF(cx + sx * arm_d * 0.48, cy + sy * arm_d * 0.48)
            p2 = QPointF(cx + sx * arm_d * 0.72, cy + sy * arm_d * 0.72)
            painter.drawLine(p1, p2)

        # 机头方向小三角装饰
        nose = QPainterPath()
        nose.moveTo(cx, cy - 0.315 * r)
        nose.lineTo(cx - 0.045 * r, cy - 0.27 * r)
        nose.lineTo(cx + 0.045 * r, cy - 0.27 * r)
        nose.closeSubpath()
        painter.setBrush(QColor("#F59E0B"))
        painter.setPen(Qt.NoPen)
        painter.drawPath(nose)
        painter.restore()

    def _paint_motors(self, painter: QPainter, cx: float, cy: float, r: float) -> None:
        a = self._state_alpha("motor")
        arm_d = 0.62 * r
        motor_r = 0.125 * r
        motors = (
            QPointF(cx - arm_d, cy - arm_d),
            QPointF(cx + arm_d, cy - arm_d),
            QPointF(cx - arm_d, cy + arm_d),
            QPointF(cx + arm_d, cy + arm_d),
        )
        self._draw_glow(painter, self._body_paths["motor"], "motor")

        painter.save()
        painter.setOpacity(a)
        for m in motors:
            # 电机外转子外壳
            painter.setBrush(QColor("#1E293B"))
            painter.setPen(QPen(QColor("#93C5FD"), 1.6))
            painter.drawEllipse(m, motor_r, motor_r)

            # 内部铜色绕组示意环
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#D97706"), 2.2, Qt.DotLine))
            painter.drawEllipse(m, motor_r * 0.62, motor_r * 0.62)

            # 中心电机轴帽
            painter.setBrush(QColor("#CBD5E1"))
            painter.setPen(QPen(QColor("#0F172A"), 1.0))
            painter.drawEllipse(m, motor_r * 0.26, motor_r * 0.26)
        painter.restore()

    def _paint_esc(self, painter: QPainter, cx: float, cy: float, r: float) -> None:
        a = self._state_alpha("esc")
        path = self._body_paths["esc"]
        self._draw_glow(painter, path, "esc")

        painter.save()
        painter.setOpacity(a)
        rect = QRectF(cx - 0.255 * r, cy - 0.255 * r, 0.51 * r, 0.51 * r)
        painter.setBrush(QColor("#10322E"))
        painter.setPen(QPen(QColor("#34D399"), 1.5))
        painter.drawRoundedRect(rect, 0.055 * r, 0.055 * r)

        # 四角焊盘小点示意
        painter.setBrush(QColor("#A7F3D0"))
        painter.setPen(Qt.NoPen)
        pad_off = 0.215 * r
        pad_r = max(2.2, 0.018 * r)
        for sx in (-1, 1):
            for sy in (-1, 1):
                painter.drawEllipse(QPointF(cx + sx * pad_off, cy + sy * pad_off), pad_r, pad_r)
        painter.restore()

    def _paint_fc(self, painter: QPainter, cx: float, cy: float, r: float) -> None:
        a = self._state_alpha("fc")
        path = self._body_paths["fc"]
        self._draw_glow(painter, path, "fc")

        painter.save()
        painter.setOpacity(a)
        rect = QRectF(cx - 0.185 * r, cy - 0.185 * r, 0.37 * r, 0.37 * r)
        painter.setBrush(QColor("#0F2942"))
        painter.setPen(QPen(QColor("#38BDF8"), 1.8))
        painter.drawRoundedRect(rect, 0.045 * r, 0.045 * r)

        # 飞控板丝印与安装孔
        painter.setPen(QPen(QColor(56, 189, 248, 95), 1.0))
        painter.drawLine(QPointF(cx - 0.13 * r, cy - 0.12 * r), QPointF(cx - 0.06 * r, cy - 0.12 * r))
        painter.drawLine(QPointF(cx - 0.13 * r, cy + 0.12 * r), QPointF(cx + 0.02 * r, cy + 0.12 * r))

        # 左侧 USB-C 轮廓示意
        usb_rect = QRectF(rect.left() - 0.02 * r, cy - 0.042 * r, 0.042 * r, 0.084 * r)
        painter.setBrush(QColor("#94A3B8"))
        painter.setPen(QPen(QColor("#1E293B"), 0.8))
        painter.drawRoundedRect(usb_rect, 2.0, 2.0)

        f = QFont("Consolas", 7)
        f.setBold(True)
        painter.setFont(f)
        painter.setPen(QColor("#7DD3FC"))
        if r >= 210:
            painter.drawText(QRectF(rect.left(), rect.top() + 1, rect.width(), 14), Qt.AlignCenter, "FC")
        painter.restore()

    def _paint_imu(self, painter: QPainter, cx: float, cy: float, r: float) -> None:
        a = self._state_alpha("imu")
        path = self._body_paths["imu"]
        self._draw_glow(painter, path, "imu")

        painter.save()
        painter.setOpacity(a)
        rect = QRectF(cx - 0.072 * r, cy - 0.072 * r, 0.144 * r, 0.144 * r)
        painter.setBrush(QColor("#451A03"))
        painter.setPen(QPen(QColor("#F59E0B"), 1.8))
        painter.drawRoundedRect(rect, 0.022 * r, 0.022 * r)

        # 微型三轴参考十字
        painter.setPen(QPen(QColor("#FDE68A"), 1.2))
        painter.drawLine(QPointF(cx, cy), QPointF(cx, cy - 0.045 * r))
        painter.drawLine(QPointF(cx, cy), QPointF(cx + 0.045 * r, cy))
        f = QFont("Consolas", 6)
        f.setBold(True)
        painter.setFont(f)
        painter.setPen(QColor("#FEF3C7"))
        painter.drawText(QRectF(rect.left(), cy + 1, rect.width(), rect.height() * 0.45), Qt.AlignCenter, "IMU")
        painter.restore()

    def _paint_receiver(self, painter: QPainter, cx: float, cy: float, r: float) -> None:
        a = self._state_alpha("receiver")
        path = self._body_paths["receiver"]
        self._draw_glow(painter, path, "receiver")

        painter.save()
        painter.setOpacity(a)
        rect = QRectF(cx - 0.10 * r, cy + 0.26 * r, 0.20 * r, 0.11 * r)
        painter.setBrush(QColor("#0C334E"))
        painter.setPen(QPen(QColor("#38BDF8"), 1.5))
        painter.drawRoundedRect(rect, 0.028 * r, 0.028 * r)

        # 尾部双天线 V 型示意
        painter.setPen(QPen(QColor("#7DD3FC"), 1.5, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(cx - 0.05 * r, rect.bottom()), QPointF(cx - 0.17 * r, rect.bottom() + 0.11 * r))
        painter.drawLine(QPointF(cx + 0.05 * r, rect.bottom()), QPointF(cx + 0.17 * r, rect.bottom() + 0.11 * r))

        f = QFont("Consolas", 7)
        f.setBold(True)
        painter.setFont(f)
        painter.setPen(QColor("#E0F2FE"))
        painter.drawText(rect, Qt.AlignCenter, "RX")
        painter.restore()

    def _paint_optional_modules(self, painter: QPainter, cx: float, cy: float, r: float) -> None:
        # 9. 摄像头
        self._paint_optional_box(
            painter,
            "camera",
            QRectF(cx - 0.085 * r, cy - 0.39 * r, 0.17 * r, 0.115 * r),
            "CAM",
            extra="camera",
            r=r,
        )
        # 10. 测距
        self._paint_optional_box(
            painter,
            "rangefinder",
            QRectF(cx + 0.135 * r, cy - 0.345 * r, 0.155 * r, 0.095 * r),
            "ToF",
            extra="rangefinder",
            r=r,
        )
        # 11. GPS
        self._paint_optional_circle(
            painter,
            "gps",
            QPointF(cx + 0.38 * r, cy - 0.12 * r),
            0.098 * r,
            "GPS",
        )
        # 12. 气压计
        self._paint_optional_box(
            painter,
            "barometer",
            QRectF(cx + 0.095 * r, cy - 0.035 * r, 0.078 * r, 0.078 * r),
            "P",
            extra="baro",
            r=r,
        )
        # 13. 磁力计
        self._paint_optional_circle(
            painter,
            "magnetometer",
            QPointF(cx + 0.37 * r, cy + 0.14 * r),
            0.088 * r,
            "MAG",
        )
        # 14. 光流
        self._paint_optional_circle(
            painter,
            "optical_flow",
            QPointF(cx + 0.21 * r, cy + 0.35 * r),
            0.085 * r,
            "FLOW",
        )

    def _paint_optional_box(
        self,
        painter: QPainter,
        part_id: str,
        rect: QRectF,
        label: str,
        extra: str,
        r: float,
    ) -> None:
        a = self._state_alpha(part_id)
        path = self._body_paths[part_id]
        self._draw_glow(painter, path, part_id)

        painter.save()
        painter.setOpacity(a)
        col = self._accent(part_id)
        fill = QColor(col.red(), col.green(), col.blue(), 42)
        painter.setBrush(fill)
        painter.setPen(QPen(col, 1.5, Qt.DashLine))
        painter.drawRoundedRect(rect, 0.024 * r, 0.024 * r)

        if extra == "camera":
            # 前置镜头半圆示意
            lens = QRectF(rect.center().x() - 0.04 * r, rect.top() - 0.028 * r, 0.08 * r, 0.045 * r)
            painter.setBrush(QColor("#DDD6FE"))
            painter.setPen(QPen(col, 1.0))
            painter.drawEllipse(lens)
        elif extra == "rangefinder":
            # 轻柔测距扇形波束示意
            painter.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 110), 1.1, Qt.DotLine))
            painter.drawLine(QPointF(rect.center().x(), rect.top()), QPointF(rect.center().x() - 0.05 * r, rect.top() - 0.08 * r))
            painter.drawLine(QPointF(rect.center().x(), rect.top()), QPointF(rect.center().x() + 0.05 * r, rect.top() - 0.08 * r))

        f = QFont("Consolas", 6)
        f.setBold(True)
        painter.setFont(f)
        painter.setPen(QColor("#F8FAFC"))
        if rect.width() >= painter.fontMetrics().horizontalAdvance(label) + 2:
            painter.drawText(rect, Qt.AlignCenter, label)
        painter.restore()

    def _paint_optional_circle(
        self,
        painter: QPainter,
        part_id: str,
        center: QPointF,
        rad: float,
        label: str,
    ) -> None:
        a = self._state_alpha(part_id)
        path = self._body_paths[part_id]
        self._draw_glow(painter, path, part_id)

        painter.save()
        painter.setOpacity(a)
        col = self._accent(part_id)
        painter.setBrush(QColor(col.red(), col.green(), col.blue(), 38))
        painter.setPen(QPen(col, 1.5, Qt.DashLine))
        painter.drawEllipse(center, rad, rad)

        f = QFont("Consolas", 6)
        f.setBold(True)
        painter.setFont(f)
        painter.setPen(QColor("#F8FAFC"))
        painter.drawText(QRectF(center.x() - rad, center.y() - rad, rad * 2, rad * 2), Qt.AlignCenter, label)
        painter.restore()

    def _paint_callouts(self, painter: QPainter) -> None:
        ordered = [p for p in self._parts if p.part_id != self._selected_id]
        sel_part = self._parts_by_id.get(self._selected_id)
        if sel_part is not None:
            ordered.append(sel_part)

        font_num = QFont("Consolas", 8)
        font_num.setBold(True)
        font_lbl = QFont("Microsoft YaHei UI", 8)

        for part in ordered:
            visible = self.is_part_visible(part.part_id)
            is_sel = (part.part_id == self._selected_id) and visible
            is_hov = (part.part_id == self._hovered_id) and visible
            rect = self._callout_rects[part.part_id]
            anchor = self._body_anchors[part.part_id]
            accent = self._accent(part.part_id)

            painter.save()
            if not visible:
                painter.setOpacity(0.20)

            # 折线引线
            if part.callout_side == "left":
                edge_pt = QPointF(rect.right(), rect.center().y())
                elbow_x = rect.right() + 14.0
            else:
                edge_pt = QPointF(rect.left(), rect.center().y())
                elbow_x = rect.left() - 14.0
            elbow_pt = QPointF(elbow_x, rect.center().y())

            line_col = QColor(accent)
            if is_sel:
                line_col.setAlpha(245)
                line_w = 2.1
            elif is_hov:
                line_col.setAlpha(200)
                line_w = 1.6
            else:
                line_col.setAlpha(105)
                line_w = 1.1

            pen_style = Qt.SolidLine if part.category == "core" else Qt.DashLine
            painter.setPen(QPen(line_col, line_w, pen_style, Qt.RoundCap, Qt.RoundJoin))
            leader = QPainterPath()
            leader.moveTo(edge_pt)
            leader.lineTo(elbow_pt)
            leader.lineTo(anchor)
            painter.drawPath(leader)

            # 锚点小圆点
            painter.setBrush(line_col)
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(anchor, 3.2 if is_sel else 2.2, 3.2 if is_sel else 2.2)

            # 编号标签胶囊
            if is_sel:
                bg_col = QColor(accent.red(), accent.green(), accent.blue(), 62)
                border_col = accent
                border_w = 1.8
                text_col = QColor("#F8FAFC")
            elif is_hov:
                bg_col = QColor(30, 41, 59, 235)
                border_col = accent
                border_w = 1.3
                text_col = QColor("#F1F5F9")
            else:
                bg_col = QColor(18, 27, 41, 215)
                border_col = QColor("#334155") if part.category == "core" else QColor(148, 163, 184, 110)
                border_w = 1.0
                text_col = QColor("#CBD5E1")

            painter.setBrush(bg_col)
            painter.setPen(QPen(border_col, border_w, pen_style))
            painter.drawRoundedRect(rect, 6.0, 6.0)

            # 序号圆徽章
            circ_r = min(9.5, rect.height() * 0.36)
            circ_c = QPointF(rect.left() + circ_r + 6.0, rect.center().y())
            painter.setBrush(accent if is_sel else QColor(accent.red(), accent.green(), accent.blue(), 170))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(circ_c, circ_r, circ_r)

            painter.setFont(font_num)
            painter.setPen(QColor("#0B111B"))
            painter.drawText(
                QRectF(circ_c.x() - circ_r, circ_c.y() - circ_r, circ_r * 2, circ_r * 2),
                Qt.AlignCenter,
                str(part.number),
            )

            # 部件简称（选配项略微标示）
            font_lbl.setBold(is_sel)
            painter.setFont(font_lbl)
            painter.setPen(text_col)
            text_rect = QRectF(circ_c.x() + circ_r + 5.0, rect.top(), rect.width() - (circ_r * 2 + 13.0), rect.height())
            suffix = "" if part.category == "core" else "·选"
            painter.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft, f"{part.short_label}{suffix}")

            painter.restore()
