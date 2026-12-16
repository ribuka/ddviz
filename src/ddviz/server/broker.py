"""Runs tasks in the server's worker pools and awaits their ends from the event loop.

The server has seven pools, so that one kind of task never kills another:
``"plot"`` (schema, conversion, plots and selections), ``"table"`` (the
conversions of the columns the table reads, and the plot's data to save),
``"tableread"`` (the columns and the reads of the table of the selected rows
and of every row), ``"tablestats"`` (the summaries of the table's columns,
which the page asks for while it reads), ``"summary"`` (the filter pane's
summaries and the share of non-null values), ``"levels"`` (the index and the
searches of a filter card's levels) and ``"check"`` (the check of the types
of a flag by expression as it is typed). Submitting a task to a pool kills
the task running in it.

The ``tableread`` pool reuses its worker (`REUSED`): the worker that
answered a read answers the next one with the reader it keeps
(`ddviz.compute.tasks.largetable`), until a newer read or a cancel kills
it, or `release` stops it (`ddviz.server.tableidle`). The other pools hand
every task to a new worker.

The pools share `STANDBYS` standby workers
(`ddviz.workers.runner.Standbys`): a task of any pool goes to the one
started first, and another starts in its place. `STANDBYS` is the most
tasks the end-to-end tests submit within 0.4 seconds, the time a worker of
the exe takes to start (``docs/spec/architecture.md``); a task past them
waits for the start of its worker.

Once no task ran in any pool for ``workers.idle_minutes`` minutes, the
standby workers stop (`sleep_standbys`, `ddviz.server.workeridle`), so that
their memory goes back to the OS; the next task starts them again, and
waits for the start of its worker. A task counts from the start of `TaskBroker.run` to
its end, its wait to be let in included.

A task of the plot, table, tableread and tablestats pools is heavy: it waits
for a machine-wide slot and for free memory first
(`ddviz.server.admission.Admission`). A newer task
of the same pool, or a cancel, ends a task still waiting as cancelled.
"""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Literal

from ddviz.server.admission import HEAVY_POOLS, Admission
from ddviz.server.tableidle import Schedule
from ddviz.server.workeridle import WorkerIdle
from ddviz.shared.manifest import read_manifest
from ddviz.shared.tasks import Task, task_to_dict
from ddviz.workers.jobs import WorkerJob
from ddviz.workers.runner import Standbys, WorkerPool, worker_command

Pool = Literal["plot", "table", "tableread", "tablestats", "summary", "levels", "check"]
# The workers' entry point, run with ``-m`` outside the exe (`worker_command`).
WORKER_MODULE = "ddviz.workers.worker"
# Directory of each pool's task outputs under the server's root.
DIRS: dict[Pool, str] = {
    "plot": "tasks",
    "table": "table",
    "tableread": "tableread",
    "tablestats": "tablestats",
    "summary": "summary",
    "levels": "levels",
    "check": "check",
}
#: The pools whose worker runs task after task.
REUSED: frozenset[Pool] = frozenset({"tableread"})
#: The number of standby workers every pool shares.
STANDBYS = 4
ENDS = ("done", "error", "cancelled")


@dataclass(frozen=True)
class TaskEnd:
    """The last message of a task and where it wrote its result.

    Parameters
    ----------
    task_id : int
        Id of the task in its pool.
    out : pathlib.Path
        Directory the task wrote into.
    message : dict
        ``{"type": "done" | "error" | "cancelled", ...}``.
    """

    task_id: int
    out: Path
    message: dict

    @property
    def type(self) -> str:
        """Return ``"done"``, ``"error"`` or ``"cancelled"``."""
        return self.message["type"]

    @property
    def error(self) -> str:
        """Return the error message, or the type when there is none."""
        return self.message.get("message", self.type)

    def discard(self) -> None:
        """Remove the task's directory."""
        shutil.rmtree(self.out, ignore_errors=True)

    def take(self) -> dict:
        """Read the task's manifest and remove its directory.

        Returns
        -------
        dict
            The manifest.
        """
        manifest = read_manifest(self.out)
        self.discard()
        return manifest


class TaskBroker:
    """Submits tasks to the worker pools and resolves each request waiting on one.

    Parameters
    ----------
    root : pathlib.Path
        Directory under which each pool writes its task outputs (`DIRS`).
    """

    def __init__(self, root: Path) -> None:
        self._root = root
        self._loop: asyncio.AbstractEventLoop | None = None
        self._standbys: Standbys | None = None
        self._pools: dict[Pool, WorkerPool] = {}
        self._waiting: dict[tuple[Pool, int], asyncio.Future] = {}
        # Ends that came before their request waited on them.
        self._ended: dict[tuple[Pool, int], dict] = {}
        self._listeners: set[asyncio.Queue] = set()
        self._admission: Admission | None = None
        # The wait of each pool's heavy task not yet let in, to cancel it.
        self._waits: dict[Pool, threading.Event] = {}
        self._idle: WorkerIdle | None = None

    def start(
        self,
        job: WorkerJob,
        log: IO[bytes],
        make_pool: Callable[..., WorkerPool] = WorkerPool,
        make_standbys: Callable[..., Standbys] = Standbys,
        admission: Admission | None = None,
        *,
        idle_minutes: Callable[[], int],
        schedule: Schedule | None = None,
    ) -> None:
        """Start the pools; call from the event loop.

        Parameters
        ----------
        job : WorkerJob
            Job the workers join.
        log : file object
            Where the workers' stderr goes.
        make_pool : callable, optional
            Builds a pool like `WorkerPool`, given its standbys and its
            keyword ``reuse``.
        make_standbys : callable, optional
            Builds the standbys every pool shares like `Standbys`, given the
            job, the log, the command of the workers and their count.
        admission : Admission, optional
            Lets the heavy tasks in; None lets every task in at once.
        idle_minutes : callable
            Returns ``workers.idle_minutes`` in effect: the minutes without a
            task after which the standby workers stop (0: never).
        schedule : callable, optional
            Schedules that stop after seconds; None uses the loop's
            ``call_later``.
        """
        self._loop = asyncio.get_running_loop()
        self._admission = admission
        self._idle = WorkerIdle(self.sleep_standbys, idle_minutes, schedule)
        standbys = self._standbys = make_standbys(job, log, worker_command(WORKER_MODULE), STANDBYS)
        self._pools = {
            pool: make_pool(self._root / name, self._on_event(pool), standbys, reuse=pool in REUSED)
            for pool, name in DIRS.items()
        }

    def close(self) -> None:
        """Cancel the waits, kill every worker of the pools and the standbys, and give back the slot."""
        for cancelled in self._waits.values():
            cancelled.set()
        for workers in self._pools.values():
            workers.close()
        # After the pools: a pool closed takes no more standby.
        if self._standbys is not None:
            self._standbys.close()
        if self._admission is not None:
            self._admission.close()

    def _on_event(self, pool: Pool) -> Callable[[int, dict], None]:
        """Return the handler of a pool's worker messages (called from reader threads)."""

        def handle(task_id: int, message: dict) -> None:
            # The loop closed: the server stopped and killed the worker.
            with contextlib.suppress(RuntimeError):
                self._loop.call_soon_threadsafe(self._deliver, pool, task_id, message)

        return handle

    def _deliver(self, pool: Pool, task_id: int, message: dict) -> None:
        """Resolve the request waiting on a task and notify the progress listeners.

        The listeners hear the plot pool's tasks, and the exports of a
        plot's data (their messages carry ``export``).
        """
        if pool == "plot" or "export" in message:
            for queue in self._listeners:
                queue.put_nowait({"task": task_id, **message})
        if message["type"] not in ENDS:
            return
        future = self._waiting.get((pool, task_id))
        if future is None:
            self._ended[pool, task_id] = message
        elif not future.done():
            future.set_result(message)

    async def run(self, task: Task, pool: Pool = "plot") -> TaskEnd:
        """Submit a task to a pool and wait for its end.

        Parameters
        ----------
        task : Task
            The task (`ddviz.shared.tasks`).
        pool : {"plot", "table", "tableread", "tablestats", "summary", "levels", "check"}
            The pool to run it in.

        Returns
        -------
        TaskEnd
            The task's end. A heavy task that never started (cancelled while
            waiting, or refused for too little free memory) has id 0.
        """
        with self._idle.using():
            return await self._admit_and_submit(task, pool)

    async def _admit_and_submit(self, task: Task, pool: Pool) -> TaskEnd:
        """Submit a task to a pool, once let in when it is heavy, and wait for its end."""
        if self._admission is None or pool not in HEAVY_POOLS:
            return await self._submit(task, pool)
        refusal = await self._admit(task, pool)
        if refusal is not None:
            return TaskEnd(0, self._root / DIRS[pool] / "0", refusal)
        try:
            return await self._submit(task, pool)
        finally:
            self._admission.leave()

    async def _admit(self, task: Task, pool: Pool) -> dict | None:
        """Wait until a heavy task is let in, ending the wait of the pool's earlier task; return its end when it is not."""
        earlier = self._waits.get(pool)
        if earlier is not None:
            earlier.set()
        cancelled = self._waits[pool] = threading.Event()
        export = getattr(task, "export", None)

        def notify(stage: str, seconds: int) -> None:
            message = {"type": "progress", "stage": stage, "seconds": seconds}
            if export is not None:
                message["export"] = export
            self._deliver(pool, 0, message)

        try:
            return await self._admission.enter(cancelled, notify)
        finally:
            if self._waits.get(pool) is cancelled:
                del self._waits[pool]

    async def _submit(self, task: Task, pool: Pool) -> TaskEnd:
        """Submit a task to a pool and wait for its end."""
        task_id = await asyncio.to_thread(self._pools[pool].submit, task_to_dict(task))
        out = self._root / DIRS[pool] / str(task_id)
        # The task may have ended before its future was registered.
        if (pool, task_id) in self._ended:
            return TaskEnd(task_id, out, self._ended.pop((pool, task_id)))
        future = self._loop.create_future()
        self._waiting[pool, task_id] = future
        try:
            return TaskEnd(task_id, out, await future)
        finally:
            self._waiting.pop((pool, task_id), None)

    async def cancel(self, pool: Pool = "plot") -> None:
        """End the pool's task still waiting to be let in, and kill the task running in it, if any."""
        cancelled = self._waits.get(pool)
        if cancelled is not None:
            cancelled.set()
        await asyncio.to_thread(self._pools[pool].cancel)

    async def release(self, pool: Pool) -> None:
        """Kill the worker a pool that reuses its workers keeps for the next task (`WorkerPool.release`); a running task is left."""
        await asyncio.to_thread(self._pools[pool].release)

    async def sleep_standbys(self) -> None:
        """Kill the standby workers (`Standbys.sleep`); the running tasks and the kept worker are left."""
        await asyncio.to_thread(self._standbys.sleep)

    def listen(self) -> asyncio.Queue:
        """Return a queue that receives every message of the plot pool's tasks."""
        queue: asyncio.Queue = asyncio.Queue()
        self._listeners.add(queue)
        return queue

    def unlisten(self, queue: asyncio.Queue) -> None:
        """Stop sending messages to a queue from `listen`."""
        self._listeners.discard(queue)
