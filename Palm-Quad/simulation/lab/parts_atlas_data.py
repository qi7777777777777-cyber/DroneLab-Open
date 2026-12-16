"""
Palm Quad Lab V0.9「部件图鉴」离线认知科普数据模块（无 GUI 依赖）。

设计边界：
1. 纯离线认知教学，仅解释掌心四轴常见部件的相对位置、功能作用与关键参数概念
   （参数名称、常见物理单位、通俗意义）。
2. 不编造具体器件参数数值，不做购买选型推荐、引脚接线指导或上电/装桨实操指引。
3. 明确区分「核心部件（8 类）」与「可选扩展（6 类，选配 / 示意）」。
4. 仅对项目已知计划器件（ESP32-S3 主控、MPU6050 惯性测量单元）标注
   「项目计划使用（非实测）」，不虚构任何实测结果。
"""

from __future__ import annotations

from dataclasses import dataclass


ATLAS_DISCLAIMER: str = (
    "点击部件或编号查看参数。图中位置仅为示意，ESP32-S3 和 MPU6050 为计划器件，尚未实测。"
)


@dataclass(frozen=True)
class PartParameterSpec:
    """单个关键参数的概念说明（仅含名称、单位与通俗意义，不含具体数值）。"""

    name: str
    unit: str
    meaning: str


@dataclass(frozen=True)
class QuadPartInfo:
    """掌心四轴部件图鉴条目。"""

    part_id: str
    number: int
    name_zh: str
    short_label: str
    name_en: str
    category: str          # "core" | "optional"
    category_label: str    # "核心部件" | "选配 / 示意"
    layer_label: str       # 所在层次示意
    accent_hex: str        # 主题高亮色
    callout_side: str      # "left" | "right"
    callout_order: int     # 同侧由上到下顺序（0..6）
    project_note: str      # 项目关联说明（计划/通用示意，绝不写已实测）
    position_text: str     # 位置说明
    function_text: str     # 作用说明
    analogy_text: str      # 一句话通俗类比
    parameters: tuple[PartParameterSpec, ...]


def build_parts_catalog() -> tuple[QuadPartInfo, ...]:
    """构建完整的 14 类掌心四轴部件认知图鉴（8 核心 + 6 选配）。"""
    return (
        # ---------------- 核心部件（1 ~ 8） ----------------
        QuadPartInfo(
            part_id="frame",
            number=1,
            name_zh="机架",
            short_label="机架",
            name_en="Frame",
            category="core",
            category_label="核心部件",
            layer_label="主体骨架层",
            accent_hex="#38BDF8",
            callout_side="left",
            callout_order=1,
            project_note="通用结构示意（本项目最终机架仍规划自主设计，非当前定型图纸）。",
            position_text=(
                "构成整架掌心四轴的外形骨架，呈对称 X 型（或 H 型）展开；"
                "四个机臂末端固定电机，中心平台用于叠放飞控、电调与电池等核心电子部件。"
            ),
            function_text=(
                "承担全部机械支撑与受力传递，保证四个电机保持对称间距和相对刚性，"
                "同时在轻度磕碰时保护中心电子板，并尽量减少振动向传感器的传递。"
            ),
            analogy_text="相当于无人机的“骨骼”，既要轻，又要足够结实不变形。",
            parameters=(
                PartParameterSpec("对角轴距", "mm（毫米）", "对角两颗电机轴心之间的距离，决定整机尺寸等级和能装下多大的桨。"),
                PartParameterSpec("机架自重", "g（克）", "空机架本身的重量，越轻通常留给电池和电子件的载重余量越大。"),
                PartParameterSpec("机臂厚度 / 刚度", "mm / 定性刚度", "影响机臂抗弯折和抗振动能力，刚度不足容易引起机身共振。"),
                PartParameterSpec("安装孔距", "mm × mm", "中心电子栈与电机座的标准安装孔间距，用于示意部件间的机械匹配。"),
            ),
        ),
        QuadPartInfo(
            part_id="propeller",
            number=2,
            name_zh="螺旋桨（桨）",
            short_label="螺旋桨",
            name_en="Propeller",
            category="core",
            category_label="核心部件",
            layer_label="外圈动力层",
            accent_hex="#22D3EE",
            callout_side="left",
            callout_order=0,
            project_note="二维图里的弧线表示旋转方向。三维视图展示桨叶外形，未模拟转动。",
            position_text=(
                "安装在四个机臂末端的电机转轴顶端，位于整机最外侧的旋转平面内；"
                "四轴通常成对配备正桨（顺时针）与反桨（逆时针），对角同向、相邻反向。"
            ),
            function_text=(
                "随电机高速旋转并将空气向下推，从而产生向上的升力（推力）；"
                "四只桨推力的细微差值共同实现悬停、爬升、翻滚（Roll）、俯仰（Pitch）与偏航（Yaw）。"
            ),
            analogy_text="像四把朝下吹风的小风扇叶片，把电机旋转变成向上的托举力。",
            parameters=(
                PartParameterSpec("桨径", "inch（英寸）或 mm", "旋转时叶尖扫出的圆直径，桨径越大一般扫风面积越大。"),
                PartParameterSpec("螺距", "inch（英寸）", "理想情况下桨叶转一圈向前推进的理论距离，反映“切风角度”大小。"),
                PartParameterSpec("桨叶数", "叶（如 2 叶 / 3 叶）", "单只桨的叶片数量，影响推力响应平顺度、阻力与功耗取舍。"),
                PartParameterSpec("旋转方向", "CW / CCW", "顺时针或逆时针方向标记，必须与对应机臂转向匹配才能向下吹风。"),
            ),
        ),
        QuadPartInfo(
            part_id="motor",
            number=3,
            name_zh="电机",
            short_label="电机",
            name_en="Motor",
            category="core",
            category_label="核心部件",
            layer_label="外圈动力层",
            accent_hex="#60A5FA",
            callout_side="left",
            callout_order=5,
            project_note="通用执行器概念示意（无刷或空心杯等不同路线在此统称动力电机）。",
            position_text=(
                "固定在四条机臂的最外端电机座上，轴心垂直向上，上方直接带动螺旋桨旋转，"
                "引线沿机臂向中心延伸至电调。"
            ),
            function_text=(
                "把电调送来的电能转化为机械旋转动力，按飞控指令快速改变转速，"
                "是整个闭环控制系统里最终对外输出力矩与推力的执行机构。"
            ),
            analogy_text="像无人机的“四块肌肉”，听从电调指挥瞬间加速或减速。",
            parameters=(
                PartParameterSpec("KV 值", "RPM/V（转每分每伏）", "空载时每施加 1 伏电压大约对应的转速，用来理解电机偏高转速还是偏大扭矩。"),
                PartParameterSpec("定子尺寸标识", "直径×高度（mm）", "常见四位数字代码表示电机内部定子的直径与高度，反映体积与出力级别。"),
                PartParameterSpec("最大持续电流 / 功率", "A（安）/ W（瓦）", "电机在可接受发热范围内能长期承受的电流与功率上限概念。"),
                PartParameterSpec("单颗重量", "g（克）", "四颗电机位于机臂最远端，重量会明显影响整机转动惯量与灵敏度。"),
            ),
        ),
        QuadPartInfo(
            part_id="esc",
            number=4,
            name_zh="电调（电子调速器）",
            short_label="电调",
            name_en="ESC",
            category="core",
            category_label="核心部件",
            layer_label="中心电子栈 · 下层",
            accent_hex="#34D399",
            callout_side="left",
            callout_order=2,
            project_note="通用驱动层概念示意（图中以中心堆叠式四合一电调轮廓做位置示意）。",
            position_text=(
                "通常位于机架中心电子栈的下层（紧邻电池供电端与机臂引线入口），"
                "或以分体小板形式分布在四条机臂上，夹在飞控与电机之间。"
            ),
            function_text=(
                "接收飞控发出的小电流控制信号，将电池的大电流按比例调制后输出给电机，"
                "实现精准、快速的转速调节，同时把高功率回路与脆弱的主控逻辑隔离开。"
            ),
            analogy_text="像电机前的“大功率油门阀门”，把飞控的轻声指令放大成强力电流。",
            parameters=(
                PartParameterSpec("持续工作电流", "A（安培）", "单路电调能够稳定长期输出的电流能力指标。"),
                PartParameterSpec("瞬时峰值电流", "A（安培）", "短时间急加速或抗风时允许承受的瞬间大电流指标。"),
                PartParameterSpec("支持电池节数", "S（串联节数）", "表示电调允许接入的电池电压等级范围。"),
                PartParameterSpec("控制信号协议 / 刷新率", "协议名 / Hz（赫兹）", "飞控向电调发送油门指令的通信格式与每秒更新次数，影响响应快慢。"),
            ),
        ),
        QuadPartInfo(
            part_id="fc",
            number=5,
            name_zh="飞控（飞行控制器）",
            short_label="飞控",
            name_en="Flight Controller",
            category="core",
            category_label="核心部件",
            layer_label="中心电子栈 · 中层",
            accent_hex="#0EA5E9",
            callout_side="left",
            callout_order=3,
            project_note="项目计划用 ESP32-S3 作为主控，尚未实测。",
            position_text=(
                "安装在机架几何中心的中层电子板位置，通常位于电调上方，尽量靠近整机重心，"
                "板面箭头与机身前进方向保持一致。"
            ),
            function_text=(
                "整机的“运算大脑”：读取 IMU 与其他传感器数据、解算当前姿态、结合接收机目标指令运行 PID 等控制律，"
                "再把四路转速命令实时发给电调。"
            ),
            analogy_text="像飞行员的大脑，每秒数百次判断“歪了多少”并立刻算出怎么救平。",
            parameters=(
                PartParameterSpec("主控主频", "MHz（兆赫）", "处理器每秒钟的时钟节拍数，关系到姿态解算与控制算法的计算余量。"),
                PartParameterSpec("控制循环频率", "Hz（赫兹）", "每秒执行一次“读数→计算→输出”闭环的次数，频率越高响应越细腻。"),
                PartParameterSpec("通信接口类型与数量", "UART / I2C / SPI / PWM", "用于连接 IMU、接收机、电调及可选传感器的数字或脉冲通道概念。"),
                PartParameterSpec("工作电压", "V（伏特）", "主控芯片与逻辑电路正常工作所需的稳压供电电压概念。"),
            ),
        ),
        QuadPartInfo(
            part_id="imu",
            number=6,
            name_zh="IMU（惯性测量单元）",
            short_label="IMU",
            name_en="IMU (Accel + Gyro)",
            category="core",
            category_label="核心部件",
            layer_label="中心电子栈 · 顶层芯片",
            accent_hex="#F59E0B",
            callout_side="left",
            callout_order=4,
            project_note="项目关联：本项目第一阶段计划使用 MPU6050（目前尚未开展上电实测，Lab 中均为离线模拟教学）。",
            position_text=(
                "紧密集成在飞控板中心（或以独立小模块平整固定在机身中心），"
                "尽量贴近重心并保持三轴方向与机身坐标系严格对齐。"
            ),
            function_text=(
                "内部通常集成三轴陀螺仪（测角速度）与三轴加速度计（测比力/重力方向），"
                "为飞控提供实时姿态感知源；在本软件 V0.5/V0.8 中可直观体验其噪声、零偏与融合原理。"
            ),
            analogy_text="像人内耳里的“平衡器官”，闭着眼睛也能感知自己有没有歪、转得有多快。",
            parameters=(
                PartParameterSpec("陀螺仪量程", "°/s（度每秒）", "能测量的最大旋转角速度范围，量程与分辨率之间通常存在权衡。"),
                PartParameterSpec("加速度计量程", "g（重力加速度倍数）", "能测量的最大比力范围，过大冲击或机动可能触及量程上限。"),
                PartParameterSpec("输出数据率（ODR）", "Hz（赫兹）", "传感器每秒向外提供多少组新的三轴采样数据。"),
                PartParameterSpec("零偏与噪声密度", "°/s、mg、°/s/√Hz", "衡量静止时读数漂移和随机抖动大小的指标，直接影响姿态估计精度。"),
            ),
        ),
        QuadPartInfo(
            part_id="battery",
            number=7,
            name_zh="电池",
            short_label="电池",
            name_en="Battery",
            category="core",
            category_label="核心部件",
            layer_label="机身中央 · 能源层",
            accent_hex="#10B981",
            callout_side="left",
            callout_order=6,
            project_note="三维模型的电池在机身上方。二维图用虚线画出了另一种常见位置，即机腹下方。",
            position_text=(
                "通常以绑带固定在中心机架的正下方（机腹位置）或顶板中央，"
                "尽量让电池质心与四轴几何中心重合，避免前后左右偏重。"
            ),
            function_text=(
                "为电机、电调、飞控及所有机载电子模块提供全部电能；"
                "由于四轴需要持续克服重力，电池既要能量充足又要能瞬间放出大电流。"
            ),
            analogy_text="像水箱和水龙头。能量好比能装多少水，功率好比每秒能放出多少水。",
            parameters=(
                PartParameterSpec("标称电压与串联节数", "V（伏）/ S（节）", "单节电芯串联数量决定总电压等级，需与整机动力与供电系统匹配。"),
                PartParameterSpec("容量与能量", "mAh / Wh", "mAh 表示电荷量。电压不同时，比较储存的能量要看 Wh（瓦时）。"),
                PartParameterSpec("持续放电功率", "W（瓦）", "在规定条件下能持续输出多大功率。短时峰值不能当持续值。"),
                PartParameterSpec("放电倍率", "C（倍率）", "放电电流相对容量有多大。1 C 表示按这一电流，理论上一小时放完。"),
                PartParameterSpec("重量", "g（克）", "往往是整机最重的单个部件，太重会增加悬停功耗，需与容量平衡。"),
            ),
        ),
        QuadPartInfo(
            part_id="receiver",
            number=8,
            name_zh="接收机",
            short_label="接收机",
            name_en="Receiver (RX)",
            category="core",
            category_label="核心部件",
            layer_label="机身尾部 / 侧翼通信区",
            accent_hex="#38BDF8",
            callout_side="right",
            callout_order=6,
            project_note="通用遥控链路概念示意（不同项目也可采用无线遥控、蓝牙/Wi-Fi 或地面站指令）。",
            position_text=(
                "通常安装在中心机身后部或侧边，天线伸向机尾外侧并尽量远离碳纤板与大电流走线，"
                "避免信号被遮挡或干扰。"
            ),
            function_text=(
                "接收地面遥控器发出的无线控制信号（油门、滚转、俯仰、偏航及模式开关），"
                "解码后以数字总线交给飞控执行，并在失联时触发失控保护信号。"
            ),
            analogy_text="像无人机的“耳朵”，随时听清地面操作员发来的方向和油门指令。",
            parameters=(
                PartParameterSpec("工作频段", "MHz / GHz", "无线电通信使用的频率区间，影响抗干扰能力、天线长度与传输距离。"),
                PartParameterSpec("链路刷新率", "Hz（赫兹）", "遥控指令每秒更新到飞控的次数，刷新越快操作跟手延迟越低。"),
                PartParameterSpec("通道数", "CH（通道）", "可同时独立传输的控制量路数（如 4 个基本摇杆通道加若干功能开关）。"),
                PartParameterSpec("端到端延迟", "ms（毫秒）", "从拨动摇杆到飞控收到对应指令所需的时间间隔。"),
            ),
        ),

        # ---------------- 可选扩展部件（9 ~ 14，明确标「选配 / 示意」） ----------------
        QuadPartInfo(
            part_id="camera",
            number=9,
            name_zh="摄像头",
            short_label="摄像头",
            name_en="Camera (Optional)",
            category="optional",
            category_label="选配 / 示意",
            layer_label="可选扩展 · 机头前方",
            accent_hex="#A78BFA",
            callout_side="right",
            callout_order=0,
            project_note="选配 / 示意模块：基础姿态稳定与室内入门飞行并不强制需要摄像头。",
            position_text=(
                "位于机架最前方的机头支架处，镜头朝前并略带仰角（示意），"
                "确保画面视野不被前臂和螺旋桨严重遮挡。"
            ),
            function_text=(
                "采集第一人称飞行画面（FPV）或用于视觉识别、记录与巡检任务；"
                "可配合图传实时回传，或送给机载视觉处理器做目标跟踪。"
            ),
            analogy_text="相当于无人机的“眼睛”，让地面操作员或视觉算法看见前方景象。",
            parameters=(
                PartParameterSpec("分辨率与帧率", "像素 / fps（帧每秒）", "决定画面清晰度与流畅度，高速飞行通常更看重高帧率与低延迟。"),
                PartParameterSpec("视场角（FOV）", "°（度）", "镜头能看到的角度范围，广角视野开阔但边缘畸变也会更明显。"),
                PartParameterSpec("曝光与图传延迟", "ms（毫秒）", "从光线进入镜头到画面显示出来的时间差，影响实时操控体验。"),
                PartParameterSpec("模组重量", "g（克）", "掌心级小机载重有限，额外光学模组会直接影响续航与重心。"),
            ),
        ),
        QuadPartInfo(
            part_id="rangefinder",
            number=10,
            name_zh="测距传感器",
            short_label="测距",
            name_en="Rangefinder (Optional)",
            category="optional",
            category_label="选配 / 示意",
            layer_label="可选扩展 · 机腹或前向",
            accent_hex="#C084FC",
            callout_side="right",
            callout_order=1,
            project_note="选配 / 示意模块：常见有激光 ToF 或超声波测距，图中仅作前向/下向感知位示意。",
            position_text=(
                "根据用途可朝下装在机腹（用于低空定高与辅助降落），"
                "或朝前/四周安装（用于近距离避障），发射窗需保持无遮挡。"
            ),
            function_text=(
                "通过测量光脉冲（ToF）或声波往返时间，直接获取机身到地面或前方障碍物的精确距离，"
                "弥补室内气压计分辨率不足的问题。"
            ),
            analogy_text="像一把朝地面或前方发射的“隐形卷尺”，随时量出离地还有多远。",
            parameters=(
                PartParameterSpec("有效量程", "cm / m（厘米 / 米）", "传感器能可靠测出距离的最近与最远边界范围。"),
                PartParameterSpec("测距精度 / 分辨率", "mm / cm", "读数与真实距离的接近程度以及最小可分辨变化量。"),
                PartParameterSpec("更新频率", "Hz（赫兹）", "每秒输出距离读数的次数，决定低空定高或避障的反应速度。"),
                PartParameterSpec("视场角（波束角）", "°（度）", "发射光束或声束张开的角度，太宽容易被机臂或杂物误触发。"),
            ),
        ),
        QuadPartInfo(
            part_id="gps",
            number=11,
            name_zh="GPS 模块",
            short_label="GPS",
            name_en="GNSS / GPS (Optional)",
            category="optional",
            category_label="选配 / 示意",
            layer_label="可选扩展 · 顶部空旷区",
            accent_hex="#F472B6",
            callout_side="right",
            callout_order=2,
            project_note="选配 / 示意模块：仅适用于室外开阔天空环境，室内桌面阶段无法使用。",
            position_text=(
                "通常安装在机身上方空旷处（或抬高的小支架上），陶瓷天线面严格朝向天空，"
                "并尽量远离高频图传和电源线干扰。"
            ),
            function_text=(
                "接收导航卫星信号，解算无人机的经纬度、地速与粗略海拔，"
                "用于室外定点悬停、航线飞行与自动返航等高级导航功能。"
            ),
            analogy_text="像手机里的“卫星地图定位”，告诉无人机自己正处在地球上的哪个点。",
            parameters=(
                PartParameterSpec("水平定位精度", "m（米）", "无遮挡环境下定位点相对真实位置的典型偏差范围概念。"),
                PartParameterSpec("位置更新频率", "Hz（赫兹）", "每秒刷新经纬度与速度的次数，刷新越高位置闭环越顺滑。"),
                PartParameterSpec("支持卫星系统", "GPS / 北斗 / GLONASS 等", "同时接收多星座卫星有助于加快搜星速度并提升稳定度。"),
                PartParameterSpec("冷启动 / 热启动搜星时间", "s（秒）", "上电后锁定足够数量卫星并开始稳定定位所需的等待时间。"),
            ),
        ),
        QuadPartInfo(
            part_id="barometer",
            number=12,
            name_zh="气压计",
            short_label="气压计",
            name_en="Barometer (Optional)",
            category="optional",
            category_label="选配 / 示意",
            layer_label="可选扩展 · 飞控侧避风处",
            accent_hex="#FB7185",
            callout_side="right",
            callout_order=3,
            project_note="选配 / 示意模块：部分飞控板会集成气压计，也可外挂，此处按可选感知模块单独说明。",
            position_text=(
                "通常贴装在飞控板一侧并覆盖轻质透气海绵，避开螺旋桨直接吹风和阳光直射，"
                "防止气流扰动造成气压假波动。"
            ),
            function_text=(
                "测量周围大气压强，利用“海拔越高、气压越低”的物理规律估算相对飞行高度，"
                "常与加速度计或测距数据融合实现辅助定高。"
            ),
            analogy_text="像一只“微型海拔表”，通过感受空气稀薄程度判断飞高了还是飞低了。",
            parameters=(
                PartParameterSpec("气压分辨率 / 相对高度噪声", "Pa（帕）/ cm（厘米）", "能察觉到的最小气压变化及折算成的高度抖动量级。"),
                PartParameterSpec("测压范围", "hPa（百帕）", "能够正常工作的环境大气压区间，对应可用海拔范围。"),
                PartParameterSpec("采样率", "Hz（赫兹）", "每秒读取气压值的次数，需与滤波配合抑制风噪。"),
                PartParameterSpec("温漂特性", "Pa/°C", "芯片温度变化引起的气压基准缓慢漂移，会影响长时间定高基准。"),
            ),
        ),
        QuadPartInfo(
            part_id="magnetometer",
            number=13,
            name_zh="磁力计（电子罗盘）",
            short_label="磁力计",
            name_en="Magnetometer (Optional)",
            category="optional",
            category_label="选配 / 示意",
            layer_label="可选扩展 · 远离大电流区",
            accent_hex="#FBBF24",
            callout_side="right",
            callout_order=4,
            project_note="选配 / 示意模块：无磁力计时仅凭 IMU 无法长期锁定绝对机头朝向（如本软件 V0.4/V0.8 标注 Yaw=0 参考）。",
            position_text=(
                "常与 GPS 同装在远离电池主线和电调的独立小板上，尽量避开电机磁铁与大电流磁场，"
                "以减少环境磁干扰。"
            ),
            function_text=(
                "测量三轴地磁场方向，为飞控提供绝对航向（机头朝向东南西北的 Yaw 基准），"
                "用来消除陀螺仪偏航角随时间累积的漂移。"
            ),
            analogy_text="相当于装在飞机上的“电子指南针”，让飞机知道机头正对着北还是南。",
            parameters=(
                PartParameterSpec("磁场量程", "μT（微特斯拉）或 Gauss（高斯）", "能测量的磁场强度范围，需覆盖地磁场并兼顾周边干扰余量。"),
                PartParameterSpec("灵敏度 / 分辨率", "μT/LSB 或 mGauss", "每单位数字量对应的最小磁场变化，决定航向角细腻程度。"),
                PartParameterSpec("输出频率", "Hz（赫兹）", "每秒输出三轴磁场矢量的次数。"),
                PartParameterSpec("抗磁干扰与校准需求", "硬磁 / 软磁偏差", "机身金属与大电流会扭曲磁场，使用前通常需要空间旋转校准。"),
            ),
        ),
        QuadPartInfo(
            part_id="optical_flow",
            number=14,
            name_zh="光流传感器",
            short_label="光流",
            name_en="Optical Flow (Optional)",
            category="optional",
            category_label="选配 / 示意",
            layer_label="可选扩展 · 机腹向下透视位",
            accent_hex="#2DD4BF",
            callout_side="right",
            callout_order=5,
            project_note="选配模块，用来观察地面纹理的移动。旋转三维模型，从机腹一侧查看。",
            position_text=(
                "镜头垂直朝下安装在机腹平坦处，常与向下的测距传感器成对放置，"
                "保持地面纹理清晰进入视野且不被起落架遮挡。"
            ),
            function_text=(
                "连续拍摄地面微小纹理的移动方向与像素位移，结合当前离地高度换算出机身水平漂移速度，"
                "帮助无人机在室内无卫星信号时稳住原地悬停。"
            ),
            analogy_text="像鼠标底部的“光学感应头”，盯着地面花纹就能察觉自己往哪边滑了。",
            parameters=(
                PartParameterSpec("帧率 / 输出频率", "Hz（赫兹）", "每秒计算地面纹理位移的次数，影响水平定点的响应速度。"),
                PartParameterSpec("工作光照要求", "lux（勒克斯）", "地面需要达到的最低亮度条件，太暗或纯白无纹理地面容易失效。"),
                PartParameterSpec("有效工作高度范围", "m（米）", "镜头焦距与纹理匹配能够稳定输出光流速度的高度区间。"),
                PartParameterSpec("角速度补偿需求", "°/s 耦合", "机身倾斜旋转也会让画面移动，通常需结合陀螺仪数据扣除姿态转动。"),
            ),
        ),
    )


def get_part_by_id(part_id: str) -> QuadPartInfo | None:
    """按 part_id 查询部件定义。"""
    for item in build_parts_catalog():
        if item.part_id == part_id:
            return item
    return None
