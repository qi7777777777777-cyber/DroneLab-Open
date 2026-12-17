# DroneLab

[English](README.md) · **简体中文**

[![CI](https://github.com/qi7777777777777-cyber/DroneLab-Open/actions/workflows/ci.yml/badge.svg)](https://github.com/qi7777777777777-cyber/DroneLab-Open/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**在仿真里飞一架小四轴，随时暂停回看，弄明白它是怎么被控制住的。**

DroneLab 是一组离线教学实验。在浏览器里驾驶四轴穿过门框，再拖动时间轴回放高度和航迹。到桌面实验室观察 PID 控制器怎样消除稳态偏差。另一个独立实验借农业场景演示载荷、预算和续航之间的取舍。

**[在浏览器里直接试玩三维飞行实验室](https://qi7777777777777-cyber.github.io/DroneLab-Open/)**：桌面 Chrome 或 Edge，需支持 WebGL 2。页面加载后完全在本机运行，不向网络发送任何数据。

- **浏览器实验无需安装。** 下载解压后直接打开 HTML 文件，不需要服务器、账号或网络。
- **结果是仿真，不是实测。** 内置参数是教学假设，未经实物标定。部分桌面页面可以载入公开的螺旋桨测试数据或你自己的数据做对比。
- **界面和教程为中文。** 英文文档覆盖安装、测试和贡献流程，[界面术语对照表](docs/ui-glossary.md)给出了各实验按钮、面板和读数的英文译名。欢迎帮忙翻译。

![飞行实验室录屏：从停机坪起飞、穿过 G1 门并转向，再拖动时间轴回放爬升过程](docs/flight-demo.gif)

*在线飞行实验室的实时无剪辑录屏（脚本操控），最后拖动时间轴回放。右侧同步显示局部航迹、遥测数据与高度曲线，画面全部为仿真渲染。*

## 适合谁

- 学习自动控制、想亲眼看到 P、I、D 各自作用的学生。
- 想弄懂悬停、刹停和漂移与控制回路关系的爱好者。
- 需要在普通笔记本上离线演示的老师。

本项目不是飞控固件，也不提供真实飞行或植保作业指导。

## 从这里开始

[下载源码 ZIP](https://github.com/qi7777777777777-cyber/DroneLab-Open/archive/refs/heads/main.zip) 并解压整个目录。GitHub 的文件预览只能看源码，实验页面要从解压后的目录打开。飞行实验室另有在线版。

| 实验 | 本地入口 | 第一次尝试 |
|---|---|---|
| [三维飞行与回放](Palm-Quad/simulation/flight/README.md) | `Palm-Quad/simulation/flight/index.html`，或[在线打开](https://qi7777777777777-cyber.github.io/DroneLab-Open/) | 桌面 Chrome 或 Edge，启用 WebGL 2。按 E 上升，W 前进，空格暂停，拖动时间轴回放。 |
| [农业场景估算](AgriDrone/lab/README.md) | `AgriDrone/lab/index.html` | 选择「默认基准」，改变「试算有效载荷」，观察预计悬停时间。 |
| [桌面控制实验室](Palm-Quad/simulation/lab/README.md) | `Palm-Quad/launch_palm_quad_lab.bat` | [按下方步骤安装](#desktop)，打开「闭环实验」，对比扰动前后的响应。 |
| [单轴 PID 实验](Palm-Quad/simulation/single_axis/README.md) | `Palm-Quad/simulation/single_axis/simulate.py` | 先看[图解教程](Palm-Quad/simulation/single_axis/pid-tutorial.md)。要重新运行脚本，先[按下方步骤](#desktop)装好 Python 环境。 |

## 能学到什么

[掌心四轴研发路线](Palm-Quad/ROADMAP.md) 介绍完整项目的中文指挥、仿真预演与飞行复盘规划。公开实验室保持离线运行。

| 主题 | 在哪里 |
|---|---|
| 三维中的悬停、刹停距离和航向 | 飞行实验室，每次练习都能导出 CSV |
| P、PD、PID 控制 | 单轴 PID 实验 A–F |
| 积分饱和与抗饱和 | 单轴脚本中的附加对比 |
| 闭环系统对扰动的响应 | 桌面实验室「闭环实验」 |
| 传感器噪声与滤波 | 桌面实验室的滤波和视觉 IMU 页面 |
| 旋翼推力、动量理论和螺旋桨数据 | 桌面实验室的旋翼与螺旋桨页面 |
| 载荷、电池、预算和续航 | 农业场景估算 |

<a id="desktop"></a>
## 桌面控制实验室（Windows · Python 3.13）

在解压后的仓库根目录打开 PowerShell。首次安装依赖需要联网。

```powershell
cd Palm-Quad
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r simulation/lab/requirements.txt
.\launch_palm_quad_lab.bat
```

![桌面实验室](Palm-Quad/simulation/lab/screenshots/01_main_1440x860_pid_bias.png)

桌面版在 Windows 上测试过。macOS 或 Linux 可以按下面的命令运行，但图形界面没有在这两个系统上人工检查过：

```bash
cd Palm-Quad
python3.13 -m venv .venv
.venv/bin/python -m pip install -r simulation/lab/requirements.txt
.venv/bin/python simulation/lab/main.py
```

虚拟串口回放的是合成样本。部分高级工程页面可以接入本地求解器、Julia 或外部数据集，基础实验都不需要。

## 复现检查

推送到 `main` 和提交 PR 时，[GitHub Actions](.github/workflows/ci.yml) 会运行同样的检查。在仓库根目录、使用上面建好的虚拟环境运行：

```powershell
.\Palm-Quad\.venv\Scripts\python.exe tools/run_checks.py
```

macOS 或 Linux 改用 `Palm-Quad/.venv/bin/python`。脚本会运行单轴验证、无需外部数据的实验室测试和实验室验收脚本。另有 8 个实验室测试需要求解器和数据（Julia、XFOIL、CalculiX、螺旋桨与风洞文件），这些不随仓库分发。如果你在 `%LOCALAPPDATA%\DroneLab\solvers` 下准备好了它们，可以加上 `--with-solvers`。

浏览器实验的检查需要 Node.js 24，在 `Palm-Quad/simulation/flight` 下运行。细节见[飞行模块说明](Palm-Quad/simulation/flight/README.md)。

```powershell
npm ci --ignore-scripts
npm run build
node test_physics.mjs
npm test
```

## 目录结构

```text
AgriDrone/lab/                     农业场景估算（单个 HTML 文件）
Palm-Quad/simulation/flight/       浏览器三维飞行实验（Three.js + cannon-es）
Palm-Quad/simulation/lab/          PySide6 桌面控制实验室及测试
Palm-Quad/simulation/single_axis/  单轴 PID 模型、实验和结果
Palm-Quad/attitude_bench/          合成姿态数据和 CSV 工具
tools/run_checks.py                CI 使用的 Python 检查
tools/privacy_scan.py              推送前的个人信息检查
```

## 参与贡献

欢迎报告问题、翻译、补充实验或改进讲解。提 PR 前请先读 [CONTRIBUTING.md](CONTRIBUTING.md#简体中文)。安全问题请按 [SECURITY.md](SECURITY.md#简体中文) 私下报告。

反馈问题时请附上操作系统、浏览器或 Python 版本、复现步骤和预期结果，并先删掉个人路径和真实位置记录。

如果你使用 AI 编程助手，请让它先读 [AGENTS.md](AGENTS.md)。

## 许可

原创代码采用 [MIT 许可证](LICENSE)。第三方代码和模型保留各自的许可，见 [Three.js 与 cannon-es 声明](Palm-Quad/simulation/flight/NOTICE.txt)和 [Bitcraze 网格来源](Palm-Quad/simulation/lab/assets/parts_3d/README.md)。
