# 第 2 课 · 谁先到，谁先停稳？

**已完成 · 仅仿真**　上一课松开 W，机身还会往前滑。这次只看一根能转动的横梁。横梁刚好转到目标角度时，如果还有转速，就可能越过目标。

**先认清两套模型。** [浏览器实验室](../Palm-Quad/simulation/flight/README.md)用 0.5 kg（500 g）做三维运动仿真。[单轴配置](../Palm-Quad/simulation/single_axis/config.py)按约 50 g 的掌心机估算转动惯量和力矩上限。它们回答不同问题，都没有给出成品实测重量。不能按质量比例换算控制参数。

## 把 PID 拆开看

误差等于目标角度减去当前角度。先读[单轴教程第一、二节](../Palm-Quad/simulation/single_axis/pid-tutorial.md)，再对着曲线找下面三个作用。

- **P 看现在**。偏得越远，纠正越用力。接近目标时，推力差变小，但横梁可能还转得很快。
- **D 看变化**。在这个实验里，它根据角速度提供阻尼，像给转动加刹车。噪声也可能让输出抖动。
- **I 看过去**。把带正负号的误差随时间累加，能补偿持续偏力。输出已经到极限时，误差仍可能积累，回到目标后还会推过头。

## 动手读图，不用安装 Python

![实验 B 的角度、角速度与控制力矩仿真曲线](../Palm-Quad/simulation/single_axis/results/exp_b_step_10deg.png)

1. 在实验 B 中，目标在 0.5 秒时从 0° 跳到 10°，这种突然变化叫阶跃。沿角度曲线找到 PD 和 PID 各自的最高点。峰值高出目标的部分叫超调。反复在目标两侧来回摆动才叫振荡。
2. 猜哪条曲线先稳定在目标附近。打开[指标表](../Palm-Quad/simulation/single_axis/results/summary_metrics.csv)，只看实验 B，比较上升时间 `rise_time_s`、超调角度 `overshoot_deg` 和稳定时间 `settling_time_s`。空白不能当零。
3. 打开[参数扫描图](../Palm-Quad/simulation/single_axis/results/pid_param_sweep.png)，只比较 Kd 为基准的 0.5 倍和 1 倍两条线。记录哪条峰值更高、哪条更早稳定。再看[持续偏置实验 D](../Palm-Quad/simulation/single_axis/results/exp_d_bias_disturbance.png)，比较 PD 和 PID 最后还差多少角度。换了任务，评价标准也会变。

**对答案**　实验 B 中 PID 的上升时间为 0.1050 秒，短于 PD 的 0.1391 秒。但 PID 超调 1.516°，即 1.516 ÷ 10 × 100% = 15.16%，稳定耗时 0.8200 秒。PD 在表中超调为 0°，稳定耗时 0.2200 秒。这里上升较快的曲线反而更晚稳定。

## 可以复制给 AI

> 下面是单轴仿真的目标、时间单位、曲线和指标表【贴入】。先逐行引用数据，区分超调、持续振荡和稳态偏差。对振荡列出两个可能原因，指出还缺什么证据。只设计一次单变量仿真对照，说明什么结果会推翻解释。不要给真机增益。

## 过关自测

独立算出实验 B 的超调百分比，用两个时间指标解释为什么“更快”有歧义。若 AI 断言“振荡一定是 P 太大”，回到[教程第三节](../Palm-Quad/simulation/single_axis/pid-tutorial.md)，找出另一个可能因素。把对照结果写进[日志](build-log/README.md)。后续[硬件课](roadmap-03-to-08.md)仍待验证，练习到这里结束。
