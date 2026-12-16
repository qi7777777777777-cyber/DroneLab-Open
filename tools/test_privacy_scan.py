#!/usr/bin/env python3
"""Regression tests for tools/privacy_scan.py.

    python tools/test_privacy_scan.py

Each test builds a throw-away git repository in a temporary directory.
Sensitive-looking samples are assembled at run time so that this file
does not trip the scanner itself.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCANNER = Path(__file__).resolve().with_name("privacy_scan.py")
AT = "@"
MAIL = "real.person" + AT + "mail-host.net"
SECRET = "ghp" + "_" + "a1b2c3d4e5" * 3
WIN_PATH = "C:" + "\\" + "users\\Demo\\file.txt"
NOREPLY = "1+tester" + AT + "users.noreply.github.com"


class ScanTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "tester")
        self.git("config", "user.email", NOREPLY)
        self.git("config", "core.autocrlf", "false")
        self.write("README.md", "clean\n")
        self.commit("init")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def git(self, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True).stdout

    def write(self, name: str, text: str) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as fh:  # newline= in write_text needs 3.10
            fh.write(text)

    def commit(self, message: str, *, email: str = NOREPLY) -> None:
        self.git("add", "-A")
        self.git("-c", f"user.email={email}", "commit", "-q", "--allow-empty", "-m", message)

    def scan(self, *args: str) -> tuple[int, str]:
        env = dict(os.environ, PYTHONUTF8="1")
        out = subprocess.run([sys.executable, "-B", str(SCANNER), *args], cwd=self.repo,
                             capture_output=True, text=True, env=env)
        return out.returncode, out.stdout + out.stderr

    def test_clean_repository_passes(self) -> None:
        code, out = self.scan("--commits")
        self.assertEqual(code, 0, out)

    def test_worktree_hits_without_printing_values(self) -> None:
        self.write("notes.txt", f"{MAIL}\n{SECRET}\n{WIN_PATH}\n")
        self.git("add", "notes.txt")
        code, out = self.scan()
        self.assertEqual(code, 1)
        for kind in ("email", "secret", "windows_path"):
            self.assertIn(kind, out)
        for value in (MAIL, SECRET, "Demo"):
            self.assertNotIn(value, out)

    def test_removed_later_is_caught_in_history(self) -> None:
        self.write("leak.md", "++ heading\n" + SECRET + "\n")
        self.commit("add")
        (self.repo / "leak.md").unlink()
        self.commit("remove")
        self.assertEqual(self.scan()[0], 0)
        code, out = self.scan("--range", "HEAD~2..HEAD")
        self.assertEqual(code, 1, out)
        self.assertIn("leak.md:2: secret", out)

    def test_commit_message_and_emails(self) -> None:
        self.commit("contact " + MAIL)
        code, out = self.scan("--range", "HEAD~1..HEAD")
        self.assertEqual(code, 1)
        self.assertIn("message:1: email", out)
        self.commit("plain", email=MAIL)
        code, out = self.scan("--range", "HEAD~1..HEAD")
        self.assertEqual(code, 1)
        self.assertIn("author e-mail", out)
        code, out = self.scan("--range", "HEAD~1..HEAD", "--emails", "warn")
        self.assertEqual(code, 0, out)
        self.assertIn("warning:", out)

    def test_staged_rename_is_scanned(self) -> None:
        self.write("guide.md", "line one\nline two\nline three\n")
        self.commit("guide")
        self.git("mv", "guide.md", "renamed.md")
        self.write("renamed.md", "line one\nline two\nline three\n" + MAIL + "\n")
        self.git("add", "renamed.md")
        self.write("renamed.md", "line one\nline two\nline three\n")
        self.assertEqual(self.scan()[0], 0)
        code, out = self.scan("--staged")
        self.assertEqual(code, 1, out)
        self.assertIn("staged renamed.md:4: email", out)

    def test_sensitive_file_name_is_flagged_and_hidden(self) -> None:
        self.write(f"docs/{MAIL}.txt", "harmless\n")
        self.commit("odd name")
        code, out = self.scan("--range", "HEAD~1..HEAD")
        self.assertEqual(code, 1)
        self.assertIn("file name: email", out)
        self.assertNotIn(MAIL, out)

    def test_edge_cases(self) -> None:
        self.write("edge.md", "\n".join([
            "placeholder C:" + "\\Users\\<you>\\x and /home/<name>/x",
            "invalid ip 10.999.999.999",
            "uri file:///D" + ":/scratch/path",
            "ip at sentence end 10.1" + ".2.3.",
            "public CI path /home" + "/runner/work",
        ]) + "\n")
        self.git("add", "edge.md")
        code, out = self.scan()
        self.assertNotIn("edge.md:1:", out)
        self.assertNotIn("edge.md:2:", out)
        self.assertIn("edge.md:3: windows_path", out)
        self.assertIn("edge.md:4: private_ip", out)
        self.assertIn("edge.md:5: unix_home", out)

    def test_root_commit_is_scanned(self) -> None:
        self.git("checkout", "-q", "--orphan", "other")
        self.git("rm", "-q", "-rf", ".")
        self.write("root.txt", SECRET + "\n")
        self.commit("root")
        code, out = self.scan("--range", "HEAD")
        self.assertEqual(code, 1)
        self.assertIn("root.txt:1: secret", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
