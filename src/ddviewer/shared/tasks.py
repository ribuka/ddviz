"""The tasks that the UI server hands to a child process, as JSON.

A task of the table (`TableTask`) answers one request of the large table
(`awesome_datatable_large`): its columns (``info``), a range of cells
(``read``) or a column's summary (``stats``). A task of a column by
expression checks its types (`ExpressionCheckTask`) or writes its values
(`ExpressionWriteTask`); that of a flag of duplicates writes its values
(`DuplicateWriteTask`). Each task's ``op`` names it; the child picks what
answers it by its ``op`` (`ddviewer.compute.tasks`).

The child sends the answer back in its ``done`` message
(`ddviewer.workers.worker`), as ``{"response": <the answer as JSON>}``, or
``{"error": <message>}`` for a request that does not fit the table (a view
of an unknown column, a filter the column's kind does not take), an
expression that fails on it, or a flag of duplicates that cannot be made.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from ddviewer.shared.transforms import Transform

Op = Literal["info", "read", "stats"]
OPS: tuple[Op, ...] = ("info", "read", "stats")
#: The ``op`` of the tasks of a column by expression.
EXPRESSION_CHECK = "expression-check"
EXPRESSION_WRITE = "expression-write"
#: The ``op`` of the task of a flag of duplicates.
DUPLICATE_WRITE = "duplicate-write"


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
    transforms : tuple of Transform
        The transforms whose columns the table has after the files'
        (`ddviewer.shared.transforms`), in the order made; empty for the
        files alone.
    """

    op: Op
    files: tuple[str, ...]
    cache_dir: str
    request: dict = field(default_factory=dict)
    transforms: tuple[Transform, ...] = ()

    def to_dict(self) -> dict:
        """Return the task as a JSON object.

        Returns
        -------
        dict
            ``{"op", "files", "cache_dir", "request", "transforms"}``.
        """
        return {
            "op": self.op,
            "files": list(self.files),
            "cache_dir": self.cache_dir,
            "request": self.request,
            "transforms": [t.to_dict() for t in self.transforms],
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
            transforms=tuple(Transform.from_dict(t) for t in data["transforms"]),
        )


@dataclass(frozen=True)
class ExpressionCheckTask:
    """Check the types of a column by expression against the columns it reads, reading no row.

    Parameters
    ----------
    files : tuple of str
        Absolute paths of the dataset's Parquet files, in their order.
    transforms : tuple of Transform
        The transforms of the table, whose columns it may read.
    expr : str
        The expression as written (`ddcommon.shared.flagexpr`), which the
        server checked.
    """

    files: tuple[str, ...]
    transforms: tuple[Transform, ...]
    expr: str

    def to_dict(self) -> dict:
        """Return the task as a JSON object, with ``op`` `EXPRESSION_CHECK`."""
        return {
            "op": EXPRESSION_CHECK,
            "files": list(self.files),
            "transforms": [t.to_dict() for t in self.transforms],
            "expr": self.expr,
        }

    @classmethod
    def from_dict(cls, data: dict) -> ExpressionCheckTask:
        """Return the task of a JSON object from `to_dict`; other keys are ignored."""
        return cls(
            files=tuple(data["files"]),
            transforms=tuple(Transform.from_dict(t) for t in data["transforms"]),
            expr=data["expr"],
        )


@dataclass(frozen=True)
class ExpressionWriteTask:
    """Write the values of a column by expression over every row of the table.

    Parameters
    ----------
    files : tuple of str
        Absolute paths of the dataset's Parquet files, in their order.
    transforms : tuple of Transform
        The transforms of the table, whose columns it may read.
    expr : str
        The expression as written, which the server checked.
    name : str
        The column's name.
    path : str
        Absolute path of the Parquet file to write: first under its partial
        name (`ddviewer.shared.transforms.partial_file`), then renamed.
    """

    files: tuple[str, ...]
    transforms: tuple[Transform, ...]
    expr: str
    name: str
    path: str

    def to_dict(self) -> dict:
        """Return the task as a JSON object, with ``op`` `EXPRESSION_WRITE`."""
        return {
            "op": EXPRESSION_WRITE,
            "files": list(self.files),
            "transforms": [t.to_dict() for t in self.transforms],
            "expr": self.expr,
            "name": self.name,
            "path": self.path,
        }

    @classmethod
    def from_dict(cls, data: dict) -> ExpressionWriteTask:
        """Return the task of a JSON object from `to_dict`; other keys are ignored."""
        return cls(
            files=tuple(data["files"]),
            transforms=tuple(Transform.from_dict(t) for t in data["transforms"]),
            expr=data["expr"],
            name=data["name"],
            path=data["path"],
        )


@dataclass(frozen=True)
class DuplicateWriteTask:
    """Write the values of a flag of duplicates over every row of the table.

    Parameters
    ----------
    files : tuple of str
        Absolute paths of the dataset's Parquet files, in their order.
    transforms : tuple of Transform
        The transforms of the table, whose columns it may read.
    subset : tuple of str
        The columns chosen, which the server checked.
    labels : tuple of str
        The values of the rows duplicated and of the others.
    name : str
        The column's name.
    path : str
        Absolute path of the Parquet file to write: first under its partial
        name (`ddviewer.shared.transforms.partial_file`), then renamed. The
        task keeps its intermediate files in the file's working folder
        (`ddviewer.shared.transforms.work_folder`).
    """

    files: tuple[str, ...]
    transforms: tuple[Transform, ...]
    subset: tuple[str, ...]
    labels: tuple[str, str]
    name: str
    path: str

    def to_dict(self) -> dict:
        """Return the task as a JSON object, with ``op`` `DUPLICATE_WRITE`."""
        return {
            "op": DUPLICATE_WRITE,
            "files": list(self.files),
            "transforms": [t.to_dict() for t in self.transforms],
            "subset": list(self.subset),
            "labels": list(self.labels),
            "name": self.name,
            "path": self.path,
        }

    @classmethod
    def from_dict(cls, data: dict) -> DuplicateWriteTask:
        """Return the task of a JSON object from `to_dict`; other keys are ignored."""
        duplicated, unique = data["labels"]
        return cls(
            files=tuple(data["files"]),
            transforms=tuple(Transform.from_dict(t) for t in data["transforms"]),
            subset=tuple(data["subset"]),
            labels=(duplicated, unique),
            name=data["name"],
            path=data["path"],
        )
