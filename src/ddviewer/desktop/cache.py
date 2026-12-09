r"""The process's own folder for the table's caches, ``%LOCALAPPDATA%\ddviewer\cache\<process id>``.

The reader of the large table writes its caches of sorts and filters in the
folder the app gives and never removes them. Each process has a folder of
its own, so that one process never removes the caches another uses: it is
made at the start and removed at the end, and at the start the folders of
processes that no longer run (a process that crashed) are removed. A folder
whose process id was reused by another running process stays until that
process ends; this is accepted.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259
_ERROR_ACCESS_DENIED = 5


def process_alive(pid: int) -> bool:
    """Return whether a process runs.

    On Windows, ``OpenProcess`` and ``GetExitCodeProcess`` (``STILL_ACTIVE``);
    a process that exists but cannot be opened (another user's) counts as
    running. Elsewhere, ``os.kill(pid, 0)``.

    Parameters
    ----------
    pid : int
        The process id.

    Returns
    -------
    bool
        Whether it runs.
    """
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.OpenProcess.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
    k32.GetExitCodeProcess.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32))
    k32.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
    if not handle:
        return ctypes.get_last_error() == _ERROR_ACCESS_DENIED
    try:
        code = ctypes.c_uint32()
        return bool(k32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == _STILL_ACTIVE
    finally:
        k32.CloseHandle(handle)


def remove_stale(root: Path, alive: Callable[[int], bool]) -> None:
    """Remove the folders of `root` named after a process id whose process does not run.

    Parameters
    ----------
    root : pathlib.Path
        The ``cache`` folder, which may not exist.
    alive : callable
        Whether the process of an id runs (`process_alive`).

    Notes
    -----
    Other names are left as they are. A file that cannot be removed is
    skipped.
    """
    if not root.is_dir():
        return
    for folder in root.iterdir():
        if folder.is_dir() and folder.name.isdecimal() and not alive(int(folder.name)):
            shutil.rmtree(folder, ignore_errors=True)


@contextmanager
def process_cache(base: Path, alive: Callable[[int], bool] = process_alive) -> Generator[Path]:
    """Make the process's own cache folder for the run, removing the stale ones first.

    Parameters
    ----------
    base : pathlib.Path
        The Viewer's directory (`ddviewer.desktop.appdir.app_dir`).
    alive : callable, optional
        Whether the process of an id runs.

    Yields
    ------
    pathlib.Path
        ``base / "cache" / <this process's id>``, which exists; it is
        removed when the run ends (a file that cannot be removed is skipped).
    """
    root = base / "cache"
    remove_stale(root, alive)
    own = root / str(os.getpid())
    own.mkdir(parents=True, exist_ok=True)
    try:
        yield own
    finally:
        shutil.rmtree(own, ignore_errors=True)
