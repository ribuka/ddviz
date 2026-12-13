"""Read columns not in the column cache over every row of an input as one lazy frame (`scan_source`).

Unlike `ddviz.compute.rowsread`, which reads the rows of given row indices
a chunk at a time, this reads every row, for a caller that picks rows by
their values with a filter over the same rows of the column cache
(`ddviz.compute.keyorder`). Each file's values are those
`ddviz.compute.sourceread.file_values` gives; files after one another
whose columns have the same types are read with one scan. The scans and
the files' schemas can be kept (`SourceScans`) for a caller that reads
other columns of the same files again.
"""

from __future__ import annotations

import itertools

import polars as pl

from ddviz.compute.rowsread import source_types
from ddviz.compute.sourceread import file_values
from ddviz.shared.generated import generated_value
from ddviz.shared.tasks import SourceFiles

# The row within its scan: tells the file of a row for an added column.
_ROW = "__ddviz_row"


class SourceScans:
    """The schemas of source files and their scans, kept for frames of other columns of the same files.

    A scan reads the footer of its first file when a frame made from it is
    first planned, and keeps what it read for every frame made from it
    since (polars 2.1.0): a frame of other columns of a kept scan reads no
    footer again. The footer of a file of many columns is large (6MB for
    1,001 columns by 50 row groups), and reading it is most of the time a
    frame of new columns takes (docs/spec/selection-and-table.md, "表の読み手の作り直し").

    The files must not change while the scans are kept: a caller keeps
    them for the same files (paths, sizes and modification times) only.
    """

    def __init__(self) -> None:
        self._schemas: dict[str, pl.Schema] = {}
        self._scans: dict[tuple[str, ...], pl.LazyFrame] = {}

    def schema(self, path: str) -> pl.Schema:
        """Return the columns of a source file, read once."""
        found = self._schemas.get(path)
        if found is None:
            found = self._schemas[path] = pl.scan_parquet(path).collect_schema()
        return found

    def scan(self, paths: list[str]) -> pl.LazyFrame:
        """Return the scan of source files after one another, made once, with the row within it as `_ROW`."""
        key = tuple(paths)
        found = self._scans.get(key)
        if found is None:
            found = self._scans[key] = pl.scan_parquet(paths, row_index_name=_ROW, extra_columns="ignore")
        return found


def _groups(source: SourceFiles, columns: list[str], scans: SourceScans) -> list[list[int]]:
    """Return the source files in runs of files after one another whose columns among `columns` have the same types (absent for none)."""
    runs: list[list[int]] = []
    last = None
    for i, path in enumerate(source.paths):
        present = scans.schema(path)
        types = tuple(present.get(c) for c in columns if c not in source.generated)
        if runs and types == last:
            runs[-1].append(i)
        else:
            runs.append([i])
        last = types
    return runs


def _scan_group(
    source: SourceFiles,
    files: list[int],
    columns: list[str],
    target: dict[str, pl.DataType],
    scans: SourceScans,
    row_index: str | None,
) -> pl.LazyFrame:
    """Return the values of `columns` of source files of the same types, read with one scan, after the row within it as `row_index` (none for None)."""
    paths = [source.paths[i] for i in files]
    present = scans.schema(paths[0])
    values = file_values(source, paths[0], columns, present, target)
    added = [c for c in columns if c in source.generated]
    if added:
        # The file of a row, by its row in the scan.
        starts = list(itertools.accumulate(source.rows[i] for i in files[:-1]))
        file = (
            pl.col(_ROW).bin_intervals(starts, labels=False)
            if starts
            else pl.lit(0, pl.UInt32)
        )
        for c in added:
            kind = source.generated[c]
            each = {k: generated_value(kind, p) for k, p in enumerate(paths)}
            values[c] = file.replace_strict(each, return_dtype=pl.String).alias(c)
    # The row in the scan keeps its rows when every value is a literal (a
    # file lacking the columns): a select of literals alone is one row.
    frame = scans.scan(paths).select(_ROW, *values.values())
    return frame.drop(_ROW) if row_index is None else frame.rename({_ROW: row_index})


def scan_source(
    source: SourceFiles, columns: list[str], scans: SourceScans | None = None, row_index: str | None = None
) -> pl.LazyFrame:
    """Return the values of columns not in the column cache, read from the source files, over every row of the input.

    Parameters
    ----------
    source : SourceFiles
        The source files.
    columns : list of str
        The columns, each in ``source.dtypes`` or ``source.generated``.
    scans : SourceScans or None
        The kept schemas and scans of the files, which the frame is made
        from and which keep the scans it makes; None for new ones, kept by
        nothing.
    row_index : str or None
        Name of a column put first, of each row's place among the rows of
        its run of files read with one scan (counted from 0 again in each
        run, so not the row's number in the input): polars counts the rows
        of the frame from this column alone, from the footers of the files,
        even beside other frames (`ddviz.compute.tableframe.table_frame`).
        None for no such column.

    Returns
    -------
    polars.LazyFrame
        The columns in the input's types (an added column as text), the
        rows of the files one after another: beside the column cache's
        columns, row for row.
    """
    kept = SourceScans() if scans is None else scans
    target = source_types(source)
    groups = _groups(source, columns, kept)
    frames = [_scan_group(source, g, columns, target, kept, row_index) for g in groups]
    return frames[0] if len(frames) == 1 else pl.concat(frames, how="vertical")
