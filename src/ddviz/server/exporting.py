"""The export of the plot's data that the table's pool writes now, if any (Issue #194).

The export runs in the table's pool, and a task given to that pool kills the
one running (`ddviz.server.broker`). The table's requests convert the flag
columns and the joined columns they read in that pool (their own tasks run
in the ``tableread`` and ``tablestats`` pools): while an export runs, the
requests of the table wait for it to end (`Exporting.ended`,
`ddviz.server.api_table`) so that the graph can be used without killing
it, and an export waits for the conversions and the tasks of the requests
that began before it (`Exporting.table_work`, `Exporting.tables_ended`), so
that it kills no conversion, and its own conversion does not evict from the
column cache the parts a task of the table reads. The page cancels its export by its token (``POST /api/plot-data/cancel``).
The export's task goes through `Exporting.run`.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Generator

from ddviz.server.broker import Pool, TaskBroker, TaskEnd
from ddviz.shared.tasks import Task


class Exporting:
    """The token of the export running, whether it was cancelled, whether its task was given to the pool, and its end to wait for."""

    def __init__(self) -> None:
        self.token: str | None = None
        self.cancelled = False
        self.submitted = False
        # Set while no export runs.
        self._idle = asyncio.Event()
        self._idle.set()
        # The table's requests whose work in the table's pool runs, and an
        # event set while there is none.
        self._tables = 0
        self._no_tables = asyncio.Event()
        self._no_tables.set()

    @property
    def active(self) -> bool:
        """Return whether an export runs."""
        return self.token is not None

    def begin(self, token: str) -> None:
        """Start the export of the page's `token`."""
        self.token = token
        self.cancelled = False
        self.submitted = False
        self._idle.clear()

    def end(self) -> None:
        """End the export, whatever its end."""
        self.token = None
        self.cancelled = False
        self.submitted = False
        self._idle.set()

    async def ended(self) -> None:
        """Return once no export runs: at once without one, else when it ends."""
        await self._idle.wait()

    @contextlib.contextmanager
    def table_work(self) -> Generator[None]:
        """Count a request of the table while its conversion in the table's pool and its task run, which an export waits for.

        The caller enters it only while no export runs, with no wait
        between that check and entering.
        """
        self._tables += 1
        self._no_tables.clear()
        try:
            yield
        finally:
            self._tables -= 1
            if self._tables == 0:
                self._no_tables.set()

    async def tables_ended(self) -> None:
        """Return once no request of the table works in the table's pool: at once without one."""
        await self._no_tables.wait()

    def cancel(self, token: str) -> bool:
        """Mark the export of `token` cancelled; return whether its task is in the pool to kill.

        Parameters
        ----------
        token : str
            The page's token of the export.

        Returns
        -------
        bool
            True when the export of `token` runs in the pool, so that the
            caller kills the pool's task; False when the export has not
            reached the pool (it stops before), or `token` is not the
            export running.
        """
        if token != self.token:
            return False
        self.cancelled = True
        return self.submitted

    async def run(self, broker: TaskBroker, task: Task, pool: Pool) -> TaskEnd | None:
        """Run the export's task, unless the export is cancelled.

        Parameters
        ----------
        broker : TaskBroker
            Runs the task.
        task : Task
            The export's task.
        pool : str
            The pool to run it in.

        Returns
        -------
        TaskEnd or None
            Its end; None when the export was cancelled before the task was
            given (the task does not run) or while it ran, whatever its end
            (its output is removed).
        """
        if self.cancelled:
            return None
        self.submitted = True
        try:
            end = await broker.run(task, pool)
        finally:
            self.submitted = False
        if self.cancelled:
            end.discard()
            return None
        return end
