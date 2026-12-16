"""
Palm Quad Lab V1.0「三维交互式部件实验室」纯数据与测验逻辑模块（无 GUI 依赖）。

职责：
1. 为 V0.9 的 14 类部件补充三维空间映射元数据（来源类型、爆炸矢量、聚焦点、装配顺序与演示解说）。
2. 明确区分「真实复用网格（MIT · Bitcraze）」「板载集成示意」「选配扩展示意」，绝不虚构实机数据。
3. 提供纯离线随机点击测验状态机（支持核心 8 项或全部 14 项，支持固定随机种子以便单元测试复现）。
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import random

from parts_atlas_data import QuadPartInfo, build_parts_catalog


ASSETS_3D_DIR: Path = Path(__file__).resolve().parent / "assets" / "parts_3d"
PROVENANCE_PATH: Path = ASSETS_3D_DIR / "provenance.json"
QML_SCENE_PATH: Path = ASSETS_3D_DIR / "PartsAtlas3DScene.qml"

REQUIRED_MIT_MESHES: tuple[str, ...] = (
    "cf_body.mesh",
    "4_motormounts.mesh",
    "4_motors.mesh",
    "battery.mesh",
    "battery_holder.mesh",
    "cw_prop.mesh",
    "ccw_prop.mesh",
    "2_pinheaders.mesh",
)


@dataclass(frozen=True)
class Part3DMetadata:
    """单个部件在三维实验室中的空间与呈现元数据（坐标系：mm，Y 轴向上，-Z 朝前）。"""

    part_id: str
    representation: str        # "mesh_mit" | "integrated_schematic" | "optional_schematic"
    representation_label: str  # 面向用户的中文清晰标注
    mesh_sources: tuple[str, ...]
    assembly_order: int        # 1..14 装配演示顺序
    assembly_caption: str      # 装配演示时的一句话解说
    assembled_center_mm: tuple[float, float, float]
    explode_offset_mm: tuple[float, float, float]
    focus_distance_mm: float


def build_parts_3d_metadata() -> tuple[Part3DMetadata, ...]:
    """构建 14 项部件的三维空间与装配元数据（与 build_parts_catalog 的 14 个 part_id 一一对应）。"""
    return (
        Part3DMetadata(
            part_id="frame",
            representation="mesh_mit",
            representation_label="真实复用网格（MIT · Bitcraze）",
            mesh_sources=("cf_body.mesh", "4_motormounts.mesh", "2_pinheaders.mesh"),
            assembly_order=1,
            assembly_caption="第 1 步：放置 X 型主体机架与电机座（整机骨架基准）",
            assembled_center_mm=(0.0, 0.0, 0.0),
            explode_offset_mm=(0.0, 0.0, 0.0),
            focus_distance_mm=135.0,
        ),
        Part3DMetadata(
            part_id="esc",
            representation="integrated_schematic",
            representation_label="板载集成示意（示意图元）",
            mesh_sources=(),
            assembly_order=2,
            assembly_caption="第 2 步：在机身主板下层/机臂根部布置电调功率驱动示意层",
            assembled_center_mm=(0.0, -3.5, 0.0),
            explode_offset_mm=(0.0, -18.0, 0.0),
            focus_distance_mm=85.0,
        ),
        Part3DMetadata(
            part_id="fc",
            representation="integrated_schematic",
            representation_label="板载集成示意（计划用 ESP32-S3，非实测）",
            mesh_sources=(),
            assembly_order=3,
            assembly_caption="第 3 步：在机身中心布置飞控主控示意区（项目计划用 ESP32-S3，尚未实测）",
            assembled_center_mm=(0.0, 3.8, -1.0),
            explode_offset_mm=(0.0, 16.0, -4.0),
            focus_distance_mm=80.0,
        ),
        Part3DMetadata(
            part_id="imu",
            representation="integrated_schematic",
            representation_label="板载集成示意（计划用 MPU6050，非实测）",
            mesh_sources=(),
            assembly_order=4,
            assembly_caption="第 4 步：在重心附近布置 IMU 惯性测量单元示意（项目计划用 MPU6050，尚未实测）",
            assembled_center_mm=(0.0, 6.2, -7.5),
            explode_offset_mm=(10.0, 22.0, -18.0),
            focus_distance_mm=72.0,
        ),
        Part3DMetadata(
            part_id="motor",
            representation="mesh_mit",
            representation_label="真实复用网格（MIT · Bitcraze）",
            mesh_sources=("4_motors.mesh",),
            assembly_order=5,
            assembly_caption="第 5 步：将四颗动力电机装入四个机臂末端电机座",
            assembled_center_mm=(31.0, -1.0, 31.0),
            explode_offset_mm=(0.0, -28.0, 0.0),
            focus_distance_mm=130.0,
        ),
        Part3DMetadata(
            part_id="receiver",
            representation="integrated_schematic",
            representation_label="板载 / 尾部通信示意（示意图元）",
            mesh_sources=(),
            assembly_order=6,
            assembly_caption="第 6 步：在机尾通信区安装接收机与天线示意模块",
            assembled_center_mm=(0.0, 3.2, 18.0),
            explode_offset_mm=(0.0, 12.0, 30.0),
            focus_distance_mm=82.0,
        ),
        Part3DMetadata(
            part_id="battery",
            representation="mesh_mit",
            representation_label="真实复用网格（MIT · Bitcraze）",
            mesh_sources=("battery.mesh", "battery_holder.mesh"),
            assembly_order=7,
            assembly_caption="第 7 步：沿中心轴安装锂电池与电池支架（重心居中）",
            assembled_center_mm=(0.0, 8.0, 0.0),
            explode_offset_mm=(0.0, 40.0, 0.0),
            focus_distance_mm=98.0,
        ),
        Part3DMetadata(
            part_id="propeller",
            representation="mesh_mit",
            representation_label="真实复用网格（MIT · Bitcraze）",
            mesh_sources=("cw_prop.mesh", "ccw_prop.mesh"),
            assembly_order=8,
            assembly_caption="第 8 步：在四颗电机轴端装上正反配对螺旋桨（对角同向、相邻反向）",
            assembled_center_mm=(31.0, 7.0, -31.0),
            explode_offset_mm=(16.0, 26.0, -16.0),
            focus_distance_mm=145.0,
        ),
        Part3DMetadata(
            part_id="camera",
            representation="optional_schematic",
            representation_label="选配 / 示意模块（非默认标配）",
            mesh_sources=(),
            assembly_order=9,
            assembly_caption="选配示意 9：机头前方安装摄像头模组（视野朝前）",
            assembled_center_mm=(0.0, 4.5, -31.0),
            explode_offset_mm=(0.0, 10.0, -26.0),
            focus_distance_mm=85.0,
        ),
        Part3DMetadata(
            part_id="rangefinder",
            representation="optional_schematic",
            representation_label="选配 / 示意模块（非默认标配）",
            mesh_sources=(),
            assembly_order=10,
            assembly_caption="选配示意 10：机腹前下方安装测距传感器（低空定高或避障）",
            assembled_center_mm=(0.0, -8.5, -18.0),
            explode_offset_mm=(18.0, -24.0, -28.0),
            focus_distance_mm=82.0,
        ),
        Part3DMetadata(
            part_id="gps",
            representation="optional_schematic",
            representation_label="选配 / 示意模块（仅室外，非默认标配）",
            mesh_sources=(),
            assembly_order=11,
            assembly_caption="选配示意 11：机身顶部空旷处抬高安装 GPS 陶瓷天线模块",
            assembled_center_mm=(0.0, 22.0, 16.0),
            explode_offset_mm=(0.0, 34.0, 18.0),
            focus_distance_mm=90.0,
        ),
        Part3DMetadata(
            part_id="barometer",
            representation="optional_schematic",
            representation_label="选配 / 示意模块（非默认标配）",
            mesh_sources=(),
            assembly_order=12,
            assembly_caption="选配示意 12：飞控右侧避风位安装气压计模块",
            assembled_center_mm=(15.5, 4.2, 2.0),
            explode_offset_mm=(26.0, 14.0, 4.0),
            focus_distance_mm=78.0,
        ),
        Part3DMetadata(
            part_id="magnetometer",
            representation="optional_schematic",
            representation_label="选配 / 示意模块（非默认标配）",
            mesh_sources=(),
            assembly_order=13,
            assembly_caption="选配示意 13：远离大电流区的外伸小板安装磁力计（电子罗盘）",
            assembled_center_mm=(-18.0, 12.0, 12.0),
            explode_offset_mm=(-28.0, 22.0, 16.0),
            focus_distance_mm=82.0,
        ),
        Part3DMetadata(
            part_id="optical_flow",
            representation="optional_schematic",
            representation_label="选配 / 示意模块（非默认标配）",
            mesh_sources=(),
            assembly_order=14,
            assembly_caption="选配示意 14：机腹中心垂直朝下安装光流传感器",
            assembled_center_mm=(0.0, -9.5, 4.0),
            explode_offset_mm=(0.0, -32.0, 8.0),
            focus_distance_mm=82.0,
        ),
    )


def get_parts_3d_map() -> dict[str, Part3DMetadata]:
    """返回 part_id -> Part3DMetadata 映射字典。"""
    return {m.part_id: m for m in build_parts_3d_metadata()}


def verify_offline_3d_assets() -> tuple[bool, list[str]]:
    """检查离线三维网格、QML 场景、许可文件与 provenance.json 是否完整存在。"""
    missing: list[str] = []
    if not QML_SCENE_PATH.is_file():
        missing.append(str(QML_SCENE_PATH))
    if not PROVENANCE_PATH.is_file():
        missing.append(str(PROVENANCE_PATH))
    license_path = ASSETS_3D_DIR / "third_party" / "bitcraze_crazyflie" / "LICENSE"
    if not license_path.is_file():
        missing.append(str(license_path))
    mesh_dir = ASSETS_3D_DIR / "meshes"
    for name in REQUIRED_MIT_MESHES:
        p = mesh_dir / name
        if not p.is_file() or p.stat().st_size == 0:
            missing.append(str(p))
    return (len(missing) == 0, missing)


def load_provenance() -> dict:
    """读取 provenance.json 记录。"""
    return json.loads(PROVENANCE_PATH.read_text(encoding="utf-8"))


@dataclass
class QuizAttemptResult:
    """单次测验点击判题结果。"""

    correct: bool
    target_id: str
    clicked_id: str
    feedback_text: str
    score_correct: int
    score_total: int
    streak: int


class PartsQuizEngine:
    """纯离线随机点击测验引擎（与 GUI 解耦，可独立单测）。"""

    def __init__(
        self,
        catalog: tuple[QuadPartInfo, ...] | None = None,
        seed: int | None = None,
    ) -> None:
        self._catalog: tuple[QuadPartInfo, ...] = catalog if catalog is not None else build_parts_catalog()
        self._by_id: dict[str, QuadPartInfo] = {p.part_id: p for p in self._catalog}
        self._rng = random.Random(seed)
        self.active: bool = False
        self.scope: str = "all"  # "core" | "all"
        self.target_id: str | None = None
        self.score_correct: int = 0
        self.score_total: int = 0
        self.streak: int = 0
        self.revealed: bool = False
        self._answered_current: bool = False

    def pool_ids(self) -> list[str]:
        if self.scope == "core":
            return [p.part_id for p in self._catalog if p.category == "core"]
        return [p.part_id for p in self._catalog]

    def start(self, scope: str = "all") -> QuadPartInfo:
        self.scope = "core" if scope == "core" else "all"
        self.active = True
        self.score_correct = 0
        self.score_total = 0
        self.streak = 0
        self.target_id = None
        return self.next_question()

    def stop(self) -> None:
        self.active = False
        self.target_id = None
        self.revealed = False
        self._answered_current = False

    def next_question(self) -> QuadPartInfo:
        pool = self.pool_ids()
        candidates = [pid for pid in pool if pid != self.target_id] if len(pool) > 1 else pool
        self.target_id = self._rng.choice(candidates)
        self.revealed = False
        self._answered_current = False
        return self._by_id[self.target_id]

    @property
    def current_target(self) -> QuadPartInfo | None:
        return self._by_id.get(self.target_id) if self.target_id else None

    def reveal_answer(self) -> QuadPartInfo | None:
        if not self.active or self.target_id is None:
            return None
        self.revealed = True
        self._answered_current = True
        self.streak = 0
        return self._by_id[self.target_id]

    def submit_click(self, clicked_id: str) -> QuizAttemptResult | None:
        if not self.active or self.target_id is None or clicked_id not in self._by_id:
            return None
        target = self._by_id[self.target_id]
        clicked = self._by_id[clicked_id]
        is_correct = clicked_id == self.target_id

        if not self._answered_current:
            self.score_total += 1
            if is_correct:
                self.score_correct += 1
                self.streak += 1
                self._answered_current = True
            else:
                self.streak = 0

        if is_correct:
            fb = f"✅ 答对了！正是【{target.name_zh}】（{target.layer_label}）。点击“下一题”继续。"
        else:
            fb = (
                f"❌ 你点到了【{clicked.name_zh}】，目标仍是【{target.name_zh}】。"
                f"提示：{target.layer_label} · {target.analogy_text}"
            )
        return QuizAttemptResult(
            correct=is_correct,
            target_id=self.target_id,
            clicked_id=clicked_id,
            feedback_text=fb,
            score_correct=self.score_correct,
            score_total=self.score_total,
            streak=self.streak,
        )
