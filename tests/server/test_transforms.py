"""The columns transformed: transform, use and restore them (`ddviz.server.source.Source.transform`, Issue #632)."""

from __future__ import annotations

import io
import math
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient
from polars.testing import assert_frame_equal

from tests.server.test_source_columns import (
    plot_body,
    selected_table,
    table_values,
    wait_shares,
    write_parquet_file,
)

#: A plot of the row numbers ``i``, which no test transforms.
XY = {"x": ["i"], "y": ["i"]}
#: The columns of the input compared with polars.
COLUMNS = ["x", "t", "n", "label"]


@pytest.fixture
def data(tmp_path: Path) -> Path:
    """Return a folder of 2 files, 7 rows: ``t`` with null and NaN, ``n`` integers with a null, ``i`` the row numbers."""
    root = tmp_path / "data"
    schema = {"x": pl.Float64, "t": pl.Float64, "n": pl.Int64, "label": pl.String, "i": pl.Int64}
    write_parquet_file(
        root / "a.parquet",
        pl.DataFrame(
            {"x": [0, 1, 2, 3], "t": [5.0, None, math.nan, 1.5], "n": [1, 2, None, 4], "label": list("pqpq"), "i": [0, 1, 2, 3]},
            schema=schema,
        ),
    )
    write_parquet_file(
        root / "b.parquet",
        pl.DataFrame({"x": [4, 5, 6], "t": [2.0, -1.0, math.nan], "n": [5, 6, 7], "label": list("pqp"), "i": [4, 5, 6]}, schema=schema),
    )
    return root


@pytest.fixture
def joined(tmp_path: Path) -> Path:
    """Return a table of 7 rows to join by rows: a number ``w`` with a NaN."""
    return write_parquet_file(tmp_path / "right.parquet", pl.DataFrame({"w": [0.5, 1.0, math.nan, None, 2.0, 3.0, 4.0]}))


def _scan(data: Path) -> pl.LazyFrame:
    """Return the input as polars reads it: its files one after another."""
    return pl.scan_parquet([data / "a.parquet", data / "b.parquet"]).select(COLUMNS)


def _transform(client: TestClient, column: str, expr: str) -> None:
    response = client.post("/api/transforms", json={"column": column, "expr": expr})
    assert response.status_code == 200, response.text


def _saved(client: TestClient, columns: list[str]) -> pl.DataFrame:
    """Return every row of every column as the save of the plot's data writes them (Parquet), `columns` of them in the order of the rows."""
    task = plot_body(client, XY)["meta"]["task"]
    request = {"format": "parquet", "rows": "filtered", "columns": "all", "filters": [], "export": "t"}
    written = client.post(f"/api/plot-data/{task}", json=request)
    assert written.status_code == 200, written.text
    fetched = client.get(f"/api/plot-data/file/{written.json()['file']}")
    return pl.read_parquet(io.BytesIO(fetched.content)).sort("i").select(columns)


def _listed(client: TestClient) -> dict[str, dict]:
    return {c["name"]: c for c in client.get("/api/schema").json()}


def test_the_values_are_those_of_polars(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """A column transformed twice, and one transformed to another type, hold what ``with_columns`` of polars gives, in values and types.

    The values of each kind of expression (to another type, over NaN, of
    other columns) are those of the child's task:
    `tests/compute/test_flag_expression.py::test_a_column_transformed_holds_what_with_columns_of_polars_gives`.
    """
    steps = [("t", 'pl.col("t") * 2'), ("t", 'pl.col("t") + pl.col("x")'), ("n", 'pl.col("n").cast(pl.String) + "x"')]
    expected = _scan(data)
    with serve([data]) as client:
        for column, expr in steps:
            _transform(client, column, expr)
            expected = expected.with_columns(eval(expr, {"pl": pl}).alias(column))
        assert_frame_equal(_saved(client, COLUMNS), expected.collect())
        listed = _listed(client)
        assert (listed["t"]["dtype"], listed["n"]["dtype"]) == ("Float64", "String")


def test_a_joined_column_is_transformed(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path, joined: Path
) -> None:
    """A column a join added is transformed as a column of the input, reading the input's columns."""
    expr = 'pl.col("w") * pl.col("x")'
    right = pl.scan_parquet(joined)
    expected = pl.concat([_scan(data), right], how="horizontal").with_columns(eval(expr, {"pl": pl}).alias("w"))
    with serve([data]) as client:
        assert client.post("/api/join/source", json={"paths": [str(joined)]}).status_code == 200
        assert client.post("/api/join", json={"kind": "rows"}).status_code == 200
        _transform(client, "w", expr)
        assert_frame_equal(_saved(client, [*COLUMNS, "w"]), expected.collect())


def test_every_reader_takes_the_values(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """The plot, the table, the filter's summary and levels, the non-null count and the column list read the values transformed; parts removed are written again alike."""
    with serve([data]) as client:
        wait_shares(client)
        _transform(client, "t", 'pl.col("t").fill_nan(None) * 10')
        _transform(client, "label", 'pl.col("label") + "!"')
        listed = wait_shares(client)
        assert listed["t"]["nonnull"] == 4
        columns = client.get("/api/columns").json()
        assert columns["transforms"] == {"t": 'pl.col("t").fill_nan(None) * 10', "label": 'pl.col("label") + "!"'}
        summary = client.get("/api/summary", params={"column": "t"}).json()
        assert (summary["min"], summary["max"]) == (-10.0, 50.0)
        levels = client.get("/api/filter-levels", params={"column": "label"}).json()["levels"]
        assert sorted(v for v, _ in levels) == ["p!", "q!"]
        for part in (tmp_path / "cache").rglob("c*.parquet"):
            part.unlink()
        series = plot_body(client, {**XY, "color": "label"})["meta"]["series"]
        assert series == ["p!", "q!"]
        task = plot_body(client, {"x": ["t"], "y": ["i"]})["meta"]["task"]
        assert table_values(selected_table(client, task))["t"] == ["50", "15", "20", "-10"]


def test_restore_goes_back_one_transformation_at_a_time(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """Restore removes the last transformation: the values of the one before, then those of the input; the column stays."""
    first = 'pl.col("t") * 2'
    once = _scan(data).with_columns(pl.col("t") * 2)
    with serve([data]) as client:
        _transform(client, "t", first)
        _transform(client, "t", 'pl.col("t").cast(pl.String)')
        assert _listed(client)["t"]["dtype"] == "String"
        assert client.post("/api/transforms/restore", json={"column": "t"}).status_code == 200
        assert_frame_equal(_saved(client, COLUMNS), once.collect())
        assert client.get("/api/columns").json()["transforms"] == {"t": first}
        assert client.post("/api/transforms/restore", json={"column": "t"}).status_code == 200
        assert_frame_equal(_saved(client, COLUMNS), _scan(data).collect())
        assert _listed(client)["t"]["dtype"] == "Float64"
        assert client.get("/api/columns").json()["transforms"] == {}
        refused = client.post("/api/transforms/restore", json={"column": "t"})
        assert refused.status_code == 400
        assert refused.json()["detail"] == "Not a transformed column: t"


def test_the_same_transformation_twice_is_restored_once(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """The same expression made twice reads its own values: twice applied, then once after one Restore."""
    expr = 'pl.col("t") * 2'
    with serve([data]) as client:
        _transform(client, "t", expr)
        _transform(client, "t", expr)
        assert_frame_equal(_saved(client, COLUMNS), _scan(data).with_columns(pl.col("t") * 4).collect())
        assert client.post("/api/transforms/restore", json={"column": "t"}).status_code == 200
        assert_frame_equal(_saved(client, COLUMNS), _scan(data).with_columns(pl.col("t") * 2).collect())


def test_what_reads_a_column_keeps_it_as_it_is(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """While a flag column or a transformation of another column reads a column, it is neither restored nor transformed, and the reason is told; once that is gone, it is."""
    with serve([data]) as client:
        _transform(client, "t", 'pl.col("t") * 2')
        _transform(client, "x", 'pl.col("t") + 1')
        reading = "The transform of x reads t. Restore x with Restore column first"
        refused = client.post("/api/transforms/restore", json={"column": "t"})
        assert refused.json()["detail"] == f"t cannot be restored: {reading}"
        again = client.post("/api/transforms/check", json={"column": "t", "expr": 'pl.col("t") + 1'}).json()
        assert again == {"ok": False, "message": f"t cannot be transformed: {reading}", "start": None, "end": None}
        assert client.post("/api/transforms/restore", json={"column": "x"}).status_code == 200
        made = client.post("/api/flags", json={"column": "t", "op": "ge", "value": 3})
        assert made.status_code == 200, made.text
        refused = client.post("/api/transforms/restore", json={"column": "t"})
        flag = made.json()["name"]
        assert refused.json()["detail"] == f"t cannot be restored: Flag column {flag} reads t. Delete the flag column first"
        assert client.post("/api/flags/delete", json={"name": flag}).status_code == 200
        assert client.post("/api/transforms/restore", json={"column": "t"}).status_code == 200


#: A transformation refused: the column, the expression and what the check tells.
REFUSED = [
    ("none", 'pl.col("none")', "Column not in the data: none"),
    ("t", 'pl.col("lable")', 'Column not in the data: lable (did you mean "label"?)'),
    ("t", 'pl.col("t").mean()', ".mean is not allowed (it reads other rows)"),
    ("t", 'pl.col("label") > pl.col("t")', "Types do not match (polars): "),
]


def test_a_transformation_that_cannot_be_made_is_refused(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A column the input lacks, or an expression refused by its text or types, transforms nothing (400, and the check tells why)."""
    with serve([data]) as client:
        for column, expr, message in REFUSED:
            found = client.post("/api/transforms/check", json={"column": column, "expr": expr}).json()
            assert found["ok"] is False, expr
            assert message in found["message"]
            response = client.post("/api/transforms", json={"column": column, "expr": expr})
            assert response.status_code == 400, expr
            assert client.get("/api/columns").json()["transforms"] == {}


def test_a_flag_column_is_not_transformed(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """A flag column is neither transformed nor read by a transformation."""
    with serve([data]) as client:
        flag = client.post("/api/flags", json={"column": "t", "op": "ge", "value": 3}).json()["name"]
        own = client.post("/api/transforms/check", json={"column": flag, "expr": f'pl.col("{flag}")'}).json()
        assert own["message"] == f"Flag column {flag} cannot be transformed"
        read = client.post("/api/transforms/check", json={"column": "x", "expr": f'pl.col("{flag}")'}).json()
        assert read["message"] == f"Flag column {flag} cannot be read in an expression. Write it with the original columns"


def test_a_value_the_expression_fails_on_transforms_nothing(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """An expression that fails on a value (a cast of a text that is no number) is refused with polars' message."""
    with serve([data]) as client:
        response = client.post("/api/transforms", json={"column": "label", "expr": 'pl.col("label").cast(pl.Int64)'})
        assert response.status_code == 400
        assert "conversion from `str` to `i64` failed" in response.json()["detail"]
        assert client.get("/api/columns").json()["transforms"] == {}


def test_a_flag_and_an_expression_read_the_values_transformed(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag by condition and one by expression made after a transformation read its values and type."""
    with serve([data]) as client:
        _transform(client, "n", 'pl.col("n").cast(pl.String)')
        made = client.post("/api/flags", json={"column": "n", "op": "eq", "value": "2"})
        assert made.status_code == 200, made.text
        expression = client.post("/api/flags/expression", json={"expr": 'pl.col("n") + "_"', "name": "m"})
        assert expression.status_code == 200, expression.text
        saved = _saved(client, ["n", made.json()["name"], "m"])
        assert saved["m"].to_list() == ["1_", "2_", None, "4_", "5_", "6_", "7_"]
        assert saved[made.json()["name"]].to_list() == ["!= 2", "= 2", None, "!= 2", "!= 2", "!= 2", "!= 2"]


def test_a_transformed_key_is_not_joined(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path, tmp_path: Path
) -> None:
    """A join by a key transformed is refused; a key transformed after the join leaves the join as it was."""
    right = write_parquet_file(tmp_path / "keys.parquet", pl.DataFrame({"n": [1, 2, 3], "k": ["a", "b", "c"]}))
    with serve([data]) as client:
        assert client.post("/api/join/source", json={"paths": [str(right)]}).status_code == 200
        _transform(client, "n", 'pl.col("n") + 1')
        body = {"kind": "key", "keys": [{"left": "n", "right": "n"}]}
        refused = client.post("/api/join", json=body)
        assert refused.json()["detail"] == "A transformed column cannot be a join key: n (restore it with Restore column, then join)"
        assert client.post("/api/transforms/restore", json={"column": "n"}).status_code == 200
        assert client.post("/api/join", json=body).status_code == 200
        _transform(client, "n", 'pl.col("n") + 1')
        saved = _saved(client, ["n", "k"])
        assert saved["n"].to_list() == [2, 3, None, 5, 6, 7, 8]
        assert saved["k"].to_list() == ["a", "b", None, None, None, None, None]


def test_the_file_of_the_drawing_settings_holds_them_in_order(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """The file lists the flag columns and the transformations in the order made."""
    with serve([data]) as client:
        _transform(client, "t", 'pl.col("t") * 2')
        flag = client.post("/api/flags", json={"column": "t", "op": "ge", "value": 3}).json()["name"]
        _transform(client, "n", 'pl.col("n") + 1')
        saved = client.post("/api/draw-file", json={"settings": {}, "columns": []}).json()
        assert saved["source"]["flags"] == [
            {"kind": "transform", "column": "t", "expr": 'pl.col("t") * 2'},
            {"kind": "condition", "column": "t", "op": "ge", "value": 3, "labels": [">= 3", "< 3"], "name": flag},
            {"kind": "transform", "column": "n", "expr": 'pl.col("n") + 1'},
        ]
        assert client.get("/api/draw-file/source").json()["flags"] == saved["source"]["flags"]
        assert client.get("/api/source").json()["transforms"] == [
            {"column": "t", "expr": 'pl.col("t") * 2'},
            {"column": "n", "expr": 'pl.col("n") + 1'},
        ]


def test_the_bars_of_a_column_transformed_are_of_its_values(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A Y column transformed is summed in the bars at its values transformed: 10 times those before (Issue #652)."""
    encoding = {"x": ["label"], "y": ["x"], "elements": ["bar"]}

    def bars(client: TestClient) -> list[list]:
        meta = plot_body(client, encoding, bar={"stat": "sum", "position": "dodge", "error": "none"})["meta"]
        assert meta["bar_stat"] == "sum"
        return [bar for panel in meta["panels"] for bar in panel["bars"]]

    with serve([data]) as client:
        before = bars(client)
        # p: 0 + 2 + 4 + 6, q: 1 + 3 + 5.
        assert [[level, n, value] for level, _, n, value, *_ in before] == [[0, 4, 12.0], [1, 3, 9.0]]
        _transform(client, "x", 'pl.col("x") * 10')
        after = bars(client)
    assert [b[:3] for b in after] == [b[:3] for b in before]
    assert [b[3] for b in after] == pytest.approx([b[3] * 10 for b in before])
