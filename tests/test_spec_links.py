"""The references to the spec point to files that exist (`docs/spec/README.md`).

The spec is split into one file per area under `docs/spec/`: a reference
`docs/spec/<name>.md` anywhere in the repository must name one of them, and
no reference to the old single file is left. Whether the quoted section is in
that file is not checked: the quotes are written in too many ways.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "docs" / "spec"
# Built from parts so that this file holds neither pattern itself.
OLD = re.compile(re.escape("docs/spec" + ".md"))
LINK = re.compile(r"docs/spec/([A-Za-z0-9_.-]+\.md)")


def _tracked_texts() -> list[tuple[str, str]]:
    """Path and text of each tracked file that reads as UTF-8, but this one."""
    names = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
    ).stdout.decode("utf-8").split("\0")
    me = Path(__file__).resolve().relative_to(ROOT).as_posix()
    texts = []
    for name in names:
        path = ROOT / name
        if not name or name == me or not path.is_file():
            continue
        try:
            texts.append((name, path.read_bytes().decode("utf-8")))
        except UnicodeDecodeError:
            continue
    return texts


def _lines_with(pattern: re.Pattern[str], text: str) -> list[tuple[int, str]]:
    """Line number (from 1) and match of each match of `pattern` in `text`."""
    return [
        (text.count("\n", 0, match.start()) + 1, match.group(0))
        for match in pattern.finditer(text)
    ]


def _missing_files(text: str, spec: Path) -> list[tuple[int, str]]:
    """Line number and reference of each `docs/spec/<name>.md` not in `spec`."""
    return [
        (text.count("\n", 0, match.start()) + 1, match.group(0))
        for match in LINK.finditer(text)
        if not (spec / match.group(1)).is_file()
    ]


def test_every_spec_reference_names_a_file_that_exists() -> None:
    """A `docs/spec/<name>.md` reference in any tracked file names a file there."""
    broken = [
        f"{name}:{line}: {ref}"
        for name, text in _tracked_texts()
        for line, ref in _missing_files(text, SPEC)
    ]
    assert broken == []


def test_no_reference_to_the_old_single_spec_file_is_left() -> None:
    """The spec is no longer one file: nothing refers to it by that name."""
    left = [
        f"{name}:{line}"
        for name, text in _tracked_texts()
        for line, _ in _lines_with(OLD, text)
    ]
    assert left == []


def test_a_reference_to_a_missing_spec_file_is_reported(tmp_path: Path) -> None:
    """Only the reference whose file is absent is reported, with its line."""
    (tmp_path / "ui.md").write_text("# UI\n", encoding="utf-8")
    text = (
        "See `docs/spec/ui.md`, \"画面の言語\".\n"
        "The folder `docs/spec/` and `docs/spec/README` are not files.\n"
        "Gone: docs/spec/nothing.md\n"
    )
    assert _missing_files(text, tmp_path) == [(3, "docs/spec/nothing.md")]


def test_the_old_name_is_found_on_its_line() -> None:
    """The old file's name is found wherever it is on a line."""
    old = "docs/spec" + ".md"
    text = f"first\n(`{old}`, \"x\") and {old}\n"
    assert _lines_with(OLD, text) == [(2, old), (2, old)]
