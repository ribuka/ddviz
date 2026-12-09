"""Tests of the transforms' routes (Issue #558; the flags of duplicates, Issue #559; a join, `test_viewer_join_api.py`; a save, `test_viewer_save_api.py`), with a broker that answers the tasks with the children's code in this process.

A test may hold the writing of a column until it lets it go, to send other
requests meanwhile, and may put a transform in the server's list itself (a
readable one, as a join's will be).
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ddviewer.compute.tasks import answer
from ddviewer.server import duplicates
from ddviewer.server.api_table import TableAnswers, table_router
from ddviewer.server.api_transforms import transforms_router
from ddviewer.server.transforms import Transforms
from ddviewer.shared.tasks import (
    DUPLICATE_WRITE,
    EXPRESSION_WRITE,
    JOIN,
    SAVE,
    TableTask,
)
from ddviewer.shared.transforms import (
    Transform,
    partial_file,
    transform_file,
    work_folder,
)

#: Runs a request while the test sends others.
THREADS = ThreadPoolExecutor(1)
#: How long a test waits for a request held, in seconds.
WAIT = 30


class _InProcess:
    """A broker that answers each task with the children's code; a write waits for `release` when `hold` is set."""

    def __init__(self) -> None:
        self.hold = False
        self.release = threading.Event()
        self.writing = threading.Event()
        self.ops: list[tuple[str, str]] = []
        self._cancelled = threading.Event()

    async def run(self, pool: str, task: dict, seq: int | None) -> dict:
        self.ops.append((pool, task["op"]))
        if task["op"] in (EXPRESSION_WRITE, DUPLICATE_WRITE, JOIN, SAVE) and self.hold:
            # A child half way: its partial file is there (a save's own
            # temporary name), and the working folder of a flag of
            # duplicates or a join.
            partial = Path(task["path"]) if task["op"] == SAVE else partial_file(task["path"])
            partial.parent.mkdir(parents=True, exist_ok=True)
            partial.write_bytes(b"half")
            if task["op"] in (DUPLICATE_WRITE, JOIN):
                (work_folder(task["path"]) / "duplicates").mkdir(parents=True)
                (work_folder(task["path"]) / "duplicates" / "0.parquet").write_bytes(b"half")
            self.writing.set()
            while not self.release.is_set() and not self._cancelled.is_set():
                await asyncio.sleep(0.01)
            if self._cancelled.is_set():
                return {"type": "cancelled"}
            partial.unlink()
        return {"type": "done", "answer": answer(task)}

    async def cancel_pool(self, pool: str) -> None:
        self.ops.append((pool, "cancel"))
        if self.writing.is_set():
            self._cancelled.set()


@pytest.fixture
def table(tmp_path: Path) -> tuple[str, ...]:
    """Write a file of 12 rows in row groups of 5: ``n`` 0 to 11, ``x`` floats with NaN, ``s`` text."""
    path = tmp_path / "data" / "t.parquet"
    path.parent.mkdir()
    pl.DataFrame(
        {"n": list(range(12)), "x": [float("nan") if i % 4 == 0 else i / 4 for i in range(12)], "s": [f"v{i}" for i in range(12)]}
    ).write_parquet(path, row_group_size=5)
    return (str(path),)


@contextmanager
def _serve(files: tuple[str, ...], cache: Path) -> Generator[tuple[TestClient, _InProcess, Transforms]]:
    """Serve the table's and the transforms' routes until the block ends; give the client, its broker and the server's list."""
    cache.mkdir(exist_ok=True)
    broker = _InProcess()
    holder: list[Transforms] = []

    def make_task(op: str, request: dict) -> TableTask:
        return TableTask(op, files, str(cache), request, holder[0].current())

    answers = TableAnswers(broker, make_task)
    transforms = Transforms(broker, files, cache, answers.info, answers.forget)
    holder.append(transforms)
    app = FastAPI()
    app.include_router(table_router(answers))
    app.include_router(transforms_router(transforms, files[0]))
    with TestClient(app) as client:
        yield client, broker, transforms


def _state(client: TestClient) -> tuple[dict, list[str]]:
    """Return the list of the transforms and the table's columns."""
    listed = client.get("/api/transforms").json()
    info = client.get("/api/table/info").json()
    return listed, [c["name"] for c in info["columns"]]


def _run(files: tuple[str, ...], cache: Path, test: Callable) -> object:
    """Run a test with the client, the broker and the list of a server, and return what it returns."""
    with _serve(files, cache) as served:
        return test(*served)


def _no_files(cache: Path) -> bool:
    """Return whether the transforms' folder holds no file and no folder."""
    folder = cache / "transforms"
    return not folder.exists() or not any(folder.iterdir())


def test_a_column_by_expression_is_made_listed_and_read(table: tuple[str, ...], tmp_path: Path) -> None:
    """200 with its id and column; the list shows it; the table has it last; a second one gets the next id."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> None:
        made = client.post("/api/transforms/expression", json={"expr": 'pl.col("x") * 2', "name": " y "})
        assert (made.status_code, made.json()) == (200, {"id": 1, "columns": [" y "]})
        listed, columns = _state(client)
        assert listed == {"transforms": [{"id": 1, "kind": "expression", "columns": [" y "], "name": " y ", "expr": 'pl.col("x") * 2'}]}
        assert columns == ["n", "x", "s", " y "]
        read = (client.post("/api/table/read", json={"seq": 1, "rows": [3, 7], "columns": [3, 4]})).json()
        assert read["cells"] == [["1.5", None, "2.5", "3"]]
        again = client.post("/api/transforms/expression", json={"expr": 'pl.col("x") * 2', "name": "z"})
        assert again.json() == {"id": 2, "columns": ["z"]}
        assert ("transform", "expression-check") in broker.ops

    _run(table, tmp_path / "cache", test)
    assert sorted(p.name for p in (tmp_path / "cache" / "transforms").iterdir()) == ["1.parquet", "2.parquet"]


@pytest.mark.parametrize(
    ("expr", "name", "message", "placed"),
    [
        ('pl.col("n" *', "y", None, True),
        ('pl.col("n").map_elements(print)', "y", None, True),
        ('pl.col("q") + 1', "y", "Column not found: q", True),
        ('pl.col("m") + 1', "y", '"m" is a column added by an expression or a flag of duplicates and cannot be read.', True),
        ('pl.col("n") + 1', "   ", "Name is required.", False),
        ('pl.col("n") + 1', "\0y", "This name cannot be a column name: \0y", False),
        ('pl.col("n") + 1', "s", 'A column named "s" already exists.', False),
        ('pl.col("n") + 1', "m", 'A column named "m" already exists.', False),
        ('pl.col("n") - "a"', "y", None, False),
        ('pl.col("n").clip(1, 2, 3)', "y", None, False),
    ],
    ids=["syntax", "allow list", "no column", "added column", "blank name", "NUL", "column of the file", "added name", "types", "arguments"],
)
def test_a_wrong_column_is_told_and_refused_leaving_the_table_as_it_was(
    table: tuple[str, ...], tmp_path: Path, expr: str, name: str, message: str | None, placed: bool
) -> None:
    """The check answers ``ok: false`` and the create 400, with the same message and place; the list and the table do not change."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> None:
        client.post("/api/transforms/expression", json={"expr": 'pl.col("n") * 10', "name": "m"})
        before = _state(client)
        check = client.post("/api/transforms/expression/check", json={"expr": expr, "name": name})
        assert check.status_code == 200
        told = check.json()
        assert told["ok"] is False
        if message is not None:
            assert told["message"] == message
        assert (told["start"] is not None) is placed
        assert (told["end"] is not None) is placed
        made = client.post("/api/transforms/expression", json={"expr": expr, "name": name})
        assert made.status_code == 400
        assert made.json() == {"detail": told["message"], "start": told["start"], "end": told["end"]}
        assert _state(client) == before
        return told["message"]

    told = _run(table, tmp_path / "cache", test)
    typed = expr in ('pl.col("n") - "a"', 'pl.col("n").clip(1, 2, 3)')
    if typed:
        assert told.startswith("Types do not match (polars): ")
    if message is None and not typed:
        assert not told.isascii()  # check_expression's own text, in Japanese
    assert sorted(p.name for p in (tmp_path / "cache" / "transforms").iterdir()) == ["1.parquet"]


def test_a_check_that_passes_is_ok(table: tuple[str, ...], tmp_path: Path) -> None:
    """``{"ok": true}``, and nothing is made."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> dict:
        found = (client.post("/api/transforms/expression/check", json={"expr": 'pl.col("s").str.len_chars()', "name": "k"})).json()
        assert (client.get("/api/transforms")).json() == {"transforms": []}
        return found

    assert _run(table, tmp_path / "cache", test) == {"ok": True}
    assert _no_files(tmp_path / "cache")


def test_a_value_that_fails_is_refused_leaving_no_file(table: tuple[str, ...], tmp_path: Path) -> None:
    """400 ``Could not make the column: …`` with polars' first paragraph; no transform, no file."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        before = _state(client)
        made = client.post("/api/transforms/expression", json={"expr": 'pl.col("s").cast(pl.Int64)', "name": "k"})
        return made.status_code, made.json(), before, _state(client)

    status, body, before, after = _run(table, tmp_path / "cache", test)
    assert status == 400
    assert body["detail"].startswith("Could not make the column: ")
    assert after == before
    assert _no_files(tmp_path / "cache")


def test_one_transform_at_a_time(table: tuple[str, ...], tmp_path: Path) -> None:
    """While a column is written, another create, a remove and a check are refused with 409 (``Another transform is running.``)."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> list:
        client.post("/api/transforms/expression", json={"expr": 'pl.col("n") + 1', "name": "a"})
        broker.hold = True
        first = THREADS.submit(client.post, "/api/transforms/expression", json={"expr": 'pl.col("n") + 2', "name": "b"})
        assert broker.writing.wait(WAIT)
        refused = [
            client.post("/api/transforms/expression", json={"expr": 'pl.col("n") + 3', "name": "c"}),
            client.delete("/api/transforms/1"),
            client.post("/api/transforms/expression/check", json={"expr": 'pl.col("n") + 3', "name": "c"}),
        ]
        broker.release.set()
        made = first.result(WAIT)
        listed, _ = _state(client)
        return [(r.status_code, r.json()) for r in refused], made.json(), [t["columns"] for t in listed["transforms"]]

    refused, made, columns = _run(table, tmp_path / "cache", test)
    assert refused == [(409, {"detail": "Another transform is running."})] * 3
    assert made == {"id": 2, "columns": ["b"]}
    assert columns == [["a"], ["b"]]


def test_a_cancel_refuses_the_create_and_leaves_no_file(table: tuple[str, ...], tmp_path: Path) -> None:
    """The create is 409 ``cancelled``; its partial file is gone; the list and the table are as before; a cancel with nothing running does nothing."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        idle = client.post("/api/transforms/cancel")
        before = _state(client)
        broker.hold = True
        made = THREADS.submit(client.post, "/api/transforms/expression", json={"expr": 'pl.col("n") + 2', "name": "b"})
        assert broker.writing.wait(WAIT)
        assert partial_file(transform_file(tmp_path / "cache", 1)).exists()
        cancel = client.post("/api/transforms/cancel")
        refused = made.result(WAIT)
        return idle, cancel, refused, before, _state(client), broker.ops

    idle, cancel, refused, before, after, ops = _run(table, tmp_path / "cache", test)
    assert (idle.status_code, idle.content) == (204, b"")
    assert ops.count(("transform", "cancel")) == 1
    assert (cancel.status_code, refused.status_code, refused.json()) == (204, 409, {"detail": "cancelled"})
    assert after == before
    assert _no_files(tmp_path / "cache")


def test_a_cancel_before_the_write_refuses_the_create(table: tuple[str, ...], tmp_path: Path) -> None:
    """A cancel that comes while the expression is checked makes no column."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        run = broker.run

        async def cancelled_while_checking(pool: str, task: dict, seq: int | None) -> dict:
            if task["op"] == "expression-check":
                await transforms.cancel()
            return await run(pool, task, seq)

        broker.run = cancelled_while_checking
        made = client.post("/api/transforms/expression", json={"expr": 'pl.col("n") + 2', "name": "b"})
        return made.status_code, made.json(), _state(client), broker.ops

    status, body, (listed, columns), ops = _run(table, tmp_path / "cache", test)
    assert (status, body) == (409, {"detail": "cancelled"})
    assert (listed, columns) == ({"transforms": []}, ["n", "x", "s"])
    assert ("transform", "expression-write") not in ops


def test_a_cancel_while_the_write_is_handed_to_the_pool_refuses_the_create(table: tuple[str, ...], tmp_path: Path) -> None:
    """A cancel that kills nothing (the write not running yet) still makes the create 409 ``cancelled``, and the column written is removed."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        run = broker.run

        async def cancelled_while_handed(pool: str, task: dict, seq: int | None) -> dict:
            if task["op"] == EXPRESSION_WRITE:
                await transforms.cancel()
            return await run(pool, task, seq)

        broker.run = cancelled_while_handed
        made = client.post("/api/transforms/expression", json={"expr": 'pl.col("n") + 2', "name": "b"})
        return made.status_code, made.json(), _state(client), broker.ops

    status, body, (listed, columns), ops = _run(table, tmp_path / "cache", test)
    assert (status, body) == (409, {"detail": "cancelled"})
    assert ("transform", "expression-write") in ops
    assert (listed, columns) == ({"transforms": []}, ["n", "x", "s"])
    assert _no_files(tmp_path / "cache")


def test_a_removed_column_leaves_the_table_and_its_file_goes(table: tuple[str, ...], tmp_path: Path) -> None:
    """204; the list is empty, the table has the file's columns only, and the transform's file is removed."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        client.post("/api/transforms/expression", json={"expr": 'pl.col("n") + 1', "name": "a"})
        assert transform_file(tmp_path / "cache", 1).exists()
        removed = client.delete("/api/transforms/1")
        read = (client.post("/api/table/read", json={"seq": 1, "rows": [0, 2], "columns": [0, 3]})).json()
        return removed, _state(client), read

    removed, (listed, columns), read = _run(table, tmp_path / "cache", test)
    assert (removed.status_code, removed.content) == (204, b"")
    assert (listed, columns) == ({"transforms": []}, ["n", "x", "s"])
    assert read["cells"] == [["0", "1"], ["nan", "0.25"], ["v0", "v1"]]
    assert _no_files(tmp_path / "cache")


def test_an_unknown_id_is_404(table: tuple[str, ...], tmp_path: Path) -> None:
    """No transform of that id: 404, and the list does not change."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        client.post("/api/transforms/expression", json={"expr": 'pl.col("n") + 1', "name": "a"})
        removed = client.delete("/api/transforms/7")
        return removed.status_code, removed.json(), (client.get("/api/transforms")).json()

    status, body, listed = _run(table, tmp_path / "cache", test)
    assert (status, body) == (404, {"detail": "Transform 7 was not found."})
    assert [t["id"] for t in listed["transforms"]] == [1]


def test_a_column_another_transform_reads_is_removed_after_it(table: tuple[str, ...], tmp_path: Path) -> None:
    """A readable transform put in the list (as a join's columns will be) is read by a column by expression: removing it is 409 until that one is removed."""
    cache = tmp_path / "cache"
    joined_path = transform_file(cache, 1)
    joined_path.parent.mkdir(parents=True)
    pl.DataFrame({"j": [i * 100 for i in range(12)]}).write_parquet(joined_path)

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        joined = Transform(1, "expression", {"name": "j", "expr": "-"}, ("j",), ("n",), str(joined_path), readable=True)
        transforms._list.append(joined)
        transforms._last_id = 1
        made = client.post("/api/transforms/expression", json={"expr": 'pl.col("j") + 1', "name": "k"})
        read = (client.post("/api/table/read", json={"seq": 1, "rows": [0, 3], "columns": [4, 5]})).json()
        refused = client.delete("/api/transforms/1")
        after_refusal = _state(client)
        later = client.delete("/api/transforms/2")
        first = client.delete("/api/transforms/1")
        return made.json(), read, refused, after_refusal, later.status_code, first.status_code, _state(client)

    made, read, refused, (listed, columns), later, first, after = _run(table, cache, test)
    assert made == {"id": 2, "columns": ["k"]}
    assert read["cells"] == [["1", "101", "201"]]
    assert (refused.status_code, refused.json()) == (409, {"detail": '"k" reads "j". Remove it first.'})
    assert [t["id"] for t in listed["transforms"]] == [1, 2]
    assert columns == ["n", "x", "s", "j", "k"]
    assert (later, first) == (204, 204)
    assert after == ({"transforms": []}, ["n", "x", "s"])


def test_a_flag_of_duplicates_is_made_listed_and_read(table: tuple[str, ...], tmp_path: Path) -> None:
    """200 with its id and column; the list shows its columns and values; the table has it last; a blank name takes the next free one."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> None:
        made = client.post("/api/transforms/duplicate", json={"columns": ["x"], "labels": None, "name": None})
        assert (made.status_code, made.json()) == (200, {"id": 1, "columns": ["duplicated"]})
        again = client.post("/api/transforms/duplicate", json={"columns": ["x", "n"], "labels": [" twice ", "once"], "name": "  "})
        assert again.json() == {"id": 2, "columns": ["duplicated_2"]}
        named = client.post("/api/transforms/duplicate", json={"columns": ["s"], "name": " d "})
        assert named.json() == {"id": 3, "columns": [" d "]}
        listed, columns = _state(client)
        assert listed["transforms"][:2] == [
            {"id": 1, "kind": "duplicate", "columns": ["duplicated"], "name": "duplicated", "subset": ["x"], "labels": ["duplicated", "unique"]},
            {"id": 2, "kind": "duplicate", "columns": ["duplicated_2"], "name": "duplicated_2", "subset": ["x", "n"], "labels": ["twice", "once"]},
        ]
        assert columns == ["n", "x", "s", "duplicated", "duplicated_2", " d "]
        read = (client.post("/api/table/read", json={"seq": 1, "rows": [3, 6], "columns": [3, 6]})).json()
        # x is NaN in rows 0, 4 and 8 only, and NaN equals NaN.
        assert read["cells"] == [["unique", "duplicated", "unique"], ["once", "once", "once"], ["unique"] * 3]
        assert ("transform", DUPLICATE_WRITE) in broker.ops

    _run(table, tmp_path / "cache", test)
    assert sorted(p.name for p in (tmp_path / "cache" / "transforms").iterdir()) == ["1.parquet", "2.parquet", "3.parquet"]


def test_the_columns_a_transform_may_read_leave_out_the_unreadable_ones(table: tuple[str, ...], tmp_path: Path) -> None:
    """``GET /api/transforms/columns`` lists the files' columns and a readable transform's, in the table's order, without a column by expression or a flag of duplicates."""
    cache = tmp_path / "cache"
    joined_path = transform_file(cache, 1)
    joined_path.parent.mkdir(parents=True)
    pl.DataFrame({"j": list(range(12))}).write_parquet(joined_path)

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> dict:
        transforms._list.append(Transform(1, "expression", {"name": "j", "expr": "-"}, ("j",), (), str(joined_path), readable=True))
        transforms._last_id = 1
        client.post("/api/transforms/expression", json={"expr": 'pl.col("n") + 1', "name": "m"})
        client.post("/api/transforms/duplicate", json={"columns": ["j"]})
        return client.get("/api/transforms/columns").json()

    assert _run(table, cache, test) == {"columns": ["n", "x", "s", "j"]}


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"columns": []}, "Choose one column or more."),
        ({"columns": ["n", "s", "n"]}, '"n" is chosen twice.'),
        ({"columns": ["n", "q"]}, "Column not found: q"),
        ({"columns": ["m"]}, '"m" is a column added by an expression or a flag of duplicates and cannot be read.'),
        ({"columns": ["m", "q", "m"]}, '"m" is chosen twice.'),
        ({"columns": ["m", "q"]}, "Column not found: q"),
        ({"columns": ["duplicated"]}, '"duplicated" is a column added by an expression or a flag of duplicates and cannot be read.'),
        ({"columns": ["x"], "labels": ["  ", "u"]}, "The values must not be empty."),
        ({"columns": ["x"], "labels": [" a ", "a"]}, "The two values must differ."),
        ({"columns": ["s", "n"]}, "The same flag of duplicates already exists: duplicated"),
        ({"columns": ["x"], "name": "\0y"}, "This name cannot be a column name: \0y"),
        ({"columns": ["x"], "name": "s"}, 'A column named "s" already exists.'),
        ({"columns": ["x"], "name": "duplicated"}, 'A column named "duplicated" already exists.'),
    ],
    ids=["no column", "twice", "no such column", "expression", "twice before not found", "not found before unreadable", "flag", "empty value", "same values", "same flag", "NUL", "column of the file", "added name"],
)
def test_a_wrong_flag_of_duplicates_is_refused_leaving_the_table_as_it_was(
    table: tuple[str, ...], tmp_path: Path, body: dict, message: str
) -> None:
    """400 with what is wrong; the list, the table and the transforms' files do not change."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        client.post("/api/transforms/expression", json={"expr": 'pl.col("n") * 10', "name": "m"})
        client.post("/api/transforms/duplicate", json={"columns": ["n", "s"]})
        before = _state(client)
        made = client.post("/api/transforms/duplicate", json=body)
        return made.status_code, made.json(), before, _state(client)

    status, answered, before, after = _run(table, tmp_path / "cache", test)
    assert (status, answered) == (400, {"detail": message})
    assert after == before
    assert sorted(p.name for p in (tmp_path / "cache" / "transforms").iterdir()) == ["1.parquet", "2.parquet"]


def test_a_flag_over_more_rows_than_the_limit_is_refused(table: tuple[str, ...], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With the limit at 11 rows, the table's 12 are refused before any task, and nothing changes; at 12 rows it is made."""
    monkeypatch.setattr(duplicates, "MAX_ROWS", 11)

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        before = _state(client)
        refused = client.post("/api/transforms/duplicate", json={"columns": ["n"]})
        after = _state(client)
        monkeypatch.setattr(duplicates, "MAX_ROWS", 12)
        made = client.post("/api/transforms/duplicate", json={"columns": ["n"]})
        return refused.status_code, refused.json(), before, after, made.status_code, broker.ops

    status, answered, before, after, made, ops = _run(table, tmp_path / "cache", test)
    assert (status, answered) == (400, {"detail": "A flag of duplicates takes at most 11 rows (12 rows)."})
    assert after == before
    assert ops.count(("transform", DUPLICATE_WRITE)) == 1
    assert made == 200


def test_a_flag_the_child_cannot_make_is_refused_leaving_no_file(
    table: tuple[str, ...], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full disk (the flagging raises) is 400 ``Could not make the flag of duplicates: <first paragraph>``; no transform, no file, no working folder."""

    def full(*args: object, **kwargs: object) -> None:
        raise OSError("No space left on device\n\nThe rest of the message.")

    monkeypatch.setattr("ddviewer.compute.duplicates.plh.flag_duplicates_on_disk", full)

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        before = _state(client)
        made = client.post("/api/transforms/duplicate", json={"columns": ["n"]})
        return made.status_code, made.json(), before, _state(client)

    status, answered, before, after = _run(table, tmp_path / "cache", test)
    assert (status, answered) == (400, {"detail": "Could not make the flag of duplicates: No space left on device"})
    assert after == before
    assert _no_files(tmp_path / "cache")


def test_a_cancel_refuses_the_flag_and_leaves_no_file_and_no_working_folder(table: tuple[str, ...], tmp_path: Path) -> None:
    """While the flag is written (its partial file and working folder there), another transform is 409 busy; a cancel makes it 409 ``cancelled`` and leaves nothing under ``transforms``."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        before = _state(client)
        broker.hold = True
        made = THREADS.submit(client.post, "/api/transforms/duplicate", json={"columns": ["n", "x"]})
        assert broker.writing.wait(WAIT)
        path = transform_file(tmp_path / "cache", 1)
        assert partial_file(path).exists()
        assert (work_folder(path) / "duplicates").is_dir()
        busy = client.post("/api/transforms/duplicate", json={"columns": ["s"]})
        cancel = client.post("/api/transforms/cancel")
        refused = made.result(WAIT)
        return busy, cancel, refused, before, _state(client)

    busy, cancel, refused, before, after = _run(table, tmp_path / "cache", test)
    assert (busy.status_code, busy.json()) == (409, {"detail": "Another transform is running."})
    assert (cancel.status_code, refused.status_code, refused.json()) == (204, 409, {"detail": "cancelled"})
    assert after == before
    assert _no_files(tmp_path / "cache")
