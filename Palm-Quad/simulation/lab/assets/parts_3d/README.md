# Palm Quad Lab V1.0 三维部件资产说明与来源记录

本目录存放 Palm Quad Lab V1.0「三维交互式部件实验室」所使用的纯离线三维网格资产、上游许可全文及转换记录。

## 1. 上游来源与许可

- **上游仓库**：`https://github.com/bitcraze/crazyflie-simulation`
- **固定版本（Commit）**：`38388c9da728fa98a2f00f195d55eed484e85d11`
- **许可证**：MIT License（完整全文保留于 [`third_party/bitcraze_crazyflie/LICENSE`](third_party/bitcraze_crazyflie/LICENSE)）
- **使用边界**：仅复用静态几何网格（STL/DAE 参考），**未运行**上游仓库任何脚本、仿真或构建代码。

## 2. 转换工具与坐标变换

- **转换工具**：项目虚拟环境自带 `.venv/Scripts/pyside6-balsam.exe`（Qt Quick 3D 官方资产转换器），将上游二进制 `.stl` 直接转换为 Qt Quick 3D `.mesh` 文件，供离线加载。
- **坐标变换（仅在场景根节点施加，未破坏原始顶点比例）**：
  - 上游坐标系：米（m），Z 轴向上，机身中心位于 `Z ≈ 0.015 m`（电机中心位于 `(±0.031, ±0.031, 0.014) m`，桨中心位于 `(±0.031, ±0.031, 0.022) m`）。
  - 场景坐标系：毫米（mm，1 Qt 单位 = 1 mm），Y 轴向上。
  - 根节点变换：`scale = (1000, 1000, 1000)`，`eulerRotation = (-90°, 0°, 0°)`，`y = -15 mm`。
- **完整校验信息**：各文件字节数、三角形数、原始包围盒与 SHA-256 哈希均记录于 [`provenance.json`](provenance.json)。

## 3. 14 项部件三维映射说明（明确区分真实复用 / 板载集成 / 选配示意）

| 类别 | 部件 | 三维呈现方式 |
|---|---|---|
| 核心部件（真实复用网格） | `frame` 机架 | `cf_body.mesh` + `4_motormounts.mesh` + `2_pinheaders.mesh` |
| 核心部件（真实复用网格） | `propeller` 螺旋桨 | 2× `cw_prop.mesh` + 2× `ccw_prop.mesh`（对角同向、相邻反向） |
| 核心部件（真实复用网格） | `motor` 电机 | `4_motors.mesh` |
| 核心部件（真实复用网格） | `battery` 电池 | `battery.mesh` + `battery_holder.mesh` |
| 核心部件（板载集成示意） | `esc` 电调、`fc` 飞控、`imu` IMU、`receiver` 接收机 | 基于 Qt 内置基础几何体在主板/尾部对应空间位置构建清晰示意块（`fc` 标计划 ESP32-S3、`imu` 标计划 MPU6050，均非实测） |
| 选配扩展（选配 / 示意） | `camera`、`rangefinder`、`gps`、`barometer`、`magnetometer`、`optical_flow` | 独立紫色/青色系选配示意模块，默认隐藏以避免误解为实机已有，可一键开启或在选中/测验时显示 |
