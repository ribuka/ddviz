"""The requests of the selection table in progress, by their table and ``seq``, to cancel them (``POST /api/table/cancel``).

Each large table the page mounts numbers its requests from 1 again, so a
request is known by the table that sent it (the ``table`` of its URL) and
its ``seq``: the cancel of a table already destroyed never reaches the
request of the same ``seq`` of the next one.

A request waits for the export of the plot's data to end, then runs one
task in a pool of the table (`ddviz.server.api_table`). Cancelling it ends
its wait, or kills its task: the task of a request is the one running in
its pool, which a newer task of the same pool may have killed already.
"""

from __future__ import annotations

import asyncio

from ddviz.server.broker import Pool, TaskBroker

# A request: the table that sent it, and its ``seq``.
Key = tuple[str, int]


class TableRequests:
    """The cancel mark of each request in progress, and the request whose task each pool runs."""

    def __init__(self) -> None:
        self._marks: dict[Key, asyncio.Event] = {}
        self._running: dict[Pool, Key] = {}

    def begin(self, key: Key) -> asyncio.Event:
        """Start the request `key` and return its cancel mark, set by `cancel`."""
        mark = self._marks[key] = asyncio.Event()
        return mark

    def end(self, key: Key, mark: asyncio.Event) -> None:
        """End the request `key` whose mark is `mark` (a later request of the same key keeps its own)."""
        if self._marks.get(key) is mark:
            del self._marks[key]

    def submitted(self, pool: Pool, key: Key) -> None:
        """Note that the pool runs the task of the request `key` now."""
        self._running[pool] = key

    def ended(self, pool: Pool, key: Key) -> None:
        """Note that the task of the request `key` has ended in the pool."""
        if self._running.get(pool) == key:
            del self._running[pool]

    async def cancel(self, key: Key, broker: TaskBroker) -> bool:
        """Cancel the request `key`: end its wait, and kill its task if its pool runs it.

        Parameters
        ----------
        key : tuple of (str, int)
            The table that sent the request, and its ``seq``.
        broker : TaskBroker
            Kills the task.

        Returns
        -------
        bool
            Whether the request was in progress.
        """
        mark = self._marks.get(key)
        if mark is None:
            return False
        mark.set()
        for pool, running in list(self._running.items()):
            if running == key:
                await broker.cancel(pool)
        return True
