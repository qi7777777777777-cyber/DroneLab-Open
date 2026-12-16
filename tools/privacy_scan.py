#!/usr/bin/env python3
"""Scan tracked files (and optionally commit metadata) for private data.

Run from the repository root before every push:

    python tools/privacy_scan.py              # tracked files
    python tools/privacy_scan.py --commits    # also author/committer e-mails

Exit code 0 means no finding, 1 means at least one finding.
The patterns are deliberately generic: this file is public, so it must not
contain any real personal string it is meant to catch.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys

NOREPLY = re.compile(r"@users\.noreply\.github\.com$", re.I)

PATTERNS = {
    "email": re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}"),
    "secret": re.compile(
        r"gh[pousr]_\w{24,}|github_pat_\w+|sk-[\w-]{20,}|AKIA[A-Z0-9]{16}|AIza[\w-]{30,}"
        r"|BEGIN [A-Z ]*PRIVATE KEY|xox[baprs]-\w+|https?://[^/\s:@]+:[^/\s@]+@"
    ),
    "home_path": re.compile(
        r"(?<![\w/])[A-Za-z]:[\\/]+(?:Users|Documents and Settings)[\\/]+[^\\/\s<]+"
        r"|(?<![\w.])/(?:home|Users)/[a-z][\w.-]+/"
    ),
    "desktop_path": re.compile(r"(?<![\w/])[A-Za-z]:[\\/]+Desktop[\\/]"),
    "phone_or_id": re.compile(r"(?<![\d.])1[3-9]\d{9}(?![\d.])|(?<![\d.])\d{17}[\dXx](?![\d.])"),
    "private_ip": re.compile(r"\b(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b"),
}

# Files whose upstream content legitimately contains third-party addresses.
ALLOW_FILES = {
    "email": re.compile(
        r"(^|/)(LICENSE|NOTICE\.txt|package-lock\.json|flight\.bundle\.js)$"
        r"|/third_party/"
    ),
}
# Addresses that may appear anywhere (generic placeholders).
ALLOW_VALUES = re.compile(r"^(?:\S+@example\.(?:com|org)|noreply@anthropic\.com|noreply@github\.com)$|@users\.noreply\.github\.com$", re.I)

BINARY_EXT = (".png", ".jpg", ".jpeg", ".gif", ".mesh", ".stl", ".dae", ".ico", ".zip", ".h5")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout


def scan_files() -> list[str]:
    findings = []
    for path in git("ls-files", "-z").split("\0"):
        if not path or path.lower().endswith(BINARY_EXT):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        for kind, pattern in PATTERNS.items():
            allow = ALLOW_FILES.get(kind)
            if allow and allow.search(path):
                continue
            for no, line in enumerate(lines, 1):
                for match in pattern.finditer(line):
                    value = match.group(0)
                    if kind == "email" and ALLOW_VALUES.search(value):
                        continue
                    findings.append(f"{path}:{no}: {kind}: {value[:60]}")
    return findings


def scan_commits(rev_range: str) -> list[str]:
    findings = []
    log = git("log", "--format=%H%x09%ae%x09%ce", rev_range)
    for row in log.splitlines():
        sha, author, committer = row.split("\t")
        for role, mail in (("author", author), ("committer", committer)):
            if not NOREPLY.search(mail) and mail != "noreply@github.com":
                findings.append(f"commit {sha[:10]}: {role} e-mail is not a GitHub noreply address")
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--commits", action="store_true", help="also check commit e-mails")
    parser.add_argument("--range", default="HEAD", help="git revision range for --commits (default: HEAD)")
    args = parser.parse_args()

    findings = scan_files()
    if args.commits:
        findings += scan_commits(args.range)
    for item in findings:
        print(item)
    print(f"privacy scan: {len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
