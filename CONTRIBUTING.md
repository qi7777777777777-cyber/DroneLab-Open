# Contributing to DroneLab

**English** · [简体中文](#简体中文)

Thank you for helping. DroneLab is a teaching project, so clear explanations matter as much as correct code.

## Ways to help

- **Report a bug** with the [bug report form](https://github.com/qi7777777777777-cyber/DroneLab-Open/issues/new?template=bug_report.yml).
- **Suggest an experiment or improvement** with the [feature request form](https://github.com/qi7777777777777-cyber/DroneLab-Open/issues/new?template=feature_request.yml).
- **Translate** UI text or tutorials. The labs are written in Chinese, and English versions are very welcome.
- **Improve explanations** in the tutorials, or add a test for behavior that is not covered yet.

For questions, open an issue with the `question` label. For security problems, follow [SECURITY.md](SECURITY.md) instead of opening a public issue.

## Scope

In scope: simulation, visualisation, control-theory teaching, tests, documentation and translations.

Out of scope: flight-controller firmware, instructions for real flights, agricultural spraying procedures, and anything that presents simulated numbers as measured. Pull requests in these areas will be closed.

## Development setup

You need Python 3.13 and, for the browser lab, Node.js 24. The [README](README.md#run-the-checks) lists the full commands. In short:

```bash
cd Palm-Quad
python -m venv .venv            # Windows: py -3.13 -m venv .venv
.venv/bin/python -m pip install -r simulation/lab/requirements.txt
```

Before you open a pull request, run these from the repository root and make sure all of them pass:

```bash
python tools/privacy_scan.py
cd Palm-Quad && python simulation/single_axis/verify.py
cd simulation/lab && python -m unittest discover -p "test_*.py"
cd ../flight && npm ci --ignore-scripts && npm run build && node test_physics.mjs && npm test
```

Notes:

- Run the lab tests from `Palm-Quad/simulation/lab`, because they import modules by bare name.
- Some `verify_*.py` scripts regenerate the screenshots, and the build rewrites `NOTICE.txt`. Check `git status` and do not commit files you did not mean to change.
- If you change flight-lab sources, commit the rebuilt `flight.bundle.js` too. CI checks that it matches.

## Pull requests

1. Fork the repository and create a branch from `main`.
2. Keep each pull request focused on one change.
3. Add or update tests for behavior changes. Physics and control changes need a check that would fail without your change.
4. Update the module README for user-visible changes. If you change `README.md`, update `README.zh-CN.md` too, or say in the PR that a translation is still needed.
5. Fill in the pull request template.

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/), for example `fix(flight): stop drift after landing` or `docs: translate the PID tutorial`.

### Privacy

This repository is public. Before committing, remove personal paths (`C:\Users\<you>\...`), e-mail addresses, real locations and flight records. `tools/privacy_scan.py` catches common cases. To keep your own e-mail private, use your [GitHub noreply address](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address) for commits.

### Third-party code and assets

New dependencies or assets must have a license compatible with MIT. Record the source, version and license next to them, like the existing [Bitcraze mesh provenance](Palm-Quad/simulation/lab/assets/parts_3d/README.md). Do not add GPL code.

## How contributions are merged

The maintainer develops in a private upstream repository and publishes this repository from it. Reviewed and merged pull requests are ported back to the upstream by hand, so they appear in later releases as well. Your authorship is kept in this repository's history.

By contributing, you agree that your contribution is licensed under the [MIT License](LICENSE).

AI coding assistants should read [AGENTS.md](AGENTS.md).

---

## 简体中文

感谢参与！DroneLab 是教学项目，讲解清楚和代码正确同样重要。

**可以帮忙的方向**：用[问题模板](https://github.com/qi7777777777777-cyber/DroneLab-Open/issues/new?template=bug_report.yml)报告错误；用[建议模板](https://github.com/qi7777777777777-cyber/DroneLab-Open/issues/new?template=feature_request.yml)提出新实验；翻译界面或教程；改进讲解或补充测试。安全问题请按 [SECURITY.md](SECURITY.md) 私下报告。

**范围**：欢迎仿真、可视化、控制原理教学、测试、文档和翻译。不接收飞控固件、真实飞行或植保作业指导，也不接收把仿真数值当作实测的内容。

**提交前**：按上方英文部分的命令运行隐私扫描、单轴验证、实验室单元测试和飞行模块测试，全部通过后再提 PR。实验室测试要在 `Palm-Quad/simulation/lab` 目录下运行。部分 `verify_*.py` 会重新生成截图，构建会改写 `NOTICE.txt` 的换行符，请用 `git status` 检查，不要提交无关改动。改了飞行模块源码时，要一起提交重新构建的 `flight.bundle.js`。

**PR 要求**：一个 PR 只做一件事；行为变化要配测试；界面可见的改动要更新对应说明；改了 `README.md` 也要同步 `README.zh-CN.md`，或在 PR 里注明还缺翻译。提交信息使用 Conventional Commits 格式。

**隐私**：仓库是公开的。提交前删掉个人路径、邮箱、真实位置和飞行记录。建议使用 GitHub noreply 邮箱提交。

**合并方式**：维护者在私有主仓库开发，本仓库由它单向发布。审核合并后的贡献会由维护者人工同步回主仓库，你的作者信息保留在本仓库的历史中。贡献即表示同意以 [MIT 许可证](LICENSE)授权。
