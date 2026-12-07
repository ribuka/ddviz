"""The machine's physical memory: its total, and the share of it that is free.

Off Windows nothing is known and every function returns None.
"""

from __future__ import annotations

import ctypes
import sys

_IS_WINDOWS = sys.platform == "win32"


class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_uint32),
        ("dwMemoryLoad", ctypes.c_uint32),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _status() -> _MemoryStatus | None:
    """Return ``GlobalMemoryStatusEx``, or None off Windows.

    Raises
    ------
    OSError
        When the call fails.
    """
    if not _IS_WINDOWS:
        return None
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GlobalMemoryStatusEx.restype = ctypes.c_int
    k32.GlobalMemoryStatusEx.argtypes = [ctypes.c_void_p]
    status = _MemoryStatus()
    status.dwLength = ctypes.sizeof(status)
    if not k32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise ctypes.WinError(ctypes.get_last_error())
    return status


def physical_memory() -> int | None:
    """Return the physical memory in bytes, or None off Windows.

    Returns
    -------
    int or None
        Total physical memory.
    """
    status = _status()
    return None if status is None else status.ullTotalPhys


def free_memory_ratio() -> float | None:
    """Return the share of the physical memory that is free now, or None off Windows.

    Returns
    -------
    float or None
        Available over total physical memory, from 0 to 1.
    """
    status = _status()
    return None if status is None else status.ullAvailPhys / status.ullTotalPhys
