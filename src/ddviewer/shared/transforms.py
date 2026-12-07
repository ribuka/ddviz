"""The transforms of a Viewer: what each one is, where its added columns are, and the key of the table they make.

A transform adds columns to the table, in a Parquet file of their own under
the process's cache folder (``transforms/<id>.parquet``), with the rows of
the table in the same order. The UI server keeps the list of the
transforms in the order made, for the life of the process; the children
read the table as the dataset's files with each transform's file beside
them (`ddviewer.compute.transforms.table_frame`). Nothing here imports
polars.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

Kind = Literal["expression", "duplicate"]
#: The folder of the transforms' files under the process's cache folder.
FOLDER = "transforms"


@dataclass(frozen=True)
class Transform:
    """One transform of the list.

    Parameters
    ----------
    id : int
        Its number in the order made, from 1; never given again in the process.
    kind : {"expression", "duplicate"}
        What it is.
    definition : dict
        What made it, as the page wrote it: ``{"name", "expr"}`` for a
        column by expression; ``{"name", "subset", "labels"}`` for a flag
        of duplicates (the columns chosen, and the values of the rows
        duplicated and of the others).
    columns : tuple of str
        The columns it adds, in their order in its file.
    reads : tuple of str
        The columns of the table it reads.
    file : str
        Absolute path of the Parquet file of its columns.
    readable : bool
        Whether other transforms may read its columns. A column by
        expression and a flag of duplicates are not.
    """

    id: int
    kind: Kind
    definition: dict
    columns: tuple[str, ...]
    reads: tuple[str, ...]
    file: str
    readable: bool = field(default=False)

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
        )

    def listed(self) -> dict:
        """Return the transform as ``GET /api/transforms`` lists it.

        Returns
        -------
        dict
            ``{"id", "kind", "columns"}`` and the keys of its definition
            (``name`` and ``expr`` for a column by expression; ``name``,
            ``subset`` and ``labels`` for a flag of duplicates).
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
        and file name.
    """
    stats = [os.stat(f) for f in files]
    data = {
        "files": [[os.path.abspath(f), s.st_size, s.st_mtime_ns] for f, s in zip(files, stats, strict=True)],
        "transforms": [
            {"id": t.id, "kind": t.kind, "definition": t.definition, "file": Path(t.file).name} for t in transforms
        ],
    }
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
