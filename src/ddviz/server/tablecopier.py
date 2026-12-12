"""Runs the making of the large table's copy of the input in the ``tablecopy`` pool, apart from the table's reads, until the copy is no longer wanted.

The copy (`ddviz.compute.tablecopy`) takes about a minute on 100M rows by
60 columns. Made in the process of the table's reads (the ``tableread``
pool), it started over whenever that process was killed before its end: by
a newer read, a cancel, the table hidden, or ``table.idle_minutes`` with no
read (Issue #646). Here one task of the ``tablecopy`` pool makes it, from
the first columns or read of the table that wants it, and nothing of the
table kills it. It stops only when the copy is no longer wanted (another
copy, or none: ``cache.copy_max_gb`` lowered below the input; its
unfinished file is then removed), and with every pool when the server
stops (Load of other data, the window closed). A copy made, or one that
failed, is not made again for the same data. The pool's tasks are not
heavy (`ddviz.server.admission`): the copy runs long, and would hold the
machine's slot from the plots meanwhile.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from ddviz.server.broker import TaskBroker
from ddviz.server.tablecache import remove_unfinished
from ddviz.shared.tasks import TableCopy, TableCopyTask

# Seconds between two kills of the pool's task while a copy is stopped: a
# kill that came before the task was handed to its worker killed nothing.
_STOP_RETRY = 0.05


class TableCopier:
    """Makes the copy of the input the table wants, one at a time.

    Parameters
    ----------
    broker : TaskBroker
        Runs the copy in its ``tablecopy`` pool.
    """

    def __init__(self, broker: TaskBroker) -> None:
        self._broker = broker
        # One change of the copy wanted at a time.
        self._changing = asyncio.Lock()
        # The copy wanted last, and the task making it (done once the copy
        # is made, failed or stopped).
        self._copy: TableCopy | None = None
        self._making: asyncio.Task | None = None

    async def want(self, copy: TableCopy | None) -> None:
        """Make `copy` when it is not the copy wanted already, stopping the one being made.

        Parameters
        ----------
        copy : TableCopy or None
            The copy the table reads (`ddviz.server.source.Source.table_copy`);
            None stops the copy being made and makes none.
        """
        async with self._changing:
            if copy == self._copy:
                return
            await self._stop()
            self._copy = copy
            if copy is not None:
                self._making = asyncio.create_task(self._make(copy))

    async def _make(self, copy: TableCopy) -> None:
        """Remove what a copy stopped before left, then make the copy in the pool."""
        await asyncio.to_thread(remove_unfinished, Path(copy.dir))
        end = await self._broker.run(TableCopyTask(copy), "tablecopy")
        end.discard()

    async def _stop(self) -> None:
        """Kill the copy being made, wait for its end, and remove its unfinished file."""
        making, copy = self._making, self._copy
        self._making = None
        if making is None or copy is None:
            return
        while not making.done():
            await self._broker.cancel("tablecopy")
            await asyncio.wait({making}, timeout=_STOP_RETRY)
        await asyncio.to_thread(remove_unfinished, Path(copy.dir))

    async def close(self) -> None:
        """Stop waiting for the copy's end; call before the pools close, which kill its worker."""
        making = self._making
        if making is not None:
            making.cancel()
            await asyncio.gather(making, return_exceptions=True)
