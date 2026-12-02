"""Read columns not in the column cache over every row of an input as one lazy frame (`scan_source`).

Unlike `ddviz.compute.rowsread`, which reads the rows of given row indices
a chunk at a time, this reads every row, for a caller that picks rows by
their values with a filter over the same rows of the column cache
(`ddviz.compute.keyorder`). Each file's values are those
`ddviz.compute.sourceread.file_values` gives; files after one another
whose columns have the same types are read with one scan.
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


def _groups(source: SourceFiles, columns: list[str]) -> list[list[int]]:
    """Return the source files in runs of files after one another whose columns among `columns` have the same types (absent for none)."""
    runs: list[list[int]] = []
    last = None
    for i, path in enumerate(source.paths):
        present = pl.scan_parquet(path).collect_schema()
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
) -> pl.LazyFrame:
    """Return the values of `columns` of source files of the same types, read with one scan."""
    paths = [source.paths[i] for i in files]
    present = pl.scan_parquet(paths[0]).collect_schema()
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
    scan = pl.scan_parquet(paths, row_index_name=_ROW, extra_columns="ignore")
    return scan.select(_ROW, *values.values()).drop(_ROW)


def scan_source(source: SourceFiles, columns: list[str]) -> pl.LazyFrame:
    """Return the values of columns not in the column cache, read from the source files, over every row of the input.

    Parameters
    ----------
    source : SourceFiles
        The source files.
    columns : list of str
        The columns, each in ``source.dtypes`` or ``source.generated``.

    Returns
    -------
    polars.LazyFrame
        The columns in the input's types (an added column as text), the
        rows of the files one after another, without a row index: beside
        the column cache's columns, row for row.
    """
    target = source_types(source)
    frames = [_scan_group(source, g, columns, target) for g in _groups(source, columns)]
    return frames[0] if len(frames) == 1 else pl.concat(frames, how="vertical")
