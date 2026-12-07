"""Tests of the .NET Standard support files bundled for .NET Framework 4.6.2 (``packaging/netfx``).

The smoke test's check that the built exe has them is tested here too
(``packaging/smoke.py``, `check_layout`).
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from types import ModuleType

import pytest

PACKAGING = Path(__file__).resolve().parents[1] / "packaging"
NETFX = PACKAGING / "netfx"

# The files of build/net461/lib in the nupkg of NETStandard.Library.NETFramework
# 2.0.0-preview2-25405-01: the SHA-256 of the lines
# "<name> <SHA-256 of the file>\n", sorted by name (code point order).
_N_DLLS = 96
_SET_SHA256 = "4bebb1709f1a0b7b9d5737bf3d0d6aa080b3fa1b4d244fa4521f4dac2907985c"
_NOTICES = (
    "LICENSE-WebView2-SDK.txt",
    "LICENSE-NETStandard.txt",
    "THIRD-PARTY-NOTICES-NETStandard.txt",
    "NOTICE.txt",
)


def _set_digest(folder: Path) -> str:
    """Return the SHA-256 of the names and SHA-256s of the DLLs in `folder`.

    The lines are sorted by name as a string: paths sort without case on
    Windows and with it elsewhere.
    """
    lines = "".join(
        f"{p.name} {hashlib.sha256(p.read_bytes()).hexdigest()}\n"
        for p in sorted(folder.glob("*.dll"), key=lambda p: p.name)
    )
    return hashlib.sha256(lines.encode()).hexdigest()


def test_the_support_files_are_the_ones_in_the_nupkg() -> None:
    """The 96 DLLs are byte for byte the nupkg's."""
    assert len(list(NETFX.glob("*.dll"))) == _N_DLLS
    assert _set_digest(NETFX) == _SET_SHA256


# --- the smoke test's check of the built folder


@pytest.fixture
def smoke(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Import ``packaging/smoke.py``, which is not in a package."""
    monkeypatch.syspath_prepend(str(PACKAGING))
    monkeypatch.delitem(sys.modules, "smoke", raising=False)
    import smoke

    return smoke


@pytest.fixture
def netfx(tmp_path: Path) -> Path:
    """Make a folder of two support files."""
    folder = tmp_path / "netfx"
    folder.mkdir()
    (folder / "netstandard.dll").write_bytes(b"MZ netstandard")
    (folder / "System.ValueTuple.dll").write_bytes(b"MZ ValueTuple")
    return folder


@pytest.fixture
def dist(tmp_path: Path, netfx: Path) -> Path:
    """Make a built folder with the Viewer's exe, the notices and copies of the support files."""
    folder = tmp_path / "ddviz"
    folder.mkdir()
    (folder / "ddviewer.exe").write_bytes(b"MZ")
    runtime = folder / "_internal" / "pythonnet" / "runtime"
    runtime.mkdir(parents=True)
    for dll in netfx.glob("*.dll"):
        (runtime / dll.name).write_bytes(dll.read_bytes())
    for name in _NOTICES:
        (folder / name).write_bytes(b"notice\r\n")
    return folder


def test_the_layout_check_passes_with_the_support_files(
    smoke: ModuleType, dist: Path, netfx: Path
) -> None:
    """A folder with the notices and every support file passes."""
    smoke.check_layout(dist, netfx)


def test_the_layout_check_fails_without_a_support_file(
    smoke: ModuleType, dist: Path, netfx: Path
) -> None:
    """A missing support file fails the check, naming it."""
    (dist / "_internal" / "pythonnet" / "runtime" / "netstandard.dll").unlink()
    with pytest.raises(RuntimeError, match="netstandard.dll"):
        smoke.check_layout(dist, netfx)


def test_the_layout_check_fails_on_a_changed_support_file(
    smoke: ModuleType, dist: Path, netfx: Path
) -> None:
    """A support file whose bytes differ from the repository's fails the check."""
    (dist / "_internal" / "pythonnet" / "runtime" / "System.ValueTuple.dll").write_bytes(b"MZ")
    with pytest.raises(RuntimeError, match="System.ValueTuple.dll"):
        smoke.check_layout(dist, netfx)


def test_the_layout_check_fails_without_support_files_to_check(
    smoke: ModuleType, dist: Path, tmp_path: Path
) -> None:
    """An empty folder of support files fails, so the check cannot pass vacuously."""
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(RuntimeError, match="no .NET Standard support files"):
        smoke.check_layout(dist, empty)


def test_the_layout_check_fails_without_a_notice(
    smoke: ModuleType, dist: Path, netfx: Path
) -> None:
    """A missing notice of the support files fails the check."""
    (dist / "LICENSE-NETStandard.txt").unlink()
    with pytest.raises(RuntimeError, match="LICENSE-NETStandard.txt"):
        smoke.check_layout(dist, netfx)
