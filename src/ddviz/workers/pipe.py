"""Tells whether a worker's stdin has something to read, without reading it.

The worker asks it between the modules it imports while it waits for its
task. It must not wait in a read meanwhile: on Windows, a thread blocked
reading the stdin pipe also blocks the loading of a DLL in another thread
(numpy's, while the worker imports it), until the task comes.
"""

from __future__ import annotations

import ctypes
import select
import sys
from typing import IO

# Win32 types, spelled with plain ctypes: ctypes.wintypes may not import off
# Windows, where this module must still import.
_HANDLE = ctypes.c_void_p
_DWORD = ctypes.c_uint32
_BOOL = ctypes.c_int


def has_input(stream: IO) -> bool:
    """Return whether reading `stream` would not wait: it has data, or it ended.

    Parameters
    ----------
    stream : file object
        A pipe the worker reads, with nothing read from it yet (its buffer is
        empty).

    Returns
    -------
    bool
        True when data or the end of the pipe is there, and when `stream` is
        not a pipe that can be asked (a read then is no worse than before).
    """
    if sys.platform == "win32":
        return _windows_has_input(stream)
    readable, _, _ = select.select([stream], [], [], 0)
    return bool(readable)


def _windows_has_input(stream: IO) -> bool:
    """Ask the pipe how many bytes wait in it (``PeekNamedPipe``); a failure means it ended or is no pipe."""
    import msvcrt

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    peek = k32.PeekNamedPipe
    peek.restype = _BOOL
    peek.argtypes = [
        _HANDLE,
        ctypes.c_void_p,
        _DWORD,
        ctypes.POINTER(_DWORD),
        ctypes.POINTER(_DWORD),
        ctypes.POINTER(_DWORD),
    ]
    waiting = _DWORD()
    handle = msvcrt.get_osfhandle(stream.fileno())
    if not peek(handle, None, 0, None, ctypes.byref(waiting), None):
        return True
    return waiting.value > 0
