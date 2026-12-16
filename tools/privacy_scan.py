#!/usr/bin/env python3
"""Scan the repository for personal data before it is pushed.

Run from the repository root (any Python 3.10+, standard library only):

    python tools/privacy_scan.py                          # tracked files in the working tree
    python tools/privacy_scan.py --staged                 # also the staged file versions
    python tools/privacy_scan.py --range origin/main..HEAD
        # also, for every commit in the range: each added or changed file as
        # stored in that commit, the commit message and the author/committer e-mails
    python tools/privacy_scan.py --list-skipped           # list files skipped as binary

Findings print a location and a category only. Matched values are never
printed, and a file name that itself matches a rule is replaced by a short
hash, so the output is safe for public CI logs.
Exit code 0 means no finding, 1 means at least one finding.

The patterns are deliberately generic: this file is public, so it must not
contain any real personal string it is meant to catch. A zero result is
supporting evidence, not proof. Review diffs by hand as well.
Regression tests: python tools/test_privacy_scan.py
"""
from __future__ import annotations

import argparse
import hashlib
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
    # Any absolute Windows path (also inside file:/// URIs), except placeholders such as C:\Users\<you>.
    "windows_path": re.compile(r"(?<!\w)[a-z]:[\\/]+(?![\\/]|<)[^\s\\/<>\"'`|*?]+", re.I),
    "unix_home": re.compile(r"(?<![\w.])/(?:home|users|root)/(?!<)[\w.-]+", re.I),
    "phone_or_id": re.compile(r"(?<![\d.])1[3-9]\d{9}(?!\.?\d)|(?<![\d.])\d{17}[\dX](?!\.?\d)", re.I),
    "private_ip": re.compile(
        rf"(?<![\d.])(?:192\.168|10\.{OCTET}|172\.(?:1[6-9]|2\d|3[01]))\.{OCTET}\.{OCTET}(?!\.?\d)"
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
BINARY_EXT = (".png", ".jpg", ".jpeg", ".gif", ".mesh", ".stl", ".ico", ".zip", ".h5", ".pdf")


class Report:
    def __init__(self) -> None:
        self.findings: list[str] = []
        self.warnings: list[str] = []
        self.skipped: set[str] = set()
        self.undecodable: set[str] = set()
        self.scanned = 0


def git_bytes(*args: str) -> bytes:
    return subprocess.run(["git", "-c", "core.quotepath=false", *args], check=True, capture_output=True).stdout


def git(*args: str) -> str:
    return git_bytes(*args).decode("utf-8", errors="replace")


def hits(text: str, path: str):
    """Yield the categories that match one line of text."""
    for kind, pattern in PATTERNS.items():
        for match in pattern.finditer(text):
            if kind == "email" and (EMAIL_ALLOWED_VALUES.search(match.group(0)) or EMAIL_ALLOWED_FILES.search(path)):
                continue
            if kind.endswith(("_path", "_home")) and re.match(r"[\\/]+<", text[match.end():]):
                continue  # documentation placeholder such as C:\Users\<you>\...
            yield kind
            break


def shown(path: str) -> str:
    """Return the path for output, or a short hash if the path itself is sensitive."""
    if any(True for _ in hits(path, "")):
        return "[path " + hashlib.sha256(path.encode()).hexdigest()[:10] + "]"
    return path


def scan_blob(report: Report, label: str, path: str, data: bytes) -> None:
    for kind in hits(path, ""):
        report.findings.append(f"{label}{shown(path)}: file name: {kind}")
    if path.lower().endswith(BINARY_EXT):
        report.skipped.add(path)
        return
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        report.undecodable.add(path)
        return
    report.scanned += 1
    for no, line in enumerate(text.splitlines(), 1):
        for kind in hits(line, path):
            report.findings.append(f"{label}{shown(path)}:{no}: {kind}")


def scan_worktree(report: Report) -> None:
    for path in filter(None, git("ls-files", "-z").split("\0")):
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except (FileNotFoundError, IsADirectoryError):
            continue
        scan_blob(report, "", path, data)


def changed_paths(*diff_args: str) -> list[str]:
    # --no-renames reports renames and copies as plain additions, so nothing is missed.
    out = git("diff", "--name-only", "--no-renames", "--diff-filter=ACMRT", "-z", *diff_args)
    return [p for p in out.split("\0") if p]


def scan_staged(report: Report) -> None:
    for path in changed_paths("--cached"):
        scan_blob(report, "staged ", path, git_bytes("show", f":{path}"))


def scan_range(report: Report, rev_range: str, emails: str) -> None:
    email_out = report.findings if emails == "strict" else report.warnings
    for sha in git("rev-list", "--reverse", rev_range).split():
        short = sha[:10]
        author, committer, message = git("show", "-s", "--format=%ae%x00%ce%x00%B", sha).split("\0", 2)
        if not NOREPLY.search(committer):
            email_out.append(f"commit {short}: committer e-mail is not a GitHub noreply address")
        if not NOREPLY.search(author):
            email_out.append(f"commit {short}: author e-mail is not a GitHub noreply address")
        for no, line in enumerate(message.splitlines(), 1):
            for kind in hits(line, ""):
                report.findings.append(f"commit {short} message:{no}: {kind}")
        parents = git("rev-list", "--parents", "-n", "1", sha).split()[1:]
        # Compare with the first parent; a root commit contributes every file it contains.
        base = parents[0] if parents else None
        paths = changed_paths(base, sha) if base else [
            p for p in git("ls-tree", "-r", "--name-only", "-z", sha).split("\0") if p
        ]
        for path in paths:
            scan_blob(report, f"commit {short} ", path, git_bytes("show", f"{sha}:{path}"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--staged", action="store_true", help="also scan staged file versions")
    parser.add_argument("--range", help="also scan each commit in this range (files, message, e-mails)")
    parser.add_argument("--commits", action="store_true", help="shortcut for --range HEAD (whole history)")
    parser.add_argument("--emails", choices=("strict", "warn"), default="strict",
                        help="non-noreply commit e-mails are findings (strict) or warnings (warn, for external PRs)")
    parser.add_argument("--list-skipped", action="store_true", help="list files skipped as binary")
    args = parser.parse_args(argv)

    report = Report()
    scan_worktree(report)
    if args.staged:
        scan_staged(report)
    rev_range = args.range or ("HEAD" if args.commits else None)
    if rev_range:
        scan_range(report, rev_range, args.emails)

    for item in report.findings:
        print(item)
    for item in report.warnings:
        print(f"warning: {item}")
    for path in sorted(report.undecodable):
        print(f"not scanned (not UTF-8 text, review by hand): {shown(path)}")
    if args.list_skipped:
        for path in sorted(report.skipped):
            print(f"skipped as binary: {shown(path)}")
    print(
        f"privacy scan: {len(report.findings)} finding(s); {report.scanned} text file version(s) scanned, "
        f"{len(report.skipped)} binary file(s) skipped (--list-skipped), "
        f"{len(report.undecodable)} not decodable"
    )
    return 1 if report.findings else 0


if __name__ == "__main__":
    sys.exit(main())
