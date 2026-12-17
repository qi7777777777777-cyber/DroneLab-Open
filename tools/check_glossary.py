"""Check that every term in docs/ui-glossary.md still appears in the lab source.

Run from the repository root (any Python 3.10+, standard library only):

    python tools/check_glossary.py

The first column of each glossary table must be a verbatim substring of the
interface source for that section. A term that no longer appears means the
interface text changed and the glossary needs an update. The check also fails
when one Chinese term has two different English translations.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GLOSSARY = ROOT / "docs" / "ui-glossary.md"

# Section heading prefix -> source files whose text the terms must appear in.
SOURCES = {
    "1.": ["Palm-Quad/simulation/flight/index.html", "Palm-Quad/simulation/flight/*.js"],
    "2.": ["AgriDrone/lab/index.html"],
    "3.": ["Palm-Quad/simulation/lab/**/*.py"],
}
# Generated, test and verification files are not interface source.
EXCLUDE = re.compile(r"(^|/)(flight\.bundle\.js|bundle\.mjs|test_[^/]*|verify[^/]*|browser_check\.mjs)$")


def source_text(patterns: list[str]) -> str:
    parts = []
    for pattern in patterns:
        for path in sorted(ROOT.glob(pattern)):
            rel = path.relative_to(ROOT).as_posix()
            if path.is_file() and not EXCLUDE.search(rel):
                parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts)


def table_rows(section: str) -> list[list[str]]:
    """Data rows of every table in a section; a header is the row above a separator."""
    lines = section.splitlines()
    separator = re.compile(r"\|\s*:?-+")
    rows = []
    for i, line in enumerate(lines):
        if not line.startswith("|") or separator.match(line):
            continue
        if i + 1 < len(lines) and separator.match(lines[i + 1]):
            continue  # table header
        rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
    return rows


def main() -> int:
    text = GLOSSARY.read_text(encoding="utf-8")
    sections = re.split(r"^## ", text, flags=re.M)[1:]
    problems: list[str] = []
    english: dict[str, set[str]] = {}
    checked = 0
    for section in sections:
        heading = section.splitlines()[0]
        key = next((k for k in SOURCES if heading.startswith(k)), None)
        if key is None:
            problems.append(f"no source mapping for section '{heading}'")
            continue
        source = source_text(SOURCES[key])
        if not source:
            problems.append(f"no source files found for section '{heading}'")
            continue
        for cells in table_rows(section):
            if len(cells) < 2:
                continue
            term = cells[0].strip("`「」 ")
            checked += 1
            if not term:
                problems.append(f"{heading}: empty term in row {cells}")
                continue
            english.setdefault(term, set()).add(cells[1])
            if term not in source:
                problems.append(f"{heading}: '{term}' not found in source")
    for term, translations in english.items():
        if len(translations) > 1:
            problems.append(f"'{term}' has different translations: {sorted(translations)}")
    for problem in problems:
        print(problem)
    print(f"glossary check: {checked} term(s), {len(problems)} problem(s)")
    return 1 if problems or checked == 0 else 0


if __name__ == "__main__":
    sys.exit(main())
