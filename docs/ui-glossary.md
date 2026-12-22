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

## 2. Desktop Control Lab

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
