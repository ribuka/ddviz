"""Tests of ``packaging/excluded_packages.py``: the distributions that both exes leave out.

Run as part of the normal test suite; it reads the distributions installed in
the environment, the ones the build bundles from.
"""

from __future__ import annotations

import importlib.metadata
import sys
from pathlib import Path
from types import ModuleType

import pytest

PACKAGING = Path(__file__).resolve().parents[1] / "packaging"


@pytest.fixture
def excluded(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Import ``packaging/excluded_packages.py``, which is not in a package."""
    monkeypatch.syspath_prepend(str(PACKAGING))
    monkeypatch.delitem(sys.modules, "excluded_packages", raising=False)
    import excluded_packages

    return excluded_packages


def _installed(names: list[str]) -> dict[str, importlib.metadata.Distribution]:
    """Return the installed ones of the distributions, by name."""
    found = {}
    for name in names:
        try:
            found[name] = importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:
            continue
    return found


def _top_level(dist: importlib.metadata.Distribution) -> set[str]:
    """Return the top-level modules of a distribution, read from its RECORD."""
    files = dist.files or ()
    tops = {f.parts[0] for f in files if len(f.parts) > 1 or f.suffix in {".py", ".pyd", ".so"}}
    return {
        top.split(".")[0]
        for top in tops
        if top != ".." and top != "__pycache__" and not top.endswith(".dist-info")
    }


def test_each_installed_excluded_distribution_lists_all_its_top_level_modules(excluded: ModuleType) -> None:
    """Each installed distribution lists every top-level module of its RECORD: one left in still bundles it.

    The environment decides which are installed: colorama only on Windows,
    setuptools with the build group (PyInstaller's). A distribution that is
    not installed cannot be bundled; the Exe job's smoke check
    (``check_excluded``) covers the build's environment. pytest, which runs
    this, is always installed.
    """
    installed = _installed(list(excluded.EXCLUDED))
    assert "pytest" in installed
    found = {name: _top_level(dist) for name, dist in installed.items()}
    assert found == {name: set(excluded.EXCLUDED[name]) for name in installed}


def test_the_excludes_are_the_modules_of_all_the_distributions(excluded: ModuleType) -> None:
    """EXCLUDES, which ddviz.spec reads, has each module of every distribution, once."""
    for name, modules in excluded.EXCLUDED.items():
        assert set(modules) <= set(excluded.EXCLUDES), name
    assert len(excluded.EXCLUDES) == len(set(excluded.EXCLUDES))


def test_tzdata_and_the_used_distributions_stay(excluded: ModuleType) -> None:
    """The used distributions stay: tzdata (time zones on Windows, #567), opentelemetry-api (fastapi), pyinstaller."""
    assert not {"tzdata", "opentelemetry-api", "pyinstaller"} & set(excluded.EXCLUDED)
    assert not {"tzdata", "opentelemetry", "PyInstaller", "pyi_splash"} & set(excluded.EXCLUDES)
