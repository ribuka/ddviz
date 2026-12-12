"""The flags of a card of the local filter: make, refuse, draw, save and make again from a file of the drawing settings (`ddviz.server.source.Source.create_filter_flag`, Issue #680).

The values over each kind of condition are checked without the server, in
`tests/compute/test_filter_flag_parts.py`; here each path goes through once
(docs/spec/development.md, "サーバーのテスト").
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

import polars as pl
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from ddviz.server.settings import CacheSettings
from ddviz.server.source import Source
from tests.server.test_source_columns import (
    plot_body,
    selected_table,
    table_values,
    wait_shares,
    write_parquet_file,
)

XY = {"x": ["x"], "y": ["y"]}
#: The input's columns, with ``source`` and ``filename`` of its 2 files.
COLUMNS = ["x", "y", "g", "n", "source", "filename"]
#: The levels of ``g`` and the values of ``n`` in the 2 files: both with
#: missing values.
LEVELS = [["a", "b", "c", None, "a", "b"], ["c", None, "a", "b", "c"]]
NUMBERS = [[0.0, 1.0, None, 3.0, float("nan"), 5.0], [6.0, 7.0, None, 9.0, 10.0]]
ROWS = 11
#: The flag of a condition (`POST /api/flags`) the refusals use.
CUT = "n_ge_5"
#: The card of ``g`` with the levels a and b ticked, as the page sends it.
CARD = {"column": "g", "levels": ["a", "b"]}


@pytest.fixture
def data(tmp_path: Path) -> Path:
    """Return a folder of 2 files, 11 rows: x and y 0 to 10, ``g`` a text and ``n`` a number, both with missing values."""
    root = tmp_path / "data"
    start = 0
    for name, levels, numbers in zip(("a.parquet", "b.parquet"), LEVELS, NUMBERS, strict=True):
        rows = range(start, start + len(levels))
        frame = pl.DataFrame(
            {"x": [float(i) for i in rows], "y": [float(i) for i in rows], "g": levels, "n": numbers},
            schema={"x": pl.Float64, "y": pl.Float64, "g": pl.String, "n": pl.Float64},
        )
        write_parquet_file(root / name, frame)
        start += len(levels)
    return root


def _create(client: TestClient, **body: object) -> str:
    """Make a flag of a card and return its name."""
    response = client.post("/api/flags/filter", json=body)
    assert response.status_code == 200, response.text
    return response.json()["name"]


def _refused(client: TestClient, body: dict) -> tuple[int, str]:
    response = client.post("/api/flags/filter", json=body)
    return response.status_code, response.json()["detail"]


def _names(client: TestClient) -> list[str]:
    return [c["name"] for c in client.get("/api/schema").json()]


def _rows(client: TestClient, filters: list[dict], **encoding: object) -> int:
    """Return the rows drawn through the local filter `filters`."""
    return plot_body(client, {**XY, **encoding}, filters=filters)["meta"]["rows"]


def _values(client: TestClient, name: str) -> list[str | None]:
    """Return the values of `name` in every row, from the selection table."""
    task = plot_body(client, XY)["meta"]["task"]
    return table_values(selected_table(client, task))[name]


def test_a_flag_of_a_card_is_listed_drawn_and_named_by_its_condition(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """The flag is a string flag counting every row, ``/api/columns`` tells its definition; on Color its levels are True and False, the rows of True those the card keeps and of False the others; the same condition (its levels in any order) and values is refused, other values make ``_2``."""
    with serve([data]) as client:
        assert _create(client, filter=CARD) == "g_in_a_b"
        assert client.get("/api/schema").json()[-1] == {
            "name": "g_in_a_b",
            "dtype": "String",
            "numeric": False,
            "temporal": None,
            "joined": False,
            "flag": True,
        }
        listed = client.get("/api/columns").json()
        assert listed["flags"]["g_in_a_b"] == {"kind": "filter", "filter": CARD, "labels": ["True", "False"], "temporal": None}
        assert plot_body(client, {**XY, "color": "g_in_a_b"})["meta"]["series"] == ["False", "True"]
        kept = _rows(client, [CARD])
        assert kept == 6
        assert _rows(client, [{"column": "g_in_a_b", "levels": ["True"]}], color="g_in_a_b") == kept
        assert _rows(client, [{"column": "g_in_a_b", "levels": ["False"]}], color="g_in_a_b") == ROWS - kept
        assert wait_shares(client)["g_in_a_b"]["nonnull"] == ROWS
        for body in ({"filter": CARD}, {"filter": {"column": "g", "levels": ["b", "a", "a"]}, "name": "other"}):
            assert _refused(client, body) == (400, "The same flag already exists: g_in_a_b")
        assert _create(client, filter=CARD, labels=[" in ", "out"]) == "g_in_a_b_2"
        assert client.get("/api/columns").json()["flags"]["g_in_a_b_2"]["labels"] == ["in", "out"]


def test_a_flag_of_an_expression_and_of_a_range_with_its_missing_rows(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A card of an expression makes ``expr_filter``, a range keeping the missing rows ``n_between_1_6_or_null``; each holds True on the rows its card keeps."""
    with serve([data]) as client:
        expression = {"expr": 'pl.col("n") > 4'}
        ranged = {"column": "n", "range": [1, 6], "nulls": True}
        assert _create(client, filter=expression) == "expr_filter"
        assert _create(client, filter=ranged) == "n_between_1_6_or_null"
        for name, card in (("expr_filter", expression), ("n_between_1_6_or_null", ranged)):
            kept = _rows(client, [card])
            assert _rows(client, [{"column": name, "levels": ["True"]}]) == kept, name
        assert _values(client, "n_between_1_6_or_null") == [
            "False", "True", "True", "True", "True", "True", "True", "False", "True", "False", "False",
        ]


#: A flag of a card refused: the body and the reason, after the flag of a condition `CUT` and the flag of `CARD` are made.
REFUSED = [
    ({"filter": {"column": CUT, "levels": [">= 5"]}}, f"Not for flag columns: {CUT}"),
    (
        {"filter": {"expr": f'pl.col("{CUT}") == ">= 5"'}},
        f"Flag column {CUT} cannot be read in an expression. Write it with the original columns",
    ),
    ({"filter": {"column": "none", "levels": ["a"]}}, "unknown filter column: none"),
    ({"filter": {"column": "g", "range": [0, 1]}}, "g needs a list of levels"),
    ({"filter": {"column": "n", "range": [2, 1]}}, "n needs a range [lo, hi]"),
    ({"filter": "g"}, "a filter has a column and a range, levels, contains or nulls: g"),
    ({"filter": {"column": "g", "levels": ["c"]}, "labels": ["", "x"]}, "Enter the value labels"),
    ({"filter": {"column": "g", "levels": ["c"]}, "labels": ["x ", " x"]}, "Make the two value labels different"),
    ({"filter": {"column": "g", "levels": ["c"]}, "name": "g"}, "Column name already exists: g"),
    ({"filter": {"column": "g", "levels": ["c"]}, "name": "g_in_a_b"}, "Column name already exists: g_in_a_b"),
    ({"filter": {"column": "g", "levels": ["c"]}, "name": "\0c"}, "Not a usable column name: \0c"),
]


def test_a_flag_that_cannot_be_made_is_refused(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A card of a flag column, an expression reading one, a condition that does not fit, values blank or alike, and a name taken or starting with NUL are refused, and nothing changes."""
    with serve([data]) as client:
        assert client.post("/api/flags", json={"column": "n", "op": "ge", "value": 5}).json() == {"name": CUT}
        assert _create(client, filter=CARD) == "g_in_a_b"
        # Counted after Load in the background, the counts must not change between the reads.
        wait_shares(client)
        before = client.get("/api/columns").json()
        for body, detail in REFUSED:
            assert _refused(client, body) == (400, detail), body
            assert client.get("/api/columns").json() == before, body
            assert _names(client) == [*COLUMNS, CUT, "g_in_a_b"], body
        assert client.post("/api/flags/filter", json={"filter": CARD, "extra": 1}).status_code == 422


def test_a_flag_of_a_card_waits_for_a_conversion(tmp_path: Path) -> None:
    """While the plot pool converts, a flag of a card is not made (409 ``converting``)."""
    source = Source([str(tmp_path / "a.parquet")], False, tmp_path / "cache", tmp_path / "index", CacheSettings, None, tmp_path / "types")
    source._schema = [{"name": "g", "dtype": "String", "numeric": False, "temporal": None, "joined": False, "flag": False}]
    source.converting = True
    with pytest.raises(HTTPException) as caught:
        asyncio.run(source.create_filter_flag(CARD, None, None))
    assert (caught.value.status_code, caught.value.detail) == (409, "converting")
    assert source.flags == []


def test_the_flag_is_saved_removed_and_made_again_alike(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """``source.flags`` holds its condition, values and name; removed, it is made again from them with the same values, its parts written again; sent again while there, it is refused as the same flag."""
    with serve([data]) as client:
        assert _create(client, filter={**CARD, "nulls": True}, labels=["in", "out"], name=" mine") == " mine"
        values = _values(client, " mine")
        assert values == ["in", "in", "out", "in", "in", "in", "out", "in", "in", "in", "out"]
        saved = client.post("/api/draw-file", json={"settings": {}, "columns": [" mine"]})
        assert saved.status_code == 200, saved.text
        flags = saved.json()["source"]["flags"]
        assert flags == [{"kind": "filter", "filter": {**CARD, "nulls": True}, "labels": ["in", "out"], "name": " mine"}]
        again = {k: flags[0][k] for k in ("filter", "labels", "name")}
        assert _refused(client, again) == (400, "The same flag already exists:  mine")
        assert client.post("/api/flags/delete", json={"name": " mine"}).status_code == 200
        assert _names(client) == COLUMNS
        for part in (tmp_path / "cache").rglob("c*.parquet"):
            part.unlink()
        assert _create(client, **again) == " mine"
        assert _values(client, " mine") == values


def test_a_selection_flag_reading_the_flag_is_made_again_from_its_definition(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag of the selected rows painted with the flag on Color keeps its definition in ``refs`` and is made again from it once both are removed, with the same values."""
    with serve([data]) as client:
        assert _create(client, filter=CARD) == "g_in_a_b"
        task = plot_body(client, {**XY, "color": "g_in_a_b"})["meta"]["task"]
        box = {"task": task, "panel": 0, "x_range": [-1, 4.5], "y_range": [-100, 100]}
        assert client.post("/api/selection", json=box).status_code == 200
        assert client.post("/api/flags/selection", json={}).json() == {"name": "selection", "merged": False}
        values = _values(client, "selection")
        saved = client.post("/api/draw-file", json={"settings": {}, "columns": ["selection"]}).json()
        flag = next(f for f in saved["source"]["flags"] if f["kind"] == "selection")
        assert flag["steps"][0]["refs"] == {"g_in_a_b": {"kind": "filter", "filter": CARD, "labels": ["True", "False"]}}
        for name in ("selection", "g_in_a_b"):
            assert client.post("/api/flags/delete", json={"name": name}).status_code == 200
        restore = {k: flag[k] for k in ("name", "base", "steps")}
        assert client.post("/api/flags/selection/restore", json=restore).json() == {"name": "selection"}
        assert _values(client, "selection") == values
