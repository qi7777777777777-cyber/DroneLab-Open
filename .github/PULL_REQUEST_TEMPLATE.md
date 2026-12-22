## What and why / 改了什么，为什么

<!-- One or two sentences. Link the issue: Fixes #123 -->

## Area / 涉及范围

- [ ] 3D flight / 三维飞行
- [ ] Course / 课程
- [ ] Desktop control lab / 桌面实验室
- [ ] Single-axis PID / 单轴 PID
- [ ] Docs, CI or tools / 文档、CI 或工具

## Checks run locally / 本地已运行的检查

- [ ] `python tools/privacy_scan.py --range origin/main..HEAD` reports 0 findings / 隐私扫描 0 命中
- [ ] `python tools/run_checks.py` from the repository root, with the `Palm-Quad/.venv` interpreter / 在仓库根目录用 `Palm-Quad/.venv` 的解释器运行
- [ ] `npm run build`, `node test_physics.mjs` and `npm test` in `Palm-Quad/simulation/flight`, if flight files changed / 改动飞行模块时在该目录运行这三条
- [ ] Not applicable or could not run (explain below) / 不适用或无法运行（请说明）

## Checklist / 自查

- [ ] Simulated results are labelled as simulated / 仿真结果已标明是仿真
- [ ] Hardware instructions include matching redacted test evidence, limits and stop conditions / 硬件教程已附对应的脱敏实测证据、适用限制与停止条件（如适用）
- [ ] Docs updated (both READMEs if the top-level README changed) / 已更新文档（改顶层 README 时两种语言都改）
- [ ] New third-party code or assets have a compatible license and recorded source / 新增第三方内容许可兼容并记录来源
- [ ] No personal paths, e-mails or real locations / 不含个人路径、邮箱或真实位置

## Notes for reviewers / 给审核者的说明
