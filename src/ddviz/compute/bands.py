"""Bands of categorical axes: a band per level, and the jitter of a box plot's outliers.

Level ``i`` of a categorical axis column is the band centered on position
``i`` (the axis spans ``-0.5`` to ``n - 0.5``); the points of a row lie at
its center, or apart in it where rows share their coordinates
(`ddviz.compute.stacks`). The outliers of a box plot spread in the slot of
their series by a jitter from their row index (`jitter`), so that a row
keeps its place over zooms, sizes and processes.
"""

from __future__ import annotations

import polars as pl

# Step of the jitter by row index: the golden ratio's, so that consecutive
# rows spread evenly.
JITTER_X = 0.6180339887498949


def band_range(levels: list) -> tuple[float, float]:
    """Return the data range of a categorical axis: its bands and nothing more.

    Parameters
    ----------
    levels : list
        The axis column's levels.

    Returns
    -------
    tuple of float
        ``(-0.5, n - 0.5)``; ``(-0.5, 0.5)`` without levels.
    """
    return (-0.5, max(len(levels), 1) - 0.5)


def band_center(column: str, levels: list[str] | None) -> pl.Expr:
    """Return where a row's center lies along an axis, as a float: its level's index among `levels`, or its value without levels.

    Parameters
    ----------
    column : str
        The axis column.
    levels : list of str or None
        The column's levels on a categorical axis; None on a numeric axis.

    Returns
    -------
    polars.Expr
        The centers: null for a value that is not among the levels.
    """
    if levels is not None:
        return level_index(column, levels).cast(pl.Float64)
    return pl.col(column).cast(pl.Float64)


def level_index(column: str, levels: list[str]) -> pl.Expr:
    """Return the index of each row's level of a categorical column, null for a null value or one that is no level.

    A value that is no level is that of a row the query leaves out: a level
    a local filter drops (the levels are those of the rows it keeps), or an
    empty text where a filter on the index pushed down into the Parquet
    reader sees the slot of a null value (polars 2.1, a categorical column
    on both axes). polars evaluates the conditions of a filter together
    over every row, so the index of such a row must not fail the query
    (Issue #724).

    Parameters
    ----------
    column : str
        The column.
    levels : list of str
        Its levels as text.

    Returns
    -------
    polars.Expr
        The index as Int64.
    """
    # An Enum cast streams; replace_strict on 100M rows took over 9GB.
    return (
        pl.col(column)
        .cast(pl.String)
        .cast(pl.Enum(levels), strict=False)
        .to_physical()
        .cast(pl.Int64)
    )


def jitter(index: str, step: float) -> pl.Expr:
    """Return a spread of the rows from -1 to 1 by their row index."""
    return ((pl.col(index).cast(pl.Float64) * step) % 1.0) * 2 - 1
