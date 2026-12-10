r"""Tests of the ``.parquet`` association in HKCU, over a registry in memory and a fake ``winreg``: never the machine's registry."""

from __future__ import annotations

import re
import subprocess
import sys
from typing import Self

import pytest

from ddviewer.desktop import association
from ddviewer.desktop.association import (
    WinRegistry,
    associate,
    association_state,
    dissociate,
)
from tests.ddviewer.desktop.conftest import FakeRegistry

# The real notice, taken before the fixture of conftest.py replaces it.
_NOTIFY = association.notify

EXE = r"C:\a b\ddviz\ddviewer.exe"
CLASSES = r"Software\Classes"
PROGID = rf"{CLASSES}\ddviewer.parquet"
EXTENSION = rf"{CLASSES}\.parquet"
OPEN_WITH = rf"{EXTENSION}\OpenWithProgids"
USER_CHOICE = r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.parquet\UserChoice"

# What `associate` writes for EXE, worked out by hand from Issue #553's table.
WRITTEN = {
    PROGID: {"": "Parquet file"},
    rf"{PROGID}\DefaultIcon": {"": r'"C:\a b\ddviz\ddviewer.exe",0'},
    rf"{PROGID}\shell\open\command": {"": r'"C:\a b\ddviz\ddviewer.exe" "%1"'},
    EXTENSION: {"": "ddviewer.parquet"},
    OPEN_WITH: {"ddviewer.parquet": ""},
}


def test_associate_writes_the_five_values_and_tells_explorer(registry: FakeRegistry, notified: list) -> None:
    """The table's keys and values, and nothing else but the keys between them; one notice."""
    before = registry.snapshot()
    associate(registry, EXE)
    added = {k: v for k, v in registry.snapshot().items() if k not in before}
    assert {k: v for k, v in added.items() if v} == WRITTEN
    assert {k for k, v in added.items() if not v} == {rf"{PROGID}\shell", rf"{PROGID}\shell\open"}
    assert notified == ["changed"]


def test_associate_points_an_association_at_the_new_place(registry: FakeRegistry) -> None:
    """An exe moved and chosen again rewrites the command and the icon."""
    associate(registry, r"D:\old\ddviewer.exe")
    associate(registry, EXE)
    assert registry.read_value(rf"{PROGID}\shell\open\command", "") == r'"C:\a b\ddviz\ddviewer.exe" "%1"'
    assert registry.read_value(rf"{PROGID}\DefaultIcon", "") == r'"C:\a b\ddviz\ddviewer.exe",0'


def test_a_refused_write_is_raised_and_what_was_written_stays(registry: FakeRegistry, notified: list) -> None:
    """The OS's error reaches the caller, nothing is undone, and Explorer is not told."""
    registry.refused = PermissionError(13, "Access is denied")
    with pytest.raises(PermissionError):
        associate(registry, EXE)
    assert notified == []


def test_dissociate_after_associate_leaves_the_classes_as_before(registry: FakeRegistry, notified: list) -> None:
    """Every key and value the Viewer wrote goes, and another app's stays; each change is told."""
    before = registry.snapshot()
    associate(registry, EXE)
    dissociate(registry)
    assert registry.snapshot() == before
    assert notified == ["changed", "changed"]


def test_dissociate_keeps_another_apps_default(registry: FakeRegistry) -> None:
    """``.parquet``'s default value of another ProgID and the key stay; the Viewer's ProgID and value go."""
    associate(registry, EXE)
    registry.write_value(EXTENSION, "", "Other.Parquet")
    dissociate(registry)
    assert registry.read_value(EXTENSION, "") == "Other.Parquet"
    assert not registry.has_key(PROGID)
    assert not registry.has_key(OPEN_WITH)


def test_dissociate_keeps_another_apps_open_with(registry: FakeRegistry) -> None:
    """``OpenWithProgids`` keeps the other app's value; ``.parquet`` keeps its other value too."""
    registry.write_value(OPEN_WITH, "Other.Parquet", "")
    registry.write_value(EXTENSION, "Content Type", "application/vnd.apache.parquet")
    associate(registry, EXE)
    dissociate(registry)
    assert registry.snapshot()[OPEN_WITH] == {"Other.Parquet": ""}
    assert registry.snapshot()[EXTENSION] == {"Content Type": "application/vnd.apache.parquet"}


@pytest.mark.parametrize("times", [1, 2])
def test_dissociate_with_nothing_there_changes_nothing(registry: FakeRegistry, times: int) -> None:
    """Removing what is not there, once or again, raises nothing."""
    before = registry.snapshot()
    for _ in range(times):
        dissociate(registry)
    assert registry.snapshot() == before


def test_dissociate_does_not_touch_user_choice(registry: FakeRegistry) -> None:
    """``UserChoice`` is Windows's, guarded by its hash."""
    registry.write_value(USER_CHOICE, "ProgId", "ddviewer.parquet")
    associate(registry, EXE)
    dissociate(registry)
    assert registry.read_value(USER_CHOICE, "ProgId") == "ddviewer.parquet"


def _associated(registry: FakeRegistry, exe: str | None) -> bool:
    """Return whether the menu offers to remove the association (else to associate)."""
    return association_state(registry, exe).associated


def test_with_nothing_associated_it_is_not_associated(registry: FakeRegistry) -> None:
    """The menu offers to associate."""
    assert _associated(registry, EXE) is False


def test_associated_with_this_exe_it_is_associated(registry: FakeRegistry) -> None:
    """The menu offers to remove it."""
    associate(registry, EXE)
    assert _associated(registry, EXE) is True


def test_associated_with_another_place_it_is_not_associated(registry: FakeRegistry) -> None:
    """The exe moved: associating again points the command here."""
    associate(registry, r"D:\old\ddviewer.exe")
    assert _associated(registry, EXE) is False


def test_another_apps_default_is_not_associated(registry: FakeRegistry) -> None:
    """The command is this exe's, but ``.parquet`` opens another ProgID."""
    associate(registry, EXE)
    registry.write_value(EXTENSION, "", "Other.Parquet")
    assert _associated(registry, EXE) is False


@pytest.mark.parametrize(
    ("key", "name", "value"),
    [(EXTENSION, "", "ddviewer.parquet"), (OPEN_WITH, "ddviewer.parquet", ""), (PROGID, "", "Parquet file")],
    ids=["default", "open-with", "progid"],
)
def test_one_value_of_the_viewer_alone_is_not_associated(registry: FakeRegistry, key: str, name: str, value: str) -> None:
    """Without the command that opens this exe, the menu offers to associate (which writes the rest)."""
    registry.write_value(key, name, value)
    assert _associated(registry, EXE) is False


def test_in_development_it_is_off_and_says_why(registry: FakeRegistry) -> None:
    """Without the exe (``sys.executable`` is python.exe) nothing may be written, associated or not."""
    associate(registry, EXE)
    state = association_state(registry, None)
    assert state.associated is False
    assert state.unavailable == "Available only in ddviewer.exe"
    assert association_state(registry, EXE).unavailable is None


@pytest.mark.parametrize(
    ("chosen", "other"),
    [(None, None), ("ddviewer.parquet", None), ("Applications\\other.exe", "Applications\\other.exe")],
    ids=["none", "viewer", "other"],
)
def test_user_choice_of_another_app_is_returned(registry: FakeRegistry, chosen: str | None, other: str | None) -> None:
    """Only a ``UserChoice`` that is not the Viewer's is told."""
    if chosen is not None:
        registry.write_value(USER_CHOICE, "ProgId", chosen)
    assert association_state(registry, EXE).other_choice == other


def _windows_args(command: str) -> list[str]:
    r"""Split a command line as a Windows program's C runtime does: the rules ``subprocess.list2cmdline`` quotes for.

    Outside quotes, white space separates; ``"`` toggles quoting; 2n
    backslashes before ``"`` are n backslashes and the quote toggles, 2n+1
    are n and a literal ``"``; other backslashes are literal.
    """
    args: list[str] = []
    current: list[str] | None = None  # None between arguments
    quoted = False
    for part in re.finditer(r'(\\*)"|(\\+)|([ \t]+)|([^\\" \t]+)', command):
        before_quote, slashes, space, text = part.groups()
        if space is not None and not quoted:
            if current is not None:
                args.append("".join(current))
            current = None
            continue
        current = [] if current is None else current
        if before_quote is None:
            current.append(slashes or space or text)
            continue
        current.append("\\" * (len(before_quote) // 2))
        if len(before_quote) % 2:
            current.append('"')
        else:
            quoted = not quoted
    if current is not None:
        args.append("".join(current))
    return args


@pytest.mark.parametrize(
    "args",
    [["a"], ["a b", "c"], ["", "x"], [r"C:\dir\\", 'say "hi"'], [r"a\b", r"a\\\"b"], ["データ 1.parquet"]],
)
def test_the_split_reverses_list2cmdline(args: list[str]) -> None:
    """The splitting the next test relies on undoes Python's quoting for Windows."""
    assert _windows_args(subprocess.list2cmdline(args)) == args


def test_a_double_click_starts_the_viewer_with_the_path(registry: FakeRegistry) -> None:
    """``"%1"`` replaced by a path with spaces gives ``[<exe>, <path>]``, the Viewer's ``ddviewer.exe <path>``."""
    associate(registry, EXE)
    command = registry.read_value(rf"{PROGID}\shell\open\command", "")
    path = r"D:\my data\年度 2026.parquet"
    assert _windows_args(command.replace("%1", path)) == [EXE, path]


class _Handle:
    """An open key of `_FakeWinreg`."""

    def __init__(self, path: str) -> None:
        self.path = path

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        pass


class _FakeWinreg:
    """The functions and constants of ``winreg`` that `WinRegistry` uses, over keys in memory; every call is recorded.

    Like Windows, ``DeleteKey`` refuses a key that has keys under it, and a
    missing key or value raises `FileNotFoundError`.
    """

    HKEY_CURRENT_USER = 0x80000001
    HKEY_LOCAL_MACHINE = 0x80000002
    REG_SZ = 1
    REG_DWORD = 4
    KEY_READ = 0x20019
    KEY_SET_VALUE = 0x0002

    def __init__(self) -> None:
        self.keys: dict[str, dict[str, tuple[object, int]]] = {}
        self.calls: list[tuple] = []

    def _children(self, path: str) -> list[str]:
        depth = path.count("\\") + 1
        return sorted(k.rsplit("\\", 1)[1] for k in self.keys if k.startswith(path + "\\") and k.count("\\") == depth)

    def OpenKey(self, root: int, sub: str, reserved: int = 0, access: int = KEY_READ) -> _Handle:
        self.calls.append(("OpenKey", root, sub))
        if sub not in self.keys:
            raise FileNotFoundError(2, "The system cannot find the file specified")
        return _Handle(sub)

    def CreateKey(self, root: int, sub: str) -> _Handle:
        self.calls.append(("CreateKey", root, sub))
        parts = sub.split("\\")
        for end in range(1, len(parts) + 1):
            self.keys.setdefault("\\".join(parts[:end]), {})
        return _Handle(sub)

    def QueryValueEx(self, handle: _Handle, name: str) -> tuple[object, int]:
        if name not in self.keys[handle.path]:
            raise FileNotFoundError(2, "The system cannot find the file specified")
        return self.keys[handle.path][name]

    def SetValueEx(self, handle: _Handle, name: str, reserved: int, kind: int, value: object) -> None:
        self.calls.append(("SetValueEx", handle.path, name, kind, value))
        self.keys[handle.path][name] = (value, kind)

    def DeleteValue(self, handle: _Handle, name: str) -> None:
        self.calls.append(("DeleteValue", handle.path, name))
        if name not in self.keys[handle.path]:
            raise FileNotFoundError(2, "The system cannot find the file specified")
        del self.keys[handle.path][name]

    def DeleteKey(self, root: int, sub: str) -> None:
        self.calls.append(("DeleteKey", root, sub))
        if sub not in self.keys:
            raise FileNotFoundError(2, "The system cannot find the file specified")
        if self._children(sub):
            raise PermissionError(5, "Access is denied")
        del self.keys[sub]

    def QueryInfoKey(self, handle: _Handle) -> tuple[int, int, int]:
        return len(self._children(handle.path)), len(self.keys[handle.path]), 0

    def EnumKey(self, handle: _Handle, index: int) -> str:
        return self._children(handle.path)[index]


@pytest.fixture
def winreg() -> _FakeWinreg:
    r"""Return a fake ``winreg`` holding another app's ``Software\Classes\.csv``."""
    fake = _FakeWinreg()
    WinRegistry(fake).write_value(rf"{CLASSES}\.csv", "", "Excel.CSV")
    fake.calls.clear()
    return fake


def test_winregistry_writes_strings_under_hkcu_only(winreg: _FakeWinreg) -> None:
    """Associating through ``winreg`` makes the table's keys and values, all ``REG_SZ``, all under ``HKEY_CURRENT_USER``."""
    associate(WinRegistry(winreg), EXE)
    roots = {call[1] for call in winreg.calls if call[0] in ("OpenKey", "CreateKey", "DeleteKey")}
    assert roots == {winreg.HKEY_CURRENT_USER}
    assert {(key, name, kind) for _, key, name, kind, _ in (c for c in winreg.calls if c[0] == "SetValueEx")} == {
        (key, name, winreg.REG_SZ) for key, values in WRITTEN.items() for name in values
    }
    assert {k: {n: v for n, (v, _) in values.items()} for k, values in winreg.keys.items() if values} == {
        rf"{CLASSES}\.csv": {"": "Excel.CSV"},
        **WRITTEN,
    }


def test_winregistry_deletes_the_progid_from_its_deepest_keys(winreg: _FakeWinreg) -> None:
    """``DeleteKey`` gets the keys under the ProgID first (Windows refuses a key with keys), and only HKCU's."""
    registry = WinRegistry(winreg)
    associate(registry, EXE)
    winreg.calls.clear()
    dissociate(registry)
    deleted = [call[2] for call in winreg.calls if call[0] == "DeleteKey"]
    assert deleted == [
        rf"{PROGID}\DefaultIcon",
        rf"{PROGID}\shell\open\command",
        rf"{PROGID}\shell\open",
        rf"{PROGID}\shell",
        PROGID,
        OPEN_WITH,
        EXTENSION,
    ]
    assert {call[1] for call in winreg.calls if call[0] in ("OpenKey", "DeleteKey")} == {winreg.HKEY_CURRENT_USER}
    assert set(winreg.keys) == {"Software", CLASSES, rf"{CLASSES}\.csv"}


def test_winregistry_reads_a_missing_value_as_none_and_another_type_as_empty(winreg: _FakeWinreg) -> None:
    """No key, no value, and a ``REG_DWORD``."""
    registry = WinRegistry(winreg)
    winreg.CreateKey(winreg.HKEY_CURRENT_USER, OPEN_WITH)
    winreg.SetValueEx(_Handle(OPEN_WITH), "Other.Parquet", 0, winreg.REG_DWORD, 1)
    assert registry.read_value(PROGID, "") is None
    assert registry.read_value(OPEN_WITH, "ddviewer.parquet") is None
    assert registry.read_value(OPEN_WITH, "Other.Parquet") == ""
    assert registry.read_value(rf"{CLASSES}\.csv", "") == "Excel.CSV"


def test_winregistry_tells_whether_a_key_is_there_and_empty(winreg: _FakeWinreg) -> None:
    """A missing key is not there, and asking whether it is empty raises."""
    registry = WinRegistry(winreg)
    winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{EXTENSION}\OpenWithProgids")
    assert (registry.has_key(PROGID), registry.has_key(EXTENSION)) == (False, True)
    assert (registry.is_empty(EXTENSION), registry.is_empty(OPEN_WITH)) == (False, True)
    with pytest.raises(FileNotFoundError):
        registry.is_empty(PROGID)


def test_winregistry_raises_for_a_missing_value_to_delete(winreg: _FakeWinreg) -> None:
    """As ``winreg`` does; `dissociate` passes over it."""
    with pytest.raises(FileNotFoundError):
        WinRegistry(winreg).delete_value(OPEN_WITH, "ddviewer.parquet")


@pytest.mark.skipif(sys.platform != "win32", reason="winreg is Windows's")
def test_the_real_winreg_cannot_write_in_these_tests() -> None:
    """The guard of ``tests/ddviewer/conftest.py`` stops a write before it reaches the registry."""
    import winreg

    with pytest.raises(pytest.fail.Exception, match="wrote the real registry"):
        winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\ddviewer-test")


def test_notify_off_windows_does_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Explorer is Windows's; elsewhere the notice is a no-op."""
    monkeypatch.setattr(sys, "platform", "linux")
    assert _NOTIFY() is None
