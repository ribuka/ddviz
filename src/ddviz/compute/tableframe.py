"""The inputs of the large table of the selected rows or of every row: lazy frames over every row of the input, in row order (`ddviz.compute.tasks.largetable`).

The row of a frame at position ``i`` is row ``i`` of the input (the files
of a folder one after another), so that the reader's row numbers are the
input's. A column a join added or a flag column is read from its parts in
the column cache (the server converts it first); every other column is
read from the source files (`ddviz.compute.rowscan.scan_source`): those
files are scanned once, and columns of the cache are scanned only where
the source files lack them. The reader counts the rows of a frame of
several scans side by side (``pl.concat(how="horizontal")``) from their
files' footers, through a row index of each scan (`table_frame`): without
them, polars reads a column of every scan whole to count the rows
(docs/spec/selection-and-table.md, "列のキャッシュの列が入る読み出し").

The rows shown are a hidden boolean column (`selected_frame`), true on
the rows the condition of the task keeps (`row_condition`): the selected
rows, or the rows that pass the local filter. The table of every row
without a condition has no hidden column.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os

import polars as pl

from ddviz.compute.aggregate import INDEX
from ddviz.compute.rowfilter import filter_conditions
from ddviz.compute.rowscan import SourceScans, scan_source
from ddviz.compute.scan import scan_columns
from ddviz.compute.selection import selection_columns, selection_filter
from ddviz.shared.scatter import ScatterSpec, filter_reads
from ddviz.shared.tasks import LargeTableTask

# The start of the names of the row indexes of the scans of a frame side by
# side (`table_frame`), lengthened until no column of the frame starts with it.
_COUNTED = "__ddviz_count"


def row_condition(spec: ScatterSpec) -> tuple[list[pl.Expr], list[str]]:
    """Return the conditions of the rows the table shows, and the columns they read.

    Parameters
    ----------
    spec : ScatterSpec
        A spec with a selection: the rows are the selected ones, as the
        selection layer and the saved selected rows have them
        (`ddviz.compute.selection.selection_filter`). A spec without one
        (`ddviz.shared.tasks.every_row_spec`): the rows that pass its local
        filter, as the saved filtered rows have them
        (`ddviz.compute.rowfilter.filter_conditions`); none without a
        condition.

    Returns
    -------
    tuple of (list of polars.Expr, list of str)
        Conditions on the columns of the column cache read with the row
        index `ddviz.compute.aggregate.INDEX` (temporal columns as
        numbers, `ddviz.compute.scan.scan_columns`), and those columns.
    """
    if spec.selection is None:
        return filter_conditions(spec.filters), filter_reads(spec.filters)
    return selection_filter(spec, INDEX), selection_columns(spec)


def selected_frame(spec: ScatterSpec, name: str) -> pl.LazyFrame:
    """Return the hidden column `name` over every row: whether the row is shown (`row_condition`).

    Parameters
    ----------
    spec : ScatterSpec
        The spec whose condition picks the rows, with one at least.
    name : str
        Name of the column, which no column of the table has.

    Returns
    -------
    polars.LazyFrame
        One boolean column without nulls.
    """
    conditions, columns = row_condition(spec)
    frame = scan_columns(spec.scan_files(columns), INDEX)
    keep = pl.all_horizontal(conditions).fill_null(False) if conditions else pl.lit(True)
    return frame.select(keep.alias(name))


def _never_read(values: pl.Series) -> pl.Series:
    """Fail: the stand-in of the hidden column (`stand_in`) is never read."""
    raise RuntimeError(f"the stand-in of the hidden column was read ({len(values)} values)")


def stand_in(name: str) -> pl.Expr:
    """Return a boolean column `name` that fails when its values are read.

    A read whose sort and filters have their cache of row numbers already
    reads only the cells of the columns in range, and the reader checks
    the view against the frame's types alone: the hidden column needs no
    values there. Computing it (`selected_frame`) would count the rows of
    the frame by scanning every column (see the module docstring). Should
    the cache be removed meanwhile, the reader would make it again from
    this column: it fails instead of writing the row numbers of no row.

    Parameters
    ----------
    name : str
        Name of the hidden column.

    Returns
    -------
    polars.Expr
        The column, to add with ``with_columns``.
    """
    return pl.lit(None, pl.Boolean).map_batches(_never_read, return_dtype=pl.Boolean).alias(name)


def table_frame(task: LargeTableTask, columns: list[str], scans: SourceScans | None = None) -> pl.LazyFrame | None:
    """Return columns of the table over every row of the input, in the order given.

    The scans side by side (that of the source files, and one per list of
    files of the column cache) each have a row index until the columns are
    picked, so that the reader counts the rows of the frame
    (``select(pl.len())``) from the files' footers, without reading a
    value (see the module docstring).

    Parameters
    ----------
    task : LargeTableTask
        Where the columns are: the parts of the column cache for the
        columns a join added and the flag columns, the source files for
        the others.
    columns : list of str
        The columns, each once.
    scans : SourceScans or None
        The kept schemas and scans of the source files
        (`ddviz.compute.rowscan.scan_source`); None for new ones.

    Returns
    -------
    polars.LazyFrame or None
        The columns; None without a column.
    """
    if not columns:
        return None
    by_files: dict[tuple[str, ...], dict[str, list[str]]] = {}
    for c in columns:
        if c in task.parts:
            by_files.setdefault(tuple(task.parts[c]), {})[c] = task.parts[c]
    others = [c for c in columns if c not in task.parts]
    # A part holds its column alone (`ddviz.compute.convert.convert_columns`)
    # and a scan of the source files the columns it reads: a name no column
    # starts with is none of theirs.
    counted = _COUNTED
    while any(c.startswith(counted) for c in columns):
        counted += "_"
    frames = []
    if others:
        frames.append(scan_source(task.source, others, scans, f"{counted}{len(frames)}"))
    for cached in by_files.values():
        frames.append(scan_columns(cached, f"{counted}{len(frames)}", numbers=False))
    return pl.concat(frames, how="horizontal").select(columns)


def with_selected(frame: pl.LazyFrame | None, selected: pl.LazyFrame) -> pl.LazyFrame:
    """Return the columns of `frame` with the hidden column of `selected` after them."""
    return selected if frame is None else pl.concat([frame, selected], how="horizontal")


def cache_key(task: LargeTableTask, spec: ScatterSpec, *, selected_only: bool = False) -> str:
    """Return the key of the data of the table's frames, part of the names of the reader's caches.

    Parameters
    ----------
    task : LargeTableTask
        The source files and the version of the definitions of the
        columns (flag columns and joins), which a column made again under
        its name changes.
    spec : ScatterSpec
        The spec whose condition picks the rows (`row_condition`).
    selected_only : bool
        Whether the frame holds the selected rows alone (a summary's),
        whose positions are not those of a frame of every row.

    Returns
    -------
    str
        SHA-256 in hex of the paths, sizes and modification times of the
        source files, the version, the conditions serialized as JSON, and
        `selected_only`.
    """
    files = []
    for path in task.source.paths:
        stat = os.stat(path)
        files.append([path, stat.st_size, stat.st_mtime_ns])
    conditions, _ = row_condition(spec)
    key = {
        "files": files,
        "version": task.version,
        "condition": [c.meta.serialize(format="json") for c in conditions],
        "selected_only": selected_only,
    }
    text = json.dumps(key, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _literal(node: ast.expr) -> object:
    """Return the value of a node of a type's text: a polars type, or a constant, list, tuple or dict of them."""
    if isinstance(node, ast.Name):
        found = getattr(pl, node.id, None)
        if isinstance(found, type) and issubclass(found, pl.DataType):
            return found
        raise ValueError(f"not a polars type: {node.id}")
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        kind = _literal(node.func)
        args = [_literal(a) for a in node.args]
        # A name is a polars type (the branch above), which the values do not type.
        return kind(*args, **{k.arg: _literal(k.value) for k in node.keywords})  # ty: ignore[not-callable]
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.List | ast.Tuple):
        values = [_literal(e) for e in node.elts]
        return values if isinstance(node, ast.List) else tuple(values)
    if isinstance(node, ast.Dict):
        return {_literal(k): _literal(v) for k, v in zip(node.keys, node.values, strict=True)}
    raise ValueError(f"unexpected text in a type: {ast.dump(node)}")


def parse_dtype(text: str) -> pl.DataType:
    """Return the polars type whose text (``str(dtype)``) is `text`.

    The schema lists each column's type as its text (`ddviz.compute.temporal.listed_type`,
    ``run_schema``), such as ``Float64`` or
    ``Datetime(time_unit='us', time_zone=None)``. Only polars types and
    constants are read: the text is not run.

    Parameters
    ----------
    text : str
        The type's text.

    Returns
    -------
    polars.DataType
        The type.

    Raises
    ------
    ValueError
        For a text that is not a polars type's.
    """
    try:
        found = _literal(ast.parse(text, mode="eval").body)
    except (SyntaxError, TypeError) as error:
        raise ValueError(f"not a polars type: {text}") from error
    if isinstance(found, type):
        found = found()
    if isinstance(found, pl.DataType):
        return found
    raise ValueError(f"not a polars type: {text}")
