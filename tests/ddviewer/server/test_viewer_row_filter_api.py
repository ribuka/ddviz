"""Tests of the expression filter of the rows (Issue #579): the table's reads and summaries filtered by an expression, and its check (``POST /api/table/filter/check``), with a broker that answers the tasks with the children's code in this process (`InProcessBroker` of `conftest.py`).

The rows a read gives are compared with polars' ``filter`` of the same
expression over the file: their row numbers and their values.
"""

from __future__ import annotations

import math
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient

from ddviewer.server.transforms import Transforms
from tests.ddviewer.server.conftest import THREADS, WAIT, InProcessBroker, run_served

#: The table's columns: ``a`` (float with NaN and null), ``b`` (string with
#: null), ``c`` (integer).
COLUMNS = ["a", "b", "c"]
#: Reads every row of the table (and of any column added after them).
ROWS = [0, 100]


@pytest.fixture
def table(tmp_path: Path) -> tuple[str, ...]:
    """Write a file of 9 rows in row groups of 4, ``a`` with NaN and null, ``b`` with null."""
    path = tmp_path / "data" / "t.parquet"
    path.parent.mkdir()
    pl.DataFrame(
        {
            "a": [0.5, 1.0, 2.5, float("nan"), None, -3.0, 4.0, 1.5, 2.0],
            "b": ["x", "y", "x", "z", "x", None, "w", "x", "y"],
            "c": [1, 0, 5, 1, 2, -1, 9, 3, 2],
        }
    ).write_parquet(path, row_group_size=4)
    return (str(path),)


def _read(client: TestClient, expression: str | None, *, columns: int = 3, **view: object) -> dict | tuple[int, dict]:
    """Read every row filtered by `expression` (with the other parts of `view`); the answer, or its status and JSON when refused."""
    filters = dict(view.pop("filters", {}))
    if expression is not None:
        filters["expression"] = expression
    body = {"seq": 1, "rows": ROWS, "columns": [0, columns], "view": {"sort": view.pop("sort", None), "filters": filters}}
    answer = client.post("/api/table/read", json=body)
    return answer.json() if answer.status_code == 200 else (answer.status_code, answer.json())


def _expected(frame: pl.LazyFrame, expression: pl.Expr) -> tuple[list[int], list[list]]:
    """Return the row numbers and the columns' values of the rows polars' ``filter`` keeps."""
    kept = frame.with_row_index("row").filter(expression).collect()
    return kept["row"].to_list(), [kept[c].to_list() for c in kept.columns if c != "row"]


def _same(cell: str | None, value: object) -> bool:
    """Return whether a cell the table shows is a value polars gives."""
    if value is None or cell is None:
        return value is None and cell is None
    if isinstance(value, float):
        return math.isnan(value) if math.isnan(float(cell)) else float(cell) == value
    return cell == str(value)


def _assert_rows(read: dict, expected: tuple[list[int], list[list]]) -> None:
    """Assert that a read gives the row numbers and values polars gives."""
    rows, values = expected
    assert read["row_numbers"] == rows
    assert read["total_rows"] == len(rows)
    assert len(read["cells"]) == len(values)
    for cells, column in zip(read["cells"], values, strict=True):
        assert len(cells) == len(column)
        assert all(_same(cell, value) for cell, value in zip(cells, column, strict=True)), (cells, column)


@pytest.mark.parametrize(
    ("text", "expression"),
    [
        ('(pl.col("a") > 1) | (pl.col("b") == "x")', (pl.col("a") > 1) | (pl.col("b") == "x")),
        ('pl.col("a") > pl.col("c")', pl.col("a") > pl.col("c")),
        ('pl.col("b").str.contains("x|w")', pl.col("b").str.contains("x|w")),
        ('pl.col("c") > 100', pl.col("c") > 100),
    ],
)
def test_the_rows_kept_are_those_polars_filter_keeps(table: tuple[str, ...], tmp_path: Path, text: str, expression: pl.Expr) -> None:
    """The row numbers and values of the read are those of ``pl.scan_parquet(...).filter(...)``: a null result drops its row, NaN is kept as polars compares it (greater than any number), and a filter may keep no row."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> dict:
        return _read(client, text)

    read = run_served(table, tmp_path / "cache", test)
    _assert_rows(read, _expected(pl.scan_parquet(list(table)), expression))


def test_an_expression_reads_columns_added_by_an_expression_and_a_flag_of_duplicates(table: tuple[str, ...], tmp_path: Path) -> None:
    """Columns no transform may read are read by the filter: the rows are those polars keeps over the table with the same columns."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> tuple:
        assert client.post("/api/transforms/expression", json={"expr": 'pl.col("c") * 2', "name": "d"}).status_code == 200
        assert client.post("/api/transforms/duplicate", json={"columns": ["b"], "name": "dup", "labels": ["Duplicate", "Unique"]}).status_code == 200
        text = '(pl.col("d") > 3) & (pl.col("dup") == "Duplicate")'
        return client.post("/api/table/filter/check", json={"expr": text}).json(), _read(client, text, columns=5)

    check, read = run_served(table, tmp_path / "cache", test)
    assert check == {"ok": True}
    # The flag of duplicates marks the rows whose `b` is shared (`Duplicate`).
    shared = pl.col("b").is_duplicated()
    frame = pl.scan_parquet(list(table)).with_columns(
        (pl.col("c") * 2).alias("d"), pl.when(shared).then(pl.lit("Duplicate")).otherwise(pl.lit("Unique")).alias("dup")
    )
    _assert_rows(read, _expected(frame, (pl.col("d") > 3) & (pl.col("dup") == "Duplicate")))


def test_the_filter_is_anded_with_the_column_filters_and_the_sort_orders_the_rows_kept(table: tuple[str, ...], tmp_path: Path) -> None:
    """A column's null filter and the expression keep the rows both keep; a sort orders only those."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> dict:
        return _read(client, 'pl.col("c") > 0', filters={"nulls": {"b": "is_not_null"}}, sort={"column": "a", "descending": True})

    read = run_served(table, tmp_path / "cache", test)
    kept = (
        pl.scan_parquet(list(table))
        .with_row_index("row")
        .filter((pl.col("c") > 0) & pl.col("b").is_not_null())
        .sort("a", descending=True, nulls_last=True)
        .collect()
    )
    assert read["row_numbers"] == kept["row"].to_list()
    assert read["cells"][2] == [str(c) for c in kept["c"].to_list()]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('pl.col("a").alias("q") > 1', "列名は Name の欄に書いてください"),
        ('pl.col("zz") > 1', "Column not found: zz"),
        ('pl.col("c")', "The expression filter must give true or false (it gives i64)."),
        ('pl.col("b") > 1', "The expression filter cannot be used: cannot compare string with numeric type (i32)"),
        ('pl.col("c").clip(1, 2, 3) > 0', "The expression filter cannot be used: "),
    ],
)
def test_a_refused_expression_is_400_on_a_read_and_a_summary_and_not_ok_in_the_check(
    table: tuple[str, ...], tmp_path: Path, text: str, message: str
) -> None:
    """The allow list's message, ``Column not found``, and the table component's messages for a result that is not Boolean or cannot be made: 400 ``{"error"}`` (what the page's table reads to drop the filter) for a read and a summary, ``ok: false`` for the check."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> tuple:
        stats = client.post("/api/table/stats", json={"seq": 2, "column": 0, "view": {"filters": {"expression": text}}})
        check = client.post("/api/table/filter/check", json={"expr": text}).json()
        return _read(client, text), (stats.status_code, stats.json()), check

    read, stats, check = run_served(table, tmp_path / "cache", test)
    for status, answer in (read, stats):
        assert status == 400
        assert answer["error"].startswith(message)
    assert check["ok"] is False
    assert check["message"].startswith(message)


def test_an_expression_that_fails_on_the_values_passes_the_check_but_is_400_on_a_read(table: tuple[str, ...], tmp_path: Path) -> None:
    """A strict cast of text that is no number gives true or false over no row, so the check passes; filtering the rows fails, and the read refuses it with polars' message (400, so that the page's table drops the filter), not as a failed child (500). The table is read again without it."""
    text = 'pl.col("b").cast(pl.Int64) > 0'

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> tuple:
        check = client.post("/api/table/filter/check", json={"expr": text}).json()
        return check, _read(client, text), _read(client, None)

    check, (status, answer), unfiltered = run_served(table, tmp_path / "cache", test)
    assert check == {"ok": True}
    assert status == 400
    assert answer["error"].startswith("The expression filter cannot be used: ")
    assert "conversion" in answer["error"]
    assert unfiltered["total_rows"] == 9


def test_the_check_tells_where_a_column_not_found_is_in_the_text_as_written(table: tuple[str, ...], tmp_path: Path) -> None:
    """The place is that of its ``pl.col(...)`` in the text with its leading lines, which the table drops."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> dict:
        return client.post("/api/table/filter/check", json={"expr": '\n  pl.col("zz") > 1'}).json()

    check = run_served(table, tmp_path / "cache", test)
    assert check == {"ok": False, "message": "Column not found: zz", "start": {"line": 2, "column": 2}, "end": {"line": 2, "column": 14}}


@pytest.mark.parametrize("text", ["", "   "])
def test_a_blank_expression_is_not_ok_in_the_check(table: tuple[str, ...], tmp_path: Path, text: str) -> None:
    """The allow list's refusal of an empty expression; the dialog keeps Apply off."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> dict:
        return client.post("/api/table/filter/check", json={"expr": text}).json()

    check = run_served(table, tmp_path / "cache", test)
    assert check["ok"] is False
    assert check["message"]


@pytest.mark.parametrize("body", [b"{not json", b"[]", b'{"expr": 1}', b"{}"])
def test_a_check_body_that_is_not_an_expression_is_400(table: tuple[str, ...], tmp_path: Path, body: bytes) -> None:
    """400 ``{"error"}`` naming what is wrong."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> tuple:
        answer = client.post("/api/table/filter/check", content=body)
        return answer.status_code, answer.json()

    status, answer = run_served(table, tmp_path / "cache", test)
    assert status == 400
    assert answer["error"]


def test_a_filter_reading_a_column_removed_is_refused(table: tuple[str, ...], tmp_path: Path) -> None:
    """After the column by expression it reads is removed, a read with the filter is 400 ``Column not found``, and one without it reads every row."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> tuple:
        client.post("/api/transforms/expression", json={"expr": 'pl.col("c") * 2', "name": "d"})
        before = _read(client, 'pl.col("d") > 3', columns=4)
        assert client.delete("/api/transforms/1").status_code == 204
        return before, _read(client, 'pl.col("d") > 3'), _read(client, None)

    before, after, unfiltered = run_served(table, tmp_path / "cache", test)
    assert before["row_numbers"] == [2, 4, 6, 7, 8]
    assert after == (400, {"error": "Column not found: d"})
    assert unfiltered["total_rows"] == 9


def test_the_check_runs_while_a_transform_is_made_without_touching_its_pool(table: tuple[str, ...], tmp_path: Path) -> None:
    """The check is answered (not 409) while a column is made, in the ``stats`` pool, so that it neither waits for nor kills the transform; the column is made."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> tuple:
        broker.hold = True
        made = THREADS.submit(client.post, "/api/transforms/expression", json={"expr": 'pl.col("c") + 1', "name": "d"})
        assert broker.writing.wait(WAIT)
        check = client.post("/api/table/filter/check", json={"expr": 'pl.col("c") > 1'})
        broker.release.set()
        return (check.status_code, check.json()), made.result(WAIT).status_code, broker.ops

    check, made, ops = run_served(table, tmp_path / "cache", test)
    assert check == (200, {"ok": True})
    assert made == 200
    assert ("stats", "filter-check") in ops
    assert ("transform", "filter-check") not in ops
