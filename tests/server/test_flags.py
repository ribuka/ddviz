"""The flag columns of the input: make, use and remove them (`ddviz.server.source.Source.create_flag`, Issue #387, #403)."""

from __future__ import annotations

import asyncio
import io
import json
import math
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date, datetime
from pathlib import Path

import polars as pl
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from ddviz.server.flags import (
    SAME_EXPRESSION,
    AnyFlag,
    DuplicateFlag,
    ExpressionFlag,
    FilterFlag,
    Flag,
    SelectionFlag,
)
from ddviz.server.settings import CacheSettings
from ddviz.server.source import Source
from ddviz.shared.flagexpr import (
    KEYWORDS,
    METHODS,
    NAMESPACES,
    PL_FUNCTIONS,
    PL_TYPES,
)
from ddviz.shared.missing import MISSING
from ddviz.shared.scatter import Filter
from tests.server.test_source_columns import (
    plot_body,
    selected_table,
    shown,
    table_values,
    wait_shares,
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


#: A flag refused: the body (a text as Python's JSON writes NaN and the infinities) and the reason, after the flag `FLAG` is made.
REFUSED = [
    ({"column": "none", "op": "ge", "value": 10}, "Column not in the data: none"),
    ({"column": "label", "op": "ge", "value": 10}, "Operator not for this column: ge"),
    ({"column": "day", "op": "eq", "value": "x"}, "Operator not for this column: eq"),
    ({"column": "t_ge_10", "op": "between", "value": [1, 2]}, "Operator not for this column: between"),
    ({"column": FLAG, "op": "eq", "value": "x"}, f"Not for flag columns: {FLAG}"),
    ({"column": "t", "op": "contains", "value": "1"}, "Operator not for this column: contains"),
    ({"column": "t", "op": "in", "value": 10}, "Unknown operator: in"),
    ({"column": "t", "op": "ge", "value": True}, "Make the value a finite number"),
    ({"column": "t", "op": "ge", "value": "10"}, "Make the value a finite number"),
    ({"column": "t", "op": "ge", "value": None}, "Make the value a finite number"),
    ('{"column": "t", "op": "ge", "value": NaN}', "Make the value a finite number"),
    ('{"column": "t", "op": "ge", "value": Infinity}', "Make the value a finite number"),
    ({"column": "t", "op": "ge", "value": 10**400}, "Make the value a finite number"),
    ({"column": "t", "op": "ge", "value": 10.0}, f"The same flag already exists: {FLAG}"),
    ({"column": "t", "op": "between", "value": 1}, "Make the range [lower, upper]"),
    ({"column": "t", "op": "between", "value": [1]}, "Make the range [lower, upper]"),
    ({"column": "t", "op": "between", "value": [3, 1]}, "Make the range [lower, upper]"),
    ({"column": "t", "op": "between", "value": [1, "2"]}, "Make the range [lower, upper]"),
    ('{"column": "t", "op": "between", "value": [1, Infinity]}', "Make the range [lower, upper]"),
    ({"column": "label", "op": "eq", "value": 1}, "Make the value a string"),
    ({"column": "label", "op": "contains", "value": "  "}, "Enter the text to contain"),
    ({"column": "label", "op": "contains", "value": None}, "Enter the text to contain"),
    ({"column": "t", "op": "ge", "value": 1, "labels": ["a"]}, "Make the value labels two strings"),
    ({"column": "t", "op": "ge", "value": 1, "labels": "a"}, "Make the value labels two strings"),
    ({"column": "t", "op": "ge", "value": 1, "labels": ["a", 1]}, "Make the value labels two strings"),
    ({"column": "t", "op": "ge", "value": 1, "labels": ["a", " "]}, "Enter the value labels"),
    ({"column": "t", "op": "ge", "value": 1, "labels": [" a", "a "]}, "Make the two value labels different"),
    ({"column": "t", "op": "ge", "value": 1, "name": "x"}, "Column name already exists: x"),
    ({"column": "t", "op": "ge", "value": 1, "name": FLAG}, f"Column name already exists: {FLAG}"),
    ({"column": "t", "op": "ge", "value": 1, "name": "\0a"}, "Not a usable column name: \0a"),
]


def test_a_flag_that_cannot_be_made_is_refused(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A column the input lacks, a flag column, an operator unknown or of another kind of column, a value of the wrong shape, values blank or alike, a name taken or starting with NUL and a flag of the same definition are refused, and nothing changes.

    NaN and the infinities go as the text Python's JSON writes for them.
    """
    with serve([data]) as client:
        assert _create(client, "t", "ge", 10) == FLAG
        for body, detail in REFUSED:
            if isinstance(body, str):
                headers = {"Content-Type": "application/json"}
                response = client.post("/api/flags", content=body, headers=headers)
            else:
                response = client.post("/api/flags", json=body)
            assert (response.status_code, response.json()["detail"]) == (400, detail), body
            assert _names(client) == [*COLUMNS, FLAG], body


def test_only_a_flag_column_is_removed(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """A column that is no flag is not removed; a flag removed leaves the list, and made again takes its name back."""
    with serve([data]) as client:
        for name in ("x", "t_ge_10", "none"):
            response = client.post("/api/flags/delete", json={"name": name})
            assert response.status_code == 400
            assert response.json()["detail"] == f"Not a flag column: {name}"
        assert _names(client) == COLUMNS
        assert _create(client, "t", "ge", 10) == FLAG
        removed = client.post("/api/flags/delete", json={"name": FLAG})
        assert removed.status_code == 200
        assert removed.json() == {}
        assert _names(client) == COLUMNS
        assert _create(client, "t", "ge", 10) == FLAG


def _source_converting(tmp_path: Path) -> Source:
    """Return a source of a numeric column ``t`` whose plot pool converts."""
    source = Source([str(tmp_path / "a.parquet")], False, tmp_path / "cache", tmp_path / "index", CacheSettings, None, tmp_path / "types")
    source._schema = [
        {"name": "t", "dtype": "Float64", "numeric": True, "temporal": None, "joined": False, "flag": False}
    ]
    source.converting = True
    return source


def test_a_flag_waits_for_a_conversion(tmp_path: Path) -> None:
    """While the plot pool converts, a flag is neither made nor removed (409 ``converting``)."""
    source = _source_converting(tmp_path)
    for call in (source.create_flag("t", "ge", 10, None, None), source.delete_flag("t_ge_10")):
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
        assert listed["flags"]["w_ge_1"] == {
            "kind": "condition",
            "column": "w",
            "op": "ge",
            "value": 1.0,
            "labels": [">= 1", "< 1"],
        }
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
    request = {"format": file_format, "rows": "drawn", "columns": "all", "filters": [], "export": "t"}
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
    values = table_values(selected_table(client, task))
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


def test_a_flag_is_used_as_any_column(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """The flag plots on Color, filters, shows in the table and is saved; its count is the cut column's until converted, then its own."""
    expected = _read(data)
    with serve([data]) as client:
        assert _create(client, "t", "ge", 10) == FLAG
        listed = wait_shares(client)
        # An estimate first: the non-null values of ``t``.
        assert listed[FLAG]["nonnull"] == listed["t"]["nonnull"]
        _check_uses(client, expected)
        assert _listed(client)[FLAG]["nonnull"] == 5


def test_the_parts_of_a_flag_come_back_and_it_is_saved_in_the_drawing_settings(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """The parts of the flag written when it is first used, removed, are written again for every use; its kind is categorical and the file of the drawing settings holds its definition."""
    expected = _read(data)
    with serve([data]) as client:
        assert _create(client, "t", "ge", 10) == FLAG
        plot_body(client, {**XY, "color": FLAG})
        for part in (tmp_path / "cache").rglob("c*.parquet"):
            part.unlink()
        _check_uses(client, expected)
        kinds = client.post("/api/column-kinds", json={"names": [FLAG, "t"]}).json()
        assert kinds == {FLAG: "categorical", "t": "numeric"}
        saved = client.post("/api/draw-file", json={"settings": {}, "columns": [FLAG]})
        assert saved.status_code == 200, saved.text
        content = saved.json()
        assert content["source"]["flags"] == [
            {"kind": "condition", "column": "t", "op": "ge", "value": 10.0, "labels": [">= 10", "< 10"], "name": FLAG}
        ]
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


# ---- other columns, ranges, values and names (Issue #403) ----


def _series(client: TestClient, name: str) -> list[str]:
    return plot_body(client, {**XY, "color": name}, show_null_rows={"color": False})["meta"]["series"]


def test_flags_of_a_date_a_text_and_a_range(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """A date column takes a range of its milliseconds, a categorical one a value or keywords, a number a range; each plots and shows in the table."""
    day = 86_400_000
    jan3 = 20_456 * day  # 2026-01-03
    dates = "day_between_2026-01-03_2026-01-04"
    inside, outside = "in [2026-01-03, 2026-01-04]", "not in [2026-01-03, 2026-01-04]"
    with serve([data]) as client:
        assert _create(client, "day", "between", [jan3, jan3 + day]) == dates
        assert _series(client, dates) == [inside, outside]
        assert _create(client, "label", "eq", "p") == "label_eq_p"
        assert _series(client, "label_eq_p") == ["!= p", "= p"]
        assert _create(client, "label", "contains", "Q") == "label_contains_Q"
        assert _series(client, "label_contains_Q") == ["contains Q", "not contains Q"]
        assert _create(client, "n", "between", [5, 10]) == "n_between_5_10"
        meta = plot_body(client, {**XY, "color": "n_between_5_10"}, show_null_rows={"color": True})["meta"]
        assert meta["series"] == ["in [5, 10]", "not in [5, 10]", MISSING]
        task = plot_body(client, XY)["meta"]["task"]
        values = table_values(selected_table(client, task))
        assert values["label_eq_p"] == ["!= p", "= p", "!= p", "= p", "!= p", "= p", "!= p"]
        assert values[dates][:4] == [outside, outside, inside, inside]


def test_the_values_and_the_name_given(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """Values given are taken without white space at either end, a name as given; a blank name takes the default; the same condition with other values is another flag; the file keeps them."""
    with serve([data]) as client:
        body = {"column": "t", "op": "ge", "value": 10, "labels": [" hot ", "cold"], "name": "heat"}
        assert client.post("/api/flags", json=body).json() == {"name": "heat"}
        assert _series(client, "heat") == ["cold", "hot"]
        again = client.post("/api/flags", json={**body, "name": "heat2"})
        assert again.json()["detail"] == "The same flag already exists: heat"
        assert _create(client, "t", "ge", 10) == FLAG
        blank = client.post("/api/flags", json={"column": "t", "op": "lt", "value": 10, "name": "  "})
        assert blank.json() == {"name": "t_lt_10"}
        flags = client.get("/api/columns").json()["flags"]
        assert flags["heat"] == {"kind": "condition", "column": "t", "op": "ge", "value": 10.0, "labels": ["hot", "cold"]}
        saved = client.post("/api/draw-file", json={"settings": {}, "columns": ["heat"]}).json()
        assert saved["source"]["flags"][0] == {
            "kind": "condition",
            "column": "t",
            "op": "ge",
            "value": 10.0,
            "labels": ["hot", "cold"],
            "name": "heat",
        }


def test_a_default_name_with_white_space_comes_back_alike(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """The default name of a text ending in a space keeps it; sent back as the file of the drawing settings sends it, the flag takes the same name."""
    with serve([data]) as client:
        made = _create(client, "label", "eq", "p ")
        assert made == "label_eq_p "
        saved = client.post("/api/draw-file", json={"settings": {}, "columns": [made]}).json()["source"]["flags"][0]
        assert client.post("/api/flags/delete", json={"name": made}).status_code == 200
        again = {k: saved[k] for k in ("column", "op", "value", "labels", "name")}
        assert client.post("/api/flags", json=again).json() == {"name": "label_eq_p "}


# ---- flags by expression (Issue #404) ----

HEAT = 'pl.when((pl.col("t") > 10) & (pl.col("label") == "p")).then(pl.lit("hot")).otherwise(pl.lit("cold"))'


def _check(client: TestClient, expr: str, name: str = "f") -> dict:
    response = client.post("/api/flags/check", json={"expr": expr, "name": name})
    assert response.status_code == 200, response.text
    return response.json()


#: An expression checked: the expression, the name and the answer, after the flag `FLAG` is made.
CHECKED = [
    (HEAT, "heat", {"ok": True, "name": "heat"}),
    (HEAT, " heat ", {"ok": True, "name": " heat "}),
    (
        'pl.col("t").mean()',
        "m",
        {
            "ok": False,
            "message": ".mean is not allowed (it reads other rows)",
            "start": {"line": 1, "column": 12},
            "end": {"line": 1, "column": 16},
        },
    ),
    (
        '(pl.col("t") > 1).alias("x")',
        "x",
        {"ok": False, "message": "Write the column name in Name", "start": {"line": 1, "column": 18}, "end": {"line": 1, "column": 23}},
    ),
    ('(pl.col("t") > 1)', "x", {"ok": False, "message": "Column name x already exists. Write another name in Name", "start": None, "end": None}),
    ('(pl.col("t") > 1)', " ", {"ok": False, "message": "Write a column name in Name", "start": None, "end": None}),
    ('(pl.col("t") > 1)', "\0x", {"ok": False, "message": "This name cannot be a column name: \0x", "start": None, "end": None}),
    (
        '(pl.col("none") > 1)',
        "f",
        {"ok": False, "message": "Column not in the data: none", "start": {"line": 1, "column": 1}, "end": {"line": 1, "column": 15}},
    ),
    (
        '(pl.col("lable") == "p")',
        "f",
        {
            "ok": False,
            "message": 'Column not in the data: lable (did you mean "label"?)',
            "start": {"line": 1, "column": 1},
            "end": {"line": 1, "column": 16},
        },
    ),
    (
        '(pl.col("t_ge_10_2") == "a")',
        "f",
        {
            "ok": False,
            "message": "Flag column t_ge_10_2 cannot be read in an expression. Write it with the original columns",
            "start": {"line": 1, "column": 1},
            "end": {"line": 1, "column": 20},
        },
    ),
]


def test_an_expression_is_checked_with_its_place(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """The check tells the name it would take, kept as written, or what is wrong and where (a name's without a place); nothing is made."""
    with serve([data]) as client:
        assert _create(client, "t", "ge", 10) == FLAG
        for expr, name, answer in CHECKED:
            assert _check(client, expr, name) == answer, expr
            assert _names(client) == [*COLUMNS, FLAG], expr


def test_the_types_of_an_expression_are_checked_in_the_child(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """An expression of the wrong types is told with polars' message after ``Types do not match (polars): ``, without a place; a date compares with ``pl.date``."""
    with serve([data]) as client:
        found = _check(client, '(pl.col("day") >= "2026-01-02")')
        assert found["ok"] is False
        assert found["message"].startswith("Types do not match (polars): ")
        assert "cannot compare" in found["message"]
        assert (found["start"], found["end"]) == (None, None)
        assert _check(client, '(pl.col("day") >= pl.date(2026, 1, 2))') == {"ok": True, "name": "f"}


def _heat(data: Path) -> list[str | None]:
    """Return the values of `HEAT` computed apart, NaN taken for null."""
    frame = pl.concat([pl.read_parquet(p) for p in sorted(data.glob("*.parquet"))])
    t = pl.col("t").fill_nan(None)
    heat = pl.when((t > 10) & (pl.col("label") == "p")).then(pl.lit("hot")).otherwise(pl.lit("cold"))
    return frame.select(heat)["literal"].to_list()


def test_a_flag_by_expression_is_made_used_saved_and_removed(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """Made, its parts are written at once; it plots, shows in the table, is listed with its expression and kept in the file; its parts removed are written again; removed, it leaves the list."""
    expected = _heat(data)
    with serve([data]) as client:
        response = client.post("/api/flags/expression", json={"expr": HEAT, "name": "heat"})
        assert response.json() == {"name": "heat"}
        listed = wait_shares(client)
        assert listed["heat"]["flag"] is True
        assert listed["heat"]["nonnull"] == 7
        assert client.get("/api/columns").json()["flags"]["heat"] == {"kind": "expression", "expr": HEAT}
        assert _series(client, "heat") == sorted(set(expected))
        task = plot_body(client, XY)["meta"]["task"]
        assert table_values(selected_table(client, task))["heat"] == expected
        for part in (tmp_path / "cache").rglob("c*.parquet"):
            part.unlink()
        assert _series(client, "heat") == sorted(set(expected))
        again = client.post("/api/flags/expression", json={"expr": f"  {HEAT}\n", "name": "heat2"})
        assert again.json()["detail"] == f"{SAME_EXPRESSION}heat"
        saved = client.post("/api/draw-file", json={"settings": {}, "columns": ["heat"]}).json()
        assert saved["source"]["flags"] == [{"kind": "expression", "expr": HEAT, "name": "heat"}]
        assert client.post("/api/flags/delete", json={"name": "heat"}).status_code == 200
        assert _names(client) == COLUMNS


@pytest.mark.parametrize(
    ("expr", "detail"),
    [
        ('(pl.col("t_ge_10").cast(pl.Int64) > 0)', "conversion from `str` to `i64` failed"),
        ('pl.col("t").mean()', ".mean is not allowed (it reads other rows)"),
        ('(pl.col("day") >= "x")', "cannot compare"),
    ],
    ids=["value", "allow-list", "types"],
)
def test_an_expression_that_cannot_make_a_flag_is_refused(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path, expr: str, detail: str
) -> None:
    """An expression refused by its text, its types or a value it fails on makes no flag (400)."""
    with serve([data]) as client:
        response = client.post("/api/flags/expression", json={"expr": expr, "name": "f"})
        assert response.status_code == 400
        assert detail in response.json()["detail"]
        assert _names(client) == COLUMNS


def test_a_flag_by_expression_waits_for_a_conversion(tmp_path: Path) -> None:
    """While the plot pool converts, a flag by expression is not made (409 ``converting``)."""
    source = _source_converting(tmp_path)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(source.create_expression_flag('(pl.col("t") > 1)', "f"))
    assert (caught.value.status_code, caught.value.detail) == (409, "converting")
    assert source.flags == []


def test_the_allow_list_is_listed_as_it_is_checked(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """``GET /api/flags/allowed`` lists the allow list by kind, each item with what it does, and what may not be written; the names listed are those the check lets through (Issue #414)."""
    with serve([data]) as client:
        found = client.get("/api/flags/allowed").json()
    titles = ["pl functions", "Types", "Operators", "Methods", ".str methods", ".list methods", ".struct methods", ".dt methods", "Keyword arguments"]
    assert [group["title"] for group in found["groups"]] == titles
    listed = {group["title"]: [item["name"] for item in group["items"]] for group in found["groups"]}
    assert all(item["text"] for group in found["groups"] for item in group["items"])
    functions = {n.removeprefix("pl.") for n in listed["pl functions"]}
    assert (functions, {n.removeprefix("pl.") for n in listed["Types"]}) == (PL_FUNCTIONS, PL_TYPES)
    assert {n.removeprefix(".") for n in listed["Methods"]} == METHODS
    assert {n.removeprefix(".str.") for n in listed[".str methods"]} == NAMESPACES["str"]
    assert {n.removeprefix(".list.") for n in listed[".list methods"]} == NAMESPACES["list"] == {"get", "first", "last", "len"}
    assert {n.removeprefix(".struct.") for n in listed[".struct methods"]} == NAMESPACES["struct"] == {"field"}
    assert {"split", "splitn"} <= NAMESPACES["str"]
    assert {n.removeprefix(".dt.") for n in listed[".dt methods"]} == NAMESPACES["dt"]
    assert {n.removesuffix("=") for n in listed["Keyword arguments"]} == KEYWORDS
    assert set(listed["Operators"]) == {"==", "!=", "<", "<=", ">", ">=", "&", "|", "^", "~", "+", "-", "*", "/", "//", "%", "**"}
    assert len(found["refused"]) == 10
    assert all(set(row) == {"names", "reason", "instead"} and all(row.values()) for row in found["refused"])
    assert "mean" in found["refused"][0]["names"]
    assert "over" in found["refused"][1]["names"]
    assert "rolling_*" in found["refused"][1]["names"]


# ---- the type of a flag by expression (Issue #534) ----


@pytest.fixture
def typed(tmp_path: Path) -> Path:
    """Return a folder of 2 files, 5 rows: an Int64 ``a`` and a Datetime ``t``, with nulls."""
    root = tmp_path / "typed"
    schema = {"a": pl.Int64, "t": pl.Datetime("us")}
    files = [
        {"a": [1, None, 3], "t": [datetime(2026, 3, 31, 12), None, datetime(2026, 11, 2)]},  # noqa: DTZ001 - a column without a zone
        {"a": [-4, 5], "t": [datetime(2026, 12, 31, 23, 59), datetime(2026, 5, 5)]},  # noqa: DTZ001
    ]
    for name, values in zip(("a.parquet", "b.parquet"), files, strict=True):
        write_parquet_file(root / name, pl.DataFrame(values, schema=schema))
    return root


# A number, a temporal and a string flag by expression, and the input's column
# of the type it keeps; None for a string. Every type is checked in the child:
# `tests/compute/test_flag_expression.py::TYPED`.
TYPED = {"f_number": ('pl.col("a") * 2', "a"), "f_time": ('pl.col("t").dt.offset_by("1d")', "t"), "f_text": ('(pl.col("a") > 2)', None)}
TYPE_KEYS = ("dtype", "numeric", "temporal", "joined", "flag")


def test_a_flag_by_expression_is_listed_of_the_type_it_keeps(
    serve: Callable[..., AbstractContextManager[TestClient]], typed: Path
) -> None:
    """A flag of a number or temporal result is listed as a column of the input of its type (Int64 numbers, datetimes), a flag still; any other as a string (Issue #534).

    The type of each kind of expression is that of the child's task:
    `tests/compute/test_flag_expression.py::test_a_number_or_a_time_keeps_its_type_and_the_check_tells_it`.
    """
    with serve([typed]) as client:
        for name, (expr, _) in TYPED.items():
            response = client.post("/api/flags/expression", json={"expr": expr, "name": name})
            assert response.status_code == 200, response.text
        listed = _listed(client)
        string = {"dtype": "String", "numeric": False, "temporal": None, "joined": False, "flag": True}
        for name, (_, column) in TYPED.items():
            found = {k: listed[name][k] for k in TYPE_KEYS}
            expected = string if column is None else {**{k: listed[column][k] for k in TYPE_KEYS}, "flag": True}
            assert found == expected, name
        assert {k: listed["f_number"][k] for k in TYPE_KEYS[:3]} == {"dtype": "Int64", "numeric": True, "temporal": None}
        assert listed["f_time"]["temporal"] == "datetime"


def test_the_numbers_of_a_flag_by_expression_show_in_the_table(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """The table shows a flag of a number result as numbers, its floats' NaN taken for null, inf kept (Issue #534)."""
    with serve([data]) as client:
        for expr, name in (('pl.col("n") * 2', "n2"), ('pl.col("t") / 2', "t2")):
            response = client.post("/api/flags/expression", json={"expr": expr, "name": name})
            assert response.status_code == 200, response.text
        values = table_values(selected_table(client, plot_body(client, XY)["meta"]["task"]))
        assert values["n2"] == shown([10, 20, 30, None, 2, 4, 6])
        # inf as the input's float column shows it; NaN is null.
        assert values["t2"] == [*shown([2.5, 5.0, 7.5, None, None]), *values["t"][5:]]


def renamed(body: dict, names: dict[str, str]) -> dict:
    """Return a response body without its task number and times, the flags' names (in labels too) as the columns they copy."""
    text = json.dumps(body)
    for flag, column in names.items():
        text = text.replace(flag, column)
    found = json.loads(text)
    found["meta"] = {k: v for k, v in found["meta"].items() if k != "task" and not k.endswith("_seconds")}
    return found


def drawn_and_hovered(client: TestClient, given: dict) -> dict:
    """Draw ``given["encoding"]`` with the rest of `given`; return the body with the hover at the middle of the first panel."""
    body = plot_body(client, **given)
    at = {"task": body["meta"]["task"], "panel": 0, "fx": 0.5, "fy": 0.5, "sx": 1, "sy": 1}
    return {**body, "hover": client.get("/api/hover", params=at).json()}


#: Flags by expression that copy a column of `data`, of its type: an Int64 and a Date.
COPIES = {"n_copy": ('pl.col("n") + 0', "n"), "day_copy": ('pl.col("day").dt.offset_by("0d")', "day")}
#: Encodings drawn with a column of `data` and with its copy, with options of the request (Issue #534).
ROLES = [
    ({**XY, "color": "n"}, {}),
    ({**XY, "color": "n"}, {"color_bins": {"n": 3, "by": "rows"}}),
    ({**XY, "color": "day"}, {}),
    ({**XY, "symbol": "n"}, {}),
    ({**XY, "col": "n"}, {}),
    ({**XY, "wrap": "day"}, {}),
    ({"x": ["n"], "y": ["y"]}, {}),
    ({"x": ["n"], "y": ["y"]}, {"axis_scales": {"x": {"n": "log"}, "y": {"y": "linear"}}}),
    ({"x": ["n"], "y": ["y"]}, {"ref_stats": {"n": {"moments": True, "quantiles": [50], "sigma": 1}}}),
    ({"x": ["day"], "y": ["x"]}, {}),
    ({"x": ["n"], "y": ["y"], "elements": ["points", "box"]}, {}),
    ({"x": ["n"], "y": ["y"], "elements": ["points", "smooth"]}, {}),
    ({"x": ["day"], "y": ["y"], "elements": ["points", "line"]}, {}),
    ({"x": ["n"], "y": [], "elements": ["hist"]}, {}),
]


def test_a_flag_by_expression_copying_a_column_draws_and_is_summarized_as_it(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag by expression of numbers or dates draws (Color with its bins, Symbol, Facet, Wrap, axes, a log axis, reference lines, box plots, smoothing, lines, histograms), filters by a range, hovers, and is summarized in the filter card as the column of the input of its values and type (Issue #534)."""
    names = {flag: column for flag, (_, column) in COPIES.items()}
    with serve([data]) as client:
        for flag, (expr, _) in COPIES.items():
            response = client.post("/api/flags/expression", json={"expr": expr, "name": flag})
            assert response.status_code == 200, response.text
        for encoding, options in ROLES:
            given = {"encoding": encoding, "filters": [{"column": "n", "range": [2, 12]}], **options}
            # ``n`` of the color bins is their number.
            copied = {
                k: v if k == "color_bins" else json.loads(json.dumps(v).replace('"n"', '"n_copy"').replace('"day"', '"day_copy"'))
                for k, v in given.items()
            }
            drawn = [drawn_and_hovered(client, body) for body in (copied, given)]
            assert renamed(drawn[0], names) == renamed(drawn[1], names), given
        for flag, column in names.items():
            summaries = [client.get("/api/summary", params={"column": c}).json() for c in (flag, column)]
            assert json.loads(json.dumps(summaries[0]).replace(flag, column)) == summaries[1], flag
            assert summaries[1]["numeric"] is True


#: A flag of each kind, by name: an expression of a number, a card of a
#: range of a date column.
KINDS: dict[str, AnyFlag] = {
    "condition": Flag("t", "range", (5.0, 10.0), ("in", "out"), "t_range"),
    "expression": ExpressionFlag("x * 2", ("x",), "twice", "Float64", True, None),
    "selection": SelectionFlag("selection", "unselected", ()),
    "duplicate": DuplicateFlag(("x", "y"), ("duplicated", "unique"), "duplicated"),
    "filter": FilterFlag("day_card", Filter("day", range=[0.0, 86400000.0]), ("True", "False"), "date"),
}
#: The type the schema gives a flag of strings.
STRING = {"dtype": "String", "numeric": False, "temporal": None}


@pytest.mark.parametrize(
    ("kind", "listed"),
    [
        ("condition", {"kind": "condition", "column": "t", "op": "range", "value": [5.0, 10.0], "labels": ["in", "out"]}),
        ("expression", {"kind": "expression", "expr": "x * 2"}),
        ("selection", {"kind": "selection", "base": "unselected", "labels": []}),
        ("duplicate", {"kind": "duplicate", "columns": ["x", "y"], "labels": ["duplicated", "unique"]}),
        (
            "filter",
            {
                "kind": "filter",
                "filter": {"column": "day", "range": [0.0, 86400000.0]},
                "labels": ["True", "False"],
                "temporal": "date",
            },
        ),
    ],
)
def test_each_kind_is_listed_as_columns_tells_it(kind: str, listed: dict) -> None:
    """``/api/columns`` tells a flag's definition; one of the selected rows its values, one of a card the kind of its column too."""
    assert KINDS[kind].listed() == listed


@pytest.mark.parametrize(
    ("kind", "every_row"),
    [("condition", False), ("expression", False), ("selection", True), ("duplicate", True), ("filter", True)],
)
def test_only_a_flag_by_condition_or_expression_has_null_rows(kind: str, every_row: bool) -> None:
    """A flag by condition or expression is null where its column or expression is; the others give every row a value."""
    assert KINDS[kind].every_row is every_row


@pytest.mark.parametrize(
    ("kind", "schema_type"),
    [
        ("condition", STRING),
        ("expression", {"dtype": "Float64", "numeric": True, "temporal": None}),
        ("selection", STRING),
        ("duplicate", STRING),
        ("filter", STRING),
    ],
)
def test_only_a_flag_by_expression_is_of_the_type_of_its_values(kind: str, schema_type: dict) -> None:
    """The schema gives a flag by expression the type of its values, any other a string: a card's ``temporal`` is that of its column."""
    assert KINDS[kind].schema_type() == schema_type


def test_a_flag_by_expression_is_a_string_until_its_types_are_checked() -> None:
    """Before the check of its types, a flag by expression is a string in the schema."""
    assert ExpressionFlag("x * 2", ("x",), "twice").schema_type() == STRING
