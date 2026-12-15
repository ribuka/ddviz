"""Tests of the plotly figure built from a plot task's manifest."""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

from ddviz.compute.tasks.plot import run_plot
from ddviz.server import figure
from ddviz.server.figure import (
    FigureMeta,
    build_figure,
    count_range,
    fill_range,
    hist_max,
)
from ddviz.shared.manifest import IMAGES, PlotManifest
from ddviz.shared.scatter import (
    HIST_AXIS,
    ONE_BAND,
    Bars,
    BarSpec,
    Histogram,
    Hists,
    RefStat,
    ScatterSpec,
    View,
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _figure(spec: ScatterSpec, out: Path) -> dict:
    """Run the plot task and build its figure."""
    out.mkdir()
    run_plot(spec, out, lambda _: None)
    return build_figure(PlotManifest.read(out))


def test_images_are_slices_of_one_file(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """The meta locates each series' PNG in the images file; plotly gets no image."""
    result = _figure(scatter_spec, tmp_path / "task")
    images = (tmp_path / "task" / IMAGES).read_bytes()
    spans = [s for s in result["meta"]["images"] if s is not None]
    assert len(spans) == len(result["meta"]["series"])
    pngs = [images[start : start + length] for start, length in spans]
    assert all(
        p.startswith(PNG_SIGNATURE) and p.endswith(b"IEND\xaeB`\x82") for p in pngs
    )
    assert sum(len(p) for p in pngs) == len(images)
    assert {t["type"] for t in result["figure"]["data"]} == {"scatter"}


def test_every_panel_has_an_empty_trace_and_no_legend(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """One empty trace per panel keeps its axes; the page shows the legend."""
    result = _figure(scatter_spec, tmp_path / "task")
    data = result["figure"]["data"]
    assert not result["figure"]["layout"]["showlegend"]
    assert result["meta"]["series"] == ["a", "b", "c"]
    assert [p["facet"] for p in result["meta"]["panels"]] == [[None, "p"], [None, "q"]]
    assert [(t["xaxis"], t["yaxis"]) for t in data] == [
        (p["xaxis"], p["yaxis"]) for p in result["meta"]["panels"]
    ]


def test_a_panel_without_rows_keeps_its_axes(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """A view where no row falls has no image, and every panel keeps its axes."""
    overview = PlotManifest.read(_overview_dir(tmp_path, scatter_spec))
    view = replace(
        scatter_spec,
        view=View(
            x_ranges=[[50.0, 60.0]],
            y_ranges=[[50.0, 60.0]],
            levels=overview.all_levels,
        ),
    )
    result = _figure(view, tmp_path / "view")
    data = result["figure"]["data"]
    assert all(s is None for s in result["meta"]["images"])
    assert [(t["xaxis"], t["yaxis"]) for t in data] == [
        (p["xaxis"], p["yaxis"]) for p in result["meta"]["panels"]
    ]
    assert result["meta"]["x_ranges"] == [[50.0, 60.0]]
    assert result["figure"]["layout"]["xaxis"]["range"] == [50.0, 60.0]


def _overview_dir(tmp_path: Path, spec: ScatterSpec) -> Path:
    """Run the overview plot task and return its directory."""
    out = tmp_path / "overview"
    out.mkdir()
    run_plot(spec, out, lambda _: None)
    return out


def test_a_scrolled_grid_leaves_its_labels_to_the_page(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """When the panels are too small for the size, plotly shows no tick or facet labels; the meta has the facet labels.

    plotly makes the tick labels of the outer panels, in no color: without
    them, it leaves the exponent out of the text the page's strips show.
    """
    small = replace(scatter_spec, width=300, height=200)
    result = _figure(small, tmp_path / "task")
    layout = result["figure"]["layout"]
    assert result["meta"]["scroll"]
    assert layout["width"] > 300
    assert [layout[a]["showticklabels"] for a in ("xaxis", "yaxis", "yaxis2")] == [
        True,
        True,
        False,
    ]
    hidden = {"color": "rgba(0,0,0,0)"}
    assert all(layout[a]["tickfont"] == hidden for a in ("xaxis", "yaxis", "xaxis2"))
    assert layout["annotations"] == []
    titles = [a["text"] for a in result["meta"]["facet_labels"]]
    assert titles == ["facet = p", "facet = q"]


def test_a_fitting_grid_labels_the_outer_panels(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """A grid that fits labels the y ticks of the first column only."""
    big = replace(scatter_spec, width=800, height=400)
    result = _figure(big, tmp_path / "task")
    layout = result["figure"]["layout"]
    assert not result["meta"]["scroll"]
    assert layout["yaxis"]["showticklabels"]
    assert not layout["yaxis2"]["showticklabels"]
    assert layout["annotations"] == result["meta"]["facet_labels"]
    assert "tickfont" not in layout["yaxis"]


def test_the_left_margin_is_the_specs_for_the_whole_figure(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """A wider left margin moves every panel right, narrows them, and is the figure's margin."""
    narrow = _figure(replace(scatter_spec, width=800, height=400), tmp_path / "a")
    wide = _figure(
        replace(scatter_spec, width=800, height=400, margin_left=90), tmp_path / "b"
    )
    a, b = narrow["figure"]["layout"], wide["figure"]["layout"]
    assert (a["margin"]["l"], b["margin"]["l"]) == (50, 90)
    assert (narrow["meta"]["margin_left"], wide["meta"]["margin_left"]) == (50, 90)
    assert b["width"] == a["width"] == 800
    for key in ("xaxis", "xaxis2"):
        lo, hi = b[key]["domain"]
        assert (
            round((hi - lo) * (800 - 90 - 30))
            == round((a[key]["domain"][1] - a[key]["domain"][0]) * (800 - 50 - 30)) - 20
        )
    assert b["yaxis"]["ticklabeloverflow"] == "allow"
    assert wide["meta"]["y_categorical"] == [False]


def test_the_bottom_margin_is_the_specs_for_the_whole_figure(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """A higher bottom margin raises the panels' bottom, lowers them, and is the figure's margin."""
    low = _figure(replace(scatter_spec, width=800, height=400), tmp_path / "a")
    high = _figure(
        replace(scatter_spec, width=800, height=400, margin_bottom=110), tmp_path / "b"
    )
    a, b = low["figure"]["layout"], high["figure"]["layout"]
    assert (a["margin"]["b"], b["margin"]["b"]) == (30, 110)
    assert (low["meta"]["margin_bottom"], high["meta"]["margin_bottom"]) == (30, 110)
    assert b["height"] == a["height"] == 400
    assert high["meta"]["grid"]["height"] == low["meta"]["grid"]["height"] - 80


def test_the_panels_of_one_axis_column_share_its_axis(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """With two x columns, each facet cell has a panel per column, matched to the column's first axis."""
    two = replace(scatter_spec, x=["x", "y"], width=900, height=400)
    result = _figure(two, tmp_path / "task")
    layout = result["figure"]["layout"]
    meta = result["meta"]
    assert meta["x_axes"] == ["x", "x2"]
    assert meta["y_axes"] == ["y"]
    assert [(p["x"], p["y"]) for p in meta["panels"]] == [
        (0, 0),
        (1, 0),
        (0, 0),
        (1, 0),
    ]
    assert "matches" not in layout["xaxis"]
    assert "matches" not in layout["xaxis2"]
    assert layout["xaxis3"]["matches"] == "x"
    assert layout["xaxis4"]["matches"] == "x2"
    assert layout["xaxis2"]["range"] == meta["x_ranges"][1]
    # The facet label spans the panels of its cell.
    label = next(a for a in layout["annotations"] if a["text"] == "facet = p")
    assert layout["xaxis"]["domain"][1] < label["x"] < layout["xaxis2"]["domain"][0]


def test_the_counts_axes_of_every_panel_take_the_largest_bar_found_once(
    tmp_path: Path, scatter_spec: ScatterSpec, monkeypatch: pytest.MonkeyPatch
) -> None:
    """X alone: every panel's y axis spans the largest bar of the whole figure, which the figure finds once."""
    only = replace(
        scatter_spec,
        x=["x", "y"],
        y=[HIST_AXIS],
        files={**scatter_spec.files, HIST_AXIS: []},
        points=False,
        hover=["x"],
        hist=Histogram("x", 10),
        width=900,
        height=400,
    )
    out = tmp_path / "task"
    out.mkdir()
    run_plot(only, out, lambda _: None)
    manifest = PlotManifest.read(out)
    calls = []
    found = figure.hist_max

    def counted(manifest: PlotManifest) -> dict[str, float]:
        calls.append(manifest)
        return found(manifest)

    monkeypatch.setattr(figure, "hist_max", counted)
    result = build_figure(manifest)
    layout, meta = result["figure"]["layout"], result["meta"]
    assert len(calls) == 1
    assert len(meta["panels"]) == 4
    assert meta["hist_max"] == found(manifest)
    top = count_range(meta["hist_max"]["count"])
    assert meta["hist_max"]["count"] > 0
    for panel in meta["panels"]:
        axis = layout[f"yaxis{panel['yaxis'][1:]}"]
        assert (axis["range"], axis["fixedrange"]) == (top, True)


def test_the_largest_bars_of_each_height() -> None:
    """The largest bar in counts, in percentages of its panel and level, and in percentages of every level of its panel (Issue #476)."""
    # Cell (0, 0): levels 0 and 1, 10 + 30 rows; cell (0, 1): level 0 alone.
    pair = Hists(
        x="x",
        y=HIST_AXIS,
        axis="x",
        edges=[0.0, 1.0, 2.0],
        levels=None,
        counts=[[0, 0, 0, [6, 4]], [0, 0, 1, [3, 27]], [0, 1, 0, [1, 1]]],
    )
    other = replace(pair, x="y", counts=[[0, 0, 0, [0, 0]]])
    found = hist_max(SimpleNamespace(hists=[pair, other]))
    assert found == pytest.approx({"count": 27, "ratio": 90, "ratio_panel": 67.5})


def test_the_shares_axis_spans_the_largest_shares_stacked_up_and_down() -> None:
    """The shares' axis of bars stacked to 100 % runs from 1.05 times the largest share stacked down, below 0, to 1.05 times the largest stacked up, over every panel and pair; from 0 to 105 without bars (Issue #653)."""
    pair = Bars(
        x="g",
        y="y",
        stat="sum",
        error="none",
        values=[
            # Sums 2, 4, 5, -1, -2: 11/14 up, 3/14 down.
            [0, 0, 0, 0, 1, 2.0, None, None], [0, 0, 0, 1, 1, 4.0, None, None], [0, 0, 0, 2, 1, 5.0, None, None], [0, 0, 0, 3, 1, -1.0, None, None], [0, 0, 0, 4, 1, -2.0, None, None],
            # Half up, half down.
            [0, 1, 1, 0, 1, 3.0, None, None], [0, 1, 1, 1, 1, -3.0, None, None],
            # A sum of 0.
            [0, 0, 2, 0, 1, 0.0, None, None],
        ],
    )
    assert fill_range(SimpleNamespace(bars=[pair])) == pytest.approx([-50 * 1.05, 1100 / 14 * 1.05])
    counts = replace(pair, stat="count", values=[[0, 0, 0, 0, 3, 3.0, None, None], [0, 0, 0, 1, 1, 1.0, None, None]])
    assert fill_range(SimpleNamespace(bars=[counts])) == pytest.approx([0, 105])
    assert fill_range(SimpleNamespace(bars=[])) == pytest.approx([0, 105])


@pytest.mark.parametrize("position", ["dodge", "stack", "fill"])
def test_bars_stacked_to_100_percent_draw_the_shares_axis(
    tmp_path: Path, scatter_spec: ScatterSpec, position: str
) -> None:
    """Bars stacked to 100 % draw the y axis of the shares: their range in every panel, "%" ticks, no zoom, and no dialog nor log in the meta; the others keep the y column's axis (Issue #653)."""
    spec = replace(
        scatter_spec,
        x=["color"],
        color=None,
        categorical=["color"],
        hover=["color", "y"],
        points=False,
        bar=BarSpec("sum", position),
    )
    result = _figure(spec, tmp_path / "task")
    meta, layout = result["meta"], result["figure"]["layout"]
    filled = position == "fill"
    assert (meta["bar_position"], meta["bar_fill"]) == (position, filled)
    assert (meta["y_numeric"], meta["y_loggable"]) == ([not filled], [not filled])
    for panel in meta["panels"]:
        axis = layout[f"yaxis{panel['yaxis'][1:]}"]
        if filled:
            assert axis["range"] == pytest.approx(fill_range(PlotManifest.read(tmp_path / "task")))
            assert (axis["ticksuffix"], axis["fixedrange"]) == ("%", True)
        else:
            assert axis["range"] == meta["y_ranges"][0]
            assert "ticksuffix" not in axis
            assert "fixedrange" not in axis
    plain = _figure(replace(spec, bar=None), tmp_path / "plain")["meta"]
    assert (plain["bar_position"], plain["bar_fill"]) == (None, False)


def test_every_panel_is_framed_on_a_white_figure(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """The figure and each plot area are white; each plot area is framed on all four sides in a light gray, its grid fainter."""
    two = replace(scatter_spec, x=["x", "y"], width=900, height=400)
    layout = _figure(two, tmp_path / "task")["figure"]["layout"]
    assert layout["paper_bgcolor"] == "#fff"
    assert layout["plot_bgcolor"] == "#fff"
    axes = [k for k in layout if k.startswith(("xaxis", "yaxis"))]
    assert len(axes) == 8
    for axis in axes:
        assert layout[axis]["showline"]
        assert layout[axis]["mirror"] is True
        assert layout[axis]["linecolor"] == "#d0d0d0"
        assert layout[axis]["gridcolor"] == "#ececec"


def test_facet_labels_center_on_their_panels(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """Each facet label is centered over its panels, wherever it lies."""
    big = replace(scatter_spec, width=800, height=400, row="color")
    labels = _figure(big, tmp_path / "task")["meta"]["facet_labels"]
    cols = [a for a in labels if a.get("textangle") != 90]
    rows = [a for a in labels if a.get("textangle") == 90]
    assert cols and all(a["xanchor"] == "center" for a in cols)
    assert rows and all(a["yanchor"] == "middle" for a in rows)


def test_a_wrapped_grid_labels_each_panel_with_its_level(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """Three wrapped levels two to a row: three panels, each labeled above by its level alone."""
    wrapped = replace(
        scatter_spec, col="color", wrap=True, wrap_cols=2, width=800, height=600
    )
    result = _figure(wrapped, tmp_path / "task")
    layout, meta = result["figure"]["layout"], result["meta"]
    assert [p["facet"] for p in meta["panels"]] == [
        [None, "a"],
        [None, "b"],
        [None, "c"],
    ]
    assert meta["ncol"] == 2
    assert len(result["figure"]["data"]) == 3
    assert "xaxis4" not in layout
    # The panel above the empty cell shows the x ticks, as the bottom row does.
    assert [layout[a]["showticklabels"] for a in ("xaxis", "xaxis2", "xaxis3")] == [
        False,
        True,
        True,
    ]
    labels = layout["annotations"]
    assert [a["text"] for a in labels] == ["a", "b", "c"]
    assert labels[2]["y"] == layout["yaxis3"]["domain"][1]
    assert layout["yaxis3"]["domain"][1] < layout["yaxis"]["domain"][0]
    assert meta["facet_labels"] == []


@pytest.mark.parametrize(
    ("wrap_cols", "width", "height", "ncol", "auto"),
    [
        (None, 800, 600, 2, 2),
        (1, 800, 600, 1, 2),
        (5, 800, 600, 3, 2),
        (2, 300, 900, 2, 1),
    ],
)
def test_a_wrapped_grid_tells_its_automatic_number_to_a_row(
    tmp_path: Path,
    scatter_spec: ScatterSpec,
    wrap_cols: int | None,
    width: int,
    height: int,
    ncol: int,
    auto: int,
) -> None:
    """The number to a row with none set follows the size, whatever number is set."""
    wrapped = replace(
        scatter_spec,
        col="color",
        wrap=True,
        wrap_cols=wrap_cols,
        width=width,
        height=height,
    )
    meta = _figure(wrapped, tmp_path / "task")["meta"]
    assert (meta["ncol"], meta["wrap_auto_cols"]) == (ncol, auto)
    assert meta["wrap_column"] == "color"


def test_a_grid_not_wrapped_has_no_automatic_number_to_a_row(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """Without wrapping, there is no number to a row to set."""
    gridded = replace(scatter_spec, col="color", width=800, height=600)
    meta = _figure(gridded, tmp_path / "task")["meta"]
    assert meta["wrap_auto_cols"] is None
    assert meta["wrap_column"] is None


def test_a_scrolled_wrapped_grid_keeps_its_labels_in_the_figure(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """The labels between wrapped panels scroll with them: plotly draws them."""
    wrapped = replace(
        scatter_spec, col="color", wrap=True, wrap_cols=1, width=300, height=200
    )
    result = _figure(wrapped, tmp_path / "task")
    assert result["meta"]["scroll"]
    assert [a["text"] for a in result["figure"]["layout"]["annotations"]] == [
        "a",
        "b",
        "c",
    ]
    assert result["meta"]["facet_labels"] == []


def test_a_categorical_axis_leaves_its_ticks_to_the_page(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """A categorical axis has array ticks the page fills from the meta's levels (``static/js/bandticks.js``)."""
    spec = replace(
        scatter_spec, x=["color"], color=None, categorical=["color"], hover=["color"]
    )
    result = _figure(spec, tmp_path / "task")
    layout = result["figure"]["layout"]
    for key in ("xaxis", "xaxis2"):
        axis = layout[key]
        assert axis["range"] == [-0.5, 2.5]
        assert axis["tickmode"] == "array"
        assert (axis["tickvals"], axis["ticktext"]) == ([], [])
    assert "tickvals" not in layout["yaxis"]
    assert result["meta"]["axis_levels"] == {"color": ["a", "b", "c"]}


@pytest.mark.parametrize("points", [True, False])
def test_bar_charts_lie_in_the_meta_of_their_panels(
    tmp_path: Path, scatter_spec: ScatterSpec, scatter_frame: pl.DataFrame, points: bool
) -> None:
    """Each panel holds the bars of its facet cell and the figure their statistic; the bars alone draw no point, and the rows drawn are those the bars count (Issue #652)."""
    spec = replace(
        scatter_spec,
        x=["color"],
        color=None,
        categorical=["color"],
        hover=["color", "y"],
        points=points,
        bar=BarSpec("sum"),
    )
    result = _figure(spec, tmp_path / "task")
    meta = result["meta"]
    assert meta["bar_stat"] == "sum"
    rows = scatter_frame.filter(
        pl.col("color").is_not_null(), pl.col("y").is_finite(), pl.col("facet").is_not_null()
    )
    for panel, facet in zip(meta["panels"], ["p", "q"], strict=True):
        assert panel["points"] is points
        part = rows.filter(pl.col("facet") == facet)
        expected = [
            [level, 0, part.filter(pl.col("color") == c).height, part.filter(pl.col("color") == c)["y"].sum()]
            for level, c in enumerate(["a", "b", "c"])
        ]
        assert [b[:3] for b in panel["bars"]] == [b[:3] for b in expected]
        assert [b[3] for b in panel["bars"]] == pytest.approx([b[3] for b in expected])
    # The rows drawn: the points' bins, or without the points the bars' rows.
    if not points:
        assert meta["rows"] == rows.height
    plain = _figure(replace(spec, bar=None), tmp_path / "plain")["meta"]
    assert plain["bar_stat"] is None
    assert [p["bars"] for p in plain["panels"]] == [[], []]


def test_the_error_bars_lie_in_the_bars_of_their_panels(
    tmp_path: Path, scatter_spec: ScatterSpec, scatter_frame: pl.DataFrame
) -> None:
    """Each bar of the mean holds the ends of its error bar, the mean ± the standard deviation of its rows, and the figure what they span; without error bars, the ends are null (Issue #657)."""
    spec = replace(
        scatter_spec,
        x=["color"],
        color=None,
        categorical=["color"],
        hover=["color", "y"],
        bar=BarSpec("mean", "dodge", "sd"),
    )
    meta = _figure(spec, tmp_path / "task")["meta"]
    assert meta["bar_error"] == "sd"
    rows = scatter_frame.filter(
        pl.col("color").is_not_null(), pl.col("y").is_finite(), pl.col("facet").is_not_null()
    )
    for panel, facet in zip(meta["panels"], ["p", "q"], strict=True):
        part = rows.filter(pl.col("facet") == facet)
        for bar in panel["bars"]:
            ys = part.filter(pl.col("color") == ["a", "b", "c"][bar[0]])["y"]
            sd = ys.std(ddof=1)
            if ys.len() < 2:
                assert bar[4:] == [None, None]
            else:
                assert bar[4:] == pytest.approx([ys.mean() - sd, ys.mean() + sd], rel=1e-9)
    plain = _figure(replace(spec, bar=BarSpec()), tmp_path / "plain")["meta"]
    assert plain["bar_error"] == "none"
    assert all(b[4:] == [None, None] for p in plain["panels"] for b in p["bars"])
    assert _figure(replace(spec, bar=None), tmp_path / "none")["meta"]["bar_error"] is None


def test_the_meta_tells_whether_the_plot_draws_box_plots_or_bar_charts(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """A plot of box plots or bar charts saves their statistics (Issue #750); points alone, or box plots of no categorical x, do not."""
    boxes = replace(
        scatter_spec, x=["color"], color=None, categorical=["color"], hover=["y"], box=True
    )
    bars = replace(boxes, box=False, bar=BarSpec("sum"))
    numeric_x = replace(scatter_spec, box=True)
    found = {
        name: _figure(spec, tmp_path / name)["meta"]["statistics"]
        for name, spec in [
            ("boxes", boxes),
            ("bars", bars),
            ("points", scatter_spec),
            ("numeric_x", numeric_x),
        ]
    }
    assert found == {"boxes": True, "bars": True, "points": False, "numeric_x": False}


def test_box_plots_lie_in_the_meta_of_their_panels(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """Each panel holds the boxes of its facet cell, and whether it draws every row's point."""
    spec = replace(
        scatter_spec,
        x=["color"],
        y=["y", "x"],
        color=None,
        categorical=["color"],
        hover=["color", "y"],
        points=False,
        box=True,
    )
    meta = _figure(spec, tmp_path / "task")["meta"]
    assert meta["axis_levels"] == {"color": ["a", "b", "c"]}
    assert len(meta["panels"]) == 4
    for panel in meta["panels"]:
        assert panel["points"] is False
        assert [b[:2] for b in panel["boxes"]] == [[0, 0], [1, 0], [2, 0]]
        for _, _, n, low, q1, median, q3, high in panel["boxes"]:
            assert n > 0
            assert low <= q1 <= median <= q3 <= high
    # The two facet cells differ in their rows, so in their boxes.
    first, second = meta["panels"][0], meta["panels"][1]
    assert first["facet"] != second["facet"]
    assert first["boxes"] != second["boxes"]


def test_the_statistics_of_the_reference_lines_lie_in_their_panels(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """Each panel holds the statistics of its x and y columns asked for, null for a role not asked for; the meta tells what was asked."""
    spec = replace(
        scatter_spec,
        ref_stats=[RefStat("y", moments=True, quantiles=[5.0, 95.0])],
    )
    meta = _figure(spec, tmp_path / "task")["meta"]
    assert meta["ref_stats_asked"] == {"y": {"moments": True, "quantiles": [5.0, 95.0], "sigma": 0.0}}
    assert len(meta["panels"]) == 2
    for panel in meta["panels"]:
        stats = panel["ref_stats"]
        assert set(stats) == {"x", "y"}
        assert stats["x"] is None
        assert set(stats["y"]) == {"n", "mean", "std", "quantiles"}
        assert stats["y"]["n"] > 1
        assert stats["y"]["std"] > 0
        assert [p for p, _ in stats["y"]["quantiles"]] == [5.0, 95.0]
        low, high = (v for _, v in stats["y"]["quantiles"])
        assert low < stats["y"]["mean"] < high
    # The two facet cells differ in their rows, so in their statistics.
    first, second = (p["ref_stats"]["y"] for p in meta["panels"])
    assert first != second
    plain = _figure(scatter_spec, tmp_path / "plain")["meta"]
    assert plain["ref_stats_asked"] == {}
    assert [p["ref_stats"] for p in plain["panels"]] == [{"x": None, "y": None}] * 2


def _one_band(spec: ScatterSpec, **changes: object) -> ScatterSpec:
    """Return `spec` without an x column: y over the one band, with box plots and no facets."""
    return replace(
        spec,
        files={**spec.files, ONE_BAND: []},
        x=[ONE_BAND],
        col=None,
        categorical=[ONE_BAND],
        hover=["y", "color", "facet"],
        **{"box": True, **changes},
    )


@pytest.mark.parametrize(
    ("changes", "ticks"),
    [
        ({}, ["a", "b", "c"]),
        (
            {"symbol": "facet"},
            ["a / p", "a / q", "b / p", "b / q", "c / p", "c / q"],
        ),
        ({"color": None}, []),
        ({"color": None, "symbol": "facet"}, ["p", "q"]),
        ({"box": False}, []),
        ({"box": False, "bar": BarSpec()}, ["a", "b", "c"]),
    ],
)
def test_the_one_band_ticks_each_series_under_its_box(
    tmp_path: Path, scatter_spec: ScatterSpec, changes: dict, ticks: list[str]
) -> None:
    """The one band names each box by its series, a color and a symbol level by both, a symbol level alone by it; without boxes or series it has no ticks."""
    result = _figure(_one_band(scatter_spec, **changes), tmp_path / "task")
    axis = result["figure"]["layout"]["xaxis"]
    assert axis["range"] == [-0.5, 0.5]
    assert axis["ticktext"] == ticks
    slot = 0.8 / max(len(ticks), 1)
    assert axis["tickvals"] == pytest.approx(
        [-0.4 + slot * (s + 0.5) for s in range(len(ticks))]
    )
    meta = result["meta"]
    assert meta["one_band"] is True
    if changes.get("box", True):
        assert {b[0] for b in meta["panels"][0]["boxes"]} == {0}
    if "bar" in changes:
        assert [b[:2] for b in meta["panels"][0]["bars"]] == [[0, 0], [0, 1], [0, 2]]


def test_the_one_band_without_series_has_no_ticks(
    tmp_path: Path, scatter_spec: ScatterSpec, scatter_frame: pl.DataFrame
) -> None:
    """A color column with no values makes no series: the one band has no ticks, and no error."""
    path = tmp_path / "nulls.parquet"
    scatter_frame.with_columns(pl.lit(None, pl.String).alias("color")).write_parquet(
        path
    )
    spec = _one_band(scatter_spec)
    spec = replace(spec, files={**spec.files, "color": [str(path)]})
    axis = _figure(spec, tmp_path / "task")["figure"]["layout"]["xaxis"]
    assert (axis["tickvals"], axis["ticktext"]) == ([], [])


def test_a_categorical_x_is_not_the_one_band(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """A graph with an x column says so in its meta."""
    assert _figure(scatter_spec, tmp_path / "task")["meta"]["one_band"] is False


def test_a_datetime_or_time_axis_is_a_date_axis(tmp_path: Path) -> None:
    """A datetime or time column has plotly's date axis; a duration a plain one. The meta names the kinds."""
    start = dt.datetime(2026, 10, 31)  # noqa: DTZ001 (naive, as in Parquet)
    path = tmp_path / "temporal.parquet"
    pl.DataFrame(
        {
            "at": [start + dt.timedelta(minutes=i) for i in range(10)],
            "clock": [dt.time(i, 0) for i in range(10)],
            "took": [dt.timedelta(seconds=i) for i in range(10)],
            "y": [float(i) for i in range(10)],
        }
    ).write_parquet(path)
    temporal = {"at": "datetime", "clock": "time", "took": "duration"}
    spec = ScatterSpec(
        files={c: [str(path)] for c in ["at", "clock", "took", "y"]},
        x=["at", "clock", "took"],
        y=["y"],
        color="at",
        row=None,
        col=None,
        width=600,
        height=300,
        hover=["at", "clock", "took", "y"],
        gradient=True,
        temporal=temporal,
    )
    result = _figure(spec, tmp_path / "task")
    layout = result["figure"]["layout"]
    assert layout["xaxis"]["type"] == "date"
    assert "tickformatstops" not in layout["xaxis"]
    assert layout["xaxis2"]["type"] == "date"
    assert layout["xaxis2"]["tickformatstops"][0]["value"] == "%H:%M:%S.%L"
    assert "type" not in layout["xaxis3"]
    lo, hi = layout["xaxis"]["range"]
    first = dt.datetime(2026, 10, 31, tzinfo=dt.UTC).timestamp() * 1000
    assert lo < first < hi
    assert result["meta"]["temporal"] == temporal
    assert result["meta"]["color"]["temporal"] == "datetime"
    # A duration is a plain axis of seconds, but still a temporal column:
    # the page sets ranges and ticks on numeric axes only.
    assert result["meta"]["x_numeric"] == [False, False, False]
    assert result["meta"]["y_numeric"] == [True]


@pytest.mark.parametrize(
    ("changes", "x_numeric", "y_numeric"),
    [
        pytest.param({}, [True], [True], id="numeric"),
        pytest.param(
            {"x": ["color", "x"], "color": None, "categorical": ["color"]},
            [False, True],
            [True],
            id="categorical",
        ),
    ],
)
def test_the_meta_tells_which_axis_columns_are_numeric(
    tmp_path: Path,
    scatter_spec: ScatterSpec,
    changes: dict,
    x_numeric: list[bool],
    y_numeric: list[bool],
) -> None:
    """Each x and y column says whether its axis is numeric, which the page's axis dialog needs."""
    meta = _figure(replace(scatter_spec, **changes), tmp_path / "task")["meta"]
    assert meta["x_numeric"] == x_numeric
    assert meta["y_numeric"] == y_numeric


def test_the_one_band_is_not_a_numeric_axis(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """The one band's x has no numeric values; its numeric y does."""
    meta = _figure(_one_band(scatter_spec), tmp_path / "task")["meta"]
    assert meta["x_numeric"] == [False]
    assert meta["y_numeric"] == [True]


def _worst_spec(tmp_path: Path, **roles: object) -> ScatterSpec:
    """Return a spec over a file whose level names are long, empty or markup."""
    path = tmp_path / "worst.parquet"
    long = "level_" + "x" * 100
    pl.DataFrame(
        {
            "x": [float(i) for i in range(9)],
            "y": [float(i) for i in range(9)],
            "g": [long, "", "<b>bold</b>"] * 3,
        }
    ).write_parquet(path)
    defaults: dict = {"row": None, "col": None, "color": None}
    return ScatterSpec(
        files={c: [str(path)] for c in ["x", "y", "g"]},
        x=["x"],
        y=["y"],
        width=900,
        height=500,
        hover=["x", "y", "g"],
        **{**defaults, **roles},
    )


def test_long_facet_labels_are_cut_to_their_panels(tmp_path: Path) -> None:
    """A facet label wider than its panel ends in "…" and keeps its whole text as its hover text."""
    result = _figure(_worst_spec(tmp_path, col="g", row="g"), tmp_path / "task")
    labels = result["figure"]["layout"]["annotations"]
    cut = [a for a in labels if a["text"].endswith("…")]
    assert {a.get("textangle") for a in cut} == {None, 90}
    assert all(a["hovertext"] == "g = level_" + "x" * 100 for a in cut)
    # The level is kept; the short ones are whole.
    texts = [a["text"] for a in labels]
    assert "g = (empty string)" in texts
    assert "g = &lt;b&gt;bold&lt;/b&gt;" in texts


def test_the_page_gets_facet_labels_as_text(tmp_path: Path) -> None:
    """A scrolled grid's labels, which the page sets as text, are not escaped."""
    spec = replace(_worst_spec(tmp_path, col="g"), width=300, height=200)
    result = _figure(spec, tmp_path / "task")
    assert result["meta"]["scroll"]
    texts = [a["text"] for a in result["meta"]["facet_labels"]]
    assert "g = <b>bold</b>" in texts


def test_categorical_levels_go_as_they_are_and_numbers_write_e(tmp_path: Path) -> None:
    """The page gets a categorical axis's levels unescaped and uncut (it fits and escapes its ticks); numeric ticks write "1e+300"."""
    spec = replace(_worst_spec(tmp_path), x=["g"], categorical=["g"])
    result = _figure(spec, tmp_path / "task")
    levels = result["meta"]["axis_levels"]["g"]
    assert "" in levels
    assert "<b>bold</b>" in levels
    assert any(v.startswith("level_") and not v.endswith("…") for v in levels)
    assert result["figure"]["layout"]["yaxis"]["exponentformat"] == "e"


def test_the_meta_has_the_keys_of_figure_meta(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """The meta has every key `FigureMeta` writes down, and no other."""
    result = _figure(scatter_spec, tmp_path / "task")
    assert set(result["meta"]) == set(FigureMeta.__annotations__)


@pytest.mark.parametrize("wrap", [False, True])
def test_the_missing_panel_is_labeled_null_apart_from_the_null_text(
    tmp_path: Path, wrap: bool
) -> None:
    """The missing panel's label is "(null)"; a real "(null)" text beside it is marked as text."""
    path = tmp_path / "nulls.parquet"
    pl.DataFrame(
        {"x": [1.0, 2.0, 3.0], "y": [1.0, 2.0, 3.0], "g": ["(null)", "a", None]}
    ).write_parquet(path)
    spec = ScatterSpec(
        files={c: [str(path)] for c in ["x", "y", "g"]},
        x=["x"],
        y=["y"],
        color=None,
        row=None,
        col="g",
        wrap=wrap,
        width=800,
        height=400,
        hover=["x", "y"],
        null_roles=["col"],
    )
    result = _figure(spec, tmp_path / "task")
    labels = [
        a["text"]
        for a in [
            *result["meta"]["facet_labels"],
            *result["figure"]["layout"].get("annotations", []),
        ]
    ]
    shown = ["(null)(text)", "a", "(null)"]
    expected = shown if wrap else [f"g = {s}" for s in shown]
    assert labels[: len(shown)] == expected
