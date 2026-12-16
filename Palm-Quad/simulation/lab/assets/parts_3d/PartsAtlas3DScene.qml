import QtQuick
import QtQuick3D

Item {
    id: root
    anchors.fill: parent

    // --- 外部（Python）可读写的状态属性 ---
    property string selectedPartId: "fc"
    property string hoveredPartId: ""
    property string quizTargetId: ""
    property bool quizHighlightAnswer: false

    property real explodeAmount: 0.0       // 0.0 = 装配完成, 1.0 = 完全爆炸分离
    property bool isolateMode: false       // 隔离放大当前选中部件
    property bool xrayMode: false          // 机架/外壳半透明透视模式
    property bool showOptional: false      // 是否显示 6 项选配示意模块

    // 装配空间演示动画状态
    property bool assemblyActive: false
    property real assemblyProgress: 1.0    // 0.0 = 全部分离, 1.0 = 全部装回
    property int assemblyTotalSteps: 8     // 8 (仅核心) 或 14 (含选配)

    // 相机参数（mm，Y 轴向上，-Z 朝机头前方）
    property real cameraYaw: 34.0
    property real cameraPitch: -28.0
    property real cameraDistance: 165.0
    property real targetX: 0.0
    property real targetY: 2.0
    property real targetZ: 0.0
    property bool smoothCamera: true

    signal partClicked(string partId)
    signal partHovered(string partId)
    signal backgroundClicked()

    // --- 部件辅助函数（均显式依赖 root 属性，确保 QML 绑定可靠刷新） ---
    function partExplode(order) {
        if (!root.assemblyActive) {
            return root.explodeAmount
        }
        var total = Math.max(1, root.assemblyTotalSteps)
        var stepPos = root.assemblyProgress * total
        // order 从 1 开始：当 stepPos <= order - 1 时完全分离(1.0)；当 stepPos >= order 时完全到位(0.0)
        var raw = order - stepPos
        if (raw <= 0.0) return 0.0
        if (raw >= 1.0) return 1.0
        // 三次平滑缓动
        return raw * raw * (3.0 - 2.0 * raw)
    }

    function partVisible(pid, isOptional) {
        if (root.isolateMode && root.selectedPartId !== "" && root.selectedPartId !== pid) {
            return false
        }
        if (isOptional && !root.showOptional && root.selectedPartId !== pid && !(root.quizHighlightAnswer && root.quizTargetId === pid)) {
            return false
        }
        return true
    }

    function partOpacity(pid, isOuter) {
        if (root.xrayMode && isOuter && root.selectedPartId !== pid) {
            return 0.24
        }
        return 1.0
    }

    function partEmissive(pid: string, accentColor: color): vector3d {
        if (root.quizHighlightAnswer && root.quizTargetId === pid) {
            return Qt.vector3d(0.45, 0.95, 0.45)
        }
        if (root.selectedPartId === pid) {
            return Qt.vector3d(accentColor.r * 0.52, accentColor.g * 0.52, accentColor.b * 0.52)
        }
        if (root.hoveredPartId === pid) {
            return Qt.vector3d(accentColor.r * 0.22, accentColor.g * 0.22, accentColor.b * 0.22)
        }
        return Qt.vector3d(0.0, 0.0, 0.0)
    }

    function partBaseColor(pid, normalColor, accentColor) {
        if (root.quizHighlightAnswer && root.quizTargetId === pid) {
            return "#34D399"
        }
        if (root.selectedPartId === pid) {
            return Qt.tint(normalColor, Qt.rgba(accentColor.r, accentColor.g, accentColor.b, 0.55))
        }
        if (root.hoveredPartId === pid) {
            return Qt.tint(normalColor, Qt.rgba(accentColor.r, accentColor.g, accentColor.b, 0.24))
        }
        return normalColor
    }

    // 14 项部件的基准空间中心与爆炸偏移（与 parts_atlas_3d_data.py 一致）
    readonly property var partCoords: ({
        "frame":        { cx: 0.0,   cy: 0.0,   cz: 0.0,   ex: 0.0,   ey: 0.0,   ez: 0.0,   dist: 145.0, order: 1 },
        "esc":          { cx: 0.0,   cy: -3.5,  cz: 0.0,   ex: 0.0,   ey: -18.0, ez: 0.0,   dist: 88.0,  order: 2 },
        "fc":           { cx: 0.0,   cy: 3.8,   cz: -1.0,  ex: 0.0,   ey: 16.0,  ez: -4.0,  dist: 82.0,  order: 3 },
        "imu":          { cx: 0.0,   cy: 6.2,   cz: -7.5,  ex: 10.0,  ey: 22.0,  ez: -18.0, dist: 74.0,  order: 4 },
        "motor":        { cx: 31.0,  cy: -1.0,  cz: 31.0,  ex: 0.0,   ey: -28.0, ez: 0.0,   dist: 135.0, order: 5 },
        "receiver":     { cx: 0.0,   cy: 3.2,   cz: 18.0,  ex: 0.0,   ey: 12.0,  ez: 30.0,  dist: 86.0,  order: 6 },
        "battery":      { cx: 0.0,   cy: 8.0,   cz: 0.0,   ex: 0.0,   ey: 40.0,  ez: 0.0,   dist: 102.0, order: 7 },
        "propeller":    { cx: 31.0,  cy: 7.0,   cz: -31.0, ex: 16.0,  ey: 26.0,  ez: -16.0, dist: 150.0, order: 8 },
        "camera":       { cx: 0.0,   cy: 4.5,   cz: -31.0, ex: 0.0,   ey: 10.0,  ez: -26.0, dist: 86.0,  order: 9 },
        "rangefinder":  { cx: 0.0,   cy: -8.5,  cz: -18.0, ex: 18.0,  ey: -24.0, ez: -28.0, dist: 86.0,  order: 10 },
        "gps":          { cx: 0.0,   cy: 22.0,  cz: 16.0,  ex: 0.0,   ey: 34.0,  ez: 18.0,  dist: 94.0,  order: 11 },
        "barometer":    { cx: 15.5,  cy: 4.2,   cz: 2.0,   ex: 26.0,  ey: 14.0,  ez: 4.0,   dist: 80.0,  order: 12 },
        "magnetometer": { cx: -18.0, cy: 12.0,  cz: 12.0,  ex: -28.0, ey: 22.0,  ez: 16.0,  dist: 86.0,  order: 13 },
        "optical_flow": { cx: 0.0,   cy: -9.5,  cz: 4.0,   ex: 0.0,   ey: -32.0, ez: 8.0,   dist: 84.0,  order: 14 }
    })

    function resetCamera() {
        root.smoothCamera = true
        root.cameraYaw = 34.0
        root.cameraPitch = -28.0
        root.cameraDistance = 165.0
        root.targetX = 0.0
        root.targetY = 2.0
        root.targetZ = 0.0
    }

    function focusOnPart(pid) {
        var info = partCoords[pid]
        if (!info) {
            resetCamera()
            return
        }
        var k = root.partExplode(info.order)
        root.smoothCamera = true
        root.targetX = info.cx + info.ex * k
        root.targetY = info.cy + info.ey * k
        root.targetZ = info.cz + info.ez * k
        root.cameraDistance = info.dist
        if (pid === "optical_flow" || pid === "rangefinder" || pid === "esc") {
            root.cameraPitch = 22.0
        } else {
            root.cameraPitch = -26.0
        }
    }

    function pickAt(px, py) {
        var res = view3d.pick(px, py)
        if (res && res.objectHit) {
            var name = res.objectHit.objectName
            if (name && name.indexOf("part:") === 0) {
                return name.substring(5)
            }
        }
        return ""
    }

    function projectPartToScreen(pid) {
        var info = partCoords[pid]
        if (!info) {
            return { x: -1, y: -1, valid: false }
        }
        var k = root.partExplode(info.order)
        var wx = info.cx + info.ex * k
        var wy = info.cy + info.ey * k
        var wz = info.cz + info.ez * k
        var pt = view3d.mapFrom3DScene(Qt.vector3d(wx, wy, wz))
        return { x: pt.x, y: pt.y, valid: (pt.x >= 0 && pt.y >= 0 && pt.x <= view3d.width && pt.y <= view3d.height) }
    }

    // --- 相机平滑过渡行为（仅在 smoothCamera 为真时启用） ---
    Behavior on cameraYaw      { enabled: root.smoothCamera; NumberAnimation { duration: 240; easing.type: Easing.OutCubic } }
    Behavior on cameraPitch    { enabled: root.smoothCamera; NumberAnimation { duration: 240; easing.type: Easing.OutCubic } }
    Behavior on cameraDistance { enabled: root.smoothCamera; NumberAnimation { duration: 240; easing.type: Easing.OutCubic } }
    Behavior on targetX        { enabled: root.smoothCamera; NumberAnimation { duration: 240; easing.type: Easing.OutCubic } }
    Behavior on targetY        { enabled: root.smoothCamera; NumberAnimation { duration: 240; easing.type: Easing.OutCubic } }
    Behavior on targetZ        { enabled: root.smoothCamera; NumberAnimation { duration: 240; easing.type: Easing.OutCubic } }

    // 深色实验室渐变背景
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#0B1324" }
            GradientStop { position: 0.65; color: "#0F1A2E" }
            GradientStop { position: 1.0; color: "#09101D" }
        }
    }

    View3D {
        id: view3d
        anchors.fill: parent
        camera: mainCamera

        environment: SceneEnvironment {
            backgroundMode: SceneEnvironment.Transparent
            antialiasingMode: SceneEnvironment.MSAA
            antialiasingQuality: SceneEnvironment.High
            aoEnabled: false
        }

        // --- 三点工作室照明 ---
        DirectionalLight {
            eulerRotation: Qt.vector3d(-42, 32, 0)
            brightness: 1.45
            color: "#F8FAFC"
            ambientColor: "#334155"
        }
        DirectionalLight {
            eulerRotation: Qt.vector3d(-20, -135, 0)
            brightness: 0.72
            color: "#BAE6FD"
        }
        DirectionalLight {
            eulerRotation: Qt.vector3d(55, 160, 0)
            brightness: 0.42
            color: "#93C5FD"
        }

        // --- 轨道/缩放/平移相机架 ---
        Node {
            id: cameraRig
            // Keep expanded parts inside the viewport without overwriting user zoom.
            readonly property real spread: root.isolateMode ? 0 : (root.assemblyActive ? 1 : root.explodeAmount)
            readonly property real widePart: root.isolateMode && (root.selectedPartId === "propeller" || root.selectedPartId === "motor") ? 1 : 0
            position: Qt.vector3d(root.targetX * (1 - widePart), root.targetY + 8 * spread, root.targetZ * (1 - widePart))
            eulerRotation: Qt.vector3d(root.cameraPitch, root.cameraYaw, 0)

            PerspectiveCamera {
                id: mainCamera
                z: root.cameraDistance * (1.06 + 0.48 * cameraRig.spread + cameraRig.widePart * (0.1 + 0.48 * root.explodeAmount)) * Math.max(1, 1.42 * view3d.height / Math.max(1, view3d.width))
                clipNear: 1.0
                clipFar: 2000.0
                fieldOfView: 38.0
            }
        }

        // --- 参考底盘网格与机头朝向标（不可拾取，仅提供空间透视参照） ---
        Node {
            id: stageGrid
            y: -22.0 - 27 * cameraRig.spread
            visible: !root.isolateMode && root.cameraPitch < 0

            // 中心参考盘
            Model {
                source: "#Cylinder"
                scale: Qt.vector3d(1.15, 0.008, 1.15)
                materials: PrincipledMaterial {
                    baseColor: "#132238"
                    roughness: 0.85
                    metalness: 0.1
                }
            }
            // 前向指示箭头（-Z 朝前）
            Model {
                source: "#Cone"
                position: Qt.vector3d(0, 0.8, -68)
                eulerRotation: Qt.vector3d(-90, 0, 0)
                scale: Qt.vector3d(0.08, 0.12, 0.08)
                materials: PrincipledMaterial {
                    baseColor: "#38BDF8"
                    emissiveFactor: Qt.vector3d(0.15, 0.45, 0.65)
                    roughness: 0.35
                }
            }
            // X / Z 细参考轴线
            Model {
                source: "#Cube"
                position: Qt.vector3d(0, 0.5, 0)
                scale: Qt.vector3d(1.25, 0.004, 0.006)
                materials: PrincipledMaterial { baseColor: "#1E3A5F"; roughness: 0.9 }
            }
            Model {
                source: "#Cube"
                position: Qt.vector3d(0, 0.5, 0)
                scale: Qt.vector3d(0.006, 0.004, 1.25)
                materials: PrincipledMaterial { baseColor: "#1E3A5F"; roughness: 0.9 }
            }
        }

        // =====================================================================
        // 1. 核心部件：机架 frame（Bitcraze MIT 真实网格 cf_body + 4_motormounts + 2_pinheaders）
        // =====================================================================
        Node {
            id: partFrame
            visible: root.partVisible("frame", false)
            opacity: root.partOpacity("frame", true)

            Node {
                position: Qt.vector3d(0, -15, 0)
                eulerRotation: Qt.vector3d(-90, 0, 0)
                scale: Qt.vector3d(1000, 1000, 1000)

                Model {
                    objectName: "part:frame"
                    pickable: partFrame.visible
                    source: "meshes/cf_body.mesh"
                    materials: PrincipledMaterial {
                        baseColor: root.partBaseColor("frame", "#1F2D42", "#38BDF8")
                        emissiveFactor: root.partEmissive("frame", "#38BDF8")
                        metalness: 0.35
                        roughness: 0.42
                    }
                }
                Model {
                    objectName: "part:frame"
                    pickable: partFrame.visible
                    source: "meshes/4_motormounts.mesh"
                    materials: PrincipledMaterial {
                        baseColor: root.partBaseColor("frame", "#334155", "#38BDF8")
                        emissiveFactor: root.partEmissive("frame", "#38BDF8")
                        metalness: 0.2
                        roughness: 0.5
                    }
                }
                Model {
                    objectName: "part:frame"
                    pickable: partFrame.visible
                    source: "meshes/2_pinheaders.mesh"
                    materials: PrincipledMaterial {
                        baseColor: root.partBaseColor("frame", "#64748B", "#38BDF8")
                        emissiveFactor: root.partEmissive("frame", "#38BDF8")
                        metalness: 0.65
                        roughness: 0.35
                    }
                }
            }
        }

        // =====================================================================
        // 2. 核心部件：螺旋桨 propeller（4 × Bitcraze MIT 真实网格 cw_prop / ccw_prop）
        // =====================================================================
        Node {
            id: partPropeller
            visible: root.partVisible("propeller", false)
            opacity: root.partOpacity("propeller", true)

            property real k: root.partExplode(8)

            // 前右 FR (+31, +7, -31) CCW
            Node {
                position: Qt.vector3d(31 + 16 * partPropeller.k, 7 + 26 * partPropeller.k, -31 - 16 * partPropeller.k)
                eulerRotation: Qt.vector3d(-90, 0, 28)
                scale: Qt.vector3d(1000, 1000, 1000)
                Model {
                    objectName: "part:propeller"
                    pickable: partPropeller.visible
                    source: "meshes/ccw_prop.mesh"
                    materials: PrincipledMaterial {
                        baseColor: root.partBaseColor("propeller", "#22D3EE", "#22D3EE")
                        emissiveFactor: root.partEmissive("propeller", "#22D3EE")
                        metalness: 0.15
                        roughness: 0.32
                    }
                }
            }
            // 前左 FL (-31, +7, -31) CW
            Node {
                position: Qt.vector3d(-31 - 16 * partPropeller.k, 7 + 26 * partPropeller.k, -31 - 16 * partPropeller.k)
                eulerRotation: Qt.vector3d(-90, 0, -28)
                scale: Qt.vector3d(1000, 1000, 1000)
                Model {
                    objectName: "part:propeller"
                    pickable: partPropeller.visible
                    source: "meshes/cw_prop.mesh"
                    materials: PrincipledMaterial {
                        baseColor: root.partBaseColor("propeller", "#22D3EE", "#22D3EE")
                        emissiveFactor: root.partEmissive("propeller", "#22D3EE")
                        metalness: 0.15
                        roughness: 0.32
                    }
                }
            }
            // 后左 RL (-31, +7, +31) CCW
            Node {
                position: Qt.vector3d(-31 - 16 * partPropeller.k, 7 + 26 * partPropeller.k, 31 + 16 * partPropeller.k)
                eulerRotation: Qt.vector3d(-90, 0, 35)
                scale: Qt.vector3d(1000, 1000, 1000)
                Model {
                    objectName: "part:propeller"
                    pickable: partPropeller.visible
                    source: "meshes/ccw_prop.mesh"
                    materials: PrincipledMaterial {
                        baseColor: root.partBaseColor("propeller", "#38BDF8", "#22D3EE")
                        emissiveFactor: root.partEmissive("propeller", "#22D3EE")
                        metalness: 0.15
                        roughness: 0.32
                    }
                }
            }
            // 后右 RR (+31, +7, +31) CW
            Node {
                position: Qt.vector3d(31 + 16 * partPropeller.k, 7 + 26 * partPropeller.k, 31 + 16 * partPropeller.k)
                eulerRotation: Qt.vector3d(-90, 0, -35)
                scale: Qt.vector3d(1000, 1000, 1000)
                Model {
                    objectName: "part:propeller"
                    pickable: partPropeller.visible
                    source: "meshes/cw_prop.mesh"
                    materials: PrincipledMaterial {
                        baseColor: root.partBaseColor("propeller", "#38BDF8", "#22D3EE")
                        emissiveFactor: root.partEmissive("propeller", "#22D3EE")
                        metalness: 0.15
                        roughness: 0.32
                    }
                }
            }
        }

        // =====================================================================
        // 3. 核心部件：电机 motor（Bitcraze MIT 真实网格 4_motors.mesh）
        // =====================================================================
        Node {
            id: partMotor
            visible: root.partVisible("motor", false)
            opacity: root.partOpacity("motor", false)
            property real k: root.partExplode(5)
            position: Qt.vector3d(0, -28.0 * k, 0)

            Node {
                position: Qt.vector3d(0, -15, 0)
                eulerRotation: Qt.vector3d(-90, 0, 0)
                scale: Qt.vector3d(1000, 1000, 1000)
                Model {
                    objectName: "part:motor"
                    pickable: partMotor.visible
                    source: "meshes/4_motors.mesh"
                    materials: PrincipledMaterial {
                        baseColor: root.partBaseColor("motor", "#CBD5E1", "#60A5FA")
                        emissiveFactor: root.partEmissive("motor", "#60A5FA")
                        metalness: 0.78
                        roughness: 0.25
                    }
                }
            }
        }

        // =====================================================================
        // 4. 核心部件：电调 esc（板载/下层功率驱动示意）
        // =====================================================================
        Node {
            id: partEsc
            visible: root.partVisible("esc", false)
            opacity: root.partOpacity("esc", false)
            property real k: root.partExplode(2)
            position: Qt.vector3d(0, -3.5 - 18.0 * k, 0)

            // 中心四合一驱动板示意
            Model {
                objectName: "part:esc"
                pickable: partEsc.visible
                source: "#Cube"
                scale: Qt.vector3d(0.20, 0.022, 0.20)
                materials: PrincipledMaterial {
                    baseColor: root.partBaseColor("esc", "#059669", "#34D399")
                    emissiveFactor: root.partEmissive("esc", "#34D399")
                    metalness: 0.25
                    roughness: 0.45
                }
            }
            // 四角 MOSFET 功率管示意块
            Repeater3D {
                model: [
                    Qt.vector3d(7.5, -1.2, -7.5),
                    Qt.vector3d(-7.5, -1.2, -7.5),
                    Qt.vector3d(-7.5, -1.2, 7.5),
                    Qt.vector3d(7.5, -1.2, 7.5)
                ]
                delegate: Model {
                    objectName: "part:esc"
                    pickable: partEsc.visible
                    source: "#Cube"
                    position: modelData
                    scale: Qt.vector3d(0.045, 0.018, 0.045)
                    materials: PrincipledMaterial {
                        baseColor: root.partBaseColor("esc", "#10B981", "#34D399")
                        emissiveFactor: root.partEmissive("esc", "#34D399")
                        metalness: 0.4
                        roughness: 0.35
                    }
                }
            }
        }

        // =====================================================================
        // 5. 核心部件：飞控 fc（板载中心主控示意 · 计划用 ESP32-S3，非实测）
        // =====================================================================
        Node {
            id: partFc
            visible: root.partVisible("fc", false)
            opacity: root.partOpacity("fc", false)
            property real k: root.partExplode(3)
            position: Qt.vector3d(0, 3.8 + 16.0 * k, -1.0 - 4.0 * k)

            // 飞控主控板/芯片封装底座
            Model {
                objectName: "part:fc"
                pickable: partFc.visible
                source: "#Cube"
                scale: Qt.vector3d(0.16, 0.026, 0.17)
                materials: PrincipledMaterial {
                    baseColor: root.partBaseColor("fc", "#0284C7", "#0EA5E9")
                    emissiveFactor: root.partEmissive("fc", "#0EA5E9")
                    metalness: 0.3
                    roughness: 0.38
                }
            }
            // 金属屏蔽壳示意
            Model {
                objectName: "part:fc"
                pickable: partFc.visible
                source: "#Cube"
                position: Qt.vector3d(0, 1.6, 1.0)
                scale: Qt.vector3d(0.11, 0.018, 0.11)
                materials: PrincipledMaterial {
                    baseColor: root.partBaseColor("fc", "#7DD3FC", "#0EA5E9")
                    emissiveFactor: root.partEmissive("fc", "#0EA5E9")
                    metalness: 0.65
                    roughness: 0.28
                }
            }
            // 板面机头朝向小箭头
            Model {
                objectName: "part:fc"
                pickable: partFc.visible
                source: "#Cone"
                position: Qt.vector3d(0, 1.8, -6.5)
                eulerRotation: Qt.vector3d(-90, 0, 0)
                scale: Qt.vector3d(0.026, 0.04, 0.015)
                materials: PrincipledMaterial {
                    baseColor: "#E0F2FE"
                    emissiveFactor: Qt.vector3d(0.2, 0.5, 0.7)
                    roughness: 0.3
                }
            }
        }

        // =====================================================================
        // 6. 核心部件：IMU imu（板载重心传感芯片示意 · 计划用 MPU6050，非实测）
        // =====================================================================
        Node {
            id: partImu
            visible: root.partVisible("imu", false)
            opacity: root.partOpacity("imu", false)
            property real k: root.partExplode(4)
            position: Qt.vector3d(10.0 * k, 6.2 + 22.0 * k, -7.5 - 18.0 * k)

            Model {
                objectName: "part:imu"
                pickable: partImu.visible
                source: "#Cube"
                scale: Qt.vector3d(0.075, 0.024, 0.075)
                materials: PrincipledMaterial {
                    baseColor: root.partBaseColor("imu", "#F59E0B", "#F59E0B")
                    emissiveFactor: root.partEmissive("imu", "#F59E0B")
                    metalness: 0.45
                    roughness: 0.32
                }
            }
            // 三轴微标（红 X / 绿 Y / 蓝 Z 直观表达三轴惯性感知）
            Model {
                objectName: "part:imu"
                pickable: partImu.visible
                source: "#Cube"
                position: Qt.vector3d(4.5, 1.0, 0)
                scale: Qt.vector3d(0.05, 0.008, 0.008)
                materials: PrincipledMaterial { baseColor: "#F87171"; emissiveFactor: Qt.vector3d(0.4, 0.1, 0.1) }
            }
            Model {
                objectName: "part:imu"
                pickable: partImu.visible
                source: "#Cube"
                position: Qt.vector3d(0, 3.6, 0)
                scale: Qt.vector3d(0.008, 0.05, 0.008)
                materials: PrincipledMaterial { baseColor: "#34D399"; emissiveFactor: Qt.vector3d(0.1, 0.4, 0.2) }
            }
            Model {
                objectName: "part:imu"
                pickable: partImu.visible
                source: "#Cube"
                position: Qt.vector3d(0, 1.0, -4.5)
                scale: Qt.vector3d(0.008, 0.008, 0.05)
                materials: PrincipledMaterial { baseColor: "#60A5FA"; emissiveFactor: Qt.vector3d(0.1, 0.25, 0.45) }
            }
        }

        // =====================================================================
        // 7. 核心部件：电池 battery（Bitcraze MIT 真实网格 battery + battery_holder）
        // =====================================================================
        Node {
            id: partBattery
            visible: root.partVisible("battery", false)
            opacity: root.partOpacity("battery", false)
            property real k: root.partExplode(7)
            position: Qt.vector3d(0, 40.0 * k, 0)

            Node {
                position: Qt.vector3d(0, -15, 0)
                eulerRotation: Qt.vector3d(-90, 0, 0)
                scale: Qt.vector3d(1000, 1000, 1000)

                Model {
                    objectName: "part:battery"
                    pickable: partBattery.visible
                    source: "meshes/battery.mesh"
                    materials: PrincipledMaterial {
                        baseColor: root.partBaseColor("battery", "#10B981", "#10B981")
                        emissiveFactor: root.partEmissive("battery", "#10B981")
                        metalness: 0.55
                        roughness: 0.30
                    }
                }
                Model {
                    objectName: "part:battery"
                    pickable: partBattery.visible
                    source: "meshes/battery_holder.mesh"
                    opacity: root.partOpacity("battery", true)
                    materials: PrincipledMaterial {
                        baseColor: root.partBaseColor("battery", "#475569", "#10B981")
                        emissiveFactor: root.partEmissive("battery", "#10B981")
                        metalness: 0.25
                        roughness: 0.48
                    }
                }
            }
        }

        // =====================================================================
        // 8. 核心部件：接收机 receiver（尾部无线模块与天线示意）
        // =====================================================================
        Node {
            id: partReceiver
            visible: root.partVisible("receiver", false)
            opacity: root.partOpacity("receiver", false)
            property real k: root.partExplode(6)
            position: Qt.vector3d(0, 3.2 + 12.0 * k, 18.0 + 30.0 * k)

            Model {
                objectName: "part:receiver"
                pickable: partReceiver.visible
                source: "#Cube"
                scale: Qt.vector3d(0.11, 0.026, 0.08)
                materials: PrincipledMaterial {
                    baseColor: root.partBaseColor("receiver", "#2563EB", "#38BDF8")
                    emissiveFactor: root.partEmissive("receiver", "#38BDF8")
                    metalness: 0.3
                    roughness: 0.4
                }
            }
            // 尾向微型天线
            Model {
                objectName: "part:receiver"
                pickable: partReceiver.visible
                source: "#Cylinder"
                position: Qt.vector3d(0, 4.5, 5.5)
                eulerRotation: Qt.vector3d(35, 0, 0)
                scale: Qt.vector3d(0.014, 0.13, 0.014)
                materials: PrincipledMaterial {
                    baseColor: root.partBaseColor("receiver", "#93C5FD", "#38BDF8")
                    emissiveFactor: root.partEmissive("receiver", "#38BDF8")
                    metalness: 0.5
                    roughness: 0.35
                }
            }
        }

        // =====================================================================
        // 9 ~ 14. 选配扩展部件（默认隐藏，避免误解为实机已有；支持一键开启/单选高亮/测验显示）
        // =====================================================================

        // 9. 选配：摄像头 camera（机头前方）
        Node {
            id: partCamera
            visible: root.partVisible("camera", true)
            property real k: root.partExplode(9)
            position: Qt.vector3d(0, 4.5 + 10.0 * k, -31.0 - 26.0 * k)

            Model {
                objectName: "part:camera"
                pickable: partCamera.visible
                source: "#Cube"
                scale: Qt.vector3d(0.11, 0.095, 0.075)
                materials: PrincipledMaterial {
                    baseColor: root.partBaseColor("camera", "#7C3AED", "#A78BFA")
                    emissiveFactor: root.partEmissive("camera", "#A78BFA")
                    metalness: 0.25
                    roughness: 0.38
                }
            }
            Model {
                objectName: "part:camera"
                pickable: partCamera.visible
                source: "#Cylinder"
                position: Qt.vector3d(0, 0, -5.0)
                eulerRotation: Qt.vector3d(90, 0, 0)
                scale: Qt.vector3d(0.068, 0.05, 0.068)
                materials: PrincipledMaterial {
                    baseColor: root.partBaseColor("camera", "#C4B5FD", "#A78BFA")
                    emissiveFactor: root.partEmissive("camera", "#A78BFA")
                    metalness: 0.7
                    roughness: 0.2
                }
            }
        }

        // 10. 选配：测距传感器 rangefinder（机腹前下方）
        Node {
            id: partRangefinder
            visible: root.partVisible("rangefinder", true)
            property real k: root.partExplode(10)
            position: Qt.vector3d(18.0 * k, -8.5 - 24.0 * k, -18.0 - 28.0 * k)

            Model {
                objectName: "part:rangefinder"
                pickable: partRangefinder.visible
                source: "#Cube"
                scale: Qt.vector3d(0.14, 0.04, 0.07)
                materials: PrincipledMaterial {
                    baseColor: root.partBaseColor("rangefinder", "#9333EA", "#C084FC")
                    emissiveFactor: root.partEmissive("rangefinder", "#C084FC")
                    metalness: 0.25
                    roughness: 0.4
                }
            }
            Model {
                objectName: "part:rangefinder"
                pickable: partRangefinder.visible
                source: "#Cylinder"
                position: Qt.vector3d(-3.2, -1.8, -2.5)
                eulerRotation: Qt.vector3d(45, 0, 0)
                scale: Qt.vector3d(0.032, 0.022, 0.032)
                materials: PrincipledMaterial { baseColor: "#E9D5FF"; metalness: 0.6; roughness: 0.2 }
            }
            Model {
                objectName: "part:rangefinder"
                pickable: partRangefinder.visible
                source: "#Cylinder"
                position: Qt.vector3d(3.2, -1.8, -2.5)
                eulerRotation: Qt.vector3d(45, 0, 0)
                scale: Qt.vector3d(0.032, 0.022, 0.032)
                materials: PrincipledMaterial { baseColor: "#E9D5FF"; metalness: 0.6; roughness: 0.2 }
            }
        }

        // 11. 选配：GPS 模块 gps（顶部空旷抬高支架）
        Node {
            id: partGps
            visible: root.partVisible("gps", true)
            property real k: root.partExplode(11)
            position: Qt.vector3d(0, 22.0 + 34.0 * k, 16.0 + 18.0 * k)

            // 抬高小支架柱
            Model {
                objectName: "part:gps"
                pickable: partGps.visible
                source: "#Cylinder"
                position: Qt.vector3d(0, -8.5, 0)
                scale: Qt.vector3d(0.022, 0.16, 0.022)
                materials: PrincipledMaterial {
                    baseColor: root.partBaseColor("gps", "#64748B", "#F472B6")
                    emissiveFactor: root.partEmissive("gps", "#F472B6")
                    metalness: 0.4
                    roughness: 0.45
                }
            }
            // 顶部方形陶瓷天线块
            Model {
                objectName: "part:gps"
                pickable: partGps.visible
                source: "#Cube"
                scale: Qt.vector3d(0.14, 0.04, 0.14)
                materials: PrincipledMaterial {
                    baseColor: root.partBaseColor("gps", "#DB2777", "#F472B6")
                    emissiveFactor: root.partEmissive("gps", "#F472B6")
                    metalness: 0.2
                    roughness: 0.35
                }
            }
        }

        // 12. 选配：气压计 barometer（飞控右侧避风位）
        Node {
            id: partBarometer
            visible: root.partVisible("barometer", true)
            property real k: root.partExplode(12)
            position: Qt.vector3d(15.5 + 26.0 * k, 4.2 + 14.0 * k, 2.0 + 4.0 * k)

            Model {
                objectName: "part:barometer"
                pickable: partBarometer.visible
                source: "#Cube"
                scale: Qt.vector3d(0.085, 0.042, 0.085)
                materials: PrincipledMaterial {
                    baseColor: root.partBaseColor("barometer", "#E11D48", "#FB7185")
                    emissiveFactor: root.partEmissive("barometer", "#FB7185")
                    metalness: 0.45
                    roughness: 0.35
                }
            }
        }

        // 13. 选配：磁力计 magnetometer（机身左侧远离大电流区）
        Node {
            id: partMagnetometer
            visible: root.partVisible("magnetometer", true)
            property real k: root.partExplode(13)
            position: Qt.vector3d(-18.0 - 28.0 * k, 12.0 + 22.0 * k, 12.0 + 16.0 * k)

            Model {
                objectName: "part:magnetometer"
                pickable: partMagnetometer.visible
                source: "#Cylinder"
                scale: Qt.vector3d(0.10, 0.032, 0.10)
                materials: PrincipledMaterial {
                    baseColor: root.partBaseColor("magnetometer", "#D97706", "#FBBF24")
                    emissiveFactor: root.partEmissive("magnetometer", "#FBBF24")
                    metalness: 0.35
                    roughness: 0.35
                }
            }
            // 罗盘指针示意
            Model {
                objectName: "part:magnetometer"
                pickable: partMagnetometer.visible
                source: "#Cone"
                position: Qt.vector3d(0, 2.2, -1.8)
                eulerRotation: Qt.vector3d(-90, 0, 0)
                scale: Qt.vector3d(0.025, 0.045, 0.015)
                materials: PrincipledMaterial { baseColor: "#FEF08A"; emissiveFactor: Qt.vector3d(0.35, 0.3, 0.05) }
            }
        }

        // 14. 选配：光流传感器 optical_flow（机腹正中朝下）
        Node {
            id: partOpticalFlow
            visible: root.partVisible("optical_flow", true)
            property real k: root.partExplode(14)
            position: Qt.vector3d(0, -9.5 - 32.0 * k, 4.0 + 8.0 * k)

            Model {
                objectName: "part:optical_flow"
                pickable: partOpticalFlow.visible
                source: "#Cube"
                scale: Qt.vector3d(0.11, 0.032, 0.11)
                materials: PrincipledMaterial {
                    baseColor: root.partBaseColor("optical_flow", "#0D9488", "#2DD4BF")
                    emissiveFactor: root.partEmissive("optical_flow", "#2DD4BF")
                    metalness: 0.3
                    roughness: 0.38
                }
            }
            Model {
                objectName: "part:optical_flow"
                pickable: partOpticalFlow.visible
                source: "#Cylinder"
                position: Qt.vector3d(0, -2.5, 0)
                scale: Qt.vector3d(0.052, 0.035, 0.052)
                materials: PrincipledMaterial {
                    baseColor: root.partBaseColor("optical_flow", "#99F6E4", "#2DD4BF")
                    emissiveFactor: root.partEmissive("optical_flow", "#2DD4BF")
                    metalness: 0.7
                    roughness: 0.2
                }
            }
        }
    }

    // --- 鼠标交互层：左键旋转/点击拾取，右键或 Shift+左键平移，滚轮缩放 ---
    MouseArea {
        id: mouseOverlay
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        hoverEnabled: true

        property real pressX: 0
        property real pressY: 0
        property real lastX: 0
        property real lastY: 0
        property bool dragged: false
        property int activeButton: 0

        onPressed: function(mouse) {
            pressX = mouse.x
            pressY = mouse.y
            lastX = mouse.x
            lastY = mouse.y
            dragged = false
            activeButton = mouse.button
            root.smoothCamera = false
        }

        onPositionChanged: function(mouse) {
            if (pressedButtons === 0) {
                var hoverPid = root.pickAt(mouse.x, mouse.y)
                if (hoverPid !== root.hoveredPartId) {
                    root.hoveredPartId = hoverPid
                    root.partHovered(hoverPid)
                }
                return
            }

            var dx = mouse.x - lastX
            var dy = mouse.y - lastY
            lastX = mouse.x
            lastY = mouse.y

            if (!dragged && (Math.abs(mouse.x - pressX) > 4 || Math.abs(mouse.y - pressY) > 4)) {
                dragged = true
            }
            if (!dragged) return

            var isPan = (activeButton === Qt.RightButton)
                        || (activeButton === Qt.MiddleButton)
                        || ((activeButton === Qt.LeftButton) && (mouse.modifiers & Qt.ShiftModifier))

            if (isPan) {
                var panScale = root.cameraDistance * 0.0022
                var yawRad = root.cameraYaw * Math.PI / 180.0
                var rightX = Math.cos(yawRad)
                var rightZ = -Math.sin(yawRad)
                root.targetX -= dx * rightX * panScale
                root.targetZ -= dx * rightZ * panScale
                root.targetY += dy * panScale
            } else if (activeButton === Qt.LeftButton) {
                root.cameraYaw -= dx * 0.45
                var nextPitch = root.cameraPitch - dy * 0.45
                root.cameraPitch = Math.max(-82.0, Math.min(82.0, nextPitch))
            }
        }

        onReleased: function(mouse) {
            if (!dragged && activeButton === Qt.LeftButton) {
                var hitPid = root.pickAt(mouse.x, mouse.y)
                if (hitPid !== "") {
                    root.partClicked(hitPid)
                } else {
                    root.backgroundClicked()
                }
            }
            activeButton = 0
        }

        onWheel: function(wheel) {
            root.smoothCamera = false
            var factor = wheel.angleDelta.y > 0 ? 0.88 : 1.13
            var nextDist = root.cameraDistance * factor
            root.cameraDistance = Math.max(45.0, Math.min(340.0, nextDist))
        }
    }
}
