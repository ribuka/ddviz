"""The flags of duplicates: make, refuse, use, write again, cancel and make again from a file of the drawing settings (`ddviz.server.source.Source.create_duplicate_flag`, Issue #538)."""

from __future__ import annotations

import asyncio
import io
import json
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

import polars as pl
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from ddviz.server.broker import TaskEnd
from ddviz.server.join import Join
from ddviz.server.settings import CacheSettings
from ddviz.server.source import Source
from ddviz.shared.cache import ColumnCache
from ddviz.shared.manifest import write_manifest
from ddviz.shared.tasks import JoinTask
from tests.server.test_flags import drawn_and_hovered, renamed
from tests.server.test_source_columns import (
    plot_body,
    selected_table,
    table_values,
    wait_shares,
    write_parquet_file,
)

XY = {"x": ["x"], "y": ["y"]}
#: The flag of duplicates of ``id`` and ``day`` the tests make, and the column
#: of the input holding its values, found by polars apart (`_expected`).
FLAG = "dupflag"
COPY = "dupcol"
#: The input's columns, with ``source`` and ``filename`` of its 2 files.
COLUMNS = ["x", "y", "id", "day", COPY, "source", "filename"]
#: The rows of the 2 files: ``(1, mon)`` twice in a; ``(None, wed)`` once in
#: each; the others once.
IDS = [[1, 2, 1, 3, 4, None], [2, 1, 5, None, 6]]
DAYS = [["mon", "mon", "mon", "tue", None, "wed"], ["tue", "wed", "mon", "wed", None]]
ROWS = 11


def _expected(columns: list[str], labels: tuple[str, str] = ("duplicated", "unique")) -> list[str]:
    """Return the values of a flag of duplicates of `columns`: polars' ``is_duplicated`` over both files one after another."""
    frame = pl.DataFrame({"id": IDS[0] + IDS[1], "day": DAYS[0] + DAYS[1]}, schema={"id": pl.Int64, "day": pl.String})
    flagged = frame.select(pl.struct(columns).is_duplicated())[:, 0].to_list()
    return [labels[0] if f else labels[1] for f in flagged]


@pytest.fixture
def data(tmp_path: Path) -> Path:
    """Return a folder of 2 files, 11 rows: x and y 0 to 10, ``id`` and ``day`` with nulls and rows repeated across the files, and ``dupcol`` the values of their flag of duplicates."""
    root = tmp_path / "data"
    want = _expected(["id", "day"])
    start = 0
    for name, ids, days in zip(("a.parquet", "b.parquet"), IDS, DAYS, strict=True):
        rows = range(start, start + len(ids))
        frame = pl.DataFrame(
            {
                "x": [float(i) for i in rows],
                "y": [float(i) for i in rows],
                "id": ids,
                "day": days,
                COPY: want[start : start + len(ids)],
            },
            schema={"x": pl.Float64, "y": pl.Float64, "id": pl.Int64, "day": pl.String, COPY: pl.String},
        )
        write_parquet_file(root / name, frame)
        start += len(ids)
    return root


def _create(client: TestClient, **body: object) -> str:
    """Make a flag of duplicates and return its name."""
    response = client.post("/api/flags/duplicate", json=body)
    assert response.status_code == 200, response.text
    return response.json()["name"]


def _refused(client: TestClient, path: str, body: dict) -> tuple[int, str]:
    response = client.post(path, json=body)
    return response.status_code, response.json()["detail"]


def _names(client: TestClient) -> list[str]:
    return [c["name"] for c in client.get("/api/schema").json()]


def _values(client: TestClient, name: str) -> list[str | None]:
    """Return the values of `name` in every row, from the selection table."""
    task = plot_body(client, XY)["meta"]["task"]
    return table_values(selected_table(client, task))[name]


def _drop_parts(tmp_path: Path) -> None:
    """Remove every part of the column cache: the flags' are written again when read."""
    for part in (tmp_path / "cache").rglob("c*.parquet"):
        part.unlink()


# ---- made, listed, named (Issue #538) ----


def test_a_flag_of_duplicates_is_listed_as_a_string_flag_of_every_row(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """Its schema is a string flag; ``/api/columns`` tells its definition and counts every row; its values are polars' ``is_duplicated`` over every file."""
    with serve([data]) as client:
        assert _create(client, columns=["id", "day"]) == "duplicated"
        schema = client.get("/api/schema").json()
        assert schema[-1] == {
            "name": "duplicated",
            "dtype": "String",
            "numeric": False,
            "temporal": None,
            "joined": False,
            "flag": True,
        }
        # The counts are None until the non-null values after Load are counted.
        wait_shares(client)
        listed = client.get("/api/columns", params={"kind": "categorical"}).json()
        assert listed["flags"]["duplicated"] == {
            "kind": "duplicate",
            "columns": ["id", "day"],
            "labels": ["duplicated", "unique"],
        }
        found = {c["name"]: c for c in listed["columns"]}
        assert found["duplicated"]["nonnull"] == ROWS
        kinds = client.post("/api/column-kinds", json={"names": ["duplicated"]}).json()
        assert kinds == {"duplicated": "categorical"}
        assert _values(client, "duplicated") == _expected(["id", "day"])


def test_names_and_values_by_default_and_given(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """The default names are ``duplicated``, ``duplicated_2``; a name given is kept with its white space; values given replace the defaults; values alone differing make another flag."""
    with serve([data]) as client:
        assert _create(client, columns=["id"]) == "duplicated"
        assert _create(client, columns=["day"], name="  ") == "duplicated_2"
        assert _create(client, columns=["id", "day"], name=" 重複 ") == " 重複 "
        assert _create(client, columns=["id"], labels=["dup", "one"]) == "duplicated_3"
        assert _values(client, "duplicated") == _expected(["id"])
        assert _values(client, "duplicated_3") == _expected(["id"], ("dup", "one"))
        assert _names(client)[-4:] == ["duplicated", "duplicated_2", " 重複 ", "duplicated_3"]


#: A flag of duplicates refused: the body and the reason, after the flag `FLAG` of ``id`` and ``day`` is made.
REFUSED = [
    ({"columns": []}, "Pick one or more columns"),
    ({"columns": ["id", "day", "id"]}, "Column picked twice: id"),
    ({"columns": ["id", "none"]}, "Column not in the data: none"),
    ({"columns": ["id", FLAG]}, f"Not for flag columns: {FLAG}"),
    ({"columns": ["x"], "labels": ["a", " "]}, "Enter the value labels"),
    ({"columns": ["x"], "labels": [" a", "a "]}, "Make the two value labels different"),
    ({"columns": ["x"], "labels": ["a"]}, "Make the value labels two strings"),
    ({"columns": ["x"], "labels": "a"}, "Make the value labels two strings"),
    ({"columns": ["x"], "name": "id"}, "Column name already exists: id"),
    ({"columns": ["x"], "name": FLAG}, f"Column name already exists: {FLAG}"),
    ({"columns": ["x"], "name": "\0a"}, "Not a usable column name: \0a"),
    ({"columns": ["id", "day"]}, f"The same flag already exists: {FLAG}"),
    ({"columns": ["day", "id"], "name": "other"}, f"The same flag already exists: {FLAG}"),
    ({"columns": ["day", "id"], "labels": ["duplicated", "unique"]}, f"The same flag already exists: {FLAG}"),
]


def test_a_flag_that_cannot_be_made_is_refused(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """No column, a column twice, a column the input lacks, a flag column, values blank, alike or of the wrong shape, a name taken or starting with NUL, and a flag of the same columns (in any order) and values are refused, and nothing changes."""
    with serve([data]) as client:
        assert _create(client, columns=["id", "day"], name=FLAG) == FLAG
        # Counted after Load in the background, the counts must not change between the reads.
        wait_shares(client)
        before = client.get("/api/columns").json()
        for body, detail in REFUSED:
            assert _refused(client, "/api/flags/duplicate", body) == (400, detail), body
            assert client.get("/api/columns").json() == before, body
            assert _names(client) == [*COLUMNS, FLAG], body


def test_a_body_of_another_shape_is_refused(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """A key not of the body, or columns not a list of strings, is refused before the source (422)."""
    with serve([data]) as client:
        assert client.post("/api/flags/duplicate", json={"columns": ["id"], "extra": 1}).status_code == 422
        assert client.post("/api/flags/duplicate", json={"columns": "id"}).status_code == 422
        assert _names(client) == COLUMNS


def test_more_rows_than_the_limit_are_refused(
    monkeypatch: pytest.MonkeyPatch, serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """An input of more rows than `MAX_ROWS` is refused with both counts; one of the limit is made."""
    with serve([data]) as client:
        monkeypatch.setattr("ddviz.server.flags.MAX_ROWS", ROWS - 1)
        assert _refused(client, "/api/flags/duplicate", {"columns": ["id"]}) == (
            400,
            "A duplicate flag takes at most 10 rows (11 rows)",
        )
        assert _names(client) == COLUMNS
        monkeypatch.setattr("ddviz.server.flags.MAX_ROWS", ROWS)
        assert _create(client, columns=["id"]) == "duplicated"


# ---- used as any column (Issue #538) ----

#: Encodings drawn with the flag and with the column of its values.
ROLES = [
    {**XY, "color": FLAG},
    {**XY, "symbol": FLAG},
    {"x": [FLAG], "y": ["y"]},
    {"x": [FLAG], "y": ["y"], "elements": ["points", "box"]},
    {**XY, "col": FLAG},
    {**XY, "row": FLAG},
    {**XY, "wrap": FLAG},
]


#: Whether the flag's parts are those written when it is made, or written
#: again after they were removed.
PARTS = ["written", "written-again"]


def _make_flag(client: TestClient, tmp_path: Path, parts: str) -> None:
    """Make the flag of duplicates `FLAG`, which writes its parts; ``written-again``: then remove every part."""
    assert _create(client, columns=["id", "day"], name=FLAG) == FLAG
    if parts == "written-again":
        _drop_parts(tmp_path)


def _save(client: TestClient, task: int, file_format: str) -> pl.DataFrame:
    """Save every column of a plot's drawn rows and read the file back."""
    request = {"format": file_format, "rows": "drawn", "columns": "all", "filters": [], "export": "t"}
    written = client.post(f"/api/plot-data/{task}", json=request)
    assert written.status_code == 200, written.text
    content = client.get(f"/api/plot-data/file/{written.json()['file']}").content
    if file_format == "csv":
        return pl.read_csv(io.BytesIO(content), infer_schema=False)
    return pl.read_parquet(io.BytesIO(content))


def _check_rows(client: TestClient) -> None:
    """Check the flag in the filter's summary and levels, the selection's table and the saved files."""
    want = _expected(["id", "day"])
    summaries = [client.get("/api/summary", params={"column": c}).json() for c in (FLAG, COPY)]
    assert json.loads(json.dumps(summaries[0]).replace(FLAG, COPY)) == summaries[1]
    for query in ("", "dup", "uni"):
        found = [client.get("/api/filter-levels", params={"column": c, "query": query}).json() for c in (FLAG, COPY)]
        assert found[0] == found[1], query
    task = plot_body(client, XY)["meta"]["task"]
    assert table_values(selected_table(client, task))[FLAG] == want
    for file_format in ("parquet", "csv"):
        saved = _save(client, task, file_format)
        assert saved[FLAG].to_list() == saved[COPY].to_list() == want


@pytest.mark.parametrize("parts", PARTS)
def test_the_flag_draws_filters_and_hovers_as_the_column_of_its_values(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path, parts: str
) -> None:
    """The flag draws on Color, Symbol, a categorical X, box plots and the facets, filters and hovers as the column of the values polars finds apart, with its parts written or written again after they were removed.

    Parts written again are drawn on Color only: how the parts come back
    does not depend on where the flag is drawn.
    """
    with serve([data]) as client:
        _make_flag(client, tmp_path, parts)
        for encoding in ROLES if parts == "written" else ROLES[:1]:
            given = {"encoding": encoding, "filters": [{"column": FLAG, "levels": ["duplicated"]}]}
            copied = json.loads(json.dumps(given).replace(FLAG, COPY))
            drawn = [drawn_and_hovered(client, body) for body in (given, copied)]
            assert renamed(drawn[0], {FLAG: COPY}) == renamed(drawn[1], {FLAG: COPY}), encoding


@pytest.mark.parametrize("parts", PARTS)
def test_the_flag_s_values_are_the_series_on_color(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path, parts: str
) -> None:
    """On Color the flag's series are its 2 values, with its parts written or written again after they were removed."""
    with serve([data]) as client:
        _make_flag(client, tmp_path, parts)
        meta = plot_body(client, {**XY, "color": FLAG})["meta"]
        assert meta["series"] == ["duplicated", "unique"]


@pytest.mark.parametrize("parts", PARTS)
def test_the_flag_is_summarized_searched_shown_and_saved_as_the_column_of_its_values(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path, parts: str
) -> None:
    """The flag is summarized, searched, shown in the table and saved as the column of the values polars finds apart, and counts every row, with its parts written or written again after they were removed."""
    with serve([data]) as client:
        _make_flag(client, tmp_path, parts)
        _check_rows(client)
        assert wait_shares(client)[FLAG]["nonnull"] == ROWS


def test_an_expression_does_not_read_the_flag_and_a_join_names_around_it(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path, tmp_path: Path
) -> None:
    """An expression reading the flag is refused; a join by rows names a column like the flag ``_joined``; a joined column makes a flag of duplicates as any."""
    right = write_parquet_file(
        tmp_path / "right.parquet",
        pl.DataFrame({"w": [i % 3 for i in range(ROWS)], "duplicated": [f"r{i}" for i in range(ROWS)]}),
    )
    with serve([data]) as client:
        assert _create(client, columns=["id"]) == "duplicated"
        check = client.post("/api/flags/check", json={"expr": 'pl.col("duplicated") == "unique"', "name": "e"}).json()
        assert check["ok"] is False
        assert check["message"] == "Flag column duplicated cannot be read in an expression. Write it with the original columns"
        assert client.post("/api/join/source", json={"paths": [str(right)]}).status_code == 200
        answer = client.post("/api/join", json={"kind": "rows"})
        assert answer.status_code == 200, answer.text
        assert answer.json()["added"] == ["w", "duplicated_joined"]
        assert _create(client, columns=["w"]) == "duplicated_2"
        assert _values(client, "duplicated_2") == ["duplicated"] * ROWS


# ---- the file of the drawing settings (Issue #538) ----


def test_the_flag_is_saved_and_made_again_alike(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """``source.flags`` holds its definition and name; removed, it is made again from them with the same values; sent again while there, it is refused as the same flag."""
    with serve([data]) as client:
        assert _create(client, columns=["day", "id"], labels=["d", "u"], name=FLAG) == FLAG
        values = _values(client, FLAG)
        saved = client.post("/api/draw-file", json={"settings": {}, "columns": [FLAG]})
        assert saved.status_code == 200, saved.text
        (flag,) = saved.json()["source"]["flags"]
        assert flag == {"kind": "duplicate", "columns": ["day", "id"], "labels": ["d", "u"], "name": FLAG}
        assert saved.json()["columns"] == {FLAG: "categorical"}
        body = {k: flag[k] for k in ("columns", "labels", "name")}
        assert _refused(client, "/api/flags/duplicate", body) == (400, f"The same flag already exists: {FLAG}")
        assert client.post("/api/flags/delete", json={"name": FLAG}).status_code == 200
        assert _create(client, **body) == FLAG
        assert _values(client, FLAG) == values


#: The values of the flag of the selected rows painted through the flag of duplicates.
PAINTED = ["selected" if v == "duplicated" else "unselected" for v in _expected(["id", "day"])]


def _paint_through_the_flag(client: TestClient) -> dict:
    """Make `FLAG`, paint the rows it keeps (``duplicated``) on the flag ``selection`` and return the saved definition of ``selection``."""
    assert _create(client, columns=["id", "day"], name=FLAG) == FLAG
    task = plot_body(client, XY, filters=[{"column": FLAG, "levels": ["duplicated"]}])["meta"]["task"]
    selected = client.post("/api/selection", json={"task": task, "panel": 0, "x_range": [-100, 100], "y_range": [-100, 100]})
    assert selected.status_code == 200, selected.text
    painted = client.post("/api/flags/selection", json={})
    assert painted.json() == {"name": "selection", "merged": False}, painted.text
    saved = client.post("/api/draw-file", json={"settings": {}, "columns": ["selection"]}).json()
    (flag,) = [f for f in saved["source"]["flags"] if f["name"] == "selection"]
    return flag


def test_a_flag_painted_through_a_flag_of_duplicates_keeps_its_definition(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag of the selected rows painted through the flag of duplicates has the rows it keeps, and keeps its definition in ``refs``."""
    with serve([data]) as client:
        flag = _paint_through_the_flag(client)
        assert _values(client, "selection") == PAINTED
        assert flag["steps"][0]["refs"] == {
            FLAG: {"kind": "duplicate", "columns": ["id", "day"], "labels": ["duplicated", "unique"]}
        }


def test_a_flag_of_duplicates_a_step_read_is_made_again(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag of the selected rows painted through the flag of duplicates, made again after both were removed, has the same values, the flag of duplicates written again; one reading a column the input lacks is refused."""
    with serve([data]) as client:
        flag = _paint_through_the_flag(client)
        for name in ("selection", FLAG):
            assert client.post("/api/flags/delete", json={"name": name}).status_code == 200
        _drop_parts(tmp_path)
        restore = {k: flag[k] for k in ("name", "base", "steps")}
        gone = {**flag["steps"][0], "refs": {FLAG: {**flag["steps"][0]["refs"][FLAG], "columns": ["id", "zz"]}}}
        assert _refused(client, "/api/flags/selection/restore", {**restore, "steps": [gone]}) == (
            400,
            "Selection flag selection lacks its source column: zz",
        )
        assert client.post("/api/flags/selection/restore", json=restore).json() == {"name": "selection"}
        assert _values(client, "selection") == PAINTED


# ---- converting, failing and cancelling, with a fake broker (Issue #538) ----


class _Broker:
    """A broker recording the kind of each task it gets with `Source.converting`; the task of the kind `fails` fails.

    The task of the kind `hold` waits until the pool is cancelled, then ends
    cancelled; or, `late`, cancels the work itself and ends done, as a task
    that ended just before the kill.
    """

    def __init__(self, out: Path, fails: str | None = None, hold: str | None = None, late: bool = False) -> None:
        self.out = out
        self.fails = fails
        self.hold = hold
        self.late = late
        self.seen: list[tuple[str, bool]] = []
        self.source: Source | None = None
        self.killed = asyncio.Event()

    async def run(self, task: object, pool: str = "plot") -> TaskEnd:
        self.seen.append((task.KIND, self.source.converting))
        self.out.mkdir(parents=True, exist_ok=True)
        nonnull = dict(zip(task.parts, task.rows, strict=True)) if task.KIND == "duplicate_flag" else {}
        write_manifest(self.out, {"kind": task.KIND, "nonnull": nonnull})
        if self.hold == task.KIND:
            if self.late:
                await self.source.cancel_running()
            else:
                await self.killed.wait()
                return TaskEnd(0, self.out, {"type": "cancelled"})
        if self.fails == task.KIND:
            return TaskEnd(0, self.out, {"type": "error", "message": "TypeError: cannot hash\n\nTraceback: ..."})
        return TaskEnd(0, self.out, {"type": "done"})

    async def cancel(self, pool: str = "plot") -> None:
        assert pool == "plot"
        self.killed.set()


def _source(tmp_path: Path, broker: _Broker) -> Source:
    """Return a source of a column ``k`` not converted yet, of 2 rows, whose tasks `broker` runs."""
    file = write_parquet_file(tmp_path / "a.parquet", pl.DataFrame({"k": [1, 1]}))
    source = Source([str(file)], False, tmp_path / "cache", tmp_path / "index", CacheSettings, broker, tmp_path / "types")
    source._schema = [{"name": "k", "dtype": "Int64", "numeric": True, "temporal": None, "joined": False, "flag": False}]
    source._dtypes = {"k": "Int64"}
    source.rows = [2]
    source.files = [file]
    source.cache = ColumnCache(tmp_path / "cache", [file], [file])
    broker.source = source
    return source


def _schema(source: Source) -> list[str]:
    return [c["name"] for c in source._schema]


def test_the_columns_are_converted_and_the_task_runs_under_the_overlay(tmp_path: Path) -> None:
    """The conversion of the columns and the task run with plots refused; the flag is added after, and plots let again."""
    broker = _Broker(tmp_path / "task")
    source = _source(tmp_path, broker)
    assert asyncio.run(source.create_duplicate_flag(["k"], None, None)) == "duplicated"
    assert broker.seen == [("convert", True), ("duplicate_flag", True)]
    assert source.converting is False
    assert _schema(source) == ["k", "duplicated"]


def test_a_flag_waits_for_a_conversion(tmp_path: Path) -> None:
    """While the plot pool converts, no flag of duplicates is made (409 ``converting``) and no task runs."""
    broker = _Broker(tmp_path / "task")
    source = _source(tmp_path, broker)
    source.converting = True
    with pytest.raises(HTTPException) as caught:
        asyncio.run(source.create_duplicate_flag(["k"], None, None))
    assert (caught.value.status_code, caught.value.detail) == (409, "converting")
    assert broker.seen == []
    assert source.flags == []


def test_a_task_that_fails_is_refused_with_the_first_paragraph_of_its_error(tmp_path: Path) -> None:
    """A task that fails (a type that cannot be hashed) is a 400 with the first paragraph of the worker's error; nothing is added, nothing of the task is left."""
    broker = _Broker(tmp_path / "task", fails="duplicate_flag")
    source = _source(tmp_path, broker)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(source.create_duplicate_flag(["k"], None, None))
    assert (caught.value.status_code, caught.value.detail) == (400, "Could not make the duplicate flag: TypeError: cannot hash")
    assert source.flags == []
    assert _schema(source) == ["k"]
    assert source.converting is False
    assert not broker.out.exists()


@pytest.mark.parametrize("stage", ["convert", "duplicate_flag"])
def test_a_flag_cancelled_while_its_task_runs_is_not_made(tmp_path: Path, stage: str) -> None:
    """Cancelled while the conversion or the task runs, the task is killed: 409 ``cancelled``, no flag, no output of the task, plots let again; no task follows."""
    broker = _Broker(tmp_path / "task", hold=stage)
    source = _source(tmp_path, broker)

    async def made_and_cancelled() -> None:
        making = asyncio.create_task(source.create_duplicate_flag(["k"], None, None))
        while not broker.seen or broker.seen[-1][0] != stage:
            await asyncio.sleep(0)
        await source.cancel_running()
        await making

    with pytest.raises(HTTPException) as caught:
        asyncio.run(made_and_cancelled())
    assert (caught.value.status_code, caught.value.detail) == (409, "cancelled")
    assert [kind for kind, _ in broker.seen][-1] == stage
    assert source.flags == []
    assert _schema(source) == ["k"]
    assert source.converting is False
    assert source.cancelling.running is False
    assert not broker.out.exists()


def _joined_source(tmp_path: Path, broker: _Broker) -> Source:
    """Return `_source` joined by keys to a table of a column ``w`` added as ``w``, whose parts and map are not written yet."""
    source = _source(tmp_path, broker)
    file = write_parquet_file(tmp_path / "b.parquet", pl.DataFrame({"w": [1, 2]}))
    right = Source([str(file)], False, tmp_path / "right", tmp_path / "index", CacheSettings, broker, tmp_path / "types")
    right._dtypes = {"w": "Int64"}
    right.rows = [2]
    right.files = [file]
    right.cache = ColumnCache(tmp_path / "right", [file], [file])
    right.missing = lambda columns: {}
    right.cancelling = source.cancelling
    added = {"name": "w", "dtype": "Int64", "numeric": True, "temporal": None, "joined": True, "flag": False}
    source._schema.append(added)
    source._dtypes["w"] = "Int64"
    keys = [{"left": "k", "right": "w"}]
    maps = [str(tmp_path / "map0.parquet")]
    task = JoinTask(keys, {"k": []}, {"w": []}, [2], 2, maps, "_joined", [])
    source.joined = Join(right, "key", keys, None, None, {"w": "w"}, "j", 2, maps, task)
    return source


@pytest.mark.parametrize("stage", ["join", "join_convert"])
def test_a_flag_of_an_added_column_cancelled_while_it_is_converted_is_not_made(tmp_path: Path, stage: str) -> None:
    """Cancelled while the join task writing the map runs again or the added column is converted, the task is killed: 409 ``cancelled``, no flag, plots let again; no task follows."""
    broker = _Broker(tmp_path / "task", hold=stage)
    source = _joined_source(tmp_path, broker)

    async def made_and_cancelled() -> None:
        making = asyncio.create_task(source.create_duplicate_flag(["w"], None, None))
        while not broker.seen or broker.seen[-1][0] != stage:
            await asyncio.sleep(0)
        await source.cancel_running()
        await asyncio.wait_for(making, 10)  # a task not killed holds on

    with pytest.raises(HTTPException) as caught:
        asyncio.run(made_and_cancelled())
    assert (caught.value.status_code, caught.value.detail) == (409, "cancelled")
    assert [kind for kind, _ in broker.seen][-1] == stage
    assert source.flags == []
    assert source.converting is False
    assert not broker.out.exists()


def test_a_flag_cancelled_after_its_task_ended_is_made(tmp_path: Path) -> None:
    """Cancelled once its task ended done, the flag is made: nothing is undone after the last task."""
    broker = _Broker(tmp_path / "task", hold="duplicate_flag", late=True)
    source = _source(tmp_path, broker)
    assert asyncio.run(source.create_duplicate_flag(["k"], None, None)) == "duplicated"
    assert _schema(source) == ["k", "duplicated"]
    assert source.converting is False


def test_cancel_does_nothing_when_nothing_runs(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """``POST /api/flags/duplicate/cancel`` answers 204 with nothing running, and the next flag is made."""
    with serve([data]) as client:
        assert client.post("/api/flags/duplicate/cancel").status_code == 204
        assert _create(client, columns=["id"]) == "duplicated"


def test_a_flag_whose_column_is_gone_is_refused_when_written_again(tmp_path: Path) -> None:
    """A flag of duplicates whose column the input no longer has is refused when its parts are written again."""
    broker = _Broker(tmp_path / "task")
    source = _source(tmp_path, broker)
    asyncio.run(source.create_duplicate_flag(["k"], None, None))
    del source._dtypes["k"]
    with pytest.raises(HTTPException) as caught:
        asyncio.run(source._convert_flags({"duplicated": [0]}, "plot"))
    assert (caught.value.status_code, caught.value.detail) == (400, "Duplicate flag duplicated lacks its source column: k")
