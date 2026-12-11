"""Lazy frame over the Parquet files that hold the columns of a plot."""

from __future__ import annotations

import polars as pl

from ddviz.compute.temporal import with_numbers
from ddviz.shared.scatter import (
    AS_READ,
    HIST_AXIS,
    ONE_BAND,
    PSEUDO_COLUMNS,
    read_column,
)


def scan_columns(
    files: dict[str, list[str]], row_index: str | None = None, numbers: bool = True
) -> pl.LazyFrame:
    """Return the columns of `files` side by side as one lazy frame.

    A column is held by a list of files read one after another (its parts
    in the column cache, one per source file) with one scan: on 100M rows
    split into 1,000 files, one scan of the list aggregated in about 4.9s
    and 5.5GB, as one file did in 3.2s and 5.1GB, while concatenating a scan
    per file went past 5.9GB at 100 files. Columns held by the same files
    share a scan; scans of different files are concatenated horizontally, so
    every list must have the same rows in the same order (the column cache
    holds copies of the source's columns).

    Parameters
    ----------
    files : dict of str to list of str
        Parquet files holding each column, in the order of the output columns.
        The pseudo columns (`ddviz.shared.scatter.PSEUDO_COLUMNS`) need no
        files, beside at least one column read from files:
        `ddviz.shared.scatter.ONE_BAND` is an empty text on every row,
        `ddviz.shared.scatter.HIST_AXIS` a 0. A name of
        `ddviz.shared.scatter.as_read` is its column's values as they are,
        whatever `numbers` says, read from the files given for it (those of
        its column).
    row_index : str or None
        Name of a row index column to put first. The first scan adds it:
        ``with_row_index`` on 100M rows raised the streaming peak from about
        4.1GB to 6.7GB.
    numbers : bool
        Whether temporal columns are read as numbers
        (`ddviz.compute.temporal.with_numbers`), as they are aggregated,
        filtered and selected; False keeps their values. An expression
        filter reads them as they are (`ddviz.shared.scatter.as_read`).

    Returns
    -------
    polars.LazyFrame
        The columns.
    """
    by_file: dict[tuple[str, ...], list[str]] = {}
    for column, paths in files.items():
        if column not in PSEUDO_COLUMNS:
            by_file.setdefault(tuple(paths), []).append(column)
    head = [] if row_index is None else [row_index]
    parts = [
        pl.scan_parquet(
            list(paths), row_index_name=row_index if i == 0 else None
        ).select((head if i == 0 else []) + [pl.col(read_column(c)).alias(c) for c in columns])
        for i, (paths, columns) in enumerate(by_file.items())
    ]
    frame = parts[0] if len(parts) == 1 else pl.concat(parts, how="horizontal")
    if ONE_BAND in files:
        frame = frame.with_columns(pl.lit("", pl.String).alias(ONE_BAND))
    if HIST_AXIS in files:
        frame = frame.with_columns(pl.lit(0.0, pl.Float64).alias(HIST_AXIS))
    frame = frame.select(head + list(files))
    return with_numbers(frame, kept=[c for c in files if c.startswith(AS_READ)]) if numbers else frame
