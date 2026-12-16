"""Tests of the summed private working set of processes."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator

import pytest

from ddviz.workers import workingset
from ddviz.workers.workingset import total_private_working_set

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")

# A child that imports numpy (its DLLs are pages it shares), says its own id,
# and waits for its stdin to close. Its id is not the Popen's in a venv, whose
# python.exe starts the real interpreter as a child.
_NUMPY_CHILD = (
    "import os, sys\nimport numpy\nprint(os.getpid(), flush=True)\nsys.stdin.read()\n"
)


class _Kernel32:
    """kernel32 that records the memory counters it fills, and may refuse EX2.

    Parameters
    ----------
    refuse_ex2 : bool
        Fail ``K32GetProcessMemoryInfo`` when ``cb`` is 96 (the size of
        ``PROCESS_MEMORY_COUNTERS_EX2``), as a Windows without it does.
    """

    def __init__(self, refuse_ex2: bool) -> None:
        self._real = workingset._kernel32()
        self._refuse_ex2 = refuse_ex2
        #: The counter structures filled, in the order of the calls.
        self.filled: list[object] = []

    def __getattr__(self, name: str) -> object:
        return getattr(self._real, name)

    def K32GetProcessMemoryInfo(self, process: int, counters: object, cb: int) -> int:
        if self._refuse_ex2 and cb == 96:
            return 0
        ok = self._real.K32GetProcessMemoryInfo(process, counters, cb)
        if ok:
            self.filled.append(counters._obj)  # the structure behind byref
        return ok


@pytest.fixture
def numpy_child() -> Iterator[int]:
    """Yield the id of a running child process that has imported numpy."""
    child = subprocess.Popen(
        [sys.executable, "-c", _NUMPY_CHILD],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        yield int(child.stdout.readline())
    finally:
        child.stdin.close()
        child.wait(timeout=30)
        child.stdout.close()


@windows
def test_a_running_process_has_a_working_set() -> None:
    """The running test process takes some physical memory."""
    assert total_private_working_set([os.getpid()]) > 1024**2


def _private_and_working_set(
    pid: int, monkeypatch: pytest.MonkeyPatch
) -> tuple[int, int]:
    """Return a process's counted private working set and the working set read in the same call."""
    k32 = _Kernel32(refuse_ex2=False)
    monkeypatch.setattr(workingset, "_kernel32", lambda: k32)
    private = total_private_working_set([pid])
    (counters,) = k32.filled
    assert private is not None
    return private, counters.WorkingSetSize


@windows
def test_this_process_counts_at_most_its_working_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The test process counts more than 0, and no more than its working set (shared pages are left out)."""
    private, working_set = _private_and_working_set(os.getpid(), monkeypatch)
    assert 0 < private <= working_set


@windows
def test_a_child_with_numpy_counts_at_most_its_working_set(
    numpy_child: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A child that loaded numpy's DLLs counts more than 0, and no more than its working set."""
    private, working_set = _private_and_working_set(numpy_child, monkeypatch)
    assert 0 < private <= working_set


@windows
def test_without_ex2_a_process_counts_its_working_set(
    numpy_child: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where PROCESS_MEMORY_COUNTERS_EX2 is refused, the working set is counted instead."""
    k32 = _Kernel32(refuse_ex2=True)
    monkeypatch.setattr(workingset, "_kernel32", lambda: k32)
    total = total_private_working_set([numpy_child])
    (counters,) = k32.filled
    assert total is not None
    assert total == counters.WorkingSetSize > 0


@windows
def test_a_process_that_ended_after_listing_is_left_out() -> None:
    """An ended process counts nothing; the others still count."""
    ended = subprocess.Popen([sys.executable, "-c", "pass"])
    ended.wait()  # the Popen holds its handle, so the id stays the ended process's
    assert total_private_working_set([ended.pid]) == 0
    assert total_private_working_set([ended.pid, os.getpid()]) > 0


def test_each_id_counts_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A repeated id is measured once."""
    measured: list[int] = []

    def fake(_: object, pid: int) -> int:
        measured.append(pid)
        return pid * 100

    monkeypatch.setattr(workingset, "_IS_WINDOWS", True)
    monkeypatch.setattr(workingset, "_kernel32", lambda: None)
    monkeypatch.setattr(workingset, "_private_working_set", fake)
    assert total_private_working_set([1, 2, 1, 2, 3]) == 600
    assert measured == [1, 2, 3]


def test_ended_processes_drop_out_and_a_failure_makes_it_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An ended process is left out; one that may run but cannot be measured makes the sum None."""

    def fake(_: object, pid: int) -> int:
        if pid == 2:
            raise workingset._Gone
        if pid == 3:
            raise PermissionError("denied")
        return 10

    monkeypatch.setattr(workingset, "_IS_WINDOWS", True)
    monkeypatch.setattr(workingset, "_kernel32", lambda: None)
    monkeypatch.setattr(workingset, "_private_working_set", fake)
    assert total_private_working_set([1, 2]) == 10
    assert total_private_working_set([1, 2, 3]) is None


def test_off_windows_it_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    """Off Windows nothing is measured."""
    monkeypatch.setattr(workingset, "_IS_WINDOWS", False)
    assert total_private_working_set([os.getpid()]) is None
