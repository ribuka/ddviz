"""Check the rules of `.agents/docs/` that the names and contents of files show.

Each test lists the files that break its rule, by their paths from the root of
the repository. The files are found on disk, not with `git ls-files`, so that
a local run also finds the files not yet committed.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Folders that hold no file of the repository's own: git, the environment uv
# makes, npm's packages, and the scratch files of agents (`AGENTS.md`).
SKIPPED_FOLDERS = {".git", ".venv", "node_modules", "tmp"}
# Names of modules that anything can go into (`.agents/docs/common/coding.md`).
CATCH_ALL_NAMES = {"utils", "util", "helpers", "helper", "misc"}
NPM_FILES = {"package.json", "package-lock.json"}


def _relative(paths: list[Path]) -> list[str]:
    """Return the paths from the root of the repository, sorted."""
    return sorted(path.relative_to(ROOT).as_posix() for path in paths)


def _is_docstring_only(source: str) -> bool:
    """Return whether a module is empty or holds a single docstring."""
    body = ast.parse(source).body
    if not body:
        return True
    first = body[0]
    return (
        len(body) == 1
        and isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    )


def test_init_files_hold_only_a_docstring() -> None:
    """Every `__init__.py` under `src/` and `tests/` holds a docstring only.

    A name re-exported there would load every module behind it, with its
    dependencies, whenever the package is imported (`.agents/docs/common/python.md`).
    """
    inits = [path for folder in ("src", "tests") for path in (ROOT / folder).rglob("__init__.py")]
    broken = [path for path in inits if not _is_docstring_only(path.read_text(encoding="utf-8"))]
    assert not broken, f"__init__.py with more than a docstring: {_relative(broken)}"


def test_no_module_has_a_catch_all_name() -> None:
    """No `.py` or `.js` file under `src/`, `tests/` or `scripts/` is named like `utils` or `helpers`.

    The name is compared without its suffix and ignoring case, so
    `Utils.py` breaks the rule too.
    """
    modules = [
        path
        for folder in ("src", "tests", "scripts")
        for path in (ROOT / folder).rglob("*")
        if path.suffix in {".py", ".js"} and path.stem.lower() in CATCH_ALL_NAMES
    ]
    assert not modules, f"modules with a catch-all name: {_relative(modules)}"


def test_the_repository_has_no_npm_files() -> None:
    """No `package.json` or `package-lock.json` is in the repository.

    The page uses no build step and no npm dependency (`.agents/docs/js.md`).
    The folders in `SKIPPED_FOLDERS` are not searched.
    """
    found = []
    for folder, subfolders, files in ROOT.walk():
        subfolders[:] = [name for name in subfolders if name not in SKIPPED_FOLDERS]
        found += [folder / name for name in files if name in NPM_FILES]
    assert not found, f"npm files: {_relative(found)}"
