"""The tasks that the UI server hands to a child process, as JSON.

A task of the table (`TableTask`) answers one request of the large table
(`awesome_datatable_large`): its columns (``info``), a range of cells
(``read``) or a column's summary (``stats``), or checks an expression
filter of the rows (``filter-check``, Issue #579). A task of a column by
expression, or of a replacement of a column (Issue #578), checks its types
(`ExpressionCheckTask`) or writes its values (`ExpressionWriteTask`); that of a flag of duplicates writes its values
(`DuplicateWriteTask`); those of a join read the joined table
(`JoinSourceTask`) and join it (`JoinTask`); that of a save writes the
table to a file (`SaveTask`). Each task's ``op`` names it;
the child picks what answers it by its ``op`` (`ddviewer.compute.tasks`).

The child sends the answer back in its ``done`` message
(`ddviewer.workers.worker`), as ``{"response": <the answer as JSON>}``, or
``{"error": <message>}`` for a request that does not fit the table (a view
of an unknown column, a filter the column's kind does not take), an
expression that fails on it, a flag of duplicates that cannot be made, a
join that is refused or fails, or a save that fails.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from ddviewer.shared.transforms import Transform

Op = Literal["info", "read", "stats", "filter-check"]
OPS: tuple[Op, ...] = ("info", "read", "stats", "filter-check")
#: The ``op`` of the tasks of a column by expression.
EXPRESSION_CHECK = "expression-check"
EXPRESSION_WRITE = "expression-write"
#: The ``op`` of the task of a flag of duplicates.
DUPLICATE_WRITE = "duplicate-write"
#: The ``op`` of the tasks of a join.
JOIN_SOURCE = "join-source"
JOIN = "join"
#: The ``op`` of the task of a save.
SAVE = "save"


@dataclass(frozen=True)
class TableTask:
    """One request of the table for a child process.

    Parameters
    ----------
    op : {"info", "read", "stats", "filter-check"}
        What to answer.
    files : tuple of str
        Absolute paths of the dataset's Parquet files, read as one table in
        this order (`ddviewer.shared.dataset.dataset_files`).
    cache_dir : str
        The process's folder for the reader's caches of sorts and filters.
    request : dict
        The request as the page sent it (``ReadRequest`` or
        ``ColumnStatsRequest`` as JSON, or ``{"expr"}`` for
        ``filter-check``); empty for ``info``.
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
    replace : bool
        Whether the expression replaces a column's values: they are then
        checked as the expression gives them, not as a column by expression
        keeps them.
    """

    files: tuple[str, ...]
    transforms: tuple[Transform, ...]
    expr: str
    replace: bool = False

    def to_dict(self) -> dict:
        """Return the task as a JSON object, with ``op`` `EXPRESSION_CHECK`."""
        return {
            "op": EXPRESSION_CHECK,
            "files": list(self.files),
            "transforms": [t.to_dict() for t in self.transforms],
            "expr": self.expr,
            "replace": self.replace,
        }

    @classmethod
    def from_dict(cls, data: dict) -> ExpressionCheckTask:
        """Return the task of a JSON object from `to_dict`; other keys are ignored."""
        return cls(
            files=tuple(data["files"]),
            transforms=tuple(Transform.from_dict(t) for t in data["transforms"]),
            expr=data["expr"],
            replace=data["replace"],
        )


@dataclass(frozen=True)
class ExpressionWriteTask:
    """Write the values of a column by expression, or of a replacement of a column, over every row of the table.

    Parameters
    ----------
    files : tuple of str
        Absolute paths of the dataset's Parquet files, in their order.
    transforms : tuple of Transform
        The transforms of the table, whose columns it may read.
    expr : str
        The expression as written, which the server checked.
    name : str
        The column's name: the column replaced, for a replacement.
    path : str
        Absolute path of the Parquet file to write: first under its partial
        name (`ddviewer.shared.transforms.partial_file`), then renamed.
    replace : bool
        Whether the expression replaces the column `name`: its values are
        then written as the expression gives them (as polars'
        ``with_columns``), not as a column by expression keeps them.
    """

    files: tuple[str, ...]
    transforms: tuple[Transform, ...]
    expr: str
    name: str
    path: str
    replace: bool = False

    def to_dict(self) -> dict:
        """Return the task as a JSON object, with ``op`` `EXPRESSION_WRITE`."""
        return {
            "op": EXPRESSION_WRITE,
            "files": list(self.files),
            "transforms": [t.to_dict() for t in self.transforms],
            "expr": self.expr,
            "name": self.name,
            "path": self.path,
            "replace": self.replace,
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
            replace=data["replace"],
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


@dataclass(frozen=True)
class JoinSourceTask:
    """Read the joined table's rows and columns, from its files' metadata.

    Parameters
    ----------
    files : tuple of str
        Absolute paths of the joined table's Parquet files, read as one
        table in this order (`ddviewer.shared.dataset.dataset_files`).
    cache_dir : str
        The process's cache folder, for the reader.
    """

    files: tuple[str, ...]
    cache_dir: str

    def to_dict(self) -> dict:
        """Return the task as a JSON object, with ``op`` `JOIN_SOURCE`."""
        return {"op": JOIN_SOURCE, "files": list(self.files), "cache_dir": self.cache_dir}

    @classmethod
    def from_dict(cls, data: dict) -> JoinSourceTask:
        """Return the task of a JSON object from `to_dict`; other keys are ignored."""
        return cls(files=tuple(data["files"]), cache_dir=data["cache_dir"])


@dataclass(frozen=True)
class JoinTask:
    """Join the joined table to the table, by keys or by rows, and tell the columns it adds.

    Parameters
    ----------
    files : tuple of str
        Absolute paths of the dataset's Parquet files, in their order.
    transforms : tuple of Transform
        The transforms of the table, whose columns a column of the joined
        table named alike is compared with.
    by : {"key", "rows"}
        A left join by keys, or the rows side by side in their order.
    keys : tuple of dict
        The pairs of keys ``{"left", "right"}``, which the server checked
        (the left one a column of the files); empty for a join by rows.
    right_files : tuple of str
        Absolute paths of the joined table's Parquet files, in their order.
    right_rows : int
        The joined table's rows.
    taken : tuple of str
        The table's columns, those of the transforms included: the names
        the columns added may not take.
    path : str
        Absolute path of the Parquet file of a join by keys: first written
        under its partial name (`ddviewer.shared.transforms.partial_file`),
        then renamed; its intermediate files go in its working folder
        (`ddviewer.shared.transforms.work_folder`). A join by rows writes
        none.
    """

    files: tuple[str, ...]
    transforms: tuple[Transform, ...]
    by: str
    keys: tuple[dict, ...]
    right_files: tuple[str, ...]
    right_rows: int
    taken: tuple[str, ...]
    path: str

    def to_dict(self) -> dict:
        """Return the task as a JSON object, with ``op`` `JOIN`."""
        return {
            "op": JOIN,
            "files": list(self.files),
            "transforms": [t.to_dict() for t in self.transforms],
            "by": self.by,
            "keys": [dict(k) for k in self.keys],
            "right_files": list(self.right_files),
            "right_rows": self.right_rows,
            "taken": list(self.taken),
            "path": self.path,
        }

    @classmethod
    def from_dict(cls, data: dict) -> JoinTask:
        """Return the task of a JSON object from `to_dict`; other keys are ignored."""
        return cls(
            files=tuple(data["files"]),
            transforms=tuple(Transform.from_dict(t) for t in data["transforms"]),
            by=data["by"],
            keys=tuple(data["keys"]),
            right_files=tuple(data["right_files"]),
            right_rows=data["right_rows"],
            taken=tuple(data["taken"]),
            path=data["path"],
        )


@dataclass(frozen=True)
class SaveTask:
    """Write the table, every row and column in its order, to a Parquet file (Issue #561).

    Parameters
    ----------
    files : tuple of str
        Absolute paths of the dataset's Parquet files, in their order.
    transforms : tuple of Transform
        The transforms of the table, whose columns are written after the
        files'.
    path : str
        Absolute path of the file to write: the temporary name the UI
        server gives (`ddviewer.server.save.temporary_file`), which the
        server renames to the file chosen.
    """

    files: tuple[str, ...]
    transforms: tuple[Transform, ...]
    path: str

    def to_dict(self) -> dict:
        """Return the task as a JSON object, with ``op`` `SAVE`."""
        return {
            "op": SAVE,
            "files": list(self.files),
            "transforms": [t.to_dict() for t in self.transforms],
            "path": self.path,
        }

    @classmethod
    def from_dict(cls, data: dict) -> SaveTask:
        """Return the task of a JSON object from `to_dict`; other keys are ignored."""
        return cls(
            files=tuple(data["files"]),
            transforms=tuple(Transform.from_dict(t) for t in data["transforms"]),
            path=data["path"],
        )
