"""The flag columns of the input: make, use and remove them (`ddviz.server.source.Source.create_flag`, Issue #387)."""

from __future__ import annotations

import asyncio
import io
import math
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date
from pathlib import Path

import polars as pl
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from ddviz.server.settings import CacheSettings
from ddviz.server.source import Source
from ddviz.shared.missing import MISSING
from tests.server.test_source_columns import (
    first_table_page,
    plot_body,
    table_values,
    write_parquet_file,
)

XY = {"x": ["x"], "y": ["y"]}
#: The columns of the input, with ``source`` and ``filename`` of its 2 files.
COLUMNS = ["x", "y", "t", "n", "label", "day", "t_ge_10", "source", "filename"]
#: The flag of ``t`` by ``ge`` and 10, named apart from the input's ``t_ge_10``.
FLAG = "t_ge_10_2"
#: Its values in the order of the rows: null and NaN take null, ±inf compare.
FLAG_VALUES = ["< 10", ">= 10", ">= 10", None, None, ">= 10", "< 10"]


def _file(xs: list[float], ts: list[float | None], ns: list[int | None]) -> pl.DataFrame:
    """Return a file of the input."""
    count = len(xs)
    return pl.DataFrame(
        {
            "x": xs,
            "y": xs,
            "t": ts,
            "n": ns,
            "label": ["p" if i % 2 else "q" for i in range(count)],
            "day": [date(2026, 1, 1 + i) for i in range(count)],
            "t_ge_10": ["s"] * count,
        },
        schema_overrides={"x": pl.Float64, "y": pl.Float64, "t": pl.Float64, "n": pl.Int64},
    )


@pytest.fixture
def data(tmp_path: Path) -> Path:
    """Return a folder of 2 files, 7 rows: ``t`` with null, NaN and ±inf."""
    root = tmp_path / "data"
    write_parquet_file(root / "a.parquet", _file([0, 1, 2, 3], [5.0, 10.0, 15.0, None], [5, 10, 15, None]))
    write_parquet_file(root / "b.parquet", _file([4, 5, 6], [math.nan, math.inf, -math.inf], [1, 2, 3]))
    return root


@pytest.fixture
def joined(tmp_path: Path) -> Path:
    """Return a table of 7 rows to join by rows: a number ``w`` and a column named like a flag."""
    return write_parquet_file(
        tmp_path / "right.parquet",
        pl.DataFrame({"w": [float(i) for i in range(7)], "t_lt_0": [f"r{i}" for i in range(7)]}),
    )


def _create(client: TestClient, column: str, op: str, value: object) -> str:
    """Make a flag and return its name."""
    response = client.post("/api/flags", json={"column": column, "op": op, "value": value})
    assert response.status_code == 200, response.text
    return response.json()["name"]


def _names(client: TestClient) -> list[str]:
    return [c["name"] for c in client.get("/api/schema").json()]


def _listed(client: TestClient) -> dict[str, dict]:
    """Return the columns of ``/api/columns`` by name."""
    return {c["name"]: c for c in client.get("/api/columns").json()["columns"]}


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        ({"column": "none", "op": "ge", "value": 10}, "列がありません：none"),
        ({"column": "label", "op": "ge", "value": 10}, "数値の列ではありません：label"),
        ({"column": "day", "op": "ge", "value": 10}, "数値の列ではありません：day"),
        ({"column": "t_ge_10", "op": "ge", "value": 10}, "数値の列ではありません：t_ge_10"),
        ({"column": FLAG, "op": "ge", "value": 10}, f"数値の列ではありません：{FLAG}"),
        ({"column": "t", "op": "eq", "value": 10}, "知らない演算子です：eq"),
        ({"column": "t", "op": "ge", "value": True}, "値は有限な数にしてください"),
        ({"column": "t", "op": "ge", "value": "10"}, "値は有限な数にしてください"),
        ({"column": "t", "op": "ge", "value": None}, "値は有限な数にしてください"),
        ('{"column": "t", "op": "ge", "value": NaN}', "値は有限な数にしてください"),
        ('{"column": "t", "op": "ge", "value": Infinity}', "値は有限な数にしてください"),
        ({"column": "t", "op": "ge", "value": 10**400}, "値は有限な数にしてください"),
        ({"column": "t", "op": "ge", "value": 10.0}, f"同じフラグがあります：{FLAG}"),
    ],
    ids=[
        "no-column", "categorical", "temporal", "text", "flag", "op", "bool", "text-value", "null", "nan", "inf",
        "huge", "same",
    ],
)
def test_a_flag_that_cannot_be_made_is_refused(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path, body: dict | str, detail: str
) -> None:
    """A column the input lacks or that is not a number, an unknown operator, a threshold that is no finite number and a flag of the same definition are refused, and nothing changes.

    NaN and the infinities go as the text Python's JSON writes for them.
    """
    with serve([data]) as client:
        assert _create(client, "t", "ge", 10) == FLAG
        before = _names(client)
        if isinstance(body, str):
            headers = {"Content-Type": "application/json"}
            response = client.post("/api/flags", content=body, headers=headers)
        else:
            response = client.post("/api/flags", json=body)

        assert response.status_code == 400
        assert response.json()["detail"] == detail
        assert _names(client) == before == [*COLUMNS, FLAG]


def test_only_a_flag_column_is_removed(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """A column that is no flag is not removed; a flag removed leaves the list, and made again takes its name back."""
    with serve([data]) as client:
        for name in ("x", "t_ge_10", "none"):
            response = client.post("/api/flags/delete", json={"name": name})
            assert response.status_code == 400
            assert response.json()["detail"] == f"フラグ列ではありません：{name}"
        assert _names(client) == COLUMNS
        assert _create(client, "t", "ge", 10) == FLAG
        removed = client.post("/api/flags/delete", json={"name": FLAG})
        assert removed.status_code == 200
        assert removed.json() == {}
        assert _names(client) == COLUMNS
        assert _create(client, "t", "ge", 10) == FLAG


def _source_converting(tmp_path: Path) -> Source:
    """Return a source of a numeric column ``t`` whose plot pool converts."""
    source = Source([str(tmp_path / "a.parquet")], False, tmp_path / "cache", tmp_path / "index", CacheSettings, None)
    source._schema = [
        {"name": "t", "dtype": "Float64", "numeric": True, "temporal": None, "joined": False, "flag": False}
    ]
    source.converting = True
    return source


def test_a_flag_waits_for_a_conversion(tmp_path: Path) -> None:
    """While the plot pool converts, a flag is neither made nor removed (409 ``converting``)."""
    source = _source_converting(tmp_path)
    for call in (source.create_flag("t", "ge", 10), source.delete_flag("t_ge_10")):
        with pytest.raises(HTTPException) as caught:
            asyncio.run(call)
        assert (caught.value.status_code, caught.value.detail) == (409, "converting")
    assert source.flags == []


def test_flags_come_last_and_a_join_names_around_them(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path, joined: Path
) -> None:
    """A clash takes ``_2``; the flags follow the input's and the joined columns in the order made; a join after names a column like a flag ``_joined``; a joined number takes a flag too."""
    with serve([data]) as client:
        assert _create(client, "t", "ge", 10) == FLAG
        assert _create(client, "n", "lt", 0) == "n_lt_0"
        assert client.post("/api/join/source", json={"paths": [str(joined)]}).status_code == 200
        answer = client.post("/api/join", json={"kind": "rows"})
        assert answer.status_code == 200, answer.text
        assert answer.json()["added"] == ["w", "t_lt_0"]
        assert _create(client, "t", "lt", 0) == "t_lt_0_2"
        assert _create(client, "w", "ge", 1) == "w_ge_1"
        schema = client.get("/api/schema").json()
        added = ["w", "t_lt_0"]
        flags = [FLAG, "n_lt_0", "t_lt_0_2", "w_ge_1"]
        assert [c["name"] for c in schema] == COLUMNS + added + flags
        assert [c["joined"] for c in schema] == [False] * len(COLUMNS) + [True] * 2 + [False] * 4
        assert [c["flag"] for c in schema] == [False] * (len(COLUMNS) + 2) + [True] * 4
        for column in schema[-4:]:
            assert {k: column[k] for k in ("dtype", "numeric", "temporal")} == {
                "dtype": "String",
                "numeric": False,
                "temporal": None,
            }
        listed = client.get("/api/columns", params={"kind": "categorical"}).json()
        assert [c["name"] for c in listed["columns"]][-4:] == flags
        assert listed["flags"]["w_ge_1"] == {"column": "w", "op": "ge", "value": 1.0}
        meta = plot_body(client, {**XY, "color": "w_ge_1"})["meta"]
        assert meta["series"] == ["< 1", ">= 1"]


def _read(data: Path) -> pl.DataFrame:
    """Return the input's rows with the flag computed apart."""
    frame = pl.concat([pl.read_parquet(p) for p in sorted(data.glob("*.parquet"))])
    t = pl.col("t")
    flag = (
        pl.when(t.is_null() | t.is_nan())
        .then(pl.lit(None, dtype=pl.String))
        .when(t >= 10)
        .then(pl.lit(">= 10"))
        .otherwise(pl.lit("< 10"))
    )
    return frame.with_columns(flag.alias(FLAG))


def _save(client: TestClient, task: int, file_format: str) -> pl.DataFrame:
    """Save every column of a plot's drawn rows and read the file back."""
    request = {"format": file_format, "rows": "drawn", "columns": "all", "export": "t"}
    written = client.post(f"/api/plot-data/{task}", json=request)
    assert written.status_code == 200, written.text
    content = client.get(f"/api/plot-data/file/{written.json()['file']}").content
    if file_format == "csv":
        return pl.read_csv(io.BytesIO(content), infer_schema=False)
    return pl.read_parquet(io.BytesIO(content))


def _check_uses(client: TestClient, expected: pl.DataFrame) -> None:
    """Check the flag on Color, in a filter, in the selection's table and in the saved files."""
    shown = plot_body(client, {**XY, "color": FLAG}, show_null_rows={"color": True})["meta"]
    assert shown["series"] == ["< 10", ">= 10", MISSING]
    meta = plot_body(client, {**XY, "color": FLAG}, show_null_rows={"color": False})["meta"]
    assert meta["series"] == ["< 10", ">= 10"]
    assert meta["rows"] == 5
    task = plot_body(client, XY)["meta"]["task"]
    values = table_values(first_table_page(client, task))
    assert values[FLAG] == FLAG_VALUES
    for file_format in ("parquet", "csv"):
        saved = _save(client, task, file_format)
        assert saved.columns[-1] == FLAG
        assert saved[FLAG].to_list() == expected[FLAG].to_list() == FLAG_VALUES
    filtered = plot_body(client, XY, filters=[{"column": FLAG, "levels": [">= 10"]}])["meta"]
    assert filtered["rows"] == 3
    summary = client.get("/api/summary", params={"column": FLAG}).json()
    assert dict(map(tuple, summary["levels"])) == {"< 10": 2, ">= 10": 3}
    found = client.get("/api/filter-levels", params={"column": FLAG}).json()
    assert [level for level, _ in found["levels"]] == ["< 10", ">= 10"]


def test_a_flag_is_used_as_any_column_and_its_parts_come_back(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """The flag plots on Color, filters, shows in the table and is saved; its count is the cut column's until converted, then its own; its parts removed are written again."""
    expected = _read(data)
    with serve([data]) as client:
        assert _create(client, "t", "ge", 10) == FLAG
        listed = _listed(client)
        # An estimate first: the non-null values of ``t``.
        assert listed[FLAG]["nonnull"] == listed["t"]["nonnull"]
        _check_uses(client, expected)
        assert _listed(client)[FLAG]["nonnull"] == 5
        for part in (tmp_path / "cache").rglob("c*.parquet"):
            part.unlink()
        _check_uses(client, expected)
        kinds = client.post("/api/column-kinds", json={"names": [FLAG, "t"]}).json()
        assert kinds == {FLAG: "categorical", "t": "numeric"}
        saved = client.post("/api/draw-file", json={"settings": {}, "columns": [FLAG]})
        assert saved.status_code == 200, saved.text
        content = saved.json()
        assert content["source"]["flags"] == [{"column": "t", "op": "ge", "value": 10.0, "name": FLAG}]
        assert content["columns"] == {FLAG: "categorical"}


def test_minus_zero_is_a_threshold_of_its_own(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """-0.0 is written ``-0`` as Python's repr writes it: a flag apart from that of 0, cutting the rows alike."""
    with serve([data]) as client:
        headers = {"Content-Type": "application/json"}
        body = '{"column": "t", "op": "ge", "value": -0.0}'
        response = client.post("/api/flags", content=body, headers=headers)
        assert response.json() == {"name": "t_ge_-0"}
        assert _create(client, "t", "ge", 0) == "t_ge_0"
        meta = plot_body(client, {**XY, "color": "t_ge_-0"}, show_null_rows={"color": False})["meta"]
        assert meta["series"] == ["< -0", ">= -0"]
        saved = client.post("/api/draw-file", json={"settings": {}, "columns": ["t_ge_-0"]})
        assert '"value":-0.0' in saved.text.replace(" ", "")
