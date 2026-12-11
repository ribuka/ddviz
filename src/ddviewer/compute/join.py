"""The tasks of a join (Issue #560): reading the joined table, and joining it to the table by keys or by rows.

The rules are those of ddviz's join (`ddviz.compute.join`): the keys of a
pair are compared in the type both cast to (`polars_helpers.get_common_dtype`),
a null key matches no row, and a joined table whose rows hold the same keys
is refused (`ddcommon.compute.joinkeys.duplicate_keys`). A join by keys
merges the table's keys with the joined table's keys and columns by
`polars_helpers.merge_on_disk`, which keeps the rows of the table in their
order and its data on disk, in the task's working folder, and writes
``_joined`` and the columns added to the transform's file. A join by rows
writes no file: the table reads the joined table's files as they are
(`ddviewer.shared.transforms.JoinedFiles`).

A column of the joined table named like a column of the table (case
counts) is not added when the rows joined, at least one, hold the same
values in both, cast to the type both cast to and compared with
``eq_missing``; it is added under a free name otherwise
(`ddcommon.shared.names.joined_names`). Nested columns, and columns of no
common type, are added without being compared.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import polars as pl
import polars_helpers as plh
from awesome_datatable_large.reader import LargeTableReader

from ddcommon.compute.flagexpr import first_paragraph
from ddcommon.compute.joinkeys import bucket_count, duplicate_keys
from ddcommon.shared.names import joined_names
from ddviewer.compute.transforms import table_frame
from ddviewer.shared.tasks import JoinSourceTask, JoinTask
from ddviewer.shared.transforms import partial_file, work_folder

#: The folders under the task's working folder where the check of the keys and the merge keep their files.
DUPLICATES = "duplicates"
MERGE = "merge"
#: The value of ``_joined`` of a row a row of the joined table matched.
BOTH = "both"
# The merge's indicator; the keys and the columns of the joined table are
# named ``l0``, ``r0``, ``c0``, ... in the merge, apart from it.
_INDICATOR = "indicator"


class JoinRefused(Exception):
    """A join refused for what the page is told."""


def read_joined_table(data: dict) -> dict:
    """Answer the reading of the joined table: its rows and its columns' names and types.

    Parameters
    ----------
    data : dict
        The task as JSON (`JoinSourceTask.to_dict`).

    Returns
    -------
    dict
        ``{"response": {"rows", "columns": [{"name", "type"}]}}``, the types
        written as the table's (the reader's ``TableInfo``), or ``{"error":
        "Could not read the joined table: <the first paragraph of the
        message>"}`` for files that cannot be read as one table.
    """
    task = JoinSourceTask.from_dict(data)
    try:
        reader = LargeTableReader(list(task.files), cache_dir=task.cache_dir, copy_mode="never")
        info = reader.info().to_json()
    except Exception as error:  # noqa: BLE001 - the error of any kind is the answer
        return {"error": f"Could not read the joined table: {first_paragraph(error)}"}
    columns = [{"name": c["name"], "type": c["type"]} for c in info["columns"]]
    return {"response": {"rows": info["total_rows"], "columns": columns}}


def join_table(data: dict) -> dict:
    """Answer a join: check its keys, find the columns to add, and write those of a join by keys.

    The file of a join by keys is streamed to its partial name, then
    renamed, so that it appears only once complete. The working folder is
    removed whether the join was made or not.

    Parameters
    ----------
    data : dict
        The task as JSON (`JoinTask.to_dict`).

    Returns
    -------
    dict
        ``{"response": {"names", "skipped", "matched"}}``: per column added,
        in order, the column of the joined table it holds (None for
        ``_joined``); the columns of the joined table not added for holding
        the same values as the table's named alike; the rows of the table a
        row of the joined table matched. Or ``{"error": <the refusal>}``, or
        ``{"error": "Could not join: <the first paragraph of the message>"}``.
    """
    task = JoinTask.from_dict(data)
    partial = partial_file(task.path)
    work = work_folder(task.path)
    try:
        if task.by == "key":
            answer = _join_by_keys(task, partial, work)
        else:
            answer = _join_by_rows(task)
    except JoinRefused as refused:
        partial.unlink(missing_ok=True)
        return {"error": str(refused)}
    except Exception as error:  # noqa: BLE001 - the error of any kind is the answer
        partial.unlink(missing_ok=True)
        return {"error": f"Could not join: {first_paragraph(error)}"}
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if task.by == "key":
        partial.replace(Path(task.path))
    return {"response": answer}


def _key_columns(keys: tuple[dict, ...], left: pl.Schema, right: pl.Schema) -> tuple[list[pl.Expr], list[pl.Expr]]:
    """Return the keys of both sides cast to the type each pair casts to, named ``l0``, ``r0``, ...

    Raises
    ------
    JoinRefused
        ``"<column>" cannot be a key (<type>).`` for a nested column, or
        ``Key types do not match: <left> (<type>) and <right> (<type>).``
    """
    lefts, rights = [], []
    for i, pair in enumerate(keys):
        a, b = left[pair["left"]], right[pair["right"]]
        for column, dtype in ((pair["left"], a), (pair["right"], b)):
            if dtype.is_nested():
                raise JoinRefused(f'"{column}" cannot be a key ({dtype}).')
        try:
            common = plh.get_common_dtype([a, b])
        except ValueError as error:
            raise JoinRefused(f"Key types do not match: {pair['left']} ({a}) and {pair['right']} ({b}).") from error
        lefts.append(pl.col(pair["left"]).cast(common, strict=False).alias(f"l{i}"))
        rights.append(pl.col(pair["right"]).cast(common, strict=False).alias(f"r{i}"))
    return lefts, rights


def _same_values(table: pl.LazyFrame, joined: pl.LazyFrame, pairs: dict[str, str], kept: pl.Expr | None) -> list[str]:
    """Return the columns of the table, among `pairs`, whose values the rows joined, at least one, hold the same in `joined`.

    Parameters
    ----------
    table : polars.LazyFrame
        The table with its transforms' columns.
    joined : polars.LazyFrame
        The joined table's columns, in the rows of the table.
    pairs : dict of str to str
        Per column of the table, the column of `joined` it is compared with.
    kept : polars.Expr or None
        Which rows of `joined` were joined; None for all.

    Returns
    -------
    list of str
        The columns of the table of the pairs, in their order, cast to the
        type both cast to and equal by ``eq_missing`` in every row joined.
    """
    mine, theirs = table.collect_schema(), joined.collect_schema()
    compared: list[tuple[str, pl.Expr, pl.Expr]] = []
    for i, (column, other) in enumerate(pairs.items()):
        a, b = mine[column], theirs[other]
        if a.is_nested() or b.is_nested():
            continue
        try:
            common = plh.get_common_dtype([a, b])
        except ValueError:
            continue
        compared.append((column, pl.col(column).cast(common, strict=False).alias(f"a{i}"), pl.col(other).cast(common, strict=False).alias(f"b{i}")))
    if not compared:
        return []
    frame = pl.concat(
        [
            table.select(a for _, a, _ in compared),
            joined.select(*(b for _, _, b in compared), *([] if kept is None else [kept.alias(_INDICATOR)])),
        ],
        how="horizontal",
    )
    if kept is not None:
        frame = frame.filter(pl.col(_INDICATOR))
    names = [(a.meta.output_name(), b.meta.output_name()) for _, a, b in compared]
    found = frame.select(
        pl.len().alias("rows"), *(pl.col(a).eq_missing(pl.col(b)).all().alias(a) for a, b in names)
    ).collect(engine="streaming")
    if found["rows"][0] == 0:
        return []
    return [column for (column, _, _), (a, _) in zip(compared, names, strict=True) if found[a][0]]


def _join_by_keys(task: JoinTask, partial: Path, work: Path) -> dict:
    """Merge the table's keys with the joined table, write ``_joined`` and the columns added to `partial`, and return the answer."""
    left_scan = table_frame(task.files, task.transforms)
    right_scan = pl.scan_parquet(list(task.right_files))
    right_types = right_scan.collect_schema()
    lefts, rights = _key_columns(task.keys, left_scan.collect_schema(), right_types)
    left_on = [f"l{i}" for i in range(len(lefts))]
    right_on = [f"r{i}" for i in range(len(rights))]
    keys = {k["right"] for k in task.keys}
    held = {f"c{i}": c for i, c in enumerate(c for c in right_types.names() if c not in keys)}
    right = right_scan.select(*rights, *(pl.col(c).alias(n) for n, c in held.items()))
    buckets = bucket_count(task.right_rows)
    count, examples = duplicate_keys(right, right_on, buckets, work / DUPLICATES)
    if count:
        raise JoinRefused(f"Keys are duplicated in the joined table: {count:,} sets (e.g. {', '.join(examples)})")
    merged = plh.merge_on_disk(
        left_scan.select(lefts),
        right,
        left_on=left_on,
        right_on=right_on,
        how="left",
        indicator=_INDICATOR,
        directory=work / MERGE,
        delete_on_exit=False,
        buckets=buckets,
    )
    joined = pl.col(_INDICATOR).cast(pl.String) == BOTH
    named = {c: n for n, c in held.items() if c in task.taken}
    skipped = _same_values(table_frame(task.files, task.transforms), merged, named, joined)
    names = joined_names(task.taken, [c for c in held.values() if c not in skipped], {}, True)
    source = {c: n for n, c in held.items()}
    merged.select(
        pl.col(_INDICATOR).cast(pl.String).alias(name) if column is None else pl.col(source[column]).alias(name)
        for name, column in names.items()
    ).sink_parquet(partial, engine="streaming")
    matched = merged.select(joined.sum()).collect().item()
    return {"names": names, "skipped": skipped, "matched": int(matched)}


def _join_by_rows(task: JoinTask) -> dict:
    """Find the columns a join by rows adds, and return the answer.

    Raises
    ------
    JoinRefused
        ``No column to add: ...`` when every column of the joined table is
        left out.
    """
    right = pl.scan_parquet(list(task.right_files))
    columns = right.collect_schema().names()
    named = {c: c for c in columns if c in task.taken}
    skipped = _same_values(table_frame(task.files, task.transforms), right, named, None)
    kept = [c for c in columns if c not in skipped]
    if not kept:
        raise JoinRefused("No column to add: every column of the joined table is in the table with the same values.")
    names = joined_names(task.taken, kept, {}, False)
    return {"names": names, "skipped": skipped, "matched": task.right_rows}
