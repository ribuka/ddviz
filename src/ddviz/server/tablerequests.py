"""The requests of the selection table in progress, by their ``seq``, to cancel them (``POST /api/table/cancel``).

A request waits for the export of the plot's data to end, then runs one
task in a pool of the table (`ddviz.server.api_table`). Cancelling it ends
its wait, or kills its task: the task of a request is the one running in
its pool, which a newer task of the same pool may have killed already.
"""

from __future__ import annotations

import asyncio

from ddviz.server.broker import Pool, TaskBroker


class TableRequests:
    """The cancel mark of each request in progress, and the request whose task each pool runs."""

    def __init__(self) -> None:
        self._marks: dict[int, asyncio.Event] = {}
        self._running: dict[Pool, int] = {}

    def begin(self, seq: int) -> asyncio.Event:
        """Start the request `seq` and return its cancel mark, set by `cancel`."""
        mark = self._marks[seq] = asyncio.Event()
        return mark

    def end(self, seq: int, mark: asyncio.Event) -> None:
        """End the request `seq` whose mark is `mark` (a later request of the same seq keeps its own)."""
        if self._marks.get(seq) is mark:
            del self._marks[seq]

    def submitted(self, pool: Pool, seq: int) -> None:
        """Note that the pool runs the task of the request `seq` now."""
        self._running[pool] = seq

    def ended(self, pool: Pool, seq: int) -> None:
        """Note that the task of the request `seq` has ended in the pool."""
        if self._running.get(pool) == seq:
            del self._running[pool]

    async def cancel(self, seq: int, broker: TaskBroker) -> bool:
        """Cancel the request `seq`: end its wait, and kill its task if its pool runs it.

        Parameters
        ----------
        seq : int
            The request's ``seq``.
        broker : TaskBroker
            Kills the task.

        Returns
        -------
        bool
            Whether the request was in progress.
        """
        mark = self._marks.get(seq)
        if mark is None:
            return False
        mark.set()
        for pool, running in list(self._running.items()):
            if running == seq:
                await broker.cancel(pool)
        return True
