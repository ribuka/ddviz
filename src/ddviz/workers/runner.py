"""Hands tasks to standby worker processes and kills the one a newer task supersedes."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import IO

from ddviz.workers.jobs import WorkerJob
from ddviz.workers.system_memory import physical_memory

OnEvent = Callable[[int, dict], None]

_CREATE_NO_WINDOW = 0x08000000
# With this variable, the exe's bootloader shows no splash screen
# (ddviz.desktop.splash).
_NO_SPLASH = {"PYINSTALLER_SUPPRESS_SPLASH_SCREEN": "1"}
# Without this, numpy's OpenBLAS starts one thread per logical CPU less one at
# import, each committing about 32 MiB, which counts against the job's memory
# cap; a worker uses BLAS only for dot products (Spearman's ranks), as fast on
# one thread. A value set in the environment is kept.
_ONE_BLAS_THREAD = {"OPENBLAS_NUM_THREADS": "1"}
# Exit code of a fail-fast abort on Windows (STATUS_STACK_BUFFER_OVERRUN):
# polars (Rust) ends so when an allocation fails, as past the job's memory cap.
_FAIL_FAST = 0xC0000409


def worker_command(module: str) -> list[str]:
    """Return the command that starts a worker: the exe itself when frozen.

    Parameters
    ----------
    module : str
        The app's worker entry point, run with ``-m`` outside the exe.

    Returns
    -------
    list of str
        The command line.
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, "--worker"]
    return [sys.executable, "-m", module]


def exit_message(code: int, memory_limit: int | None) -> str:
    """Return the error shown for a worker that exited before ending its task.

    Parameters
    ----------
    code : int
        Exit code of the worker.
    memory_limit : int or None
        Cap on the workers' memory in bytes (`WorkerJob.memory_limit`).

    Returns
    -------
    str
        The message; for a fail-fast abort it also names the memory cap as
        the likely cause.
    """
    if code == _FAIL_FAST:
        return (
            f"The worker process exited abnormally (exit code 0x{code:08X}). "
            f"{_memory_cause(memory_limit)} "
            "Aggregating data with many rows can exceed the memory limit."
        )
    shown = f"0x{code:08X}" if code >= 0x80000000 else str(code)
    return f"The worker process exited abnormally (exit code {shown})"


def _memory_cause(memory_limit: int | None) -> str:
    """Return the sentence naming the memory cap a fail-fast abort likely exceeded."""
    if not memory_limit:
        return "It likely ran out of memory."
    limit = f"{memory_limit / 2**30:.1f} GB"
    total = physical_memory()
    if total:
        limit += f", {memory_limit / total * 100:.3g}% of physical memory"
    return f"It likely exceeded the memory limit ({limit})."


def _hand(process: subprocess.Popen, task: dict) -> None:
    """Write a task to a worker's stdin.

    A worker that died before its task cannot take it: its stdin is closed
    without the task, and its reader tells the exit like any other. Closing
    it here keeps the unwritten task from being written again, and failing
    again, when the file is collected.
    """
    try:
        process.stdin.write((json.dumps(task) + "\n").encode())
        process.stdin.flush()
    except OSError:
        with contextlib.suppress(OSError):
            process.stdin.close()


class _Running:
    """A task handed to a worker process."""

    def __init__(self, task_id: int, out: Path, process: subprocess.Popen) -> None:
        self.task_id = task_id
        self.out = out
        self.process = process
        self.cancelled = False
        # Whether it reported done or error: its worker may still be exiting,
        # or, in a pool that reuses its workers, wait for the next task.
        self.finished = False

    def live(self) -> bool:
        """Return whether the task is still running: not finished, and its worker alive."""
        return not self.finished and self.process.poll() is None


class Standbys:
    """Keeps standby workers that every pool sharing it takes its tasks' workers from.

    Each worker is started ahead, so that a task does not wait for the
    import of polars. Taking one starts another first, so that the same
    number of them keep waiting; a task taken right after another goes to a
    worker started before the first, not to the one started for it.

    `sleep` kills the standby workers, so that their memory goes back to
    the OS while no task runs. The next `take` then starts them again, one
    more than the count, and returns the one started first: its task waits
    for that start.

    Parameters
    ----------
    job : WorkerJob
        Job the workers join.
    log : file object
        Where the workers' stderr goes.
    command : list of str
        Command starting a worker (`worker_command`).
    count : int, optional
        Number of standby workers, 1 or more; 1 by default.
    """

    def __init__(self, job: WorkerJob, log: IO[bytes], command: list[str], count: int = 1) -> None:
        self._job = job
        self._log = log
        self._command = command
        self._count = count
        self._lock = threading.Lock()
        self._closed = False
        # Oldest first: the next task goes to the head.
        self._processes: deque[subprocess.Popen] = deque()
        for _ in range(count):
            self._processes.append(self._spawn())

    @property
    def memory_limit(self) -> int | None:
        """Return the cap on the workers' memory in bytes (`WorkerJob.memory_limit`)."""
        return self._job.memory_limit

    def _spawn(self) -> subprocess.Popen:
        """Start a standby worker inside the job."""
        flags = _CREATE_NO_WINDOW if sys.platform == "win32" else 0
        process = subprocess.Popen(
            self._command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._log,
            creationflags=flags | self._job.creationflags,
            # The worker is the same exe: without _NO_SPLASH, it shows the splash.
            env={**_ONE_BLAS_THREAD, **os.environ, **_NO_SPLASH},
        )
        try:
            self._job.adopt(process.pid)
        except OSError:
            process.kill()
            raise
        return process

    def take(self) -> subprocess.Popen:
        """Return the standby worker started first, starting the next one first.

        Call it from inside a pool's lock, never the other way round.

        Returns
        -------
        subprocess.Popen
            The worker; the caller hands it its task and owns it from then on.

        Raises
        ------
        RuntimeError
            After `close`: a worker started then would never be killed.
        """
        with self._lock:
            if self._closed:
                raise RuntimeError("the standby workers are closed")
            # Start the next standby before handing the task (all of them
            # after `sleep`): a start that fails then fails before any task
            # is handed.
            while len(self._processes) <= self._count:
                self._processes.append(self._spawn())
            return self._processes.popleft()

    def sleep(self) -> None:
        """Kill the standby workers, so that their memory goes back to the OS; the next `take` starts them again.

        The workers already taken, running a task or kept to answer the
        next, are left.
        """
        with self._lock:
            self._kill()

    def close(self) -> None:
        """Kill the standby workers; call once every pool sharing them is closed."""
        with self._lock:
            self._closed = True
            self._kill()

    def _kill(self) -> None:
        """Kill every standby worker; call under the lock."""
        while self._processes:
            process = self._processes.popleft()
            process.kill()
            process.wait()


class WorkerPool:
    """Runs at most one task at a time, each in a worker taken from the standbys it shares.

    Submitting a task kills the running one and hands the task to a worker
    taken from the standbys (`Standbys.take`). Once closed, the pool takes
    no worker: a task submitted then ends cancelled at once.

    A pool that reuses its workers hands the next task to the worker that
    answered the last one while that worker is alive, and takes a standby
    for when it is not (it was killed by a newer task or a cancel, or it
    exited). It hands each task with ``"reuse": true``, which tells the
    worker to keep reading tasks after answering it. `release` kills the
    kept worker.

    Parameters
    ----------
    root : pathlib.Path
        Directory under which each task gets its own output directory.
    on_event : callable
        Called from a reader thread with the task id and each protocol message
        of the task (``progress``, ``done``, ``error``), and with
        ``{"type": "cancelled"}`` when a newer task kills it.
    standbys : Standbys
        The standby workers the pool takes its workers from; other pools
        may share them.
    reuse : bool, optional
        Whether a worker that answered a task (``done`` or ``error``) takes
        the next one. False (the default) leaves it to exit and hands every
        task to a new worker.
    """

    def __init__(self, root: Path, on_event: OnEvent, standbys: Standbys, *, reuse: bool = False) -> None:
        self._root = root
        self._on_event = on_event
        self._standbys = standbys
        self._reuse = reuse
        self._lock = threading.Lock()
        self._next_id = 0
        self._running: _Running | None = None
        self._closed = False

    def _cancel(self, running: _Running) -> None:
        """Kill a running task and remove its output."""
        running.cancelled = True
        running.process.kill()
        running.process.wait()
        shutil.rmtree(running.out, ignore_errors=True)
        self._on_event(running.task_id, {"type": "cancelled"})

    def cancel(self) -> None:
        """Kill the running task, if any; its waiter gets ``{"type": "cancelled"}``."""
        with self._lock:
            if self._running is not None and self._running.live():
                self._cancel(self._running)

    def release(self) -> None:
        """Kill the worker kept to answer the next task, if any, so that its memory goes back to the OS.

        A running task is left to run; the standby stays. The next task goes
        to the standby, as after a kept worker that exited.
        """
        with self._lock:
            running = self._running
            if running is not None and running.finished and running.process.poll() is None:
                running.process.kill()
                running.process.wait()

    def submit(self, task: dict) -> int:
        """Run a task, killing the running one.

        Parameters
        ----------
        task : dict
            The task without ``"out"``, which the pool fills in.

        Returns
        -------
        int
            The task id; the task writes into ``root / str(id)``. After
            `close`, the task ends ``{"type": "cancelled"}`` without a worker.
        """
        with self._lock:
            self._next_id += 1
            task_id = self._next_id
            if self._closed:
                self._on_event(task_id, {"type": "cancelled"})
                return task_id
            # A finished task keeps its output, though its worker still exits.
            if self._running is not None and self._running.live():
                self._cancel(self._running)
            out = self._root / str(task_id)
            process = self._answered() or self._standbys.take()
            running = _Running(task_id, out, process)
            self._running = running
            handed = {**task, "out": str(out)}
            if self._reuse:
                handed["reuse"] = True
            _hand(process, handed)
        threading.Thread(target=self._read, args=(running,), daemon=True).start()
        return task_id

    def _answered(self) -> subprocess.Popen | None:
        """Return the worker that answered the last task, when the pool reuses it and it is alive."""
        running = self._running
        if not self._reuse or running is None or not running.finished:
            return None
        return running.process if running.process.poll() is None else None

    def _read(self, running: _Running) -> None:
        """Forward the protocol messages of a task until it ends.

        It ends when its worker exits or, in a pool that reuses its workers,
        when it reports ``done`` or ``error``: the worker's next lines are the
        next task's, which its own reader forwards.
        """
        # The worker is started with ``stdout=subprocess.PIPE``.
        assert running.process.stdout is not None
        for line in running.process.stdout:
            message = json.loads(line)
            # Under the lock, so that a task is either cancelled or finished,
            # and a reused worker gets its next task only once this reader
            # reads no more of its lines.
            with self._lock:
                if message["type"] == "ready" or running.cancelled:
                    continue
                running.finished |= message["type"] in ("done", "error")
                self._on_event(running.task_id, message)
                answered = running.finished and self._reuse
            if answered:
                return
        code = running.process.wait()
        if not running.finished and not running.cancelled:
            self._on_event(
                running.task_id,
                {
                    "type": "error",
                    "message": exit_message(code, self._standbys.memory_limit),
                },
            )

    def close(self) -> None:
        """Kill the last task's worker (running, or kept to be reused); later tasks end cancelled.

        The standbys are left: `Standbys.close` kills them once every pool
        sharing them is closed.
        """
        with self._lock:
            self._closed = True
            process = self._running and self._running.process
            if process is not None and process.poll() is None:
                process.kill()
                process.wait()
