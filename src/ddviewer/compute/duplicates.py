"""The task of a flag of duplicates: per row, whether another row of the whole table holds the same values of the columns chosen (Issue #559).

The columns chosen are read from the table with its transforms' columns
(`ddviewer.compute.transforms.table_frame`) and flagged by
`polars_helpers.flag_duplicates_on_disk`, which keeps its intermediate data
on disk, in the task's working folder (``duplicates``), and compares the
rows as ``is_duplicated`` does: every row of a group of equal values is
duplicated, its first too; null is a value; NaN equals NaN and ``0.0``
equals ``-0.0``. The flags are written as the value of the rows duplicated
or that of the others, in the table's order; no row is null. The values are
those of ddviz's flags of duplicates (`ddviz.compute.duplicateflags`).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import polars as pl
import polars_helpers as plh

from ddcommon.compute.flagexpr import first_paragraph
from ddcommon.shared.names import free_name
from ddviewer.compute.transforms import table_frame
from ddviewer.shared.tasks import DuplicateWriteTask
from ddviewer.shared.transforms import partial_file, work_folder

#: The folder under the task's working folder where the flagging keeps its files.
WORK = "duplicates"
# The column of whether a row is duplicated, named apart from the columns chosen.
_MARK = "__ddviewer_duplicated"


def write_duplicate_flag(data: dict) -> dict:
    """Answer the writing of a flag of duplicates: its values over every row, in the table's order.

    The values are streamed to the file's partial name, then renamed, so
    that the file appears only once complete. The working folder is removed
    whether the flag was made or not.

    Parameters
    ----------
    data : dict
        The task as JSON (`DuplicateWriteTask.to_dict`).

    Returns
    -------
    dict
        ``{"response": {}}``, or ``{"error": "Could not make the flag of
        duplicates: <the first paragraph of the message>"}`` for a column
        of a type that cannot be hashed or a disk that is full.
    """
    task = DuplicateWriteTask.from_dict(data)
    partial = partial_file(task.path)
    work = work_folder(task.path)
    partial.parent.mkdir(parents=True, exist_ok=True)
    mark = free_name(_MARK, _MARK, set(task.subset))
    duplicated, unique = task.labels
    try:
        frame = table_frame(task.files, task.transforms).select(task.subset)
        flagged = plh.flag_duplicates_on_disk(
            frame,
            subset=list(task.subset),
            name=mark,
            directory=work / WORK,
            delete_on_exit=False,
        )
        value = pl.when(pl.col(mark)).then(pl.lit(duplicated, pl.String)).otherwise(pl.lit(unique, pl.String))
        flagged.select(value.alias(task.name)).sink_parquet(partial, engine="streaming")
    except Exception as error:  # noqa: BLE001 - the error of any kind is the answer
        partial.unlink(missing_ok=True)
        return {"error": f"Could not make the flag of duplicates: {first_paragraph(error)}"}
    finally:
        shutil.rmtree(work, ignore_errors=True)
    partial.replace(Path(task.path))
    return {"response": {}}
