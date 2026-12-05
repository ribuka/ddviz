"""The color scale, and the cuts of the numeric roles."""

from __future__ import annotations

from collections.abc import Callable

from ddviz.compute.cuts import cut_labels, find_cuts
from ddviz.compute.plotscan import RowSet, found_ranges, row_sets, rows_scan
from ddviz.shared.missing import MISSING
from ddviz.shared.scatter import Binning, ScatterSpec


def numeric_color(spec: ScatterSpec) -> bool:
    """Return whether the color column is numeric: a gradient, or cut into intervals.

    Parameters
    ----------
    spec : ScatterSpec
        The plot.

    Returns
    -------
    bool
        Whether the plot has a color column, and it is numeric.
    """
    return spec.gradient or "color" in spec.binned


def found_color_scale(spec: ScatterSpec, rows: RowSet) -> dict | None:
    """Return the color scale of the finite values of a numeric color column, among the rows of `rows`.

    ``{"range": (lo, hi)}`` for a gradient, the cuts (`find_cuts`) of a
    column cut into intervals; None without a finite value. The rows are
    read in passes of their own, of the color column and the columns of
    their conditions alone, as the automatic ranges are (`ddviz.compute.plotscan.range_query`).

    Parameters
    ----------
    spec : ScatterSpec
        The plot, with a numeric color column.
    rows : str
        The rows to take (`ddviz.compute.plotscan.RowSet`).

    Returns
    -------
    dict or None
        The color scale, None without a finite value.
    """
    if spec.gradient:
        found = found_ranges(spec, [spec.color], rows)[spec.color]
        return None if found is None else {"range": found}
    return found_cuts(spec, spec.color, spec.binned["color"], rows)


def found_cuts(
    spec: ScatterSpec, column: str, binning: Binning, rows: RowSet
) -> dict | None:
    """Return the cuts (`find_cuts`) of the finite values of a numeric column, among the rows of `rows`; None without a finite value.

    The rows are read in a pass of their own, of the column and the
    columns of their conditions alone.

    Parameters
    ----------
    spec : ScatterSpec
        The plot.
    column : str
        The numeric column.
    binning : Binning
        How the column is cut into intervals.
    rows : str
        The rows to take (`ddviz.compute.plotscan.RowSet`).

    Returns
    -------
    dict or None
        The cuts, None without a finite value.
    """
    cuts = find_cuts(rows_scan(spec, [column], rows), column, binning)
    return cuts if cuts["breaks"] else None


def first_found(
    spec: ScatterSpec, find: Callable[[RowSet], dict | None]
) -> dict | None:
    """Return what `find` gives among the first rows of `ddviz.compute.plotscan.row_sets` with a finite value, or None without one.

    The overview stops before every row: it found those among the levels.

    Parameters
    ----------
    spec : ScatterSpec
        The plot, with its view, if any.
    find : callable
        Returns the scale or the cuts among the rows it is given, None
        without a finite value.

    Returns
    -------
    dict or None
        What `find` gave, None when no rows read gave a finite value.
    """
    for rows in row_sets(spec):
        if rows == "every" and spec.view is None:
            return None
        found = find(rows)
        if found is not None:
            return found
    return None


def color_scale(spec: ScatterSpec, progress: Callable[[str], None]) -> dict | None:
    """Return the color scale a numeric color column draws with, or None to keep the one known.

    The scale kept by the page (`ScatterSpec.color_scale`) comes first.
    Else the overview of a filter or rows left out of the automatic ranges
    (`ScatterSpec.range_exclude`), and a view that finds it again
    (`ddviz.shared.scatter.View.find_color_scale`), take that of the rows of
    the filter but those left out; one that they leave without a finite
    value takes that of the rows of the filter, then that of every row: the
    overview's own, or found again by a view (`first_found`). The overview
    without a filter and rows left out keeps that of every row, with no
    pass more.

    Parameters
    ----------
    spec : ScatterSpec
        The plot.
    progress : callable
        Called with ``"scale"`` before the rows are read.

    Returns
    -------
    dict or None
        The color scale, None to keep the one known (or for a color column
        that is not numeric).
    """
    if not numeric_color(spec):
        return None
    if spec.color_scale is not None:
        return spec.color_scale
    view = spec.view
    if (view is None and row_sets(spec) == ["every"]) or (
        view is not None and not view.find_color_scale
    ):
        return None
    progress("scale")
    found = first_found(spec, lambda rows: found_color_scale(spec, rows=rows))
    if found is None and view is None:
        return None
    if found is None:
        # As the overview has it for a column without a finite value.
        return (
            {"range": (0.0, 1.0)} if spec.gradient else {"breaks": [], "values": False}
        )
    return found


def role_cuts(
    spec: ScatterSpec, roles: dict[str, str | None], progress: Callable[[str], None]
) -> dict[str, dict]:
    """Return the cuts the roles of ``binned`` but the color (symbol, row, col) draw with; a role left out keeps those known.

    As the color scale (`color_scale`): the cuts kept by the page
    (`ScatterSpec.kept_cuts`) come first. Else the overview of a filter or
    rows left out of the automatic ranges, and a view that finds them again
    (`ddviz.shared.scatter.View.find_cuts`), take those of the rows of the
    filter but those left out; a role that they leave without a finite
    value takes those of the rows of the filter, then those of every row:
    the overview's own, or found again by a view (`first_found`). The
    overview without a filter and rows left out keeps those of every row,
    with no pass more. A column on two roles is read once.

    Parameters
    ----------
    spec : ScatterSpec
        The plot.
    roles : dict
        The column of each role, None for a role without one.
    progress : callable
        Called with ``"cuts"`` before the rows are read.

    Returns
    -------
    dict
        The cuts of each role found again.
    """
    view = spec.view
    every = row_sets(spec) == ["every"]
    found: dict[str, dict] = {}
    by_column: dict[tuple[str, Binning], dict | None] = {}
    for role, binning in spec.binned.items():
        if role == "color":
            continue
        if role in spec.kept_cuts:
            found[role] = spec.kept_cuts[role]
            continue
        if (view is None and every) or (
            view is not None and role not in view.find_cuts
        ):
            continue
        key = (roles[role], binning)
        if key not in by_column:
            progress("cuts")
            column = roles[role]
            by_column[key] = first_found(
                spec, lambda rows, c=column, b=binning: found_cuts(spec, c, b, rows)
            )
        cuts = by_column[key]
        if cuts is not None:
            found[role] = cuts
        elif view is not None:
            # As the overview has it for a column without a finite value.
            found[role] = {"breaks": [], "values": False}
    return found


def scaled(
    spec: ScatterSpec,
    roles: dict[str, str | None],
    scale: dict | None,
    levels: dict[str, list],
    cuts: dict,
    color_range: tuple[float, float] | None,
) -> tuple[dict[str, list], dict, tuple[float, float] | None]:
    """Return the levels, the cuts and the color range with the color scale `scale` (`color_scale`, None to keep the one known) and the cuts of the other roles (`cuts`).

    The levels of each role cut into intervals are the names of its cuts,
    the missing level kept last: a view is given the levels of another
    result, and the cuts of the rows of its filter.

    Parameters
    ----------
    spec : ScatterSpec
        The plot.
    roles : dict
        The column of each role, None for a role without one.
    scale : dict or None
        The color scale (`color_scale`), None to keep the one known.
    levels : dict
        The levels of each role.
    cuts : dict
        The cuts of each role cut into intervals, with those found again.
    color_range : tuple of float or None
        The range of a gradient color column known.

    Returns
    -------
    tuple
        The levels, the cuts and the color range.
    """
    if scale is not None and spec.gradient:
        lo, hi = scale["range"]
        color_range = (float(lo), float(hi))
    elif scale is not None:
        cuts = {**cuts, "color": scale}
    cuts = {
        role: {"breaks": [float(b) for b in c["breaks"]], "values": bool(c["values"])}
        for role, c in cuts.items()
    }
    named = dict(levels)
    for role in spec.binned:
        names = cut_labels(cuts[role], spec.temporal.get(roles[role]))
        if levels[role][-1:] == [MISSING]:
            names = [*names, MISSING]
        named[role] = names
    return named, cuts, color_range
