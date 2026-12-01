r"""Who may run the window: one run per Windows user, and at most ``server.max_users`` users at once.

Before it opens the window, a run creates the mutex of its account,
``Global\ddviz-account-<SID>``, and then the first free slot of the users,
``Global\ddviz-user-<i>`` for ``i`` below ``max_users``. It holds both until the
process ends (the OS releases them, however the process ends). A slot another
user holds cannot be opened (``ERROR_ACCESS_DENIED``), which tells it is
taken. With every slot taken, the app is in use by the most users allowed.

The window records its handle and process id in
``%LOCALAPPDATA%\ddviz\window.json``. A second run of the same account opens
nothing: when that file names a live window of a process in its own Windows
session, it brings the window to the front and ends normally; otherwise
(another session of the same account) the app runs there. The file is per
user and never removed: a stale one names a window that is gone or belongs to
another process, and is ignored.
"""

from __future__ import annotations

import ctypes
import enum
import json
import logging
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ddviz.desktop.runlog import app_data_dir

_log = logging.getLogger(__name__)

ACCOUNT_MUTEX_PREFIX = "Global\\ddviz-account-"
USER_SLOT_PREFIX = "Global\\ddviz-user-"

SAME_ACCOUNT_MESSAGE = (
    "ddviz is already running in another session of this account.\n\n"
    "Close it there, or try again later."
)


def limit_message(max_users: int) -> str:
    """Return the message of a run that finds every slot of the users taken.

    Parameters
    ----------
    max_users : int
        Most users who may use the app at once (``server.max_users``).

    Returns
    -------
    str
        The message, in English.
    """
    return (
        f"ddviz is already in use by the maximum number of users ({max_users}).\n\n"
        "Try again later."
    )

#: How long a second run waits for the first to record its window (the first
#: may still be starting).
WAIT_SECONDS = 5.0

_POLL_SECONDS = 0.2

_ERROR_ALREADY_EXISTS = 183
_ERROR_ACCESS_DENIED = 5
_WM_SYSCOMMAND = 0x0112
_SC_RESTORE = 0xF120
_SMTO_ABORTIFHUNG = 0x0002
_RESTORE_TIMEOUT_MS = 2000
_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1


class Win32(Protocol):
    """The Win32 calls the check makes; tests replace them."""

    def create_mutex(self, name: str) -> tuple[int | None, int]:
        """Create or open a named mutex; return its handle (None on failure) and the last error."""

    def close_handle(self, handle: int) -> None:
        """Close a handle."""

    def user_sid(self) -> str | None:
        """Return the SID of this process's user as a string (``S-1-5-…``); None when unknown."""

    def is_window(self, hwnd: int) -> bool:
        """Return whether a window handle names an existing window (``IsWindow``)."""

    def window_pid(self, hwnd: int) -> int:
        """Return the id of the process that created a window (``GetWindowThreadProcessId``)."""

    def session_id(self, pid: int) -> int | None:
        """Return the Windows session of a process (``ProcessIdToSessionId``); None when unknown."""

    def current_pid(self) -> int:
        """Return the id of this process."""

    def bring_to_front(self, hwnd: int) -> None:
        """Restore a minimized window and make it the foreground window."""


class Outcome(enum.Enum):
    """What a run does after the check."""

    #: This run holds its account's mutex and a slot of the users: open the window.
    FIRST = "first"
    #: The window of this session was brought to the front: end normally.
    FRONT = "front"
    #: The app cannot run here now: tell the user (`Claim.message`) and end.
    IN_USE = "in_use"


@dataclass(frozen=True)
class Claim:
    """The result of `claim`.

    Attributes
    ----------
    outcome : Outcome
        What the run does next.
    handles : tuple of int
        The mutexes held until the process ends, for `Outcome.FIRST` on
        Windows; empty otherwise.
    message : str or None
        What to tell the user, for `Outcome.IN_USE`.
    """

    outcome: Outcome
    handles: tuple[int, ...] = ()
    message: str | None = None


def window_record() -> Path:
    r"""Return the file naming the window of the run that owns the mutex, ``%LOCALAPPDATA%\ddviz\window.json``.

    Returns
    -------
    pathlib.Path
        The file, which may not exist.
    """
    return app_data_dir() / "window.json"


def claim(
    max_users: int = 1,
    api: Win32 | None = None,
    record: Path | None = None,
    wait: float = WAIT_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Claim:
    """Take the mutex of this account and a slot of the users, or hand over to the run of this account.

    Off Windows, nothing is checked and the run goes on. A mutex that cannot
    be created for another reason does not block the app: the error is
    logged and the run goes on.

    Parameters
    ----------
    max_users : int
        Most users who may use the app at once (``server.max_users``).
    api : Win32, optional
        The Win32 calls; the real ones by default.
    record : pathlib.Path, optional
        The file the first run writes its window to; `window_record` by
        default.
    wait : float
        Seconds to keep reading the file while it names no live window of
        the process it names.
    sleep, clock : callable
        Waiting and time, for tests.

    Returns
    -------
    Claim
        What to do next. For `Outcome.FRONT` the window has already been
        brought to the front.
    """
    if api is None:
        if sys.platform != "win32":
            return Claim(Outcome.FIRST)
        api = _RealWin32()
    sid = api.user_sid()
    if sid is None:
        _log.error("cannot read the SID of this user")
        return Claim(Outcome.FIRST)
    name = f"{ACCOUNT_MUTEX_PREFIX}{sid}"
    account, error = api.create_mutex(name)
    if account is None:
        _log.error("cannot create the mutex %s (error %d)", name, error)
        return Claim(Outcome.FIRST)
    if error == _ERROR_ALREADY_EXISTS:
        api.close_handle(account)
        return _hand_over(api, record or window_record(), wait, sleep, clock)
    for i in range(max_users):
        name = f"{USER_SLOT_PREFIX}{i}"
        slot, error = api.create_mutex(name)
        if slot is not None and error != _ERROR_ALREADY_EXISTS:
            return Claim(Outcome.FIRST, (account, slot))
        if slot is not None:
            api.close_handle(slot)
        elif error != _ERROR_ACCESS_DENIED:
            _log.error("cannot create the mutex %s (error %d)", name, error)
            return Claim(Outcome.FIRST, (account,))
    api.close_handle(account)
    return Claim(Outcome.IN_USE, message=limit_message(max_users))


def _hand_over(
    api: Win32,
    record: Path,
    wait: float,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> Claim:
    """Bring the window of this account's run to the front when it is in this session; otherwise it runs in another."""
    mine = api.session_id(api.current_pid())
    deadline = clock() + wait
    while True:
        hwnd = _live_window(api, record)
        if hwnd is not None:
            if mine is not None and api.session_id(api.window_pid(hwnd)) == mine:
                api.bring_to_front(hwnd)
                return Claim(Outcome.FRONT)
            return Claim(Outcome.IN_USE, message=SAME_ACCOUNT_MESSAGE)
        if clock() >= deadline:
            return Claim(Outcome.IN_USE, message=SAME_ACCOUNT_MESSAGE)
        sleep(_POLL_SECONDS)


def _live_window(api: Win32, record: Path) -> int | None:
    """Return the window the file names, when it exists and belongs to the process the file names."""
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
        hwnd = int(data["hwnd"])
        pid = int(data["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not api.is_window(hwnd) or api.window_pid(hwnd) != pid:
        return None
    return hwnd


def record_window(
    hwnd: int, pid: int | None = None, record: Path | None = None
) -> None:
    """Write the window of this run to the file a second run reads.

    Parameters
    ----------
    hwnd : int
        The handle of the window.
    pid : int, optional
        The id of the process that created the window; this process by
        default.
    record : pathlib.Path, optional
        The file; `window_record` by default.
    """
    record = record or window_record()
    record.parent.mkdir(parents=True, exist_ok=True)
    temporary = record.with_name(record.name + ".tmp")
    temporary.write_text(
        json.dumps({"hwnd": hwnd, "pid": os.getpid() if pid is None else pid}),
        encoding="utf-8",
    )
    # Replace in one step: a second run never reads half a file.
    os.replace(temporary, record)


class _RealWin32:
    """The Win32 calls, through ctypes."""

    def __init__(self) -> None:
        from ctypes import wintypes

        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        k, u = self._kernel32, self._user32
        k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        k.CreateMutexW.restype = ctypes.c_void_p
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        k.CloseHandle.restype = wintypes.BOOL
        k.ProcessIdToSessionId.argtypes = [
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        k.ProcessIdToSessionId.restype = wintypes.BOOL
        k.GetCurrentProcessId.argtypes = []
        k.GetCurrentProcessId.restype = wintypes.DWORD
        u.IsWindow.argtypes = [ctypes.c_void_p]
        u.IsWindow.restype = wintypes.BOOL
        u.IsIconic.argtypes = [ctypes.c_void_p]
        u.IsIconic.restype = wintypes.BOOL
        u.GetWindowThreadProcessId.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.DWORD),
        ]
        u.GetWindowThreadProcessId.restype = wintypes.DWORD
        u.SendMessageTimeoutW.argtypes = [
            ctypes.c_void_p,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
            wintypes.UINT,
            wintypes.UINT,
            ctypes.c_void_p,
        ]
        u.SendMessageTimeoutW.restype = wintypes.LPARAM
        u.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        u.SetForegroundWindow.restype = wintypes.BOOL
        self._advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        a = self._advapi32
        k.GetCurrentProcess.argtypes = []
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.LocalFree.argtypes = [ctypes.c_void_p]
        k.LocalFree.restype = ctypes.c_void_p
        a.OpenProcessToken.argtypes = [
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        a.OpenProcessToken.restype = wintypes.BOOL
        a.GetTokenInformation.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        a.GetTokenInformation.restype = wintypes.BOOL
        a.ConvertSidToStringSidW.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_wchar_p),
        ]
        a.ConvertSidToStringSidW.restype = wintypes.BOOL
        self._dword = wintypes.DWORD

    def create_mutex(self, name: str) -> tuple[int | None, int]:
        """Create or open a named mutex (`Win32.create_mutex`)."""
        ctypes.set_last_error(0)
        handle = self._kernel32.CreateMutexW(None, False, name)
        return handle or None, ctypes.get_last_error()

    def close_handle(self, handle: int) -> None:
        """Close a handle (`Win32.close_handle`)."""
        self._kernel32.CloseHandle(handle)

    def user_sid(self) -> str | None:
        """Read the user of this process's token as ``ConvertSidToStringSidW`` writes it (`Win32.user_sid`)."""
        k, a = self._kernel32, self._advapi32
        token = ctypes.c_void_p()
        if not a.OpenProcessToken(k.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
            return None
        try:
            size = self._dword(0)
            a.GetTokenInformation(token, _TOKEN_USER, None, 0, ctypes.byref(size))
            buffer = ctypes.create_string_buffer(size.value)
            if not a.GetTokenInformation(
                token, _TOKEN_USER, buffer, size, ctypes.byref(size)
            ):
                return None
            # TOKEN_USER starts with SID_AND_ATTRIBUTES, whose first field is the SID.
            sid = ctypes.c_void_p.from_buffer(buffer).value
            text = ctypes.c_wchar_p()
            if not a.ConvertSidToStringSidW(sid, ctypes.byref(text)):
                return None
            try:
                return text.value
            finally:
                k.LocalFree(text)
        finally:
            k.CloseHandle(token)

    def is_window(self, hwnd: int) -> bool:
        """``IsWindow`` (`Win32.is_window`)."""
        return bool(self._user32.IsWindow(hwnd))

    def window_pid(self, hwnd: int) -> int:
        """``GetWindowThreadProcessId`` (`Win32.window_pid`)."""
        pid = self._dword(0)
        self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    def session_id(self, pid: int) -> int | None:
        """``ProcessIdToSessionId`` (`Win32.session_id`)."""
        session = self._dword(0)
        if not self._kernel32.ProcessIdToSessionId(pid, ctypes.byref(session)):
            return None
        return session.value

    def current_pid(self) -> int:
        """``GetCurrentProcessId`` (`Win32.current_pid`)."""
        return self._kernel32.GetCurrentProcessId()

    def bring_to_front(self, hwnd: int) -> None:
        """Restore the window when minimized, then ``SetForegroundWindow`` (`Win32.bring_to_front`).

        The window restores itself on ``SC_RESTORE``, as when the user clicks
        it in the taskbar. ``ShowWindow(SW_RESTORE)`` from this process leaves
        WebView2 blank (white) after the user minimized the window.
        """
        if self._user32.IsIconic(hwnd):
            self._user32.SendMessageTimeoutW(
                hwnd,
                _WM_SYSCOMMAND,
                _SC_RESTORE,
                0,
                _SMTO_ABORTIFHUNG,
                _RESTORE_TIMEOUT_MS,
                None,
            )
        if not self._user32.SetForegroundWindow(hwnd):
            _log.warning("cannot bring the window to the front")
