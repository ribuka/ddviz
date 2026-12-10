"""Tests of the routes of a replacement of a column (Issue #578), with a broker that answers the tasks with the children's code in this process (`InProcessBroker` of `conftest.py`).

The table is saved (``POST /api/transforms/save``) to compare it, every
value, type and column in its order, with polars' ``with_columns`` of the
same expressions over the file.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient
from polars.testing import assert_frame_equal

from ddviewer.server.transforms import Transforms
from ddviewer.shared.tasks import EXPRESSION_CHECK, EXPRESSION_WRITE
from tests.ddviewer.server.conftest import InProcessBroker, run_served, table_state

KEY = {"kind": "key", "keys": [{"left": "n", "right": "k"}]}


@pytest.fixture
def joined(tmp_path: Path) -> str:
    """Write a joined table: ``k`` 0, 3, ..., 15 (Int32) and ``v`` k * 10, with null where k is 6."""
    path = tmp_path / "joined.parquet"
    keys = [0, 3, 6, 9, 12, 15]
    frame = pl.DataFrame({"k": keys, "v": [None if k == 6 else k * 10.0 for k in keys]}, schema={"k": pl.Int32, "v": pl.Float64})
    frame.write_parquet(path)
    return str(path)


def _replace(client: TestClient, column: str, expr: str) -> dict:
    """Replace `column` by `expr` and return the answer, which must be made."""
    made = client.post("/api/transforms/replace", json={"column": column, "expr": expr})
    assert made.status_code == 200, made.json()
    return made.json()


def _saved(client: TestClient, tmp_path: Path, name: str = "saved.parquet") -> pl.DataFrame:
    """Save the table and return the file read."""
    path = tmp_path / name
    saved = client.post("/api/transforms/save", json={"path": str(path)})
    assert saved.status_code == 200, saved.json()
    return pl.read_parquet(path)


def _scan(table: tuple[str, ...]) -> pl.LazyFrame:
    """Return the table's file read by polars alone."""
    return pl.scan_parquet(list(table))


def test_a_column_of_the_file_replaced_is_listed_read_and_saved_as_with_columns(table: tuple[str, ...], tmp_path: Path) -> None:
    """200 with its id and column; the list shows it; the table keeps its columns; the read and the file saved have ``with_columns``'s values and type."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> tuple:
        check = client.post("/api/transforms/replace/check", json={"column": "n", "expr": 'pl.col("n") > 5'})
        made = _replace(client, "n", 'pl.col("n") > 5')
        read = client.post("/api/table/read", json={"seq": 1, "rows": [4, 8], "columns": [0, 1]}).json()
        return check.json(), made, table_state(client), read, _saved(client, tmp_path), broker.ops

    check, made, (listed, columns), read, saved, ops = run_served(table, tmp_path / "cache", test)
    assert check == {"ok": True}
    assert made == {"id": 1, "columns": ["n"]}
    assert listed == {"transforms": [{"id": 1, "kind": "replace", "columns": ["n"], "column": "n", "expr": 'pl.col("n") > 5'}]}
    assert columns == ["n", "x", "s"]
    assert read["cells"][0] == ["False", "False", "True", "True"]
    assert_frame_equal(saved, _scan(table).with_columns(pl.col("n") > 5).collect())
    assert ("transform", EXPRESSION_CHECK) in ops
    assert ("transform", EXPRESSION_WRITE) in ops


def test_the_same_column_replaced_twice_reads_the_first_replacement(table: tuple[str, ...], tmp_path: Path) -> None:
    """The second replacement reads the first's values; the type changes each time."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> pl.DataFrame:
        _replace(client, "x", '(pl.col("x") * 4).cast(pl.Int64)')
        _replace(client, "x", 'pl.col("x").cast(pl.String) + "!"')
        return _saved(client, tmp_path)

    saved = run_served(table, tmp_path / "cache", test)
    expected = _scan(table).with_columns((pl.col("x") * 4).cast(pl.Int64)).with_columns(pl.col("x").cast(pl.String) + "!")
    assert_frame_equal(saved, expected.collect())


def test_a_column_by_expression_replaced_reads_itself_and_stays_unreadable(table: tuple[str, ...], tmp_path: Path) -> None:
    """A column by expression may be read by its own replacement, keeps its place, and is still not readable by other transforms."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> tuple:
        client.post("/api/transforms/expression", json={"expr": 'pl.col("n") * 10', "name": "m"})
        client.post("/api/transforms/expression", json={"expr": 'pl.col("n") + 1', "name": "k"})
        other = client.post("/api/transforms/replace/check", json={"column": "m", "expr": 'pl.col("k")'}).json()
        _replace(client, "m", 'pl.col("m") + pl.col("n")')
        readable = client.get("/api/transforms/columns").json()
        return other, readable, _saved(client, tmp_path)

    other, readable, saved = run_served(table, tmp_path / "cache", test)
    assert other["message"] == '"k" is a column added by an expression or a flag of duplicates and cannot be read.'
    assert readable == {"columns": ["n", "x", "s"]}
    expected = _scan(table).with_columns((pl.col("n") * 10).alias("m"), (pl.col("n") + 1).alias("k")).with_columns(pl.col("m") + pl.col("n"))
    assert_frame_equal(saved, expected.collect(), check_dtypes=False)
    assert saved.columns == ["n", "x", "s", "m", "k"]
    assert saved["m"].to_list() == [i * 11 for i in range(12)]


def test_a_column_of_a_join_replaced_is_with_columns_of_the_expression(table: tuple[str, ...], joined: str, tmp_path: Path) -> None:
    """A join's column is replaced in place, and stays readable."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> tuple:
        client.post("/api/transforms/join/source", json={"path": joined})
        assert client.post("/api/transforms/join", json=KEY).status_code == 200
        before = _saved(client, tmp_path, "before.parquet")
        _replace(client, "v", 'pl.col("v").fill_null(-1.0)')
        return before, _saved(client, tmp_path), client.get("/api/transforms/columns").json()

    before, saved, readable = run_served(table, tmp_path / "cache", test)
    assert_frame_equal(saved, before.lazy().with_columns(pl.col("v").fill_null(-1.0)).collect())
    assert saved["v"].to_list()[:7] == [0.0, -1.0, -1.0, 30.0, -1.0, -1.0, -1.0]
    assert readable == {"columns": ["n", "x", "s", "_joined", "v"]}


def test_a_join_reads_the_replaced_keys(table: tuple[str, ...], joined: str, tmp_path: Path) -> None:
    """A column of the file replaced is still a key of a join, which matches its replaced values."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> tuple:
        _replace(client, "n", 'pl.col("n") * 3')
        client.post("/api/transforms/join/source", json={"path": joined})
        made = client.post("/api/transforms/join", json=KEY)
        return made.json(), _saved(client, tmp_path)

    made, saved = run_served(table, tmp_path / "cache", test)
    assert made == {"id": 2, "columns": ["_joined", "v"], "rows": 12, "matched": 6, "skipped": []}
    assert saved["n"].to_list() == [i * 3 for i in range(12)]
    assert saved["v"].to_list() == [0.0, 30.0, None, 90.0, 120.0, 150.0, *[None] * 6]


@pytest.mark.parametrize(
    ("column", "expr", "message", "placed"),
    [
        ("q", 'pl.lit(1) + pl.col("n")', "Column not found: q", False),
        ("n", 'pl.col("q") + 1', "Column not found: q", True),
        ("n", 'pl.col("n" *', None, True),
        ("n", 'pl.col("n") - "a"', None, False),
    ],
    ids=["no column replaced", "no column read", "syntax", "types"],
)
def test_a_wrong_replacement_is_told_and_refused_leaving_the_table_as_it_was(
    table: tuple[str, ...], tmp_path: Path, column: str, expr: str, message: str | None, placed: bool
) -> None:
    """The check answers ``ok: false`` and the replacement 400, with the same message and place; the list and the table do not change."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> tuple:
        before = table_state(client)
        told = client.post("/api/transforms/replace/check", json={"column": column, "expr": expr}).json()
        made = client.post("/api/transforms/replace", json={"column": column, "expr": expr})
        return before, told, made, table_state(client)

    before, told, made, after = run_served(table, tmp_path / "cache", test)
    assert told["ok"] is False
    if message is not None:
        assert told["message"] == message
    assert (told["start"] is not None) is placed
    assert made.status_code == 400
    assert made.json() == {"detail": told["message"], "start": told["start"], "end": told["end"]}
    assert after == before
    assert not (tmp_path / "cache" / "transforms").exists() or not any((tmp_path / "cache" / "transforms").iterdir())


def test_removing_a_replacement_gives_the_values_before_it(table: tuple[str, ...], tmp_path: Path) -> None:
    """204; the column has the first replacement's values, then the file's; an earlier transform that read the column does not hold the removal."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> tuple:
        client.post("/api/transforms/expression", json={"expr": 'pl.col("n") + 1', "name": "e"})
        _replace(client, "n", 'pl.col("n") * 2')
        _replace(client, "n", 'pl.col("n") * 5')
        second = client.delete("/api/transforms/3").status_code
        once = _saved(client, tmp_path, "once.parquet")
        first = client.delete("/api/transforms/2").status_code
        return second, once, first, _saved(client, tmp_path, "none.parquet"), table_state(client)

    second, once, first, none, (listed, columns) = run_served(table, tmp_path / "cache", test)
    assert (second, first) == (204, 204)
    assert once["n"].to_list() == [i * 2 for i in range(12)]
    assert_frame_equal(none, _scan(table).with_columns((pl.col("n") + 1).alias("e")).collect(), check_dtypes=False)
    assert [t["id"] for t in listed["transforms"]] == [1]
    assert columns == ["n", "x", "s", "e"]
    assert sorted(p.name for p in (tmp_path / "cache" / "transforms").iterdir()) == ["1.parquet"]


@pytest.mark.parametrize(
    ("steps", "removed", "detail"),
    [
        ([("replace", "n", 'pl.col("n") * 2'), ("expression", "e", 'pl.col("n") + 1')], 1, '"e" reads "n". Remove it first.'),
        ([("expression", "m", 'pl.col("n") * 10'), ("replace", "m", 'pl.col("m") + 1')], 1, '"m" is transformed later. Remove that first.'),
        ([("replace", "n", 'pl.col("n") * 2'), ("replace", "n", "pl.col(\"x\") * 2")], 1, '"n" is transformed later. Remove that first.'),
        ([("replace", "n", 'pl.col("n") * 2'), ("replace", "x", 'pl.col("n") + pl.col("x")')], 1, '"x" reads "n". Remove it first.'),
    ],
    ids=["read later", "added column replaced later", "replaced again later", "read by a later replacement"],
)
def test_a_transform_a_later_one_reads_or_replaces_is_removed_after_it(
    table: tuple[str, ...], tmp_path: Path, steps: list[tuple[str, str, str]], removed: int, detail: str
) -> None:
    """409 with what holds it, and the list stays; once the later one is removed, it is removed."""

    def test(client: TestClient, broker: InProcessBroker, transforms: Transforms) -> tuple:
        for kind, column, expr in steps:
            if kind == "replace":
                _replace(client, column, expr)
            else:
                client.post("/api/transforms/expression", json={"expr": expr, "name": column})
        refused = client.delete(f"/api/transforms/{removed}")
        kept = table_state(client)[0]
        later = client.delete(f"/api/transforms/{len(steps)}").status_code
        return refused, kept, later, client.delete(f"/api/transforms/{removed}").status_code

    refused, kept, later, again = run_served(table, tmp_path / "cache", test)
    assert (refused.status_code, refused.json()) == (409, {"detail": detail})
    assert [t["id"] for t in kept["transforms"]] == [1, 2]
    assert (later, again) == (204, 204)
