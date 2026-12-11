"""Tests of the local filter by an expression (Issue #633): the rows it keeps are those polars' ``filter`` keeps, over the columns' values as they are, read beside a temporal column's numbers, in the aggregation too."""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
from pathlib import Path

import polars as pl
import pytest

from ddviz.compute.aggregate import COUNT, aggregate
from ddviz.compute.rowfilter import filter_conditions
from ddviz.compute.scan import scan_columns
from ddviz.shared.scatter import ExpressionFilter, Filter, ScatterSpec, filter_reads

INDEX = "row"
DAY = dt.datetime(2024, 1, 1)  # noqa: DTZ001 - a column without a zone


@pytest.fixture
def frame() -> pl.DataFrame:
    """Return 8 rows: ``a`` floats with nulls and a NaN, ``b`` integers, ``c`` text with nulls, ``t`` a day each."""
    return pl.DataFrame(
        {
            "a": [1.0, None, 3.0, 4.0, float("nan"), 0.5, None, 5.0],
            "b": [0, 1, 2, 5, 1, 0, 3, 4],
            "c": ["x", "y", None, "x", "z", None, "y", "x"],
            "t": [DAY + dt.timedelta(days=i) for i in range(8)],
        }
    )


@pytest.fixture
def parts(tmp_path: Path, frame: pl.DataFrame) -> list[str]:
    """Write `frame` in two files of row groups of 3 rows, the boundaries of both inside the rows."""
    paths = []
    for i, piece in enumerate([frame[:5], frame[5:]]):
        path = tmp_path / f"part-{i}.parquet"
        piece.write_parquet(path, row_group_size=3)
        paths.append(str(path))
    return paths


def kept_rows(parts: list[str], f: ExpressionFilter, drawn: list[str]) -> list[int]:
    """Return the rows of `parts` the filter keeps, read as a plot scans them: the columns `drawn` as numbers beside those the filter reads."""
    reads = filter_reads([f])
    files = dict.fromkeys([*drawn, *reads], parts)
    scan = scan_columns(files, INDEX)
    return scan.filter(*filter_conditions([f])).select(INDEX).collect()[INDEX].to_list()


def expected_rows(frame: pl.DataFrame, condition: pl.Expr) -> list[int]:
    """Return the rows polars' ``filter`` keeps of `frame` by `condition`."""
    return frame.with_row_index(INDEX).filter(condition)[INDEX].to_list()


@pytest.mark.parametrize(
    ("expr", "columns", "condition"),
    [
        (
            '(pl.col("a") > 3) | (pl.col("c") == "y")',
            ["a", "c"],
            (pl.col("a") > 3) | (pl.col("c") == "y"),
        ),
        ('(pl.col("b") == 0).or_(pl.col("c").is_null())', ["b", "c"], (pl.col("b") == 0) | pl.col("c").is_null()),
        ('pl.col("a") > pl.col("b")', ["a", "b"], pl.col("a") > pl.col("b")),
        ('pl.col("a") < 4', ["a"], pl.col("a") < 4),
        ('pl.col("t") >= pl.datetime(2024, 1, 4)', ["t"], pl.col("t") >= DAY + dt.timedelta(days=3)),
        ('pl.col("t").dt.day() % 2 == 0', ["t"], pl.col("t").dt.day() % 2 == 0),
    ],
    ids=["or", "or_ method", "columns compared", "null results", "datetime", "datetime method"],
)
def test_the_rows_kept_are_those_polars_filter_keeps(
    frame: pl.DataFrame, parts: list[str], expr: str, columns: list[str], condition: pl.Expr
) -> None:
    """The rows are those of polars' filter, written by hand: a null result leaves its row out, a NaN is greater than any number, a datetime column is compared as a datetime though the plot reads it as numbers."""
    f = ExpressionFilter(expr, columns)
    assert kept_rows(parts, f, ["a", "b", "t"]) == expected_rows(frame, condition)


def test_an_expression_of_null_alone_keeps_no_row(parts: list[str]) -> None:
    """A result null on every row keeps none."""
    f = ExpressionFilter('pl.col("a") > pl.lit(None)', ["a"])
    assert kept_rows(parts, f, []) == []


def test_a_result_that_is_no_boolean_fails(parts: list[str]) -> None:
    """A result that is not Boolean is refused by polars when the rows are read (the page's check refuses it first)."""
    f = ExpressionFilter('pl.col("b") + 1', ["b"])
    with pytest.raises(pl.exceptions.PolarsError):
        kept_rows(parts, f, [])


def test_the_aggregation_counts_the_rows_the_expression_keeps(
    scatter_spec: ScatterSpec, scatter_frame: pl.DataFrame
) -> None:
    """With a card of a column and two expressions, the points drawn are the drawable rows that pass all three, as polars filters them; the expressions read a column also drawn and one that is not."""
    filters = [
        Filter("color", levels=["a", "b"]),
        ExpressionFilter('(pl.col("x") > pl.col("y")) | (pl.col("facet") == "p")', ["x", "y", "facet"]),
        ExpressionFilter('pl.col("label").str.ends_with("1").not_()', ["label"]),
    ]
    agg = aggregate(replace(scatter_spec, filters=filters))
    kept = scatter_frame.filter(
        pl.col("x").is_finite(),
        pl.col("y").is_finite(),
        pl.col("color").is_in(["a", "b"]),
        (pl.col("x") > pl.col("y")) | (pl.col("facet") == "p"),
        ~pl.col("label").str.ends_with("1"),
    )
    assert agg.bins[COUNT].sum() == kept.height
    assert 0 < kept.height < scatter_frame.height


def test_a_datetime_axis_and_an_expression_on_its_column(tmp_path: Path) -> None:
    """A datetime column drawn on X (as numbers) and read by an expression (as datetimes) gives the rows of the expression."""
    days = [DAY + dt.timedelta(days=i) for i in range(10)]
    path = tmp_path / "days.parquet"
    pl.DataFrame({"t": days, "y": [float(i) for i in range(10)]}).write_parquet(path, row_group_size=4)
    spec = ScatterSpec(
        files={"t": [str(path)], "y": [str(path)]},
        x=["t"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=200,
        height=200,
        hover=["t", "y"],
        filters=[ExpressionFilter('pl.col("t") < pl.datetime(2024, 1, 4)', ["t"])],
    )
    agg = aggregate(spec)
    assert agg.bins[COUNT].sum() == 3


def test_a_categorical_axis_and_an_expression_on_a_datetime(tmp_path: Path) -> None:
    """The points of a pair with a categorical axis (stacked, `ddviz.compute.stacked`) are the rows of an expression of a datetime's day."""
    days = [DAY + dt.timedelta(days=i) for i in range(10)]
    path = tmp_path / "days.parquet"
    pl.DataFrame({"t": days, "g": list("ab") * 5, "y": [float(i) for i in range(10)]}).write_parquet(path, row_group_size=4)
    spec = ScatterSpec(
        files={"t": [str(path)], "g": [str(path)], "y": [str(path)]},
        x=["g"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=200,
        height=200,
        hover=["g", "y"],
        categorical=["g"],
        filters=[ExpressionFilter('pl.col("t").dt.day() > 6', ["t"])],
    )
    agg = aggregate(spec)
    assert agg.bins[COUNT].sum() == 4
