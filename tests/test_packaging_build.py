"""Tests of the check that the distribution folder is not in use before a build."""

from __future__ import annotations

import ctypes
import importlib.util
import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType

import pytest

BUILD = Path(__file__).resolve().parents[1] / "packaging" / "build.py"

_GENERIC_READ = 0x80000000
_FILE_SHARE_READ = 0x1
_OPEN_EXISTING = 3


@pytest.fixture
def build(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load ``packaging/build.py``, which is not in a package, with its folder on the path for its imports.

    Returns
    -------
    ModuleType
        The module.
    """
    monkeypatch.syspath_prepend(str(BUILD.parent))
    spec = importlib.util.spec_from_file_location("ddviz_build", BUILD)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextmanager
def _held_like_a_running_exe(path: Path) -> Generator[None]:
    """Hold ``path`` open and deny writes to others, as a running exe does.

    Parameters
    ----------
    path : Path
        The file to hold.

    Yields
    ------
    None
        While the file is held.
    """
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = ctypes.c_void_p
    handle = kernel32.CreateFileW(
        str(path), _GENERIC_READ, _FILE_SHARE_READ, None, _OPEN_EXISTING, 0, None
    )
    assert handle != ctypes.c_void_p(-1).value, ctypes.get_last_error()
    try:
        yield
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def test_a_missing_folder_has_no_busy_files(build: ModuleType, tmp_path: Path) -> None:
    r"""A first build, with no ``dist\ddviz`` yet, goes on."""
    assert build.busy_files(tmp_path / "ddviz") == []


def test_files_nobody_holds_are_not_busy(build: ModuleType, tmp_path: Path) -> None:
    """Files closed after an earlier build are not busy."""
    (tmp_path / "_internal").mkdir()
    (tmp_path / "ddviz.exe").write_bytes(b"exe")
    (tmp_path / "_internal" / "a.dll").write_bytes(b"dll")
    assert build.busy_files(tmp_path) == []


@pytest.mark.skipif(sys.platform != "win32", reason="share modes are Windows only")
def test_a_file_held_without_write_sharing_is_busy(build: ModuleType, tmp_path: Path) -> None:
    """A DLL that a running exe holds is busy, and the others are not."""
    (tmp_path / "_internal").mkdir()
    held = tmp_path / "_internal" / "a.dll"
    held.write_bytes(b"dll")
    (tmp_path / "ddviz.exe").write_bytes(b"exe")
    with _held_like_a_running_exe(held):
        assert build.busy_files(tmp_path) == [held]


def test_a_busy_folder_stops_the_build_and_names_both_exes(
    build: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """A folder in use stops the build before PyInstaller and asks to close ddviz.exe and ddviewer.exe: either holds it."""
    held = tmp_path / "ddviewer.exe"
    monkeypatch.setattr(build, "busy_files", lambda folder: [held])
    monkeypatch.setattr(build.subprocess, "run", lambda *a, **k: pytest.fail("built"))
    assert build.main() == 1
    error = capsys.readouterr().err
    assert "close ddviz.exe and ddviewer.exe and build again" in error
    assert str(held) in error


def test_the_config_copy_leaves_out_the_local_settings(build: ModuleType, tmp_path: Path) -> None:
    """The distribution's config has the shared settings.toml without the local file, which stays in the source."""
    source = tmp_path / "config"
    source.mkdir()
    (source / "settings.toml").write_text("[cache]\nmax_gb = 1\n", encoding="utf-8")
    (source / "settings.local.toml").write_text("[cache]\nmax_gb = 2\n", encoding="utf-8")
    target = tmp_path / "dist" / "config"
    build.copy_config(source, target)
    assert sorted(p.name for p in target.iterdir()) == ["settings.toml"]
    assert (target / "settings.toml").read_text(encoding="utf-8") == "[cache]\nmax_gb = 1\n"
    assert (source / "settings.local.toml").read_text(encoding="utf-8") == (
        "[cache]\nmax_gb = 2\n"
    )


def test_the_splash_image_is_a_plain_rectangle(build: ModuleType, tmp_path: Path) -> None:
    """The splash's PNG is 360 x 100 px, every pixel #f3f3f3."""
    import struct
    import zlib

    path = tmp_path / "build" / "splash.png"
    build.write_splash_png(path)
    data = path.read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    chunks = {}
    at = 8
    while at < len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        kind = data[at + 4 : at + 8]
        body = data[at + 8 : at + 8 + length]
        (crc,) = struct.unpack(">I", data[at + 8 + length : at + 12 + length])
        assert crc == zlib.crc32(kind + body)
        chunks[kind] = chunks.get(kind, b"") + body
        at += 12 + length
    width, height, depth, colour, *_ = struct.unpack(">IIBBBBB", chunks[b"IHDR"])
    assert (width, height, depth, colour) == (360, 100, 8, 2)  # 8-bit RGB
    row = bytes(1) + bytes([0xF3, 0xF3, 0xF3]) * width  # filter type 0, then pixels
    assert zlib.decompress(chunks[b"IDAT"]) == row * height
