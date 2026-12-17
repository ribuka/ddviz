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

from collections.abc import Awaitable, Callable

from ddviz.server.idletimer import IdleTimer, Schedule


class TableIdle(IdleTimer):
    """Tells when the table's resident worker stops, from the table's requests and the page's hiding of the table.

    The requests are counted and the stop scheduled as `IdleTimer` does;
    hiding the table stops the worker at once, or at the end of the
    requests running.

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
        super().__init__(stop, minutes, schedule)
        # Whether the table was hidden while a request ran.
        self._hidden = False

    def begin(self) -> None:
        """Note a request of the table that starts: the table is in use, so no stop waits."""
        super().begin()
        self._hidden = False

    def _idle(self) -> None:
        """Stop the worker if the table was hidden while the requests ran, else schedule the stop after the idle minutes."""
        if self._hidden:
            self._hidden = False
            self._start_stop()
            return
        super()._idle()

    async def hidden(self) -> None:
        """Stop the worker now that the page hid the table, or once the requests running end."""
        self._cancel_timer()
        if self._running:
            self._hidden = True
            return
        await self._stop()
