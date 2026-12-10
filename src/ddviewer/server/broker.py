"""Hands the table's tasks to the child processes and awaits their ends from the event loop.

Three pools of children (`ddcommon.workers.runner.WorkerPool`):
``"table"`` (the table's columns and its reads), ``"stats"`` (a column's
summary, and the page's check of an expression filter of the rows) and ``"transform"`` (making a transform and checking the types of
an expression). The page sends a read and a summary at the same time, and
submitting a task to a pool kills the task running in it, so a summary
never kills a read (as ddviz's #544), and neither kills a transform. A newer
read kills an older one: the page uses the answer of the latest ``seq``
only. The transforms' routes keep a transform from being killed
(`ddviewer.server.transforms`). The ``table`` pool reuses its child: the
child that answered a read answers the next one with the reader it keeps
(`ddviewer.compute.table`), unless a newer read or a cancel killed it.

ddviz's ``TaskBroker`` is not shared: it has six pools, the progress events
and the heavy tasks' slots, none of which the Viewer needs.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
from collections.abc import Callable
from pathlib import Path
from typing import IO, Literal

from ddcommon.workers.jobs import WorkerJob
from ddcommon.workers.runner import WorkerPool, worker_command
from ddviewer.workers.worker import REUSE

Pool = Literal["table", "stats", "transform"]
POOLS: tuple[Pool, ...] = ("table", "stats", "transform")
#: The pools whose child answers task after task.
REUSED: tuple[Pool, ...] = ("table",)
#: The children's entry point, run with ``-m`` outside the exe (`worker_command`).
WORKER_MODULE = "ddviewer.workers.worker"
ENDS = ("done", "error", "cancelled")


class TableBroker:
    """Submits the table's tasks to the pools, resolves the request waiting on each, and cancels a request by its ``seq``.

    Parameters
    ----------
    root : pathlib.Path
        Directory under which each pool's tasks get their output directory
        (the Viewer's tasks answer in their ``done`` message and write none).
    """

    def __init__(self, root: Path) -> None:
        self._root = root
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pools: dict[Pool, WorkerPool] = {}
        self._waiting: dict[tuple[Pool, int], asyncio.Future] = {}
        # Ends that came before their request waited on them.
        self._ended: dict[tuple[Pool, int], dict] = {}
        # The ``seq`` and task id of the task each pool runs: a cancel kills
        # the pool's task only while it is that ``seq``'s. Under the lock with
        # the pools' submits and cancels, so that a cancel never kills a newer
        # task submitted meanwhile.
        self._running: dict[Pool, tuple[int | None, int]] = {}
        self._lock = threading.Lock()

    def start(
        self,
        job: WorkerJob,
        log: IO[bytes],
        make_pool: Callable[..., WorkerPool] = WorkerPool,
    ) -> None:
        """Start the pools; call from the event loop.

        Parameters
        ----------
        job : WorkerJob
            Job the children join.
        log : file object
            Where the children's stderr goes.
        make_pool : callable, optional
            Builds a pool like `WorkerPool`, with its keyword ``reuse``.
        """
        self._loop = asyncio.get_running_loop()
        command = worker_command(WORKER_MODULE)
        self._pools = {
            pool: make_pool(
                self._root / pool,
                self._on_event(pool),
                job,
                log,
                [*command, REUSE] if pool in REUSED else command,
                reuse=pool in REUSED,
            )
            for pool in POOLS
        }

    def close(self) -> None:
        """Kill every child of the pools."""
        for pool in self._pools.values():
            pool.close()

    def _on_event(self, pool: Pool) -> Callable[[int, dict], None]:
        """Return the handler of a pool's messages (called from its reader threads)."""

        def handle(task_id: int, message: dict) -> None:
            # The loop closed: the server stopped and killed the child.
            with contextlib.suppress(RuntimeError):
                self._loop.call_soon_threadsafe(self._deliver, pool, task_id, message)

        return handle

    def _deliver(self, pool: Pool, task_id: int, message: dict) -> None:
        """Resolve the request waiting on a task that ended."""
        if message["type"] not in ENDS:
            return
        with self._lock:
            if self._running.get(pool, (None, 0))[1] == task_id:
                del self._running[pool]
        future = self._waiting.get((pool, task_id))
        if future is None:
            self._ended[pool, task_id] = message
        elif not future.done():
            future.set_result(message)

    def _submit(self, pool: Pool, task: dict, seq: int | None) -> int:
        """Submit a task to a pool and note its ``seq``; return its task id."""
        with self._lock:
            task_id = self._pools[pool].submit(task)
            self._running[pool] = (seq, task_id)
        return task_id

    async def run(self, pool: Pool, task: dict, seq: int | None) -> dict:
        """Submit a task to a pool and wait for its end.

        Parameters
        ----------
        pool : {"table", "stats", "transform"}
            The pool to run it in.
        task : dict
            The task (`ddviewer.shared.tasks.TableTask.to_dict`).
        seq : int or None
            The page's ``seq`` of the request, which `cancel` names; None for
            a request that is not cancelled (the table's columns).

        Returns
        -------
        dict
            The task's last message: ``{"type": "done", "answer": ...}``,
            ``{"type": "error", "message": ...}``, or ``{"type":
            "cancelled"}`` when a newer task of the pool or a cancel killed it.
        """
        task_id = await asyncio.to_thread(self._submit, pool, task, seq)
        key = (pool, task_id)
        # The task may have ended before its future was registered.
        if key in self._ended:
            return self._ended.pop(key)
        future = self._loop.create_future()
        self._waiting[key] = future
        try:
            return await future
        finally:
            self._waiting.pop(key, None)

    def _cancel(self, seq: int) -> bool:
        """Kill the tasks of ``seq`` the pools run; return whether there was one."""
        with self._lock:
            pools = [pool for pool, (running, _) in self._running.items() if running == seq]
            for pool in pools:
                self._pools[pool].cancel()
        return bool(pools)

    async def cancel(self, seq: int) -> bool:
        """Kill the task of a request by its ``seq``, if a pool runs it.

        Parameters
        ----------
        seq : int
            The page's ``seq`` of the read or summary.

        Returns
        -------
        bool
            Whether a pool ran it; its request then ends as cancelled. A
            request whose task has not started or has ended is left as it is.
        """
        return await asyncio.to_thread(self._cancel, seq)

    def _cancel_pool(self, pool: Pool) -> None:
        """Kill the task a pool runs, if any."""
        with self._lock:
            if pool in self._running:
                self._pools[pool].cancel()

    async def cancel_pool(self, pool: Pool) -> None:
        """Kill the task a pool runs, whatever its ``seq``; its request then ends as cancelled.

        Parameters
        ----------
        pool : {"table", "stats", "transform"}
            The pool.
        """
        await asyncio.to_thread(self._cancel_pool, pool)
