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
from tests.server.test_source_columns import (
    plot_body,
    read_table,
    table_values,
    write_parquet_file,
)

XY = {"x": ["x"], "y": ["y"]}
#: The rows of the input.
ROWS = 12
EVERYWHERE: list[float] = [-100, 100]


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


def _select(
    client: TestClient, encoding: dict, x_range: list[float], y_range: list[float] = EVERYWHERE, filters: list | None = None
) -> None:
    """Draw `encoding` (through the local filter `filters`) and select a box on its first panel."""
    task = plot_body(client, encoding, filters=filters or [])["meta"]["task"]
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
    return table_values(read_table(client))[name]


def _listed(client: TestClient) -> dict:
    return client.get("/api/columns").json()


def _only(column: str) -> list[dict]:
    """Return the local filter keeping the rows of ``selected`` of `column`."""
    return [{"column": column, "levels": ["selected"]}]


def _drop_parts(tmp_path: Path) -> None:
    """Remove every part of the column cache: the flags' are written again when read."""
    for part in (tmp_path / "cache").rglob("c*.parquet"):
        part.unlink()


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
            ({"label": " "}, "Enter the value labels"),
            ({"base": ""}, "Enter the value labels"),
            ({"label": "a", "base": " a "}, "Make the two value labels different"),
            ({"label": "unselected"}, "Make the two value labels different"),
            ({"name": "x"}, "Column name already exists: x (only a selection flag can be painted over)"),
            ({"name": "t_ge_1"}, "Column name already exists: t_ge_1 (only a selection flag can be painted over)"),
            ({"name": "\0a"}, "Not a usable column name: \0a"),
            ({"name": "other"}, "The same flag already exists: selection"),
            ({}, "The same flag already exists: selection"),
            ({"name": "selection", "label": "  "}, "Enter the value labels"),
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


def _paint_first(client: TestClient) -> None:
    """Paint x 2 to 4 on ``selection``, which writes its parts, then make the flag ``t_ge_1`` after it."""
    _select(client, XY, [1.5, 4.5])
    assert _paint(client) == {"name": "selection", "merged": False}
    assert client.post("/api/flags", json={"column": "t", "op": "ge", "value": 1}).status_code == 200


def _paint_over(client: TestClient) -> None:
    """Paint x 4 to 7 over ``selection`` as ``B``, drawn on Color so that the step reads it."""
    _select(client, {**XY, "color": "selection"}, [3.5, 7.5])
    # The base value is not the flag's: it keeps its own.
    assert _paint(client, name="selection", label=" B ", base="ignored") == {"name": "selection", "merged": True}


def _erase(client: TestClient) -> None:
    """After `_paint_first` and `_paint_over`, paint x 6 back to the base value: the same step again is no refusal."""
    _select(client, XY, [5.5, 6.5])
    assert _paint(client, name="selection", label="unselected")["merged"]


#: The values of ``selection`` painted, painted over and erased.
FIRST = _expected(("selected", range(2, 5)))
PAINTED = _expected(("selected", range(2, 4)), ("B", range(4, 8)))
ERASED = _expected(("selected", range(2, 4)), ("B", [4, 5, 7]))


def test_a_flag_painted_has_the_rows_selected(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """The rows selected take ``selected``, the others ``unselected``, in the table and the summary."""
    with serve([data]) as client:
        _paint_first(client)
        assert _values(client, "selection") == FIRST
        summary = client.get("/api/summary", params={"column": "selection"}).json()
        assert dict(map(tuple, summary["levels"])) == {"selected": 3, "unselected": 9}


def test_painting_over_keeps_the_place_and_takes_the_new_value(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """Painted over under its name (on Color, so the step reads it), the flag keeps its place and takes the new value; its summary read before is made again."""
    with serve([data]) as client:
        _paint_first(client)
        # Summarized before: painting over must drop the summary kept.
        summary = client.get("/api/summary", params={"column": "selection"}).json()
        assert dict(map(tuple, summary["levels"])) == {"selected": 3, "unselected": 9}
        before = [c["name"] for c in _listed(client)["columns"]]
        _paint_over(client)
        listed = _listed(client)
        assert [c["name"] for c in listed["columns"]] == before
        assert listed["flags"]["selection"] == {"kind": "selection", "base": "unselected", "labels": ["selected", "B"]}
        summary = client.get("/api/summary", params={"column": "selection"}).json()
        assert dict(map(tuple, summary["levels"])) == {"selected": 2, "B": 4, "unselected": 6}
        assert _values(client, "selection") == PAINTED


def test_the_base_value_painted_over_erases(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """The base value painted over erases."""
    with serve([data]) as client:
        _paint_first(client)
        _paint_over(client)
        _erase(client)
        assert _values(client, "selection") == ERASED


def test_the_parts_of_a_flag_painted_over_are_written_again_from_every_step(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """The parts of a flag painted, painted over and erased, removed, are written again from every step alike."""
    with serve([data]) as client:
        _paint_first(client)
        _paint_over(client)
        _erase(client)
        _drop_parts(tmp_path)
        assert _values(client, "selection") == ERASED


def _paint_through_another(client: TestClient) -> None:
    """Paint x 2 to 4 on ``selection``, its rows ``selected`` on ``b``, then x 7 and 8 over ``selection``; each paint writes its parts."""
    _select(client, XY, [1.5, 4.5])
    _paint(client)
    # ``b`` keeps the rows of ``selected`` of ``selection`` (2 to 4).
    _select(client, XY, EVERYWHERE, filters=_only("selection"))
    assert _paint(client, name="b")["name"] == "b"
    _select(client, XY, [6.5, 8.5])
    _paint(client, name="selection")


def _paint_through_each_other(client: TestClient) -> None:
    """After `_paint_through_another`, paint the rows of ``b`` from x 3 over ``selection`` as ``C``, reading ``b``, which read ``selection``."""
    _paint_through_another(client)
    _select(client, XY, [2.5, 100], filters=_only("b"))
    _paint(client, name="selection", label="C")


#: The values of ``selection`` and ``b`` after `_paint_through_another`, and
#: of ``selection`` after `_paint_through_each_other`.
THROUGH = {"selection": _expected(("selected", [2, 3, 4, 7, 8])), "b": _expected(("selected", range(2, 5)))}
EACH_OTHER = _expected(("selected", [2, 7, 8]), ("C", [3, 4]))


def test_a_step_reads_the_flags_as_they_were_then(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag selected through another keeps its rows once that one is painted over (Codex review of PR #467)."""
    with serve([data]) as client:
        _paint_through_another(client)
        assert (_values(client, "selection"), _values(client, "b")) == (THROUGH["selection"], THROUGH["b"])


def test_a_step_reads_the_flags_as_they_were_then_when_their_parts_are_gone(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag selected through another keeps its rows once that one is painted over and their parts are gone (Codex review of PR #467)."""
    with serve([data]) as client:
        _paint_through_another(client)
        _drop_parts(tmp_path)
        assert (_values(client, "b"), _values(client, "selection")) == (THROUGH["b"], THROUGH["selection"])


def test_flags_reading_each_other_are_painted_as_they_were_then(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag painted over through a flag that read it takes the rows that flag kept (Codex review of PR #467)."""
    with serve([data]) as client:
        _paint_through_each_other(client)
        assert _values(client, "selection") == EACH_OTHER


def test_flags_reading_each_other_are_written_again_once_one_is_removed(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag painted over through a flag that read it keeps its rows once that flag is removed and the parts are gone (Codex review of PR #467)."""
    with serve([data]) as client:
        _paint_through_each_other(client)
        assert client.post("/api/flags/delete", json={"name": "b"}).status_code == 200
        _drop_parts(tmp_path)
        assert _values(client, "selection") == EACH_OTHER


def _paint_on_a_flag_removed(client: TestClient) -> None:
    """Paint x 2 to 4 on ``selection`` drawn with ``t_ge_1`` on Color, remove ``t_ge_1``, then paint x 7 and 8 over it as ``B``."""
    assert client.post("/api/flags", json={"column": "t", "op": "ge", "value": 1}).status_code == 200
    _select(client, {**XY, "color": "t_ge_1"}, [1.5, 4.5])
    _paint(client)
    assert client.post("/api/flags/delete", json={"name": "t_ge_1"}).status_code == 200
    _select(client, XY, [6.5, 8.5])
    assert _paint(client, name="selection", label="B")["merged"]


#: The values of ``selection`` after `_paint_on_a_flag_removed`.
ON_A_FLAG_REMOVED = _expected(("selected", range(2, 5)), ("B", [7, 8]))


def test_painting_over_reads_no_column_of_the_steps_before(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag selected on a flag removed takes another step that reads x and y alone, its parts before there (Codex review of PR #467)."""
    with serve([data]) as client:
        _paint_on_a_flag_removed(client)
        assert _values(client, "selection") == ON_A_FLAG_REMOVED


def test_a_flag_painted_over_after_a_flag_its_step_read_is_removed_is_written_again(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """The parts of a flag selected on a flag removed, then painted over, are written again without that flag (Codex review of PR #467)."""
    with serve([data]) as client:
        _paint_on_a_flag_removed(client)
        _drop_parts(tmp_path)
        assert _values(client, "selection") == ON_A_FLAG_REMOVED


def _paint_and_save(client: TestClient) -> dict:
    """Paint x 2 to 4 on ``selection`` drawn with ``label`` on Color, x 4 to 7 over it as ``B`` drawn with it on Color; return the file of the drawing settings of ``selection``."""
    _select(client, {**XY, "color": "label"}, [1.5, 4.5])
    _paint(client)
    _select(client, {**XY, "color": "selection"}, [3.5, 7.5])
    _paint(client, name="selection", label="B")
    return client.post("/api/draw-file", json={"settings": {}, "columns": ["selection"]}).json()


def _restore(flag: dict) -> dict:
    """Return the body that makes `flag` again."""
    return {k: flag[k] for k in ("name", "base", "steps")}


def test_a_flag_is_saved_with_its_steps(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """The file of the drawing settings holds the steps, ``files`` the names of the columns; sent again while the flag is there, it is refused as the same flag."""
    with serve([data]) as client:
        saved = _paint_and_save(client)
        (flag,) = saved["source"]["flags"]
        assert list(flag) == ["kind", "name", "base", "steps"]
        assert [list(s) for s in flag["steps"]] == [["label", "spec", "refs"]] * 2
        # The flag itself is no flag read.
        assert [s["refs"] for s in flag["steps"]] == [{}, {}]
        assert (flag["kind"], flag["name"], flag["base"]) == ("selection", "selection", "unselected")
        assert [s["label"] for s in flag["steps"]] == ["selected", "B"]
        assert [s["spec"]["files"] for s in flag["steps"]] == [["x", "y", "label"], ["x", "y", "selection"]]
        assert saved["columns"] == {"selection": "categorical"}
        assert _refused(client, "/api/flags/selection/restore", _restore(flag)) == (400, "The same flag already exists: selection")


def test_steps_that_are_no_steps_are_refused(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """A spec that is no spec, a flag read of no kind, a column the input lacks and a label of the base value are refused."""
    with serve([data]) as client:
        (flag,) = _paint_and_save(client)["source"]["flags"]
        restore = _restore(flag)
        assert client.post("/api/flags/delete", json={"name": "selection"}).status_code == 200
        for steps in (
            [{"label": "a", "spec": {"files": ["x"], "nothing": 1}, "refs": {}}],
            [{**flag["steps"][0], "refs": {"r": {"kind": "condition", "column": "t"}}}],
            [{**flag["steps"][0], "refs": {"r": {"kind": "other"}}}],
        ):
            status, detail = _refused(client, "/api/flags/selection/restore", {**restore, "steps": steps})
            assert (status, detail.startswith("Cannot read the definition of the selection flag: ")) == (400, True), detail
        gone = {**flag["steps"][0], "spec": {**flag["steps"][0]["spec"], "files": ["x", "y", "label", "zz"]}}
        assert _refused(client, "/api/flags/selection/restore", {**restore, "steps": [gone]}) == (
            400,
            "Selection flag selection lacks its source column: zz",
        )
        alike = {**restore, "steps": [{**flag["steps"][0], "label": "unselected"}]}
        assert _refused(client, "/api/flags/selection/restore", alike) == (400, "Make the two value labels different")


def test_a_flag_is_made_again_from_its_steps(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """Removed and made again from the file of the drawing settings, the flag has the same values and labels."""
    with serve([data]) as client:
        (flag,) = _paint_and_save(client)["source"]["flags"]
        values = _values(client, "selection")
        assert client.post("/api/flags/delete", json={"name": "selection"}).status_code == 200
        made = client.post("/api/flags/selection/restore", json=_restore(flag))
        assert made.json() == {"name": "selection"}
        assert _values(client, "selection") == values
        assert _listed(client)["flags"]["selection"]["labels"] == ["selected", "B"]


def test_a_flag_of_the_selected_rows_waits_for_a_conversion(tmp_path: Path) -> None:
    """While the plot pool converts, a flag of the selected rows is neither made nor made again (409 ``converting``)."""
    source = Source([str(tmp_path / "a.parquet")], False, tmp_path / "cache", tmp_path / "index", CacheSettings, None, tmp_path / "types")
    source._schema = []
    source.converting = True
    for call in (source.create_selection_flag(None, None, None, None), source.restore_selection_flag("f", "b", [])):
        with pytest.raises(HTTPException) as caught:
            asyncio.run(call)
        assert (caught.value.status_code, caught.value.detail) == (409, "converting")
    assert source.flags == []



def _paint_through_a_flag_made_later(client: TestClient) -> list[dict]:
    """Paint x 2 to 4 on ``selection``, x 9 and 10 on ``b``, then the rows of ``b`` over ``selection`` as ``B``; return their definitions in the file of the drawing settings."""
    _select(client, XY, [1.5, 4.5])
    _paint(client)
    _select(client, XY, [8.5, 10.5])
    _paint(client, name="b")
    _select(client, XY, EVERYWHERE, filters=_only("b"))
    _paint(client, name="selection", label="B")
    saved = client.post("/api/draw-file", json={"settings": {}, "columns": ["selection", "b"]}).json()
    return saved["source"]["flags"]


#: The values of the flags after `_paint_through_a_flag_made_later`.
MADE_LATER = {
    "selection": _expected(("selected", range(2, 5)), ("B", range(9, 11))),
    "b": _expected(("selected", range(9, 11))),
}


def test_a_flag_painted_through_a_flag_made_later_has_its_rows_and_is_saved_before_it(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag painted over through a flag made after it, and that flag, have the rows painted; the first is saved before that flag, which its step reads (Codex review of PR #467)."""
    with serve([data]) as client:
        flags = _paint_through_a_flag_made_later(client)
        for column, expected in MADE_LATER.items():
            assert _values(client, column) == expected, column
        assert [f["name"] for f in flags] == ["selection", "b"]
        assert list(flags[0]["steps"][1]["refs"]) == ["b"]


def test_a_step_reading_a_flag_made_later_is_made_again_first(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag painted over through a flag made after it is made again from a file before that flag, which is then made alike; both have the rows they had (Codex review of PR #467)."""
    with serve([data]) as client:
        flags = _paint_through_a_flag_made_later(client)
        for flag in flags:
            assert client.post("/api/flags/delete", json={"name": flag["name"]}).status_code == 200
        for flag in flags:
            made = client.post("/api/flags/selection/restore", json=_restore(flag))
            assert made.json() == {"name": flag["name"]}, made.text
        for column, expected in MADE_LATER.items():
            assert _values(client, column) == expected, column


def _paint_on_a_flag_by_expression(client: TestClient) -> dict:
    """Make the flag by expression ``x2``, paint x2 4 to 8 on ``selection`` drawn on X, and return the definition of ``selection`` in the file of the drawing settings."""
    made = client.post("/api/flags/expression", json={"expr": 'pl.col("x") * 2', "name": "x2"})
    assert made.status_code == 200, made.text
    _select(client, {"x": ["x2"], "y": ["y"]}, [3.5, 8.5])
    _paint(client)
    saved = client.post("/api/draw-file", json={"settings": {}, "columns": ["selection"]}).json()
    (flag,) = [f for f in saved["source"]["flags"] if f["name"] == "selection"]
    return flag


def test_a_flag_painted_on_a_flag_by_expression_keeps_its_definition(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag painted on a flag by expression has the rows selected, and keeps the expression in ``refs`` (Issue #534)."""
    with serve([data]) as client:
        flag = _paint_on_a_flag_by_expression(client)
        assert _values(client, "selection") == FIRST
        assert flag["steps"][0]["refs"] == {"x2": {"kind": "expression", "expr": 'pl.col("x") * 2'}}


def test_a_flag_by_expression_a_step_read_is_made_again_of_its_type(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag by expression of numbers a step read is made again with the type of its values: its parts are those the flag wrote, none written anew; one reading a column the input lacks is refused (Issue #534)."""
    with serve([data]) as client:
        flag = _paint_on_a_flag_by_expression(client)
        for name in ("selection", "x2"):
            assert client.post("/api/flags/delete", json={"name": name}).status_code == 200
        parts = set((tmp_path / "cache").rglob("c*.parquet"))
        restore = _restore(flag)
        gone = {**flag["steps"][0], "refs": {"x2": {"kind": "expression", "expr": 'pl.col("zz") * 2'}}}
        assert _refused(client, "/api/flags/selection/restore", {**restore, "steps": [gone]}) == (
            400,
            "Selection flag selection lacks its source column: zz",
        )
        assert client.post("/api/flags/selection/restore", json=restore).json() == {"name": "selection"}
        assert set((tmp_path / "cache").rglob("c*.parquet")) == parts
        _drop_parts(tmp_path)
        assert _values(client, "selection") == FIRST
