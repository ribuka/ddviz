"""Builds the plotly figure of a plot task: the axes of a facet grid.

The series images are not plotly traces: the page draws them on a canvas
from the figure's axes (``static/js/layers.js``). The legend and the axis
names are not plotly's either: the page shows them outside the scrolled
figure (``static/js/legend.js`` and the drop zones), and so are the tick
labels and facet labels of a grid that scrolls (``static/js/sticky.js``).
"""

from __future__ import annotations

import math
from dataclasses import asdict
from typing import TypedDict

from ddviz.server.derive import drawn_cuts, drawn_scale
from ddviz.server.labeltext import facet_text, fit_text, level_text, plotly_text
from ddviz.shared.layout import (
    MARGIN_LEFT,
    MARGIN_RIGHT,
    MARGIN_TOP,
    AxisGrid,
    GridLayout,
    wrap_columns,
)
from ddviz.shared.manifest import PlotManifest
from ddviz.shared.missing import shown_level
from ddviz.shared.scatter import (
    BAND,
    BOX_DRAWN,
    ONE_BAND,
    PSEUDO_COLUMNS,
    Hists,
    ScatterSpec,
)
from ddviz.shared.shapes import SHAPES, kernel
from ddviz.shared.temporal import DATE_KINDS

# Each plot area is white with a light frame line around it, on a figure
# as white: the frame sets neighboring panels apart. The frame lies just
# outside the plot area, where the series canvas (clipped to it) does not
# cover it; with the one-pixel `GAP`, neighbors share one line. An axis
# that draws grid lines draws them fainter than the frame.
FRAME_COLOR = "#d0d0d0"
PAPER_COLOR = "#fff"
PLOT_COLOR = "#fff"
GRID_COLOR = "#ececec"
_FRAME = {
    "showline": True,
    "mirror": True,
    "linecolor": FRAME_COLOR,
    "linewidth": 1,
    "gridcolor": GRID_COLOR,
}
# Room between the tick labels of a categorical axis, and from a y tick label
# to the left edge, in pixels.
TICK_PAD = 6
# Numeric ticks write an exponent as "1e+300", not plotly's "1×10³⁰⁰": the
# left margin had room for the exponent only, without the digits before it.
EXPONENT = {"exponentformat": "e"}
# The tick labels of a grid that scrolls are in the page's strips
# (``static/js/sticky.js``), from the text plotly makes for them: plotly
# makes them, but in no color. Without labels of its own (``showticklabels``
# off), plotly leaves the exponent out of that text ("1.05" for 1.05e+5).
HIDDEN_LABELS = {"tickfont": {"color": "rgba(0,0,0,0)"}}
# The range of the counts' axis of the histograms of X alone
# (`ddviz.shared.scatter.HIST_AXIS`) runs from 0 to the largest bar of every
# panel times this, so that the bar stays under the panel's top edge.
HIST_HEADROOM = 1.05
# Size in pixels of the shapes drawn in the panel that picks a level's
# shape (`_symbol`).
CHOICE_SIZE = 9


def _axis_suffix(panel: int) -> str:
    """Return the plotly axis suffix of a panel: "" for the first, else its number."""
    return "" if panel == 0 else str(panel + 1)


def _fitted(label: dict, text: str, shown: str) -> dict:
    """Return a facet label showing `shown`; one cut from `text` keeps it whole as its hover text."""
    if shown != text:
        label["hovertext"] = text
    return {"text": shown, **label}


def _for_plotly(label: dict) -> dict:
    """Return a facet label for plotly, which reads its text as markup; the page's strips set it as text."""
    escaped = {k: plotly_text(label[k]) for k in ("text", "hovertext") if k in label}
    return {**label, **escaped}


def _facet_labels(
    spec: ScatterSpec, levels: dict, layout: GridLayout, axes: AxisGrid
) -> list[dict]:
    """Return the facet labels above the grid and right of it, each over its panels.

    A wrapped grid has its labels above each panel instead, the level alone:
    the column's name is on the chip of its drop zone.
    """
    labels = []
    width = layout.width - layout.margin_left - MARGIN_RIGHT
    height = layout.height - MARGIN_TOP - layout.margin_bottom
    if spec.wrap:
        for panel, level in enumerate(levels["col"]):
            prow, pcol = divmod(panel, layout.ncol)
            lo, hi = layout.x_domain(pcol)
            label = {
                "x": (lo + hi) / 2,
                "y": layout.y_domain(prow)[1],
                "xanchor": "center",
                "yanchor": "bottom",
                "xref": "paper",
                "yref": "paper",
                "showarrow": False,
            }
            text = level_text(shown_level(level, levels["col"]))
            labels.append(_fitted(label, text, fit_text(text, (hi - lo) * width)))
        return labels
    if spec.col is not None:
        for col, level in enumerate(levels["col"]):
            lo = layout.x_domain(col * axes.nx)[0]
            hi = layout.x_domain(col * axes.nx + axes.nx - 1)[1]
            label = {
                "x": (lo + hi) / 2,
                "y": 1,
                # plotly's "auto" anchors a label left of the middle
                # third by its left end, right of it by its right end.
                "xanchor": "center",
                "yanchor": "bottom",
                "xref": "paper",
                "yref": "paper",
                "showarrow": False,
            }
            name = shown_level(level, levels["col"])
            shown = facet_text(spec.col, name, (hi - lo) * width)
            labels.append(_fitted(label, f"{spec.col} = {level_text(name)}", shown))
    if spec.row is not None:
        for row, level in enumerate(levels["row"]):
            lo = layout.y_domain(row * axes.ny + axes.ny - 1)[0]
            hi = layout.y_domain(row * axes.ny)[1]
            label = {
                "x": 1,
                "y": (lo + hi) / 2,
                "xanchor": "left",
                "yanchor": "middle",
                "xshift": 4,
                "textangle": 90,
                "xref": "paper",
                "yref": "paper",
                "showarrow": False,
            }
            name = shown_level(level, levels["row"])
            shown = facet_text(spec.row, name, (hi - lo) * height)
            labels.append(_fitted(label, f"{spec.row} = {level_text(name)}", shown))
    return labels


def _band_ticks(manifest: PlotManifest, column: str, room: float | None) -> dict:
    """Return the ticks of an axis column: a categorical one's levels at the middle of their bands, else plotly's.

    The page gives a categorical column's axis the ticks of the range it
    shows, thinned to labels that can be read (``static/js/bandticks.js``),
    from the levels of the meta (``axis_levels``); the figure has none. The
    one band has a tick under each series' box: a name longer than its
    room (``room`` pixels: its band's width on an x axis; None on a y axis,
    whose ticks have the left margin of `MARGIN_LEFT` whatever the figure's,
    which grows for the labels of the other y axes alone) ends in "…".
    """
    levels = manifest.axis_levels.get(column)
    if levels is None:
        return {}
    if column != ONE_BAND:
        return {"tickmode": "array", "tickvals": [], "ticktext": [], "showgrid": False}
    ticks = _series_ticks(manifest)
    if room is None:
        room = MARGIN_LEFT - TICK_PAD
    else:
        room = room / max(len(ticks), 1) - TICK_PAD
    texts = [fit_text(level_text(v), room) for v in ticks.values()]
    # plotly reads tick text as its own markup; the levels are the data's.
    return {
        "tickmode": "array",
        "tickvals": list(ticks),
        "ticktext": [plotly_text(t) for t in texts],
        "showgrid": False,
    }


def _date_axis(spec: ScatterSpec, column: str) -> dict:
    """Return the type of an axis column of a datetime, date or time: plotly's date axis, over milliseconds.

    A time lies on the first day of the epoch: its ticks show the time
    alone, to the millisecond when zoomed below a second.
    """
    kind = spec.temporal.get(column)
    if kind not in DATE_KINDS:
        return {}
    axis: dict = {"type": "date"}
    if kind == "time":
        axis["tickformatstops"] = [
            {"dtickrange": [None, 1000], "value": "%H:%M:%S.%L"},
            {"dtickrange": [1000, None], "value": "%H:%M:%S"},
        ]
    return axis


def _numeric_axis(manifest: PlotManifest, column: str) -> bool:
    """Return whether an axis column is drawn on a numeric axis: not categorical, temporal or a pseudo column.

    The page sets the range, ticks and reference lines of such an axis
    (``static/js/axisdialog.js``); the one band and the counts' axis
    (`ddviz.shared.scatter.PSEUDO_COLUMNS`) have none.
    """
    spec = manifest.spec
    return (
        column not in PSEUDO_COLUMNS
        and column not in manifest.axis_levels
        and column not in spec.temporal
    )


def _loggable_axis(manifest: PlotManifest, column: str) -> bool:
    """Return whether an axis column may lie on a log axis: a number or a duration (`ddviz.shared.axisscale.loggable`), not a pseudo column."""
    spec = manifest.spec
    return (
        column not in PSEUDO_COLUMNS
        and column not in manifest.axis_levels
        and spec.temporal.get(column) not in DATE_KINDS
    )


def _log_axis(log: bool) -> dict:
    """Return the type of a log axis: plotly's log axis, whose range is of exponents, as the result's ranges are."""
    return {"type": "log"} if log else {}


def _series_ticks(manifest: PlotManifest) -> dict[float, str]:
    """Return the ticks of the one band (`ddviz.shared.scatter.ONE_BAND`): each series' name under its box or bar.

    Without box plots and bar charts, or series (no color or symbol column, a gradient,
    or a color column without values) it has none. A series of a color
    level and a symbol level is named by both; without a color column,
    by its symbol level.
    A gradient beside its missing level (`ddviz.shared.missing`) names its
    own level by its column.
    """
    spec, levels = manifest.spec, manifest.levels
    colors, symbols = levels["color"], levels["symbol"]
    if not spec.box and spec.bar is None:
        return {}

    def name(c: object) -> str:
        if c is None:
            # Only a color column has a missing level.
            assert spec.color is not None
            return spec.color
        return shown_level(c, colors)

    if spec.color is None and spec.symbol is not None:
        # Symbol alone: each series is a symbol level, of the one color.
        names = [shown_level(o, symbols) for o in symbols]
    elif colors == [None]:
        return {}
    else:
        names = [
            name(c) if spec.symbol is None else f"{name(c)} / {shown_level(o, symbols)}"
            for c in colors
            for o in symbols
        ]
    if not names:
        return {}
    # The boxes split the band into a slot per series (``static/js/boxes.js``).
    slot = 2 * BAND / len(names)
    return {-BAND + slot * (s + 0.5): name for s, name in enumerate(names)}


def _color_scale(manifest: PlotManifest) -> dict:
    """Return how the page colors the series: by level, by intervals of a numeric column, or by a gradient."""
    spec = manifest.spec
    bins = spec.binned.get("color")
    if spec.gradient:
        kind = "gradient"
    elif bins is not None:
        kind = "bins"
    else:
        kind = "levels"
    return {
        "column": spec.color,
        "kind": kind,
        "bins": None if bins is None else asdict(bins),
        "range": manifest.color_range,
        # The scale the page keeps under the lock of the axes, as it sends
        # it back (`ddviz.server.plotoptions.parse_color_scale`), and whether
        # it was so kept, not that of the rows of the filter.
        "scale": drawn_scale(manifest),
        "kept": spec.color_scale is not None,
        # The kind of a temporal column, whose gradient's ticks are dates.
        "temporal": spec.temporal.get(spec.color),
        # Series per color level: one per symbol level.
        "shapes": len(manifest.levels["symbol"]),
    }


def _symbol(manifest: PlotManifest) -> dict | None:
    """Return the symbol levels and their marker shapes (`ddviz.shared.shapes.kernel`, rows from the top), or None without a symbol."""
    spec = manifest.spec
    if spec.symbol is None:
        return None
    levels = manifest.levels["symbol"]
    sizes = spec.marker_sizes(levels)
    shapes = spec.marker_shapes(levels)
    return {
        "column": spec.symbol,
        "levels": [str(v) for v in levels],
        # Size in pixels of each level's shapes (`ScatterSpec.marker_sizes`).
        "sizes": sizes if levels else [],
        # Shape of each level (`ScatterSpec.marker_shapes`).
        "shapes": shapes if levels else [],
        "kernels": [
            kernel(shapes[i], sizes[i]).astype(int).tolist() for i in range(len(levels))
        ],
        # Every shape a level can take, drawn in the panel that picks one.
        "choices": [
            {"name": name, "kernel": kernel(name, CHOICE_SIZE).astype(int).tolist()}
            for name in SHAPES
        ],
    }


def _panel_boxes(manifest: PlotManifest) -> dict[tuple, list[list[float]]]:
    """Return the box plots of each pair of axis columns and facet cell, as the page draws them: up to the ends of the whiskers (`BOX_DRAWN`), not the values of the file of the statistics alone."""
    boxes: dict[tuple, list[list[float]]] = {}
    for pair in manifest.boxes:
        for row, col, level, series, *box in pair.stats:
            boxes.setdefault((pair.x, pair.y, int(row), int(col)), []).append(
                [int(level), int(series), *box[:BOX_DRAWN]]
            )
    return boxes


def _panel_bars(manifest: PlotManifest) -> dict[tuple, list[list[float | None]]]:
    """Return the bar charts of each pair of axis columns and facet cell, as the page draws them: ``[level, series, n, value, low, high]`` each, ``low`` and ``high`` the ends of its error bar or None."""
    bars: dict[tuple, list[list[float | None]]] = {}
    for pair in manifest.bars:
        for row, col, level, series, n, value, low, high in pair.values:
            bars.setdefault((pair.x, pair.y, int(row), int(col)), []).append(
                [int(level), int(series), int(n), value, low, high]
            )
    return bars


def _panel_smooths(manifest: PlotManifest) -> dict[tuple, list[list]]:
    """Return the smoothing lines of each pair of axis columns and facet cell, as the page draws them."""
    smooths: dict[tuple, list[list]] = {}
    for pair in manifest.smooths:
        for row, col, series, xs, ys in pair.lines:
            smooths.setdefault((pair.x, pair.y, int(row), int(col)), []).append(
                [int(series), xs, ys]
            )
    return smooths


def _panel_smooth_fits(manifest: PlotManifest) -> dict[tuple, list[list]]:
    """Return what was fitted for the straight lines of each pair of axis columns and facet cell, as the page shows it."""
    fits: dict[tuple, list[list]] = {}
    for pair in manifest.smooths:
        for row, col, series, fit in pair.fits:
            fits.setdefault((pair.x, pair.y, int(row), int(col)), []).append(
                [int(series), fit]
            )
    return fits


def _panel_hists(hists: list[Hists]) -> dict[tuple, dict]:
    """Return the histograms of each pair of axis columns and facet cell, as the page draws them.

    Each is ``{"axis", "edges" | "levels", "counts": [[level, counts], ...]}``
    (`ddviz.shared.scatter.Hists`), keyed by ``(x, y, row, col)``.
    """
    found: dict[tuple, dict] = {}
    for pair in hists:
        bins = {"edges": pair.edges} if pair.edges is not None else {"levels": pair.levels}
        for row, col, level, counts in pair.counts:
            key = (pair.x, pair.y, int(row), int(col))
            panel = found.setdefault(key, {"axis": pair.axis, **bins, "counts": []})
            panel["counts"].append([int(level), counts])
    return found


def selection_hists(manifest: PlotManifest, hists: list[Hists]) -> list[dict | None]:
    """Return the histograms of the selected rows in each panel of a result of x alone, as the page draws them over its bars.

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of the result.
    hists : list of Hists
        The histograms of the selected rows, in the result's bins
        (`ddviz.shared.manifest.SelectionManifest.hists`).

    Returns
    -------
    list of dict or None
        Per panel of the result, in order, its histogram of the selected
        rows as the result's ``hist`` (`_panel_hists`) plus ``totals``:
        ``[[level, rows], ...]``, the rows of each level of the result's
        histogram of the panel, which a ``ratio`` divides by so that the
        selected bars stand on the result's scale (``static/js/hist.js``);
        None for a panel without selected rows.
    """
    spec, axes = manifest.spec, manifest.axes
    drawn, selected = _panel_hists(manifest.hists), _panel_hists(hists)
    found: list[dict | None] = []
    for panel in range(axes.panels):
        xi, yj = axes.axes(panel)
        row, col = axes.facet(panel)
        key = (spec.x[xi], spec.y[yj], row, col)
        hist = selected.get(key)
        if hist is not None:
            whole = drawn.get(key, {"counts": []})["counts"]
            hist = {**hist, "totals": [[level, sum(counts)] for level, counts in whole]}
        found.append(hist)
    return found


def hist_max(manifest: PlotManifest) -> dict[str, float]:
    """Return the largest bar of the histograms of every panel, for each height (``static/js/hist.js``).

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of the plot task.

    Returns
    -------
    dict
        ``{"count": <rows of a bin>, "ratio": <percentage of a bin among
        the rows of its panel and color level>, "ratio_panel": <percentage
        of a bin among the rows of every color level of its panel>}``, 0
        each without rows.
    """
    count = ratio = ratio_panel = 0.0
    for pair in manifest.hists:
        cells: dict[tuple, list[list[int]]] = {}
        for row, col, _, counts in pair.counts:
            cells.setdefault((row, col), []).append(counts)
        for levels in cells.values():
            panel = sum(map(sum, levels))
            for counts in levels:
                total = sum(counts)
                if total > 0:
                    count = max(count, float(max(counts)))
                    ratio = max(ratio, max(counts) / total * 100)
                    ratio_panel = max(ratio_panel, max(counts) / panel * 100)
    return {"count": count, "ratio": ratio, "ratio_panel": ratio_panel}


def fill_range(manifest: PlotManifest) -> list[float]:
    """Return the range of the shares' axis of bar charts stacked to 100 % (``"fill"``), the same in every panel.

    In each facet cell and level of each pair, the bars of the positive
    values stack up from 0 to their share of the sum of the absolute values
    of the level, and those of the negative values down to theirs
    (``static/js/barchart.js``): the range runs from `HIST_HEADROOM` times
    the largest share stacked down, below 0 (0 without negative values), to
    `HIST_HEADROOM` times the largest share stacked up; from 0 to
    `HIST_HEADROOM` times 100 without bars.

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of the plot task.

    Returns
    -------
    list of float
        ``[bottom, top]`` in percent.
    """
    up = down = 0.0
    for pair in manifest.bars:
        levels: dict[tuple, list[float]] = {}
        for row, col, level, _series, _n, value, *_ in pair.values:
            if math.isfinite(value):
                stack = levels.setdefault((row, col, level), [0.0, 0.0])
                stack[1 if value < 0 else 0] += abs(value)
        for positive, negative in levels.values():
            total = positive + negative
            if total > 0:
                up = max(up, positive / total * 100)
                down = max(down, negative / total * 100)
    if up == down == 0:
        up = 100.0
    return [-down * HIST_HEADROOM, up * HIST_HEADROOM]


def bars_filled(spec: ScatterSpec) -> bool:
    """Return whether the spec stacks its bar charts to 100 % (``"fill"``): their y axis is that of the shares (`fill_range`)."""
    return spec.bar is not None and spec.bar.position == "fill"


def count_range(top: float) -> list[float]:
    """Return the range of the counts' axis of the histograms of X alone whose largest bar is `top`: from 0 to `HIST_HEADROOM` times it, or to 1 without bars."""
    return [0.0, top * HIST_HEADROOM if top > 0 else 1.0]


def _panel_ref_stats(manifest: PlotManifest) -> dict[tuple, dict]:
    """Return the statistics of the reference lines of each pair of axis columns, facet cell and role, as the page draws them.

    Each is ``{"n", "mean", "std", "quantiles"}`` (`ddviz.shared.scatter.RefStats`),
    keyed by ``(x, y, row, col, role)``.
    """
    found: dict[tuple, dict] = {}
    for pair in manifest.ref_stats:
        for row, col, n, mean, std, quantiles in pair.stats:
            found[(pair.x, pair.y, int(row), int(col), pair.role)] = {
                "n": int(n),
                "mean": mean,
                "std": std,
                "quantiles": [[p, v] for p, v in quantiles],
            }
    return found


class FigureMeta(TypedDict):
    """What the page needs to draw a plot task's images, beside its figure.

    The page reads it as JSON (``static/js``); `ddviz.server.api_plot` adds
    the keys of the task's result to it.
    """

    # The panels in grid order, each ``{"xaxis", "yaxis", "x", "y", "facet",
    # "points", "boxes", "smooths", "smooth_fits", "hist", "bars", "ref_stats"}``: its axes, the indices of
    # its axis columns, its facet levels (row and col as text, or None),
    # whether the points of every row are drawn, its box plots (``[level,
    # series, n, low, q1, median, q3, high]`` each,
    # `ddviz.shared.scatter.Boxes`), smoothing lines (``[series, xs, ys]``
    # each, `ddviz.shared.scatter.Smooths`), what was fitted for its straight
    # lines (``[series, fit]`` each, ``fit`` the dict of
    # `ddviz.compute.regress.fit_values`; none for the other methods), the
    # histogram behind its points
    # (``{"axis", "edges" | "levels", "counts"}``: the axis counted, the
    # edges of the bins as positions on a numeric axis or the number of
    # levels of a categorical one, and ``[level, [rows of each bin]]`` of
    # each color level with rows; None without histograms or rows,
    # `ddviz.shared.scatter.Hists`), its bar charts (``[level, series, n,
    # value]`` each, `ddviz.shared.scatter.Bars`; empty without) and the statistics of the
    # reference lines of its x and y columns (``{"x", "y"}``, each ``{"n",
    # "mean", "std", "quantiles": [[p, value], ...]}`` or None: not asked
    # for, or no rows; `ddviz.shared.scatter.RefStats`).
    panels: list[dict]
    # The x and y axis columns.
    x_columns: list[str]
    y_columns: list[str]
    # The axes that hold the range of each x and y column; the axes of the
    # other panels match them.
    x_axes: list[str]
    y_axes: list[str]
    # Whether each x and y column is on a numeric axis: linear, and not
    # categorical, temporal or the one band. The axis dialog
    # (`static/js/axisdialog.js`) is of linear axes.
    x_numeric: list[bool]
    y_numeric: list[bool]
    # Whether each axis column may lie on a log axis (a number or a
    # duration), and whether it does; the ranges of a log axis are exponents.
    x_loggable: list[bool]
    y_loggable: list[bool]
    x_log: list[bool]
    y_log: list[bool]
    # Whether each y column is categorical: its labels are cut to the room of
    # `MARGIN_LEFT` (``static/js/bandticks.js``) and leave the left margin out
    # (``static/js/leftmargin.js``).
    y_categorical: list[bool]
    # Left margin in pixels (`ddviz.shared.layout.left_margin`).
    margin_left: int
    # Bottom margin in pixels (`ddviz.shared.layout.bottom_margin`).
    margin_bottom: int
    # The log axis columns with rows left out for a value not positive,
    # ``[role, column]`` each.
    nonpositive: list[list[str]]
    # The bin grid (`ddviz.shared.scatter.BinGrid`).
    grid: dict
    # The data range of each x and y column that the images cover (exponents
    # on a log axis).
    x_ranges: list[list[float]]
    y_ranges: list[list[float]]
    # The automatic range of the data of each x and y column over the rows
    # of the result's filter, in the same coordinates
    # (`ddviz.compute.aggregate.Aggregation.x_auto`): whether the lines of
    # the standard deviations of a new n leave it (``static/js/refstats.js``).
    x_auto: list[list[float]]
    y_auto: list[list[float]]
    # The automatic range shown of each x and y column, holding the lines
    # of the standard deviations
    # (`ddviz.compute.aggregate.Aggregation.x_shown_auto`): the overview's
    # ranges, and where Reset axes goes back to (``static/js/axisranges.js``).
    x_shown_auto: list[list[float]]
    y_shown_auto: list[list[float]]
    # Whether the automatic ranges, the color scale and the cuts left out
    # the rows flagged out of them
    # (`ddviz.shared.manifest.PlotManifest.range_exclude`): the page reuses
    # them while the rows it leaves out are the same (``static/js/rangeexclude.js``).
    range_exclude: bool
    # The color levels as text.
    series: list[str]
    # How the series are colored: ``kind`` is ``"levels"``, ``"bins"`` for the
    # intervals of a numeric column, or ``"gradient"``, whose images hold
    # grays from 1 to 255 over ``range``; ``shapes`` series per color level.
    color: dict
    # The cuts of each numeric symbol, row and col column (role to
    # ``{"breaks", "values"}``: `ddviz.server.derive.drawn_cuts`), which
    # the page keeps under the lock of the axes as it sends them back
    # (`ddviz.server.plotoptions.parse_cuts`); the column of each; and
    # whether some were so kept, not those of the rows of the filter.
    cuts: dict
    cut_columns: dict
    cuts_kept: bool
    # The symbol levels with their marker shapes, or None: series ``s`` is
    # color level ``s // shapes`` (of ``series``) and symbol level
    # ``s % shapes``.
    symbol: dict | None
    # For a view of another filter than the overview's, the color levels
    # (of ``series``) and symbol levels without a row among the rows of the
    # filter, of the roles that keep the levels of every row: the legend
    # marks them (``static/js/legend.js``). None for the overview and the
    # views of its filter, whose legend marks what the overview draws
    # nothing of (`ddviz.shared.scatter.View.empty_levels`).
    empty_levels: dict[str, list[int]] | None
    # Size in pixels of the markers of every series
    # (`ddviz.shared.shapes.marker`); a symbol level may have its own
    # (`symbol.sizes`).
    marker_size: int
    # Width in pixels of the lines joining the points, or None without
    # them; where the PNG of each color level's lines lies in the images file
    # (none for a level without lines), as ``images``.
    line_width: int | None
    # How the lines treat the rows of one x
    # (`ddviz.shared.scatter.ScatterSpec.line_aggregation`), or None without
    # lines.
    line_aggregation: str | None
    line_images: list[list[int] | None]
    # Where the mask of the outliers of the box plots over points of each
    # series lies in the images file (none for a series without them; empty
    # without box plots over points), as ``images``: the page draws those
    # pixels of the points at their opacity, the rest faded.
    outlier_images: list[list[int] | None]
    # The color of each series.
    colors: list[str]
    # Where the PNG of each series lies in the images file
    # (`ddviz.shared.manifest.IMAGES`); its panels are tiles, ``ncol`` to a
    # row, as `ddviz.compute.raster.atlas`.
    images: list[list[int] | None]
    # The panels to a row of the grid.
    ncol: int
    # Wrapped panels to a row with no number set (`wrap_columns` for the
    # levels and the size requested), whatever number the user set; None
    # without a wrap column.
    wrap_auto_cols: int | None
    # The Wrap column, whose panel labels hold its levels alone; the copied
    # graph image names it (``static/js/plotimage.js``). None without
    # wrapping.
    wrap_column: str | None
    # The rows drawn.
    rows: int
    # Whether the grid scrolls.
    scroll: bool
    # The facet labels of a grid that scrolls, in its strips
    # (``static/js/sticky.js``): plotly annotations in paper coordinates. The
    # figure has them instead when the grid fits, and a wrapped grid has
    # them in the figure only.
    facet_labels: list[dict]
    # The levels of each categorical axis column.
    axis_levels: dict[str, list[str]]
    # The categorical axis columns whose levels are those of every row, the
    # local filter aside (`ddviz.shared.scatter.ScatterSpec.keep_unfiltered_axis_levels`):
    # the page checks them in the axis menu (``static/js/axismenu.js``).
    keep_unfiltered_axis_levels: list[str]
    # Whether the x axis is the one band (`ddviz.shared.scatter.ONE_BAND`).
    one_band: bool
    # Whether the panels draw the histograms of their x columns alone
    # (`ddviz.server.plan.hist_only`): the y axis is that of their counts
    # (`ddviz.shared.scatter.HIST_AXIS`), from 0 to the largest bar of the
    # height drawn (``static/js/hist.js``); the figure's is of ``count``.
    hist_only: bool
    # The largest bar of every panel for each height (`hist_max`), or None
    # without `hist_only`.
    hist_max: dict[str, float] | None
    # What the panels draw of their histograms (`ddviz.shared.scatter.Histogram.kind`):
    # ``"hist"``, or ``"ecdf"`` in a figure of X alone with a numeric x
    # column; None without histograms.
    hist_kind: str | None
    # What the bars of the bar charts show (`ddviz.shared.scatter.BarSpec.stat`):
    # "mean", "median", "sum" or "count"; None without bar charts.
    bar_stat: str | None
    # How the bars of the series of a level are placed
    # (`ddviz.shared.scatter.BarSpec.position`): "dodge", "stack" or "fill";
    # None without bar charts.
    bar_position: str | None
    # What the error bars of the bars span (`ddviz.shared.scatter.BarSpec.error`):
    # "none", "se", "sd" or "ci95"; None without bar charts.
    bar_error: str | None
    # Whether the bar charts are stacked to 100 % ("fill"): the y axis is
    # that of their shares in percent (`fill_range`), with no zoom, pan,
    # dialog nor menu (``static/js/axisranges.js``), as the counts' axis of
    # `hist_only`.
    bar_fill: bool
    # Whether the plot draws a box plot or a bar chart: the save of its data
    # writes their statistics instead of its rows
    # (``POST /api/plot-data/{task}/statistics``, ``static/js/datamenu.js``).
    statistics: bool
    # The kind of each temporal column (`ddviz.shared.temporal.KINDS`): a
    # datetime, date or time axis is plotly's date axis over milliseconds.
    temporal: dict[str, str]
    # The statistics of the reference lines the result was aggregated with,
    # by column (`ddviz.shared.scatter.ScatterSpec.ref_stats`): ``{"moments",
    # "quantiles", "sigma"}``. The page aggregates the graph again when its
    # lines need more, or when another n of the standard deviations changes
    # the automatic range shown (``static/js/refstats.js``).
    ref_stats_asked: dict[str, dict]


def _base_layout(manifest: PlotManifest) -> dict:
    """Return the layout of the figure without its axes: size, margins and colors.

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of the plot task.

    Returns
    -------
    dict
        The plotly layout, with no annotations yet.
    """
    layout = manifest.layout
    return {
        "width": layout.width,
        "height": layout.height,
        "margin": {
            "l": layout.margin_left,
            "r": MARGIN_RIGHT,
            "t": MARGIN_TOP,
            "b": layout.margin_bottom,
            "autoexpand": False,
        },
        "hovermode": False,
        "dragmode": "pan",
        "showlegend": False,
        "paper_bgcolor": PAPER_COLOR,
        "plot_bgcolor": PLOT_COLOR,
        "annotations": [],
    }


def _axis_ids(manifest: PlotManifest) -> tuple[list[str], list[str]]:
    """Return the axes that hold the range of each x and of each y column.

    The first panel of each x column (the top row) and of each y column (the
    left column) holds its range; the other panels match it.

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of the plot task.

    Returns
    -------
    tuple of list of str
        The x axes and the y axes, as plotly names them (``"x"``, ``"x2"``).
    """
    axes = manifest.axes
    x_axes = [f"x{_axis_suffix(axes.panel(0, 0, xi, 0))}" for xi in range(axes.nx)]
    y_axes = [f"y{_axis_suffix(axes.panel(0, 0, 0, yj))}" for yj in range(axes.ny)]
    return x_axes, y_axes


def _x_axis(manifest: PlotManifest, panel: int, xi: int, x_axes: list[str]) -> dict:
    """Return the layout of the x axis of a panel.

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of the plot task.
    panel : int
        Index of the panel.
    xi : int
        Index of the x column of the panel.
    x_axes : list of str
        The axes that hold the range of each x column (`_axis_ids`).

    Returns
    -------
    dict
        The plotly layout of the axis.
    """
    spec, layout, axes = manifest.spec, manifest.layout, manifest.axes
    suffix = _axis_suffix(panel)
    x_axis = f"x{suffix}"
    # The bottom panel of each panel column, above the empty cells of a
    # wrapped grid, shows the x ticks.
    bottom = panel + layout.ncol >= axes.panels
    return {
        "domain": layout.x_domain(panel % layout.ncol),
        "anchor": f"y{suffix}",
        "range": list(manifest.x_ranges[xi]),
        "showticklabels": bottom,
        **(HIDDEN_LABELS if layout.scroll else {}),
        "zeroline": False,
        **EXPONENT,
        **_band_ticks(manifest, spec.x[xi], layout.panel_width),
        **_date_axis(spec, spec.x[xi]),
        **_log_axis(spec.x[xi] in spec.log_x),
        **_FRAME,
        **({"matches": x_axes[xi]} if x_axis != x_axes[xi] else {}),
    }


def _y_axis(
    manifest: PlotManifest,
    panel: int,
    yj: int,
    y_axes: list[str],
    tops: dict[str, float] | None,
    shares: list[float] | None,
) -> dict:
    """Return the layout of the y axis of a panel.

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of the plot task.
    panel : int
        Index of the panel.
    yj : int
        Index of the y column of the panel.
    y_axes : list of str
        The axes that hold the range of each y column (`_axis_ids`).
    tops : dict or None
        The largest bars of every panel (`hist_max`) when the panels draw
        histograms alone (`ddviz.server.plan.hist_only`), else None.
    shares : list of float or None
        The range of the shares' axis (`fill_range`) when the bar charts
        are stacked to 100 %, else None.

    Returns
    -------
    dict
        The plotly layout of the axis.
    """
    spec, layout = manifest.spec, manifest.layout
    prow, pcol = divmod(panel, layout.ncol)
    suffix = _axis_suffix(panel)
    y_axis = f"y{suffix}"
    counts = tops is not None
    if counts:
        # The counts' axis takes the range of the bars, and no zoom nor pan:
        # the page sets it for the height drawn.
        y_range = count_range(tops["count"])
    elif shares is not None:
        # So does the shares' axis of the bars stacked to 100 %.
        y_range = shares
    else:
        y_range = list(manifest.y_ranges[yj])
    return {
        "domain": layout.y_domain(prow),
        "anchor": f"x{suffix}",
        "range": y_range,
        **({"fixedrange": True} if counts or shares is not None else {}),
        **({"ticksuffix": "%"} if shares is not None else {}),
        "showticklabels": pcol == 0,
        **(HIDDEN_LABELS if layout.scroll else {}),
        # plotly hides a label that would cross the figure's left edge;
        # the page measures every label to size the left margin
        # (``static/js/leftmargin.js``), so they all show.
        "ticklabeloverflow": "allow",
        "zeroline": False,
        **EXPONENT,
        **_band_ticks(manifest, spec.y[yj], None),
        **_date_axis(spec, spec.y[yj]),
        **_log_axis(spec.y[yj] in spec.log_y),
        **_FRAME,
        **({"matches": y_axes[yj]} if y_axis != y_axes[yj] else {}),
    }


def _panel(
    manifest: PlotManifest,
    panel: int,
    boxes: dict[tuple, list[list[float]]],
    smooths: dict[tuple, list[list]],
    smooth_fits: dict[tuple, list[list]],
    hists: dict[tuple, dict],
    bars: dict[tuple, list[list[float]]],
    ref_stats: dict[tuple, dict],
) -> dict:
    """Return what the page needs of a panel (`FigureMeta.panels`).

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of the plot task.
    panel : int
        Index of the panel.
    boxes : dict
        The box plots of each panel (`_panel_boxes`).
    smooths : dict
        The smoothing lines of each panel (`_panel_smooths`).
    smooth_fits : dict
        What was fitted for the straight lines of each panel
        (`_panel_smooth_fits`).
    hists : dict
        The histograms of each panel (`_panel_hists`).
    bars : dict
        The bar charts of each panel (`_panel_bars`).
    ref_stats : dict
        The statistics of the reference lines of each panel and role
        (`_panel_ref_stats`).

    Returns
    -------
    dict
        The axes, axis columns and facet levels of the panel, whether its
        points are drawn, its box plots, smoothing lines and what was fitted
        for them, its histogram, its bar charts, and the
        statistics of its reference lines.
    """
    spec, axes, levels = manifest.spec, manifest.axes, manifest.levels
    xi, yj = axes.axes(panel)
    suffix = _axis_suffix(panel)
    facet = [
        None if getattr(spec, role) is None else str(levels[role][i])
        for role, i in zip(("row", "col"), axes.facet(panel), strict=True)
    ]
    row, col = axes.facet(panel)
    return {
        "xaxis": f"x{suffix}",
        "yaxis": f"y{suffix}",
        "x": xi,
        "y": yj,
        "facet": facet,
        "points": spec.draws_points(spec.x[xi], spec.y[yj]),
        "boxes": boxes.get((spec.x[xi], spec.y[yj], row, col), []),
        "smooths": smooths.get((spec.x[xi], spec.y[yj], row, col), []),
        "smooth_fits": smooth_fits.get((spec.x[xi], spec.y[yj], row, col), []),
        "hist": hists.get((spec.x[xi], spec.y[yj], row, col)),
        "bars": bars.get((spec.x[xi], spec.y[yj], row, col), []),
        "ref_stats": {
            role: ref_stats.get((spec.x[xi], spec.y[yj], row, col, role))
            for role in ("x", "y")
        },
    }


def _meta(
    manifest: PlotManifest,
    panels: list[dict],
    x_axes: list[str],
    y_axes: list[str],
    labels: list[dict],
    tops: dict[str, float] | None,
) -> FigureMeta:
    """Return what the page needs to draw the images of a plot task.

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of the plot task.
    panels : list of dict
        The panels (`_panel`).
    x_axes, y_axes : list of str
        The axes that hold the range of each x and y column (`_axis_ids`).
    labels : list of dict
        The facet labels the page draws in the strips of a grid that scrolls.
    tops : dict or None
        The largest bars of every panel (`hist_max`) when the panels draw
        histograms alone, else None.

    Returns
    -------
    FigureMeta
        The meta of the figure.
    """
    spec, layout, axes = manifest.spec, manifest.layout, manifest.axes
    filled = bars_filled(spec)
    return FigureMeta(
        panels=panels,
        x_columns=spec.x,
        y_columns=spec.y,
        x_axes=x_axes,
        y_axes=y_axes,
        x_numeric=[_numeric_axis(manifest, c) and c not in spec.log_x for c in spec.x],
        y_numeric=[
            _numeric_axis(manifest, c) and c not in spec.log_y and not filled
            for c in spec.y
        ],
        x_loggable=[_loggable_axis(manifest, c) for c in spec.x],
        y_loggable=[_loggable_axis(manifest, c) and not filled for c in spec.y],
        x_log=[c in spec.log_x for c in spec.x],
        y_log=[c in spec.log_y for c in spec.y],
        y_categorical=[c in manifest.axis_levels for c in spec.y],
        margin_left=layout.margin_left,
        margin_bottom=layout.margin_bottom,
        nonpositive=manifest.nonpositive,
        grid=asdict(manifest.grid),
        x_ranges=[list(r) for r in manifest.x_ranges],
        y_ranges=[list(r) for r in manifest.y_ranges],
        x_auto=[list(r) for r in manifest.x_auto],
        y_auto=[list(r) for r in manifest.y_auto],
        x_shown_auto=[list(r) for r in manifest.x_shown_auto],
        y_shown_auto=[list(r) for r in manifest.y_shown_auto],
        range_exclude=manifest.range_exclude,
        series=[str(v) for v in manifest.levels["color"]],
        color=_color_scale(manifest),
        cuts=drawn_cuts(manifest),
        cut_columns={r: getattr(spec, r) for r in drawn_cuts(manifest)},
        cuts_kept=bool(spec.kept_cuts),
        symbol=_symbol(manifest),
        empty_levels=manifest.empty_levels,
        marker_size=spec.shape_size,
        line_width=spec.line_width,
        line_aggregation=None if spec.line_width is None else spec.line_aggregation,
        line_images=manifest.line_images,
        outlier_images=manifest.outlier_images,
        colors=manifest.colors,
        images=manifest.images,
        ncol=layout.ncol,
        wrap_auto_cols=(
            wrap_columns(
                axes.wrap,
                spec.width,
                spec.height,
                spec.margin_left,
                spec.margin_bottom,
            )
            if axes.wrap
            else None
        ),
        wrap_column=spec.col if spec.wrap else None,
        rows=manifest.rows,
        scroll=layout.scroll,
        facet_labels=labels,
        axis_levels=manifest.axis_levels,
        keep_unfiltered_axis_levels=list(spec.keep_unfiltered_axis_levels),
        one_band=spec.x == [ONE_BAND],
        hist_only=spec.hist_only(),
        hist_max=tops,
        hist_kind=spec.hist.kind if spec.hist is not None else None,
        bar_stat=spec.bar.stat if spec.bar is not None else None,
        bar_position=spec.bar.position if spec.bar is not None else None,
        bar_error=spec.bar.error if spec.bar is not None else None,
        bar_fill=filled,
        statistics=bool(spec.box_pairs() or spec.bar_pairs()),
        temporal=spec.temporal,
        ref_stats_asked={
            r.column: {
                "moments": r.moments,
                "quantiles": list(r.quantiles),
                "sigma": r.sigma,
            }
            for r in spec.ref_stats
        },
    )


def build_figure(manifest: PlotManifest) -> dict:
    """Return the figure of a plot task and what the page needs to draw its images.

    The figure holds the axes of every panel, each kept by an empty scatter
    trace (plotly leaves out the axes of a subplot without traces). A
    categorical axis has a tick at the middle of each level's band. The axes
    of the panels of one x column match, and so do those of one y column.

    Parameters
    ----------
    manifest : PlotManifest
        Manifest of the plot task.

    Returns
    -------
    dict
        ``{"figure": {"data", "layout"}, "meta": FigureMeta}``.
    """
    spec, layout, axes = manifest.spec, manifest.layout, manifest.axes
    x_axes, y_axes = _axis_ids(manifest)
    fig_layout = _base_layout(manifest)
    boxes = _panel_boxes(manifest)
    smooths = _panel_smooths(manifest)
    smooth_fits = _panel_smooth_fits(manifest)
    hists = _panel_hists(manifest.hists)
    bars = _panel_bars(manifest)
    ref_stats = _panel_ref_stats(manifest)
    # Walking every bin of every panel, once for the figure.
    tops = hist_max(manifest) if spec.hist_only() else None
    shares = fill_range(manifest) if bars_filled(spec) else None
    panels = []
    for panel in range(axes.panels):
        xi, yj = axes.axes(panel)
        suffix = _axis_suffix(panel)
        fig_layout[f"xaxis{suffix}"] = _x_axis(manifest, panel, xi, x_axes)
        fig_layout[f"yaxis{suffix}"] = _y_axis(manifest, panel, yj, y_axes, tops, shares)
        panels.append(
            _panel(manifest, panel, boxes, smooths, smooth_fits, hists, bars, ref_stats)
        )
    # A grid that scrolls has its tick labels and facet labels in strips
    # along the edges of the area (``static/js/sticky.js``), so that they
    # stay in sight: plotly draws neither.
    labels = _facet_labels(spec, manifest.levels, layout, axes)
    if spec.wrap:
        # A wrapped grid's labels lie between its panels: plotly draws them,
        # and they scroll with their panels.
        fig_layout["annotations"] += [_for_plotly(a) for a in labels]
        labels = []
    elif not layout.scroll:
        fig_layout["annotations"] += [_for_plotly(a) for a in labels]
    # plotly leaves out the axes of a subplot without traces.
    data = [
        {
            "type": "scatter",
            "mode": "markers",
            "x": [],
            "y": [],
            "xaxis": panel["xaxis"],
            "yaxis": panel["yaxis"],
            "showlegend": False,
            "hoverinfo": "skip",
        }
        for panel in panels
    ]
    meta = _meta(manifest, panels, x_axes, y_axes, labels, tops)
    return {"figure": {"data": data, "layout": fig_layout}, "meta": meta}
