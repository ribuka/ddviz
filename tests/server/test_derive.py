"""Tests of the specs derived from a drawn result."""

from __future__ import annotations

from dataclasses import replace

import pytest

from ddviz.server.derive import (
    box_selection,
    carried,
    drawn_cuts,
    resized_spec,
    selection_spec,
    unchanged,
)
from ddviz.shared.keys import BinGrid
from ddviz.shared.layout import MARGIN_TOP, WRAP_GAP, AxisGrid, facet_grid, grid_layout
from ddviz.shared.manifest import PlotManifest
from ddviz.shared.scatter import (
    RANGE_EXCLUDED,
    Bars,
    BarSpec,
    Binning,
    Boxes,
    Carried,
    Filter,
    Histogram,
    Hists,
    RefStat,
    RefStats,
    ScatterSpec,
    Smoothing,
    Smooths,
)


@pytest.fixture
def manifest(scatter_spec: ScatterSpec) -> PlotManifest:
    """Return the manifest of an overview of `scatter_spec`: two facet columns, p and q."""
    levels = {"row": [None], "col": ["p", "q"], "color": ["a", "b", "c"]}
    return PlotManifest(
        spec=scatter_spec,
        grid=BinGrid(n_panels=2, n_series=3, width=150, height=200),
        layout=grid_layout(400, 300, 1, 2),
        axes=AxisGrid(1, 2),
        x_ranges=[[-4.0, 4.0]],
        y_ranges=[[-3.0, 3.0]],
        x_auto=[[-4.0, 4.0]],
        y_auto=[[-3.0, 3.0]],
        x_shown_auto=[[-4.0, 4.0]],
        y_shown_auto=[[-3.0, 3.0]],
        range_exclude=False,
        levels=levels,
        all_levels=levels,
        cuts={},
        color_range=None,
        colors=["#000000"] * 3,
        columns=[],
        images=[None] * 3,
        rows=2000,
    )


def test_resized_spec_keeps_the_panels_of_the_same_filter(
    manifest: PlotManifest,
) -> None:
    """Another size or range reuses the overview's levels and its facet panels."""
    spec = resized_spec(manifest, 800, 600, [], {}, [[0, 1]], [[0, 2]])
    assert (spec.width, spec.height) == (800, 600)
    assert spec.view.x_ranges == [[0, 1]]
    assert spec.view.y_ranges == [[0, 2]]
    assert spec.view.levels == manifest.all_levels
    assert spec.view.facets == {"row": [None], "col": ["p", "q"]}


def test_resized_spec_with_another_filter_finds_its_panels(
    manifest: PlotManifest,
) -> None:
    """A new filter adds its column's file and leaves the facet panels to the worker."""
    filters = [Filter(column="label", levels=["r1"])]
    spec = resized_spec(
        manifest, 400, 300, filters, {"label": ["label.parquet"]}, [[0, 1]], [[0, 1]]
    )
    assert spec.view.facets is None
    assert spec.filters == filters
    assert spec.files["label"] == ["label.parquet"]


def test_resized_spec_keeps_the_margins_within_the_size(manifest: PlotManifest) -> None:
    """The margins asked for are kept within the size (`left_margin`, `bottom_margin`), and another margin is another layout."""
    spec = resized_spec(
        manifest,
        400,
        300,
        [],
        {},
        manifest.x_ranges,
        manifest.y_ranges,
        margin_left=10,
        margin_bottom=1000,
    )
    assert (spec.margin_left, spec.margin_bottom) == (50, 300 - MARGIN_TOP - 17 - 1)
    assert not unchanged(manifest, spec)


def test_resized_spec_needs_a_range_per_axis_column(manifest: PlotManifest) -> None:
    """A request with the wrong number of ranges is refused."""
    with pytest.raises(ValueError, match="one range"):
        resized_spec(manifest, 400, 300, [], {}, [], [[0, 1]])


def test_unchanged(manifest: PlotManifest) -> None:
    """A result stands for a spec with its layout, ranges and filter."""
    same = resized_spec(
        manifest, 400, 300, [], {}, manifest.x_ranges, manifest.y_ranges
    )
    assert unchanged(manifest, same)
    assert not unchanged(None, same)
    zoomed = resized_spec(manifest, 400, 300, [], {}, [[0, 1]], manifest.y_ranges)
    assert not unchanged(manifest, zoomed)
    larger = resized_spec(
        manifest, 800, 600, [], {}, manifest.x_ranges, manifest.y_ranges
    )
    assert not unchanged(manifest, larger)
    filtered = resized_spec(
        manifest,
        400,
        300,
        [Filter(column="label", levels=["r1"])],
        {"label": ["label.parquet"]},
        manifest.x_ranges,
        manifest.y_ranges,
    )
    assert not unchanged(manifest, filtered)


def test_box_selection(manifest: PlotManifest) -> None:
    """A box on the second panel selects its facet level, with sorted ranges."""
    selection = box_selection(manifest, 1, (2.0, -1.0), (0.0, 1.0))
    assert (selection.x, selection.y) == ("x", "y")
    assert selection.x_range == [-1.0, 2.0]
    assert selection.col == "q"
    assert selection.row is None


@pytest.mark.parametrize(
    ("panel", "x_range", "match"),
    [
        (2, (0.0, 1.0), "no such panel"),
        (-1, (0.0, 1.0), "no such panel"),
        (0, None, "needs"),
    ],
)
def test_box_selection_refuses(
    manifest: PlotManifest, panel: int, x_range: tuple | None, match: str
) -> None:
    """A panel the result lacks, or a box without both ranges, is refused."""
    with pytest.raises(ValueError, match=match):
        box_selection(manifest, panel, x_range, (0.0, 1.0))


def test_selection_spec(manifest: PlotManifest) -> None:
    """A selection's spec is the result's, with its view and panels."""
    selection = box_selection(manifest, 0, (0.0, 1.0), (0.0, 1.0))
    spec = selection_spec(manifest, selection)
    assert spec.selection == selection
    assert spec.view.x_ranges == manifest.x_ranges
    assert spec.view.facets == {"row": [None], "col": ["p", "q"]}


@pytest.fixture
def wrapped(manifest: PlotManifest) -> PlotManifest:
    """Return `manifest` with three wrapped levels, two to a row."""
    levels = {"row": [None], "col": ["p", "q", "r"], "color": ["a", "b", "c"]}
    spec = replace(manifest.spec, wrap=True, wrap_cols=None, width=1000, height=400)
    axes = facet_grid(1, 3, 1, 1, True, None, 1000, 400)
    return replace(
        manifest,
        spec=spec,
        layout=grid_layout(1000, 400, axes.rows, axes.cols, WRAP_GAP),
        axes=axes,
        levels=levels,
        all_levels=levels,
    )


def test_box_selection_on_a_wrapped_grid(wrapped: PlotManifest) -> None:
    """A box on a wrapped panel selects its level; the empty cells are no panels."""
    assert wrapped.axes.ncol == 3
    assert box_selection(wrapped, 2, (0.0, 1.0), (0.0, 1.0)).col == "r"
    with pytest.raises(ValueError, match="no such panel"):
        box_selection(wrapped, 3, (0.0, 1.0), (0.0, 1.0))


def test_a_wrapped_grid_changes_with_the_size(wrapped: PlotManifest) -> None:
    """A tall size puts fewer wrapped panels to a row, so the result no longer stands."""
    ranges = (wrapped.x_ranges, wrapped.y_ranges)
    assert unchanged(wrapped, resized_spec(wrapped, 1000, 400, [], {}, *ranges))
    assert not unchanged(wrapped, resized_spec(wrapped, 400, 1000, [], {}, *ranges))


def test_boxes_are_kept_for_the_same_filter_only(manifest: PlotManifest) -> None:
    """A view and a selection reuse the boxes; another filter finds them again."""
    boxes = Boxes(
        x="color", y="y", stats=[[0, 0, 0, 0, 3, 0.0, 1.0, 2.0, 3.0, 4.0, 0, 0.0, 4.0, 2.0]]
    )
    boxed = replace(
        manifest,
        spec=replace(manifest.spec, x=["color"], categorical=["color"], box=True),
        axis_levels={"color": ["a", "b", "c"]},
        boxes=[boxes],
    )
    assert resized_spec(boxed, 400, 300, [], {}, [[0, 1]], [[0, 1]]).view.boxes == [
        boxes
    ]
    filters = [Filter(column="label", levels=["r1"])]
    other = resized_spec(
        boxed, 400, 300, filters, {"label": ["label.parquet"]}, [[0, 1]], [[0, 1]]
    )
    assert other.view.boxes == []
    box = box_selection(boxed, 0, (0.5, 1.5), (0, 1))
    assert selection_spec(boxed, box).view.boxes == [boxes]


def test_histograms_are_kept_for_the_same_filter_only(manifest: PlotManifest) -> None:
    """A zoom or a new size reuses the overview's histograms; another filter counts them again."""
    hists = Hists(x="x", y="y", axis="x", edges=[0.0, 0.5, 1.0], levels=None, counts=[[0, 0, 0, [3, 4]]])
    counted = replace(manifest, spec=replace(manifest.spec, hist=Histogram("x", 2)), hists=[hists])
    zoomed = resized_spec(counted, 400, 300, [], {}, [[0.2, 0.4]], [[0, 1]])
    assert zoomed.view.hists == [hists]
    assert zoomed.hist == Histogram("x", 2)
    resized = resized_spec(counted, 800, 500, [], {}, [None], [None])
    assert resized.view.hists == [hists]
    filters = [Filter(column="label", levels=["r1"])]
    other = resized_spec(
        counted, 400, 300, filters, {"label": ["label.parquet"]}, [[0, 1]], [[0, 1]]
    )
    assert other.view.hists == []


def test_bar_charts_are_kept_for_the_same_filter_only(manifest: PlotManifest) -> None:
    """A zoom or a new size reuses the overview's bar charts; another filter finds them again (Issue #652)."""
    bars = Bars(x="x", y="y", stat="sum", error="none", values=[[0, 0, 0, 0, 3, 7.5, None, None]])
    summed = replace(manifest, spec=replace(manifest.spec, bar=BarSpec("sum")), bars=[bars])
    zoomed = resized_spec(summed, 400, 300, [], {}, [[0.2, 0.4]], [[0, 1]])
    assert zoomed.view.bars == [bars]
    assert zoomed.bar == BarSpec("sum")
    resized = resized_spec(summed, 800, 500, [], {}, [None], [None])
    assert resized.view.bars == [bars]
    filters = [Filter(column="label", levels=["r1"])]
    other = resized_spec(
        summed, 400, 300, filters, {"label": ["label.parquet"]}, [[0, 1]], [[0, 1]]
    )
    assert other.view.bars == []


def test_another_filter_finds_the_color_levels_unless_known(
    manifest: PlotManifest,
) -> None:
    """Another filter asks the worker for the color levels of its rows, unless a result of that filter gives them; the same filter keeps them."""
    filters = [Filter(column="label", levels=["r1"])]
    files = {"label": ["label.parquet"]}
    same = resized_spec(manifest, 400, 300, [], {}, [[0, 1]], [[0, 1]])
    assert "color" not in same.view.find_levels
    other = resized_spec(manifest, 400, 300, filters, files, [[0, 1]], [[0, 1]])
    assert "color" in other.view.find_levels
    assert not other.keep_unfiltered_color_levels
    known = replace(
        manifest,
        spec=replace(manifest.spec, filters=filters),
        all_levels={**manifest.all_levels, "color": ["b"]},
    )
    taken = resized_spec(
        manifest, 400, 300, filters, files, [[0, 1]], [[0, 1]], known=known
    )
    assert "color" not in taken.view.find_levels
    assert taken.view.levels["color"] == ["b"]
    # A result of another filter gives nothing.
    elsewhere = resized_spec(
        manifest, 400, 300, [], {}, [[0, 1]], [[0, 1]], known=known
    )
    assert elsewhere.view.levels["color"] == ["a", "b", "c"]


def test_kept_color_levels_stay_with_another_filter(manifest: PlotManifest) -> None:
    """Kept over every row, another filter keeps the color levels, and the setting goes with the spec."""
    kept = replace(
        manifest, spec=replace(manifest.spec, keep_unfiltered_color_levels=True)
    )
    filters = [Filter(column="label", levels=["r1"])]
    spec = resized_spec(
        kept, 400, 300, filters, {"label": ["l.parquet"]}, [[0, 1]], [[0, 1]]
    )
    assert spec.keep_unfiltered_color_levels
    assert "color" not in spec.view.find_levels
    assert spec.view.levels["color"] == ["a", "b", "c"]
    selected = selection_spec(kept, box_selection(kept, 0, (0.0, 1.0), (0.0, 1.0)))
    assert selected.keep_unfiltered_color_levels


def test_a_view_of_another_filter_finds_the_kept_levels_without_rows_unless_known(
    manifest: PlotManifest,
) -> None:
    """A view of another filter than the overview's asks the worker for the kept color levels without rows, unless a view of that filter gives them; the overview's filter, the overview and the levels of the filter ask for none."""
    kept = replace(
        manifest, spec=replace(manifest.spec, keep_unfiltered_color_levels=True)
    )
    filters = [Filter(column="label", levels=["r1"])]
    files = {"label": ["l.parquet"]}

    def view(of: PlotManifest, given: list, **options: object) -> object:
        return resized_spec(of, 400, 300, given, files, [[0, 1]], [[0, 1]], **options).view

    other = view(kept, filters, zoomed=True)
    assert other.find_empty_levels
    assert other.empty_levels is None
    # The overview's filter: the legend keeps the overview's marks.
    same = view(kept, [], zoomed=True)
    assert not same.find_empty_levels
    assert same.empty_levels is None
    # The overview of another filter marks what it draws nothing of.
    whole = view(kept, filters)
    assert not whole.find_empty_levels
    assert whole.empty_levels is None
    # A view of that filter gives them to the next views.
    known = replace(
        kept,
        spec=replace(kept.spec, filters=filters),
        empty_levels={"color": [0, 2], "symbol": []},
    )
    taken = view(kept, filters, zoomed=True, known=known)
    assert not taken.find_empty_levels
    assert taken.empty_levels == {"color": [0, 2], "symbol": []}
    # Levels of the rows of the filter have rows: none to find.
    assert not view(manifest, filters, zoomed=True).find_empty_levels


def test_the_automatic_ranges_come_from_a_result_of_the_filter(
    manifest: PlotManifest,
) -> None:
    """A view reuses the automatic ranges of a result of its filter and fills its auto columns from them; another filter leaves them to the worker."""
    filters = [Filter(column="label", levels=["r1"])]
    files = {"label": ["label.parquet"]}
    same = resized_spec(manifest, 400, 300, [], {}, [None], [[0, 1]])
    assert same.view.x_auto == [[-4.0, 4.0]]
    assert same.view.y_auto == [[-3.0, 3.0]]
    assert same.view.x_ranges == [[-4.0, 4.0]]
    assert same.view.y_ranges == [[0, 1]]
    other = resized_spec(manifest, 400, 300, filters, files, [None], [[0, 1]])
    assert other.view.x_auto is None
    assert other.view.x_ranges == [None]
    known = replace(
        manifest,
        spec=replace(manifest.spec, filters=filters),
        x_auto=[[-1.0, 1.0]],
        y_auto=[[0.0, 2.0]],
        x_shown_auto=[[-1.0, 1.0]],
        y_shown_auto=[[0.0, 2.0]],
    )
    taken = resized_spec(
        manifest, 400, 300, filters, files, [None], [None], known=known
    )
    assert taken.view.x_auto == [[-1.0, 1.0]]
    assert (taken.view.x_ranges, taken.view.y_ranges) == ([[-1.0, 1.0]], [[0.0, 2.0]])
    # The overview of the filter at another size is unchanged when it has them.
    assert not unchanged(manifest, other)
    assert unchanged(manifest, same) is (same.view.y_ranges == manifest.y_ranges)


def test_a_view_fills_its_auto_columns_with_the_ranges_shown(
    manifest: PlotManifest,
) -> None:
    """A column without a range takes the automatic range shown of a result of the filter, holding its lines; the view carries the automatic ranges of the data, and another filter leaves the column to the worker."""
    shown = replace(manifest, x_shown_auto=[[-5.0, 4.0]], y_shown_auto=[[-3.0, 6.0]])
    same = resized_spec(shown, 400, 300, [], {}, [None], [[0, 1]])
    assert same.view.x_ranges == [[-5.0, 4.0]]
    # A range given stays as it is.
    assert same.view.y_ranges == [[0, 1]]
    assert (same.view.x_auto, same.view.y_auto) == ([[-4.0, 4.0]], [[-3.0, 3.0]])
    filters = [Filter(column="label", levels=["r1"])]
    other = resized_spec(
        shown, 400, 300, filters, {"label": ["label.parquet"]}, [None], [None]
    )
    assert (other.view.x_ranges, other.view.y_ranges) == ([None], [None])
    known = replace(
        shown,
        spec=replace(manifest.spec, filters=filters),
        x_auto=[[-1.0, 1.0]],
        x_shown_auto=[[-2.0, 1.0]],
    )
    taken = resized_spec(
        shown, 400, 300, filters, {"label": ["label.parquet"]}, [None], [None], known=known
    )
    assert taken.view.x_ranges == [[-2.0, 1.0]]
    assert taken.view.x_auto == [[-1.0, 1.0]]


EXCLUDED = ("range_excluded", ["flag.parquet"])


def test_the_automatic_ranges_come_from_a_result_of_the_same_rows_left_out(
    manifest: PlotManifest,
) -> None:
    """A view or an overview of the same filter reuses the automatic ranges only when it leaves out the same rows (the flag and its parts, Issue #493); the levels of the filter stay."""
    plain = resized_spec(manifest, 400, 300, [], {}, [None], [None], exclude=EXCLUDED)
    assert plain.range_exclude == "range_excluded"
    assert plain.files["range_excluded"] == ["flag.parquet"]
    assert (plain.view.x_auto, plain.view.x_ranges) == (None, [None])
    assert plain.view.find_levels == []
    assert not unchanged(manifest, plain)
    excluded = replace(
        manifest,
        spec=replace(
            manifest.spec,
            files={**manifest.spec.files, "range_excluded": ["flag.parquet"]},
            range_exclude="range_excluded",
        ),
        range_exclude=True,
    )
    same = resized_spec(excluded, 400, 300, [], {}, [None], [None], exclude=EXCLUDED)
    assert same.view.x_auto == [[-4.0, 4.0]]
    assert same.view.x_ranges == [[-4.0, 4.0]]
    assert unchanged(excluded, same)
    # Painted over, the flag has other parts.
    painted = resized_spec(
        excluded, 400, 300, [], {}, [None], [None], exclude=("range_excluded", ["flag2.parquet"])
    )
    assert painted.view.x_auto is None
    assert not unchanged(excluded, painted)
    off = resized_spec(excluded, 400, 300, [], {}, [None], [None])
    assert off.range_exclude is None
    assert off.view.x_auto is None
    assert not unchanged(excluded, off)
    known = replace(excluded, x_auto=[[-1.0, 1.0]], x_shown_auto=[[-1.0, 1.0]])
    taken = resized_spec(manifest, 400, 300, [], {}, [None], [None], known=known, exclude=EXCLUDED)
    assert taken.view.x_auto == [[-1.0, 1.0]]


def test_a_selection_keeps_the_automatic_ranges_of_its_result(
    manifest: PlotManifest,
) -> None:
    """The layer of a selection finds no range again."""
    spec = selection_spec(manifest, box_selection(manifest, 0, (0.0, 1.0), (0.0, 1.0)))
    assert spec.view.x_auto == manifest.x_auto
    assert spec.view.y_auto == manifest.y_auto


LABELS = [Filter(column="label", levels=["r1"])]


@pytest.mark.parametrize(
    ("filters", "exclude", "known", "expected"),
    [
        ([], None, False, [["y", "y"]]),
        ([], EXCLUDED, False, [["y", "y"]]),
        (LABELS, None, False, None),
        (LABELS, None, True, [["x", "x"]]),
    ],
    ids=["same filter", "other rows left out", "other filter", "known of the filter"],
)
def test_a_view_carries_the_log_axes_with_a_value_not_positive_of_its_filter(
    manifest: PlotManifest,
    filters: list[Filter],
    exclude: tuple | None,
    known: bool,
    expected: list | None,
) -> None:
    """A view takes the axes with a value not positive from the overview or `known`, whichever is of its filter, whatever rows they leave out of the automatic ranges; another filter leaves them to the worker (None)."""
    logged = replace(
        manifest,
        spec=replace(manifest.spec, log_x=["x"], log_y=["y"]),
        nonpositive=[["y", "y"]],
    )
    other = replace(
        logged, spec=replace(logged.spec, filters=LABELS), nonpositive=[["x", "x"]]
    )
    spec = resized_spec(
        logged,
        400,
        300,
        filters,
        {"label": ["label.parquet"]} if filters else {},
        [[0, 1]],
        [[0, 1]],
        known=other if known else None,
        exclude=exclude,
    )
    assert spec.view.nonpositive == expected


@pytest.fixture
def gradient(manifest: PlotManifest) -> PlotManifest:
    """Return the overview of `manifest` colored by a gradient of x over 0 to 10, every row."""
    return replace(
        manifest,
        spec=replace(manifest.spec, color="x", gradient=True),
        color_range=[0.0, 10.0],
        all_levels={**manifest.all_levels, "color": [None]},
    )


def test_the_color_scale_comes_from_a_result_of_the_filter(
    gradient: PlotManifest,
) -> None:
    """A view of the overview's filter draws its color range; another filter asks the worker, unless a result of that filter gives one; one kept by the page wins."""
    filters = [Filter(column="label", levels=["r1"])]
    files = {"label": ["label.parquet"]}
    same = resized_spec(gradient, 400, 300, [], {}, [[0, 1]], [[0, 1]])
    assert not same.view.find_color_scale
    assert same.view.color_range == [0.0, 10.0]
    assert same.color_scale is None
    other = resized_spec(gradient, 400, 300, filters, files, [[0, 1]], [[0, 1]])
    assert other.view.find_color_scale
    known = replace(
        gradient, spec=replace(gradient.spec, filters=filters), color_range=[2.0, 3.0]
    )
    taken = resized_spec(
        gradient, 400, 300, filters, files, [[0, 1]], [[0, 1]], known=known
    )
    assert not taken.view.find_color_scale
    assert taken.view.color_range == [2.0, 3.0]
    assert taken.color_scale is None
    # A result of another filter, or one drawn with a scale kept, gives none.
    elsewhere = resized_spec(
        gradient, 400, 300, [], {}, [[0, 1]], [[0, 1]], known=known
    )
    assert elsewhere.view.color_range == [0.0, 10.0]
    held = replace(known, spec=replace(known.spec, color_scale={"range": [2.0, 3.0]}))
    unknown = resized_spec(
        gradient, 400, 300, filters, files, [[0, 1]], [[0, 1]], known=held
    )
    assert unknown.view.find_color_scale
    # The scale kept by the page is drawn as it is, and the spec holds it.
    kept = {"range": [0.0, 10.0]}
    frozen = resized_spec(
        gradient, 400, 300, filters, files, [[0, 1]], [[0, 1]], color_scale=kept
    )
    assert not frozen.view.find_color_scale
    assert frozen.view.color_range == [0.0, 10.0]
    assert frozen.color_scale == kept
    # One that is the filter's own is none kept.
    own = resized_spec(gradient, 400, 300, [], {}, [[0, 1]], [[0, 1]], color_scale=kept)
    assert own.color_scale is None


def test_a_kept_scale_drawn_is_not_that_of_the_filter(gradient: PlotManifest) -> None:
    """The overview drawn with a scale kept stands for a request keeping that scale, not for one of the filter's own; the next view finds the filter's."""
    held = replace(
        gradient,
        spec=replace(gradient.spec, color_scale={"range": [0.0, 10.0]}),
    )
    ranges = (held.x_ranges, held.y_ranges)
    kept = resized_spec(
        held, 400, 300, [], {}, *ranges, color_scale={"range": [0.0, 10.0]}
    )
    assert unchanged(held, kept)
    own = resized_spec(held, 400, 300, [], {}, *ranges)
    assert own.view.find_color_scale
    assert not unchanged(held, own)
    assert not unchanged(
        gradient,
        resized_spec(
            gradient, 400, 300, [], {}, *ranges, color_scale={"range": [1.0, 2.0]}
        ),
    )


def test_intervals_carry_the_cuts_of_the_color(manifest: PlotManifest) -> None:
    """A color cut into intervals carries the cuts of a result of the filter, or those kept, beside those of the other roles."""
    cut = {"breaks": [0.0, 5.0, 10.0], "values": False}
    binned = replace(
        manifest,
        spec=replace(manifest.spec, color="x", binned={"color": Binning(2, "values")}),
        cuts={"color": cut, "col": {"breaks": [0.0, 1.0], "values": False}},
    )
    filters = [Filter(column="label", levels=["r1"])]
    kept = {"breaks": [1.0, 2.0, 3.0], "values": False}
    spec = resized_spec(
        binned,
        400,
        300,
        filters,
        {"label": ["l"]},
        [[0, 1]],
        [[0, 1]],
        color_scale=kept,
    )
    assert spec.view.cuts == {**binned.cuts, "color": kept}
    assert spec.color_scale == kept
    selected = selection_spec(binned, box_selection(binned, 0, (0.0, 1.0), (0.0, 1.0)))
    assert not selected.view.find_color_scale
    assert selected.view.cuts == binned.cuts


def test_a_categorical_color_has_no_scale(manifest: PlotManifest) -> None:
    """A categorical color finds no scale, and keeps none."""
    filters = [Filter(column="label", levels=["r1"])]
    spec = resized_spec(
        manifest,
        400,
        300,
        filters,
        {"label": ["l"]},
        [[0, 1]],
        [[0, 1]],
        color_scale=None,
    )
    assert not spec.view.find_color_scale
    assert spec.color_scale is None


ALL_ROWS = {"breaks": [0.0, 20.0, 40.0, 60.0, 80.0, 99.0], "values": False}
FILTERED = {"breaks": [0.0, 2.0, 4.0, 6.0, 8.0, 9.0], "values": False}
G_0_9 = [Filter(column="g", range=[0.0, 9.0])]


@pytest.fixture
def faceted(manifest: PlotManifest) -> PlotManifest:
    """Return the overview of `manifest` with a numeric col g cut over every row, with a box of its first panel."""
    binned = {"col": Binning(5, "rows", values_up_to=5)}
    return replace(
        manifest,
        spec=replace(manifest.spec, col="g", binned=binned),
        cuts={"col": ALL_ROWS},
        boxes=[Boxes(x="x", y="y", stats=[])],
    )


def _filtered(faceted: PlotManifest, **spec: object) -> PlotManifest:
    """Return a result of g 0..9 of `faceted`, with its own cuts."""
    return replace(
        faceted,
        spec=replace(faceted.spec, filters=G_0_9, **spec),
        cuts={"col": FILTERED},
    )


def test_the_cuts_come_from_a_result_of_the_filter(faceted: PlotManifest) -> None:
    """A view of the overview's filter draws its cuts and panels; another filter asks the worker, unless a result of that filter gives them; a result drawn with cuts kept gives none."""
    files = {"g": ["g.parquet"]}
    same = resized_spec(faceted, 400, 300, [], {}, [[0, 1]], [[0, 1]])
    assert same.view.find_cuts == []
    assert same.view.cuts == {"col": ALL_ROWS}
    assert same.view.facets is not None
    assert same.view.boxes == faceted.boxes
    assert same.kept_cuts == {}
    other = resized_spec(faceted, 400, 300, G_0_9, files, [[0, 1]], [[0, 1]])
    assert other.view.find_cuts == ["col"]
    known = _filtered(faceted)
    taken = resized_spec(
        faceted, 400, 300, G_0_9, files, [[0, 1]], [[0, 1]], known=known
    )
    assert taken.view.find_cuts == []
    assert taken.view.cuts == {"col": FILTERED}
    assert taken.kept_cuts == {}
    # Another filter's result gives none, nor one drawn with the cuts kept.
    elsewhere = resized_spec(faceted, 400, 300, [], {}, [[0, 1]], [[0, 1]], known=known)
    assert elsewhere.view.cuts == {"col": ALL_ROWS}
    held = _filtered(faceted, kept_cuts={"col": FILTERED})
    unknown = resized_spec(
        faceted, 400, 300, G_0_9, files, [[0, 1]], [[0, 1]], known=held
    )
    assert unknown.view.find_cuts == ["col"]


def test_other_panels_leave_the_range_shown_to_the_worker(faceted: PlotManifest) -> None:
    """A column without a range takes the range shown of a result of the filter only for its panels: other cuts of the same filter have other lines, whose range the worker finds (Issue #492)."""
    shown = replace(faceted, x_shown_auto=[[-5.0, 4.0]], y_shown_auto=[[-3.0, 6.0]])
    own = resized_spec(shown, 400, 300, [], {}, [None], [None])
    assert (own.view.x_ranges, own.view.y_ranges) == ([[-5.0, 4.0]], [[-3.0, 6.0]])
    moved = resized_spec(shown, 400, 300, [], {}, [None], [None], cuts={"col": FILTERED})
    assert moved.view.ref_stats == []
    assert (moved.view.x_ranges, moved.view.y_ranges) == ([None], [None])
    # The automatic ranges of the data stay known.
    assert moved.view.x_auto == [[-4.0, 4.0]]
    files = {"g": ["g.parquet"]}
    known = replace(_filtered(shown), x_shown_auto=[[-2.0, 1.0]])
    taken = resized_spec(shown, 400, 300, G_0_9, files, [None], [[0, 1]], known=known)
    assert taken.view.x_ranges == [[-2.0, 1.0]]
    other = resized_spec(
        shown, 400, 300, G_0_9, files, [None], [[0, 1]], known=known, cuts={"col": ALL_ROWS}
    )
    assert other.view.x_ranges == [None]


def test_the_cuts_kept_by_the_page_are_drawn(faceted: PlotManifest) -> None:
    """Cuts kept are drawn as they are and held by the spec; those of the filter's own are none kept; other cuts of the same filter find their panels and boxes again."""
    frozen = resized_spec(
        faceted,
        400,
        300,
        G_0_9,
        {"g": ["g"]},
        [[0, 1]],
        [[0, 1]],
        cuts={"col": ALL_ROWS},
    )
    assert frozen.view.find_cuts == []
    assert frozen.view.cuts == {"col": ALL_ROWS}
    assert frozen.kept_cuts == {"col": ALL_ROWS}
    own = resized_spec(
        faceted, 400, 300, [], {}, [[0, 1]], [[0, 1]], cuts={"col": ALL_ROWS}
    )
    assert own.kept_cuts == {}
    assert own.view.facets is not None
    moved = resized_spec(
        faceted, 400, 300, [], {}, [[0, 1]], [[0, 1]], cuts={"col": FILTERED}
    )
    assert moved.kept_cuts == {"col": FILTERED}
    assert moved.view.facets is None
    assert moved.view.boxes == []


def test_a_result_with_cuts_kept_stands_only_for_them(faceted: PlotManifest) -> None:
    """A result drawn with cuts kept stands for a request keeping them, not for one of the filter's own."""
    held = replace(
        faceted,
        spec=replace(faceted.spec, kept_cuts={"col": FILTERED}),
        cuts={"col": FILTERED},
    )
    ranges = (held.x_ranges, held.y_ranges)
    kept = resized_spec(held, 400, 300, [], {}, *ranges, cuts={"col": FILTERED})
    assert unchanged(held, kept)
    own = resized_spec(held, 400, 300, [], {}, *ranges)
    assert own.view.find_cuts == ["col"]
    assert not unchanged(held, own)
    assert not unchanged(
        faceted,
        resized_spec(faceted, 400, 300, [], {}, *ranges, cuts={"col": FILTERED}),
    )
    assert unchanged(faceted, resized_spec(faceted, 400, 300, [], {}, *ranges))


def test_a_selection_keeps_the_cuts_drawn(faceted: PlotManifest) -> None:
    """A selection selects with the cuts of its result, found again by no one."""
    drawn = _filtered(faceted, kept_cuts={})
    spec = selection_spec(drawn, box_selection(drawn, 0, (0.0, 1.0), (0.0, 1.0)))
    assert spec.view.find_cuts == []
    assert spec.view.cuts == {"col": FILTERED}
    assert drawn_cuts(drawn) == {"col": FILTERED}


@pytest.fixture
def banded(manifest: PlotManifest) -> PlotManifest:
    """Return `manifest` with the color column on a categorical x as well."""
    return replace(
        manifest,
        spec=replace(manifest.spec, x=["color"], categorical=["color"]),
        axis_levels={"color": ["a", "b", "c"]},
    )


def test_another_filter_finds_the_levels_of_its_rows(banded: PlotManifest) -> None:
    """Another filter asks the worker for the levels of the categorical roles and axes of its rows, and leaves a categorical axis its bands; the same filter keeps them."""
    filters = [Filter(column="label", levels=["r1"])]
    files = {"label": ["label.parquet"]}
    same = resized_spec(banded, 400, 300, [], {}, [None], [[0, 1]])
    assert same.view.find_levels == []
    assert same.view.find_axis_levels == []
    assert same.view.axis_levels == {"color": ["a", "b", "c"]}
    other = resized_spec(banded, 400, 300, filters, files, [None], [[0, 1]])
    assert other.view.find_levels == ["color", "col"]
    assert other.view.find_axis_levels == ["color"]
    assert other.view.axis_levels == {}
    # The worker spans the bands of the levels it finds.
    assert other.view.x_ranges == [None]
    known = replace(
        banded,
        spec=replace(banded.spec, filters=filters),
        all_levels={**banded.all_levels, "color": ["b"], "col": ["q"]},
        axis_levels={"color": ["b"]},
    )
    taken = resized_spec(
        banded, 400, 300, filters, files, [None], [[0, 1]], known=known
    )
    assert taken.view.find_levels == []
    assert taken.view.find_axis_levels == []
    assert taken.view.levels["col"] == ["q"]
    assert taken.view.axis_levels == {"color": ["b"]}


@pytest.fixture
def drawn(manifest: PlotManifest) -> PlotManifest:
    """Return `manifest` of a spec with a filter, rows left out of the automatic ranges, a hover column of its own and elements."""
    spec = replace(
        manifest.spec,
        files={
            **manifest.spec.files,
            "label": ["label-1.parquet"],
            RANGE_EXCLUDED: ["flag-1.parquet"],
            "extra": ["extra-1.parquet"],
        },
        filters=[Filter(column="label", levels=["r1"])],
        range_exclude=RANGE_EXCLUDED,
        hover=["x", "extra"],
        smooth=Smoothing("gcv"),
        hist=Histogram(),
        ref_stats=[RefStat("x", moments=True), RefStat("y", quantiles=[50.0])],
    )
    return replace(
        manifest,
        spec=spec,
        boxes=[Boxes("x", "y", [[0, 0, 0, 0, 3, 1, 2, 3, 4, 5]])],
        smooths=[Smooths("x", "y", [[0, 0, 0, [0.0, 1.0], [1.0, 2.0]]])],
        hists=[Hists("x", "y", "x", [0.0, 1.0], None, [[0, 0, 0, [3]]])],
        bars=[Bars("x", "y", "mean", "none", [[0, 0, 0, 0, 3, 2.0, None, None]])],
        ref_stats=[
            RefStats("x", "y", "x", [[0, 0, 3, 1.0, 0.5, []]]),
            RefStats("x", "y", "y", [[0, 0, 3, None, None, [[50.0, 2.0]]]]),
        ],
        nonpositive=[["x", "x"]],
    )


@pytest.mark.parametrize(
    "change",
    [
        {"filters": [Filter(column="label", levels=["r2"])]},
        {"range_exclude": None},
        {"x": ["y"]},
        {"color": "label"},
        {"binned": {"color": Binning(3)}},
        {"log_x": ["x"]},
        {"null_roles": ["color"]},
        {"keep_unfiltered_color_levels": True},
        {"keep_unfiltered_axis_levels": ["x"]},
        {"color_scale": {"range": [0.0, 1.0]}},
        {"kept_cuts": {"col": {"breaks": [0.0], "values": [0, 1]}}},
        {"max_levels": 5},
    ],
)
def test_a_spec_that_reads_otherwise_carries_nothing(
    drawn: PlotManifest, change: dict
) -> None:
    """A field the worker finds the ranges and levels by that differs leaves them to be found again."""
    assert carried(replace(drawn.spec, **change), [drawn, None]) is None


@pytest.mark.parametrize("column", [RANGE_EXCLUDED, "label"])
def test_other_parts_of_a_column_read_carry_nothing(
    drawn: PlotManifest, column: str
) -> None:
    """The flag of the rows left out of the automatic ranges, or a filter column, painted over since (other parts) leaves them to be found again."""
    spec = replace(drawn.spec, files={**drawn.spec.files, column: ["other.parquet"]})
    assert carried(spec, [drawn, None]) is None


def test_a_spec_that_looks_otherwise_carries_what_was_found(drawn: PlotManifest) -> None:
    """Another point size and other parts of a hover column alone carry the result's ranges, levels, cuts, scale and log axes not positive."""
    spec = replace(
        drawn.spec,
        shape_size=9,
        files={**drawn.spec.files, "extra": ["extra-2.parquet"]},
    )
    found = carried(spec, [drawn, None])
    assert found == Carried(
        x_auto=drawn.x_auto,
        y_auto=drawn.y_auto,
        all_levels=drawn.all_levels,
        levels=drawn.levels,
        cuts=drawn.cuts,
        color_range=drawn.color_range,
        axis_levels=drawn.axis_levels,
        nonpositive=[["x", "x"]],
        boxes=drawn.boxes,
        smooths=drawn.smooths,
        hists=drawn.hists,
        bars=drawn.bars,
        ref_stats=drawn.ref_stats,
    )


def test_only_the_elements_of_the_same_settings_are_carried(drawn: PlotManifest) -> None:
    """Smoothing lines and histograms of other settings, and the reference lines of a column asking for other statistics, are left to be found again; the box plots and bar charts are carried (the worker checks the bars' statistic)."""
    spec = replace(
        drawn.spec,
        smooth=Smoothing("ols"),
        hist=Histogram(bins=20),
        bar=BarSpec("median"),
        ref_stats=[RefStat("x", moments=True, sigma=2.0), RefStat("y", quantiles=[10.0])],
    )
    found = carried(spec, [drawn, None])
    assert found is not None
    assert (found.smooths, found.hists) == ([], [])
    assert (found.boxes, found.bars) == (drawn.boxes, drawn.bars)
    # The n of the standard deviations does not change the statistics.
    assert found.ref_stats == [drawn.ref_stats[0]]


def test_the_view_is_carried_when_the_overview_reads_otherwise(
    drawn: PlotManifest,
) -> None:
    """With the overview of another filter, a view of the spec's filter gives what it found; with neither open, nothing is carried."""
    view = replace(drawn, x_auto=[[0.0, 1.0]], levels={**drawn.levels, "col": ["q"]})
    other = replace(drawn, spec=replace(drawn.spec, filters=[]))
    found = carried(drawn.spec, [other, view])
    assert found is not None
    assert found.x_auto == [[0.0, 1.0]]
    assert found.levels["col"] == ["q"]
    assert carried(drawn.spec, [None, None]) is None


def test_derived_specs_carry_nothing_of_a_carried_result(drawn: PlotManifest) -> None:
    """The overview's spec of another size or range, and a selection's, leave out what the result's spec carried: it may be stale for them."""
    stale = carried(drawn.spec, [drawn, None])
    result = replace(drawn, spec=replace(drawn.spec, carried=stale))
    resized = resized_spec(
        result, 800, 600, [], {}, result.x_ranges, result.y_ranges
    )
    assert resized.carried is None
    selection = box_selection(result, 0, (0.0, 1.0), (0.0, 1.0))
    assert selection_spec(result, selection).carried is None
