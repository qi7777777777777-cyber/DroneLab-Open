# DroneLab

在浏览器里飞过一道门，暂停看轨迹，再到桌面实验室观察控制器怎样消除偏差。另一个独立实验用农业场景演示预算和续航的取舍。

**Two offline browser labs and a Python desktop simulator.** Download the [source ZIP](https://github.com/qi7777777777777-cyber/DroneLab-Open/archive/refs/heads/main.zip), extract it and open either HTML file locally. The interface and tutorials are in Chinese. All results are simulated.

![飞行实验室机载视角 · Simulated flight view](Palm-Quad/simulation/flight/preview.jpg)

## 从这里开始 · Quick start

下载后先解压整个目录。浏览器实验无需安装依赖。GitHub 的文件预览只能阅读源码。

| 实验 / Lab | 本地入口 / Open locally | 第一次尝试 |
|---|---|---|
| [三维飞行与回放](Palm-Quad/simulation/flight/README.md) | `Palm-Quad/simulation/flight/index.html` | 桌面 Chrome 或 Edge，启用 WebGL 2。按 E 上升，W 前进，空格暂停，拖动时间轴回放。 |
| [农业场景估算](AgriDrone/lab/README.md) | `AgriDrone/lab/index.html` | 选择「默认基准」，改变试算载荷，观察预计悬停时间。 |
| [交互控制实验室](Palm-Quad/simulation/lab/README.md) | `Palm-Quad/launch_palm_quad_lab.bat` | 按下方步骤安装，打开「闭环实验」，对比扰动前后的响应。 |
| [单轴 PID 实验](Palm-Quad/simulation/single_axis/README.md) | `Palm-Quad/simulation/single_axis/simulate.py` | 先看[图解教程](Palm-Quad/simulation/single_axis/pid-tutorial.md)，再运行脚本重生成曲线。 |

<a id="desktop"></a>
## 桌面版 · Windows / Python 3.13

从解压后的仓库根目录打开 PowerShell。首次安装依赖需要联网。

```powershell
cd Palm-Quad
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r simulation/lab/requirements.txt
.\launch_palm_quad_lab.bat
```

![桌面实验室 · Desktop simulator](Palm-Quad/simulation/lab/screenshots/01_main_1440x860_pid_bias.png)

桌面版的虚拟串口使用合成样本。高级工程实验可能需要单独配置本地求解器、Julia 或外部数据集。基础实验不依赖这些扩展。

## 复现检查 · Checks

在 `Palm-Quad` 下运行以下命令。浏览器端构建、回放验证和许可清单见[飞行模块说明](Palm-Quad/simulation/flight/README.md)。

```powershell
.\.venv\Scripts\python.exe simulation/single_axis/verify.py
.\.venv\Scripts\python.exe -m unittest simulation/lab/test_visual_imu.py simulation/lab/test_visual_scene.py
```

## 范围和许可 · Scope and license

所有参数用于教学，数值结果未经实物标定。仓库不提供飞控固件或真实作业指导。反馈问题时请附操作系统、浏览器或 Python 版本、复现步骤及预期结果，并移除个人路径和真实位置记录。

Original project code is available under the [MIT License](LICENSE). Third-party code and models retain their original licenses. See [Three.js and cannon-es notices](Palm-Quad/simulation/flight/NOTICE.txt) and [Bitcraze mesh provenance](Palm-Quad/simulation/lab/assets/parts_3d/README.md).
