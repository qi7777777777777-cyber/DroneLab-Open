#!/usr/bin/env python3
"""Scan the repository for personal data before it is pushed.

Run from the repository root:

    python tools/privacy_scan.py                         # tracked files in the working tree
    python tools/privacy_scan.py --staged                # also the staged versions
    python tools/privacy_scan.py --range origin/main..HEAD
        # also every line added by each commit in the range, the commit
        # messages and the author/committer e-mails

Findings print file, line and category only. Matched values are never
printed, so the output is safe to show in public CI logs.
Exit code 0 means no finding, 1 means at least one finding.

The patterns are deliberately generic: this file is public, so it must not
contain any real personal string it is meant to catch. A zero result is
supporting evidence, not proof. Review diffs by hand as well.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys

OCTET = r"(?:25[0-5]|2[0-4]\d|1?\d?\d)"
PATTERNS = {
    "email": re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}", re.I),
    "secret": re.compile(
        r"gh[pousr]_\w{24,}|github_pat_\w+|sk-[\w-]{20,}|AKIA[A-Z0-9]{16}|AIza[\w-]{30,}"
        r"|BEGIN [A-Z ]*PRIVATE KEY|xox[baprs]-\w+|https?://[^/\s:@]+:[^/\s@]+@"
    ),
    # Any absolute Windows path, except documentation placeholders such as C:\Users\<you>.
    "windows_path": re.compile(r"(?<![\w/])[a-z]:[\\/]+(?![\\/]|<)[^\s\\/<>\"'`|*?]+", re.I),
    "unix_home": re.compile(r"(?<![\w.])/(?:home|users|root)/(?!<)[\w.-]+", re.I),
    "phone_or_id": re.compile(r"(?<![\d.])1[3-9]\d{9}(?![\d.])|(?<![\d.])\d{17}[\dX](?![\d.])", re.I),
    "private_ip": re.compile(
        rf"(?<![\d.])(?:192\.168|10\.{OCTET}|172\.(?:1[6-9]|2\d|3[01]))\.{OCTET}\.{OCTET}(?![\d.])"
    ),
}

# Upstream files that legitimately contain third-party e-mail addresses.
EMAIL_ALLOWED_FILES = re.compile(
    r"^Palm-Quad/simulation/flight/(?:NOTICE\.txt|package-lock\.json|flight\.bundle\.js)$"
    r"|^Palm-Quad/simulation/lab/assets/parts_3d/third_party/"
)
# Addresses that may appear anywhere.
EMAIL_ALLOWED_VALUES = re.compile(
    r"@users\.noreply\.github\.com$|^noreply@github\.com$|^noreply@anthropic\.com$|@example\.(?:com|org)$",
    re.I,
)
NOREPLY = re.compile(r"@users\.noreply\.github\.com$|^noreply@github\.com$", re.I)
BINARY_EXT = (".png", ".jpg", ".jpeg", ".gif", ".mesh", ".stl", ".dae", ".ico", ".zip", ".h5", ".pdf")


def git(*args: str) -> str:
    out = subprocess.run(["git", "-c", "core.quotepath=false", *args], check=True, capture_output=True)
    return out.stdout.decode("utf-8", errors="replace")


def scan_text(label: str, path: str, lines) -> list[str]:
    findings = []
    for no, line in lines:
        for kind, pattern in PATTERNS.items():
            for match in pattern.finditer(line):
                if kind == "email" and (
                    EMAIL_ALLOWED_VALUES.search(match.group(0)) or EMAIL_ALLOWED_FILES.search(path)
                ):
                    continue
                if kind.endswith(("_path", "_home")) and re.match(r"[\\/]+<", line[match.end():]):
                    continue  # documentation placeholder such as C:\Users\<you>\...
                findings.append(f"{label}{path}:{no}: {kind}")
                break
    return findings


def is_binary(path: str) -> bool:
    return path.lower().endswith(BINARY_EXT)


def scan_worktree(unscanned: list[str]) -> list[str]:
    findings = []
    for path in filter(None, git("ls-files", "-z").split("\0")):
        if is_binary(path):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except UnicodeDecodeError:
            unscanned.append(path)
            continue
        except FileNotFoundError:
            continue
        findings += scan_text("", path, enumerate(text.splitlines(), 1))
    return findings


def scan_staged() -> list[str]:
    findings = []
    for path in filter(None, git("diff", "--cached", "--name-only", "--diff-filter=AM", "-z").split("\0")):
        if is_binary(path):
            continue
        text = git("show", f":{path}")
        findings += scan_text("staged ", path, enumerate(text.splitlines(), 1))
    return findings


def scan_range(rev_range: str, warnings: list[str] | None = None) -> list[str]:
    findings = []
    email_out = findings if warnings is None else warnings
    for sha in git("rev-list", "--reverse", rev_range).split():
        short = sha[:10]
        meta = git("show", "-s", "--format=%ae%x00%ce%x00%B", sha).split("\0", 2)
        author, committer, message = meta[0], meta[1], meta[2]
        if not NOREPLY.search(committer):
            email_out.append(f"commit {short}: committer e-mail is not a GitHub noreply address")
        if not NOREPLY.search(author):
            email_out.append(f"commit {short}: author e-mail is not a GitHub noreply address")
        findings += scan_text(f"commit {short} ", "message", enumerate(message.splitlines(), 1))
        # Lines added by this commit, with their line numbers in the new file.
        path, line_no = None, 0
        for row in git("show", "--format=", "-U0", "--no-color", "--no-ext-diff", sha).splitlines():
            if row.startswith("+++ "):
                path = row[6:] if row.startswith("+++ b/") else None
            elif row.startswith("@@"):
                m = re.search(r"\+(\d+)", row)
                line_no = int(m.group(1)) if m else 0
            elif row.startswith("+") and path and not is_binary(path):
                findings += scan_text(f"commit {short} ", path, [(line_no, row[1:])])
                line_no += 1
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--staged", action="store_true", help="also scan staged file versions")
    parser.add_argument("--range", help="also scan added lines, messages and e-mails of commits in this range")
    parser.add_argument("--commits", action="store_true", help="shortcut for --range HEAD (whole history)")
    parser.add_argument("--emails", choices=("strict", "warn"), default="strict",
                        help="treat non-noreply commit e-mails as findings (strict) or warnings (warn, for external PRs)")
    args = parser.parse_args()

    unscanned: list[str] = []
    findings = scan_worktree(unscanned)
    if args.staged:
        findings += scan_staged()
    rev_range = args.range or ("HEAD" if args.commits else None)
    warnings: list[str] = []
    if rev_range:
        findings += scan_range(rev_range, warnings if args.emails == "warn" else None)

    for item in findings:
        print(item)
    for item in warnings:
        print(f"warning: {item}")
    for path in unscanned:
        print(f"not scanned (not UTF-8 text, review by hand): {path}")
    print(f"privacy scan: {len(findings)} finding(s), {len(unscanned)} file(s) not scanned")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
