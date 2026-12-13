"""The local filter by an expression (Issue #633): its check (``POST /api/filters/check``), its parsing, and the plot, the save of the plot's data and the table of every row that follow it."""

from __future__ import annotations

import datetime as dt
import io
import math
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient

from ddviz.server.plan import parse_filters
from ddviz.shared.flagexpr import ExpressionError
from ddviz.shared.scatter import ExpressionFilter, Filter
from tests.server.test_source_columns import plot_body, write_parquet_file

#: A plot of the row numbers ``i``.
XY = {"x": ["i"], "y": ["i"]}
#: An expression of a comparison of two columns, ``or`` one of text.
EXPR = '(pl.col("t") > pl.col("x")) | (pl.col("label") == "q")'
#: The first day of the column ``day``.
DAY = dt.datetime(2024, 1, 1)  # noqa: DTZ001 - a column without a zone


@pytest.fixture
def data(tmp_path: Path) -> Path:
    """Return a folder of 2 files, 7 rows: ``t`` with null and NaN, ``n`` integers with a null, ``i`` the row numbers, ``day`` a datetime each."""
    root = tmp_path / "data"
    schema = {"x": pl.Float64, "t": pl.Float64, "n": pl.Int64, "label": pl.String, "i": pl.Int64, "day": pl.Datetime("us")}
    days = [DAY + dt.timedelta(days=i) for i in range(7)]
    write_parquet_file(
        root / "a.parquet",
        pl.DataFrame(
            {"x": [0, 1, 2, 3], "t": [5.0, None, math.nan, 1.5], "n": [1, 2, None, 4], "label": list("pqpq"), "i": [0, 1, 2, 3], "day": days[:4]},
            schema=schema,
        ),
    )
    write_parquet_file(
        root / "b.parquet",
        pl.DataFrame({"x": [4, 5, 6], "t": [2.0, -1.0, math.nan], "n": [5, 6, 7], "label": list("pqp"), "i": [4, 5, 6], "day": days[4:]},
            schema=schema,
        ),
    )
    return root


def _rows(data: Path, condition: pl.Expr) -> list[int]:
    """Return the row numbers ``i`` of the input polars' ``filter`` keeps by `condition`."""
    frame = pl.read_parquet([data / "a.parquet", data / "b.parquet"])
    return frame.filter(condition)["i"].to_list()


def _check(client: TestClient, expr: str) -> dict:
    response = client.post("/api/filters/check", json={"expr": expr})
    assert response.status_code == 200, response.text
    return response.json()


def _saved(client: TestClient, filters: list[dict]) -> list[int]:
    """Return the row numbers ``i`` the save of the plot's data writes of the rows of `filters`."""
    task = plot_body(client, XY, filters=filters)["meta"]["task"]
    request = {"format": "parquet", "rows": "filtered", "columns": "all", "filters": filters, "export": "t"}
    written = client.post(f"/api/plot-data/{task}", json=request)
    assert written.status_code == 200, written.text
    fetched = client.get(f"/api/plot-data/file/{written.json()['file']}")
    return pl.read_parquet(io.BytesIO(fetched.content))["i"].to_list()


def _every_row(client: TestClient, filters: list[dict]) -> list[int]:
    """Return the row numbers the table of every row passing `filters` reads."""
    registered = client.post("/api/table/all", json={"filters": filters})
    assert registered.status_code == 200, registered.text
    params = {"mode": "all", "generation": registered.json()["generation"]}
    read = client.post("/api/table/read", params={"table": "t", **params}, json={"seq": 1, "rows": [0, 10**6], "columns": [0, 1]})
    assert read.status_code == 200, read.text
    return read.json()["row_numbers"]


def test_a_boolean_expression_is_taken_with_the_columns_it_reads(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """An expression whose result is Boolean passes, with its columns in the order first written."""
    with serve([data]) as client:
        assert _check(client, EXPR) == {"ok": True, "columns": ["t", "x", "label"]}


@pytest.mark.parametrize(
    ("expr", "message"),
    [
        ('pl.col("n") + 1', "The result of the expression is not Boolean (Int64). Write an expression that gives true or false"),
        ('pl.col("label")', "The result of the expression is not Boolean (String). Write an expression that gives true or false"),
        ("", "Write an expression"),
    ],
    ids=["number", "text", "blank"],
)
def test_an_expression_that_cannot_filter_is_refused(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path, expr: str, message: str
) -> None:
    """A result that is not Boolean and a blank text are refused, at no place."""
    with serve([data]) as client:
        assert _check(client, expr) == {"ok": False, "message": message, "start": None, "end": None}


def test_a_column_the_data_lacks_is_refused_at_its_place(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A column the data lacks is refused at its ``pl.col``, with the column meant; `.alias` is refused as a flag's."""
    with serve([data]) as client:
        found = _check(client, 'pl.col("x") > pl.col("lable")')
        alias = _check(client, 'pl.col("n").alias("m") > 1')
    assert found["message"] == 'Column not in the data: lable (did you mean "label"?)'
    assert (found["start"], found["end"]) == ({"line": 1, "column": 14}, {"line": 1, "column": 29})
    assert alias["ok"] is False


def test_a_type_polars_refuses_is_told(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """An expression polars cannot type (a text compared with a number) is refused with polars' message."""
    with serve([data]) as client:
        found = _check(client, 'pl.col("label").str.contains("p") & pl.col("t").str.contains("1")')
    assert found["ok"] is False
    assert found["message"].startswith("Types do not match (polars): ")


def test_flag_joined_and_transformed_columns_are_read(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path, tmp_path: Path
) -> None:
    """An expression reads a flag column of a condition (text), a flag by expression of numbers, a column a join added and a column transformed, by their types now; the rows it keeps are those of polars over those values."""
    right = write_parquet_file(tmp_path / "right.parquet", pl.DataFrame({"w": [0.5, 1.0, math.nan, None, 2.0, 3.0, 4.0]}))
    with serve([data]) as client:
        assert client.post("/api/join/source", json={"paths": [str(right)]}).status_code == 200
        assert client.post("/api/join", json={"kind": "rows"}).status_code == 200
        made = client.post("/api/flags", json={"column": "n", "op": "ge", "value": 3, "labels": ["big", "small"]})
        assert made.status_code == 200, made.text
        cut = made.json()["name"]
        twice = client.post("/api/flags/expression", json={"expr": 'pl.col("n") * 2', "name": "twice"})
        assert twice.status_code == 200, twice.text
        assert client.post("/api/transforms", json={"column": "x", "expr": 'pl.col("x") * 10'}).status_code == 200
        expr = f'(pl.col("{cut}") == "big") & (pl.col("twice") < 12) & (pl.col("w") < pl.col("x"))'
        assert _check(client, expr) == {"ok": True, "columns": [cut, "twice", "w", "x"]}
        rows = _saved(client, [{"expr": expr}])
    # The cut flag's "big" is n >= 3; twice is n * 2; w is joined by rows; x is x * 10.
    frame = pl.read_parquet([data / "a.parquet", data / "b.parquet"]).with_columns(
        w=pl.Series([0.5, 1.0, math.nan, None, 2.0, 3.0, 4.0])
    )
    expected = frame.filter((pl.col("n") >= 3) & (pl.col("n") * 2 < 12) & (pl.col("w") < pl.col("x") * 10))["i"]
    assert sorted(rows) == expected.to_list()


def test_the_plot_the_save_and_the_table_of_every_row_keep_the_rows_of_the_expression(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """With a card of a column and an expression, the plot counts, the save writes and the table of every row reads the rows polars' filter keeps: null results (t null) left out, NaN greater than any number."""
    filters = [{"column": "n", "range": [1, 6]}, {"expr": EXPR}]
    expected = _rows(
        data,
        pl.col("n").is_between(1, 6) & ((pl.col("t") > pl.col("x")) | (pl.col("label") == "q")),
    )
    with serve([data]) as client:
        meta = plot_body(client, XY, filters=filters)["meta"]
        assert meta["filters"][1] == {"expr": EXPR, "columns": ["t", "x", "label"]}
        assert meta["rows"] == len(expected)
        assert sorted(_saved(client, filters)) == expected
        assert _every_row(client, filters) == expected


def test_parse_filters_takes_expressions_beside_one_card_per_column() -> None:
    """An expression is taken with the columns it reads, as many as sent and the same twice, beside the cards of columns."""
    raw = [{"expr": 'pl.col("x") > 1'}, {"column": "x", "range": [0, 1]}, {"expr": 'pl.col("x") > 1'}]
    assert parse_filters(raw, {"x": True}) == [
        ExpressionFilter('pl.col("x") > 1', ["x"]),
        Filter("x", range=[0.0, 1.0]),
        ExpressionFilter('pl.col("x") > 1', ["x"]),
    ]


@pytest.mark.parametrize(
    "item",
    [{"expr": 'pl.col("x") > 1', "column": "x"}, {"expr": 3}, {"expr": 'pl.col("y") > 1'}, {"expr": "pl.lit(True)"}],
    ids=["extra key", "not text", "unknown column", "no column"],
)
def test_parse_filters_refuses_an_expression_that_cannot_filter(item: dict) -> None:
    """An expression with another key, not a text, of a column the data lacks or reading no column is refused."""
    with pytest.raises(ExpressionError):
        parse_filters([item], {"x": True})


def test_the_save_keeps_the_rows_of_an_expression_of_a_datetime(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """An expression of a datetime's day saves its rows: the save reads the column as a datetime though the conditions read the temporal columns as numbers."""
    filters = [{"expr": 'pl.col("day").dt.day() > 4'}]
    expected = _rows(data, pl.col("day").dt.day() > 4)
    with serve([data]) as client:
        assert plot_body(client, XY, filters=filters)["meta"]["rows"] == len(expected)
        assert sorted(_saved(client, filters)) == expected
        assert _every_row(client, filters) == expected
