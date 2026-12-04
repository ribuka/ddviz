"""Progress messages a task sends to the UI server while it runs."""

from __future__ import annotations

from collections.abc import Callable

# Receives each protocol message of a task (``{"type": "progress", ...}``).
Emit = Callable[[dict], None]


class ExportProgress:
    """Sends the progress of a file written to save: the step it is in, and in the steps that count, what is done of how many.

    Each message carries the stage ``"export"``, the task's ``export`` and
    its ``step``:

    - ``rows``: the rows to write and their order are found.
    - ``cut``: the rows of a Parquet file in row order are cut into chunks
      before any is written; ``done`` the rows cut, of the rows to write.
    - ``ranges``: the ranges of a file in the order of X are found.
    - ``batches``: each batch of the columns is read and written to a
      temporary file; ``done`` the batches written, of the batches.
    - ``write``: the rows are written; ``done`` the rows written (for a
      Parquet file, those the sink received), of the rows to write.
    """

    def __init__(self, emit: Emit, export: str) -> None:
        self._emit = emit
        self._message = {"type": "progress", "stage": "export", "export": export}
        # The rows to write, once counted.
        self._total = 0

    def _send(self, step: str, **counts: int) -> None:
        self._emit({**self._message, "step": step, **counts})

    def rows(self) -> None:
        """Report that the rows to write and their order are found."""
        self._send("rows")

    def ranges(self) -> None:
        """Report that the ranges of a file in the order of X are found."""
        self._send("ranges")

    def counted(self, total: int) -> None:
        """Keep the rows to write, which `cut` and `write` report done of."""
        self._total = total

    def cut(self, done: int) -> None:
        """Report the rows cut into chunks so far."""
        self._send("cut", done=done, total=self._total)

    def batches(self, done: int, total: int) -> None:
        """Report the batches of the columns written so far, of `total`."""
        self._send("batches", done=done, total=total)

    def write(self, done: int) -> None:
        """Report the rows written so far."""
        self._send("write", done=done, total=self._total)
