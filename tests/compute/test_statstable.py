"""The table of the statistics of a plot's box plots and bar charts, the file the save of a plot that draws either writes (Issue #750)."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl
import pytest

from ddviz.compute import boxes
from ddviz.compute.aggregate import aggregate, statistics
from ddviz.compute.statstable import run_statistics, statistics_table
from ddviz.shared.manifest import read_manifest
from ddviz.shared.scatter import ONE_BAND, BarSpec, Binning, ScatterSpec
from ddviz.shared.tasks import StatisticsTask

N = 4000
TOKYO = ZoneInfo("Asia/Tokyo")
BOX_COLUMNS = [
    "n",
    "outliers",
    "min",
    "whisker_low",
    "q1",
    "median",
    "q3",
    "whisker_high",
    "max",
    "mean",
]


def numpy_box(values: np.ndarray) -> dict[str, float]:
    """Return the statistics of a box of `values` worked out in numpy: the quartiles of `percentile`'s default interpolation, the outliers beyond the fences of 1.5 interquartile ranges."""
    q1, median, q3 = np.percentile(values, [25, 50, 75])
    fence = 1.5 * (q3 - q1)
    kept = (values >= q1 - fence) & (values <= q3 + fence)
    return {
        "n": len(values),
        "outliers": int((~kept).sum()),
        "min": values.min(),
        "whisker_low": values[kept].min(),
        "q1": q1,
        "median": median,
        "q3": q3,
        "whisker_high": values[kept].max(),
        "max": values.max(),
        "mean": values.mean(),
    }


@pytest.fixture
def frame() -> pl.DataFrame:
    """Return random rows of 2 Facet row, 3 Facet column, 5 x, 2 color and 2 symbol levels, with a missing Facet row, x and color, and a NaN and a null y."""
    rng = np.random.default_rng(750)
    y = rng.normal(20, 6, N)
    y[rng.random(N) < 0.01] = 500.0
    y[rng.random(N) < 0.03] = np.nan
    frame = pl.DataFrame(
        {
            "fr": rng.choice(["r1", "r2"], N).astype(object),
            "g": rng.choice(["a", "b", "c"], N),
            "k": rng.choice(["p", "q", "r", "s", "t"], N).astype(object),
            "y": y,
            "color": rng.choice(["red", "blue"], N).astype(object),
            "shape": rng.choice(["o", "v"], N),
        }
    )
    missing = rng.random(N)
    return frame.with_columns(
        pl.when(missing < 0.02).then(None).otherwise(pl.col("k")).alias("k"),
        pl.when((missing >= 0.02) & (missing < 0.04)).then(None).otherwise(pl.col("color")).alias("color"),
        pl.when((missing >= 0.04) & (missing < 0.06)).then(None).otherwise(pl.col("y")).alias("y"),
        pl.when((missing >= 0.06) & (missing < 0.08)).then(None).otherwise(pl.col("fr")).alias("fr"),
    )


def _spec(tmp_path: Path, frame: pl.DataFrame, **fields: object) -> ScatterSpec:
    """Return a spec of the columns of `frame`, written in row groups of 700 rows, with `fields`."""
    path = tmp_path / "rows.parquet"
    frame.write_parquet(path, row_group_size=700)
    defaults: dict = {
        "files": {c: [str(path)] for c in frame.columns},
        "color": None,
        "row": None,
        "col": None,
        "width": 600,
        "height": 300,
        "hover": [],
        "points": False,
    }
    return ScatterSpec(**{**defaults, **fields})


@pytest.fixture
def spec(tmp_path: Path, frame: pl.DataFrame) -> ScatterSpec:
    """Return box plots of y by k, Facet row fr and Facet column g, Color color and Symbol shape, drawing the missing Facet row and color."""
    return _spec(
        tmp_path,
        frame,
        x=["k"],
        y=["y"],
        row="fr",
        col="g",
        color="color",
        symbol="shape",
        categorical=["k"],
        null_roles=["row", "color"],
        hover=["k", "y"],
        box=True,
    )


KEYS = ["fr", "g", "k", "color", "shape"]


def _table(spec: ScatterSpec) -> pl.DataFrame:
    """Return the table of the statistics of `spec`."""
    return statistics_table(spec, statistics(spec))


@pytest.mark.parametrize("cell_rows", [boxes.CELL_ROWS, 5])
def test_the_boxes_of_every_level_and_series_match_numpy(
    monkeypatch: pytest.MonkeyPatch, spec: ScatterSpec, frame: pl.DataFrame, cell_rows: int
) -> None:
    """Each group of a Facet row, Facet column, x, color and symbol level has a row: its levels, null for a missing one, and numpy's statistics; also when the cells of the values are cut again."""
    monkeypatch.setattr(boxes, "CELL_ROWS", cell_rows)
    table = _table(spec)
    assert table.columns == [*KEYS, "y_column", *BOX_COLUMNS]
    assert table.schema["n"] == table.schema["outliers"] == pl.Int64
    assert all(table.schema[c] == pl.Float64 for c in BOX_COLUMNS if c not in ("n", "outliers"))
    assert all(table.schema[c] == pl.String for c in [*KEYS, "y_column"])
    rows = frame.filter(
        pl.col("g").is_not_null(), pl.col("k").is_not_null(), pl.col("y").is_finite()
    )
    groups = rows.group_by(KEYS).agg(pl.col("y")).sort(KEYS, nulls_last=True)
    # The order of the figure: the levels in natural order, the missing one
    # last, then the series in the order of the legend.
    assert table.select(KEYS).rows() == groups.select(KEYS).rows()
    assert set(table["y_column"]) == {"y"}
    assert table["outliers"].sum() > 0
    for found, values in zip(table.iter_rows(named=True), groups["y"], strict=True):
        wanted = numpy_box(values.to_numpy())
        assert {c: found[c] for c in BOX_COLUMNS} == pytest.approx(wanted, rel=1e-12)


def test_the_boxes_of_the_figure_are_those_of_the_table(spec: ScatterSpec) -> None:
    """The statistics are those the plot aggregates, which it draws up to the whiskers."""
    table = _table(spec)
    (pair,) = aggregate(spec).boxes
    drawn = ["n", "whisker_low", "q1", "median", "q3", "whisker_high"]
    assert [tuple(b[4:10]) for b in pair.stats] == table.select(drawn).rows()


@pytest.mark.parametrize("stat", ["mean", "median"])
def test_a_bar_over_a_box_shares_its_rows_and_statistic(spec: ScatterSpec, stat: str) -> None:
    """The bars of the mean or the median over the boxes add no column: their n and value are those of the box, on the same row."""
    spec = replace(spec, bar=BarSpec(stat))
    table = _table(spec)
    assert table.columns == [*KEYS, "y_column", *BOX_COLUMNS]
    agg = aggregate(spec)
    (bars,) = agg.bars
    (pair,) = agg.boxes
    assert [b[:5] for b in bars.values] == [b[:5] for b in pair.stats]
    # The median is the box's; the mean is a sum of the streaming engine,
    # which adds in any order.
    assert [b[5] for b in bars.values] == pytest.approx(table[stat].to_list(), rel=1e-12)
    if stat == "median":
        assert [b[5] for b in bars.values] == table[stat].to_list()


@pytest.fixture
def small(tmp_path: Path) -> pl.DataFrame:
    """Return 4 rows of 2 x levels: y 1, 2 and 6 of a, 5 of b."""
    return pl.DataFrame({"k": ["a", "a", "a", "b"], "y": [1.0, 2.0, 6.0, 5.0]})


def test_the_bars_of_the_mean_hold_the_ends_of_their_error_bars(
    tmp_path: Path, small: pl.DataFrame
) -> None:
    """The bars alone have n, their statistic and the ends of their error bars, null for a bar of one row."""
    spec = _spec(tmp_path, small, x=["k"], y=["y"], categorical=["k"], bar=BarSpec("mean", error="se"))
    table = _table(spec)
    assert table.columns == ["k", "y_column", "n", "mean", "se_low", "se_high"]
    # The standard deviation of 1, 2 and 6 is the square root of 7.
    se = math.sqrt(7 / 3)
    assert table.rows() == pytest.approx(
        [("a", "y", 3, 3.0, 3.0 - se, 3.0 + se), ("b", "y", 1, 5.0, None, None)]
    )


@pytest.mark.parametrize(("stat", "values"), [("sum", [9.0, 5.0]), ("count", [3, 1])])
def test_the_bars_of_a_proportion_hold_their_sums_and_counts(
    tmp_path: Path, small: pl.DataFrame, stat: str, values: list
) -> None:
    """Bars stacked to 100 % hold the sum or the count of each bar, not its share; a count is an integer."""
    bar = BarSpec(stat, position="fill")
    spec = _spec(tmp_path, small, x=["k"], y=["y"], categorical=["k"], bar=bar)
    table = _table(spec)
    assert table.columns == ["k", "y_column", "n", stat]
    assert table[stat].to_list() == values
    assert table.schema[stat] == (pl.Int64 if stat == "count" else pl.Float64)


def test_pairs_of_several_x_and_y_columns_take_the_union_of_their_columns(
    tmp_path: Path, frame: pl.DataFrame
) -> None:
    """Each pair of a categorical x with box plots or bar charts has its rows, by y then x; a numeric x has none; a key column of another x and the bars' column of a log y are null."""
    frame = frame.with_columns(
        pl.col("shape").alias("k2"),
        pl.col("y").alias("num"),
        pl.col("y").abs().alias("ypos"),
    )
    spec = _spec(
        tmp_path,
        frame,
        x=["k", "num", "k2"],
        y=["y", "ypos"],
        categorical=["k", "k2"],
        log_y=["ypos"],
        box=True,
        bar=BarSpec("sum"),
    )
    table = _table(spec)
    assert table.columns == ["k", "k2", "y_column", *BOX_COLUMNS, "sum"]
    pairs = table.select(
        pl.col("y_column"), pl.col("k").is_not_null().alias("k"), pl.col("k2").is_not_null().alias("k2")
    ).unique(maintain_order=True)
    assert pairs.rows() == [("y", True, False), ("y", False, True), ("ypos", True, False), ("ypos", False, True)]
    # The bars of a log axis are not drawn.
    assert table.filter(pl.col("y_column") == "ypos")["sum"].null_count() == 10 - 3
    on_y = table.filter(pl.col("y_column") == "y", pl.col("k").is_not_null())
    rows = frame.filter(pl.col("k").is_not_null(), pl.col("y").is_finite())
    sums = rows.group_by("k").agg(pl.col("y").sum(), pl.len()).sort("k")
    assert on_y["k"].to_list() == sums["k"].to_list()
    assert on_y["sum"].to_list() == pytest.approx(sums["y"].to_list(), rel=1e-12)
    # The boxes of a log axis are of the positive values.
    on_log = table.filter(pl.col("y_column") == "ypos", pl.col("k2").is_not_null())
    positive = frame.filter(pl.col("ypos") > 0, pl.col("ypos").is_finite())
    counts = positive.group_by("k2").len().sort("k2")
    assert on_log["n"].to_list() == counts["len"].to_list()


def test_one_band_and_a_gradient_have_no_key_columns(tmp_path: Path, frame: pl.DataFrame) -> None:
    """With X empty and a gradient's color, a row is the box of every row: no key column but the y column."""
    frame = frame.with_columns(pl.col("y").alias("heat"))
    spec = _spec(
        tmp_path,
        frame,
        x=[ONE_BAND],
        y=["y"],
        color="heat",
        gradient=True,
        categorical=[ONE_BAND],
        box=True,
    )
    spec = replace(spec, files={**spec.files, ONE_BAND: []})
    table = _table(spec)
    assert table.columns == ["y_column", *BOX_COLUMNS]
    values = frame.filter(pl.col("y").is_finite())["y"].to_numpy()
    assert table.select(BOX_COLUMNS).row(0, named=True) == pytest.approx(numpy_box(values), rel=1e-12)


def test_durations_give_durations_but_the_counts(tmp_path: Path) -> None:
    """The statistics of a y of durations are durations of its unit, but n, the outliers and the count."""
    frame = pl.DataFrame(
        {
            "k": ["a", "a", "a", "b"],
            "d": pl.Series([1000, 2000, 6000, 5000]).cast(pl.Duration("ms")),
        }
    )
    spec = _spec(tmp_path, frame, x=["k"], y=["d"], categorical=["k"], box=True, bar=BarSpec("sum"))
    table = _table(spec)
    assert table.columns == ["k", "y_column", *BOX_COLUMNS, "sum"]
    assert table.schema["n"] == table.schema["outliers"] == pl.Int64
    for column in ["min", "whisker_low", "q1", "median", "q3", "whisker_high", "max", "mean", "sum"]:
        assert table.schema[column] == pl.Duration("ms")
    first = table.row(0, named=True)
    assert (first["n"], first["median"], first["mean"], first["sum"]) == (
        3,
        timedelta(seconds=2),
        timedelta(seconds=3),
        timedelta(seconds=9),
    )


def test_a_csv_of_durations_holds_their_iso_texts(tmp_path: Path) -> None:
    """A CSV holds a duration as its ISO 8601 text, a Parquet file as a duration; the counts stay numbers."""
    frame = pl.DataFrame(
        {"k": ["a", "a", "a", "b"], "d": pl.Series([1000, 2000, 6500, 5000]).cast(pl.Duration("ms"))}
    )
    spec = _spec(tmp_path, frame, x=["k"], y=["d"], categorical=["k"], bar=BarSpec("mean", error="sd"))
    for file_format in ("csv", "parquet"):
        out = tmp_path / file_format
        out.mkdir()
        run_statistics(StatisticsTask(file_format, "t", spec), out, lambda _: None)
        path = out / read_manifest(out)["file"]
        if file_format == "parquet":
            assert pl.read_parquet(path).schema["mean"] == pl.Duration("ms")
            continue
        assert path.read_text(encoding="utf-8-sig").splitlines() == [
            "k,y_column,n,mean,sd_low,sd_high",
            # The standard deviation of 1, 2 and 6.5 seconds is 2.9297 seconds.
            "a,d,3,PT3.167S,PT0.237S,PT6.096S",
            "b,d,1,PT5S,,",
        ]


def test_a_column_on_two_roles_is_one_key_column_and_the_statistics_make_way(
    tmp_path: Path,
) -> None:
    """A column on X and Color is one key column; a statistic or the y column named as a key column takes ``_2``."""
    frame = pl.DataFrame(
        {
            "mean": ["a", "a", "b", "b"],
            "y_column": ["s", "t", "s", "t"],
            "y": [1.0, 2.0, 3.0, 4.0],
        }
    )
    spec = _spec(
        tmp_path,
        frame,
        x=["mean"],
        y=["y"],
        color="mean",
        symbol="y_column",
        categorical=["mean"],
        bar=BarSpec("mean"),
    )
    table = _table(spec)
    assert table.columns == ["mean", "y_column", "y_column_2", "n", "mean_2"]
    assert table.rows() == [("a", "s", "y", 1, 1.0), ("a", "t", "y", 1, 2.0), ("b", "s", "y", 1, 3.0), ("b", "t", "y", 1, 4.0)]


def test_the_levels_keep_the_types_of_their_columns(tmp_path: Path) -> None:
    """A level of a number is that number; an interval of a numeric column cut for its color stays its text, and a value of a column cut into its values is that value."""
    frame = pl.DataFrame(
        {
            "k": pl.Series([10, 10, 2, 2], dtype=pl.Int32),
            "heat": [0.0, 1.0, 2.0, 3.0],
            "few": pl.Series([7, 7, 9, 9], dtype=pl.Int16),
            "y": [1.0, 2.0, 3.0, 4.0],
        }
    )
    spec = _spec(
        tmp_path,
        frame,
        x=["k"],
        y=["y"],
        color="heat",
        row="few",
        categorical=["k"],
        binned={"color": Binning(2, "values"), "row": Binning(2, values_up_to=5)},
        bar=BarSpec("count"),
    )
    table = _table(spec)
    assert table.columns == ["few", "k", "heat", "y_column", "n", "count"]
    assert table.schema["k"] == pl.Int32
    assert table.schema["few"] == pl.Int16
    assert table.schema["heat"] == pl.String
    assert table.select("few", "k", "heat").rows() == [
        (7, 10, "[0, 1.5)"),
        (9, 2, "[1.5, 3]"),
    ]


def test_the_task_writes_the_table_as_a_csv_or_parquet_file(
    tmp_path: Path, spec: ScatterSpec
) -> None:
    """The task writes the table and names it in the manifest, saying the steps of an export."""
    table = _table(spec)
    for file_format in ("csv", "parquet"):
        out = tmp_path / file_format
        out.mkdir()
        messages = []
        run_statistics(StatisticsTask(file_format, "t", spec), out, messages.append)
        path = out / read_manifest(out)["file"]
        read = pl.read_csv(path) if file_format == "csv" else pl.read_parquet(path)
        assert read.columns == table.columns
        assert read.height == table.height
        assert [m["step"] for m in messages][:2] == ["rows", "write"]
        assert {m["export"] for m in messages} == {"t"}


@pytest.mark.parametrize(
    ("dtype", "values", "kind", "median", "mean"),
    [
        (
            pl.Datetime("us", "Asia/Tokyo"),
            [datetime(2026, 1, 1, h, tzinfo=TOKYO) for h in (0, 1, 3)],
            pl.Datetime("us", "Asia/Tokyo"),
            datetime(2026, 1, 1, 1, tzinfo=TOKYO),
            datetime(2026, 1, 1, 1, 20, tzinfo=TOKYO),
        ),
        (
            pl.Date,
            [date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 5)],
            pl.Datetime("ms"),
            datetime(2026, 1, 2),  # noqa: DTZ001 - a datetime without a zone
            datetime(2026, 1, 2, 16),  # noqa: DTZ001 - a datetime without a zone
        ),
        (
            pl.Time,
            [time(0), time(1), time(3)],
            pl.Time,
            time(1),
            time(1, 20),
        ),
    ],
)
def test_dates_and_times_give_values_of_their_kind(
    tmp_path: Path, dtype: pl.DataType, values: list, kind: pl.DataType, median: object, mean: object
) -> None:
    """The statistics of a y of datetimes are datetimes of its unit and zone, at the wall-clock time the plot shows; of dates, datetimes (a mean need not be a whole day); of times, times."""
    frame = pl.DataFrame({"k": ["a"] * 3, "t": pl.Series(values, dtype=dtype)})
    spec = _spec(tmp_path, frame, x=["k"], y=["t"], categorical=["k"], box=True)
    table = _table(spec)
    assert table.schema["median"] == table.schema["mean"] == kind
    assert table.schema["n"] == pl.Int64
    assert (table["median"].item(), table["mean"].item()) == (median, mean)
