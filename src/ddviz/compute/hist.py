"""Histograms drawn behind the points of a scatter plot.

Each panel counts its rows along one of its axis columns
(`ddviz.shared.scatter.Histogram.axis`), one histogram per facet cell and
color level: the symbol levels do not split them, as they do not split the
lines joining the points. A numeric column (a temporal one too) is cut into
bins of equal width over its automatic range, measured in positions on its
axis (the log10 of the values on a log axis); the rows outside it, and those
at its right end, fall in the end bins. A categorical column counts each of
its levels instead.
"""

from __future__ import annotations

import numpy as np
import polars as pl

CELL = "__cell"
LEVEL = "__level"
BIN = "__bin"
_N = "__n"


def edges(bounds: tuple[float, float], n: int) -> list[float]:
    """Return the edges of `n` bins of equal width over `bounds`.

    Parameters
    ----------
    bounds : tuple of float
        The range cut, as positions on the axis.
    n : int
        Number of bins.

    Returns
    -------
    list of float
        The ``n + 1`` edges, ascending.
    """
    return np.linspace(bounds[0], bounds[1], n + 1).tolist()


def bin_index(position: pl.Expr, bounds: tuple[float, float], n: int) -> pl.Expr:
    """Return the bin of each position among `n` bins of equal width over `bounds`.

    Parameters
    ----------
    position : polars.Expr
        Finite positions on the axis.
    bounds : tuple of float
        The range cut.
    n : int
        Number of bins.

    Returns
    -------
    polars.Expr
        The bin from 0 to ``n - 1`` as Int64: a position below the range
        is in the first, one at its right end or above it in the last. A
        range of no width puts every row in the first.
    """
    lo, hi = bounds
    if not hi > lo:
        return pl.lit(0, pl.Int64)
    scaled = (position - lo) * (n / (hi - lo))
    return scaled.floor().clip(0, n - 1).cast(pl.Int64)


def count_query(
    frame: pl.LazyFrame, cell: pl.Expr, level: pl.Expr, bins: pl.Expr
) -> pl.LazyFrame:
    """Return the query of the rows of each facet cell, color level and bin.

    Parameters
    ----------
    frame : polars.LazyFrame
        The rows the panels draw.
    cell, level, bins : polars.Expr
        Each row's facet cell, color level and bin.

    Returns
    -------
    polars.LazyFrame
        One row per non-empty bin of each cell and level.
    """
    return (
        frame.select(cell.alias(CELL), level.alias(LEVEL), bins.alias(BIN))
        .filter(pl.col(BIN).is_not_null())
        .group_by(CELL, LEVEL, BIN)
        .agg(pl.len().alias(_N))
    )


def histograms(counts: pl.DataFrame, n_bins: int, n_col: int) -> list[list]:
    """Return the histogram of each facet cell and color level from what `count_query` collects.

    Parameters
    ----------
    counts : polars.DataFrame
        What `count_query` collects.
    n_bins : int
        Bins of each histogram.
    n_col : int
        Drawn col levels, of which a cell is ``row * n_col + col``.

    Returns
    -------
    list of list
        ``[row, col, level, counts]`` per cell and level with rows, in the
        order of the cells and the levels; ``counts`` holds the rows of each
        of the ``n_bins`` bins.
    """
    found = []
    ordered = counts.sort(CELL, LEVEL)
    for (cell, level), part in ordered.group_by(CELL, LEVEL, maintain_order=True):
        rows = np.zeros(n_bins, dtype=np.int64)
        rows[part[BIN].to_numpy()] = part[_N].to_numpy()
        found.append([int(cell) // n_col, int(cell) % n_col, int(level), rows.tolist()])
    return found
