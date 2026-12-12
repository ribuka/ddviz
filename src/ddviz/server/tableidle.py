"""Stops the table's resident worker once the table is hidden, or after minutes without a request of the table.

The worker of the ``tableread`` pool stays after a read, with its reader,
to answer the next one fast (`ddviz.server.broker`). It holds memory while
it stays, and no process may hold memory while the data is not being used
(`docs/spec/architecture.md`, "プロセス構成"): it stops (`TaskBroker.release`) when the
page hides the table (`hidden`), or once no request of the table came for
``table.idle_minutes`` minutes since the last one ended (0: only when the
table is hidden). A request counts whole, with every task it runs (the
table's columns and the count of its rows are one request). A stop asked
for while a request runs waits for the end of the requests: the worker is
killed only once it answered, never in a read. The next read starts a
worker again.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Generator
from typing import Protocol

#: Seconds of a minute of ``table.idle_minutes``.
MINUTE = 60


class Handle(Protocol):
    """A call scheduled for later (`asyncio.TimerHandle`)."""

    def cancel(self) -> None:
        """Cancel the call."""


#: Schedules a call after seconds, as ``loop.call_later`` does.
Schedule = Callable[[float, Callable[[], None]], Handle]


class TableIdle:
    """Tells when the table's resident worker stops, from the table's requests and the page's hiding of the table.

    Parameters
    ----------
    stop : callable
        Stops the resident worker (`TaskBroker.release` of the ``tableread``
        pool); awaited.
    minutes : callable
        Returns ``table.idle_minutes`` in effect, read when a request ends.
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
        # The requests of the table running, whether the table was hidden
        # while one ran, and the stop scheduled after the last one.
        self._running = 0
        self._hidden = False
        self._timer: Handle | None = None
        # The stops started, kept until they end.
        self._stopping: set[asyncio.Task] = set()

    @contextlib.contextmanager
    def using(self) -> Generator[None]:
        """Count a request of the table while it runs, with every task it runs (`begin`, `end`)."""
        self.begin()
        try:
            yield
        finally:
            self.end()

    def begin(self) -> None:
        """Note a request of the table that starts: the table is in use, so no stop waits."""
        self._running += 1
        self._hidden = False
        self._cancel_timer()

    def end(self) -> None:
        """Note a request of the table that ended: the last one stops the worker if the table was hidden meanwhile, else schedules the stop after the idle minutes."""
        self._running -= 1
        if self._running:
            return
        if self._hidden:
            self._hidden = False
            self._start_stop()
            return
        minutes = self._minutes()
        if minutes > 0:
            schedule = self._schedule or asyncio.get_running_loop().call_later
            self._timer = schedule(minutes * MINUTE, self._start_stop)

    async def hidden(self) -> None:
        """Stop the worker now that the page hid the table, or once the requests running end."""
        self._cancel_timer()
        if self._running:
            self._hidden = True
            return
        await self._stop()

    def _cancel_timer(self) -> None:
        """Cancel the stop scheduled, if any."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _start_stop(self) -> None:
        """Start stopping the worker, from the loop."""
        self._timer = None
        stopping = asyncio.ensure_future(self._stop())
        self._stopping.add(stopping)
        stopping.add_done_callback(self._stopping.discard)
