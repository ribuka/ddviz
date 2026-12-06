"""Tests of the smoke test's check that the exe has the large table's files (``packaging/smoke.py``)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType

import pytest

PACKAGING = Path(__file__).resolve().parents[1] / "packaging"
_FILES = ("large_table.js", "large_table.css", "column_index.js")


@pytest.fixture
def smoke(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Import ``packaging/smoke.py``, which is not in a package."""
    monkeypatch.syspath_prepend(str(PACKAGING))
    monkeypatch.delitem(sys.modules, "smoke", raising=False)
    import smoke

    return smoke


@pytest.fixture
def static(tmp_path: Path) -> Path:
    """Make an installed package's folder of the script and stylesheet."""
    folder = tmp_path / "static"
    folder.mkdir()
    for name in _FILES:
        (folder / name).write_bytes(f"/* {name} */\n".encode())
    return folder


@pytest.fixture
def dist(tmp_path: Path, static: Path) -> Path:
    """Make a built folder with copies of the files and awesome_datatable's template."""
    folder = tmp_path / "ddviz"
    copies = folder / "_internal" / "awesome_datatable_large" / "static"
    copies.mkdir(parents=True)
    for name in _FILES:
        (copies / name).write_bytes((static / name).read_bytes())
    template = folder / "_internal" / "awesome_datatable" / "templates" / "datatable" / "macros.html"
    template.parent.mkdir(parents=True)
    template.write_text("{% macro table() %}{% endmacro %}\n", encoding="utf-8")
    return folder


def test_the_check_passes_with_every_file(smoke: ModuleType, dist: Path, static: Path) -> None:
    """A folder with the three files, byte for byte, and the template passes."""
    smoke.check_large_table_assets(dist, static)


@pytest.mark.parametrize("name", _FILES)
def test_the_check_fails_without_a_file(
    smoke: ModuleType, dist: Path, static: Path, name: str
) -> None:
    """A missing file fails the check, naming it."""
    (dist / "_internal" / "awesome_datatable_large" / "static" / name).unlink()
    with pytest.raises(RuntimeError, match=f"missing or changed: .*{name}"):
        smoke.check_large_table_assets(dist, static)


def test_the_check_fails_on_a_changed_file(smoke: ModuleType, dist: Path, static: Path) -> None:
    """A file whose bytes differ from the installed package's fails the check."""
    (dist / "_internal" / "awesome_datatable_large" / "static" / "large_table.css").write_bytes(b"")
    with pytest.raises(RuntimeError, match="large_table.css"):
        smoke.check_large_table_assets(dist, static)


def test_the_check_fails_without_the_template(smoke: ModuleType, dist: Path, static: Path) -> None:
    """A missing template of awesome_datatable fails the check."""
    (dist / "_internal" / "awesome_datatable" / "templates" / "datatable" / "macros.html").unlink()
    with pytest.raises(RuntimeError, match="macros.html"):
        smoke.check_large_table_assets(dist, static)


def test_the_check_compares_with_the_installed_package_by_default(
    smoke: ModuleType, dist: Path
) -> None:
    """Without a folder given, the files are compared with the installed package's, not just found."""
    with pytest.raises(RuntimeError, match="large_table.js"):
        smoke.check_large_table_assets(dist)
