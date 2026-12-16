# Palm Quad 单轴 PID 控制仿真平台

> **研究边界声明**：本平台为纯软件理想化单轴旋转刚体仿真，**所有物理参数均属于工程假设**（尚未经实物台架标定），仅用于控制理论验证、控制器结构对比与初学者原理学习。本模块完全独立，未改动 `attitude_bench` 固件及硬件接口规格。

## 1. 目录结构

```text
simulation/single_axis/
├── config.py          # 物理参数（假设值）、控制器增益与仿真配置集中管理
├── model.py           # 单自由度旋转刚体动力学模型、RK4 积分与闭环仿真引擎
├── controller.py      # 离散无控制器 / P / PD / PID（含微分滤波、限幅、抗积分饱和）
├── metrics.py         # 8 项核心控制性能量化指标计算
├── verify.py          # 7 项物理规律、控制方向、步长收敛与可复现性自动化验证
├── simulate.py        # 统一运行入口：验证 -> 实验 A~F + 灵敏度/抗饱和 -> CSV & PNG 导出
├── pid-tutorial.md    # 面向初学者的单轴 PID 原理与调参讲解（结合实图）
├── README.md          # 本文档（数学模型、控制算法、量化对比表与复现说明）
└── results/           # 生成的 PNG 图表、时序 CSV 与指标总表 summary_metrics.csv
```

## 2. 一键复现全部验证与实验

从仓库根目录开始，使用[安装说明](../../../README.md#desktop)中创建的 Python 环境。

```powershell
Set-Location Palm-Quad
$env:PYTHONPATH = ''
$env:PYTHONUTF8 = '1'
& '.\.venv\Scripts\python.exe' '.\simulation\single_axis\simulate.py'
```

若仅运行正确性自检：

```powershell
& '.\.venv\Scripts\python.exe' '.\simulation\single_axis\verify.py'
```

## 3. 数学模型与假设参数

### 3.1 动力学方程（国际单位制 SI）
内部状态采用弧度制（$\theta$ 为角度、$\omega$ 为角速度），对外图表与表格统一转换为角度制（$^\circ$、$^\circ/\text{s}$）和毫牛·米（$\text{mN}\cdot\text{m}$）：

$$\begin{cases}
\dot{\theta}(t) = \omega(t) \\
\dot{\omega}(t) = \dfrac{\tau_{\text{ctrl,sat}}(t) + \tau_{\text{dist}}(t) - c\,\omega(t)}{I}
\end{cases}$$

其中执行器饱和约束为：

$$\tau_{\text{ctrl,sat}} = \operatorname{clip}(\tau_{\text{ctrl,cmd}},\ -\tau_{\max},\ +\tau_{\max})$$

### 3.2 数值积分方法
采用**零阶保持（ZOH）+ 四阶龙格-库塔法（RK4）**：离散控制器每 $\Delta t_{\text{ctrl}} = 10\ \text{ms}$ 更新一次控制力矩并在周期内保持不变；连续刚体动力学以 $\Delta t_{\text{sim}} = 1\ \text{ms}$（每控制周期 10 个 RK4 子步）高精度推进。

### 3.3 假设物理参数表（待实物标定）

| 参数符号 | 代码字段 | 假设值（SI） | 物理含义与估算依据 |
| :---: | :--- | :---: | :--- |
| $I$ | `inertia_kg_m2` | $2.5 \times 10^{-5}\ \text{kg}\cdot\text{m}^2$ | 单轴转动惯量；按 ~50 g、~90 mm 掌心四轴估算 |
| $c$ | `damping_nm_s_rad` | $2.0 \times 10^{-5}\ \text{N}\cdot\text{m}\cdot\text{s/rad}$ | 空气阻尼与试验台轴承粘性阻尼（开环时间常数 $I/c = 1.25\ \text{s}$） |
| $\tau_{\max}$ | `torque_limit_nm` | $8.0 \times 10^{-3}\ \text{N}\cdot\text{m}$ | 对称最大控制力矩（50 g 机推重比 ~2.0，有效力臂 32 mm 差动推力） |
| $\Delta t_{\text{ctrl}}$ | `dt_ctrl_s` | $0.010\ \text{s}$ (100 Hz) | 离散控制周期，对齐 `attitude_bench` 标称采样周期 |

## 4. 控制器设计与增益选择依据

### 4.1 四种对比控制器
1. **无控制器**：$\tau_{\text{ctrl}} \equiv 0$（开环基准）。
2. **P 控制器**：$\tau_k = K_p e_k$，其中 $e_k = \theta_{\text{ref},k} - \theta_{\text{meas},k}$。
3. **PD 控制器**：$\tau_k = K_p e_k + K_d \tilde{d}_k$。
4. **PID 控制器**：$\tau_k = \operatorname{clip}(K_p e_k + I_k + K_d \tilde{d}_k,\ -\tau_{\max},\ +\tau_{\max})$。

### 4.2 工程防护机制
- **测量值微分（Derivative-on-Measurement）**：$d_{\text{raw},k} = -(\theta_{\text{meas},k} - \theta_{\text{meas},k-1})/\Delta t$，消除目标角度阶跃导致的微分冲击（Derivative Kick）。
- **微分一阶低通滤波**：$\tilde{d}_k = (1-\alpha)\tilde{d}_{k-1} + \alpha d_{\text{raw},k}$，$\alpha = \frac{\Delta t}{\tau_f + \Delta t}$，$\tau_f = \frac{1}{2\pi f_c}$，默认 $f_c = 15\ \text{Hz}$。
- **抗积分饱和（条件积分钳位 Clamping）**：当未限幅输出超限且当前误差仍朝饱和方向推动时，冻结积分器累积；同时将积分项本身限制在 $[-\tau_{\max}, +\tau_{\max}]$。
- **状态初始化**：`reset(initial_measurement_rad)` 用首拍测量值初始化历史测量值并清零积分/滤波状态，消除启动首拍虚假微分尖峰。

### 4.3 增益选择依据（二阶闭环极点配置）
对线性化无扰动闭环方程 $I\ddot{\theta} + (c + K_d)\dot{\theta} + K_p\theta = K_p\theta_{\text{ref}}$，选定期望自然频率 $\omega_n = 15\ \text{rad/s}$（约 $2.39\ \text{Hz}$，远低于 $100\ \text{Hz}$ 控制频率）与阻尼比 $\zeta = 0.75$：

- $K_p = I\omega_n^2 = 5.625 \times 10^{-3}\ \text{N}\cdot\text{m/rad}$
- $K_d = 2\zeta I\omega_n - c = 5.425 \times 10^{-4}\ \text{N}\cdot\text{m}\cdot\text{s/rad}$
- 为消除常值偏置，为 PID 引入慢于主极点的积分项 $K_i = 1.20 \times 10^{-2}\ \text{N}\cdot\text{m/(rad}\cdot\text{s)}$（对应积分时间常数 $T_i \approx 0.47\ \text{s}$，三阶闭环特征根约 $-2.84$ 与 $-9.83 \pm 8.51j$，稳定裕度良好）。

## 5. 量化指标定义

- **上升时间**：仅对阶跃/归零类实验（$|\Delta\theta| \ge 1^\circ$）计算，定义为响应进度从 10% 上升至 90% 的时间；纯扰动抑制实验标为 `N/A`。
- **超调量**：仅对阶跃/归零类实验计算，定义为越过目标值的最大反向偏移量占 $|\Delta\theta|$ 的百分比；未越过目标则为 `0.0%`。
- **稳定时间**：从事件起点算起，误差 $|\theta - \theta_{\text{ref}}|$ 进入并全程保持在容差带内（阶跃类 $\max(2\%|\Delta\theta|, 0.5^\circ)$，扰动类 $0.5^\circ$）的时刻；结束时仍未稳定标为 `未稳定`。
- **稳态 MAE**：事件发生后最后 20% 窗口内的平均绝对误差 $|\theta - \theta_{\text{ref}}|$。
- **最大角速度**：全程 $\max|\omega(t)|$（$^\circ/\text{s}$）。
- **控制输出峰值**：全程 $\max|\tau_{\text{sat}}(t)|$（$\text{mN}\cdot\text{m}$）。
- **输出饱和持续时间**：$|\tau_{\text{unsat}}| \ge \tau_{\max}$ 的累计时长（$\text{s}$）。
- **IAE（积分绝对误差）**：事件发生后 $\int |\theta_{\text{ref}}(t) - \theta(t)|\,dt$（$^\circ\cdot\text{s}$）。

## 6. 核心实验性能对比表

完整原始数据见 [results/summary_metrics.csv](results/summary_metrics.csv) 及各实验时序 CSV。

### 6.1 实验 A～E（主控制器对比，默认 `dt = 10 ms`）

| 实验场景 | 控制器 | 上升时间 (s) | 超调量 (%) | 稳定时间 (s) | 稳态 MAE (°) | 最大 $\omega$ (°/s) | 峰值 $\tau$ (mN·m) | 饱和时长 (s) | IAE (°·s) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **A：初始 15° 归零** | 无控制器 | N/A | 0.0 | 未稳定 | 15.000 | 0.0 | 0.000 | 0.000 | 60.000 |
| | P | 0.068 | 189.7 | 未稳定 | 16.862 | 419.8 | 2.794 | 0.000 | 53.756 |
| | **PD** | 0.139 | **0.0** | **0.240** | **0.000** | 124.1 | 1.473 | 0.000 | **1.425** |
| | **PID** | **0.105** | 15.2 | 0.960 | **0.000** | 135.6 | 1.504 | 0.000 | 2.482 |
| **B：0° → 10° 阶跃** | 无控制器 | N/A | 0.0 | 未稳定 | 10.000 | 0.0 | 0.000 | 0.000 | 35.000 |
| | P | 0.068 | 165.8 | 未稳定 | 9.922 | 261.5 | 1.684 | 0.000 | 29.686 |
| | **PD** | 0.139 | **0.0** | **0.220** | **0.000** | 82.8 | 0.982 | 0.000 | **0.950** |
| | **PID** | **0.105** | 15.2 | 0.820 | 0.001 | 90.4 | 1.003 | 0.000 | 1.655 |
| **C：短时脉冲扰动**<br>（+4.0 mN·m, 0.15 s） | 无控制器 | N/A | N/A | 未稳定 | 1507.852 | 1297.2 | 0.000 | 0.000 | 3089.766 |
| | P | N/A | N/A | 未稳定 | 67.677 | 1581.2 | 8.000 | 0.790 | 175.198 |
| | **PD** | N/A | N/A | **0.460** | **0.000** | 337.2 | 5.327 | 0.000 | **6.118** |
| | PID | N/A | N/A | 1.560 | 0.022 | 363.6 | 5.505 | 0.000 | 10.130 |
| **D：持续偏置力矩**<br>（+1.0 mN·m, ≈2 mm 重心偏） | 无控制器 | N/A | N/A | 未稳定 | 5735.550 | 2690.6 | 0.000 | 0.000 | 9218.546 |
| | P | N/A | N/A | 未稳定 | 10.644 | 266.4 | 2.658 | 0.000 | 38.989 |
| | PD | N/A | N/A | 未稳定 | 10.186 | 84.3 | 1.332 | 0.000 | 34.685 |
| | **PID** | N/A | N/A | **1.290** | **0.003** | **83.8** | 1.376 | 0.000 | **4.774** |
| **E：传感器噪声**<br>（$\sigma=0.25^\circ$, seed=20261211） | 无控制器 | N/A | 0.0 | 未稳定 | 10.000 | 0.0 | 0.000 | 0.000 | 35.000 |
| | P | 0.068 | 178.4 | 未稳定 | 10.846 | 286.0 | 1.833 | 0.000 | 31.664 |
| | PD | 0.134 | 2.8 | 0.210 | 0.100 | 88.3 | 0.997 | 0.000 | 1.228 |
| | **PID (15 Hz D滤波)** | 0.103 | 15.0 | 1.000 | 0.102 | 96.9 | 1.019 | 0.000 | 1.796 |
| | PID (无D滤波) | 0.112 | 19.4 | 0.990 | 0.094 | 92.8 | 1.411 | 0.000 | 1.893 |

> 注：实验 E 中，开启 15 Hz 微分低通滤波后，PID 稳态控制力矩标准差由 **0.372 mN·m** 降至 **0.163 mN·m**（抖动降低约 **56%**），大幅减轻真实电机发热与高频啸叫风险。

### 6.2 实验 F（PID 鲁棒性：控制周期与模型摄动）与 附加实验 G（抗积分饱和）

| 实验场景 | 变参条件 | 上升时间 (s) | 超调量 (%) | 稳定时间 (s) | 稳态 MAE (°) | 峰值 $\tau$ (mN·m) | 饱和时长 (s) | IAE (°·s) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **F1：控制周期变化** | `dt = 5 ms` (200 Hz) | 0.113 | 16.5 | 0.815 | 0.001 | 0.992 | 0.000 | 1.711 |
| | `dt = 10 ms` (100 Hz，基准) | 0.105 | 15.2 | 0.820 | 0.001 | 1.003 | 0.000 | 1.655 |
| | `dt = 20 ms` (50 Hz) | 0.089 | 13.7 | 0.820 | 0.001 | 1.024 | 0.000 | 1.554 |
| | `dt = 40 ms` (25 Hz) | 0.078 | **35.2** | **1.460** | 0.018 | 1.108 | 0.000 | 2.234 |
| **F2：转动惯量摄动** | `I = 0.5×` | 0.132 | 12.3 | 0.860 | 0.001 | 1.003 | 0.000 | 1.472 |
| | `I = 1.0×`（基准） | 0.105 | 15.2 | 0.820 | 0.001 | 1.003 | 0.000 | 1.655 |
| | `I = 2.0×` | 0.121 | **35.6** | 0.590 | 0.001 | 1.003 | 0.000 | 2.135 |
| **F3：阻尼系数摄动** | `c = 0.2×` | 0.102 | 15.1 | 0.800 | 0.001 | 1.003 | 0.000 | 1.630 |
| | `c = 1.0×`（基准） | 0.105 | 15.2 | 0.820 | 0.001 | 1.003 | 0.000 | 1.655 |
| | `c = 3.0×` | 0.113 | 15.4 | 0.860 | 0.001 | 1.003 | 0.000 | 1.723 |
| **G：超限扰动抗饱和**<br>（+9.0 mN·m > 8.0 上限） | **PID (开启抗饱和)** | N/A | N/A | **2.050** | 0.053 | 8.000 | 0.280 | **59.023** |
| | PID (关闭抗饱和) | N/A | N/A | 2.490 | 0.186 | 8.000 | 0.310 | 92.313 |

## 7. 关键工程发现

1. **纯 P 控制在离散采样下会直接发散**：在 $\Delta t = 10\ \text{ms}$ 的零阶保持下，离散采样滞后等效引入负阻尼 $-\frac{1}{2}K_p\Delta t \approx -2.81 \times 10^{-5}\ \text{N}\cdot\text{m}\cdot\text{s/rad}$，超过对象自身阻尼 $c = 2.0 \times 10^{-5}$，导致纯 P 控制出现增幅振荡。这说明飞行器姿态环必须具备足够阻尼（D 项或内环角速度反馈）。
2. **PD 与 PID 的核心权衡**：在无常值偏置场景（实验 A/B/C）中，PD 无超调且稳定最快（0.22～0.46 s）；但一旦存在持续偏置力矩（实验 D，如 2 mm 重心偏移或电机推力不一致），PD 会留下 **10.19°** 永久静差，只有 PID 能通过 I 项自动接管偏置将误差降至 **0.003°**（代价是阶跃超调略增至 15.2%）。
3. **微分低通滤波对执行器保护至关重要**：在 $\sigma = 0.25^\circ$ 测量噪声下，15 Hz 微分低通滤波几乎不损失角度跟踪精度，却能把稳态力矩噪声标准差从 0.372 降至 0.163 mN·m（-56%）。
4. **抗积分饱和显著抑制超限恢复过冲**：在超出执行器上限的短时扰动下，条件积分钳位使反向恢复过冲从 **-84.05°** 降至 **-19.41°**（降低 77%），IAE 减少 36%。
5. **控制周期与惯量敏感性**：`5～20 ms`（50～200 Hz）内基准 PID 性能稳定，但降到 `40 ms`（25 Hz）时相位滞后引起明显振荡（超调飙至 35.2%）；此外，实际转动惯量若偏大 2 倍，超调也会增至 35.6%，而粘性阻尼变化 0.2×～3.0× 几乎无影响（因为主动 $K_d \gg c$）。因此后续实物阶段应**优先保证 100 Hz 以上控制频率并重点辨识真实转动惯量**。

## 8. 自动化正确性验证结果（7/7 全部通过）

| 检查项 | 结果 | 验证数据 |
| :--- | :---: | :--- |
| 1. 恒定力矩零阻尼解析解验证 | PASS | `max|Δθ| = 5.33e-13 rad`, `max|Δω| = 1.35e-12 rad/s` |
| 2. 控制方向与收敛性检查 | PASS | `+15° → -1.504 mN·m`, `-15° → +1.504 mN·m`, 2 s 末角 `-0.0255°` |
| 3. 无外力无阻尼角速度守恒检查 | PASS | `max|Δω| = 0.00e+00 deg/s`, `max|Δθ| = 3.92e-12 deg` |
| 4. RK4 数值积分步长敏感性检查 | PASS | 相对 0.1 ms 参考：1 ms 最大差 `3.94e-13°`，2 ms 最大差 `6.24e-12°` |
| 5. 输出限幅与抗积分饱和有效性检查 | PASS | 峰值严格 ≤ 8.00 mN·m；反向过冲 `-19.41°` vs `-84.05°`；IAE `59.02` vs `92.31` |
| 6. 随机实验固定种子可复现性检查 | PASS | 两次运行最大差 `0.00e+00°`（`seed=20261211`） |
| 7. 非法物理参数边界保护检查 | PASS | `inertia_kg_m2 <= 0` 正确抛出 `ValueError` |

## 9. 可视化图表与数据索引

- 原理入门讲解：[pid-tutorial.md](pid-tutorial.md)
- 实验 A（初始 15° 归零）：[exp_a_initial_tilt_15deg.png](results/exp_a_initial_tilt_15deg.png) · [exp_a_timeseries.csv](results/exp_a_timeseries.csv)
- 实验 B（0°→10° 阶跃）：[exp_b_step_10deg.png](results/exp_b_step_10deg.png) · [exp_b_timeseries.csv](results/exp_b_timeseries.csv)
- 实验 C（短时外部脉冲扰动）：[exp_c_impulse_disturbance.png](results/exp_c_impulse_disturbance.png) · [exp_c_timeseries.csv](results/exp_c_timeseries.csv)
- 实验 D（持续偏置力矩与 P/I/D 分量）：[exp_d_bias_disturbance.png](results/exp_d_bias_disturbance.png) · [exp_d_timeseries.csv](results/exp_d_timeseries.csv)
- 实验 E（传感器噪声与微分滤波）：[exp_e_sensor_noise.png](results/exp_e_sensor_noise.png) · [exp_e_timeseries.csv](results/exp_e_timeseries.csv)
- 实验 F（控制周期与惯量/阻尼摄动）：[exp_f_robustness.png](results/exp_f_robustness.png) · [exp_f_timeseries.csv](results/exp_f_timeseries.csv)
- PID 单参数灵敏度分析：[pid_param_sweep.png](results/pid_param_sweep.png)
- 输出饱和与抗积分饱和对比：[anti_windup_comparison.png](results/anti_windup_comparison.png)
- 全实验指标总表：[summary_metrics.csv](results/summary_metrics.csv)
