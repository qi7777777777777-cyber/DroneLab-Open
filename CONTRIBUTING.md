# Contributing to DroneLab

**English** · [简体中文](#简体中文)

Thank you for helping. DroneLab is a teaching project, so clear explanations matter as much as correct code.

## Ways to help

- **Report a bug** with the [bug report form](https://github.com/qi7777777777777-cyber/DroneLab-Open/issues/new?template=bug_report.yml).
- **Suggest an experiment or improvement** with the [feature request form](https://github.com/qi7777777777777-cyber/DroneLab-Open/issues/new?template=feature_request.yml).
- **Translate** UI text or tutorials. The labs are written in Chinese, and English versions are very welcome.
- **Improve explanations** in the tutorials, or add a test for behavior that is not covered yet.

For questions, open a blank issue. The maintainer will label it. For security problems, follow [SECURITY.md](SECURITY.md) instead of opening a public issue.

## Scope

In scope: simulation, visualisation, control-theory teaching, tests, documentation and translations.

Out of scope: flight-controller firmware, instructions for real flights, agricultural spraying procedures, and anything that presents simulated numbers as measured. Pull requests in these areas will be closed.

## Development setup

You need Python 3.13 and, for the browser lab, Node.js 24. From the repository root:

```bash
python3.13 -m venv Palm-Quad/.venv          # Windows: py -3.13 -m venv Palm-Quad\.venv
Palm-Quad/.venv/bin/python -m pip install -r Palm-Quad/simulation/lab/requirements.txt
```

On Windows, replace `Palm-Quad/.venv/bin/python` with `Palm-Quad\.venv\Scripts\python.exe` here and below.

Before you open a pull request, run these from the repository root and make sure all of them pass:

```bash
python tools/privacy_scan.py --range origin/main..HEAD
Palm-Quad/.venv/bin/python tools/run_checks.py
cd Palm-Quad/simulation/flight
npm ci --ignore-scripts
npm run build
node test_physics.mjs
npm test
```

Notes:

- `run_checks.py` skips eight lab tests that need solver data not shipped with the repository. CI does the same. If you change code those tests cover, say so in the PR.
- Some `verify_*.py` scripts regenerate the screenshots, and the build rewrites `NOTICE.txt`. Check `git status` and do not commit files you did not mean to change.
- If you change a bundled flight-lab source (`app.js`, `physics.js`, `world.js`, `telemetry.js`), commit the rebuilt `flight.bundle.js` too. CI checks that it matches. `style.css` is loaded separately and needs no rebuild.

## Pull requests

1. Fork the repository and create a branch from `main`.
2. Keep each pull request focused on one change.
3. Add or update tests for behavior changes. Physics and control changes need a check that would fail without your change.
4. Update the module README for user-visible changes. If you change `README.md`, update `README.zh-CN.md` too, or say in the PR that a translation is still needed. If you add, rename or remove interface text that [docs/ui-glossary.md](docs/ui-glossary.md) lists, update the glossary in the same PR.
5. Fill in the pull request template.

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/), for example `fix(flight): stop drift after landing` or `docs: translate the PID tutorial`.

### Privacy

This repository is public. Before committing, remove personal paths (`C:\Users\<you>\...`), e-mail addresses, real locations and flight records. `tools/privacy_scan.py` catches common cases. To keep your own e-mail private, use your [GitHub noreply address](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address) for commits.

### Third-party code and assets

New dependencies or assets must have a license compatible with MIT. Record the source, version and license next to them, like the existing [Bitcraze mesh provenance](Palm-Quad/simulation/lab/assets/parts_3d/README.md). Do not add GPL code.

## How contributions are merged

The maintainer develops in a private upstream repository and publishes this repository from it. Pull requests are reviewed and merged here. The maintainer then chooses which merged changes to port back to the upstream by hand, so that later releases keep them. Your authorship is kept in this repository's history.

By contributing, you agree that your contribution is licensed under the [MIT License](LICENSE).

AI coding assistants should read [AGENTS.md](AGENTS.md).

---

## 简体中文

感谢参与！DroneLab 是教学项目，讲解清楚和代码正确同样重要。

**可以帮忙的方向**：用[问题模板](https://github.com/qi7777777777777-cyber/DroneLab-Open/issues/new?template=bug_report.yml)报告错误；用[建议模板](https://github.com/qi7777777777777-cyber/DroneLab-Open/issues/new?template=feature_request.yml)提出新实验；翻译界面或教程；改进讲解或补充测试。有疑问直接开一个空白 issue，维护者会加标签。安全问题请按 [SECURITY.md](SECURITY.md#简体中文) 私下报告。

**范围**：欢迎仿真、可视化、控制原理教学、测试、文档和翻译。不接收飞控固件、真实飞行或植保作业指导，也不接收把仿真数值当作实测的内容。

**提交前**：按[上方命令](#development-setup)运行隐私扫描、`tools/run_checks.py` 和飞行模块测试，全部通过后再提 PR。`run_checks.py` 会跳过 8 个需要求解器数据的测试（数据不随仓库分发），CI 也一样；如果你改了这些测试覆盖的代码，请在 PR 里说明。部分 `verify_*.py` 会重新生成截图，构建会改写 `NOTICE.txt` 的换行符，请用 `git status` 检查，不要提交无关改动。改了参与打包的飞行模块源码（`app.js`、`physics.js`、`world.js`、`telemetry.js`）时，要一起提交重新构建的 `flight.bundle.js`；`style.css` 单独加载，不需要重建。

**PR 要求**：一个 PR 只做一件事；行为变化要配测试；界面可见的改动要更新对应说明；改了 `README.md` 也要同步 `README.zh-CN.md`，或在 PR 里注明还缺翻译；增删或改名了[界面术语对照表](docs/ui-glossary.md)里收录的界面文字，要在同一个 PR 里更新对照表。提交信息使用 Conventional Commits 格式。

**第三方代码和素材**：新增依赖或素材的许可必须与 MIT 兼容，并在旁边记录来源、版本和许可，参考现有的 [Bitcraze 网格来源记录](Palm-Quad/simulation/lab/assets/parts_3d/README.md)。不接收 GPL 代码。

**隐私**：仓库是公开的。提交前删掉个人路径、邮箱、真实位置和飞行记录。建议使用 GitHub noreply 邮箱提交。

**合并方式**：维护者在私有主仓库开发，本仓库由它单向发布。PR 在本仓库审核合并，维护者再从中挑选有价值的改动人工移植回主仓库，以便后续版本保留。你的作者信息保留在本仓库的历史中。贡献即表示同意以 [MIT 许可证](LICENSE)授权。

使用 AI 编程助手时，请让它先读 [AGENTS.md](AGENTS.md)。
