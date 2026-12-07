"""The table's tasks that the UI server hands to a child process, as JSON.

A task answers one request of the large table (`awesome_datatable_large`):
its columns (``info``), a range of cells (``read``) or a column's summary
(``stats``). The child sends the answer back in its ``done`` message
(`ddviewer.workers.worker`), as ``{"response": <the reader's answer as JSON>}``,
or ``{"error": <message>}`` for a request that does not fit the table (a
view of an unknown column, a filter the column's kind does not take).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Op = Literal["info", "read", "stats"]
OPS: tuple[Op, ...] = ("info", "read", "stats")


@dataclass(frozen=True)
class TableTask:
    """One request of the table for a child process.

    Parameters
    ----------
    op : {"info", "read", "stats"}
        What to answer.
    files : tuple of str
        Absolute paths of the dataset's Parquet files, read as one table in
        this order (`ddviewer.shared.dataset.dataset_files`).
    cache_dir : str
        The process's folder for the reader's caches of sorts and filters.
    request : dict
        The request as the page sent it (``ReadRequest`` or
        ``ColumnStatsRequest`` as JSON); empty for ``info``.
    """

    op: Op
    files: tuple[str, ...]
    cache_dir: str
    request: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """Return the task as a JSON object.

        Returns
        -------
        dict
            ``{"op", "files", "cache_dir", "request"}``.
        """
        return {
            "op": self.op,
            "files": list(self.files),
            "cache_dir": self.cache_dir,
            "request": self.request,
        }

    @classmethod
    def from_dict(cls, data: dict) -> TableTask:
        """Return the task of a JSON object from `to_dict`.

        Parameters
        ----------
        data : dict
            The object; other keys (the pool's ``out``) are ignored.

        Returns
        -------
        TableTask
            The task.

        Raises
        ------
        ValueError
            If ``op`` is not one of `OPS`.
        """
        if data["op"] not in OPS:
            raise ValueError(f"unknown table task: {data['op']!r}")
        return cls(
            op=data["op"],
            files=tuple(data["files"]),
            cache_dir=data["cache_dir"],
            request=data["request"],
        )
