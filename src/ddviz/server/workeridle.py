"""Stops the standby workers the pools share after minutes without a task.

The pools share standby workers (`ddviz.server.broker.STANDBYS`) so that a
task does not wait for the start of its worker. They hold memory while they
wait, and no process may hold memory while the data is not being used
(`docs/spec/architecture.md`, "プロセス構成"): once no task ran in any pool
for ``workers.idle_minutes`` minutes since the last one ended (0: never),
they stop (`TaskBroker.sleep_standbys`). A task counts from the start of
`TaskBroker.run` to its end, its wait to be let in included. The next task
starts the standbys again (`ddviz.workers.runner.Standbys.sleep`).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Generator

from ddviz.server.tableidle import MINUTE, Handle, Schedule


class WorkerIdle:
    """Tells when the standby workers stop, from the tasks of the pools.

    Parameters
    ----------
    stop : callable
        Stops the standby workers the pools share
        (`TaskBroker.sleep_standbys`); awaited.
    minutes : callable
        Returns ``workers.idle_minutes`` in effect, read when the last task
        running ends.
    schedule : callable or None
        Schedules a call after seconds; None uses the running loop's
        ``call_later``.
    """

    def __init__(
        self,
        stop: Callable[[], Awaitable[None]],
        minutes: Callable[[], int],
        schedule: Schedule | None = None,
    ) -> None:
        self._stop = stop
        self._minutes = minutes
        self._schedule = schedule
        # The tasks running, and the stop scheduled after the last one.
        self._running = 0
        self._timer: Handle | None = None
        # The stops started, kept until they end.
        self._stopping: set[asyncio.Task] = set()

    @contextlib.contextmanager
    def using(self) -> Generator[None]:
        """Count a task while it runs (`begin`, `end`)."""
        self.begin()
        try:
            yield
        finally:
            self.end()

    def begin(self) -> None:
        """Note a task that starts: the pools are in use, so no stop waits."""
        self._running += 1
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def end(self) -> None:
        """Note a task that ended: the last one running schedules the stop after the idle minutes."""
        self._running -= 1
        if self._running:
            return
        minutes = self._minutes()
        if minutes > 0:
            schedule = self._schedule or asyncio.get_running_loop().call_later
            self._timer = schedule(minutes * MINUTE, self._start_stop)

    def _start_stop(self) -> None:
        """Start stopping the standby workers, from the loop."""
        self._timer = None
        stopping = asyncio.ensure_future(self._stop())
        self._stopping.add(stopping)
        stopping.add_done_callback(self._stopping.discard)
