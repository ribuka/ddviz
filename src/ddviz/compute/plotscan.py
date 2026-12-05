"""Scans of the plot's columns, the rows the automatic ranges are found among, and the finite minimum and maximum of a numeric column."""

from __future__ import annotations

from typing import Literal

import polars as pl

from ddviz.compute.axisposition import on_axis
from ddviz.compute.rowfilter import filter_columns, filter_conditions
from ddviz.compute.scan import scan_columns
from ddviz.shared.scatter import HIST_AXIS, RANGE_EXCLUDED_LABEL, ScatterSpec

# The rows a range is found among: ``"range"`` those of the local filter but
# the rows left out of the automatic ranges (`ScatterSpec.range_exclude`),
# ``"filter"`` those of the local filter, ``"every"`` every row.
RowSet = Literal["range", "filter", "every"]


def plot_scan(
    spec: ScatterSpec, columns: list[str], row_index: str | None = None
) -> pl.LazyFrame:
    """Return a scan of only `columns` of the plot.

    Each query gets its own scan: queries in one `collect_all` sharing a scan
    followed by a ``select`` made the streaming engine peak at about 6.7GB on
    100M rows, against about 1.2GB with separate scans.

    Parameters
    ----------
    spec : ScatterSpec
        The plot, with the file of each column.
    columns : list of str
        The columns to read; one given twice is read once.
    row_index : str or None, optional
        The name of a row index column to add, None for none.

    Returns
    -------
    polars.LazyFrame
        The scan of the columns.
    """
    return scan_columns({c: spec.files[c] for c in dict.fromkeys(columns)}, row_index)


def row_sets(spec: ScatterSpec) -> list[RowSet]:
    """Return the rows the automatic ranges, the color scale and the cuts are found among, in the order a column without a value among one falls back to the next.

    Those of the local filter but the rows left out
    (`ScatterSpec.range_exclude`), then those of the filter, then every
    row; each only when it differs from the one before.

    Parameters
    ----------
    spec : ScatterSpec
        The plot.

    Returns
    -------
    list of str
        The row sets (`RowSet`), every row last; ``["every"]`` alone
        without a filter or rows left out.
    """
    sets: list[RowSet] = []
    if spec.range_exclude is not None:
        sets.append("range")
    if spec.filters:
        sets.append("filter")
    sets.append("every")
    return sets


def range_kept(spec: ScatterSpec) -> tuple[list[str], list[pl.Expr]]:
    """Return the column and the condition that keep a row in the automatic ranges, those of the rows left out (`ScatterSpec.range_exclude`).

    The flag has no null: a row of another value than
    `ddviz.shared.scatter.RANGE_EXCLUDED_LABEL` is kept.

    Parameters
    ----------
    spec : ScatterSpec
        The plot.

    Returns
    -------
    tuple of list
        The column read and the condition; both empty without rows left out.
    """
    if spec.range_exclude is None:
        return [], []
    return [spec.range_exclude], [pl.col(spec.range_exclude) != RANGE_EXCLUDED_LABEL]


def rows_scan(spec: ScatterSpec, columns: list[str], rows: RowSet) -> pl.LazyFrame:
    """Return a scan of `columns` over the rows of `rows`, reading the columns of their conditions besides.

    Parameters
    ----------
    spec : ScatterSpec
        The plot.
    columns : list of str
        The columns to read.
    rows : str
        The rows to keep (`RowSet`).

    Returns
    -------
    polars.LazyFrame
        The scan of the columns over those rows.
    """
    read, conditions = [], []
    if rows != "every":
        read += filter_columns(spec.filters)
        conditions += filter_conditions(spec.filters)
    if rows == "range":
        kept_columns, kept = range_kept(spec)
        read += kept_columns
        conditions += kept
    scan = plot_scan(spec, [*columns, *read])
    return scan.filter(*conditions) if conditions else scan


def range_query(
    spec: ScatterSpec, column: str, rows: RowSet = "every", log: bool = False
) -> pl.LazyFrame:
    """Return the query of the finite minimum and maximum of a numeric column.

    Among the rows of `rows`, reading the column and the columns of their
    conditions alone; `log` takes only the positive values, those a log
    axis draws.

    Parameters
    ----------
    spec : ScatterSpec
        The plot.
    column : str
        The numeric column.
    rows : str, optional
        The rows to take (`RowSet`).
    log : bool, optional
        Whether to take only the positive values.

    Returns
    -------
    polars.LazyFrame
        The query of one row with ``min`` and ``max``, null without such a
        value.
    """
    if column == HIST_AXIS:
        # The counts' axis of the histograms of X alone is 0 on every row:
        # its range reads no files, as the scan reads none for it.
        return pl.LazyFrame({"min": [0.0], "max": [0.0]})
    value = pl.col(column).cast(pl.Float64)
    # Not ``value.filter(...)``: a filter inside an expression holds the rows
    # it keeps until the minimum is taken, and the ranges of x and y on 1.11
    # billion rows went past 6GB; nulls in their place peaked at 0.69GB.
    finite = pl.when(on_axis(value, log)).then(value)
    return rows_scan(spec, [column], rows).select(
        finite.min().alias("min"), finite.max().alias("max")
    )


def found_ranges(
    spec: ScatterSpec, columns: list[str], rows: RowSet, log: bool = False
) -> dict[str, tuple[float, float] | None]:
    """Return the finite (`log`: positive) minimum and maximum of each column, None for one without such a value (`range_query`).

    Parameters
    ----------
    spec : ScatterSpec
        The plot.
    columns : list of str
        The numeric columns.
    rows : str
        The rows to take (`RowSet`).
    log : bool, optional
        Whether to take only the positive values.

    Returns
    -------
    dict
        The minimum and maximum of each column, None for one without such a
        value.
    """
    if not columns:
        return {}
    found = pl.collect_all(
        [range_query(spec, c, rows, log) for c in columns], engine="streaming"
    )
    out = {}
    for c, f in zip(columns, found, strict=True):
        lo, hi = f.row(0)
        out[c] = None if lo is None else (lo, hi)
    return out


def fallback_ranges(
    spec: ScatterSpec,
    columns: list[str],
    sets: list[RowSet],
    every_row: dict[str, tuple[float, float] | None] | None = None,
    log: bool = False,
) -> dict[str, tuple[float, float] | None]:
    """Return the finite (`log`: positive) minimum and maximum of each column among the first rows of `sets` that give it such a value (`found_ranges`).

    Each row set is read in one pass, of the columns left without a value
    by those before.

    Parameters
    ----------
    spec : ScatterSpec
        The plot.
    columns : list of str
        The numeric columns.
    sets : list of str
        The row sets to try in turn (`row_sets`, or the part of it left).
    every_row : dict or None, optional
        The minimum and maximum of each column among every row, which stand
        for its pass; None to read them when needed.
    log : bool, optional
        Whether to take only the positive values.

    Returns
    -------
    dict
        The minimum and maximum of each column, None for one without such a
        value among any of the rows.
    """
    found: dict[str, tuple[float, float] | None] = dict.fromkeys(columns)
    left = list(columns)
    for rows in sets:
        if not left:
            break
        if rows == "every" and every_row is not None:
            got = {c: every_row[c] for c in left}
        else:
            got = found_ranges(spec, left, rows, log)
        found.update(got)
        left = [c for c in left if got[c] is None]
    return found
