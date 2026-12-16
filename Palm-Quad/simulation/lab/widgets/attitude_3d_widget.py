"""
Palm Quad Lab — V0.4 三维姿态可视化控件（纯软件 NumPy + QPainter 三维投影）。

坐标系严格对齐 ``hardware/firmware-interface.md`` 的航空 FRD（前-右-下）右手系：
- ``+X_body``：机头（前，Forward）
- ``+Y_body``：机身右侧（右，Right）
- ``+Z_body``：垂直机身向下（下，Down）
- ``+roll_deg``：右侧下沉（绕 +X 右手正旋）
- ``+pitch_deg``：机头抬起（绕 +Y 右手正旋）
- ``yaw_deg``：无航向数据源，严格固定 0° 参考（绝不伪造已测量航向）
- 旋转矩阵组合：``R = Rz(0) @ Ry(pitch) @ Rx(roll)``
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np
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
    QRadialGradient,
    QWheelEvent,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from virtual_serial import AttitudeSample


DEFAULT_CAMERA_AZIM_DEG: float = -34.0
DEFAULT_CAMERA_ELEV_DEG: float = 42.0
DEFAULT_CAMERA_DISTANCE: float = 4.20
MIN_CAMERA_DISTANCE: float = 2.40
MAX_CAMERA_DISTANCE: float = 8.00
MIN_CAMERA_ELEV_DEG: float = -72.0
MAX_CAMERA_ELEV_DEG: float = 82.0

GROUND_Z_FRD: float = 0.72  # FRD +Z 向下，参考地平面位于机体下方 0.72 单位


def rotation_matrix_frd(roll_deg: float, pitch_deg: float) -> np.ndarray:
    """
    计算 FRD 右手系刚体姿态旋转矩阵 ``R = Rz(0) @ Ry(pitch) @ Rx(roll)``。

    - ``+roll_deg``：绕 ``+X`` 右手正旋，右侧 ``(0, +1, 0)`` 变为 ``(0, cos, +sin)``（``+Z`` 向下 → 右侧下沉）。
    - ``+pitch_deg``：绕 ``+Y`` 右手正旋，机头 ``(+1, 0, 0)`` 变为 ``(cos, 0, -sin)``（``-Z`` 向上 → 机头抬起）。
    - ``yaw`` 固定为 ``0``（``Rz(0) = I``）。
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
    rz0 = np.eye(3, dtype=np.float64)
    return rz0 @ ry @ rx


@dataclass
class CameraState:
    """轨道相机状态（纯观察视角，与姿态数据严格隔离）。"""

    azim_deg: float = DEFAULT_CAMERA_AZIM_DEG
    elev_deg: float = DEFAULT_CAMERA_ELEV_DEG
    distance: float = DEFAULT_CAMERA_DISTANCE

    def reset(self) -> None:
        self.azim_deg = DEFAULT_CAMERA_AZIM_DEG
        self.elev_deg = DEFAULT_CAMERA_ELEV_DEG
        self.distance = DEFAULT_CAMERA_DISTANCE

    def orbit(self, delta_azim_deg: float, delta_elev_deg: float) -> None:
        az = (self.azim_deg + float(delta_azim_deg) + 180.0) % 360.0 - 180.0
        el = max(MIN_CAMERA_ELEV_DEG, min(MAX_CAMERA_ELEV_DEG, self.elev_deg + float(delta_elev_deg)))
        self.azim_deg = az
        self.elev_deg = el

    def zoom(self, factor: float) -> None:
        self.distance = max(MIN_CAMERA_DISTANCE, min(MAX_CAMERA_DISTANCE, self.distance * float(factor)))

    def camera_basis(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """
        返回 FRD 世界坐标系下的 ``(cam_pos, right_vec, up_vec, forward_vec)``。

        当 ``azim_deg = 0, elev_deg > 0`` 时，相机位于机尾后上方 ``(-x, 0, -z)``，
        朝向原点 ``+X``（机头方向），屏幕向右对应 ``+Y``（机身右侧），屏幕向上对应 ``-Z``（上方）。
        """
        az = math.radians(self.azim_deg)
        el = math.radians(self.elev_deg)
        ce, se = math.cos(el), math.sin(el)
        ca, sa = math.cos(az), math.sin(az)

        cam_pos = np.array(
            [
                -self.distance * ce * ca,
                self.distance * ce * sa,
                -self.distance * se,
            ],
            dtype=np.float64,
        )
        forward = -cam_pos
        forward /= np.linalg.norm(forward)

        world_up = np.array([0.0, 0.0, -1.0], dtype=np.float64)
        right = np.cross(forward, world_up)
        r_norm = float(np.linalg.norm(right))
        if r_norm < 1e-6:
            right = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        else:
            right /= r_norm

        up = np.cross(right, forward)
        up /= np.linalg.norm(up)
        return cam_pos, right, up, forward

    def project_points(
        self,
        world_pts: np.ndarray,
        width: float,
        height: float,
        focal_scale: float = 1.38,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        将 ``(N, 3)`` FRD 世界点透视投影到屏幕坐标 ``(sx, sy, depth_zc)``。
        """
        cam_pos, right, up, forward = self.camera_basis()
        rel = world_pts - cam_pos
        xc = rel @ right
        yc = rel @ up
        zc = rel @ forward

        safe_z = np.maximum(zc, 0.15)
        focal = min(width, height) * focal_scale
        cx = width * 0.5
        cy = height * 0.52
        sx = cx + focal * (xc / safe_z)
        sy = cy - focal * (yc / safe_z)
        return sx, sy, zc


@dataclass(frozen=True)
class _FaceSpec:
    indices: tuple[int, ...]
    color: tuple[int, int, int]
    edge_color: tuple[int, int, int]
    alpha: int = 255
    edge_width: float = 0.85
    cull_backface: bool = True
    shade_strength: float = 1.0


class _QuadMeshBuilder:
    """构建原创掌心四轴刚体三维网格（全立体棱柱/圆柱/机头罩/桨圈）。"""

    def __init__(self) -> None:
        self._verts: list[tuple[float, float, float]] = []
        self._faces: list[_FaceSpec] = []

    def add_vertices(self, pts: Sequence[tuple[float, float, float]]) -> list[int]:
        base = len(self._verts)
        self._verts.extend((float(x), float(y), float(z)) for x, y, z in pts)
        return list(range(base, base + len(pts)))

    def add_extruded_polygon(
        self,
        xy_ccw_top: Sequence[tuple[float, float]],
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
        """
        沿 FRD Z 轴拉伸多边形（``z_top < z_bottom``，因为 ``+Z`` 向下）。

        输入的 ``xy_ccw_top`` 按俯视顺时针/逆时针自动校正法向，确保所有面外法向朝外。
        """
        n = len(xy_ccw_top)
        if n < 3:
            return
        # 计算 XY 有符号面积：在 FRD 中，若 (x, y) 按 +X -> +Y 顺序（右手法则朝 +Z 向下），
        # 则顶面（法向应朝 -Z 向上）需要反向绕序。
        area2 = 0.0
        for i in range(n):
            x0, y0 = xy_ccw_top[i]
            x1, y1 = xy_ccw_top[(i + 1) % n]
            area2 += x0 * y1 - x1 * y0
        pts = list(xy_ccw_top)
        if area2 > 0.0:
            # 使其按俯视逆时针（(p1-p0)x(p2-p0) 的 z < 0，即朝上 -Z）
            pts.reverse()

        top_ids = self.add_vertices([(x, y, z_top) for x, y in pts])
        bot_ids = self.add_vertices([(x, y, z_bottom) for x, y in pts])

        # 顶面：外法向朝 -Z（上）
        self._faces.append(
            _FaceSpec(tuple(top_ids), top_color, edge_color, alpha=alpha, edge_width=edge_width)
        )
        # 底面：外法向朝 +Z（下）
        self._faces.append(
            _FaceSpec(tuple(reversed(bot_ids)), bottom_color, edge_color, alpha=alpha, edge_width=edge_width)
        )
        # 侧面：外法向水平向外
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
        poly = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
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
        alpha: int = 255,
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
            alpha=alpha,
            edge_width=edge_width,
        )

    def add_nose_canopy_wedge(self) -> None:
        """机头立体楔形高亮导流罩（+X 朝前，明显区分前后与上下）。"""
        # 底部四边形在 z = -0.058，顶部脊线在 z = -0.128 向前微倾
        b0 = (0.12, -0.11, -0.058)
        b1 = (0.40, 0.00, -0.052)  # 机头尖端
        b2 = (0.12, 0.11, -0.058)
        b3 = (0.04, 0.00, -0.058)
        t0 = (0.14, -0.055, -0.122)
        t1 = (0.31, 0.00, -0.098)
        t2 = (0.14, 0.055, -0.122)

        idx = self.add_vertices([b0, b1, b2, b3, t0, t1, t2])
        ib0, ib1, ib2, ib3, it0, it1, it2 = idx

        amber_top = (251, 191, 36)
        amber_side = (245, 158, 11)
        amber_back = (217, 119, 6)
        edge = (120, 53, 15)

        # 顶面三角形（法向朝上 -Z）
        self._faces.append(_FaceSpec((it0, it2, it1), amber_top, edge, edge_width=1.0, cull_backface=False))
        # 左斜坡面
        self._faces.append(_FaceSpec((ib0, it0, it1, ib1), amber_side, edge, edge_width=0.9, cull_backface=False))
        # 右斜坡面
        self._faces.append(_FaceSpec((ib1, it1, it2, ib2), amber_side, edge, edge_width=0.9, cull_backface=False))
        # 后斜面
        self._faces.append(_FaceSpec((ib0, ib3, ib2, it2, it0), amber_back, edge, edge_width=0.9, cull_backface=False))

    def build(self) -> tuple[np.ndarray, list[_FaceSpec]]:
        return np.array(self._verts, dtype=np.float64), self._faces


def build_palm_quad_mesh() -> tuple[np.ndarray, list[_FaceSpec], list[tuple[float, float, float, str]]]:
    """
    构造原创掌心四轴刚体网格与四个电机中心元数据。

    配色约定（暗底高对比、前后左右与上下一目了然）：
    - 机头 (+X)：高饱和琥珀金/橙色立体导流罩 + 前臂琥珀饰条
    - 机身左侧 (-Y)：青蓝色 (#22D3EE) 电机座与旋翼环
    - 机身右侧 (+Y)：翠绿色 (#10B981) 电机座与旋翼环
    - 机尾 (-X)：冷钢灰机身与尾端防撞尾翼
    - 顶面：抬高飞控 PCB + ESP32/IMU 芯片块；底面：深石墨电池舱
    """
    b = _QuadMeshBuilder()

    # 1. 中央主机身（倒角八边形立体碳纤板，厚 0.11）
    chassis_xy = [
        (0.32, -0.10),
        (0.22, -0.21),
        (-0.22, -0.21),
        (-0.32, -0.10),
        (-0.32, 0.10),
        (-0.22, 0.21),
        (0.22, 0.21),
        (0.32, 0.10),
    ]
    b.add_extruded_polygon(
        chassis_xy,
        z_top=-0.055,
        z_bottom=0.055,
        top_color=(56, 75, 102),
        bottom_color=(26, 36, 52),
        side_color=(38, 52, 74),
        edge_color=(148, 163, 184),
        edge_width=0.9,
    )

    # 2. 底面电池舱（明显区分机腹与机顶）
    b.add_box(
        -0.21,
        0.19,
        -0.11,
        0.11,
        z_top=0.055,
        z_bottom=0.135,
        top_color=(30, 41, 59),
        bottom_color=(20, 28, 42),
        side_color=(35, 48, 68),
        edge_color=(71, 85, 105),
    )

    # 3. 顶面飞控板（抬高 PCB 层）+ 中央 IMU/MCU 芯片细节
    b.add_box(
        -0.19,
        0.13,
        -0.13,
        0.13,
        z_top=-0.092,
        z_bottom=-0.055,
        top_color=(30, 64, 108),
        bottom_color=(22, 42, 72),
        side_color=(25, 52, 88),
        edge_color=(96, 165, 250),
        edge_width=0.85,
    )
    # IMU / 主控芯片小方块
    b.add_box(
        -0.08,
        0.04,
        -0.06,
        0.06,
        z_top=-0.112,
        z_bottom=-0.092,
        top_color=(30, 41, 59),
        bottom_color=(15, 23, 42),
        side_color=(51, 65, 85),
        edge_color=(251, 191, 36),
        edge_width=0.85,
    )

    # 4. 尾端识别条（-X 机尾低饱和深蓝灰凸块）
    b.add_box(
        -0.36,
        -0.27,
        -0.09,
        0.09,
        z_top=-0.078,
        z_bottom=0.025,
        top_color=(100, 116, 139),
        bottom_color=(51, 65, 85),
        side_color=(71, 85, 105),
        edge_color=(148, 163, 184),
    )

    # 5. 机头立体楔形高亮标识（+X）
    b.add_nose_canopy_wedge()

    # 6. 四条 X 型立体机臂与四角电机座
    arm_span = 0.68
    motors: list[tuple[float, float, float, str]] = [
        (+arm_span, -arm_span, 0.0, "FL"),  # 前左 (+X, -Y)
        (+arm_span, +arm_span, 0.0, "FR"),  # 前右 (+X, +Y)
        (-arm_span, -arm_span, 0.0, "RL"),  # 后左 (-X, -Y)
        (-arm_span, +arm_span, 0.0, "RR"),  # 后右 (-X, +Y)
    ]

    for mx, my, _mz, tag in motors:
        is_front = mx > 0.0
        is_right = my > 0.0

        # 机臂：前臂带暖金高亮顶面，后臂亮钢灰，暗底高对比
        if is_front:
            arm_top = (176, 138, 76)
            arm_side = (92, 78, 58)
            arm_edge = (251, 191, 36)
        else:
            arm_top = (94, 116, 148)
            arm_side = (58, 74, 98)
            arm_edge = (165, 180, 200)

        b.add_arm_beam(
            (mx * 0.24, my * 0.24),
            (mx, my),
            half_width=0.056,
            z_top=-0.034,
            z_bottom=0.034,
            top_color=arm_top,
            bottom_color=(28, 38, 54),
            side_color=arm_side,
            edge_color=arm_edge,
        )

        # 电机座：左侧青蓝 (#22D3EE)，右侧翠绿 (#10B981)
        if is_right:
            pod_top = (52, 211, 153)
            pod_side = (16, 185, 129)
            pod_bot = (6, 95, 70)
            pod_edge = (167, 243, 208)
        else:
            pod_top = (56, 189, 248)
            pod_side = (14, 165, 233)
            pod_bot = (12, 74, 110)
            pod_edge = (186, 230, 253)

        b.add_cylinder(
            mx,
            my,
            radius=0.115,
            z_top=-0.088,
            z_bottom=0.072,
            segments=10,
            top_color=pod_top,
            bottom_color=pod_bot,
            side_color=pod_side,
            edge_color=pod_edge,
            edge_width=0.8,
        )
        # 电机轴帽
        b.add_cylinder(
            mx,
            my,
            radius=0.042,
            z_top=-0.125,
            z_bottom=-0.088,
            segments=8,
            top_color=(226, 232, 240),
            bottom_color=(100, 116, 139),
            side_color=(148, 163, 184),
            edge_color=(248, 250, 252),
            edge_width=0.6,
        )

        # 实体二维定桨（双叶立体薄片，直观表达四轴四角轮廓）
        blade_angle = math.radians(32.0 if (is_front ^ is_right) else -32.0)
        bx = math.cos(blade_angle) * 0.27
        by = math.sin(blade_angle) * 0.27
        b.add_arm_beam(
            (mx - bx, my - by),
            (mx + bx, my + by),
            half_width=0.026,
            z_top=-0.112,
            z_bottom=-0.098,
            top_color=(203, 213, 225) if is_front else (148, 163, 184),
            bottom_color=(71, 85, 105),
            side_color=(100, 116, 139),
            edge_color=pod_edge,
        )

    verts, faces = b.build()
    return verts, faces, motors


class Attitude3DWidget(QWidget):
    """
    原创掌心四轴刚体三维姿态视图控件。

    特性：
    - NumPy + QPainter 纯软件三维透视投影，带深度排序、面明暗光照与地面投影阴影；
    - 严格按 FRD 右手系 ``Rz(0) Ry(pitch) Rx(roll)`` 旋转，Yaw 固定 0° 参考；
    - 左键拖拽绕看、滚轮缩放、双击/按钮一键恢复视角，相机操作不修改姿态数据；
    - 仅在主线程 ``paintEvent`` 渲染，通过 ``update()`` 自然合帧，不堆积重绘。
    """

    cameraChanged = Signal(float, float, float)  # azim_deg, elev_deg, distance

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(320, 260)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)

        self.camera = CameraState()
        self._verts_body, self._faces, self._motors = build_palm_quad_mesh()

        # 预计算向量化面索引数组（避免逐面 NumPy 切片开销，保证高帧率流畅）
        self._face_i0 = np.array([f.indices[0] for f in self._faces], dtype=np.int32)
        self._face_i1 = np.array([f.indices[1] for f in self._faces], dtype=np.int32)
        self._face_i2 = np.array([f.indices[2] for f in self._faces], dtype=np.int32)
        self._face_cull = np.array([f.cull_backface for f in self._faces], dtype=bool)
        # 预计算地平面格线端点数组（单次矩阵投影）
        extent = 1.55
        coords = np.linspace(-extent, extent, 7)
        grid_pts: list[list[float]] = []
        for val in coords:
            grid_pts.append([-extent, float(val), GROUND_Z_FRD])
            grid_pts.append([extent, float(val), GROUND_Z_FRD])
            grid_pts.append([float(val), -extent, GROUND_Z_FRD])
            grid_pts.append([float(val), extent, GROUND_Z_FRD])
        self._ground_grid_pts = np.array(grid_pts, dtype=np.float64)

        # 预计算 4 个旋翼保护圈轮廓点（16 边形圆环，位于电机顶面 z = -0.105）
        ring_segs = 20
        ring_r = 0.31
        angles = np.linspace(0.0, 2.0 * math.pi, ring_segs, endpoint=False)
        self._rotor_rings_body: list[tuple[np.ndarray, bool, bool]] = []
        for mx, my, _mz, _tag in self._motors:
            pts = np.column_stack(
                [
                    mx + ring_r * np.cos(angles),
                    my + ring_r * np.sin(angles),
                    np.full(ring_segs, -0.105, dtype=np.float64),
                ]
            )
            self._rotor_rings_body.append((pts, mx > 0.0, my > 0.0))

        # 机体阴影参考点（四角 + 机头 + 机尾）
        self._shadow_hull_body = np.array(
            [
                [0.42, 0.0, 0.0],
                [0.68, 0.68, 0.0],
                [-0.68, 0.68, 0.0],
                [-0.38, 0.0, 0.0],
                [-0.68, -0.68, 0.0],
                [0.68, -0.68, 0.0],
            ],
            dtype=np.float64,
        )

        # 光照方向（FRD：来自左前上方 + 右后方柔和补光）
        l1 = np.array([0.42, -0.45, -0.78], dtype=np.float64)
        self._light_main = l1 / np.linalg.norm(l1)
        l2 = np.array([-0.55, 0.60, -0.58], dtype=np.float64)
        self._light_fill = l2 / np.linalg.norm(l2)

        # 当前姿态数据状态（严格只读消费虚拟串口流）
        self._roll_deg: float = 0.0
        self._pitch_deg: float = 0.0
        self._rel_t_s: float = 0.0
        self._t_us: int | None = None
        self._session_id: int = 0
        self._source_label: str = "默认模拟源"
        self._stream_state: str = "DISCONNECTED"
        self._has_data: bool = False
        self._is_simulated: bool = True

        # 鼠标拖拽状态
        self._dragging: bool = False
        self._last_mouse_pos: QPointF = QPointF()

    # --- 只读属性（供测试与外部校验） ---

    @property
    def roll_deg(self) -> float:
        return self._roll_deg

    @property
    def pitch_deg(self) -> float:
        return self._pitch_deg

    @property
    def yaw_ref_deg(self) -> float:
        return 0.0

    @property
    def has_data(self) -> bool:
        return self._has_data

    @property
    def stream_state(self) -> str:
        return self._stream_state

    def current_rotation_matrix(self) -> np.ndarray:
        return rotation_matrix_frd(self._roll_deg, self._pitch_deg)

    # --- 数据更新与相机控制 ---

    def set_attitude_sample(
        self,
        sample: AttitudeSample | None,
        *,
        stream_state: str = "DISCONNECTED",
        source_label: str = "",
    ) -> None:
        """
        更新三维视图姿态状态（主线程调用）。仅当状态实际变化时触发 ``update()``。
        """
        if sample is None:
            new_vals = (0.0, 0.0, 0.0, None, 0, source_label or self._source_label, stream_state, False, True)
        else:
            new_vals = (
                float(sample.roll_deg),
                float(sample.pitch_deg),
                float(sample.rel_t_s),
                int(sample.t_us),
                int(sample.session_id),
                source_label or sample.source_label,
                stream_state,
                True,
                bool(sample.is_simulated),
            )

        old_vals = (
            self._roll_deg,
            self._pitch_deg,
            self._rel_t_s,
            self._t_us,
            self._session_id,
            self._source_label,
            self._stream_state,
            self._has_data,
            self._is_simulated,
        )
        if new_vals == old_vals:
            return

        (
            self._roll_deg,
            self._pitch_deg,
            self._rel_t_s,
            self._t_us,
            self._session_id,
            self._source_label,
            self._stream_state,
            self._has_data,
            self._is_simulated,
        ) = new_vals
        self.update()

    def set_pose_direct(self, roll_deg: float, pitch_deg: float) -> None:
        """仅供单元测试直接设定姿态角（不改变相机参数）。"""
        self._roll_deg = float(roll_deg)
        self._pitch_deg = float(pitch_deg)
        self._has_data = True
        self.update()

    def reset_camera(self) -> None:
        """一键恢复默认斜后上方视角（绝不改动姿态数据）。"""
        self.camera.reset()
        self.cameraChanged.emit(self.camera.azim_deg, self.camera.elev_deg, self.camera.distance)
        self.update()

    # --- 鼠标交互 ---

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._last_mouse_pos = event.position()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            pos = event.position()
            dx = pos.x() - self._last_mouse_pos.x()
            dy = pos.y() - self._last_mouse_pos.y()
            self._last_mouse_pos = pos
            # 横向拖动绕看方位，纵向拖动调整仰角
            self.camera.orbit(dx * 0.45, dy * 0.35)
            self.cameraChanged.emit(self.camera.azim_deg, self.camera.elev_deg, self.camera.distance)
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(Qt.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self.reset_camera()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta != 0:
            factor = 0.90 if delta > 0 else 1.11
            self.camera.zoom(factor)
            self.cameraChanged.emit(self.camera.azim_deg, self.camera.elev_deg, self.camera.distance)
            self.update()
            event.accept()
            return
        super().wheelEvent(event)

    # --- 三维软件渲染 ---

    def paintEvent(self, _event) -> None:  # noqa: ANN001
        w = float(max(1, self.width()))
        h = float(max(1, self.height()))

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        # 1. 深色工程背景渐变（柔和径向光晕，确保暗底高对比）
        bg = QLinearGradient(0.0, 0.0, 0.0, h)
        bg.setColorAt(0.0, QColor("#0B111C"))
        bg.setColorAt(0.55, QColor("#101827"))
        bg.setColorAt(1.0, QColor("#0C1320"))
        painter.fillRect(self.rect(), bg)

        glow = QRadialGradient(w * 0.5, h * 0.50, min(w, h) * 0.55)
        glow.setColorAt(0.0, QColor(14, 165, 233, 24))
        glow.setColorAt(0.65, QColor(15, 23, 42, 6))
        glow.setColorAt(1.0, QColor(15, 23, 42, 0))
        painter.fillRect(self.rect(), glow)

        rot = rotation_matrix_frd(self._roll_deg, self._pitch_deg)
        cam_pos, _r_cam, _u_cam, _f_cam = self.camera.camera_basis()

        # 2. 绘制参考地平面格线、世界参考轴与地面投影阴影
        self._draw_ground_plane(painter, w, h, rot)

        # 3. 变换四轴刚体顶点并向量化计算法向、背向剔除与双光源明暗
        verts_w = self._verts_body @ rot.T
        sx, sy, zc = self.camera.project_points(verts_w, w, h)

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

        # 对双面可见且背向相机的面翻转法向以保持正确受光
        flip_mask = visible_mask & (facings < 0.0)
        normals[flip_mask] = -normals[flip_mask]

        d1 = np.maximum(0.0, normals @ self._light_main)
        d2 = np.maximum(0.0, normals @ self._light_fill)
        intensities = np.minimum(1.16, 0.38 + 0.54 * d1 + 0.20 * d2)

        draw_items: list[tuple[float, QPolygonF, QColor, QColor, float]] = []
        vis_indices = np.flatnonzero(visible_mask)
        for fi in vis_indices:
            face = self._faces[int(fi)]
            ids = face.indices
            inten = float(intensities[fi])
            r_col = min(255, int(round(face.color[0] * inten)))
            g_col = min(255, int(round(face.color[1] * inten)))
            b_col = min(255, int(round(face.color[2] * inten)))
            fill_q = QColor(r_col, g_col, b_col, face.alpha)
            edge_q = QColor(face.edge_color[0], face.edge_color[1], face.edge_color[2], min(255, face.alpha))

            poly = QPolygonF([QPointF(float(sx[i]), float(sy[i])) for i in ids])
            depth = sum(float(zc[i]) for i in ids) / len(ids)
            draw_items.append((depth, poly, fill_q, edge_q, face.edge_width))

        # 4. 加入 4 个旋翼保护环（半透明圆盘 + 亮边，参与深度排序）
        for ring_pts_body, is_front, is_right in self._rotor_rings_body:
            ring_w = ring_pts_body @ rot.T
            rx, ry, rzc = self.camera.project_points(ring_w, w, h)
            poly = QPolygonF([QPointF(float(rx[i]), float(ry[i])) for i in range(len(rx))])
            if is_right:
                fill_q = QColor(16, 185, 129, 34)
                edge_q = QColor(52, 211, 153, 195 if is_front else 145)
            else:
                fill_q = QColor(14, 165, 233, 34)
                edge_q = QColor(56, 189, 248, 195 if is_front else 145)
            depth = float(np.mean(rzc))
            draw_items.append((depth, poly, fill_q, edge_q, 1.55 if is_front else 1.25))

        # 由远到近绘制（画家算法实现真实前后遮挡）
        draw_items.sort(key=lambda item: item[0], reverse=True)
        for _depth, poly, fill_q, edge_q, ew in draw_items:
            painter.setBrush(QBrush(fill_q))
            painter.setPen(QPen(edge_q, ew, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPolygon(poly)

        # 5. 绘制随机体旋转的机头方向箭头与精简 FRD 机体三轴
        self._draw_body_axes(painter, w, h, rot)

        # 6. 角落克制工程 HUD（状态、图例、航向 0° 固定参考、视角提示）
        self._draw_hud(painter, w, h)

        painter.end()

    def _draw_ground_plane(self, painter: QPainter, w: float, h: float, rot: np.ndarray) -> None:
        extent = 1.55
        gsx, gsy, gzc = self.camera.project_points(self._ground_grid_pts, w, h)
        painter.setPen(QPen(QColor(52, 74, 104, 130), 1.0))
        for k in range(0, len(gsx), 2):
            if gzc[k] > 0.2 and gzc[k + 1] > 0.2:
                painter.drawLine(
                    QPointF(float(gsx[k]), float(gsy[k])),
                    QPointF(float(gsx[k + 1]), float(gsy[k + 1])),
                )

        # 地平面中央参考十字：+X 前方（Yaw 0° 参考）与 +Y 右方
        ref_pts = np.array(
            [
                [0.0, 0.0, GROUND_Z_FRD],
                [extent * 1.02, 0.0, GROUND_Z_FRD],
                [0.0, extent * 0.96, GROUND_Z_FRD],
                [0.0, 0.0, 0.0],  # 机身质心垂直投影线
            ],
            dtype=np.float64,
        )
        rsx, rsy, rzc = self.camera.project_points(ref_pts, w, h)
        if np.all(rzc > 0.2):
            p_o = QPointF(float(rsx[0]), float(rsy[0]))
            p_x = QPointF(float(rsx[1]), float(rsy[1]))
            p_y = QPointF(float(rsx[2]), float(rsy[2]))
            p_c = QPointF(float(rsx[3]), float(rsy[3]))

            painter.setPen(QPen(QColor(245, 158, 11, 150), 1.4, Qt.DashLine))
            painter.drawLine(p_o, p_x)
            painter.setPen(QPen(QColor(16, 185, 129, 130), 1.2, Qt.DashLine))
            painter.drawLine(p_o, p_y)
            painter.setPen(QPen(QColor(148, 163, 184, 80), 1.0, Qt.DotLine))
            painter.drawLine(p_o, p_c)

        # 机体正投影地面阴影（强化空间倾角与悬空高度感）
        hull_w = self._shadow_hull_body @ rot.T
        shadow_pts = hull_w.copy()
        shadow_pts[:, 2] = GROUND_Z_FRD - 0.002
        ssx, ssy, szc = self.camera.project_points(shadow_pts, w, h)
        if np.all(szc > 0.2):
            shadow_poly = QPolygonF([QPointF(float(ssx[i]), float(ssy[i])) for i in range(len(ssx))])
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(2, 6, 23, 115))
            painter.drawPolygon(shadow_poly)

    def _draw_body_axes(self, painter: QPainter, w: float, h: float, rot: np.ndarray) -> None:
        # 机体三轴：+X 前（橙）、+Y 右（绿）、+Z 下（粉红）
        axes_body = np.array(
            [
                [0.0, 0.0, -0.06],      # 0: 顶面中心起点
                [1.18, 0.0, -0.06],     # 1: +X 机头前向箭头
                [0.0, 1.05, -0.06],     # 2: +Y 右侧轴
                [0.0, 0.0, 0.58],       # 3: +Z 向下轴
                [0.44, 0.0, -0.06],     # 4: 机头外沿起点
            ],
            dtype=np.float64,
        )
        axes_w = axes_body @ rot.T
        sx, sy, zc = self.camera.project_points(axes_w, w, h)
        if not np.all(zc > 0.2):
            return

        p0 = QPointF(float(sx[0]), float(sy[0]))
        px_start = QPointF(float(sx[4]), float(sy[4]))
        px_end = QPointF(float(sx[1]), float(sy[1]))
        py_end = QPointF(float(sx[2]), float(sy[2]))
        pz_end = QPointF(float(sx[3]), float(sy[3]))

        axis_font = QFont("Microsoft YaHei UI", 8)
        axis_font.setBold(True)
        painter.setFont(axis_font)

        # +X 机头指向（醒目琥珀橙箭头）
        self._draw_arrow(painter, px_start, px_end, QColor("#FBBF24"), 2.4)
        self._draw_axis_tag(painter, px_end + QPointF(6, -1), "机头 +X", QColor("#FDE68A"))

        # +Y 右侧轴
        self._draw_arrow(painter, p0, py_end, QColor(52, 211, 153, 220), 1.7)
        self._draw_axis_tag(painter, py_end + QPointF(6, 2), "+Y 右", QColor("#6EE7B7"))

        # +Z 向下轴
        self._draw_arrow(painter, p0, pz_end, QColor(251, 113, 133, 195), 1.5)
        self._draw_axis_tag(painter, pz_end + QPointF(6, 3), "+Z 下", QColor("#FDA4AF"))

    @staticmethod
    def _draw_axis_tag(painter: QPainter, pos: QPointF, text: str, color: QColor) -> None:
        fm = painter.fontMetrics()
        tw = float(fm.horizontalAdvance(text))
        th = float(fm.height())
        rect = QRectF(pos.x() - 3.0, pos.y() - th * 0.72, tw + 6.0, th + 2.0)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(11, 17, 28, 175))
        painter.drawRoundedRect(rect, 3.0, 3.0)
        painter.setPen(color)
        painter.drawText(pos, text)

    @staticmethod
    def _draw_arrow(painter: QPainter, p0: QPointF, p1: QPointF, color: QColor, width: float) -> None:
        painter.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(p0, p1)
        dx = p1.x() - p0.x()
        dy = p1.y() - p0.y()
        length = math.hypot(dx, dy)
        if length < 6.0:
            return
        ux, uy = dx / length, dy / length
        head = 7.5
        wing = 3.8
        left = QPointF(p1.x() - ux * head - uy * wing, p1.y() - uy * head + ux * wing)
        right = QPointF(p1.x() - ux * head + uy * wing, p1.y() - uy * head - ux * wing)
        painter.setBrush(QBrush(color))
        painter.setPen(Qt.NoPen)
        painter.drawPolygon(QPolygonF([p1, left, right]))

    def _draw_hud(self, painter: QPainter, w: float, h: float) -> None:
        # 左上角状态与来源胶囊
        state_map = {
            "STREAMING": ("实时联动中", QColor("#34D399"), QColor(6, 78, 59, 185)),
            "PAUSED": ("已暂停 · 保持当前帧", QColor("#FBBF24"), QColor(69, 26, 3, 195)),
            "COMPLETED": ("传输完成 · 保持末帧", QColor("#38BDF8"), QColor(12, 74, 110, 185)),
            "DISCONNECTED": (
                "已断开 · 保持末帧" if self._has_data else "等待连接 · 水平零位 (0°/0°)",
                QColor("#CBD5E1"),
                QColor(30, 41, 59, 190),
            ),
            "ERROR": ("连接异常", QColor("#FCA5A5"), QColor(127, 29, 29, 195)),
        }
        st_text, fg_col, bg_col = state_map.get(self._stream_state, state_map["DISCONNECTED"])
        sim_prefix = "模拟流" if self._is_simulated else "外部流"
        if self._has_data:
            top_text = f"{st_text} · {sim_prefix} · t = {self._rel_t_s:6.3f} s"
        else:
            top_text = f"{st_text} · 请点击上方“连接 / 开始”"

        hud_font = QFont("Microsoft YaHei UI", 9)
        hud_font.setBold(True)
        painter.setFont(hud_font)
        fm = painter.fontMetrics()
        pill_w = min(w - 24.0, float(fm.horizontalAdvance(top_text) + 22))
        pill_rect = QRectF(12.0, 10.0, pill_w, 26.0)
        path = QPainterPath()
        path.addRoundedRect(pill_rect, 7.0, 7.0)
        painter.fillPath(path, bg_col)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(fg_col, 1.0))
        painter.drawPath(path)
        painter.setPen(fg_col)
        painter.drawText(pill_rect.adjusted(10.0, 0.0, -8.0, 0.0), Qt.AlignVCenter | Qt.AlignLeft, top_text)

        # 左下角机身方位配色图例（顶栏已展示 Roll/Pitch/Yaw 数字读数，画布内保持克制不重复堆叠）
        small_font = QFont("Microsoft YaHei UI", 8)
        painter.setFont(small_font)
        legend_y = h - 12.0
        painter.setPen(QColor("#94A3B8"))
        painter.drawText(
            QPointF(12.0, legend_y),
            "机头(+X 橙) · 左(-Y 青) · 右(+Y 绿) · FRD 右手系",
        )

        # 右下角相机视角提示
        cam_txt = f"方位 {self.camera.azim_deg:+.0f}° · 仰角 {self.camera.elev_deg:+.0f}° · 缩放 {DEFAULT_CAMERA_DISTANCE / self.camera.distance:.2f}×"
        cw = float(painter.fontMetrics().horizontalAdvance(cam_txt))
        if w - cw - 24.0 > 265.0:
            painter.setPen(QColor("#64748B"))
            painter.drawText(QPointF(w - cw - 12.0, legend_y), cam_txt)
