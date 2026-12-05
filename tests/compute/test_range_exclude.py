"""Rows flagged out of the automatic ranges (`ScatterSpec.range_exclude`) narrow the ranges, the color scale and the cuts, but not what is drawn (Issue #493)."""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
from pathlib import Path

import polars as pl
import pytest

from ddviz.compute.aggregate import COUNT, Aggregation, aggregate
from ddviz.compute.cuts import find_cuts
from ddviz.compute.foundranges import padded
from ddviz.shared.axisscale import padded_log_range
from ddviz.shared.scatter import (
    RANGE_EXCLUDED,
    RANGE_EXCLUDED_LABEL,
    RANGE_INCLUDED_LABEL,
    Binning,
    Filter,
    ScatterSpec,
    View,
)

# 100 rows of y from 0 to 10, and one of 1000 that the flag leaves out.
LOW = [10.0 * i / 99 for i in range(100)]
OUTLIER = 1000.0
EVERY_X = [Filter("x", range=[0.0, 200.0])]
BINNING = Binning(4, "values")


def _flag(n: int, excluded: set[int]) -> list[str]:
    """Return the flag of `n` rows, the rows of `excluded` left out."""
    return [RANGE_EXCLUDED_LABEL if i in excluded else RANGE_INCLUDED_LABEL for i in range(n)]


def _spec(tmp_path: Path, frame: pl.DataFrame, **fields: object) -> ScatterSpec:
    """Return a spec of x × y over a frame written to a file, leaving out the rows its flag marks."""
    path = tmp_path / "exclude.parquet"
    frame.write_parquet(path)
    return ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        **{
            "x": ["x"],
            "y": ["y"],
            "color": None,
            "row": None,
            "col": None,
            "width": 100,
            "height": 100,
            "hover": ["x"],
            "range_exclude": RANGE_EXCLUDED,
            **fields,
        },
    )


def _outlier_frame(y: list) -> pl.DataFrame:
    """Return the rows of x 0, 1, ... with `y`, the last left out."""
    n = len(y)
    return pl.DataFrame({"x": [float(i) for i in range(n)], "y": y, RANGE_EXCLUDED: _flag(n, {n - 1})})


def _view(agg: Aggregation, **fields: object) -> View:
    """Return the view of a result's levels, cuts and color range over its ranges."""
    return View(
        **{
            "x_ranges": [list(r) for r in agg.x_ranges],
            "y_ranges": [list(r) for r in agg.y_ranges],
            "levels": agg.all_levels,
            "axis_levels": agg.axis_levels,
            "cuts": agg.cuts,
            "color_range": None if agg.color_range is None else list(agg.color_range),
            **fields,
        }
    )


def _same_bins(a: Aggregation, b: Aggregation) -> bool:
    """Whether two results bin the same rows the same way."""
    return a.bins.sort(a.bins.columns).equals(b.bins.sort(b.bins.columns))


@pytest.mark.parametrize("filters", [[], EVERY_X], ids=["no filter", "filter"])
def test_the_rows_left_out_narrow_a_linear_axis_alone(tmp_path: Path, filters: list[Filter]) -> None:
    """The y of 0..10 and an outlier spans 0..10, padded; without the flag, 1000 too. The rows binned are those of the same ranges without the flag."""
    spec = _spec(tmp_path, _outlier_frame([*LOW, OUTLIER]), filters=filters)
    agg = aggregate(spec)
    assert agg.y_auto == [pytest.approx(padded(0.0, 10.0))]
    # The flag leaves the row out of every axis: x too.
    assert agg.x_auto == [pytest.approx(padded(0.0, 99.0))]
    whole = aggregate(replace(spec, range_exclude=None))
    assert whole.y_auto == [pytest.approx(padded(0.0, OUTLIER))]
    # The same ranges without the flag bin the same rows.
    same = aggregate(replace(spec, range_exclude=None, view=_view(agg)))
    assert _same_bins(agg, same)
    assert agg.bins[COUNT].sum() == len(LOW)


@pytest.mark.parametrize("filters", [[], EVERY_X], ids=["no filter", "filter"])
def test_the_rows_left_out_narrow_a_log_axis(tmp_path: Path, filters: list[Filter]) -> None:
    """A log y of 1..10 and 1000 spans the exponents of 1..10 without the outlier."""
    low = [1.0 + 9.0 * i / 99 for i in range(100)]
    spec = _spec(tmp_path, _outlier_frame([*low, OUTLIER]), log_y=["y"], filters=filters)
    agg = aggregate(spec)
    assert agg.y_auto == [pytest.approx(padded_log_range(1.0, 10.0))]
    whole = aggregate(replace(spec, range_exclude=None))
    assert whole.y_auto == [pytest.approx(padded_log_range(1.0, OUTLIER))]
    same = aggregate(replace(spec, range_exclude=None, view=_view(agg)))
    assert _same_bins(agg, same)


@pytest.mark.parametrize("filters", [[], EVERY_X], ids=["no filter", "filter"])
def test_the_rows_left_out_narrow_a_datetime_axis(tmp_path: Path, filters: list[Filter]) -> None:
    """A datetime y of 100 hours and one a year later spans the 100 hours, in milliseconds."""
    start = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    hours = [start + dt.timedelta(hours=h) for h in range(100)]
    spec = _spec(tmp_path, _outlier_frame([*hours, start + dt.timedelta(days=365)]), filters=filters)
    agg = aggregate(spec)
    first = start.timestamp() * 1000
    assert agg.y_auto == [pytest.approx(padded(first, first + 99 * 3_600_000.0))]
    whole = aggregate(replace(spec, range_exclude=None))
    assert whole.y_auto == [pytest.approx(padded(first, first + 365 * 86_400_000.0))]


def _colored(tmp_path: Path, **fields: object) -> ScatterSpec:
    """Return a spec colored and shaped by numeric columns whose outliers are flagged out."""
    n = 101
    frame = pl.DataFrame(
        {
            "x": [float(i) for i in range(n)],
            "y": [1.0] * n,
            "c": [*[float(i) for i in range(n - 1)], 1e6],
            "s": [*[float(i % 10) for i in range(n - 1)], -1e6],
            RANGE_EXCLUDED: _flag(n, {n - 1}),
        }
    )
    return _spec(tmp_path, frame, color="c", symbol="s", **fields)


KEPT_C = pl.LazyFrame({"c": [float(i) for i in range(100)]})
KEPT_S = pl.LazyFrame({"s": [float(i % 10) for i in range(100)]})


@pytest.mark.parametrize("filters", [[], EVERY_X], ids=["no filter", "filter"])
def test_the_rows_left_out_narrow_a_gradient_and_the_cuts(tmp_path: Path, filters: list[Filter]) -> None:
    """A gradient color spans the kept values, and a symbol cut into intervals cuts them; so does a view that finds them again."""
    spec = _colored(tmp_path, gradient=True, binned={"symbol": BINNING}, filters=filters)
    agg = aggregate(spec)
    assert agg.color_range == pytest.approx((0.0, 99.0))
    assert agg.cuts["symbol"] == find_cuts(KEPT_S, "s", BINNING)
    whole = aggregate(replace(spec, range_exclude=None))
    assert whole.color_range == pytest.approx((0.0, 1e6))
    view = aggregate(
        replace(spec, view=_view(whole, find_color_scale=True, find_cuts=["symbol"]))
    )
    assert view.color_range == agg.color_range
    assert view.cuts["symbol"] == agg.cuts["symbol"]


def test_the_rows_left_out_narrow_the_cuts_of_the_color(tmp_path: Path) -> None:
    """A color cut into intervals cuts the kept values."""
    agg = aggregate(_colored(tmp_path, binned={"color": BINNING}))
    assert agg.cuts["color"] == find_cuts(KEPT_C, "c", BINNING)


def test_a_filter_whose_rows_are_all_left_out_takes_the_rows_of_the_filter(tmp_path: Path) -> None:
    """Every row of x 0..50 left out under that filter: the ranges of the filter, not of every row; a view too."""
    n = 101
    frame = pl.DataFrame(
        {
            "x": [float(i) for i in range(n)],
            "y": [float(i) for i in range(n)],
            "c": [float(i) for i in range(n)],
            RANGE_EXCLUDED: _flag(n, set(range(51))),
        }
    )
    spec = _spec(tmp_path, frame, color="c", gradient=True, filters=[Filter("x", range=[0.0, 50.0])])
    agg = aggregate(spec)
    assert agg.y_auto == [pytest.approx(padded(0.0, 50.0))]
    assert agg.color_range == pytest.approx((0.0, 50.0))
    view = aggregate(replace(spec, view=_view(agg, find_color_scale=True)))
    assert view.y_auto == agg.y_auto
    assert view.color_range == agg.color_range


def test_every_row_left_out_takes_every_row(tmp_path: Path) -> None:
    """Every row left out: those of every row. A filter whose rows have no y and are left out falls back to every row too."""
    frame = pl.DataFrame(
        {
            "x": [0.0, 1.0, 2.0, 3.0],
            "y": [None, None, 5.0, 7.0],
            RANGE_EXCLUDED: _flag(4, {0, 1, 2, 3}),
        }
    )
    spec = _spec(tmp_path, frame)
    agg = aggregate(spec)
    assert agg.y_auto == [pytest.approx(padded(5.0, 7.0))]
    assert agg.x_auto == [pytest.approx(padded(0.0, 3.0))]
    filtered = replace(spec, filters=[Filter("x", range=[0.0, 1.0])])
    narrowed = aggregate(filtered)
    assert narrowed.x_auto == [pytest.approx(padded(0.0, 1.0))]
    assert narrowed.y_auto == [pytest.approx(padded(5.0, 7.0))]
    view = aggregate(replace(filtered, view=_view(narrowed, x_ranges=[None], y_ranges=[None])))
    assert view.y_auto == narrowed.y_auto


def test_values_not_positive_of_rows_left_out_are_still_told(tmp_path: Path) -> None:
    """A log y whose only value not positive is left out still tells of it, as without the flag; its range is of the kept values."""
    frame = pl.DataFrame(
        {
            "x": [0.0, 1.0, 2.0, 3.0],
            "y": [-1.0, 1.0, 10.0, 100.0],
            RANGE_EXCLUDED: _flag(4, {0, 3}),
        }
    )
    spec = _spec(tmp_path, frame, log_y=["y"])
    agg = aggregate(spec)
    whole = aggregate(replace(spec, range_exclude=None))
    assert agg.nonpositive == whole.nonpositive == [("y", "y")]
    assert agg.y_auto == [pytest.approx(padded_log_range(1.0, 10.0))]
    assert whole.y_auto == [pytest.approx(padded_log_range(1.0, 100.0))]
