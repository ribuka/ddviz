"""The save of the whole table as Parquet (``POST /api/plot-data/table``, Issue #634): every column, of the rows the local filter keeps or of every row, with no plot drawn."""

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

from tests.server.test_source_columns import write_parquet_file

#: The flag column's values: ``t >= 3``, else ``small``; null for a null or NaN ``t``.
FLAG_LABELS = ["big", "small"]
#: The local filter: ``label`` ``p`` and the joined ``w`` from 0.5 to 3.
FILTERS = [{"column": "label", "levels": ["p"]}, {"column": "w", "range": [0.5, 3.0]}]


@pytest.fixture
def data(tmp_path: Path) -> Path:
    """Return a folder of 2 files, 7 rows: ``t`` with null and NaN, ``label`` with a non-ASCII value, ``n`` with a null."""
    root = tmp_path / "data"
    schema = {"x": pl.Float64, "t": pl.Float64, "n": pl.Int64, "label": pl.String}
    write_parquet_file(
        root / "a.parquet",
        pl.DataFrame({"x": [0, 1, 2, 3], "t": [5.0, None, math.nan, 1.5], "n": [1, 2, None, 4], "label": ["p", "q", "p", "日本"]}, schema=schema),
    )
    write_parquet_file(
        root / "b.parquet",
        pl.DataFrame({"x": [4, 5, 6], "t": [2.0, -1.0, 3.0], "n": [5, 6, 7], "label": ["p", "q", "p"]}, schema=schema),
    )
    return root


@pytest.fixture
def joined(tmp_path: Path) -> Path:
    """Return a table of 7 rows to join by rows: a number ``w`` with a NaN and a null."""
    return write_parquet_file(tmp_path / "right.parquet", pl.DataFrame({"w": [0.5, 1.0, math.nan, None, 2.0, 3.0, 4.0]}))


def _input(data: Path, joined: Path) -> pl.DataFrame:
    """Return the table computed apart: the files one after another with their ``source`` and ``filename``, ``x`` times 10 (the transformed column), ``w`` joined by rows, and the flag of ``t``."""
    files = sorted(data.glob("*.parquet"))
    frame = pl.concat(
        [pl.read_parquet(f).with_columns(source=pl.lit(str(f.absolute())), filename=pl.lit(f.stem)) for f in files]
    )
    t = pl.col("t")
    flag = pl.when(t.is_null() | t.is_nan()).then(None).when(t >= 3).then(pl.lit("big")).otherwise(pl.lit("small"))
    return frame.with_columns(
        pl.col("x") * 10,
        w=pl.read_parquet(joined)["w"],
        flag=flag,
        index=pl.int_range(pl.len(), dtype=pl.UInt32),
    )


def _prepare(client: TestClient, joined: Path) -> str:
    """Join ``w`` by rows, transform ``x``, make the flag of ``t``; return the flag's name. No plot is drawn."""
    assert client.post("/api/join/source", json={"paths": [str(joined)]}).status_code == 200
    assert client.post("/api/join", json={"kind": "rows"}).status_code == 200
    transformed = client.post("/api/transforms", json={"column": "x", "expr": 'pl.col("x") * 10'})
    assert transformed.status_code == 200, transformed.text
    made = client.post("/api/flags", json={"column": "t", "op": "ge", "value": 3, "labels": FLAG_LABELS})
    assert made.status_code == 200, made.text
    return made.json()["name"]


def _saved(client: TestClient, rows: str, filters: list[dict]) -> tuple[pl.DataFrame, str]:
    """Save the table and return the file read back, and its name."""
    request = {"format": "parquet", "rows": rows, "filters": filters, "export": "t"}
    written = client.post("/api/plot-data/table", json=request)
    assert written.status_code == 200, written.text
    fetched = client.get(f"/api/plot-data/file/{written.json()['file']}")
    assert fetched.status_code == 200
    return pl.read_parquet(io.BytesIO(fetched.content)), written.json()["name"]


def _expected(client: TestClient, data: Path, joined: Path, flag: str) -> tuple[pl.DataFrame, list[str]]:
    """Return the table computed apart with the flag named `flag`, and the columns of the column list in order."""
    names = [c["name"] for c in client.get("/api/schema").json()]
    return _input(data, joined).rename({"flag": flag}), names


def _check(saved: pl.DataFrame, expected: pl.DataFrame, names: list[str], flag: str) -> None:
    """Check that the file has the row index, then every column of the list in its order, of the rows of `expected` in row order, with the same values."""
    assert saved.columns == ["index", *names]
    assert_frame_equal(
        saved.with_columns(pl.col(flag).cast(pl.String)),
        expected.select("index", *names),
        check_dtypes=False,
    )


@pytest.mark.parametrize(("rows", "kept"), [("filtered", [0, 4]), ("all", [0, 1, 2, 3, 4, 5, 6])])
def test_the_table_is_saved_with_every_column(
    serve: Callable[..., AbstractContextManager[TestClient]],
    data: Path,
    joined: Path,
    rows: str,
    kept: list[int],
) -> None:
    """`All filtered rows` saves the rows the local filter keeps, `All rows` every row whatever the filter: both with every column (the input's, the joined one, the flag, the transformed one) and the values of the table.

    Rows kept by the filter: ``label`` ``p`` (rows 0, 2, 4, 6) and ``w``
    from 0.5 to 3 (rows 0, 1, 4, 5; not the NaN nor the null).
    """
    with serve([data]) as client:
        flag = _prepare(client, joined)
        saved, name = _saved(client, rows, FILTERS)
        expected, names = _expected(client, data, joined, flag)
        assert {"w", flag, "x", "source", "filename"} <= set(names)
        _check(saved, expected[kept], names, flag)
        assert name.startswith("data_table_")
        assert name.endswith(".parquet")


@pytest.mark.parametrize(
    ("filters", "kept"),
    [
        # An expression alone, of the transformed column.
        ([{"expr": 'pl.col("x") >= 40'}], [4, 5, 6]),
        # With a column's filter; the expression reads the flag column too.
        ([FILTERS[0], {"expr": '(pl.col("x") >= 20) & (pl.col("{flag}") == "small")'}], [4]),
    ],
)
def test_the_rows_an_expression_filter_keeps_are_saved(
    serve: Callable[..., AbstractContextManager[TestClient]],
    data: Path,
    joined: Path,
    filters: list[dict],
    kept: list[int],
) -> None:
    """`All filtered rows` follows a filter by an expression (Issue #633), alone and with a column's filter."""
    with serve([data]) as client:
        flag = _prepare(client, joined)
        filled = [{k: v.replace("{flag}", flag) if k == "expr" else v for k, v in f.items()} for f in filters]
        saved, _ = _saved(client, "filtered", filled)
        expected, names = _expected(client, data, joined, flag)
        _check(saved, expected[kept], names, flag)


def test_every_row_is_saved_without_a_filter(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path, joined: Path
) -> None:
    """With no filter, `All filtered rows` saves every row too."""
    with serve([data]) as client:
        flag = _prepare(client, joined)
        saved, _ = _saved(client, "filtered", [])
        expected, names = _expected(client, data, joined, flag)
        _check(saved, expected, names, flag)


def test_a_filter_that_keeps_no_row_saves_none(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A filter that keeps no row saves a file of the columns and no row."""
    with serve([data]) as client:
        saved, _ = _saved(client, "filtered", [{"column": "label", "levels": ["none"]}])
        assert saved.columns == ["index", "x", "t", "n", "label", "source", "filename"]
        assert saved.height == 0


def test_the_request_is_checked(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A filter of an unknown column is 400 for the filtered rows and left unread for every row; CSV and other rows are 422."""
    unknown = [{"column": "nope", "levels": ["a"]}]
    good = {"format": "parquet", "rows": "filtered", "filters": [], "export": "t"}
    with serve([data]) as client:
        assert client.post("/api/plot-data/table", json={**good, "filters": unknown}).status_code == 400
        saved, _ = _saved(client, "all", unknown)
        assert saved.height == 7
        for bad in ({**good, "format": "csv"}, {**good, "rows": "drawn"}, {**good, "columns": "all"}):
            assert client.post("/api/plot-data/table", json=bad).status_code == 422
