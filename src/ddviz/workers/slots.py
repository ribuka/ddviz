r"""The machine-wide slots of the heavy tasks: at most ``server.max_heavy_jobs`` UI processes run them at once.

Each slot is a named mutex, ``Global\ddviz-heavy-<i>``, that every user may
open: its security descriptor lets Authenticated Users wait on it and release
it. A process takes one slot while any of its heavy tasks runs, and its other
heavy tasks share that slot; the last to end gives it back. A mutex, not a
semaphore: the OS releases a mutex whose owner ends without giving it back,
and the next waiter learns it (``WAIT_ABANDONED``), where a semaphore would
stay short of one.

A mutex belongs to the thread that took it, so one thread per process waits
for, holds and gives back the slot; the callers only send it commands.

Off Windows, and with no slots (one user), every request succeeds at once.
"""

from __future__ import annotations

import ctypes
import logging
import queue
import sys
import threading

_log = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"

HEAVY_SLOT_PREFIX = "Global\\ddviz-heavy-"

# Authenticated Users may wait on a slot and release it (SYNCHRONIZE |
# MUTEX_MODIFY_STATE); the system has every right.
_SDDL = "D:(A;;0x00100001;;;AU)(A;;GA;;;SY)"
_ACCESS = 0x00100001
_SDDL_REVISION_1 = 1
_WAIT_TIMEOUT = 0x102
_WAIT_ABANDONED_0 = 0x80
# How long one wait lasts before the request is checked for cancellation.
_WAIT_MS = 200


class HeavySlots:
    """Holds one machine-wide slot while this process runs heavy tasks.

    Parameters
    ----------
    count : int or None
        Number of slots on the machine (``server.max_heavy_jobs``); None for
        none, when the machine has one user: every request succeeds at once.
    prefix : str, optional
        Name of the slots before their index; tests give their own.
    """

    def __init__(self, count: int | None, prefix: str = HEAVY_SLOT_PREFIX) -> None:
        self._count = count if _IS_WINDOWS else None
        self._prefix = prefix
        self._commands: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def acquire(self, cancelled: threading.Event) -> bool:
        """Take a slot, or share the one this process holds; block until either.

        Parameters
        ----------
        cancelled : threading.Event
            Set to give up waiting.

        Returns
        -------
        bool
            True when the slot is held (pair it with `release`); False when
            `cancelled` was set first.
        """
        if self._count is None:
            return True
        done: queue.Queue = queue.Queue()
        self._send(("acquire", cancelled, done))
        return done.get()

    def release(self) -> None:
        """Give back one share of the slot; the last gives the slot back to the machine."""
        if self._count is not None:
            self._send(("release", None, None))

    def close(self) -> None:
        """Give back the slot if held, close the mutexes and end the thread."""
        with self._lock:
            thread = self._thread
        if thread is not None:
            self._commands.put(("close", None, None))
            thread.join()

    def _send(self, command: tuple) -> None:
        """Hand a command to the thread that owns the slot, starting it the first time."""
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._own, daemon=True)
                self._thread.start()
        self._commands.put(command)

    def _own(self) -> None:
        """Wait for, hold and give back the slot, as the commands say, until closed."""
        mutexes = _Mutexes()
        handles = [
            h
            for h in (mutexes.open(f"{self._prefix}{i}") for i in range(self._count))
            if h is not None
        ]
        held, index = 0, None
        while True:
            kind, cancelled, done = self._commands.get()
            if kind == "acquire":
                if held:
                    held += 1
                    done.put(True)
                    continue
                ok, index = mutexes.wait_any(handles, cancelled)
                held = int(ok)
                done.put(ok)
            elif kind == "release":
                held = max(held - 1, 0)
                if held == 0 and index is not None:
                    mutexes.release(handles[index])
                    index = None
            else:
                if held and index is not None:
                    mutexes.release(handles[index])
                for handle in handles:
                    mutexes.close(handle)
                return


class _Mutexes:
    """The Win32 calls on the slots, through ctypes."""

    def __init__(self) -> None:
        from ctypes import wintypes

        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        k, a = self._kernel32, self._advapi32
        k.CreateMutexExW.argtypes = [
            ctypes.c_void_p,
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        k.CreateMutexExW.restype = ctypes.c_void_p
        k.WaitForMultipleObjects.argtypes = [
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.BOOL,
            wintypes.DWORD,
        ]
        k.WaitForMultipleObjects.restype = wintypes.DWORD
        k.ReleaseMutex.argtypes = [ctypes.c_void_p]
        k.ReleaseMutex.restype = wintypes.BOOL
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        k.CloseHandle.restype = wintypes.BOOL
        k.LocalFree.argtypes = [ctypes.c_void_p]
        k.LocalFree.restype = ctypes.c_void_p
        a.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_void_p,
        ]
        a.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL

        class _SecurityAttributes(ctypes.Structure):
            _fields_ = [
                ("nLength", wintypes.DWORD),
                ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wintypes.BOOL),
            ]

        self._attributes_type = _SecurityAttributes

    def open(self, name: str) -> int | None:
        """Create the slot, or open it when another process made it; None when neither works."""
        k, a = self._kernel32, self._advapi32
        descriptor = ctypes.c_void_p()
        if not a.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            _SDDL, _SDDL_REVISION_1, ctypes.byref(descriptor), None
        ):
            _log.error("cannot build the security of %s (error %d)", name, ctypes.get_last_error())
            return None
        try:
            attributes = self._attributes_type(
                ctypes.sizeof(self._attributes_type), descriptor, False
            )
            handle = k.CreateMutexExW(ctypes.byref(attributes), name, 0, _ACCESS)
        finally:
            k.LocalFree(descriptor)
        if not handle:
            _log.error("cannot open the slot %s (error %d)", name, ctypes.get_last_error())
            return None
        return handle

    def wait_any(
        self, handles: list[int], cancelled: threading.Event
    ) -> tuple[bool, int | None]:
        """Wait until one of `handles` is this thread's, or `cancelled` is set.

        Returns
        -------
        tuple
            ``(True, index)`` of the slot taken (also when its last owner
            ended without giving it back); ``(False, None)`` when cancelled;
            ``(True, None)`` when there is no slot to wait on or the wait
            fails, so the task runs rather than blocks.
        """
        if not handles:
            return True, None
        array = (ctypes.c_void_p * len(handles))(*handles)
        while True:
            result = self._kernel32.WaitForMultipleObjects(
                len(handles), array, False, _WAIT_MS
            )
            if result < len(handles):
                return True, result
            if _WAIT_ABANDONED_0 <= result < _WAIT_ABANDONED_0 + len(handles):
                return True, result - _WAIT_ABANDONED_0
            if result != _WAIT_TIMEOUT:
                _log.error("cannot wait for a slot (error %d)", ctypes.get_last_error())
                return True, None
            if cancelled.is_set():
                return False, None

    def release(self, handle: int) -> None:
        """Give back a slot this thread holds."""
        if not self._kernel32.ReleaseMutex(handle):
            _log.error("cannot release a slot (error %d)", ctypes.get_last_error())

    def close(self, handle: int) -> None:
        """Close a slot's handle."""
        self._kernel32.CloseHandle(handle)
