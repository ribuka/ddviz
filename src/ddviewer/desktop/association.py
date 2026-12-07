"""The association of ``.parquet`` files with ``ddviewer.exe`` in the user's registry (HKCU): what is written, read and removed.

Only the Viewer's menu writes it (`associate`, `dissociate`); a start only
reads it (`association_state`). Every key is a path under
``HKEY_CURRENT_USER``, reached through a `Registry`: `WinRegistry` in the
app, a fake in the tests, which never write the machine's registry.
``UserChoice`` (the app the user chose with "Always") is read, never
written: Windows guards it with a hash.
"""

from __future__ import annotations

import contextlib
import sys
from dataclasses import dataclass
from types import ModuleType
from typing import Protocol

#: The ProgID the Viewer registers for ``.parquet``.
PROGID = "ddviewer.parquet"
#: The ProgID's name, as Windows shows the kind of the file.
DESCRIPTION = "Parquet file"
_CLASSES = r"Software\Classes"
PROGID_KEY = rf"{_CLASSES}\{PROGID}"
ICON_KEY = rf"{PROGID_KEY}\DefaultIcon"
COMMAND_KEY = rf"{PROGID_KEY}\shell\open\command"
EXTENSION_KEY = rf"{_CLASSES}\.parquet"
OPEN_WITH_KEY = rf"{EXTENSION_KEY}\OpenWithProgids"
USER_CHOICE_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.parquet\UserChoice"
#: The name of a key's default value.
DEFAULT = ""
#: Why the menu's items are off outside ``ddviewer.exe``, shown as their tooltip.
UNAVAILABLE = "Available only in ddviewer.exe"

# SHChangeNotify's event and flags: the associations changed.
_SHCNE_ASSOCCHANGED = 0x08000000
_SHCNF_IDLIST = 0x0000


class Registry(Protocol):
    """The registry under ``HKEY_CURRENT_USER``; every key is a path relative to it.

    The methods that delete raise `FileNotFoundError` for a key or value
    that is not there, as ``winreg`` does.
    """

    def read_value(self, key: str, name: str) -> str | None:
        """Return the value `name` of `key` (`DEFAULT` for its default value), or None when either is missing."""
        ...

    def write_value(self, key: str, name: str, value: str) -> None:
        """Write the string `value` (``REG_SZ``) as `name` of `key`, making the key and its parents as needed."""
        ...

    def delete_value(self, key: str, name: str) -> None:
        """Delete the value `name` of `key`."""
        ...

    def delete_tree(self, key: str) -> None:
        """Delete `key` with every key under it."""
        ...

    def has_key(self, key: str) -> bool:
        """Return whether `key` is there."""
        ...

    def is_empty(self, key: str) -> bool:
        """Return whether `key` holds neither values nor keys."""
        ...


class WinRegistry:
    """`Registry` over ``winreg`` and ``HKEY_CURRENT_USER``.

    Parameters
    ----------
    winreg : module or None
        The ``winreg`` module, or one standing for it in the tests; None
        imports ``winreg`` (Windows only).
    """

    def __init__(self, winreg: ModuleType | None = None) -> None:
        if winreg is None:
            import winreg  # Windows only: the module itself imports anywhere
        self._winreg = winreg

    def read_value(self, key: str, name: str) -> str | None:
        """Return the value `name` of `key`, None when either is missing; a value that is not a string reads as ``""``.

        Parameters
        ----------
        key : str
            The key under ``HKEY_CURRENT_USER``.
        name : str
            The value's name; `DEFAULT` for the key's default value.

        Returns
        -------
        str or None
            The value.
        """
        w = self._winreg
        try:
            with w.OpenKey(w.HKEY_CURRENT_USER, key) as handle:
                value, _ = w.QueryValueEx(handle, name)
        except FileNotFoundError:
            return None
        return value if isinstance(value, str) else ""

    def write_value(self, key: str, name: str, value: str) -> None:
        """Write `value` as ``REG_SZ``, making the key and its parents as needed.

        Parameters
        ----------
        key : str
            The key under ``HKEY_CURRENT_USER``.
        name : str
            The value's name; `DEFAULT` for the key's default value.
        value : str
            The string written.
        """
        w = self._winreg
        with w.CreateKey(w.HKEY_CURRENT_USER, key) as handle:
            w.SetValueEx(handle, name, 0, w.REG_SZ, value)

    def delete_value(self, key: str, name: str) -> None:
        """Delete the value `name` of `key`; `FileNotFoundError` when either is missing.

        Parameters
        ----------
        key : str
            The key under ``HKEY_CURRENT_USER``.
        name : str
            The value's name; `DEFAULT` for the key's default value.
        """
        w = self._winreg
        with w.OpenKey(w.HKEY_CURRENT_USER, key, 0, w.KEY_SET_VALUE) as handle:
            w.DeleteValue(handle, name)

    def delete_tree(self, key: str) -> None:
        """Delete `key` after the keys under it, deepest first (``DeleteKey`` deletes only a key without keys).

        Parameters
        ----------
        key : str
            The key under ``HKEY_CURRENT_USER``; `FileNotFoundError` when missing.
        """
        for child in self._children(key):
            self.delete_tree(rf"{key}\{child}")
        self._winreg.DeleteKey(self._winreg.HKEY_CURRENT_USER, key)

    def has_key(self, key: str) -> bool:
        """Return whether `key` is there.

        Parameters
        ----------
        key : str
            The key under ``HKEY_CURRENT_USER``.

        Returns
        -------
        bool
            Whether it opens.
        """
        w = self._winreg
        try:
            with w.OpenKey(w.HKEY_CURRENT_USER, key):
                return True
        except FileNotFoundError:
            return False

    def is_empty(self, key: str) -> bool:
        """Return whether `key` holds neither values nor keys; `FileNotFoundError` when missing.

        Parameters
        ----------
        key : str
            The key under ``HKEY_CURRENT_USER``.

        Returns
        -------
        bool
            Whether it is empty.
        """
        w = self._winreg
        with w.OpenKey(w.HKEY_CURRENT_USER, key) as handle:
            keys, values, _ = w.QueryInfoKey(handle)
        return keys == 0 and values == 0

    def _children(self, key: str) -> list[str]:
        """Return the names of the keys right under `key`."""
        w = self._winreg
        with w.OpenKey(w.HKEY_CURRENT_USER, key) as handle:
            count = w.QueryInfoKey(handle)[0]
            return [w.EnumKey(handle, i) for i in range(count)]


@dataclass(frozen=True)
class AssociationState:
    """What the menu offers, read from the registry each time it opens.

    Attributes
    ----------
    unavailable : str or None
        Why both items are off: `UNAVAILABLE` in development, where
        ``sys.executable`` is python.exe, which must not open ``.parquet``;
        None in ``ddviewer.exe``.
    can_associate : bool
        Whether ``Associate…`` is on: the association does not point at this
        exe yet.
    can_remove : bool
        Whether ``Remove…`` is on: something the Viewer writes is there.
    other_choice : str or None
        The ProgID of ``UserChoice`` when it is not the Viewer's: Windows
        opens ``.parquet`` with that app whatever is written here.
    """

    unavailable: str | None
    can_associate: bool
    can_remove: bool
    other_choice: str | None


def associable_exe() -> str | None:
    """Return the exe the association points at: ``sys.executable`` in ``ddviewer.exe``, None in development."""
    return sys.executable if getattr(sys, "frozen", False) else None


def open_command(exe: str) -> str:
    """Return the command Explorer runs for a ``.parquet`` file: ``"<exe>" "%1"``, the Viewer's ``ddviewer.exe <path>``."""
    return f'"{exe}" "%1"'


def associate(registry: Registry, exe: str) -> None:
    """Write the association of ``.parquet`` with `exe` and tell Explorer.

    Parameters
    ----------
    registry : Registry
        The user's registry.
    exe : str
        The absolute path of ``ddviewer.exe``.

    An `OSError` stops it where it is; what was written stays, and choosing
    again writes it all.
    """
    registry.write_value(PROGID_KEY, DEFAULT, DESCRIPTION)
    registry.write_value(ICON_KEY, DEFAULT, f'"{exe}",0')
    registry.write_value(COMMAND_KEY, DEFAULT, open_command(exe))
    registry.write_value(EXTENSION_KEY, DEFAULT, PROGID)
    registry.write_value(OPEN_WITH_KEY, PROGID, "")
    notify()


def dissociate(registry: Registry) -> None:
    """Remove what `associate` writes, and only that, and tell Explorer; nothing there is no error.

    ``.parquet``'s default value goes only when it is the Viewer's ProgID,
    and ``OpenWithProgids`` and ``.parquet`` go only when nothing else is
    left in them.

    Parameters
    ----------
    registry : Registry
        The user's registry.
    """
    with contextlib.suppress(FileNotFoundError):
        registry.delete_tree(PROGID_KEY)
    with contextlib.suppress(FileNotFoundError):
        registry.delete_value(OPEN_WITH_KEY, PROGID)
    if registry.read_value(EXTENSION_KEY, DEFAULT) == PROGID:
        registry.delete_value(EXTENSION_KEY, DEFAULT)
    for key in (OPEN_WITH_KEY, EXTENSION_KEY):
        with contextlib.suppress(FileNotFoundError):
            if registry.is_empty(key):
                registry.delete_tree(key)
    notify()


def other_choice(registry: Registry) -> str | None:
    """Return the ProgID of ``UserChoice`` when the user chose another app than the Viewer, else None.

    Parameters
    ----------
    registry : Registry
        The user's registry.

    Returns
    -------
    str or None
        The other app's ProgID.
    """
    chosen = registry.read_value(USER_CHOICE_KEY, "ProgId")
    return chosen if chosen and chosen != PROGID else None


def association_state(registry: Registry, exe: str | None) -> AssociationState:
    """Return what the menu offers now; reads only.

    Parameters
    ----------
    registry : Registry
        The user's registry.
    exe : str or None
        The absolute path of ``ddviewer.exe`` (`associable_exe`); None in
        development, which turns both items off.

    Returns
    -------
    AssociationState
        The items to turn on and ``UserChoice``'s other app.
    """
    chosen = other_choice(registry)
    if exe is None:
        return AssociationState(unavailable=UNAVAILABLE, can_associate=False, can_remove=False, other_choice=chosen)
    extension = registry.read_value(EXTENSION_KEY, DEFAULT)
    can_associate = registry.read_value(COMMAND_KEY, DEFAULT) != open_command(exe) or extension != PROGID
    can_remove = (
        registry.has_key(PROGID_KEY)
        or extension == PROGID
        or registry.read_value(OPEN_WITH_KEY, PROGID) is not None
    )
    return AssociationState(unavailable=None, can_associate=can_associate, can_remove=can_remove, other_choice=chosen)


def notify() -> None:
    """Tell Explorer that the associations changed (``SHChangeNotify``); off Windows, nothing."""
    if sys.platform != "win32":
        return
    import ctypes

    ctypes.windll.shell32.SHChangeNotify(_SHCNE_ASSOCCHANGED, _SHCNF_IDLIST, None, None)
