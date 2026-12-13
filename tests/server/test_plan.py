"""Tests of turning a graph into the scatter plot a worker aggregates."""

from __future__ import annotations

import pytest

from ddviz.server.encoding import Encoding
from ddviz.server.plan import (
    FACET_BINS,
    bars_only,
    drawable,
    drawn_columns,
    has_bar_pair,
    has_box_pair,
    has_hist_pair,
    hist_only,
    parse_filters,
    scatter_spec,
    undrawn,
)
from ddviz.server.plotoptions import PlotOptions
from ddviz.shared.scatter import (
    ECDF_BINS,
    HIST_AXIS,
    LINE_WIDTH,
    ONE_BAND,
    POINT_SIZE,
    SHAPE_SIZE,
    BarSpec,
    Binning,
    Filter,
    Histogram,
    Smoothing,
)
from ddviz.shared.shapes import SHAPES


def test_scatter_draws_every_axis_and_symbol_as_shapes() -> None:
    """The n-th axes are drawn, read and hovered; symbol beside color draws shapes."""
    encoding = Encoding(
        x=("a", "a2"), y=("b", "b2", "b3"), color="g", symbol="o", col="h"
    )
    files = {c: [f"{c}.parquet"] for c in encoding.columns()}
    spec = scatter_spec(
        encoding, files, 400, 300, ["#000000"], options=PlotOptions(shape_size=9)
    )
    assert (spec.x, spec.y, spec.color, spec.symbol, spec.row, spec.col) == (
        ["a", "a2"],
        ["b", "b2", "b3"],
        "g",
        "o",
        None,
        "h",
    )
    assert spec.shape_size == 9
    assert spec.hover == ["a", "a2", "b", "b2", "b3", "g", "o", "h"]
    assert spec.hover == drawn_columns(encoding)
    assert sorted(spec.files) == sorted(spec.hover)
    assert spec.view is None
    assert undrawn(encoding, {}, {}, []) == []


def test_symbol_alone_draws_shapes_of_one_color() -> None:
    """Without a color column, symbol draws its shapes in the one color; a numeric one is cut into intervals."""
    encoding = Encoding(x=("a",), y=("b",), symbol="o")
    files = {c: [f"{c}.parquet"] for c in encoding.columns()}
    spec = scatter_spec(
        encoding,
        files,
        400,
        300,
        ["#000000"],
        options=PlotOptions(shape_sizes={"p": 11}, level_shapes={"p": "square"}),
    )
    assert (spec.color, spec.symbol, spec.gradient) == (None, "o", False)
    assert spec.shape_size == SHAPE_SIZE
    assert (spec.shape_sizes, spec.level_shapes) == ({"p": 11}, {"p": "square"})
    assert spec.binned == {}
    numeric = {"a": True, "b": True, "o": True}
    spec = scatter_spec(encoding, files, 400, 300, ["#000000"], numeric=numeric)
    assert (spec.color, spec.symbol, spec.gradient) == (None, "o", False)
    assert spec.binned == {
        "symbol": Binning(FACET_BINS, "rows", values_up_to=FACET_BINS)
    }


def test_show_null_rows_draws_the_missing_rows_of_each_role_by_default() -> None:
    """Color and symbol each draw their null rows unless the page turns it off, symbol alone too."""
    both = Encoding(x=("a",), y=("b",), color="g", symbol="o")
    files = {c: [f"{c}.parquet"] for c in both.columns()}
    spec = scatter_spec(both, files, 400, 300, [])
    assert spec.null_roles == ["color", "symbol"]
    for color in (True, False):
        for symbol in (True, False):
            show = {"color": color, "symbol": symbol}
            spec = scatter_spec(
                both, files, 400, 300, [], options=PlotOptions(show_null_rows=show)
            )
            assert spec.null_roles == [r for r, on in show.items() if on]
    assert scatter_spec(
        both, files, 400, 300, [], options=PlotOptions(show_null_rows={"symbol": False})
    ).null_roles == ["color"]
    alone = Encoding(x=("a",), y=("b",), symbol="o")
    off = {"color": True, "symbol": False}
    assert (
        scatter_spec(
            alone, files, 400, 300, [], options=PlotOptions(show_null_rows=off)
        ).null_roles
        == []
    )
    on = {"color": False, "symbol": True}
    assert scatter_spec(
        alone, files, 400, 300, [], options=PlotOptions(show_null_rows=on)
    ).null_roles == ["symbol"]
    bare = Encoding(x=("a",), y=("b",))
    assert scatter_spec(bare, files, 400, 300, []).null_roles == []


def test_a_numeric_symbol_beside_color_is_cut_into_intervals() -> None:
    """A numeric symbol column takes shapes by intervals of about the same rows, as a facet."""
    encoding = Encoding(x=("a",), y=("b",), color="g", symbol="o")
    files = {c: [f"{c}.parquet"] for c in encoding.columns()}
    numeric = {"a": True, "b": True, "g": False, "o": True}
    spec = scatter_spec(encoding, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.symbol == "o"
    assert spec.binned == {
        "symbol": Binning(FACET_BINS, "rows", values_up_to=FACET_BINS)
    }


def test_lines_need_an_x_and_a_numeric_y() -> None:
    """Lines join the points with any x and a numeric y; otherwise they are undrawn and the points stay."""
    files = {c: [f"{c}.parquet"] for c in ("g", "a", "b")}
    numeric = {"g": False, "a": True, "b": True}
    line = Encoding(x=("a",), y=("b",), elements=("line",))
    assert undrawn(line, numeric, {}, []) == []
    spec = scatter_spec(line, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.line_width == LINE_WIDTH
    assert spec.line_pairs() == {("a", "b")}
    assert not spec.draws_points("a", "b")
    spec = scatter_spec(
        line,
        files,
        400,
        300,
        ["#000000"],
        numeric=numeric,
        options=PlotOptions(line_width=4),
    )
    assert spec.line_width == 4
    both = Encoding(x=("a",), y=("b",), elements=("points", "line"))
    spec = scatter_spec(both, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.draws_points("a", "b")
    assert spec.line_width == LINE_WIDTH
    banded = Encoding(x=("g",), y=("b",), elements=("line",))
    assert undrawn(banded, numeric, {}, []) == []
    spec = scatter_spec(banded, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.line_pairs() == {("g", "b")}
    assert not spec.draws_points("g", "b")
    nth = Encoding(x=("g", "a"), y=("b", "g"), elements=("line",))
    spec = scatter_spec(nth, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.line_pairs() == {("a", "b"), ("g", "b")}
    assert spec.draws_points("a", "g")
    categorical_y = Encoding(x=("a",), y=("g",), elements=("line",))
    assert undrawn(categorical_y, numeric, {}, []) == ["line"]
    assert (
        scatter_spec(
            categorical_y, files, 400, 300, ["#000000"], numeric=numeric
        ).line_width
        is None
    )
    one_band = Encoding(y=("b",), elements=("line",))
    assert undrawn(one_band, numeric, {}, []) == ["line"]


def test_the_line_aggregation_reaches_the_spec() -> None:
    """The aggregation of the lines is raw unless asked, and kept as asked."""
    files = {c: [f"{c}.parquet"] for c in ("a", "b")}
    line = Encoding(x=("a",), y=("b",), elements=("line",))
    assert scatter_spec(line, files, 400, 300, ["#000000"]).line_aggregation == "raw"
    for aggregation in ("raw", "mean", "median"):
        spec = scatter_spec(
            line,
            files,
            400,
            300,
            ["#000000"],
            options=PlotOptions(line_aggregation=aggregation),
        )
        assert spec.line_aggregation == aggregation
    assert not spec.draws_points("a", "b")


def test_the_default_marker_size_is_larger_for_the_symbol_shapes() -> None:
    """Without a size, the symbol's shapes take `SHAPE_SIZE` and the circles `POINT_SIZE`."""
    files = {c: [f"{c}.parquet"] for c in ("a", "b", "g", "o")}
    shapes = Encoding(x=("a",), y=("b",), color="g", symbol="o")
    circles = Encoding(x=("a",), y=("b",), color="g")
    assert scatter_spec(shapes, files, 400, 300, ["#000000"]).shape_size == SHAPE_SIZE
    assert scatter_spec(circles, files, 400, 300, ["#000000"]).shape_size == POINT_SIZE
    assert (
        scatter_spec(
            circles, files, 400, 300, ["#000000"], options=PlotOptions(shape_size=11)
        ).shape_size
        == 11
    )


def test_a_column_on_several_roles_is_read_once() -> None:
    """Coloring by the facet column reads it once."""
    encoding = Encoding(x=("a",), y=("b",), color="g", col="g")
    assert drawn_columns(encoding) == ["a", "b", "g"]


def test_scatter_takes_the_arguments_after_colors_by_keyword_only() -> None:
    """Passing filters by position is refused, so same-typed arguments are not swapped."""
    encoding = Encoding(x=("a",), y=("b",))
    with pytest.raises(TypeError):
        # The call is wrong on purpose.
        scatter_spec(encoding, {"a": ["a.parquet"]}, 400, 300, [], [])  # ty: ignore[too-many-positional-arguments]


NUMERIC = {"a": True, "b": True, "g": False}


def test_filters_are_read_but_not_hovered() -> None:
    """A filter column is read with the plot's columns, and not hovered."""
    encoding = Encoding(x=("a",), y=("b",))
    files = {c: [f"{c}.parquet"] for c in ("a", "b", "g")}
    filters = [Filter("g", levels=["p"])]
    spec = scatter_spec(encoding, files, 400, 300, ["#000000"], filters=filters)
    assert spec.hover == ["a", "b"]
    assert list(spec.files) == ["a", "b", "g"]
    assert spec.filters == filters


def test_parse_filters_takes_a_range_or_levels_by_column_type() -> None:
    """A numeric column takes a range, a categorical one levels or a text to contain."""
    raw = [{"column": "a", "range": [-1, 2.5]}, {"column": "g", "levels": ["p", "q"]}]
    assert parse_filters(raw, NUMERIC) == [
        Filter("a", range=[-1.0, 2.5]),
        Filter("g", levels=["p", "q"]),
    ]
    raw = [{"column": "g", "contains": "p."}]
    assert parse_filters(raw, NUMERIC) == [Filter("g", contains="p.")]


def test_parse_filters_takes_whether_the_missing_rows_pass() -> None:
    """`nulls` keeps the missing rows besides the values, or alone (a categorical column); a numeric column takes `nulls: false` alone."""
    raw = [
        {"column": "a", "range": [0, 1], "nulls": True},
        {"column": "g", "levels": ["p"], "nulls": True},
    ]
    assert parse_filters(raw, NUMERIC) == [
        Filter("a", range=[0.0, 1.0], nulls=True),
        Filter("g", levels=["p"], nulls=True),
    ]
    raw = [{"column": "a", "range": [0, 1], "nulls": False}]
    assert parse_filters(raw, NUMERIC) == [Filter("a", range=[0.0, 1.0])]
    raw = [
        {"column": "a", "nulls": False},
        {"column": "g", "levels": [], "nulls": True},
    ]
    assert parse_filters(raw, NUMERIC) == [
        Filter("a"),
        Filter("g", levels=[], nulls=True),
    ]
    raw = [{"column": "g", "contains": "p", "nulls": True}]
    assert parse_filters(raw, NUMERIC) == [Filter("g", contains="p", nulls=True)]
    raw = [{"column": "g", "nulls": True}]
    assert parse_filters(raw, NUMERIC) == [Filter("g", nulls=True)]


@pytest.mark.parametrize(
    "raw",
    [
        [{"column": "z", "range": [0, 1]}],
        [{"column": "a", "levels": ["p"]}],
        [{"column": "a", "range": [2, 1]}],
        [{"column": "a", "range": [0, float("inf")]}],
        [{"column": "g", "range": [0, 1]}],
        [{"column": "g", "levels": []}],
        [{"column": "g", "levels": ["p"], "other": 1}],
        [{"column": "a", "contains": "1"}],
        [{"column": "g", "contains": ""}],
        [{"column": "g", "contains": " 	　"}],
        [{"column": "g", "contains": 1}],
        [{"column": "g", "contains": "p", "levels": ["p"]}],
        [{"column": "g", "levels": ["p"]}, {"column": "g", "levels": ["q"]}],
        [{"column": "g", "levels": ["p"], "nulls": 1}],
        [{"column": "a", "range": [0, 1], "nulls": "true"}],
        [{"column": "a"}],
        [{"column": "a", "nulls": True}],
        [{"column": "a", "levels": [], "nulls": False}],
        [{"column": "a", "contains": "1", "nulls": False}],
        [{"column": "g", "levels": [], "nulls": False}],
        [{"column": "g"}],
        [{"column": "g", "nulls": False}],
    ],
)
def test_parse_filters_refuses_what_does_not_fit(raw: list) -> None:
    """Unknown columns, mismatched conditions and repeated columns are refused."""
    with pytest.raises(ValueError):
        parse_filters(raw, NUMERIC)


def test_wrap_takes_the_col_role_of_the_scatter() -> None:
    """A wrap column is drawn as col, wrapped; a numeric one is cut like Facet column."""
    encoding = Encoding(x=("a",), y=("b",), wrap="w")
    files = {c: [f"{c}.parquet"] for c in encoding.columns()}
    spec = scatter_spec(
        encoding, files, 400, 300, ["#000000"], options=PlotOptions(wrap_cols=3)
    )
    assert (spec.row, spec.col, spec.wrap, spec.wrap_cols) == (None, "w", True, 3)
    assert spec.hover == ["a", "b", "w"]
    assert spec.binned == {}
    numeric = {"a": True, "b": True, "w": True}
    spec = scatter_spec(encoding, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.binned == {"col": Binning(FACET_BINS, "rows", values_up_to=FACET_BINS)}
    assert spec.wrap_cols is None
    # The number to a row is kept only for a wrapped grid.
    plain = Encoding(x=("a",), y=("b",), col="w")
    spec = scatter_spec(
        plain, files, 400, 300, ["#000000"], options=PlotOptions(wrap_cols=3)
    )
    assert (spec.col, spec.wrap, spec.wrap_cols) == ("w", False, None)


@pytest.mark.parametrize(
    ("encoding", "match"),
    [
        (Encoding(x=("a",), y=("b",), wrap="w", row="r"), "row or col"),
        (Encoding(x=("a",), y=("b",), wrap="w", col="r"), "row or col"),
        (Encoding(x=("a", "c"), y=("b",), wrap="w"), "n-th axes"),
        (Encoding(x=("a",), y=("b", "c"), wrap="w"), "n-th axes"),
    ],
)
def test_wrap_is_refused_beside_facets_and_nth_axes(
    encoding: Encoding, match: str
) -> None:
    """Wrap replaces Facet column and Facet row and takes no n-th axes."""
    files = {c: [f"{c}.parquet"] for c in encoding.columns()}
    with pytest.raises(ValueError, match=match):
        scatter_spec(encoding, files, 400, 300, ["#000000"])


def test_categorical_axis_columns_are_drawn_in_bands() -> None:
    """A text column on x or y is categorical; a column missing from numeric stays numeric."""
    encoding = Encoding(x=("g", "a"), y=("b",), color="h")
    files = {c: [f"{c}.parquet"] for c in encoding.columns()}
    numeric = {"g": False, "a": True, "h": False}
    spec = scatter_spec(encoding, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.categorical == ["g"]
    assert scatter_spec(encoding, files, 400, 300, ["#000000"]).categorical == []


def test_smoothing_lines_need_a_numeric_x_and_a_numeric_y() -> None:
    """Smoothing lines are drawn with a numeric x and a numeric y; otherwise they are undrawn and the points stay."""
    files = {c: [f"{c}.parquet"] for c in ("g", "a", "b")}
    numeric = {"g": False, "a": True, "b": True}
    smooth = Encoding(x=("a",), y=("b",), elements=("smooth",))
    assert undrawn(smooth, numeric, {}, []) == []
    spec = scatter_spec(smooth, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.smooth == Smoothing()
    assert spec.smooth_pairs() == {("a", "b")}
    assert not spec.draws_points("a", "b")
    lowess = Smoothing("lowess", frac=0.3)
    spec = scatter_spec(
        smooth,
        files,
        400,
        300,
        ["#000000"],
        numeric=numeric,
        options=PlotOptions(smoothing=lowess),
    )
    assert spec.smooth == lowess
    banded = Encoding(x=("g",), y=("b",), elements=("smooth",))
    assert undrawn(banded, numeric, {}, []) == ["smooth"]
    spec = scatter_spec(banded, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.smooth is None
    assert spec.draws_points("g", "b")
    both = Encoding(x=("g", "a"), y=("b",), elements=("smooth",))
    spec = scatter_spec(both, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.smooth_pairs() == {("a", "b")}
    assert spec.draws_points("g", "b")


def test_histograms_need_an_x_column() -> None:
    """Histograms are counted with an x column of any kind and the element, behind the points of a y column; Y alone (the one band) or no element count none."""
    files = {c: [f"{c}.parquet"] for c in ("g", "a", "b")}
    numeric = {"g": False, "a": True, "b": True}
    both = Encoding(x=("g", "a"), y=("b",), elements=("hist",))
    assert has_hist_pair(both)
    assert undrawn(both, numeric, {}, []) == []
    spec = scatter_spec(both, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.hist == Histogram("x", 10)
    assert spec.hist_pairs() == {("g", "b"), ("a", "b")}
    # The bars alone: no point is drawn.
    assert not spec.draws_points("g", "b")
    assert not spec.draws_points("a", "b")
    spec = scatter_spec(
        both,
        files,
        400,
        300,
        ["#000000"],
        numeric=numeric,
        options=PlotOptions(histogram=Histogram("y", 25)),
    )
    assert spec.hist == Histogram("y", 25)
    # A categorical y too.
    categorical_y = Encoding(x=("a",), y=("g",), elements=("points", "hist"))
    assert undrawn(categorical_y, numeric, {}, []) == []
    spec = scatter_spec(categorical_y, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.hist_pairs() == {("a", "g")}

    alone = Encoding(y=("a", "b"), elements=("points", "hist"))
    assert not has_hist_pair(alone)
    assert undrawn(alone, numeric, {}, []) == ["hist"]
    band = Encoding(y=("a", "b"), elements=("points", "hist"))
    spec = scatter_spec(band, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.hist is None
    assert spec.hist_pairs() == set()

    plain = Encoding(x=("a",), y=("b",), elements=("points",))
    spec = scatter_spec(plain, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.hist is None
    assert undrawn(plain, numeric, {}, []) == []


def test_box_plots_need_a_categorical_x_and_a_numeric_y() -> None:
    """Box plots are drawn with a categorical x and a numeric y; otherwise they are undrawn and the points stay."""
    files = {c: [f"{c}.parquet"] for c in ("g", "a", "b")}
    numeric = {"g": False, "a": True, "b": True}
    boxed = Encoding(x=("g",), y=("b",), elements=("box",))
    assert has_box_pair(boxed, numeric)
    assert undrawn(boxed, numeric, {}, []) == []
    spec = scatter_spec(boxed, files, 400, 300, ["#000000"], numeric=numeric)
    assert (spec.points, spec.box) == (False, True)
    assert spec.box_pairs() == {("g", "b")}
    assert not spec.draws_points("g", "b")

    numeric_x = Encoding(x=("a",), y=("b",), elements=("box",))
    assert not has_box_pair(numeric_x, numeric)
    assert undrawn(numeric_x, numeric, {}, []) == ["box"]
    spec = scatter_spec(numeric_x, files, 400, 300, ["#000000"], numeric=numeric)
    assert (spec.points, spec.box) == (False, False)
    assert spec.draws_points("a", "b")

    # With n-th axes, only the pairs of a categorical x and a numeric y have boxes.
    mixed = Encoding(x=("g", "a"), y=("b",), elements=("box",))
    spec = scatter_spec(mixed, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.box_pairs() == {("g", "b")}
    assert spec.draws_points("a", "b")


def test_numeric_y_columns_alone_lie_in_one_band() -> None:
    """Without an x column, numeric y columns are drawn over the one band, which can have box plots."""
    files = {c: [f"{c}.parquet"] for c in ("g", "a", "b")}
    numeric = {"g": False, "a": True, "b": True}
    alone = Encoding(y=("a", "b"), color="g", elements=("points", "box"))
    assert drawable(alone, numeric)
    assert has_box_pair(alone, numeric)
    assert undrawn(alone, numeric, {}, []) == []
    spec = scatter_spec(alone, files, 400, 300, ["#000000"], numeric=numeric)
    assert spec.x == [ONE_BAND]
    assert spec.categorical == [ONE_BAND]
    assert spec.files[ONE_BAND] == []
    assert spec.hover == ["a", "b", "g"]
    assert (spec.points, spec.box, spec.smooth) == (True, True, None)
    assert spec.box_pairs() == {(ONE_BAND, "a"), (ONE_BAND, "b")}


@pytest.mark.parametrize(
    ("encoding", "only"),
    [
        (Encoding(x=("a",)), True),
        (Encoding(x=("g",)), True),
        (Encoding(x=("a", "g"), color="g"), True),
        (Encoding(x=("a",), y=("b",)), False),
        (Encoding(y=("a",)), False),
        (Encoding(), False),
    ],
)
def test_x_alone_is_drawn_as_histograms(encoding: Encoding, only: bool) -> None:
    """X alone, numeric or categorical, is drawn, as the histograms of its columns; X and Y, Y alone and nothing are as before."""
    numeric = {"g": False, "a": True, "b": True}
    assert hist_only(encoding) is only
    assert drawable(encoding, numeric) is (only or encoding != Encoding())
    assert has_hist_pair(encoding) is bool(encoding.x)


def test_the_histograms_of_x_alone_count_x_along_the_counts_axis() -> None:
    """X alone draws only the histograms of its columns along `HIST_AXIS`, whatever the elements and the axis set; their bins stay."""
    files = {c: [f"{c}.parquet"] for c in ("g", "a")}
    numeric = {"g": False, "a": True}
    encoding = Encoding(
        x=("a", "g"), color="g", elements=("points", "line", "box", "smooth")
    )
    assert undrawn(Encoding(x=("a",), elements=("hist",)), numeric, {}, []) == []
    spec = scatter_spec(
        encoding,
        files,
        400,
        300,
        ["#000000"],
        numeric=numeric,
        options=PlotOptions(histogram=Histogram("y", 25)),
    )
    assert spec.hist_only()
    assert (spec.x, spec.y) == (["a", "g"], [HIST_AXIS])
    assert spec.files[HIST_AXIS] == []
    assert spec.categorical == ["g"]
    assert spec.hist == Histogram("x", 25)
    assert (spec.points, spec.box, spec.smooth, spec.line_width) == (
        False,
        False,
        None,
        None,
    )
    assert spec.hist_pairs() == {("a", HIST_AXIS), ("g", HIST_AXIS)}
    assert not spec.draws_points("a", HIST_AXIS)
    assert "hist axis" not in " ".join(spec.hover)


@pytest.mark.parametrize(
    ("encoding", "expected"),
    [
        # X alone, numeric (or numeric beside categorical): 1000 bins.
        (Encoding(x=("a",)), Histogram("x", ECDF_BINS, "ecdf")),
        (Encoding(x=("a", "g")), Histogram("x", ECDF_BINS, "ecdf")),
        # A categorical x alone draws the histograms in the bins set.
        (Encoding(x=("g",)), Histogram("x", 25, "hist")),
        # X and Y: the histograms behind the points, in the bins set.
        (Encoding(x=("a",), y=("b",), elements=("hist",)), Histogram("y", 25, "hist")),
    ],
)
def test_the_ecdf_of_x_alone_counts_a_numeric_x_in_1000_bins(
    encoding: Encoding, expected: Histogram
) -> None:
    """An ECDF asked for is counted in `ECDF_BINS` by a figure of X alone with a numeric x column; a categorical x alone and X and Y draw the histograms in the bins set (Issue #476)."""
    files = {c: [f"{c}.parquet"] for c in ("g", "a", "b")}
    numeric = {"g": False, "a": True, "b": True}
    options = PlotOptions(histogram=Histogram("y", 25, "ecdf"))
    spec = scatter_spec(
        encoding, files, 400, 300, ["#000000"], numeric=numeric, options=options
    )
    assert spec.hist == expected


@pytest.mark.parametrize(
    "encoding",
    [Encoding(), Encoding(y=("g",)), Encoding(y=("a", "g"))],
)
def test_a_graph_without_x_needs_numeric_y_columns(encoding: Encoding) -> None:
    """Without an x column, a categorical y column or none has no figure."""
    numeric = {"g": False, "a": True}
    assert not drawable(encoding, numeric)
    with pytest.raises(ValueError, match="x needs a column"):
        scatter_spec(encoding, {"a": ["a"], "g": ["g"]}, 400, 300, [], numeric=numeric)


def test_scatter_keeps_the_kinds_of_the_temporal_columns_it_reads() -> None:
    """The spec holds the temporal kinds of its own columns only; such a column is numeric."""
    encoding = Encoding(x=("t",), y=("b",), row="d")
    files = {c: [f"{c}.parquet"] for c in ["t", "b", "d", "other"]}
    numeric = dict.fromkeys(files, True)
    temporal = {"t": "datetime", "d": "date", "other": "time"}
    spec = scatter_spec(
        encoding, files, 400, 300, [], numeric=numeric, temporal=temporal
    )
    assert spec.temporal == {"t": "datetime", "d": "date"}
    assert spec.categorical == []
    assert "row" in spec.binned


def test_symbol_levels_take_their_own_sizes() -> None:
    """A level named in `shape_sizes` takes its size, the others `shape_size`; without shapes, none."""
    files = {c: [f"{c}.parquet"] for c in ("a", "b", "g", "o")}
    shapes = Encoding(x=("a",), y=("b",), color="g", symbol="o")
    spec = scatter_spec(
        shapes,
        files,
        400,
        300,
        ["#000000"],
        options=PlotOptions(shape_size=9, shape_sizes={"q": 3}),
    )
    assert spec.marker_sizes(["p", "q", "r"]) == [9, 3, 9]
    assert spec.marker_sizes([]) == [9]
    circles = Encoding(x=("a",), y=("b",), color="g")
    spec = scatter_spec(
        circles, files, 400, 300, ["#000000"], options=PlotOptions(shape_sizes={"q": 3})
    )
    assert spec.shape_sizes == {}
    assert spec.marker_sizes(["q"]) == [POINT_SIZE]


def test_symbol_levels_take_their_own_shapes() -> None:
    """A level named in `level_shapes` takes its shape, the others that of their place; without shapes, none."""
    files = {c: [f"{c}.parquet"] for c in ("a", "b", "g", "o")}
    shapes = Encoding(x=("a",), y=("b",), color="g", symbol="o")
    spec = scatter_spec(
        shapes,
        files,
        400,
        300,
        ["#000000"],
        options=PlotOptions(level_shapes={"q": "diamond-filled"}),
    )
    assert spec.marker_shapes(["p", "q", "r"]) == [
        SHAPES[0],
        "diamond-filled",
        SHAPES[2],
    ]
    assert spec.marker_shapes([]) == [None]
    circles = Encoding(x=("a",), y=("b",), color="g")
    spec = scatter_spec(
        circles,
        files,
        400,
        300,
        ["#000000"],
        options=PlotOptions(level_shapes={"q": "x"}),
    )
    assert spec.level_shapes == {}
    assert spec.marker_shapes(["q"]) == [None]


def test_keep_unfiltered_symbol_levels_goes_to_the_spec() -> None:
    """Off unless asked; on, a categorical symbol's levels are not those of the filter."""
    encoding = Encoding(x=("a",), y=("b",), symbol="s")
    files = {c: [f"{c}.parquet"] for c in encoding.columns()}
    spec = scatter_spec(encoding, files, 400, 300, [])
    assert not spec.keep_unfiltered_symbol_levels
    assert "symbol" in spec.levels_of_filter()
    kept = scatter_spec(
        encoding,
        files,
        400,
        300,
        [],
        options=PlotOptions(keep_unfiltered_symbol_levels=True),
    )
    assert kept.keep_unfiltered_symbol_levels
    assert "symbol" not in kept.levels_of_filter()


def test_keep_unfiltered_color_levels_goes_to_the_spec() -> None:
    """Off unless asked; the spec finds the color levels of the filter only for a categorical color column."""
    encoding = Encoding(x=("a",), y=("b",), color="g")
    files = {c: [f"{c}.parquet"] for c in encoding.columns()}
    spec = scatter_spec(encoding, files, 400, 300, [])
    assert not spec.keep_unfiltered_color_levels
    assert spec.filters_color()
    kept = scatter_spec(
        encoding,
        files,
        400,
        300,
        [],
        options=PlotOptions(keep_unfiltered_color_levels=True),
    )
    assert kept.keep_unfiltered_color_levels
    assert not kept.filters_color()
    numeric = {"a": True, "b": True, "g": True}
    gradient = scatter_spec(encoding, files, 400, 300, [], numeric=numeric)
    assert not gradient.filters_color()
    cut = scatter_spec(
        encoding,
        files,
        400,
        300,
        [],
        numeric=numeric,
        options=PlotOptions(color_bins=Binning(5)),
    )
    assert not cut.filters_color()
    bare = scatter_spec(Encoding(x=("a",), y=("b",)), files, 400, 300, [])
    assert not bare.filters_color()


def test_show_null_rows_of_the_facets_is_on_by_default_and_wrap_takes_its_own() -> None:
    """Facet row and Facet column draw their null rows unless turned off; the wrap's col takes the wrap setting, not the col one."""
    grid = Encoding(x=("a",), y=("b",), row="r", col="c")
    files = {c: [f"{c}.parquet"] for c in [*grid.columns(), "w"]}
    assert scatter_spec(grid, files, 400, 300, []).null_roles == ["row", "col"]
    for row in (True, False):
        for col in (True, False):
            show = {"row": row, "col": col, "wrap": not col}
            spec = scatter_spec(
                grid, files, 400, 300, [], options=PlotOptions(show_null_rows=show)
            )
            assert spec.null_roles == [r for r in ("row", "col") if show[r]]
    wrapped = Encoding(x=("a",), y=("b",), wrap="w")
    assert scatter_spec(wrapped, files, 400, 300, []).null_roles == ["col"]
    for wrap in (True, False):
        for col in (True, False):
            show = {"col": col, "wrap": wrap}
            spec = scatter_spec(
                wrapped, files, 400, 300, [], options=PlotOptions(show_null_rows=show)
            )
            assert spec.null_roles == (["col"] if wrap else [])


# The placements of the bar charts, the same in the page's test
# (`tests/js/test_graph.py`): `g` is categorical, `a` and `b` numeric, `d`
# a date, `t` a datetime, `h` a time and `s` a duration; the y columns on a
# log axis; whether a pair can have bar charts.
BAR_NUMERIC = {"g": False, "a": True, "b": True, "d": True, "t": True, "h": True, "s": True}
BAR_TEMPORAL = {"d": "date", "t": "datetime", "h": "time", "s": "duration"}
BAR_PLACEMENTS = [
    (("g",), ("b",), (), True),
    ((), ("a", "b"), (), True),
    (("a",), ("b",), (), False),
    (("a",), ("g",), (), False),
    (("g",), ("g",), (), False),
    (("g",), ("d",), (), False),
    (("g",), ("t",), (), False),
    (("g",), ("h",), (), False),
    (("g",), ("s",), (), True),
    (("g",), ("b",), ("b",), False),
    ((), ("b",), ("b",), False),
    # The n-th axes: one pair is enough.
    (("a", "g"), ("b",), (), True),
    (("g",), ("d", "b"), (), True),
    (("g",), ("a", "b"), ("b",), True),
    (("g", "a"), ("t", "g"), (), False),
]


@pytest.mark.parametrize(("x", "y", "log_y", "drawn"), BAR_PLACEMENTS)
def test_bar_charts_need_a_categorical_x_and_a_numeric_y_on_a_linear_axis(
    x: tuple[str, ...], y: tuple[str, ...], log_y: tuple[str, ...], drawn: bool
) -> None:
    """Bar charts are drawn with a categorical x (or the one band) and a numeric y, a duration too, not a date, a datetime nor a time, on a linear axis; otherwise they are undrawn."""
    encoding = Encoding(x=x, y=y, elements=("points", "bar"))
    assert has_bar_pair(encoding, BAR_NUMERIC, BAR_TEMPORAL, log_y) is drawn
    assert undrawn(encoding, BAR_NUMERIC, BAR_TEMPORAL, log_y) == ([] if drawn else ["bar"])


# The placements of `bars_only` (Issue #653): x, y, the log y columns, the
# elements and whether the graph draws bar charts alone.
BARS_ONLY_PLACEMENTS = [
    (("g",), ("b",), (), ("bar",), True),
    ((), ("a", "b"), (), ("bar",), True),
    (("g",), ("s",), (), ("bar",), True),
    (("g", "w"), ("a", "b"), (), ("bar",), True),
    # Another element.
    (("g",), ("b",), (), ("points", "bar"), False),
    (("g",), ("b",), (), ("box", "bar"), False),
    (("g",), ("b",), (), ("bar", "hist"), False),
    (("g",), ("b",), (), ("points",), False),
    # A pair that draws no bar: a numeric x, a categorical, date or log y.
    (("g", "a"), ("b",), (), ("bar",), False),
    (("a",), ("b",), (), ("bar",), False),
    (("g",), ("b", "g"), (), ("bar",), False),
    (("g",), ("b", "d"), (), ("bar",), False),
    (("g",), ("a", "b"), ("b",), ("bar",), False),
    ((), ("b",), ("b",), ("bar",), False),
    # The figure of X alone draws its histograms.
    (("g",), (), (), ("bar",), False),
]
BARS_ONLY_NUMERIC = {**BAR_NUMERIC, "w": False}


@pytest.mark.parametrize(("x", "y", "log_y", "elements", "only"), BARS_ONLY_PLACEMENTS)
def test_bars_only_needs_the_bar_charts_alone_in_every_pair(
    x: tuple[str, ...], y: tuple[str, ...], log_y: tuple[str, ...], elements: tuple[str, ...], only: bool
) -> None:
    """The graph draws bar charts alone with the element alone and every pair of a categorical x (or the one band) and a y that can have them (Issue #653)."""
    encoding = Encoding(x=x, y=y, elements=elements)
    assert bars_only(encoding, BARS_ONLY_NUMERIC, BAR_TEMPORAL, log_y) is only


def test_bars_stacked_to_100_percent_need_a_figure_of_bar_charts_alone() -> None:
    """Bars stacked to 100 % are refused in a graph that does not draw bar charts alone, the bars of a log y beside too, and taken in one that does; stacked bars are taken in any (Issue #653)."""
    files = {c: [f"{c}.parquet"] for c in ("g", "a", "b")}

    def spec(encoding: Encoding, position: str, scales: object = None) -> object:
        return scatter_spec(
            encoding,
            files,
            400,
            300,
            ["#000000"],
            numeric=BAR_NUMERIC,
            temporal=BAR_TEMPORAL,
            axis_scales=scales,
            options=PlotOptions(bar=BarSpec("sum", position)),
        )

    alone = Encoding(x=("g",), y=("a", "b"), elements=("bar",))
    assert spec(alone, "fill").bar == BarSpec("sum", "fill")
    for encoding, scales in (
        (Encoding(x=("g",), y=("b",), elements=("points", "bar")), None),
        (Encoding(x=("g",), y=("b",), elements=("box",)), None),
        (Encoding(x=("g", "a"), y=("b",), elements=("bar",)), None),
        (alone, {"x": {}, "y": {"a": "log"}}),
    ):
        with pytest.raises(ValueError, match="alone"):
            spec(encoding, "fill", scales)
        assert spec(encoding, "stack", scales).bar in (None, BarSpec("sum", "stack"))


def test_the_spec_draws_the_bars_of_the_pairs_that_can() -> None:
    """The spec takes the bars' statistic of the options with the element and a pair that can have them, and only those pairs have bars; the bars alone draw no point."""
    files = {c: [f"{c}.parquet"] for c in ("g", "a", "b", "t")}
    scales = {"x": {}, "y": {"a": "log"}}
    encoding = Encoding(x=("g",), y=("a", "b", "t"), elements=("bar",))
    spec = scatter_spec(
        encoding,
        files,
        400,
        300,
        ["#000000"],
        numeric=BAR_NUMERIC,
        temporal=BAR_TEMPORAL,
        axis_scales=scales,
        options=PlotOptions(bar=BarSpec("median")),
    )
    assert spec.bar == BarSpec("median")
    assert spec.bar_pairs() == {("g", "b")}
    assert not spec.draws_points("g", "b")
    # The pairs without bars draw their points.
    assert spec.draws_points("g", "a")
    assert spec.draws_points("g", "t")
    one = scatter_spec(Encoding(y=("b",), elements=("points", "bar")), files, 400, 300, ["#000000"], numeric=BAR_NUMERIC)
    assert one.bar == BarSpec()
    assert one.bar_pairs() == {(ONE_BAND, "b")}
    for encoding in (Encoding(x=("g",), y=("b",)), Encoding(x=("a",), y=("b",), elements=("bar",))):
        spec = scatter_spec(encoding, files, 400, 300, ["#000000"], numeric=BAR_NUMERIC)
        assert spec.bar is None
        assert spec.bar_pairs() == set()
