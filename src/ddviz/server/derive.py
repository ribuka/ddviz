"""Specs of new tasks derived from a drawn result: another view, size, filter or selection, or what a new plot carries from it.

A drawn result's manifest holds its spec and what its overview found (the
levels, the cuts, the color range); a derived spec reuses them, so that the
worker does not find them again. The color scale of a numeric color column
(the gradient's range, or the color's cuts) is that of the rows of the
filter, unless the page keeps one under the lock of the axes
(`ddviz.shared.scatter.ScatterSpec.color_scale`); so are the cuts of a
numeric symbol, row or col column (`ddviz.shared.scatter.ScatterSpec.kept_cuts`).
The levels of the categorical roles (`ddviz.shared.scatter.ScatterSpec.levels_of_filter`)
and axes are those of the rows of the filter: a result of another filter
leaves them for the worker to find again. The automatic ranges, the color
scale and the cuts are those of the rows of the filter but those flagged
out of them (`ddviz.shared.scatter.ScatterSpec.range_exclude`): a result
of another filter, or that left out other rows (another flag, its parts
painted over since, or none), leaves them for the worker to find again.

A new plot whose spec differs from an open result's only in how it is
drawn (`LOOKS`) carries what that result found (`carried`): the worker
finds again only the elements whose settings differ.
"""

from __future__ import annotations

from dataclasses import fields, replace

from ddviz.shared.axisscale import positions
from ddviz.shared.layout import (
    MARGIN_BOTTOM,
    MARGIN_LEFT,
    bottom_margin,
    left_margin,
)
from ddviz.shared.manifest import PlotManifest
from ddviz.shared.scatter import (
    ONE_BAND,
    Carried,
    LocalFilter,
    RefStats,
    ScatterSpec,
    Selection,
    View,
    filter_columns,
)

# The fields of a spec that `ddviz.compute.found.find` does not read: how
# the plot is drawn and which elements it aggregates, not the ranges and
# levels it finds. A spec that differs from an open result's only in these
# carries what that result found (`carried`); a field not listed, a new
# one included, carries nothing when it differs.
LOOKS = frozenset(
    {
        "width",
        "height",
        "margin_left",
        "margin_bottom",
        "hover",
        "hover_bytes",
        "colors",
        "view",
        "selection",
        "wrap_cols",
        "points",
        "box",
        "smooth",
        "hist",
        "bar",
        "line_width",
        "line_aggregation",
        "shape_size",
        "shape_sizes",
        "level_shapes",
        "ref_stats",
        "carried",
    }
)


def facets_of(manifest: PlotManifest) -> dict:
    """Return the row and col levels a result draws as panels.

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of a plot task.

    Returns
    -------
    dict
        ``{"row": levels, "col": levels}``.
    """
    return {role: manifest.levels[role] for role in ("row", "col")}


def drawn_scale(manifest: PlotManifest) -> dict | None:
    """Return the color scale a result draws its numeric color column with.

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of a plot task.

    Returns
    -------
    dict or None
        ``{"range": [lo, hi]}`` for a gradient, the cuts of the color
        (``{"breaks", "values"}``) for one cut into intervals, None for
        another color (`ddviz.shared.scatter.ScatterSpec.color_scale`).
    """
    spec = manifest.spec
    if spec.gradient:
        return {"range": list(manifest.color_range)}
    if "color" in spec.binned:
        cuts = manifest.cuts["color"]
        return {"breaks": list(cuts["breaks"]), "values": cuts["values"]}
    return None


def drawn_cuts(manifest: PlotManifest) -> dict[str, dict]:
    """Return the cuts a result draws its numeric symbol, row and col columns with.

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of a plot task.

    Returns
    -------
    dict of str to dict
        The cuts (``{"breaks", "values"}``) of each role of the spec's
        ``binned`` but the color (`ddviz.shared.scatter.ScatterSpec.kept_cuts`).
    """
    return {
        role: {
            "breaks": list(manifest.cuts[role]["breaks"]),
            "values": manifest.cuts[role]["values"],
        }
        for role in manifest.spec.binned
        if role != "color"
    }


def range_rows(spec: ScatterSpec) -> tuple:
    """Return what the automatic ranges, the color scale and the cuts of a spec are found among: its local filter, and the flag of the rows it leaves out with that flag's parts.

    Parameters
    ----------
    spec : ScatterSpec
        The spec of a result or of a new task.

    Returns
    -------
    tuple
        The filter, the flag (`ddviz.shared.scatter.ScatterSpec.range_exclude`)
        and its parts, None for both without one; a flag painted over has
        other parts.
    """
    excluded = spec.range_exclude
    return (spec.filters, excluded, None if excluded is None else spec.files[excluded])


def _own_cuts(manifest: PlotManifest | None, rows: tuple) -> dict[str, dict]:
    """Return the cuts a result draws of the roles whose cuts are those of `rows` (`range_rows`); none for a result of other rows, or the cuts kept by the page."""
    if manifest is None or range_rows(manifest.spec) != rows:
        return {}
    kept = manifest.spec.kept_cuts
    return {r: c for r, c in drawn_cuts(manifest).items() if r not in kept}


def _drawn_axis_levels(
    manifest: PlotManifest | None, filters: list[LocalFilter]
) -> dict[str, list[str]]:
    """Return the levels a result of `filters` draws of each categorical axis column; none for a result of another filter."""
    if manifest is None or manifest.spec.filters != filters:
        return {}
    return dict(manifest.axis_levels)


def _own_scale(manifest: PlotManifest | None, rows: tuple) -> dict | None:
    """Return the color scale a result draws when it is that of `rows` (`range_rows`); None for one of other rows, or kept by the page."""
    if (
        manifest is None
        or range_rows(manifest.spec) != rows
        or manifest.spec.color_scale is not None
    ):
        return None
    return drawn_scale(manifest)


def _view(
    manifest: PlotManifest,
    x_ranges: list,
    y_ranges: list,
    same_filter: bool,
    same_rows: bool,
    filter_levels: dict[str, list] | None = None,
    auto: PlotManifest | None = None,
    scale: dict | None = None,
    role_cuts: dict[str, dict] | None = None,
    axis_levels: dict[str, list[str]] | None = None,
    range_levels: dict[str, list[str]] | None = None,
    empty_levels: dict[str, list[int]] | None = None,
    find_empty_levels: bool = False,
    nonpositive: list[list[str]] | None = None,
) -> View:
    """Return the view of the given ranges with the result's levels, cuts, color range, boxes, smoothing lines, histograms, bar charts and statistics of the reference lines.

    A range None is the column's automatic range shown, holding the lines
    of the standard deviations
    (`ddviz.compute.aggregate.Aggregation.x_shown_auto`): that of `auto`, a
    result of the view's filter and rows left out of the automatic ranges
    (`range_rows`) whose panels the view draws, or else one the worker
    finds with the statistics of its panels. The view carries the
    automatic ranges of the data of `auto`, so that the worker does not
    find them again.

    For another filter, the facet levels, the boxes, the smoothing lines,
    the bar charts,
    the histograms and the statistics of the reference lines are left for the worker to
    find again over the rows it keeps, and so
    are the levels of the roles that it finds over those rows
    (`ddviz.shared.scatter.ScatterSpec.levels_of_filter`), unless
    `filter_levels` gives them, from a result of that filter. The levels of
    each categorical axis column are those of `axis_levels` (by default the
    result's); the worker finds those left out
    (`ddviz.shared.scatter.View.find_axis_levels`), and spans the bands of
    the levels drawn when a categorical axis takes its automatic range.
    `range_levels` are the levels the given ranges of the categorical axes
    are positions among (`ddviz.shared.scatter.View.range_levels`). The
    stacks of the points on
    a categorical axis (`ddviz.compute.stacks`) depend on the ranges and
    the size: the worker places them again.

    A numeric color column draws with the color scale `scale`
    (`drawn_scale`); without one, the worker finds that of the rows of the
    view's filter (`ddviz.shared.scatter.View.find_color_scale`). So do
    the numeric symbol, row and col columns with the cuts of `role_cuts`
    (`drawn_cuts`), the worker finding those of the roles left out
    (`ddviz.shared.scatter.View.find_cuts`). The facet levels, the boxes,
    the smoothing lines, the histograms, the bar charts and the statistics of the reference lines of the
    same filter are those of other panels when the cuts or the axis levels
    differ from the result's, and the smoothing lines and the histograms
    are binned over other automatic ranges when the rows left out of them
    differ (not `same_rows`): the worker finds them all again. A zoom keeps the
    statistics, the histograms and the bar charts of the overview, so that the lines and
    the bars stay where they are.
    The levels without rows of the roles that keep the levels of every row
    are `empty_levels`, or found by the worker with `find_empty_levels`
    (`ddviz.shared.scatter.View.empty_levels`). The log axes with a value
    not positive among the rows of the view's filter are `nonpositive`,
    from a result of that filter, or None for the worker to find
    (`ddviz.shared.scatter.View.nonpositive`).
    """
    levels = manifest.all_levels
    cuts, color_range = manifest.cuts, manifest.color_range
    numeric = drawn_scale(manifest) is not None
    if scale is not None and manifest.spec.gradient:
        color_range = list(scale["range"])
    elif scale is not None and numeric:
        cuts = {**cuts, "color": scale}
    role_cuts = role_cuts or {}
    find_cuts = [r for r in drawn_cuts(manifest) if r not in role_cuts]
    cuts = {**cuts, **role_cuts}
    axis_levels = manifest.axis_levels if axis_levels is None else axis_levels
    find_axis_levels = [c for c in manifest.axis_levels if c not in axis_levels]

    def panels_of(result: PlotManifest) -> bool:
        # Whether the view draws the panels of `result`, a result of its filter.
        return (
            not find_cuts
            and all(cuts[r] == result.cuts.get(r) for r in role_cuts)
            and axis_levels == result.axis_levels
        )

    same_panels = same_filter and same_rows and panels_of(manifest)
    # The automatic ranges shown hold the lines of the panels' statistics:
    # other panels have other lines, which the worker finds the range of.
    shown = None if auto is None or not panels_of(auto) else auto
    find_levels = []
    if not same_filter:
        if filter_levels is None:
            find_levels = manifest.spec.levels_of_filter()
        else:
            levels = {**levels, **filter_levels}
    categorical = set(manifest.axis_levels)

    def ranges(given: list, columns: list[str], known: list | None) -> list:
        # A categorical axis spans the bands of the levels the worker draws.
        return [
            list(r)
            if r is not None
            else None
            if known is None or c in categorical
            else list(known[i])
            for i, (r, c) in enumerate(zip(given, columns, strict=True))
        ]

    x_auto = None if auto is None else [list(r) for r in auto.x_auto]
    y_auto = None if auto is None else [list(r) for r in auto.y_auto]
    return View(
        x_ranges=ranges(
            x_ranges, manifest.spec.x, None if shown is None else shown.x_shown_auto
        ),
        y_ranges=ranges(
            y_ranges, manifest.spec.y, None if shown is None else shown.y_shown_auto
        ),
        x_auto=x_auto,
        y_auto=y_auto,
        levels=levels,
        facets=facets_of(manifest) if same_panels else None,
        cuts=cuts,
        color_range=color_range,
        axis_levels={
            c: axis_levels[c] for c in manifest.axis_levels if c in axis_levels
        },
        boxes=manifest.boxes if same_panels else [],
        smooths=manifest.smooths if same_panels else [],
        hists=manifest.hists if same_panels else [],
        bars=manifest.bars if same_panels else [],
        ref_stats=manifest.ref_stats if same_panels else [],
        find_levels=find_levels,
        find_axis_levels=find_axis_levels,
        find_color_scale=numeric and scale is None,
        find_cuts=find_cuts,
        empty_levels=empty_levels,
        find_empty_levels=find_empty_levels,
        range_levels=dict(range_levels or {}),
        nonpositive=None if nonpositive is None else [list(p) for p in nonpositive],
    )


def filtered_spec(
    spec: ScatterSpec, filters: list[LocalFilter], filter_files: dict[str, list[str]]
) -> ScatterSpec:
    """Return a spec of the same plot with another local filter.

    The columns it reads are those of `spec` and the filter's: a column a
    former filter read stays among them.

    Parameters
    ----------
    spec : ScatterSpec
        The spec of the plot (the overview's).
    filters : list of LocalFilter
        Conditions of the local filter.
    filter_files : dict
        Parts of each filter column in the column cache.

    Returns
    -------
    ScatterSpec
        The spec with the filter and its columns' files.
    """
    return replace(spec, files={**spec.files, **filter_files}, filters=list(filters))


def excluded_spec(spec: ScatterSpec, exclude: tuple[str, list[str]] | None) -> ScatterSpec:
    """Return a spec of the same plot leaving out of the automatic ranges the rows of the flag `exclude`, or none.

    Parameters
    ----------
    spec : ScatterSpec
        The spec of the plot.
    exclude : tuple or None
        The flag of the selected rows (`ddviz.server.source.Source.range_excluded`)
        and its parts in the column cache; None to leave no row out.

    Returns
    -------
    ScatterSpec
        The spec with `ddviz.shared.scatter.ScatterSpec.range_exclude` and the
        flag's files.
    """
    if exclude is None:
        return replace(spec, range_exclude=None)
    name, parts = exclude
    return replace(spec, files={**spec.files, name: parts}, range_exclude=name)


def resized_spec(
    manifest: PlotManifest,
    width: int,
    height: int,
    filters: list[LocalFilter],
    filter_files: dict[str, list[str]],
    x_ranges: list,
    y_ranges: list,
    margin_left: int = MARGIN_LEFT,
    margin_bottom: int = MARGIN_BOTTOM,
    known: PlotManifest | None = None,
    color_scale: dict | None = None,
    cuts: dict[str, dict] | None = None,
    range_levels: dict[str, list[str]] | None = None,
    zoomed: bool = False,
    exclude: tuple[str, list[str]] | None = None,
) -> ScatterSpec:
    """Return the spec of the overview for other ranges, size or filter, reusing its levels.

    The overview's facet panels are kept for the same filter; another
    filter finds its own (`ddviz.compute.aggregate.aggregate`). So does
    it the levels of the roles it finds over the rows of the filter
    (`ddviz.shared.scatter.ScatterSpec.levels_of_filter`) and those of the
    categorical axis columns, unless `known` is a result of that filter: a
    view aggregated with the new filter while zoomed gives them to the
    next views and to the overview, so that the series and the bands of
    one filter stay the same. A categorical axis column whose levels are
    those of every row
    (`ddviz.shared.scatter.ScatterSpec.keep_unfiltered_axis_levels`) keeps
    the overview's for any filter. The automatic ranges
    (`ddviz.compute.aggregate.Aggregation.x_auto`, and those shown,
    `x_shown_auto`) come from the overview
    or `known`, whichever is of the filter and the rows left out of them
    (`exclude`, `range_rows`); else the worker finds them, once per filter
    and rows left out. So does the color scale of a numeric color column
    (`drawn_scale`): that of those rows which the overview or
    `known` draws, else found by the worker; or `color_scale`, kept by the
    page, which the spec holds (`ddviz.shared.scatter.ScatterSpec.color_scale`)
    unless it is that of the filter. The cuts of the numeric symbol, row
    and col columns (`drawn_cuts`) are found so too, role by role, or kept
    by the page (`cuts`, `ddviz.shared.scatter.ScatterSpec.kept_cuts`).
    A view of another filter than the overview's (`zoomed`) tells the
    levels without a row among the rows of its filter of the color and
    symbol roles that keep the levels of every row
    (`ddviz.shared.scatter.View.empty_levels`): those of `known`, or else
    found by the worker. The legend marks them; the overview's own marks
    are of the levels it draws nothing of (``static/js/legend.js``). The
    log axes with a value not positive among the rows of the filter
    (`ddviz.shared.scatter.View.nonpositive`) are those of the overview or
    `known`, whichever is of the filter, whatever rows they leave out of
    the automatic ranges; else the worker finds them.

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of the overview.
    width, height : int
        Size of the plot area in pixels.
    filters : list of LocalFilter
        Conditions of the local filter.
    filter_files : dict
        Parts of each filter column in the column cache.
    x_ranges, y_ranges : list
        Data range of each x and y column, or None for its automatic range.
    margin_left : int, optional
        Left margin the page asks for, in pixels; kept within the width
        (`ddviz.shared.layout.left_margin`).
    margin_bottom : int, optional
        Bottom margin the page asks for, in pixels; kept within the height
        (`ddviz.shared.layout.bottom_margin`).
    known : PlotManifest, optional
        Another result of the plot, whose levels of the roles and the
        categorical axes, automatic ranges and color scale are taken when
        its filter is `filters`.
    color_scale : dict, optional
        The color scale the page keeps (`ddviz.server.plotoptions.parse_color_scale`),
        for a numeric color column; None for that of the filter.
    cuts : dict of str to dict, optional
        The cuts the page keeps (`ddviz.server.plotoptions.parse_cuts`), by
        role; a role left out takes those of the filter.
    range_levels : dict of str to list of str, optional
        Levels of the result the page shows, of each categorical axis column
        whose range it gives (`ddviz.server.plotoptions.parse_range_levels`):
        a range of other levels than those drawn becomes the automatic one
        (`ddviz.shared.scatter.View.range_levels`).
    zoomed : bool, optional
        Whether the spec is of a view of the ranges the page gives, not of
        the overview.
    exclude : tuple or None, optional
        The flag whose rows the automatic ranges leave out, and its parts
        (`excluded_spec`); None to leave none out.

    Returns
    -------
    ScatterSpec
        The spec, with the overview's limits of levels
        (`ddviz.shared.scatter.ScatterSpec.max_levels`); the caller puts
        those of the settings in effect (`ddviz.server.api_plot`).

    Raises
    ------
    ValueError
        Unless there is one range per x and per y column.
    """
    spec = manifest.spec
    if len(x_ranges) != len(spec.x) or len(y_ranges) != len(spec.y):
        raise ValueError("one range per x and y column")
    new = excluded_spec(filtered_spec(spec, filters, filter_files), exclude)
    rows = range_rows(new)
    same = spec.filters == filters
    same_rows = range_rows(spec) == rows
    filter_levels = None
    auto = manifest if same_rows else None
    known_empty = None
    # Whether a value is not positive is of every row of the filter, those
    # left out of the automatic ranges too.
    nonpositive = manifest.nonpositive if same else None
    if known is not None and known.spec.filters == filters:
        filter_levels = {r: known.all_levels[r] for r in spec.levels_of_filter()}
        known_empty = known.empty_levels
        if nonpositive is None:
            nonpositive = known.nonpositive
        if range_rows(known.spec) == rows:
            auto = known
    other_view = zoomed and not same
    # The one band is no column: it is the same for every filter. So are the
    # levels of every row of an axis column that keeps them: the view does
    # not find them again among the rows of its filter.
    kept = [ONE_BAND, *spec.keep_unfiltered_axis_levels]
    known_axes = {
        **{c: v for c, v in manifest.axis_levels.items() if c in kept},
        **_drawn_axis_levels(known, filters),
        **_drawn_axis_levels(manifest, filters),
    }
    own = _own_scale(manifest, rows) or _own_scale(known, rows)
    scale = own if color_scale is None else color_scale
    numeric = drawn_scale(manifest) is not None
    own_cuts = {**_own_cuts(known, rows), **_own_cuts(manifest, rows)}
    cuts = cuts or {}
    return replace(
        new,
        # The overview's own carries no other result's.
        carried=None,
        # A scale kept that is the filter's own is none kept.
        color_scale=color_scale if numeric and color_scale != own else None,
        kept_cuts={r: c for r, c in cuts.items() if c != own_cuts.get(r)},
        width=width,
        height=height,
        margin_left=left_margin(margin_left, width),
        margin_bottom=bottom_margin(margin_bottom, height),
        view=_view(
            manifest,
            x_ranges,
            y_ranges,
            same,
            same_rows,
            filter_levels,
            auto,
            scale,
            own_cuts | cuts,
            known_axes,
            range_levels,
            known_empty if other_view else None,
            other_view and known_empty is None and bool(spec.kept_level_roles()),
            nonpositive,
        ),
    )


def unchanged(manifest: PlotManifest | None, spec: ScatterSpec) -> bool:
    """Whether a result already has the panels, ranges, filter and rows left out of the automatic ranges (`range_rows`) of `spec`.

    A new size often keeps the layout: a grid that scrolls in both
    directions keeps its panels at their smallest size. A wrapped grid may
    put another number of panels to a row.

    Parameters
    ----------
    manifest : PlotManifest or None
        Manifest of the result, if any.
    spec : ScatterSpec
        The spec of a new task.

    Returns
    -------
    bool
        True when the result can stand for the task.
    """
    if manifest is None:
        return False
    _, layout = spec.facet_layout(manifest.levels)
    return (
        layout == manifest.layout
        and manifest.x_ranges == spec.view.x_ranges
        and manifest.y_ranges == spec.view.y_ranges
        and range_rows(manifest.spec) == range_rows(spec)
        and (
            manifest.spec.color_scale is None
            if spec.color_scale is None
            else drawn_scale(manifest) == spec.color_scale
        )
        and all(
            drawn_cuts(manifest)[r] == spec.kept_cuts[r]
            if r in spec.kept_cuts
            else r not in manifest.spec.kept_cuts
            for r in drawn_cuts(manifest)
        )
        and not spec.view.find_axis_levels
        and spec.view.axis_levels == manifest.axis_levels
        # A range of other levels than those drawn becomes the automatic one.
        and all(
            spec.view.axis_levels.get(c) == v for c, v in spec.view.range_levels.items()
        )
    )


def box_selection(
    manifest: PlotManifest,
    panel: int,
    x_range: tuple[float, float] | None,
    y_range: tuple[float, float] | None,
) -> Selection:
    """Return the rows a box drawn on a panel of a result selects.

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of the result.
    panel : int
        Index of the panel.
    x_range, y_range : tuple of float or None
        Data ranges of the box, in either order: of the values themselves,
        also on a log axis (`ddviz.shared.axisscale`).

    Returns
    -------
    Selection
        The selection.

    Raises
    ------
    ValueError
        For a panel the result does not have, a box without both ranges,
        or a box of a log axis over values that are not positive.
    """
    spec, levels, axes = manifest.spec, manifest.levels, manifest.axes
    if not 0 <= panel < axes.panels:
        raise ValueError("no such panel")
    if x_range is None or y_range is None:
        raise ValueError("a box needs x_range and y_range")
    xi, yj = axes.axes(panel)
    row, col = axes.facet(panel)
    return Selection(
        x=spec.x[xi],
        y=spec.y[yj],
        # The box is of the values; a log axis holds their positions.
        x_range=list(positions(tuple(sorted(x_range)), spec.x[xi] in spec.log_x)),
        y_range=list(positions(tuple(sorted(y_range)), spec.y[yj] in spec.log_y)),
        row=levels["row"][row] if spec.row else None,
        col=levels["col"][col] if spec.col else None,
    )


def selection_spec(manifest: PlotManifest, selection: Selection) -> ScatterSpec:
    """Return the spec of the task aggregating a selection over a result.

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of the result.
    selection : Selection
        The selected rows.

    Returns
    -------
    ScatterSpec
        The result's spec with its view and the selection.
    """
    return replace(
        manifest.spec,
        view=_view(
            manifest,
            manifest.x_ranges,
            manifest.y_ranges,
            True,
            True,
            auto=manifest,
            scale=drawn_scale(manifest),
            role_cuts=drawn_cuts(manifest),
        ),
        selection=selection,
        carried=None,
    )


def _found_key(spec: ScatterSpec) -> dict:
    """Return what `ddviz.compute.found.find` reads of a spec: its fields but `LOOKS`, and of ``files`` and ``temporal`` only those of the columns it reads.

    Those are the axis columns, the roles', the filter's and the flag of
    the rows left out of the automatic ranges; a column's parts follow its
    values (a flag painted over has other parts).
    """
    read = [
        *spec.x,
        *spec.y,
        spec.color,
        spec.symbol,
        spec.row,
        spec.col,
        *filter_columns(spec.filters),
        spec.range_exclude,
    ]
    columns = [c for c in dict.fromkeys(read) if c in spec.files]
    key = {f.name: getattr(spec, f.name) for f in fields(spec) if f.name not in LOOKS}
    key["files"] = {c: spec.files[c] for c in columns}
    key["temporal"] = {c: k for c, k in spec.temporal.items() if c in columns}
    return key


def carried(
    spec: ScatterSpec, results: list[PlotManifest | None]
) -> Carried | None:
    """Return what the overview of `spec` carries from an open result that read the same (`_found_key`).

    The first of `results` that did gives its automatic ranges, levels,
    cuts, color scale, levels of the axes and log axes with a value not
    positive; and its elements aggregated with the same settings: every
    box plot (they have no setting), the smoothing lines and the
    histograms of the same settings, every bar chart (the worker
    aggregates again those of another statistic or error bar), and the
    statistics of the reference lines of the columns that ask for the
    same ones (the n of the standard deviations only widens the range
    shown).

    Parameters
    ----------
    spec : ScatterSpec
        The spec of a new plot.
    results : list of PlotManifest or None
        Manifests of the open results, in the order to try them (the
        overview, then the view); None for one not open.

    Returns
    -------
    Carried or None
        What the spec carries; None when no result read the same.
    """
    key = _found_key(spec)
    manifest = next(
        (m for m in results if m is not None and _found_key(m.spec) == key), None
    )
    if manifest is None:
        return None
    drawn = manifest.spec
    return Carried(
        x_auto=manifest.x_auto,
        y_auto=manifest.y_auto,
        all_levels=manifest.all_levels,
        levels=manifest.levels,
        cuts=manifest.cuts,
        color_range=manifest.color_range,
        axis_levels=manifest.axis_levels,
        nonpositive=manifest.nonpositive,
        boxes=manifest.boxes,
        smooths=manifest.smooths if spec.smooth == drawn.smooth else [],
        hists=manifest.hists if spec.hist == drawn.hist else [],
        bars=manifest.bars,
        ref_stats=_carried_ref_stats(spec, manifest),
    )


def _carried_ref_stats(spec: ScatterSpec, manifest: PlotManifest) -> list[RefStats]:
    """Return the statistics of the reference lines of a result whose column asks for the same mean and deviation and percentiles in `spec`."""
    asked = {r.column: (r.moments, r.quantiles) for r in manifest.spec.ref_stats}
    same = {
        r.column
        for r in spec.ref_stats
        if asked.get(r.column) == (r.moments, r.quantiles)
    }
    return [s for s in manifest.ref_stats if (s.x if s.role == "x" else s.y) in same]
