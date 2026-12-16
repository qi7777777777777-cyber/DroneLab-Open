"""
Palm Quad Lab — V0.8 可视化传感器实验室 3D 交互场景控件（纯软件 NumPy + QPainter）。

坐标系严格遵循航空 FRD（前-右-下）右手系，固定 yaw = 0°：
- ``+X``：机头（前，Forward），默认视角下偏向屏幕右方
- ``+Y``：机身右侧（右，Right），默认视角下指向屏幕右下方
- ``+Z``：垂直向下（下，Down），世界重力方向为 ``(0, 0, +1) g``
- ``+roll_deg``：右侧下沉（绕 ``+X`` 右手正旋）
- ``+pitch_deg``：机头抬起（绕 ``+Y`` 右手正旋）
- 旋转矩阵：``R = Ry(pitch) @ Rx(roll)``（``Rz(0) = I``）

核心教学体验：
- 实时 3D 立体四轴（真机身）与估计姿态虚线轮廓同屏对比，支持普通/自适应互补滤波切换；
- 示教三矢量：世界重力向下 ``g``、水平加速度 ``a``、加速度计误认为的“向下” ``-R @ f_body``，
  带重合双轨/合并标注与偏角扇形弧线；
- 跟随相机 + 无限滚动世界地面刻度网格 + 地面轨迹，体现位移与松手后匀速滑行；
- 鼠标左键拖动倾斜（±30° 松开保持）、右键拖动水平加速（±0.5g 松开回 0，方向与画面严格一致）、
  滚轮缩放、双击刹车；绘制严格只读，绝不推进物理。
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFocusEvent,
    QFont,
    QHideEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
    QWheelEvent,
)
from PySide6.QtWidgets import QApplication, QSizePolicy, QWidget


# 固定默认观察视角（右后上方偏侧面：+X 机头偏向屏幕右，+Y 右侧指向屏幕右下，抬头与右沉均极明显）
CAMERA_AZIM_DEG: float = 18.0
CAMERA_ELEV_DEG: float = 26.0
DEFAULT_CAMERA_DISTANCE: float = 4.35
MIN_CAMERA_DISTANCE: float = 2.65
MAX_CAMERA_DISTANCE: float = 7.60

# 几何与交互常量
GROUND_Z_FRD: float = 0.86          # FRD +Z 向下，参考地平面位于质心下方 0.86 单位
MAX_TILT_DEG: float = 30.0          # 左键拖动倾斜限幅 ±30°
MAX_ACCEL_G: float = 0.50           # 右键拖动水平加速度限幅 ±0.5g
TILT_DEG_PER_PX: float = 0.22       # 左键拖动灵敏度（度/像素）
ACCEL_PX_FOR_MAX_G: float = 120.0   # 右键拖动水平基准半径（像素 -> 0.5g）
VECTOR_SCALE: float = 1.12          # 1.0g 重力/误认向下 3D 矢量长度（世界单位）
ACCEL_VECTOR_SCALE: float = 2.45    # 水平加速度矢量视觉比例尺（0.2g -> 0.49 单位，清晰穿出机身外沿）
TRAIL_MAX_POINTS: int = 180         # 地面历史轨迹最多点数


def rotation_matrix_frd(roll_deg: float, pitch_deg: float) -> np.ndarray:
    """
    计算 FRD 右手系刚体姿态旋转矩阵 ``R = Rz(0) @ Ry(pitch) @ Rx(roll)``。

    - ``+roll_deg``：右侧下沉（``(0, +1, 0) -> (0, cos, +sin)``，``+Z`` 向下）。
    - ``+pitch_deg``：机头抬起（``(+1, 0, 0) -> (cos, 0, -sin)``，``-Z`` 向上）。
    - ``yaw`` 严格固定为 ``0``。
    """
    r = math.radians(float(roll_deg))
    p = math.radians(float(pitch_deg))
    cr, sr = math.cos(r), math.sin(r)
    cp, sp = math.cos(p), math.sin(p)

    rx = np.array(
        [
            [1.0, 0.0, 0.0],
            [0.0, cr, -sr],
            [0.0, sr, cr],
        ],
        dtype=np.float64,
    )
    ry = np.array(
        [
            [cp, 0.0, sp],
            [0.0, 1.0, 0.0],
            [-sp, 0.0, cp],
        ],
        dtype=np.float64,
    )
    return ry @ rx


@dataclass
class _SceneCamera:
    """固定斜视角跟随相机（仅支持滚轮缩放，保证机头始终偏向屏幕右侧）。"""

    azim_deg: float = CAMERA_AZIM_DEG
    elev_deg: float = CAMERA_ELEV_DEG
    distance: float = DEFAULT_CAMERA_DISTANCE

    def zoom(self, factor: float) -> None:
        self.distance = max(MIN_CAMERA_DISTANCE, min(MAX_CAMERA_DISTANCE, self.distance * float(factor)))

    def basis(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """
        返回 FRD 局部坐标系（以机体中心为原点）下的 ``(cam_pos, right_vec, up_vec, forward_vec)``。

        - ``azim_deg = 0`` 时相机位于机身正右上方 ``(0, +d*cos(el), -d*sin(el))``，机头 ``+X`` 指向屏幕正右。
        - ``azim_deg > 0`` 时相机向机尾方向偏转，机头 ``+X`` 仍偏向屏幕右（微上），右侧 ``+Y`` 指向屏幕右下。
        """
        az = math.radians(self.azim_deg)
        el = math.radians(self.elev_deg)
        ca, sa = math.cos(az), math.sin(az)
        ce, se = math.cos(el), math.sin(el)

        cam_pos = np.array(
            [
                -self.distance * ce * sa,
                self.distance * ce * ca,
                -self.distance * se,
            ],
            dtype=np.float64,
        )
        forward = -cam_pos / max(1e-9, float(np.linalg.norm(cam_pos)))
        world_up = np.array([0.0, 0.0, -1.0], dtype=np.float64)
        right = np.cross(forward, world_up)
        right /= max(1e-9, float(np.linalg.norm(right)))
        up = np.cross(right, forward)
        up /= max(1e-9, float(np.linalg.norm(up)))
        return cam_pos, right, up, forward

    def project(
        self,
        local_pts: np.ndarray,
        width: float,
        height: float,
        focal_scale: float = 1.46,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """将 ``(N, 3)`` FRD 局部点透视投影为 ``(sx, sy, depth_zc)``。"""
        cam_pos, right, up, forward = self.basis()
        rel = local_pts - cam_pos
        xc = rel @ right
        yc = rel @ up
        zc = rel @ forward

        safe_z = np.maximum(zc, 0.18)
        focal = min(width, height) * focal_scale
        cx = width * 0.49
        cy = height * 0.47
        sx = cx + focal * (xc / safe_z)
        sy = cy - focal * (yc / safe_z)
        return sx, sy, zc

    def screen_delta_to_world_xy(self, dx_px: float, dy_px: float) -> tuple[float, float]:
        """
        将屏幕平面位移 ``(dx_px, dy_px)``（向右为正、向下为正）精确反投影为
        FRD 世界水平面方向 ``(wx, wy)``，使屏幕拖动方向与水平加速度箭头方向严格一致。
        """
        az = math.radians(self.azim_deg)
        el = math.radians(self.elev_deg)
        ca, sa = math.cos(az), math.sin(az)
        se = max(0.18, math.sin(el))

        # 对应正向投影矩阵 M = [[ca, sa], [-sa*se, ca*se]] 的精确逆矩阵 M^{-1}
        wx = ca * dx_px - (sa / se) * dy_px
        wy = sa * dx_px + (ca / se) * dy_px
        return wx, wy


@dataclass(frozen=True)
class _FaceSpec:
    indices: tuple[int, ...]
    color: tuple[int, int, int]
    edge_color: tuple[int, int, int]
    alpha: int = 255
    edge_width: float = 0.85
    cull_backface: bool = True


class _QuadMeshBuilder:
    """构建立体掌心四轴三维刚体网格（机身、电池舱、飞控板、导流罩、机臂、电机座、实体桨）。"""

    def __init__(self) -> None:
        self._verts: list[tuple[float, float, float]] = []
        self._faces: list[_FaceSpec] = []

    def add_vertices(self, pts: Sequence[tuple[float, float, float]]) -> list[int]:
        base = len(self._verts)
        self._verts.extend((float(x), float(y), float(z)) for x, y, z in pts)
        return list(range(base, base + len(pts)))

    def add_extruded_polygon(
        self,
        xy_poly: Sequence[tuple[float, float]],
        z_top: float,
        z_bottom: float,
        *,
        top_color: tuple[int, int, int],
        bottom_color: tuple[int, int, int],
        side_color: tuple[int, int, int],
        edge_color: tuple[int, int, int] = (15, 23, 42),
        alpha: int = 255,
        edge_width: float = 0.85,
    ) -> None:
        n = len(xy_poly)
        if n < 3:
            return
        area2 = 0.0
        for i in range(n):
            x0, y0 = xy_poly[i]
            x1, y1 = xy_poly[(i + 1) % n]
            area2 += x0 * y1 - x1 * y0
        pts = list(xy_poly)
        if area2 > 0.0:
            pts.reverse()

        top_ids = self.add_vertices([(x, y, z_top) for x, y in pts])
        bot_ids = self.add_vertices([(x, y, z_bottom) for x, y in pts])

        self._faces.append(_FaceSpec(tuple(top_ids), top_color, edge_color, alpha=alpha, edge_width=edge_width))
        self._faces.append(
            _FaceSpec(tuple(reversed(bot_ids)), bottom_color, edge_color, alpha=alpha, edge_width=edge_width)
        )
        for i in range(n):
            j = (i + 1) % n
            self._faces.append(
                _FaceSpec(
                    (top_ids[i], bot_ids[i], bot_ids[j], top_ids[j]),
                    side_color,
                    edge_color,
                    alpha=alpha,
                    edge_width=edge_width,
                )
            )

    def add_box(
        self,
        x0: float,
        x1: float,
        y0: float,
        y1: float,
        z_top: float,
        z_bottom: float,
        *,
        top_color: tuple[int, int, int],
        bottom_color: tuple[int, int, int],
        side_color: tuple[int, int, int],
        edge_color: tuple[int, int, int] = (15, 23, 42),
        edge_width: float = 0.85,
    ) -> None:
        self.add_extruded_polygon(
            [(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
            z_top,
            z_bottom,
            top_color=top_color,
            bottom_color=bottom_color,
            side_color=side_color,
            edge_color=edge_color,
            edge_width=edge_width,
        )

    def add_arm_beam(
        self,
        p0: tuple[float, float],
        p1: tuple[float, float],
        half_width: float,
        z_top: float,
        z_bottom: float,
        *,
        top_color: tuple[int, int, int],
        bottom_color: tuple[int, int, int],
        side_color: tuple[int, int, int],
        edge_color: tuple[int, int, int] = (15, 23, 42),
    ) -> None:
        dx = p1[0] - p0[0]
        dy = p1[1] - p0[1]
        length = math.hypot(dx, dy)
        if length < 1e-6:
            return
        nx = -dy / length * half_width
        ny = dx / length * half_width
        poly = [
            (p0[0] + nx, p0[1] + ny),
            (p1[0] + nx, p1[1] + ny),
            (p1[0] - nx, p1[1] - ny),
            (p0[0] - nx, p0[1] - ny),
        ]
        self.add_extruded_polygon(
            poly,
            z_top,
            z_bottom,
            top_color=top_color,
            bottom_color=bottom_color,
            side_color=side_color,
            edge_color=edge_color,
            edge_width=0.9,
        )

    def add_cylinder(
        self,
        cx: float,
        cy: float,
        radius: float,
        z_top: float,
        z_bottom: float,
        segments: int,
        *,
        top_color: tuple[int, int, int],
        bottom_color: tuple[int, int, int],
        side_color: tuple[int, int, int],
        edge_color: tuple[int, int, int] = (15, 23, 42),
        edge_width: float = 0.75,
    ) -> None:
        poly = [
            (
                cx + radius * math.cos(2.0 * math.pi * k / segments),
                cy + radius * math.sin(2.0 * math.pi * k / segments),
            )
            for k in range(segments)
        ]
        self.add_extruded_polygon(
            poly,
            z_top,
            z_bottom,
            top_color=top_color,
            bottom_color=bottom_color,
            side_color=side_color,
            edge_color=edge_color,
            edge_width=edge_width,
        )

    def add_nose_canopy(self) -> None:
        """机头立体楔形高亮导流罩（+X 朝前，强调色与材质层次鲜明）。"""
        b0 = (0.12, -0.115, -0.056)
        b1 = (0.43, 0.00, -0.048)
        b2 = (0.12, 0.115, -0.056)
        b3 = (0.04, 0.00, -0.056)
        t0 = (0.15, -0.056, -0.126)
        t1 = (0.33, 0.00, -0.098)
        t2 = (0.15, 0.056, -0.126)

        ib0, ib1, ib2, ib3, it0, it1, it2 = self.add_vertices([b0, b1, b2, b3, t0, t1, t2])
        c_top = (252, 211, 77)
        c_side = (245, 158, 11)
        c_back = (217, 119, 6)
        c_edge = (120, 53, 15)

        self._faces.append(_FaceSpec((it0, it2, it1), c_top, c_edge, edge_width=1.0, cull_backface=False))
        self._faces.append(_FaceSpec((ib0, it0, it1, ib1), c_side, c_edge, edge_width=0.9, cull_backface=False))
        self._faces.append(_FaceSpec((ib1, it1, it2, ib2), c_side, c_edge, edge_width=0.9, cull_backface=False))
        self._faces.append(_FaceSpec((ib0, ib3, ib2, it2, it0), c_back, c_edge, edge_width=0.9, cull_backface=False))

    def build(self) -> tuple[np.ndarray, list[_FaceSpec]]:
        return np.array(self._verts, dtype=np.float64), self._faces


def _build_quad_mesh() -> tuple[np.ndarray, list[_FaceSpec], list[tuple[float, float, float, str]]]:
    """构造带厚度、材质层次与机头强调色的原创掌心四轴模型。"""
    b = _QuadMeshBuilder()

    # 1. 中央倒角八边形碳纤主机身
    chassis_xy = [
        (0.33, -0.10),
        (0.22, -0.21),
        (-0.22, -0.21),
        (-0.33, -0.10),
        (-0.33, 0.10),
        (-0.22, 0.21),
        (0.22, 0.21),
        (0.33, 0.10),
    ]
    b.add_extruded_polygon(
        chassis_xy,
        z_top=-0.056,
        z_bottom=0.056,
        top_color=(76, 98, 132),
        bottom_color=(26, 36, 52),
        side_color=(46, 64, 90),
        edge_color=(176, 194, 216),
        edge_width=1.0,
    )

    # 2. 机腹电池舱（增强厚度与上下区分）
    b.add_box(
        -0.21,
        0.19,
        -0.115,
        0.115,
        z_top=0.056,
        z_bottom=0.142,
        top_color=(30, 41, 59),
        bottom_color=(18, 25, 38),
        side_color=(36, 49, 70),
        edge_color=(71, 85, 105),
    )

    # 3. 顶面飞控 PCB + 中央 IMU 芯片块
    b.add_box(
        -0.19,
        0.13,
        -0.13,
        0.13,
        z_top=-0.092,
        z_bottom=-0.056,
        top_color=(30, 66, 114),
        bottom_color=(20, 42, 74),
        side_color=(24, 52, 92),
        edge_color=(96, 165, 250),
    )
    b.add_box(
        -0.075,
        0.045,
        -0.06,
        0.06,
        z_top=-0.114,
        z_bottom=-0.092,
        top_color=(30, 41, 59),
        bottom_color=(15, 23, 42),
        side_color=(51, 65, 85),
        edge_color=(251, 191, 36),
    )

    # 4. 机尾稳定块 (-X)
    b.add_box(
        -0.37,
        -0.27,
        -0.095,
        0.095,
        z_top=-0.080,
        z_bottom=0.026,
        top_color=(100, 116, 139),
        bottom_color=(51, 65, 85),
        side_color=(71, 85, 105),
        edge_color=(148, 163, 184),
    )

    # 5. 机头高亮楔形导流罩 (+X)
    b.add_nose_canopy()

    # 6. 四条 X 型立体机臂 + 四角电机座 + 双叶实体定桨
    arm_span = 0.68
    motors: list[tuple[float, float, float, str]] = [
        (+arm_span, -arm_span, 0.0, "FL"),
        (+arm_span, +arm_span, 0.0, "FR"),
        (-arm_span, -arm_span, 0.0, "RL"),
        (-arm_span, +arm_span, 0.0, "RR"),
    ]
    for mx, my, _mz, _tag in motors:
        is_front = mx > 0.0
        is_right = my > 0.0

        if is_front:
            arm_top = (182, 140, 74)
            arm_side = (98, 80, 56)
            arm_edge = (251, 191, 36)
        else:
            arm_top = (98, 120, 154)
            arm_side = (60, 76, 102)
            arm_edge = (165, 180, 200)

        b.add_arm_beam(
            (mx * 0.24, my * 0.24),
            (mx, my),
            half_width=0.056,
            z_top=-0.036,
            z_bottom=0.036,
            top_color=arm_top,
            bottom_color=(26, 36, 52),
            side_color=arm_side,
            edge_color=arm_edge,
        )

        if is_right:
            pod_top, pod_side, pod_bot, pod_edge = (52, 211, 153), (16, 185, 129), (6, 95, 70), (167, 243, 208)
        else:
            # 左侧采用钴蓝/钢蓝，与融合估计青色轮廓 (#22D3EE) 清晰拉开层次
            pod_top, pod_side, pod_bot, pod_edge = (96, 165, 250), (59, 130, 246), (30, 64, 175), (191, 219, 254)

        b.add_cylinder(
            mx,
            my,
            radius=0.116,
            z_top=-0.088,
            z_bottom=0.074,
            segments=10,
            top_color=pod_top,
            bottom_color=pod_bot,
            side_color=pod_side,
            edge_color=pod_edge,
            edge_width=0.8,
        )
        b.add_cylinder(
            mx,
            my,
            radius=0.042,
            z_top=-0.126,
            z_bottom=-0.088,
            segments=8,
            top_color=(226, 232, 240),
            bottom_color=(100, 116, 139),
            side_color=(148, 163, 184),
            edge_color=(248, 250, 252),
            edge_width=0.6,
        )

        blade_ang = math.radians(32.0 if (is_front ^ is_right) else -32.0)
        bx = math.cos(blade_ang) * 0.27
        by = math.sin(blade_ang) * 0.27
        b.add_arm_beam(
            (mx - bx, my - by),
            (mx + bx, my + by),
            half_width=0.025,
            z_top=-0.112,
            z_bottom=-0.098,
            top_color=(210, 220, 234) if is_front else (152, 168, 190),
            bottom_color=(71, 85, 105),
            side_color=(100, 116, 139),
            edge_color=pod_edge,
        )

    verts, faces = b.build()
    return verts, faces, motors


@dataclass
class _FrameSnapshot:
    """内部只读帧快照（兼容任意具备约定字段的 ImuFrame 或 SimpleNamespace）。"""

    t_s: float = 0.0
    roll_deg: float = 0.0
    pitch_deg: float = 0.0
    x_m: float = 0.0
    y_m: float = 0.0
    vx_ms: float = 0.0
    vy_ms: float = 0.0
    ax_g: float = 0.0
    ay_g: float = 0.0
    fx_g: float = 0.0
    fy_g: float = 0.0
    fz_g: float = -1.0
    gx_dps: float = 0.0
    gy_dps: float = 0.0
    gz_dps: float = 0.0
    acc_roll_deg: float = 0.0
    acc_pitch_deg: float = 0.0
    est_roll_deg: float = 0.0
    est_pitch_deg: float = 0.0
    adaptive_roll_deg: float = 0.0
    adaptive_pitch_deg: float = 0.0
    trust: float = 1.0

    @classmethod
    def from_obj(cls, frame: object | None) -> _FrameSnapshot:
        if frame is None:
            return cls()
        return cls(
            t_s=float(getattr(frame, "t_s", 0.0)),
            roll_deg=float(getattr(frame, "roll_deg", 0.0)),
            pitch_deg=float(getattr(frame, "pitch_deg", 0.0)),
            x_m=float(getattr(frame, "x_m", 0.0)),
            y_m=float(getattr(frame, "y_m", 0.0)),
            vx_ms=float(getattr(frame, "vx_ms", 0.0)),
            vy_ms=float(getattr(frame, "vy_ms", 0.0)),
            ax_g=float(getattr(frame, "ax_g", 0.0)),
            ay_g=float(getattr(frame, "ay_g", 0.0)),
            fx_g=float(getattr(frame, "fx_g", 0.0)),
            fy_g=float(getattr(frame, "fy_g", 0.0)),
            fz_g=float(getattr(frame, "fz_g", -1.0)),
            gx_dps=float(getattr(frame, "gx_dps", 0.0)),
            gy_dps=float(getattr(frame, "gy_dps", 0.0)),
            gz_dps=float(getattr(frame, "gz_dps", 0.0)),
            acc_roll_deg=float(getattr(frame, "acc_roll_deg", 0.0)),
            acc_pitch_deg=float(getattr(frame, "acc_pitch_deg", 0.0)),
            est_roll_deg=float(getattr(frame, "est_roll_deg", 0.0)),
            est_pitch_deg=float(getattr(frame, "est_pitch_deg", 0.0)),
            adaptive_roll_deg=float(getattr(frame, "adaptive_roll_deg", 0.0)),
            adaptive_pitch_deg=float(getattr(frame, "adaptive_pitch_deg", 0.0)),
            trust=float(getattr(frame, "trust", 1.0)),
        )


class VisualImuScene(QWidget):
    """
    V0.8 可视化传感器实验室 3D 交互场景控件。

    公开 API：
    - ``set_frame(frame)``：接收 ``ImuFrame``（只读消费，不推进物理）
    - ``set_options(*, show_vectors: bool, show_estimate: bool, adaptive: bool)``
    - Signals：``tiltRequested(float, float)``、``moveRequested(float, float)``、``brakeRequested()``
    """

    tiltRequested = Signal(float, float)  # (target_roll_deg, target_pitch_deg)
    moveRequested = Signal(float, float)  # (target_ax_g, target_ay_g)
    brakeRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(480, 280)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setContextMenuPolicy(Qt.PreventContextMenu)
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)

        # 显示选项（严格遵循默认约定）
        self._show_vectors: bool = True
        self._show_estimate: bool = True
        self._adaptive: bool = False

        # 当前只读帧与地面历史轨迹
        self._frame: _FrameSnapshot = _FrameSnapshot()
        self._has_frame: bool = False
        self._trail: deque[tuple[float, float]] = deque(maxlen=TRAIL_MAX_POINTS)
        self._trail.append((0.0, 0.0))

        # 跟随相机与三维模型预计算
        self._camera = _SceneCamera()
        self._verts_body, self._faces, self._motors = _build_quad_mesh()
        self._face_i0 = np.array([f.indices[0] for f in self._faces], dtype=np.int32)
        self._face_i1 = np.array([f.indices[1] for f in self._faces], dtype=np.int32)
        self._face_i2 = np.array([f.indices[2] for f in self._faces], dtype=np.int32)
        self._face_cull = np.array([f.cull_backface for f in self._faces], dtype=bool)

        # 4 组双层旋翼环（外护圈 + 内部细桨迹环）
        ring_segs = 24
        angles = np.linspace(0.0, 2.0 * math.pi, ring_segs, endpoint=False)
        self._rotor_rings_body: list[tuple[np.ndarray, np.ndarray, bool, bool]] = []
        for mx, my, _mz, _tag in self._motors:
            outer = np.column_stack(
                [
                    mx + 0.32 * np.cos(angles),
                    my + 0.32 * np.sin(angles),
                    np.full(ring_segs, -0.106, dtype=np.float64),
                ]
            )
            inner = np.column_stack(
                [
                    mx + 0.25 * np.cos(angles),
                    my + 0.25 * np.sin(angles),
                    np.full(ring_segs, -0.108, dtype=np.float64),
                ]
            )
            self._rotor_rings_body.append((outer, inner, mx > 0.0, my > 0.0))

        # 估计姿态虚线轮廓预计算（外扩 1.07x，贴合时不完全被真机身吞没）
        s = 1.07
        self._ghost_arms = [
            np.array([[-0.68 * s, -0.68 * s, -0.02], [0.68 * s, 0.68 * s, -0.02]], dtype=np.float64),
            np.array([[-0.68 * s, 0.68 * s, -0.02], [0.68 * s, -0.68 * s, -0.02]], dtype=np.float64),
        ]
        self._ghost_nose = np.array(
            [
                [0.14 * s, -0.14 * s, -0.05],
                [0.49 * s, 0.0, -0.05],
                [0.14 * s, 0.14 * s, -0.05],
            ],
            dtype=np.float64,
        )
        ghost_segs = 18
        g_ang = np.linspace(0.0, 2.0 * math.pi, ghost_segs, endpoint=False)
        self._ghost_rings: list[np.ndarray] = [
            np.column_stack(
                [
                    mx * s + 0.33 * np.cos(g_ang),
                    my * s + 0.33 * np.sin(g_ang),
                    np.full(ghost_segs, -0.106, dtype=np.float64),
                ]
            )
            for mx, my, _mz, _tag in self._motors
        ]
        # 水平参考外环（用于细微角度差对比）
        ref_segs = 40
        r_ang = np.linspace(0.0, 2.0 * math.pi, ref_segs, endpoint=False)
        self._ghost_horizon_ring = np.column_stack(
            [
                1.08 * np.cos(r_ang),
                1.08 * np.sin(r_ang),
                np.zeros(ref_segs, dtype=np.float64),
            ]
        )

        # 地面阴影凸包参考点
        self._shadow_hull_body = np.array(
            [
                [0.44, 0.0, 0.0],
                [0.72, 0.72, 0.0],
                [-0.72, 0.72, 0.0],
                [-0.40, 0.0, 0.0],
                [-0.72, -0.72, 0.0],
                [0.72, -0.72, 0.0],
            ],
            dtype=np.float64,
        )

        # 双光源方向（FRD：左前上方主光 + 右后上方柔和补光）
        l1 = np.array([0.38, -0.44, -0.81], dtype=np.float64)
        self._light_main = l1 / np.linalg.norm(l1)
        l2 = np.array([-0.48, 0.62, -0.62], dtype=np.float64)
        self._light_fill = l2 / np.linalg.norm(l2)

        # 鼠标交互状态
        self._left_dragging: bool = False
        self._left_start_pos: QPointF = QPointF()
        self._left_start_roll: float = 0.0
        self._left_start_pitch: float = 0.0
        self._last_requested_roll: float = 0.0
        self._last_requested_pitch: float = 0.0

        self._right_dragging: bool = False
        self._right_start_pos: QPointF = QPointF()
        self._right_curr_pos: QPointF = QPointF()
        self._right_target_ax: float = 0.0
        self._right_target_ay: float = 0.0

    # --- 公共 API ---

    def reset_trail(self) -> None:
        """清空地面历史轨迹（供页面在重置或定格切换预设时调用）。"""
        self._trail.clear()
        self._trail.append((self._frame.x_m, self._frame.y_m))
        self.update()

    def set_frame(self, frame: object | None) -> None:
        """接收最新一帧 ImuFrame（只读渲染，绝不推进物理）。"""
        prev = self._frame
        had_frame = self._has_frame
        snap = _FrameSnapshot.from_obj(frame)
        self._has_frame = frame is not None

        dist = math.hypot(snap.x_m - prev.x_m, snap.y_m - prev.y_m)
        dt = snap.t_s - prev.t_s

        # 以下情况视为重置或跨预设跳转，自动清空旧轨迹避免跨场景连线残留：
        # 1) 传入 None 或首次进入；
        # 2) 时间回退或归零；
        # 3) 同时间戳但位置跳变（如 t=2.5s 定格对比不同预设）；
        # 4) 单步位置瞬移超过物理合理速度。
        should_reset_trail = (
            frame is None
            or not had_frame
            or dt < -1e-6
            or (snap.t_s == 0.0 and prev.t_s > 0.0)
            or (abs(dt) <= 1e-6 and dist > 0.02)
            or (dist > max(0.35, 15.0 * max(1e-3, dt)))
        )

        if should_reset_trail:
            self._trail.clear()
            self._trail.append((snap.x_m, snap.y_m))
        else:
            if not self._trail:
                self._trail.append((snap.x_m, snap.y_m))
            else:
                lx, ly = self._trail[-1]
                if math.hypot(snap.x_m - lx, snap.y_m - ly) >= 0.025:
                    self._trail.append((snap.x_m, snap.y_m))

        self._frame = snap
        self.update()

    def set_options(
        self,
        *,
        show_vectors: bool | None = None,
        show_estimate: bool | None = None,
        adaptive: bool | None = None,
    ) -> None:
        """更新显示选项（矢量、估计轮廓、普通/自适应模式）。"""
        changed = False
        if show_vectors is not None and bool(show_vectors) != self._show_vectors:
            self._show_vectors = bool(show_vectors)
            changed = True
        if show_estimate is not None and bool(show_estimate) != self._show_estimate:
            self._show_estimate = bool(show_estimate)
            changed = True
        if adaptive is not None and bool(adaptive) != self._adaptive:
            self._adaptive = bool(adaptive)
            changed = True
        if changed:
            self.update()

    # --- 只读辅助属性（供外部测试与验收核对） ---

    @property
    def show_vectors(self) -> bool:
        return self._show_vectors

    @property
    def show_estimate(self) -> bool:
        return self._show_estimate

    @property
    def adaptive(self) -> bool:
        return self._adaptive

    @property
    def camera_distance(self) -> float:
        return self._camera.distance

    @property
    def trail_length(self) -> int:
        return len(self._trail)

    def _cancel_active_drags(self, *, emit_zero_move: bool = True) -> None:
        """清理进行中的鼠标拖动状态，防止失焦/隐藏/丢释放事件造成幽灵推力。"""
        need_update = False
        if self._right_dragging:
            self._right_dragging = False
            self._right_target_ax = 0.0
            self._right_target_ay = 0.0
            need_update = True
            if emit_zero_move:
                self.moveRequested.emit(0.0, 0.0)
        if self._left_dragging:
            self._left_dragging = False
            need_update = True
        if need_update:
            self.setCursor(Qt.OpenHandCursor)
            self.update()

    def screen_delta_to_accel(self, dx_px: float, dy_px: float) -> tuple[float, float]:
        """将右键拖动屏幕位移（像素）转换为与画面方向一致的水平加速度 ``(ax_g, ay_g)``（限幅 ±0.5g）。"""
        wx, wy = self._camera.screen_delta_to_world_xy(dx_px, dy_px)
        scale = MAX_ACCEL_G / ACCEL_PX_FOR_MAX_G
        ax = max(-MAX_ACCEL_G, min(MAX_ACCEL_G, wx * scale))
        ay = max(-MAX_ACCEL_G, min(MAX_ACCEL_G, wy * scale))
        return ax, ay

    # --- 鼠标交互 ---

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._left_dragging = True
            self._left_start_pos = event.position()
            # 从当前帧真实姿态起拖，避免演示结束后再拖拽发生角度跳变
            self._left_start_roll = max(-MAX_TILT_DEG, min(MAX_TILT_DEG, self._frame.roll_deg))
            self._left_start_pitch = max(-MAX_TILT_DEG, min(MAX_TILT_DEG, self._frame.pitch_deg))
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return

        if event.button() == Qt.RightButton:
            self._right_dragging = True
            self._right_start_pos = event.position()
            self._right_curr_pos = event.position()
            self._right_target_ax = 0.0
            self._right_target_ay = 0.0
            self.setCursor(Qt.SizeAllCursor)
            self.update()
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        buttons = event.buttons()
        if self._left_dragging:
            if not (buttons & Qt.LeftButton):
                self._left_dragging = False
                self.setCursor(Qt.OpenHandCursor)
                event.accept()
                return
            dx = pos.x() - self._left_start_pos.x()
            dy = pos.y() - self._left_start_pos.y()
            # 向右拖 -> 右侧下沉 (+roll)；向上拖 -> 机头抬起 (+pitch)
            target_roll = max(-MAX_TILT_DEG, min(MAX_TILT_DEG, self._left_start_roll + dx * TILT_DEG_PER_PX))
            target_pitch = max(-MAX_TILT_DEG, min(MAX_TILT_DEG, self._left_start_pitch - dy * TILT_DEG_PER_PX))
            self._last_requested_roll = target_roll
            self._last_requested_pitch = target_pitch
            self.tiltRequested.emit(float(target_roll), float(target_pitch))
            event.accept()
            return

        if self._right_dragging:
            if not (buttons & Qt.RightButton):
                self._cancel_active_drags(emit_zero_move=True)
                event.accept()
                return
            self._right_curr_pos = pos
            dx = pos.x() - self._right_start_pos.x()
            dy = pos.y() - self._right_start_pos.y()
            ax_g, ay_g = self.screen_delta_to_accel(dx, dy)
            self._right_target_ax = ax_g
            self._right_target_ay = ay_g
            self.moveRequested.emit(float(ax_g), float(ay_g))
            self.update()
            event.accept()
            return

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and self._left_dragging:
            # 左拖松开保持当前目标角度，不归零
            self._left_dragging = False
            self.setCursor(Qt.OpenHandCursor)
            event.accept()
            return

        if event.button() == Qt.RightButton and self._right_dragging:
            # 右拖松手加速度立即回 0，让平台保持速度继续滑行
            self._right_dragging = False
            self._right_target_ax = 0.0
            self._right_target_ay = 0.0
            self.setCursor(Qt.OpenHandCursor)
            self.moveRequested.emit(0.0, 0.0)
            self.update()
            event.accept()
            return

        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() in (Qt.LeftButton, Qt.RightButton):
            if self._right_dragging:
                self._right_dragging = False
                self._right_target_ax = 0.0
                self._right_target_ay = 0.0
                self.moveRequested.emit(0.0, 0.0)
            self._left_dragging = False
            self.setCursor(Qt.OpenHandCursor)
            self.brakeRequested.emit()
            self.update()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta != 0:
            factor = 0.90 if delta > 0 else 1.11
            self._camera.zoom(factor)
            self.update()
            event.accept()
            return
        super().wheelEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        self._cancel_active_drags(emit_zero_move=True)
        super().focusOutEvent(event)

    def hideEvent(self, event: QHideEvent) -> None:
        self._cancel_active_drags(emit_zero_move=True)
        super().hideEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        if self._right_dragging and not (QApplication.mouseButtons() & Qt.RightButton):
            self._cancel_active_drags(emit_zero_move=True)
        elif self._left_dragging and not (QApplication.mouseButtons() & Qt.LeftButton):
            self._cancel_active_drags(emit_zero_move=False)
        super().leaveEvent(event)

    def changeEvent(self, event: QEvent) -> None:
        if event.type() in (QEvent.Type.WindowDeactivate, QEvent.Type.ActivationChange):
            if not self.isActiveWindow():
                self._cancel_active_drags(emit_zero_move=True)
        super().changeEvent(event)

    # --- 实时三维软件渲染（严格只读，不推进物理） ---

    def paintEvent(self, _event) -> None:  # noqa: ANN001
        w = float(max(1, self.width()))
        h = float(max(1, self.height()))

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        # 1. 深蓝黑太空工程背景 + 柔和径向光晕
        self._draw_background(painter, w, h)

        rot_true = rotation_matrix_frd(self._frame.roll_deg, self._frame.pitch_deg)
        cam_pos, _r_cam, _u_cam, _f_cam = self._camera.basis()

        # 2. 滚动世界地面刻度网格、历史轨迹、速度投影与机体柔和阴影
        self._draw_ground_and_trail(painter, w, h, rot_true)

        # 3. 估计姿态虚线参考（若开启，先绘制背向水平参考外环，主体虚线叠加更立体）
        if self._show_estimate:
            est_roll, est_pitch = self._active_estimate_angles()
            rot_est = rotation_matrix_frd(est_roll, est_pitch)
            self._draw_estimate_horizon_ring(painter, w, h, rot_est)

        # 4. 立体掌心四轴真机身（深度排序画家算法 + 双光源明暗 + 4 组细致双层旋翼环）
        quad_bbox = self._draw_quad_mesh(painter, w, h, rot_true, cam_pos)

        # 5. 估计姿态虚线机身轮廓（与真机身直接对比“真歪还是被骗”）
        if self._show_estimate:
            est_roll, est_pitch = self._active_estimate_angles()
            rot_est = rotation_matrix_frd(est_roll, est_pitch)
            self._draw_estimate_ghost(painter, w, h, rot_est)

        # 6. 示教三矢量（世界重力向下、水平加速度、加速度计误认“向下”-R(f)）
        if self._show_vectors:
            self._draw_teaching_vectors(painter, w, h, rot_true, quad_bbox)

        # 7. 右键拖动拉力指示线（仅拖拽时出现）
        if self._right_dragging:
            self._draw_right_drag_cue(painter)

        # 8. 克制角落图例与状态（不挡机身，无大段说明或控制面板）
        self._draw_compact_hud(painter, w, h)

        painter.end()

    def _active_estimate_angles(self) -> tuple[float, float]:
        if self._adaptive:
            return self._frame.adaptive_roll_deg, self._frame.adaptive_pitch_deg
        return self._frame.est_roll_deg, self._frame.est_pitch_deg

    def _draw_background(self, painter: QPainter, w: float, h: float) -> None:
        bg = QLinearGradient(0.0, 0.0, 0.0, h)
        bg.setColorAt(0.0, QColor("#070C16"))
        bg.setColorAt(0.52, QColor("#0C1526"))
        bg.setColorAt(1.0, QColor("#080E1B"))
        painter.fillRect(self.rect(), bg)

        glow = QRadialGradient(w * 0.49, h * 0.47, min(w, h) * 0.62)
        glow.setColorAt(0.0, QColor(14, 165, 233, 28))
        glow.setColorAt(0.55, QColor(30, 58, 138, 12))
        glow.setColorAt(1.0, QColor(7, 12, 22, 0))
        painter.fillRect(self.rect(), glow)

    def _draw_ground_and_trail(self, painter: QPainter, w: float, h: float, rot_true: np.ndarray) -> None:
        x_m = self._frame.x_m
        y_m = self._frame.y_m

        # 无限滚动世界网格（每 0.5 m 一格，1.0 m 主刻度，边缘按距离柔和淡出）
        grid_step = 0.5
        half_span = 3.0
        ix_min = math.floor((x_m - half_span) / grid_step)
        ix_max = math.ceil((x_m + half_span) / grid_step)
        iy_min = math.floor((y_m - half_span) / grid_step)
        iy_max = math.ceil((y_m + half_span) / grid_step)

        seg_starts: list[list[float]] = []
        seg_ends: list[list[float]] = []
        seg_meta: list[tuple[bool, float]] = []  # (is_major, norm_dist)

        # 沿 Y 方向延伸的 X 刻度线
        for ix in range(ix_min, ix_max + 1):
            wx = ix * grid_step
            rx = wx - x_m
            if abs(rx) > half_span + 0.05:
                continue
            is_major = (ix % 2 == 0)
            seg_starts.append([rx, -half_span, GROUND_Z_FRD])
            seg_ends.append([rx, half_span, GROUND_Z_FRD])
            seg_meta.append((is_major, abs(rx) / half_span))

        # 沿 X 方向延伸的 Y 刻度线
        for iy in range(iy_min, iy_max + 1):
            wy = iy * grid_step
            ry = wy - y_m
            if abs(ry) > half_span + 0.05:
                continue
            is_major = (iy % 2 == 0)
            seg_starts.append([-half_span, ry, GROUND_Z_FRD])
            seg_ends.append([half_span, ry, GROUND_Z_FRD])
            seg_meta.append((is_major, abs(ry) / half_span))

        if seg_starts:
            all_pts = np.array(seg_starts + seg_ends, dtype=np.float64)
            gsx, gsy, gzc = self._camera.project(all_pts, w, h)
            n = len(seg_starts)
            for k in range(n):
                if gzc[k] > 0.25 and gzc[k + n] > 0.25:
                    is_major, nd = seg_meta[k]
                    fade = max(0.08, 1.0 - nd * 0.82)
                    if is_major:
                        col = QColor(71, 104, 148, int(round(135 * fade)))
                        pen_w = 1.15
                    else:
                        col = QColor(42, 62, 92, int(round(88 * fade)))
                        pen_w = 0.85
                    painter.setPen(QPen(col, pen_w))
                    painter.drawLine(
                        QPointF(float(gsx[k]), float(gsy[k])),
                        QPointF(float(gsx[k + n]), float(gsy[k + n])),
                    )

        # 世界地面整数米刻度小标（增强平移滑行参照感）
        tick_pts: list[list[float]] = []
        tick_labels: list[str] = []
        ix_m0 = math.floor(x_m - 2.2)
        ix_m1 = math.ceil(x_m + 2.2)
        iy_m0 = math.floor(y_m - 2.2)
        iy_m1 = math.ceil(y_m + 2.2)
        for ix in range(ix_m0, ix_m1 + 1):
            for iy in range(iy_m0, iy_m1 + 1):
                rx = float(ix) - x_m
                ry = float(iy) - y_m
                if math.hypot(rx, ry) <= 2.45:
                    tick_pts.append([rx, ry, GROUND_Z_FRD])
                    if ix == 0 and iy == 0:
                        tick_labels.append("O(0,0)")
                    elif iy == 0:
                        tick_labels.append(f"X{ix:+d}m")
                    elif ix == 0:
                        tick_labels.append(f"Y{iy:+d}m")
                    else:
                        tick_labels.append("")

        if tick_pts:
            tsx, tsy, tzc = self._camera.project(np.array(tick_pts, dtype=np.float64), w, h)
            tick_font = QFont("Microsoft YaHei UI", 7)
            painter.setFont(tick_font)
            for i, lbl in enumerate(tick_labels):
                if tzc[i] <= 0.3:
                    continue
                px, py = float(tsx[i]), float(tsy[i])
                # 超出安全可视区不绘文字，避免缩放变化时出现半截裁切
                if px < 10.0 or px > w - 46.0 or py < 38.0 or py > h - 34.0:
                    continue
                pt = QPointF(px, py)
                if lbl == "O(0,0)":
                    painter.setPen(QPen(QColor(56, 189, 248, 130), 1.2))
                    painter.setBrush(Qt.NoBrush)
                    painter.drawEllipse(pt, 5.0, 3.0)
                    painter.setPen(QColor(125, 211, 252, 160))
                    painter.drawText(pt + QPointF(7.0, 3.0), lbl)
                elif lbl:
                    painter.setPen(QColor(100, 116, 139, 155))
                    painter.drawText(pt + QPointF(4.0, 3.0), lbl)

        # 世界历史轨迹（地面投影淡青尾迹）
        if len(self._trail) >= 2:
            trail_arr = np.array(
                [[px - x_m, py - y_m, GROUND_Z_FRD - 0.004] for px, py in self._trail],
                dtype=np.float64,
            )
            tr_sx, tr_sy, tr_zc = self._camera.project(trail_arr, w, h)
            total = len(tr_sx)
            for i in range(1, total):
                if tr_zc[i - 1] > 0.25 and tr_zc[i] > 0.25:
                    ratio = i / max(1, total - 1)
                    alpha = int(28 + 165 * (ratio ** 1.4))
                    painter.setPen(QPen(QColor(56, 189, 248, alpha), 1.4 + 1.1 * ratio, Qt.SolidLine, Qt.RoundCap))
                    painter.drawLine(
                        QPointF(float(tr_sx[i - 1]), float(tr_sy[i - 1])),
                        QPointF(float(tr_sx[i]), float(tr_sy[i])),
                    )

        # 地面局部前/右方向参考虚线（跟随质心投影点，清晰标示“向前 +X”与“向右 +Y”）
        ref_pts = np.array(
            [
                [0.0, 0.0, GROUND_Z_FRD],
                [1.42, 0.0, GROUND_Z_FRD],
                [0.0, 0.96, GROUND_Z_FRD],
                [0.0, 0.0, 0.0],
            ],
            dtype=np.float64,
        )
        rsx, rsy, rzc = self._camera.project(ref_pts, w, h)
        if np.all(rzc > 0.25):
            p_o = QPointF(float(rsx[0]), float(rsy[0]))
            p_x = QPointF(float(rsx[1]), float(rsy[1]))
            p_y = QPointF(float(rsx[2]), float(rsy[2]))
            p_c = QPointF(float(rsx[3]), float(rsy[3]))

            painter.setPen(QPen(QColor(251, 191, 36, 125), 1.35, Qt.DashLine))
            painter.drawLine(p_o, p_x)
            painter.setPen(QPen(QColor(52, 211, 153, 125), 1.30, Qt.DashLine))
            painter.drawLine(p_o, p_y)
            painter.setPen(QPen(QColor(148, 163, 184, 75), 1.0, Qt.DotLine))
            painter.drawLine(p_o, p_c)

            dir_font = QFont("Microsoft YaHei UI", 8)
            dir_font.setBold(True)
            painter.setFont(dir_font)
            if 10.0 <= p_x.x() <= w - 48.0 and 38.0 <= p_x.y() <= h - 34.0:
                painter.setPen(QColor(253, 224, 71, 200))
                painter.drawText(QPointF(p_x.x() + 5.0, p_x.y() + 3.0), "前 +X")
            if 10.0 <= p_y.x() <= w - 48.0 and 38.0 <= p_y.y() <= h - 34.0:
                painter.setPen(QColor(110, 231, 183, 200))
                painter.drawText(QPointF(p_y.x() + 6.0, p_y.y() + 2.0), "右 +Y")

        # 地面水平速度微指示箭头（帮助区分“速度滑行”与“水平加速度”）
        speed = math.hypot(self._frame.vx_ms, self._frame.vy_ms)
        if speed > 0.06:
            v_len = min(1.25, 0.22 + speed * 0.34)
            vx_u = self._frame.vx_ms / speed * v_len
            vy_u = self._frame.vy_ms / speed * v_len
            v_pts = np.array(
                [
                    [0.0, 0.0, GROUND_Z_FRD - 0.006],
                    [vx_u, vy_u, GROUND_Z_FRD - 0.006],
                ],
                dtype=np.float64,
            )
            vsx, vsy, vzc = self._camera.project(v_pts, w, h)
            if np.all(vzc > 0.25):
                self._draw_arrow(
                    painter,
                    QPointF(float(vsx[0]), float(vsy[0])),
                    QPointF(float(vsx[1]), float(vsy[1])),
                    QColor(125, 211, 252, 165),
                    2.0,
                    head_size=7.0,
                )

        # 机体正投影柔和地面阴影（双层羽化感）
        hull_w = self._shadow_hull_body @ rot_true.T
        shadow_outer = hull_w.copy()
        shadow_outer[:, 0] *= 1.12
        shadow_outer[:, 1] *= 1.12
        shadow_outer[:, 2] = GROUND_Z_FRD - 0.002
        shadow_inner = hull_w.copy()
        shadow_inner[:, 2] = GROUND_Z_FRD - 0.003

        for pts, alpha in ((shadow_outer, 52), (shadow_inner, 96)):
            ssx, ssy, szc = self._camera.project(pts, w, h)
            if np.all(szc > 0.25):
                poly = QPolygonF([QPointF(float(ssx[i]), float(ssy[i])) for i in range(len(ssx))])
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(2, 6, 23, alpha))
                painter.drawPolygon(poly)

    def _draw_quad_mesh(
        self,
        painter: QPainter,
        w: float,
        h: float,
        rot: np.ndarray,
        cam_pos: np.ndarray,
    ) -> QRectF:
        verts_w = self._verts_body @ rot.T
        sx, sy, zc = self._camera.project(verts_w, w, h)

        p0 = verts_w[self._face_i0]
        p1 = verts_w[self._face_i1]
        p2 = verts_w[self._face_i2]
        normals = np.cross(p1 - p0, p2 - p0)
        n_lens = np.linalg.norm(normals, axis=1)
        valid_n = n_lens > 1e-9
        normals[valid_n] /= n_lens[valid_n, np.newaxis]

        view_vecs = cam_pos - p0
        facings = np.einsum("ij,ij->i", normals, view_vecs)
        visible_mask = valid_n & ((~self._face_cull) | (facings > 0.0))

        flip_mask = visible_mask & (facings < 0.0)
        normals[flip_mask] = -normals[flip_mask]

        d1 = np.maximum(0.0, normals @ self._light_main)
        d2 = np.maximum(0.0, normals @ self._light_fill)
        intensities = np.minimum(1.18, 0.36 + 0.56 * d1 + 0.22 * d2)

        draw_items: list[tuple[float, QPolygonF, QColor, QColor, float]] = []
        for fi in np.flatnonzero(visible_mask):
            face = self._faces[int(fi)]
            ids = face.indices
            inten = float(intensities[fi])
            fill_q = QColor(
                min(255, int(round(face.color[0] * inten))),
                min(255, int(round(face.color[1] * inten))),
                min(255, int(round(face.color[2] * inten))),
                face.alpha,
            )
            edge_q = QColor(face.edge_color[0], face.edge_color[1], face.edge_color[2], min(255, face.alpha))
            poly = QPolygonF([QPointF(float(sx[i]), float(sy[i])) for i in ids])
            depth = sum(float(zc[i]) for i in ids) / len(ids)
            draw_items.append((depth, poly, fill_q, edge_q, face.edge_width))

        # 4 组细致双层旋翼环参与深度排序
        all_rx: list[float] = [float(np.min(sx)), float(np.max(sx))]
        all_ry: list[float] = [float(np.min(sy)), float(np.max(sy))]
        for outer_b, inner_b, is_front, is_right in self._rotor_rings_body:
            outer_w = outer_b @ rot.T
            inner_w = inner_b @ rot.T
            ox, oy, ozc = self._camera.project(outer_w, w, h)
            ix, iy, izc = self._camera.project(inner_w, w, h)
            all_rx.extend([float(np.min(ox)), float(np.max(ox))])
            all_ry.extend([float(np.min(oy)), float(np.max(oy))])

            outer_poly = QPolygonF([QPointF(float(ox[i]), float(oy[i])) for i in range(len(ox))])
            inner_poly = QPolygonF([QPointF(float(ix[i]), float(iy[i])) for i in range(len(ix))])
            if is_right:
                fill_q = QColor(16, 185, 129, 34)
                edge_o = QColor(52, 211, 153, 210 if is_front else 155)
                edge_i = QColor(167, 243, 208, 125 if is_front else 90)
            else:
                fill_q = QColor(59, 130, 246, 34)
                edge_o = QColor(96, 165, 250, 210 if is_front else 155)
                edge_i = QColor(191, 219, 254, 125 if is_front else 90)

            draw_items.append((float(np.mean(ozc)), outer_poly, fill_q, edge_o, 1.65 if is_front else 1.30))
            draw_items.append((float(np.mean(izc)) - 0.002, inner_poly, QColor(0, 0, 0, 0), edge_i, 0.85))

        draw_items.sort(key=lambda item: item[0], reverse=True)
        for _depth, poly, fill_q, edge_q, ew in draw_items:
            painter.setBrush(QBrush(fill_q) if fill_q.alpha() > 0 else Qt.NoBrush)
            painter.setPen(QPen(edge_q, ew, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPolygon(poly)

        return QRectF(
            min(all_rx),
            min(all_ry),
            max(1.0, max(all_rx) - min(all_rx)),
            max(1.0, max(all_ry) - min(all_ry)),
        )

    def _estimate_color(self) -> QColor:
        """融合估计轮廓统一使用与页面一致的青色 #22D3EE（普通/自适应通过名称区分，避免与琥珀加速度计混淆）。"""
        return QColor("#22D3EE")

    def _draw_estimate_horizon_ring(self, painter: QPainter, w: float, h: float, rot_est: np.ndarray) -> None:
        ring_w = self._ghost_horizon_ring @ rot_est.T
        sx, sy, zc = self._camera.project(ring_w, w, h)
        if not np.all(zc > 0.25):
            return
        base_col = self._estimate_color()
        ring_col = QColor(base_col.red(), base_col.green(), base_col.blue(), 72)
        pen = QPen(ring_col, 1.15, Qt.DotLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        poly = QPolygonF([QPointF(float(sx[i]), float(sy[i])) for i in range(len(sx))])
        painter.drawPolygon(poly)

    def _draw_estimate_ghost(self, painter: QPainter, w: float, h: float, rot_est: np.ndarray) -> None:
        base_col = self._estimate_color()
        dash_pen = QPen(QColor(base_col.red(), base_col.green(), base_col.blue(), 225), 1.85, Qt.DashLine)
        dash_pen.setDashPattern([5.0, 3.5])
        dash_pen.setCapStyle(Qt.RoundCap)
        dash_pen.setJoinStyle(Qt.RoundJoin)

        # 估计姿态 X 机臂虚线骨架
        painter.setPen(dash_pen)
        painter.setBrush(Qt.NoBrush)
        for arm_b in self._ghost_arms:
            arm_w = arm_b @ rot_est.T
            sx, sy, zc = self._camera.project(arm_w, w, h)
            if np.all(zc > 0.25):
                painter.drawLine(QPointF(float(sx[0]), float(sy[0])), QPointF(float(sx[1]), float(sy[1])))

        # 估计姿态机头尖角框
        nose_w = self._ghost_nose @ rot_est.T
        nsx, nsy, nzc = self._camera.project(nose_w, w, h)
        if np.all(nzc > 0.25):
            nose_poly = QPolygonF([QPointF(float(nsx[i]), float(nsy[i])) for i in range(len(nsx))])
            painter.setBrush(QColor(base_col.red(), base_col.green(), base_col.blue(), 32))
            painter.drawPolygon(nose_poly)

        # 估计姿态四个虚线旋翼外环
        ring_pen = QPen(QColor(base_col.red(), base_col.green(), base_col.blue(), 190), 1.45, Qt.DashLine)
        ring_pen.setDashPattern([4.5, 3.5])
        painter.setPen(ring_pen)
        painter.setBrush(Qt.NoBrush)
        for ring_b in self._ghost_rings:
            ring_w = ring_b @ rot_est.T
            rsx, rsy, rzc = self._camera.project(ring_w, w, h)
            if np.all(rzc > 0.25):
                poly = QPolygonF([QPointF(float(rsx[i]), float(rsy[i])) for i in range(len(rsx))])
                painter.drawPolygon(poly)

    def _draw_teaching_vectors(
        self,
        painter: QPainter,
        w: float,
        h: float,
        rot_true: np.ndarray,
        quad_bbox: QRectF,
    ) -> None:
        """
        绘制三组核心示教矢量（同一 1g 比例尺，保持几何真实）：
        1. 世界重力向下 ``g = (0, 0, +1)``（天蓝 #38BDF8）
        2. 水平加速度 ``a = (ax_g, ay_g, 0)``（亮翠绿 #4ADE80）
        3. 加速度计误认为的“向下” ``-R @ f_body``（珊瑚红 #FB7185）
        """
        g_vec = np.array([0.0, 0.0, 1.0], dtype=np.float64)
        a_vec = np.array([self._frame.ax_g, self._frame.ay_g, 0.0], dtype=np.float64)
        f_body = np.array([self._frame.fx_g, self._frame.fy_g, self._frame.fz_g], dtype=np.float64)
        apparent_down = -(rot_true @ f_body)

        a_mag = float(np.linalg.norm(a_vec))
        app_mag = float(np.linalg.norm(apparent_down))

        # 计算重力与误认“向下”的夹角，判断是否重合
        if app_mag > 1e-6:
            cos_ang = max(-1.0, min(1.0, float(np.dot(g_vec, apparent_down) / app_mag)))
            sep_deg = math.degrees(math.acos(cos_ang))
        else:
            sep_deg = 0.0
        is_coincident = sep_deg < 2.2

        pts = np.array(
            [
                [0.0, 0.0, 0.0],
                g_vec * VECTOR_SCALE,
                a_vec * ACCEL_VECTOR_SCALE,
                apparent_down * VECTOR_SCALE,
            ],
            dtype=np.float64,
        )
        sx, sy, zc = self._camera.project(pts, w, h)
        if not np.all(zc > 0.2):
            return

        p0 = QPointF(float(sx[0]), float(sy[0]))
        p_g = QPointF(float(sx[1]), float(sy[1]))
        p_a = QPointF(float(sx[2]), float(sy[2]))
        p_app = QPointF(float(sx[3]), float(sy[3]))

        col_g = QColor("#38BDF8")
        col_a = QColor("#4ADE80")
        col_app = QColor("#FB7185")

        # 若重力与误认向下分离，先画柔和偏角扇形弧线与合成虚线（g -> -R(f)）
        if not is_coincident and app_mag > 0.1:
            self._draw_vector_angle_arc(painter, w, h, g_vec, apparent_down, sep_deg)
            painter.setPen(QPen(QColor(251, 113, 133, 105), 1.15, Qt.DotLine))
            painter.drawLine(p_g, p_app)

        placed_rects: list[QRectF] = []
        # 避让机身中央区域（略收缩以便矢量末端落在外侧时正常摆放）
        avoid_box = quad_bbox.adjusted(10.0, 10.0, -10.0, -10.0)

        # 1 & 3. 重力向下 + 加速度计感知向下（重合时微错开双轨绘制并合并标签；分离时分居两箭头左右外侧，绝不被蓝线穿过或挤到底边）
        if is_coincident:
            offset = QPointF(2.6, 0.0)
            self._draw_arrow(painter, p0 - offset, p_g - offset, col_g, 2.4, head_size=8.5)
            self._draw_arrow(painter, p0 + offset, p_app + offset, col_app, 2.2, head_size=8.5, dashed=True)
            self._place_vector_label(
                painter,
                QPointF(p_g.x() + 14.0, p_g.y() - 6.0),
                "重力与感知方向重合",
                QColor("#E2E8F0"),
                col_g,
                w,
                h,
                placed_rects,
                avoid_box,
                align="left",
            )
        else:
            self._draw_arrow(painter, p0, p_g, col_g, 2.5, head_size=8.5)
            self._draw_arrow(painter, p0, p_app, col_app, 2.6, head_size=9.0)

            # 按左右相对位置把两个标签严格推向各自箭头的外侧水平方向，彻底避免蓝箭头穿过文字或底部挤压
            g_on_right = p_g.x() >= p_app.x()
            if g_on_right:
                g_anchor = QPointF(p_g.x() + 12.0, p_g.y() - 8.0)
                app_anchor = QPointF(p_app.x() - 12.0, p_app.y() - 8.0)
                g_align, app_align = "left", "right"
            else:
                g_anchor = QPointF(p_g.x() - 12.0, p_g.y() - 8.0)
                app_anchor = QPointF(p_app.x() + 12.0, p_app.y() - 8.0)
                g_align, app_align = "right", "left"

            self._place_vector_label(
                painter,
                g_anchor,
                "重力向下 g",
                QColor("#7DD3FC"),
                col_g,
                w,
                h,
                placed_rects,
                avoid_box,
                align=g_align,
            )
            self._place_vector_label(
                painter,
                app_anchor,
                f"感知向下 ({sep_deg:.1f}°)",
                QColor("#FDA4AF"),
                col_app,
                w,
                h,
                placed_rects,
                avoid_box,
                align=app_align,
            )

        # 2. 水平加速度矢量（仅当有明显水平加速时绘制；短矢量保证箭杆与箭头清晰）
        if a_mag >= 0.015:
            dx_a = p_a.x() - p0.x()
            dy_a = p_a.y() - p0.y()
            pix_len = math.hypot(dx_a, dy_a)
            p_a_draw = p_a
            if 1e-3 < pix_len < 30.0:
                # 极短矢量沿真实屏幕方向适度延伸最小可视长度，避免箭头坍缩
                ux, uy = dx_a / pix_len, dy_a / pix_len
                p_a_draw = QPointF(p0.x() + ux * 30.0, p0.y() + uy * 30.0)
            self._draw_arrow(painter, p0, p_a_draw, col_a, 2.8, head_size=9.5)

            # 标签优先放在机身外围的箭头指向侧，并由避让器确保不压住旋翼或机身
            adx = p_a_draw.x() - p0.x()
            ady = p_a_draw.y() - p0.y()
            alen = max(1.0, math.hypot(adx, ady))
            ux, uy = adx / alen, ady / alen
            # 将标签锚点推到机身外接框外侧沿箭头方向
            out_x = quad_bbox.right() + 58.0 if ux >= 0.0 else quad_bbox.left() - 58.0
            out_y = p_a_draw.y() + uy * 26.0
            lbl_anchor = QPointF(
                max(56.0, min(w - 56.0, out_x if abs(ux) > 0.35 else p_a_draw.x() + ux * 28.0)),
                max(48.0, min(h - 46.0, out_y)),
            )
            # 用极细引线将标签连接到箭头末端，清晰又不挡机身
            painter.setPen(QPen(QColor(74, 222, 128, 115), 1.0, Qt.DotLine))
            painter.drawLine(p_a_draw, lbl_anchor)
            self._place_vector_label(
                painter,
                lbl_anchor,
                f"水平加速 {a_mag:.2f}g",
                QColor("#86EFAC"),
                col_a,
                w,
                h,
                placed_rects,
                quad_bbox.adjusted(-4.0, -4.0, 4.0, 4.0),
            )

        # 质心高亮圆点
        painter.setPen(QPen(QColor("#0F172A"), 1.2))
        painter.setBrush(QColor("#F8FAFC"))
        painter.drawEllipse(p0, 3.2, 3.2)

    def _draw_vector_angle_arc(
        self,
        painter: QPainter,
        w: float,
        h: float,
        v1: np.ndarray,
        v2: np.ndarray,
        sep_deg: float,
    ) -> None:
        u1 = v1 / max(1e-9, float(np.linalg.norm(v1)))
        u2 = v2 / max(1e-9, float(np.linalg.norm(v2)))
        steps = 12
        radius = VECTOR_SCALE * 0.54
        arc_pts = [np.zeros(3, dtype=np.float64)]
        for k in range(steps + 1):
            t = k / steps
            v = (1.0 - t) * u1 + t * u2
            nrm = float(np.linalg.norm(v))
            if nrm > 1e-9:
                arc_pts.append((v / nrm) * radius)
        arr = np.array(arc_pts, dtype=np.float64)
        sx, sy, zc = self._camera.project(arr, w, h)
        if not np.all(zc > 0.2):
            return
        poly = QPolygonF([QPointF(float(sx[i]), float(sy[i])) for i in range(len(sx))])
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(251, 113, 133, 46))
        painter.drawPolygon(poly)

        painter.setPen(QPen(QColor(251, 113, 133, 175), 1.4))
        for i in range(1, len(sx) - 1):
            painter.drawLine(QPointF(float(sx[i]), float(sy[i])), QPointF(float(sx[i + 1]), float(sy[i + 1])))

    @staticmethod
    def _draw_arrow(
        painter: QPainter,
        p0: QPointF,
        p1: QPointF,
        color: QColor,
        width: float,
        *,
        head_size: float = 8.5,
        dashed: bool = False,
    ) -> None:
        pen = QPen(color, width, Qt.DashLine if dashed else Qt.SolidLine, Qt.RoundCap)
        if dashed:
            pen.setDashPattern([4.5, 3.0])
        painter.setPen(pen)
        painter.drawLine(p0, p1)

        dx = p1.x() - p0.x()
        dy = p1.y() - p0.y()
        length = math.hypot(dx, dy)
        if length < 6.0:
            return
        ux, uy = dx / length, dy / length
        wing = head_size * 0.48
        left = QPointF(p1.x() - ux * head_size - uy * wing, p1.y() - uy * head_size + ux * wing)
        right = QPointF(p1.x() - ux * head_size + uy * wing, p1.y() - uy * head_size - ux * wing)
        painter.setBrush(QBrush(color))
        painter.setPen(Qt.NoPen)
        painter.drawPolygon(QPolygonF([p1, left, right]))

    @staticmethod
    def _place_vector_label(
        painter: QPainter,
        anchor: QPointF,
        text: str,
        text_color: QColor,
        border_color: QColor,
        w: float,
        h: float,
        placed_rects: list[QRectF],
        avoid_box: QRectF,
        *,
        align: str = "center",
    ) -> None:
        font = QFont("Microsoft YaHei UI", 8)
        font.setBold(True)
        painter.setFont(font)
        fm = painter.fontMetrics()
        tw = float(fm.horizontalAdvance(text))
        th = float(fm.height())
        pad_x, pad_y = 6.0, 2.5
        rw = tw + pad_x * 2.0
        rh = th + pad_y * 2.0

        y_min = 38.0
        y_max = max(y_min, h - rh - 36.0)

        def _make_rect(ax: float, ay: float, mode: str) -> QRectF:
            if mode == "left":
                rx = ax
            elif mode == "right":
                rx = ax - rw
            else:
                rx = ax - rw * 0.5
            rx = max(10.0, min(w - rw - 10.0, rx))
            ry = max(y_min, min(y_max, ay - rh * 0.5))
            return QRectF(rx, ry, rw, rh)

        # 生成有序候选位（首选外侧水平位，再上下偏移与反向外侧），优先零重叠
        candidates: list[QRectF] = [
            _make_rect(anchor.x(), anchor.y(), align),
            _make_rect(anchor.x(), anchor.y() + rh + 4.0, align),
            _make_rect(anchor.x(), anchor.y() - rh - 4.0, align),
            _make_rect(anchor.x() + (16.0 if align == "left" else -16.0), anchor.y(), align),
            _make_rect(anchor.x(), anchor.y(), "right" if align == "left" else "left"),
        ]
        rect = candidates[0]
        for cand in candidates:
            hit_label = any(cand.intersects(r) for r in placed_rects)
            hit_body = cand.intersects(avoid_box)
            if not hit_label and not hit_body:
                rect = cand
                break
        else:
            # 退化兜底：至少保证不与已有标签重叠
            for cand in candidates:
                if not any(cand.intersects(r) for r in placed_rects):
                    rect = cand
                    break

        placed_rects.append(rect)

        path = QPainterPath()
        path.addRoundedRect(rect, 4.5, 4.5)
        painter.fillPath(path, QColor(9, 15, 28, 212))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(border_color.red(), border_color.green(), border_color.blue(), 165), 1.0))
        painter.drawPath(path)
        painter.setPen(text_color)
        painter.drawText(rect, Qt.AlignCenter, text)

    def _draw_right_drag_cue(self, painter: QPainter) -> None:
        p0 = self._right_start_pos
        p1 = self._right_curr_pos
        if math.hypot(p1.x() - p0.x(), p1.y() - p0.y()) < 4.0:
            return
        pen = QPen(QColor(74, 222, 128, 175), 1.6, Qt.DashLine)
        pen.setDashPattern([4.0, 3.0])
        painter.setPen(pen)
        painter.drawLine(p0, p1)
        painter.setBrush(QColor(74, 222, 128, 120))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(p0, 3.5, 3.5)

        cue_font = QFont("Microsoft YaHei UI", 8)
        cue_font.setBold(True)
        painter.setFont(cue_font)
        txt = f"推力 ax={self._right_target_ax:+.2f}g  ay={self._right_target_ay:+.2f}g"
        fm = painter.fontMetrics()
        tw = float(fm.horizontalAdvance(txt)) + 12.0
        th = float(fm.height()) + 6.0
        rx = max(10.0, min(self.width() - tw - 10.0, p1.x() + 10.0))
        ry = max(40.0, min(self.height() - th - 32.0, p1.y() - th - 6.0))
        rect = QRectF(rx, ry, tw, th)
        painter.setBrush(QColor(6, 40, 28, 210))
        painter.setPen(QPen(QColor("#4ADE80"), 1.0))
        painter.drawRoundedRect(rect, 5.0, 5.0)
        painter.setPen(QColor("#BBF7D0"))
        painter.drawText(rect, Qt.AlignCenter, txt)

    def _draw_compact_hud(self, painter: QPainter, w: float, h: float) -> None:
        """
        极简角落图例与状态（严格不挡机身、不放控制面板或重复拖动提示）。
        适配 900x318 ~ 1100x550 逻辑尺寸，避免文字裁剪。
        """
        legend_items: list[tuple[str, QColor, bool]] = []
        if self._show_estimate:
            est_name = "融合估计(自适应)" if self._adaptive else "融合估计(普通)"
            legend_items.append((est_name, self._estimate_color(), True))
        if self._show_vectors:
            legend_items.append(("重力 g", QColor("#38BDF8"), False))
            legend_items.append(("水平加速", QColor("#4ADE80"), False))
            legend_items.append(("感知向下", QColor("#FB7185"), False))

        font = QFont("Microsoft YaHei UI", 8)
        font.setBold(True)
        painter.setFont(font)
        fm = painter.fontMetrics()

        # 右上角估计名称与误差徽标（只留名称与误差，去掉重复百分比，避免误读为正确率）
        right_reserved = 12.0
        if self._show_estimate and w >= 580.0:
            est_r, est_p = self._active_estimate_angles()
            err_deg = math.hypot(est_r - self._frame.roll_deg, est_p - self._frame.pitch_deg)
            mode_short = "自适应估计" if self._adaptive else "普通估计"
            badge = f"{mode_short} · 误差 {err_deg:.1f}°"
            bw = float(fm.horizontalAdvance(badge)) + 18.0
            brect = QRectF(w - bw - 12.0, 10.0, bw, 22.0)
            col = self._estimate_color()
            painter.setBrush(QColor(15, 23, 42, 195))
            painter.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 175), 1.0))
            painter.drawRoundedRect(brect, 5.5, 5.5)
            painter.setPen(col)
            painter.drawText(brect, Qt.AlignCenter, badge)
            right_reserved = bw + 22.0

        # 左上角图例胶囊（紧贴顶边，绝不与右上角重叠）
        if legend_items:
            x_cur = 12.0
            y_top = 10.0
            pill_h = 22.0
            max_x = w - right_reserved
            for label, col, is_dashed in legend_items:
                tw = float(fm.horizontalAdvance(label))
                item_w = tw + 26.0
                if x_cur + item_w > max_x:
                    break
                rect = QRectF(x_cur, y_top, item_w, pill_h)
                painter.setBrush(QColor(11, 18, 32, 188))
                painter.setPen(QPen(QColor(51, 65, 85, 175), 1.0))
                painter.drawRoundedRect(rect, 5.5, 5.5)

                seg_y = y_top + pill_h * 0.5
                seg_pen = QPen(col, 2.2, Qt.DashLine if is_dashed else Qt.SolidLine, Qt.RoundCap)
                if is_dashed:
                    seg_pen.setDashPattern([3.0, 2.0])
                painter.setPen(seg_pen)
                painter.drawLine(QPointF(x_cur + 7.0, seg_y), QPointF(x_cur + 17.0, seg_y))

                painter.setPen(QColor("#E2E8F0"))
                painter.drawText(
                    QRectF(x_cur + 20.0, y_top, tw + 4.0, pill_h),
                    Qt.AlignVCenter | Qt.AlignLeft,
                    label,
                )
                x_cur += item_w + 6.0

        # 左下角清晰的速度 / 位移 / 缩放信息胶囊（已移除右下角重复拖动提示）
        speed = math.hypot(self._frame.vx_ms, self._frame.vy_ms)
        speed_txt = f"速度 {speed:.2f} m/s"
        meta_txt = f" · 位移 ({self._frame.x_m:+.2f}, {self._frame.y_m:+.2f}) m · 缩放 {DEFAULT_CAMERA_DISTANCE / self._camera.distance:.2f}×"

        bold_font = QFont("Microsoft YaHei UI", 8)
        bold_font.setBold(True)
        norm_font = QFont("Microsoft YaHei UI", 8)
        painter.setFont(bold_font)
        sw = float(painter.fontMetrics().horizontalAdvance(speed_txt))
        painter.setFont(norm_font)
        mw = float(painter.fontMetrics().horizontalAdvance(meta_txt))

        pill_h = 22.0
        pill_w = min(w - 24.0, sw + mw + 18.0)
        pill_rect = QRectF(12.0, h - pill_h - 8.0, pill_w, pill_h)
        painter.setBrush(QColor(9, 15, 28, 190))
        painter.setPen(QPen(QColor(51, 65, 85, 160), 1.0))
        painter.drawRoundedRect(pill_rect, 5.5, 5.5)

        painter.setFont(bold_font)
        painter.setPen(QColor("#F8FAFC") if speed > 0.05 else QColor("#CBD5E1"))
        painter.drawText(QRectF(20.0, pill_rect.y(), sw + 2.0, pill_h), Qt.AlignVCenter | Qt.AlignLeft, speed_txt)
        if pill_w > sw + 26.0:
            painter.setFont(norm_font)
            painter.setPen(QColor("#94A3B8"))
            painter.drawText(
                QRectF(20.0 + sw, pill_rect.y(), pill_w - sw - 14.0, pill_h),
                Qt.AlignVCenter | Qt.AlignLeft,
                meta_txt,
            )
