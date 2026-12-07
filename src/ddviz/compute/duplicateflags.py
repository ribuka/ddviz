"""Write the parts of a flag of duplicates: per row, whether another row of the whole input holds the same values of the columns chosen (Issue #538).

The columns chosen of every source file, one after another in their order,
are flagged by `polars_helpers.flag_duplicates_on_disk`, which keeps its
intermediate data and its result on disk, under the task's directory
(``duplicates/``), and compares the rows as ``is_duplicated`` does: every
row of a group of equal values is duplicated, its first too; null is a
value; NaN equals NaN and ``0.0`` equals ``-0.0``. The flags of the rows of
each source file are then written to its part as the value of the rows
duplicated or that of the others; no row is null.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import polars as pl
import polars_helpers as plh

from ddcommon.shared.names import free_name
from ddviz.compute.parts import sink_part
from ddviz.compute.progress import Emit
from ddviz.compute.scan import scan_columns
from ddviz.shared.manifest import write_manifest
from ddviz.shared.tasks import DuplicateFlagTask

# The directory under the task's where the flagging keeps its files.
WORK = "duplicates"
# The column of whether a row is duplicated, named apart from the columns chosen.
_MARK = "__ddviz_duplicated"


def run_duplicate_flag(task: DuplicateFlagTask, out: Path, emit: Emit) -> None:
    """Write each part of a flag of duplicates and count its non-null values.

    Each part is written under a temporary name, then renamed; the files of
    the flagging are removed before the manifest is written.

    Parameters
    ----------
    task : DuplicateFlagTask
        The columns chosen and their parts, the flag, its values and the
        parts to write.
    out : pathlib.Path
        Directory to write the result into: the manifest, with ``nonnull``,
        the non-null values of each part written (its rows).
    emit : callable
        Receives a ``progress`` message before the flagging and each part,
        with ``done`` and ``total`` counts.

    Raises
    ------
    Exception
        As `polars_helpers.flag_duplicates_on_disk` raises: for a column of
        a type that cannot be hashed, or a disk that is full.
    """
    total = 1 + len(task.parts)
    emit({"type": "progress", "stage": "convert", "column": task.name, "done": 0, "total": total})
    mark = free_name(_MARK, _MARK, set(task.sources))
    frame = scan_columns(task.sources, None, False)
    flagged = plh.flag_duplicates_on_disk(
        frame,
        subset=list(task.sources),
        name=mark,
        directory=out / WORK,
        delete_on_exit=False,
    )
    duplicated, unique = task.labels
    value = pl.when(pl.col(mark)).then(pl.lit(duplicated, pl.String)).otherwise(pl.lit(unique, pl.String))
    start = 0
    for i, (rows, part) in enumerate(zip(task.rows, task.parts, strict=True)):
        emit({"type": "progress", "stage": "convert", "column": task.name, "done": 1 + i, "total": total})
        piece = flagged.slice(start, rows)
        start += rows
        sink_part(piece.select(value.alias(task.name)), part, engine="streaming")
    shutil.rmtree(out / WORK)
    write_manifest(out, {"kind": "duplicate_flag", "nonnull": dict(zip(task.parts, task.rows, strict=True))})
