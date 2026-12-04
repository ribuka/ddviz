"""The flags of the selected rows: make, paint over, write again and make again from a file of the drawing settings (`ddviz.server.source.Source.create_selection_flag`, Issue #464)."""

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
from tests.server.test_source_columns import plot_body, table_values, write_parquet_file

XY = {"x": ["x"], "y": ["y"]}
#: The rows of the input.
ROWS = 12
EVERYWHERE = [-100, 100]


@pytest.fixture
def data(tmp_path: Path) -> Path:
    """Return a folder of 2 files, 12 rows: x and y 0 to 11, a text and a number."""
    root = tmp_path / "data"
    for name, rows in (("a.parquet", range(7)), ("b.parquet", range(7, ROWS))):
        frame = pl.DataFrame(
            {"x": [float(i) for i in rows], "y": [float(i) for i in rows], "t": [float(i % 3) for i in rows]}
        ).with_columns(label=pl.when(pl.col("x") % 2 == 0).then(pl.lit("p")).otherwise(pl.lit("q")))
        write_parquet_file(root / name, frame)
    return root


def _select(client: TestClient, encoding: dict, x_range: list[float], y_range: list[float] = EVERYWHERE) -> None:
    """Draw `encoding` and select a box on its first panel."""
    task = plot_body(client, encoding)["meta"]["task"]
    selected = client.post("/api/selection", json={"task": task, "panel": 0, "x_range": x_range, "y_range": y_range})
    assert selected.status_code == 200, selected.text


def _paint(client: TestClient, **body: object) -> dict:
    """Make or paint over a flag of the selected rows and return the answer."""
    response = client.post("/api/flags/selection", json={"label": None, "base": None, "name": None, **body})
    assert response.status_code == 200, response.text
    return response.json()


def _refused(client: TestClient, path: str, body: dict) -> tuple[int, str]:
    response = client.post(path, json=body)
    return response.status_code, response.json()["detail"]


def _values(client: TestClient, name: str) -> list[str | None]:
    """Return the values of `name` in every row, from the selection table (selecting every row)."""
    _select(client, XY, EVERYWHERE)
    table = client.get("/api/table")
    assert table.status_code == 200, table.text
    return table_values(table.json())[name]


def _listed(client: TestClient) -> dict:
    return client.get("/api/columns").json()


def _expected(*boxes: tuple[str, range]) -> list[str]:
    values = ["unselected"] * ROWS
    for label, rows in boxes:
        for i in rows:
            values[i] = label
    return values


def test_a_flag_needs_a_selection_and_is_refused_as_specified(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """Without a selection 409; blank or alike values, a name of another column, NUL and a definition made already 400."""
    with serve([data]) as client:
        assert _refused(client, "/api/flags/selection", {}) == (409, "no selection")
        flag = client.post("/api/flags", json={"column": "t", "op": "ge", "value": 1})
        assert flag.status_code == 200, flag.text
        _select(client, XY, [1.5, 4.5])
        assert _paint(client) == {"name": "selection", "merged": False}
        refusals = [
            ({"label": " "}, "値の文字を入れてください"),
            ({"base": ""}, "値の文字を入れてください"),
            ({"label": "a", "base": " a "}, "両側の値の文字を変えてください"),
            ({"label": "unselected"}, "両側の値の文字を変えてください"),
            ({"name": "x"}, "既にある列名です：x（範囲選択のフラグにだけ塗り重ねられます）"),
            ({"name": "t_ge_1"}, "既にある列名です：t_ge_1（範囲選択のフラグにだけ塗り重ねられます）"),
            ({"name": "\0a"}, "使えない列名です：\0a"),
            ({"name": "other"}, "同じフラグがあります：selection"),
            ({}, "同じフラグがあります：selection"),
            ({"name": "selection", "label": "  "}, "値の文字を入れてください"),
        ]
        for body, detail in refusals:
            assert _refused(client, "/api/flags/selection", body) == (400, detail), body
        assert _refused(client, "/api/flags/selection", {"extra": 1})[0] == 422
        assert _paint(client, label="s") == {"name": "selection_2", "merged": False}
        assert _paint(client, label=" s3 ", base=" rest ") == {"name": "selection_3", "merged": False}
        listed = _listed(client)
        assert listed["flags"]["selection_3"] == {"kind": "selection", "base": "rest", "labels": ["s3"]}
        names = [c["name"] for c in listed["columns"]]
        assert names[-4:] == ["t_ge_1", "selection", "selection_2", "selection_3"]


def test_painting_over_keeps_the_place_and_writes_the_parts_again(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """Painted over under its name (on Color, so the step reads it), the flag keeps its place and takes the new value; its parts removed are written again from every step alike."""
    with serve([data]) as client:
        _select(client, XY, [1.5, 4.5])
        assert _paint(client) == {"name": "selection", "merged": False}
        assert client.post("/api/flags", json={"column": "t", "op": "ge", "value": 1}).status_code == 200
        first = _expected(("selected", range(2, 5)))
        assert _values(client, "selection") == first
        summary = client.get("/api/summary", params={"column": "selection"}).json()
        assert dict(map(tuple, summary["levels"])) == {"selected": 3, "unselected": 9}
        before = [c["name"] for c in _listed(client)["columns"]]
        _select(client, {**XY, "color": "selection"}, [3.5, 7.5])
        # The base value is not the flag's: it keeps its own.
        assert _paint(client, name="selection", label=" B ", base="ignored") == {"name": "selection", "merged": True}
        listed = _listed(client)
        assert [c["name"] for c in listed["columns"]] == before
        assert listed["flags"]["selection"] == {"kind": "selection", "base": "unselected", "labels": ["selected", "B"]}
        painted = _expected(("selected", range(2, 4)), ("B", range(4, 8)))
        summary = client.get("/api/summary", params={"column": "selection"}).json()
        assert dict(map(tuple, summary["levels"])) == {"selected": 2, "B": 4, "unselected": 6}
        assert _values(client, "selection") == painted
        # The same step again is no refusal; a base value erases.
        _select(client, XY, [5.5, 6.5])
        assert _paint(client, name="selection", label="unselected")["merged"]
        erased = _expected(("selected", range(2, 4)), ("B", [4, 5, 7]))
        assert _values(client, "selection") == erased
        for part in (tmp_path / "cache").rglob("c*.parquet"):
            part.unlink()
        assert _values(client, "selection") == erased


def test_a_flag_whose_column_is_gone_cannot_be_written_again(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag selected on a flag removed keeps its values while its parts are there; once they are gone it is refused (400)."""
    with serve([data]) as client:
        assert client.post("/api/flags", json={"column": "t", "op": "ge", "value": 1}).status_code == 200
        _select(client, {**XY, "color": "t_ge_1"}, [1.5, 4.5])
        _paint(client)
        assert client.post("/api/flags/delete", json={"name": "t_ge_1"}).status_code == 200
        assert _values(client, "selection") == _expected(("selected", range(2, 5)))
        for part in (tmp_path / "cache").rglob("c*.parquet"):
            part.unlink()
        refused = client.get("/api/summary", params={"column": "selection"})
        assert (refused.status_code, refused.json()["detail"]) == (
            400,
            "範囲選択のフラグ selection の元の列がありません：t_ge_1",
        )


def test_a_flag_is_saved_and_made_again_from_its_steps(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """The file of the drawing settings holds the steps, ``files`` the names of the columns; made again it has the same values, and a spec that is no spec is refused."""
    with serve([data]) as client:
        _select(client, {**XY, "color": "label"}, [1.5, 4.5])
        _paint(client)
        _select(client, {**XY, "color": "selection"}, [3.5, 7.5])
        _paint(client, name="selection", label="B")
        values = _values(client, "selection")
        saved = client.post("/api/draw-file", json={"settings": {}, "columns": ["selection"]}).json()
        (flag,) = saved["source"]["flags"]
        assert list(flag) == ["kind", "name", "base", "steps"]
        assert (flag["kind"], flag["name"], flag["base"]) == ("selection", "selection", "unselected")
        assert [s["label"] for s in flag["steps"]] == ["selected", "B"]
        assert [s["spec"]["files"] for s in flag["steps"]] == [["x", "y", "label"], ["x", "y", "selection"]]
        assert saved["columns"] == {"selection": "categorical"}
        restore = {k: flag[k] for k in ("name", "base", "steps")}
        assert _refused(client, "/api/flags/selection/restore", restore) == (400, "同じフラグがあります：selection")
        assert client.post("/api/flags/delete", json={"name": "selection"}).status_code == 200
        broken = {**restore, "steps": [{"label": "a", "spec": {"files": ["x"], "nothing": 1}}]}
        status, detail = _refused(client, "/api/flags/selection/restore", broken)
        assert (status, detail.startswith("範囲選択のフラグの定義を読めません：")) == (400, True)
        alike = {**restore, "steps": [{**flag["steps"][0], "label": "unselected"}]}
        assert _refused(client, "/api/flags/selection/restore", alike) == (400, "両側の値の文字を変えてください")
        made = client.post("/api/flags/selection/restore", json=restore)
        assert made.json() == {"name": "selection"}
        assert _values(client, "selection") == values
        assert _listed(client)["flags"]["selection"]["labels"] == ["selected", "B"]


def test_a_flag_of_the_selected_rows_waits_for_a_conversion(tmp_path: Path) -> None:
    """While the plot pool converts, a flag of the selected rows is neither made nor made again (409 ``converting``)."""
    source = Source([str(tmp_path / "a.parquet")], False, tmp_path / "cache", tmp_path / "index", CacheSettings, None)
    source._schema = []
    source.converting = True
    for call in (source.create_selection_flag(None, None, None, None), source.restore_selection_flag("f", "b", [])):
        with pytest.raises(HTTPException) as caught:
            asyncio.run(call)
        assert (caught.value.status_code, caught.value.detail) == (409, "converting")
    assert source.flags == []
