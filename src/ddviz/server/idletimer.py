"""Stops something after minutes without a run, counting the runs and scheduling the stop after the last one ends.

A process that waits holds memory, and no process may hold memory while the
data is not being used (`docs/spec/architecture.md`, "プロセス構成"). The
users count their runs (`IdleTimer.using`, `begin`, `end`): once the last
one running ends, the stop is scheduled after the minutes then in effect
(0: never), and a run that starts cancels it. Used for the standby workers
the pools share (`ddviz.server.broker.TaskBroker`) and for the table's
resident worker (`ddviz.server.tableidle.TableIdle`).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Generator
from typing import Protocol

#: Seconds of a minute of the idle minutes.
MINUTE = 60


class Handle(Protocol):
    """A call scheduled for later (`asyncio.TimerHandle`)."""

    def cancel(self) -> None:
        """Cancel the call."""


#: Schedules a call after seconds, as ``loop.call_later`` does.
Schedule = Callable[[float, Callable[[], None]], Handle]


class IdleTimer:
    """Tells when to stop, from the runs counted.

    Parameters
    ----------
    stop : callable
        Stops what waits; awaited.
    minutes : callable
        Returns the idle minutes in effect (0: never stop), read when the
        last run running ends.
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
        # The runs running, and the stop scheduled after the last one.
        self._running = 0
        self._timer: Handle | None = None
        # The stops started, kept until they end.
        self._stopping: set[asyncio.Task] = set()

    @contextlib.contextmanager
    def using(self) -> Generator[None]:
        """Count a run while it runs (`begin`, `end`)."""
        self.begin()
        try:
            yield
        finally:
            self.end()

    def begin(self) -> None:
        """Note a run that starts: it is in use, so no stop waits."""
        self._running += 1
        self._cancel_timer()

    def end(self) -> None:
        """Note a run that ended: the last one running calls `_idle`."""
        self._running -= 1
        if self._running:
            return
        self._idle()

    def _idle(self) -> None:
        """Schedule the stop after the idle minutes, now that no run is running."""
        minutes = self._minutes()
        if minutes > 0:
            schedule = self._schedule or asyncio.get_running_loop().call_later
            self._timer = schedule(minutes * MINUTE, self._start_stop)

    def _cancel_timer(self) -> None:
        """Cancel the stop scheduled, if any."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _start_stop(self) -> None:
        """Start stopping, from the loop."""
        self._timer = None
        stopping = asyncio.ensure_future(self._stop())
        self._stopping.add(stopping)
        stopping.add_done_callback(self._stopping.discard)
