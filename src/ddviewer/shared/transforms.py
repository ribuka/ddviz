"""The transforms of a Viewer: what each one is, where its added columns are, and the key of the table they make.

A transform adds columns to the table, or replaces the values of one (a
replacement, Issue #578), with the rows of the table in the same order: in
a Parquet file of their own under the process's cache folder
(``transforms/<id>.parquet``), or, for a join by rows, read from the joined
table's files as they are (`JoinedFiles`), whose rows are the table's. The
UI server keeps the list of the transforms in the order made, for the life
of the process; the children read the table as the dataset's files with
each transform's columns beside them, and each replaced column's values
swapped in place (`ddviewer.compute.transforms.table_frame`). Nothing here imports polars.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

Kind = Literal["expression", "duplicate", "join", "replace"]
#: The folder of the transforms' files under the process's cache folder.
FOLDER = "transforms"


@dataclass(frozen=True)
class JoinedFiles:
    """The columns of a join by rows: read from the joined table's files, renamed.

    Parameters
    ----------
    files : tuple of str
        Absolute paths of the joined table's Parquet files, read as one
        table in this order; its rows are the table's.
    names : dict of str to str
        Per column added, in order, the column of the joined table it holds.
    """

    files: tuple[str, ...]
    names: dict[str, str]

    def to_dict(self) -> dict:
        """Return the columns as a JSON object, as `from_dict` reads it."""
        return {"files": list(self.files), "names": dict(self.names)}

    @classmethod
    def from_dict(cls, data: dict) -> JoinedFiles:
        """Return the columns of a JSON object from `to_dict`."""
        return cls(files=tuple(data["files"]), names=dict(data["names"]))


@dataclass(frozen=True)
class Transform:
    """One transform of the list.

    Parameters
    ----------
    id : int
        Its number in the order made, from 1; never given again in the process.
    kind : {"expression", "duplicate", "join", "replace"}
        What it is.
    definition : dict
        What made it, as the page wrote it: ``{"name", "expr"}`` for a
        column by expression; ``{"name", "subset", "labels"}`` for a flag
        of duplicates (the columns chosen, and the values of the rows
        duplicated and of the others); ``{"path", "by", "keys"}`` for a
        join (the joined table as given, ``"key"`` or ``"rows"``, and the
        pairs of keys ``{"left", "right"}``); ``{"column", "expr"}`` for a
        replacement (the column replaced and the expression of its values).
    columns : tuple of str
        The columns it adds, in their order; the column it replaces, for a
        replacement.
    reads : tuple of str
        The columns of the table it reads; a replacement counts the column
        it replaces among them.
    file : str or None
        Absolute path of the Parquet file of its columns; None when they
        are read from `joined`.
    readable : bool
        Whether other transforms may read its columns. A column by
        expression and a flag of duplicates are not; a join is; a
        replacement is as the column it replaces was.
    joined : JoinedFiles or None
        Where its columns are read from when it has no file (a join by
        rows).
    sources : tuple of str
        Absolute paths of the files besides the table's that its columns
        were made from (the joined table's files of a join, by keys or by
        rows), which a save may not overwrite (Issue #561).
    """

    id: int
    kind: Kind
    definition: dict
    columns: tuple[str, ...]
    reads: tuple[str, ...]
    file: str | None
    readable: bool = field(default=False)
    joined: JoinedFiles | None = field(default=None)
    sources: tuple[str, ...] = field(default=())

    def to_dict(self) -> dict:
        """Return the transform as a JSON object, as `from_dict` reads it."""
        return {
            "id": self.id,
            "kind": self.kind,
            "definition": self.definition,
            "columns": list(self.columns),
            "reads": list(self.reads),
            "file": self.file,
            "readable": self.readable,
            "joined": None if self.joined is None else self.joined.to_dict(),
            "sources": list(self.sources),
        }

    @classmethod
    def from_dict(cls, data: dict) -> Transform:
        """Return the transform of a JSON object from `to_dict`."""
        return cls(
            id=data["id"],
            kind=data["kind"],
            definition=data["definition"],
            columns=tuple(data["columns"]),
            reads=tuple(data["reads"]),
            file=data["file"],
            readable=data["readable"],
            joined=None if data["joined"] is None else JoinedFiles.from_dict(data["joined"]),
            sources=tuple(data["sources"]),
        )

    def listed(self) -> dict:
        """Return the transform as ``GET /api/transforms`` lists it.

        Returns
        -------
        dict
            ``{"id", "kind", "columns"}`` and the keys of its definition
            (``name`` and ``expr`` for a column by expression; ``name``,
            ``subset`` and ``labels`` for a flag of duplicates; ``path``,
            ``by`` and ``keys`` for a join; ``column`` and ``expr`` for a
            replacement).
        """
        return {"id": self.id, "kind": self.kind, "columns": list(self.columns), **self.definition}


def transform_file(cache_dir: Path, transform_id: int) -> Path:
    """Return the file of a transform's columns: ``<cache_dir>/transforms/<id>.parquet``.

    Parameters
    ----------
    cache_dir : pathlib.Path
        The process's cache folder.
    transform_id : int
        The transform's id.

    Returns
    -------
    pathlib.Path
        The path; its folder may not exist yet.
    """
    return cache_dir / FOLDER / f"{transform_id}.parquet"


def partial_file(path: str | Path) -> Path:
    """Return the name a transform's file is written under before it is renamed to `path`.

    Parameters
    ----------
    path : str or pathlib.Path
        The transform's file.

    Returns
    -------
    pathlib.Path
        ``<path>.part``: a reader of the table never opens a file half written.
    """
    return Path(f"{path}.part")


def work_folder(path: str | Path) -> Path:
    """Return the working folder of the task that writes a transform's file at `path`.

    Parameters
    ----------
    path : str or pathlib.Path
        The transform's file.

    Returns
    -------
    pathlib.Path
        ``<path>.work``: the task keeps its intermediate files there (a flag
        of duplicates), and the UI server removes it once the task ended,
        whether made, refused, failed or cancelled.
    """
    return Path(f"{path}.work")


def read_files(files: Sequence[str], transforms: Sequence[Transform]) -> list[str]:
    """Return the files the table reads or was made from, which a save may not overwrite (Issue #561).

    Parameters
    ----------
    files : sequence of str
        Absolute paths of the dataset's files.
    transforms : sequence of Transform
        The transforms, in the order made.

    Returns
    -------
    list of str
        The dataset's files, then per transform its file, the joined
        table's files it reads (a join by rows) and the files it was made
        from (`Transform.sources`).
    """
    found = list(files)
    for transform in transforms:
        if transform.file is not None:
            found.append(transform.file)
        if transform.joined is not None:
            found.extend(transform.joined.files)
        found.extend(transform.sources)
    return found


def cache_key(files: Sequence[str], transforms: Sequence[Transform]) -> str:
    """Return the key of the table that the dataset's files and the transforms make, for the reader's caches.

    The reader names its caches of sorts and filters by it, so that adding
    or removing a transform never reads the caches of the table before.

    Parameters
    ----------
    files : sequence of str
        Absolute paths of the dataset's files, in their order.
    transforms : sequence of Transform
        The transforms, in the order made.

    Returns
    -------
    str
        The SHA-256, in hex, of the JSON of each file's absolute path, size
        and modification time and of each transform's id, kind, definition
        and file name; for a transform without a file, of each of the
        joined table's files and the names of its columns instead of the
        file name.
    """
    data = {"files": _stats(files), "transforms": [_transform_key(t) for t in transforms]}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _stats(files: Sequence[str]) -> list[list]:
    """Return each file's absolute path, size and modification time (ns)."""
    stats = [os.stat(f) for f in files]
    return [[os.path.abspath(f), s.st_size, s.st_mtime_ns] for f, s in zip(files, stats, strict=True)]


def _transform_key(transform: Transform) -> dict:
    """Return what tells a transform's columns apart in `cache_key`."""
    key: dict = {"id": transform.id, "kind": transform.kind, "definition": transform.definition}
    if transform.file is not None:
        key["file"] = Path(transform.file).name
    if transform.joined is not None:
        key["joined"] = {"files": _stats(transform.joined.files), "names": transform.joined.names}
    return key
