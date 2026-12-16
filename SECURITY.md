# Security Policy

**English** · [简体中文](#简体中文)

## Supported versions

DroneLab has no versioned releases yet. Only the latest commit on `main` receives fixes.

## What counts as a security issue

DroneLab runs offline, so the main risks are:

- A browser lab making network requests, requesting device permissions or running code from a loaded file. The CSV import in the flight lab should only ever parse data.
- A dependency with a known vulnerability that affects how the labs are used.
- Personal data, credentials or private paths that were committed to this repository by mistake.

Inaccurate physics or control results are bugs, not security issues. Please report them with the normal [bug report form](https://github.com/qi7777777777777-cyber/DroneLab-Open/issues/new?template=bug_report.yml).

## How to report

Please **do not open a public issue**. Use GitHub's private reporting instead:

1. Go to the repository's [Security tab](https://github.com/qi7777777777777-cyber/DroneLab-Open/security).
2. Click **Report a vulnerability**.
3. Describe the problem, how to reproduce it and the affected files or versions.

The project has a single maintainer. You can expect an acknowledgement within 14 days. Fixes are made on a best-effort basis. You will be credited in the fix unless you ask not to be.

If you find personal data in the repository, report it the same way. Please do not copy the data into the report. The file path and line number are enough.

---

## 简体中文

本项目尚无版本发布，只有 `main` 最新提交会得到修复。

**属于安全问题的情况**：浏览器实验发出网络请求、申请设备权限或执行导入文件中的代码；依赖库存在影响本项目使用的已知漏洞；仓库中误提交了个人信息、凭据或私人路径。仿真结果不准确属于普通错误，请用[问题模板](https://github.com/qi7777777777777-cyber/DroneLab-Open/issues/new?template=bug_report.yml)报告。

**报告方式**：请**不要公开提 issue**。进入仓库的 [Security 页面](https://github.com/qi7777777777777-cyber/DroneLab-Open/security)，点击 **Report a vulnerability** 私下提交，说明问题、复现方法和涉及的文件。

本项目只有一位维护者，一般会在 14 天内回复，修复尽力而为。修复时会致谢报告者，除非你要求匿名。发现个人信息泄露时也请用同样方式报告，只需提供文件路径和行号，不要把信息本身抄进报告。
