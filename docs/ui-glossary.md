# UI Glossary (Chinese–English)

This glossary maps the Chinese labels in DroneLab's graphical interfaces to English so non-Chinese readers can find buttons, panels, presets, and readouts while using the labs. Every entry in the first column is copied verbatim as a substring from the interface source code (with leading icons or keyboard-shortcut symbols omitted). Terms are grouped by lab.

## 1. 3D Flight Lab

Source: [`Palm-Quad/simulation/flight/index.html`](../Palm-Quad/simulation/flight/index.html) and [`Palm-Quad/simulation/flight/app.js`](../Palm-Quad/simulation/flight/app.js).

| 中文（界面原文） | English | Where / notes |
|---|---|---|
| 三维飞行实验室 | 3D Flight Lab | Top bar title |
| 纯仿真 | Simulation only | Top bar badge; indicates offline simulation |
| 低速练习 | Low-speed practice | Top bar toggle button; reduced keyboard sensitivity (default) |
| 标准速度 | Standard speed | Top bar toggle button (after toggling from `低速练习`); full keyboard sensitivity |
| 操作指南 | Controls guide | Top bar button; opens the first-flight help dialog |
| 重置 | Reset | Top bar button and footer shortcut (`R`); resets the drone and clears the current track |
| 暂停 | Pause | Top bar button and footer shortcut (`Space`); pauses simulation or replay |
| 继续 | Resume | Top bar button (shown while paused); resumes simulation or replay |
| 跟随 | Chase | Camera view button (`1`); third-person view behind the drone |
| 机载模拟 | Simulated FPV | Camera view button (`2`); onboard view with artificial horizon |
| 俯视 | Top-down | Camera view button (`3`); overhead view of the flight path |
| 模拟画面 | Simulated view | Bottom-right scene caption (`模拟画面 · 无视频输入`); no camera feed |
| 载入场景… | Loading scene… | Status badge while the 3D scene initializes |
| 已着地 | Landed | Status badge when resting on the ground |
| 飞行中 | In flight | Status badge while airborne |
| 碰到障碍 | Obstacle hit | Status badge (highlighted) on obstacle contact |
| 失稳 | Unstable | Status badge when the drone tumbles after a collision |
| 航迹回放 | Track replay | Status badge while scrubbing or playing back a track |
| 已暂停 | Paused | Center overlay notice (`已暂停 · 空格继续`) when paused |
| 局部航迹 | Local path | Top-right panel title; 2D top-down trajectory map |
| 距起点 | Distance from origin | Top-right panel readout (m) |
| 局部坐标 | Local coordinates | Top-right panel footer (`局部坐标 · 无 GPS`) |
| 飞行数据 | Flight telemetry | Middle-right panel title |
| 模拟实时 | Simulated live | Telemetry source label during live simulation |
| 回放数据 | Replay data | Telemetry source label when replaying the current session |
| 文件回放 | File replay | Telemetry source label when replaying an imported CSV file |
| 相对高度 | Relative altitude | Telemetry readout (m) above the arena floor |
| 水平速度 | Horizontal speed | Telemetry readout (m/s) |
| 升降速度 | Climb rate | Telemetry readout (m/s) |
| 航向 | Heading | Telemetry readout (°), `000`–`359` |
| 横滚 | Roll | Telemetry attitude readout (°) |
| 俯仰 | Pitch | Telemetry attitude readout (°) |
| 高度变化 | Altitude history | Bottom-right panel title; recent altitude plot |
| 最近 15 秒 | Last 15 s | Altitude plot time-window label |
| 回放 | Replay | Timeline button; plays back the recorded track continuously |
| 暂停回放 | Pause replay | Timeline button (shown while replay is playing) |
| 返回操控 | Return to live | Timeline button; exits replay and resumes live control |
| 打开记录 | Open recording | Timeline button; loads an exported simulation CSV file |
| 导出 CSV | Export CSV | Timeline button; downloads the current track as CSV |
| 平移 | Move (horizontal) | Footer shortcut bar (`W A S D 平移`); horizontal movement |
| 转向 | Yaw | Footer shortcut bar (`← → 转向`); rotates heading |
| 第一次试飞 | First flight | Title of the controls guide dialog |
| 关闭 | Close | Button in the controls guide dialog |

## 2. Farm Cost Estimator

Source: [`AgriDrone/lab/index.html`](../AgriDrone/lab/index.html).

| 中文（界面原文） | English | Where / notes |
|---|---|---|
| 整机经济性与悬停仿真实验室 | Whole-aircraft Economics & Hover Simulation Lab | Page title and top bar heading |
| 默认基准 | Default baseline | Top bar preset button; default 1,950 CNY baseline allocation |
| 770元大电池反例 | 770 CNY large-battery counterexample | Top bar preset button; over-budget 488.4 Wh battery hitting the power ceiling |
| 半自制首批反贵 | Partial DIY: first unit costs more | Top bar preset button; 60% DIY triggers fixed first-unit tooling cost |
| 电机毛坯压力 | Custom-motor cost pressure | Top bar preset button; raises propulsion cost with unchanged power limit |
| 轻量化教学假设 | Lightweight teaching assumption | Top bar preset button; lighter frame and higher pack energy density |
| 空载不达标反例 | Empty-load failure counterexample | Top bar preset button; heavy frame and small pack that miss target hover time at 0 kg payload |
| 复位默认 | Reset to defaults | Top-right button; restores the default baseline preset |
| 首台预算余额 | First-unit budget balance | Top KPI card 1; remaining budget or deficit against the budget cap |
| 目标续航下理论载荷 | Theoretical payload at target endurance | Top KPI card 2 and comparison table; estimated maximum payload at target hover time |
| 指定载荷下悬停时间 | Hover time at test payload | Top KPI card 3 (updates with the chosen test payload) |
| 当前主瓶颈 | Current primary bottleneck | Top KPI card 4; active limiting factor (budget, power, energy, or battery mismatch) |
| 预算与费用分配 | Budget & cost allocation | Left column card 1 heading |
| 整机预算上限 | Total budget cap | Card 1 input (CNY) |
| 动力成本（四套含桨） | Propulsion cost (4 motors + props) | Card 1 input (CNY) |
| 电池价格（整包预算） | Battery price (pack budget) | Card 1 input (CNY) |
| 机架材料/加工成本 | Frame material / machining cost | Card 1 input (CNY) |
| 其余费用合计 | Other costs total | Card 1 input (CNY); flight controller, radio, charger, and reserve |
| 可自制部分自制比例 | DIY share of eligible parts | Card 1 input (%); applies to frame and eligible flight-controller cost |
| 电池与机架参数 | Battery & frame parameters | Left column card 2 heading |
| 电池整包能量 | Battery pack energy | Card 2 input (Wh) |
| 整包能量密度 | Pack energy density | Card 2 input (Wh/kg) |
| 机架重量 | Frame mass | Card 2 input (kg) |
| 续航目标与载荷试算 | Endurance target & payload test | Left column card 3 heading |
| 目标悬停续航 | Target hover endurance | Card 3 input (min) |
| 试算有效载荷 | Test payload | Card 3 input (kg); used to compute hover power and hover time |
| 可改教学假设 | Editable teaching assumptions | Left column collapsible card 4 heading |
| 展开调节 | Expand parameters | Toggle on card 4; switches to `收起参数` (Collapse parameters) when open |
| 最大持续电功率上限 | Max continuous electrical power | Card 4 input (W); total continuous power ceiling |
| 悬停推进功耗系数 k | Hover propulsion power factor k | Card 4 input (W/kg^1.5) |
| 整机固定辅助功耗 | Fixed auxiliary power | Card 4 input (W); constant electronics draw |
| 电池可用比例（DoD） | Usable battery ratio (DoD) | Card 4 input (%) |
| 电池价格与容量关系 | Battery price vs. capacity | Right column card 1 heading |
| 按电池预算同步 Wh | Sync Wh to battery budget | Button in battery card; sets pack Wh to what the battery budget buys |
| 按整机余额上限试算电池 | Size battery to remaining budget | Button in battery card; allocates remaining total budget to the battery |
| 交互式物理权衡曲线 | Interactive physical trade-off curves | Right column card 2 heading |
| 载荷 — 悬停时间曲线 | Payload vs. hover time curve | Chart A title |
| 整包 Wh — 目标续航理论载荷曲线 | Pack Wh vs. theoretical payload curve | Chart B title |
| 整机首台费用结构分解 | First-unit cost breakdown | Right column card 3 heading |
| 当前方案 vs 默认基准对比 | Current plan vs. default baseline | Right column card 4 comparison table heading |
| 研究边界与非承诺声明 | Scope & non-commitment notice | Bottom footer heading; notes that figures are paper-model upper bounds only |

## 3. Desktop Control Lab

Source: [`Palm-Quad/simulation/lab/main_window.py`](../Palm-Quad/simulation/lab/main_window.py), [`simulation_engine.py`](../Palm-Quad/simulation/lab/simulation_engine.py), [`closed_loop_lab.py`](../Palm-Quad/simulation/lab/closed_loop_lab.py), [`widgets/control_panel.py`](../Palm-Quad/simulation/lab/widgets/control_panel.py), and [`widgets/closed_loop_page.py`](../Palm-Quad/simulation/lab/widgets/closed_loop_page.py).

| 中文（界面原文） | English | Where / notes |
|---|---|---|
| 单轴控制仿真 | Single-axis control simulation | Top bar workspace button (default main page) |
| 虚拟串口 · 3D 姿态 | Virtual serial · 3D attitude | Top bar workspace button |
| 传感器与滤波 | Sensor & filtering | Top bar workspace button |
| 闭环实验 | Closed-loop lab | Top bar workspace button; compares 6 filter/sensor branches in closed loop |
| 传感器 3D | Sensor 3D | Top bar workspace button |
| 部件图鉴 | Parts atlas | Top bar workspace button |
| 三维飞行 | 3D flight | Top bar button; opens the browser 3D flight lab |
| 控制与扰动 | Control & disturbance | Main page right-panel tab 1 |
| 教学 | Teaching presets | Main page right-panel tab 2 (`教学 (8)`) |
| 环境模型 | Environment & plant | Main page right-panel tab 3 |
| 记录对比 | Recordings & compare | Main page right-panel tab 4 |
| 滤波与控制 | Filtering & control | Closed-loop page right-panel tab 1 |
| 传感器与故障 | Sensor & faults | Closed-loop page right-panel tab 2 |
| 新手课程 | Beginner lessons | Closed-loop page right-panel tab 3 |
| 运行 | Run | Main page bottom bar button (`Space`); starts the simulation |
| 暂停 | Pause | Main page bottom bar button (`Space`) and status badge; pauses the simulation |
| 单步 | Step | Main page bottom bar button (`+dt`); advances by one control period |
| 重置 | Reset | Main page bottom bar button (`R`); resets state, integrator, and plots |
| 导出 CSV | Export CSV | Main page bottom bar and closed-loop page top bar button |
| 控制器结构 | Controller structure | Main page group box; switches between `无控制` (None), `P 控` (P), `PD 控` (PD), and `PID 控` (PID) |
| 目标角度 θ_ref | Target angle θ_ref | Main page `控制与扰动` tab slider/spinbox (°) |
| 比例增益 Kp | Proportional gain Kp | Main page `控制与扰动` tab slider/spinbox (mN·m/rad) |
| 积分增益 Ki | Integral gain Ki | Main page `控制与扰动` tab slider/spinbox (mN·m/(rad·s)) |
| 微分增益 Kd | Derivative gain Kd | Main page `控制与扰动` tab slider/spinbox (mN·m·s/rad) |
| 输出限幅 τ_max | Torque limit τ_max | Main page `控制与扰动` tab slider/spinbox (mN·m) |
| 积分限幅 I_max | Integral limit I_max | Main page `控制与扰动` tab slider/spinbox (mN·m) |
| 开启抗积分饱和 | Enable anti-windup | Main page `控制与扰动` tab checkbox (conditional clamping) |
| 恢复默认控制器参数 | Restore default controller | Main page `控制与扰动` tab button; resets PID gains and options |
| 向左外力脉冲 | Left external impulse | Main page `控制与扰动` tab button (`-τ`); applies a short disturbance torque |
| 向右外力脉冲 | Right external impulse | Main page `控制与扰动` tab button (`+τ`); applies a short disturbance torque |
| 持续外部偏置力矩 | Constant bias torque | Main page `控制与扰动` tab slider/spinbox (mN·m) |
| 重新仿真 | Re-run simulation | Closed-loop page top bar button; reruns all 6 branches |
| 恢复预设 | Restore preset | Closed-loop page top bar button; restores the active preset's parameters |
| 中图：估计角 | Middle plot: estimated angle | Closed-loop page toggle button; switches to `中图：估计误差` (estimated error) |
| 滑动平均窗口 N | Moving-average window N | Closed-loop page `滤波与控制` tab slider |
| 一阶低通截止 fc | First-order LPF cutoff fc | Closed-loop page `滤波与控制` tab slider (Hz) |
| 互补滤波陀螺权重 α | Complementary filter gyro weight α | Closed-loop page `滤波与控制` tab slider |
| 实验场景 | Experiment scenario | Closed-loop page `传感器与故障` tab dropdown (initial recovery, step reference, disturbance rejection) |
| 故障模式 | Fault mode | Closed-loop page `传感器与故障` tab dropdown (`无故障` none, `传感器冻结` freeze, `数据掉线` dropout) |
| 闭环分支 | Closed-loop branch | Closed-loop metrics table column 1 (truth, raw Acc, MA, LPF, gyro integration, CF) |
| 跟踪RMSE | Tracking RMSE | Closed-loop metrics table column 2 (°) |
| 饱和比例 | Saturation ratio | Closed-loop metrics table column 5 (%) |
| 稳定时间 | Settling time | Closed-loop metrics table column 7 (s) and main page live metrics card |
| 教学状态 | Outcome | Closed-loop metrics table column 8 (e.g., `已稳定` settled, `持续振荡` oscillating, `未确认` unconfirmed) |

To report a missing or inaccurate term, please open an issue with the label `translation`.
