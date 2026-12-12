"""Tests of unblocking the exe's bundled DLLs that carry the Mark of the Web.

The mark is the stream ``<file>:Zone.Identifier``: an alternate data stream
on NTFS, and a file of that name off Windows, so the tests run on both.
"""

from __future__ import annotations

import hashlib
import os
import stat
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from ddviz.desktop import dll_access
from ddviz.desktop.dll_access import (
    UnblockError,
    bundle_dir,
    bundled_dlls,
    failure_message,
    powershell_literal,
    unblock_bundle,
    unblock_dll,
    unblock_or_warn,
)

_MARK = b"[ZoneTransfer]\r\nZoneId=3\r\n"


def _mark(path: Path) -> None:
    """Give a file the Mark of the Web."""
    with open(f"{path}:Zone.Identifier", "wb") as f:
        f.write(_MARK)


def _marked(path: Path) -> bool:
    """Tell whether a file has the Mark of the Web."""
    return os.path.exists(f"{path}:Zone.Identifier")


def _dll(path: Path, marked: bool = True) -> Path:
    """Write a DLL-named file, marked or not."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"MZ" + path.name.encode())
    if marked:
        _mark(path)
    return path


def _sha(path: Path) -> str:
    """Return the SHA-256 of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _denied(stream: str) -> PermissionError:
    """Return the error Windows gives on a mark another process is removing."""
    return PermissionError(13, "Access is denied", stream)


def _reads(*answers: bool | None) -> Callable[[str], bool]:
    """Return a stand-in for ``_has_stream`` that gives the answers in turn.

    None refuses access (`_denied`); the last answer repeats.
    """
    queue = list(answers)

    def has_stream(stream: str) -> bool:
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if answer is None:
            raise _denied(stream)
        return answer

    return has_stream


class _Clock:
    """A clock that moves only when the code under test sleeps."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    """Replace the clock and the sleep of the waits for another process's removal."""
    fake = _Clock()
    monkeypatch.setattr(dll_access, "_clock", fake)
    monkeypatch.setattr(dll_access, "_sleep", fake.sleep)
    return fake


# --- the bundle's folder


def test_bundle_dir_is_meipass_in_the_exe_on_windows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The PyInstaller exe on Windows unblocks its ``sys._MEIPASS``."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert bundle_dir() == tmp_path


def test_bundle_dir_is_none_in_development(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without ``sys.frozen`` nothing is unblocked."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert bundle_dir() is None


def test_bundle_dir_is_none_off_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """A frozen app off Windows has no marks to remove."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert bundle_dir() is None


# --- listing the DLLs


def test_bundled_dlls_finds_dlls_in_subfolders_in_any_case(tmp_path: Path) -> None:
    """``.dll`` and ``.DLL`` in the folder and its subfolders are found, other files are not."""
    dlls = {
        _dll(tmp_path / "a.dll", marked=False),
        _dll(tmp_path / "pythonnet" / "runtime" / "Python.Runtime.DLL", marked=False),
        _dll(tmp_path / "webview" / "lib" / "Microsoft.Web.WebView2.Core.Dll", marked=False),
    }
    (tmp_path / "b.pyd").write_bytes(b"x")
    (tmp_path / "c.dll.txt").write_bytes(b"x")
    (tmp_path / "d.dll").mkdir()
    assert set(bundled_dlls(tmp_path)) == dlls


def test_bundled_dlls_does_not_follow_a_symbolic_link(tmp_path: Path) -> None:
    """A linked folder outside the bundle is not entered, nor a linked DLL taken."""
    root = tmp_path / "bundle"
    outside = _dll(tmp_path / "outside" / "x.dll", marked=False)
    inside = _dll(root / "in.dll", marked=False)
    try:
        os.symlink(outside.parent, root / "linked", target_is_directory=True)
        os.symlink(outside, root / "linked.dll")
    except OSError as error:  # Windows without the privilege
        pytest.skip(f"cannot make a symbolic link: {error}")
    assert list(bundled_dlls(root)) == [inside]


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are NTFS's")
def test_bundled_dlls_does_not_follow_a_junction(tmp_path: Path) -> None:
    """A junction to a folder outside the bundle is not entered."""
    import _winapi

    root = tmp_path / "bundle"
    _dll(tmp_path / "outside" / "x.dll", marked=False)
    inside = _dll(root / "in.dll", marked=False)
    _winapi.CreateJunction(str(tmp_path / "outside"), str(root / "junction"))
    assert list(bundled_dlls(root)) == [inside]


class _Entry:
    """A folder entry that is a reparse point by its attributes only."""

    def __init__(self, path: Path) -> None:
        self.path = str(path)
        self.name = path.name

    def is_symlink(self) -> bool:
        return False

    def is_junction(self) -> bool:
        return False

    def is_dir(self, follow_symlinks: bool = True) -> bool:
        return True

    def is_file(self, follow_symlinks: bool = True) -> bool:
        return False

    def stat(self, follow_symlinks: bool = True) -> os.stat_result:
        class _Stat:
            st_file_attributes = stat.FILE_ATTRIBUTE_REPARSE_POINT

        return _Stat()


def test_bundled_dlls_skips_other_reparse_points(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A folder with the reparse point attribute is not entered, whatever its kind."""
    scanned = []

    def scan(folder: Path) -> list:
        scanned.append(folder)
        return [_Entry(folder / "mount")]

    monkeypatch.setattr(dll_access, "_scan", scan)
    assert list(bundled_dlls(tmp_path)) == []
    assert scanned == [tmp_path]


def test_bundled_dlls_reports_a_folder_that_cannot_be_listed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A listing error is raised with its folder, not taken as an empty folder."""

    def scan(folder: Path) -> list:
        raise PermissionError(13, "Access is denied", str(folder))

    monkeypatch.setattr(dll_access, "_scan", scan)
    with pytest.raises(UnblockError) as caught:
        list(bundled_dlls(tmp_path))
    assert caught.value.path == tmp_path
    assert caught.value.action == "list"
    assert isinstance(caught.value.error, PermissionError)


# --- removing the mark


def test_unblock_dll_removes_the_mark_and_keeps_the_bytes(tmp_path: Path) -> None:
    """Only the stream goes; the DLL's content stays the same."""
    dll = _dll(tmp_path / "a.dll")
    before = _sha(dll)
    assert unblock_dll(dll)
    assert not _marked(dll)
    assert _sha(dll) == before


def test_unblock_dll_without_a_mark_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A DLL without the mark succeeds without removing anything."""
    removed = []
    monkeypatch.setattr(dll_access, "_remove_stream", removed.append)
    assert not unblock_dll(_dll(tmp_path / "a.dll", marked=False))
    assert removed == []


def test_unblock_dll_works_on_a_read_only_dll_without_a_mark(tmp_path: Path) -> None:
    """A read-only bundle without marks can be used."""
    dll = _dll(tmp_path / "a.dll", marked=False)
    dll.chmod(stat.S_IREAD)
    try:
        assert not unblock_dll(dll)
    finally:
        dll.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_unblock_dll_reports_a_mark_that_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, clock: _Clock
) -> None:
    """An access error on the stream that lasts is not taken as no mark."""
    monkeypatch.setattr(dll_access, "_has_stream", _reads(None))
    dll = _dll(tmp_path / "a.dll")
    with pytest.raises(UnblockError) as caught:
        unblock_dll(dll)
    assert (caught.value.path, caught.value.action) == (dll, "read")
    assert isinstance(caught.value.error, PermissionError)
    # It failed only once the wait for another process's removal was over.
    assert clock.now >= dll_access.DELETE_PENDING_TIMEOUT


def test_unblock_dll_waits_out_a_read_refused_until_the_mark_is_gone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, clock: _Clock
) -> None:
    """A mark another process is removing refuses access, then is gone: no mark, no failure."""
    monkeypatch.setattr(dll_access, "_has_stream", _reads(None, None, False))
    removed = []
    monkeypatch.setattr(dll_access, "_remove_stream", removed.append)
    assert unblock_dll(_dll(tmp_path / "a.dll", marked=False)) is False
    assert removed == []


def test_unblock_dll_removes_a_mark_whose_read_was_refused_for_a_while(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, clock: _Clock
) -> None:
    """A read refused for a while, then answering that the mark is there, goes on to remove it."""
    monkeypatch.setattr(dll_access, "_has_stream", _reads(None, True))
    dll = _dll(tmp_path / "a.dll")
    assert unblock_dll(dll) is True
    assert not _marked(dll)


def test_unblock_dll_reports_a_mark_that_cannot_be_removed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A removal error is raised with the DLL."""

    def remove(stream: str) -> None:
        raise PermissionError(13, "Access is denied", stream)

    monkeypatch.setattr(dll_access, "_remove_stream", remove)
    dll = _dll(tmp_path / "a.dll")
    with pytest.raises(UnblockError) as caught:
        unblock_dll(dll)
    assert (caught.value.path, caught.value.action) == (dll, "remove")
    assert _marked(dll)


def test_unblock_dll_takes_a_mark_gone_before_its_removal_as_unblocked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A mark read as present but gone when removed is no failure, and nothing is written.

    Another process (the other exe sharing ``_internal``) may remove the mark
    between the read and the removal (Issue #576).
    """
    monkeypatch.setattr(dll_access, "_has_stream", lambda stream: True)
    dll = _dll(tmp_path / "a.dll", marked=False)
    before = _sha(dll)
    assert unblock_dll(dll) is False
    assert not _marked(dll)
    assert _sha(dll) == before


def test_unblock_dll_takes_a_removal_refused_while_another_removes_it_as_unblocked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, clock: _Clock
) -> None:
    """A removal refused because another process is removing the mark is no failure.

    Windows refuses removing and reading a mark that is being removed, until
    it is gone (Issue #576); this call removed nothing, so it gives False.
    """
    dll = _dll(tmp_path / "a.dll")
    remove = dll_access._remove_stream

    def remove_by_another(stream: str) -> None:
        remove(stream)  # the other process's removal
        raise _denied(stream)

    monkeypatch.setattr(dll_access, "_remove_stream", remove_by_another)
    # Marked when first read, refused twice while pending, then gone.
    monkeypatch.setattr(dll_access, "_has_stream", _reads(True, None, None, False))
    before = _sha(dll)
    assert unblock_dll(dll) is False
    assert not _marked(dll)
    assert _sha(dll) == before


def test_unblock_dll_fails_at_once_when_a_refused_mark_is_still_there(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, clock: _Clock
) -> None:
    """A real lack of write access fails without waiting: the mark reads as still there."""

    def remove(stream: str) -> None:
        raise _denied(stream)

    monkeypatch.setattr(dll_access, "_remove_stream", remove)
    dll = _dll(tmp_path / "a.dll")
    with pytest.raises(UnblockError) as caught:
        unblock_dll(dll)
    assert (caught.value.path, caught.value.action) == (dll, "remove")
    assert clock.now == 0.0


def test_unblock_dll_reports_a_refused_removal_whose_mark_cannot_be_read_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, clock: _Clock
) -> None:
    """A refused removal whose mark keeps refusing reads fails as a removal, with its error."""
    error = _denied("remove")

    def remove(stream: str) -> None:
        raise error

    monkeypatch.setattr(dll_access, "_remove_stream", remove)
    monkeypatch.setattr(dll_access, "_has_stream", _reads(True, None))
    dll = _dll(tmp_path / "a.dll")
    with pytest.raises(UnblockError) as caught:
        unblock_dll(dll)
    assert (caught.value.path, caught.value.action) == (dll, "remove")
    assert caught.value.error is error
    assert clock.now >= dll_access.DELETE_PENDING_TIMEOUT


def test_unblock_bundle_removes_every_mark_and_nothing_outside(tmp_path: Path) -> None:
    """Every DLL of the bundle is unblocked; other files and files outside keep their mark."""
    root = tmp_path / "日本 語's" / "_internal"
    dlls = [
        _dll(root / "a.dll"),
        _dll(root / "B.DLL", marked=False),
        _dll(root / "pythonnet" / "runtime" / "Python.Runtime.dll"),
        _dll(root / "webview" / "lib" / "Microsoft.Web.WebView2.WinForms.dll"),
    ]
    before = [_sha(d) for d in dlls]
    other = root / "x.pyd"
    other.write_bytes(b"x")
    _mark(other)
    outside = _dll(tmp_path / "webview2" / "outside.dll")
    assert unblock_bundle(root) == 3
    assert not any(_marked(d) for d in dlls)
    assert [_sha(d) for d in dlls] == before
    assert _marked(other)
    assert _marked(outside)
    # Again, without marks.
    assert unblock_bundle(root) == 0


def test_unblock_bundle_goes_past_a_mark_gone_before_its_removal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A DLL whose mark is gone when removed does not stop the run, nor counts as removed."""
    gone = _dll(tmp_path / "a.dll", marked=False)
    marked = _dll(tmp_path / "b.dll")
    monkeypatch.setattr(dll_access, "_has_stream", lambda stream: True)
    assert unblock_bundle(tmp_path) == 1
    assert not _marked(marked)
    assert not _marked(gone)


def test_unblock_bundle_stops_at_the_first_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The first DLL that cannot be unblocked stops the run; the marks removed stay removed."""
    first = _dll(tmp_path / "a.dll")
    second = _dll(tmp_path / "b.dll")
    remove = dll_access._remove_stream
    calls = []

    def remove_once(stream: str) -> None:
        calls.append(stream)
        if len(calls) > 1:
            raise PermissionError(13, "Access is denied", stream)
        remove(stream)

    monkeypatch.setattr(dll_access, "_remove_stream", remove_once)
    with pytest.raises(UnblockError) as caught:
        unblock_bundle(tmp_path)
    assert len(calls) == 2
    assert caught.value.path in (first, second)
    done = second if caught.value.path == first else first
    assert not _marked(done)
    assert _marked(caught.value.path)


# --- the message


def test_powershell_literal_doubles_single_quotes() -> None:
    """A ``'`` inside the path is doubled."""
    assert powershell_literal(r"C:\a b\o'neil") == r"'C:\a b\o''neil'"


def test_failure_message_names_the_path_the_error_and_both_fixes() -> None:
    """The message gives the cause, the DLL, the OS's error, the zip's fix and the command."""
    root = Path(r"C:\共有 フォルダ\o'neil\ddviz\_internal")
    dll = root / "pythonnet" / "runtime" / "Python.Runtime.dll"
    error = UnblockError(dll, "remove", PermissionError(13, "Access is denied"))
    text = failure_message(root, error)
    assert "Could not unblock a DLL downloaded from the internet." in text
    assert str(dll) in text
    assert "Access is denied" in text
    assert 'check "Unblock"' in text
    assert (
        r"Get-ChildItem -LiteralPath 'C:\共有 フォルダ\o''neil\ddviz\_internal' "
        "-Recurse -File -Filter '*.dll' | Unblock-File"
    ) in text


# --- before the window


def test_unblock_or_warn_does_nothing_in_development(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In development the run goes on without listing anything."""
    monkeypatch.setattr(dll_access, "bundle_dir", lambda: None)
    monkeypatch.setattr(dll_access, "unblock_bundle", pytest.fail)
    warned = []
    assert unblock_or_warn(warned.append)
    assert warned == []


def test_unblock_or_warn_unblocks_without_a_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A bundle that can be unblocked shows nothing."""
    dll = _dll(tmp_path / "a.dll")
    monkeypatch.setattr(dll_access, "bundle_dir", lambda: tmp_path)
    warned = []
    assert unblock_or_warn(warned.append)
    assert warned == []
    assert not _marked(dll)


def test_unblock_or_warn_warns_once_on_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A failure is shown once, and the run must stop."""

    def scan(folder: Path) -> list:
        raise PermissionError(13, "Access is denied", str(folder))

    monkeypatch.setattr(dll_access, "bundle_dir", lambda: tmp_path)
    monkeypatch.setattr(dll_access, "_scan", scan)
    warned = []
    assert not unblock_or_warn(warned.append)
    assert len(warned) == 1
    assert str(tmp_path) in warned[0]
