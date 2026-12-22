# DroneLab-Open · 零基础跟着 AI 搓一架掌心四轴

[English](README.md) · [课程地图](course/README.md) · [造机日志](course/build-log/README.md)

这门开源课从一个问题开始：AI 说“这样接就行”，你怎么判断？每课练三件事——把问题问清楚，找出 AI 可能编造的细节，再用原厂资料、仿真或实测核对。

**先别买零件。** 从 [第 0 课](course/00-safety-and-ai-copilot.md)学会核对供电，再到 [第 1 课](course/01-how-quadcopter-flies.md)观察松键后为什么还会滑，最后在 [第 2 课](course/02-pid-intuition.md)看懂一次超调。前三课无需硬件。

> **安全边界**　课程施工中，尚无实飞定型套件。硬件参数以对应版本的原厂数据手册（Datasheet）和实测为准。断电改线，桌面调试先拆桨，异常电池停用。不要照着仿真参数或 AI 回答上电、试飞。操作前须自行核实安全条件和当地规定。

## 课程进度

| 课 | 学习任务 | 验证状态 |
|---|---|---|
| 0 | [安全与 AI 副驾](course/00-safety-and-ai-copilot.md) | 已完成 · 安全与资料练习 |
| 1 | [四轴怎么飞](course/01-how-quadcopter-flies.md) | 已完成 · 仅仿真 |
| 2 | [PID 调参直觉](course/02-pid-intuition.md) | 已完成 · 仅仿真 |
| 3 | [零件选型与接线核对](course/roadmap-03-to-08.md) | 施工中 · 待实机验证 |
| 4 | [主控与惯性传感器无桨上电](course/roadmap-03-to-08.md) | 施工中 · 待实机验证 |
| 5 | [拆桨测电机与急停](course/roadmap-03-to-08.md) | 施工中 · 待实机验证 |
| 6 | [整机无桨响应](course/roadmap-03-to-08.md) | 施工中 · 待实机验证 |
| 7 | [限位或系绳调参](course/roadmap-03-to-08.md) | 施工中 · 待实机验证 |
| 8 | [低空试飞与复盘](course/roadmap-03-to-08.md) | 施工中 · 待实机验证 |

## 第 1 课 · 不安装，直接试

用桌面 Chrome 或 Edge [在线打开 3D 飞行实验室](https://qi7777777777777-cyber.github.io/DroneLab-Open/)，或[下载源码 ZIP](https://github.com/qi7777777777777-cyber/DroneLab-Open/archive/refs/heads/main.zip) 并完整解压后双击 [index.html](Palm-Quad/simulation/flight/index.html)。按 E 上升，短按 W 再松开，按空格暂停，拖动时间轴看航迹。

![第 1 课的模拟飞行与回放](docs/flight-demo.gif)

第 2 课配套的[单轴 PID 教程](Palm-Quad/simulation/single_axis/pid-tutorial.md)和[实验图表](Palm-Quad/simulation/single_axis/results/)可直接阅读。

<a id="desktop"></a>

## 选修工具箱 · PySide6 桌面控制实验室

想自己改参数时，再安装 [桌面实验室](Palm-Quad/simulation/lab/README.md)。从仓库根目录运行，最后一行在关闭窗口后执行核心检查。

Windows PowerShell

```powershell
py -3.13 -m venv Palm-Quad/.venv
.\Palm-Quad\.venv\Scripts\python.exe -m pip install -r Palm-Quad/simulation/lab/requirements.txt
.\Palm-Quad\launch_palm_quad_lab.bat
.\Palm-Quad\.venv\Scripts\python.exe tools/run_checks.py
```

macOS / Linux（桌面图形界面尚未在这两个平台上人工验证）

```bash
python3.13 -m venv Palm-Quad/.venv
Palm-Quad/.venv/bin/python -m pip install -r Palm-Quad/simulation/lab/requirements.txt
Palm-Quad/.venv/bin/python Palm-Quad/simulation/lab/main.py
Palm-Quad/.venv/bin/python tools/run_checks.py
```

[参与贡献](CONTRIBUTING.md) · [安全问题报告](SECURITY.md) · [MIT](LICENSE) · [第三方声明](Palm-Quad/simulation/flight/NOTICE.txt)
