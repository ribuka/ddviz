"""The private working set of a group of processes, on Windows.

A process's private working set is the physical memory it uses alone, so the
sum counts no page twice; pages shared between processes (such as a DLL's
code) count nowhere. On a Windows without ``PROCESS_MEMORY_COUNTERS_EX2`` a
process counts its whole working set instead. On other platforms every
function here returns None.
"""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Iterable

_IS_WINDOWS = sys.platform == "win32"

_HANDLE = ctypes.c_void_p
_DWORD = ctypes.c_uint32
_BOOL = ctypes.c_int

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_SYNCHRONIZE = 0x00100000
_WAIT_OBJECT_0 = 0
_WAIT_TIMEOUT = 0x102
# OpenProcess fails with this when no process has the id: it has ended.
_ERROR_INVALID_PARAMETER = 87


class _MemoryCounters(ctypes.Structure):
    """PROCESS_MEMORY_COUNTERS."""

    _fields_ = [
        ("cb", _DWORD),
        ("PageFaultCount", _DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


class _MemoryCountersEx2(ctypes.Structure):
    """PROCESS_MEMORY_COUNTERS_EX2."""

    _fields_ = [
        *_MemoryCounters._fields_,
        ("PrivateUsage", ctypes.c_size_t),
        ("PrivateWorkingSetSize", ctypes.c_size_t),
        ("SharedCommitUsage", ctypes.c_uint64),
    ]


def _kernel32() -> ctypes.WinDLL:
    """Return kernel32 with error reporting and the signatures used here."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    for name, restype, argtypes in [
        ("OpenProcess", _HANDLE, [_DWORD, _BOOL, _DWORD]),
        ("WaitForSingleObject", _DWORD, [_HANDLE, _DWORD]),
        ("K32GetProcessMemoryInfo", _BOOL, [_HANDLE, ctypes.c_void_p, _DWORD]),
        ("CloseHandle", _BOOL, [_HANDLE]),
    ]:
        function = getattr(k32, name)
        function.restype = restype
        function.argtypes = argtypes
    return k32


class _Gone(Exception):
    """The process has ended; it no longer counts."""


def _memory_counters(
    k32: ctypes.WinDLL, process: int, counters: ctypes.Structure
) -> bool:
    """Fill one of the memory counter structures of a process.

    Parameters
    ----------
    k32 : ctypes.WinDLL
        kernel32 (`_kernel32`).
    process : int
        An open handle of the process.
    counters : ctypes.Structure
        `_MemoryCounters` or `_MemoryCountersEx2`; its ``cb`` is set here.

    Returns
    -------
    bool
        Whether ``K32GetProcessMemoryInfo`` filled it.
    """
    counters.cb = ctypes.sizeof(counters)
    return bool(
        k32.K32GetProcessMemoryInfo(process, ctypes.byref(counters), counters.cb)
    )


def _private_working_set(k32: ctypes.WinDLL, pid: int) -> int:
    """Return the private working set of a running process in bytes.

    Where ``PROCESS_MEMORY_COUNTERS_EX2`` is not accepted, the whole working
    set (``WorkingSetSize``) is returned instead.

    Parameters
    ----------
    k32 : ctypes.WinDLL
        kernel32 (`_kernel32`).
    pid : int
        Process id.

    Returns
    -------
    int
        The private working set, or the working set without EX2.

    Raises
    ------
    _Gone
        The process has ended.
    OSError
        The process could not be measured, and it may still run.
    """
    process = k32.OpenProcess(
        _PROCESS_QUERY_LIMITED_INFORMATION | _SYNCHRONIZE, False, pid
    )
    if not process:
        error = ctypes.get_last_error()
        if error == _ERROR_INVALID_PARAMETER:
            raise _Gone
        raise ctypes.WinError(error)
    try:
        state = k32.WaitForSingleObject(process, 0)
        if state == _WAIT_OBJECT_0:
            raise _Gone
        if state != _WAIT_TIMEOUT:
            raise ctypes.WinError(ctypes.get_last_error())
        ex2 = _MemoryCountersEx2()
        if _memory_counters(k32, process, ex2):
            return ex2.PrivateWorkingSetSize
        counters = _MemoryCounters()
        if not _memory_counters(k32, process, counters):
            raise ctypes.WinError(ctypes.get_last_error())
        return counters.WorkingSetSize
    finally:
        k32.CloseHandle(process)


def total_private_working_set(pids: Iterable[int]) -> int | None:
    """Return the summed private working set of processes, each id counted once.

    A process that has ended since its id was listed is left out.

    Parameters
    ----------
    pids : iterable of int
        Process ids; a repeated id counts once.

    Returns
    -------
    int or None
        The sum in bytes; None when a process that may still run could not
        be measured, or off Windows.
    """
    if not _IS_WINDOWS:
        return None
    k32 = _kernel32()
    total = 0
    for pid in dict.fromkeys(pids):
        try:
            total += _private_working_set(k32, pid)
        except _Gone:
            continue
        except OSError:
            return None
    return total
