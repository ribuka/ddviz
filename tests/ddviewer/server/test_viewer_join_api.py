"""Tests of the routes of a join (Issue #560), with a broker that answers the tasks with the children's code in this process (`test_viewer_transforms_api._InProcess`)."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient

from ddviewer.server.transforms import Transforms
from ddviewer.shared.tasks import JOIN, JOIN_SOURCE
from ddviewer.shared.transforms import partial_file, transform_file, work_folder
from tests.ddviewer.server.test_viewer_transforms_api import (
    THREADS,
    WAIT,
    _InProcess,
    _no_files,
    _run,
    _state,
)

KEY = {"kind": "key", "keys": [{"left": "n", "right": "k"}]}


@pytest.fixture
def table(tmp_path: Path) -> tuple[str, ...]:
    """Write a file of 12 rows in row groups of 5: ``n`` 0 to 11, ``x`` i / 4, ``s`` ``v0`` to ``v11``."""
    path = tmp_path / "data" / "t.parquet"
    path.parent.mkdir()
    pl.DataFrame({"n": list(range(12)), "x": [i / 4 for i in range(12)], "s": [f"v{i}" for i in range(12)]}).write_parquet(
        path, row_group_size=5
    )
    return (str(path),)


def _folder(tmp_path: Path, name: str, *frames: pl.DataFrame) -> str:
    """Write `frames` as the files of a folder, and return its path."""
    folder = tmp_path / name
    folder.mkdir()
    for i, frame in enumerate(frames):
        frame.write_parquet(folder / f"{i}.parquet")
    return str(folder)


@pytest.fixture
def joined(tmp_path: Path) -> str:
    """Write a joined table of 2 files: ``k`` 0, 3, 6 then 9, 12, 15 (Int32); ``v`` k * 10; ``s`` the table's ``s`` of row ``k`` (``w`` past it)."""
    keys = [0, 3, 6, 9, 12, 15]
    frame = pl.DataFrame(
        {"k": keys, "v": [k * 10.0 for k in keys], "s": [f"v{k}" if k < 12 else "w" for k in keys]},
        schema={"k": pl.Int32, "v": pl.Float64, "s": pl.String},
    )
    return _folder(tmp_path, "joined", frame.head(3), frame.tail(3))


def test_a_join_by_keys_is_made_listed_and_read(table: tuple[str, ...], joined: str, tmp_path: Path) -> None:
    """The joined table is read; the join answers its columns, rows, matched rows and the column of the same values left out; the list shows it; the table and the columns a transform may read have its columns."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> None:
        source = client.post("/api/transforms/join/source", json={"path": joined})
        assert (source.status_code, source.json()) == (
            200,
            {
                "path": joined,
                "rows": 6,
                "columns": [{"name": "k", "type": "i32"}, {"name": "v", "type": "f64"}, {"name": "s", "type": "str"}],
            },
        )
        made = client.post("/api/transforms/join", json=KEY)
        assert (made.status_code, made.json()) == (
            200,
            {"id": 1, "columns": ["_joined", "v"], "rows": 12, "matched": 4, "skipped": ["s"]},
        )
        listed, columns = _state(client)
        assert listed == {
            "transforms": [
                {"id": 1, "kind": "join", "columns": ["_joined", "v"], "path": joined, "by": "key", "keys": [{"left": "n", "right": "k"}]}
            ]
        }
        assert columns == ["n", "x", "s", "_joined", "v"]
        read = client.post("/api/table/read", json={"seq": 1, "rows": [2, 7], "columns": [3, 5]}).json()
        assert read["cells"] == [["left_only", "both", "left_only", "left_only", "both"], [None, "30", None, None, "60"]]
        assert client.get("/api/transforms/columns").json() == {"columns": ["n", "x", "s", "_joined", "v"]}
        assert ("transform", JOIN_SOURCE) in broker.ops
        assert ("transform", JOIN) in broker.ops

    _run(table, tmp_path / "cache", test)
    assert sorted(p.name for p in (tmp_path / "cache" / "transforms").iterdir()) == ["1.parquet"]


def test_a_join_by_rows_is_read_from_the_joined_table_without_a_file(table: tuple[str, ...], tmp_path: Path) -> None:
    """By rows, the columns added hold the joined table's rows in order, named apart from the table's; no file is written."""
    frame = pl.DataFrame({"n": [100 + i for i in range(12)], "r": [f"r{i}" for i in range(12)]})
    rows = _folder(tmp_path, "rows", frame.head(7), frame.tail(5))

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        client.post("/api/transforms/join/source", json={"path": rows})
        made = client.post("/api/transforms/join", json={"kind": "rows"}).json()
        read = client.post("/api/table/read", json={"seq": 1, "rows": [5, 8], "columns": [3, 5]}).json()
        return made, _state(client), read

    made, (listed, columns), read = _run(table, tmp_path / "cache", test)
    assert made == {"id": 1, "columns": ["n_joined", "r"], "rows": 12, "matched": 12, "skipped": []}
    assert listed["transforms"][0]["by"] == "rows"
    assert listed["transforms"][0]["keys"] == []
    assert columns == ["n", "x", "s", "n_joined", "r"]
    assert read["cells"] == [["105", "106", "107"], ["r5", "r6", "r7"]]
    assert _no_files(tmp_path / "cache")


def _sources(tmp_path: Path, joined: str) -> dict[str, str]:
    """Write the joined tables the refusals read, by name."""
    return {
        "joined": joined,
        "duplicates": _folder(tmp_path, "dup", pl.DataFrame({"k": [1, 2, 2, 5, 5, 5, None, None]})),
        "same": _folder(tmp_path, "same", pl.DataFrame({"x": [i / 4 for i in range(12)], "s": [f"v{i}" for i in range(12)]})),
        "nested": _folder(tmp_path, "nested", pl.DataFrame({"k": [[1]], "b": [b"1"]})),
    }


@pytest.mark.parametrize(
    ("source", "body", "status", "detail"),
    [
        ("joined", {"kind": "outer", "keys": []}, 400, "Unknown kind: outer"),
        ("joined", {"kind": "key", "keys": []}, 400, "A join by keys needs keys."),
        ("joined", {"kind": "rows", "keys": [{"left": "n", "right": "k"}]}, 400, "A join by rows takes no keys."),
        ("joined", {"kind": "key", "keys": [{"left": "n", "right": "k"}, {"left": "n", "right": "v"}]}, 400, '"n" of the table is used twice.'),
        ("joined", {"kind": "key", "keys": [{"left": "n", "right": "k"}, {"left": "s", "right": "k"}]}, 400, '"k" of the joined table is used twice.'),
        ("joined", {"kind": "key", "keys": [{"left": "q", "right": "k"}]}, 400, "Column not found: q"),
        ("joined", {"kind": "key", "keys": [{"left": "m", "right": "k"}]}, 400, "Column not found: m"),
        ("joined", {"kind": "key", "keys": [{"left": "n", "right": "q"}]}, 400, "Column not found: q"),
        ("nested", {"kind": "key", "keys": [{"left": "n", "right": "k"}]}, 400, '"k" cannot be a key (List(Int64)).'),
        ("nested", {"kind": "key", "keys": [{"left": "n", "right": "b"}]}, 400, "Key types do not match: n (Int64) and b (Binary)."),
        ("duplicates", {"kind": "key", "keys": [{"left": "n", "right": "k"}]}, 400, "Keys are duplicated in the joined table: 2 sets (e.g. 2, 5)"),
        ("joined", {"kind": "rows"}, 400, "Row counts differ: 12 rows in the table, 6 rows in the joined table."),
        ("same", {"kind": "rows"}, 400, "No column to add: every column of the joined table is in the table with the same values."),
    ],
    ids=[
        "kind", "no keys", "keys by rows", "left twice", "right twice", "no left", "added left", "no right",
        "nested", "types", "duplicates", "rows", "nothing to add",
    ],
)
def test_a_wrong_join_is_refused_leaving_the_table_as_it_was(
    table: tuple[str, ...], joined: str, tmp_path: Path, source: str, body: dict, status: int, detail: str
) -> None:
    """Each refusal is told with its status; the list and the table do not change, and only the column by expression's file is left."""
    path = _sources(tmp_path, joined)[source]

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        client.post("/api/transforms/expression", json={"expr": 'pl.col("n") * 10', "name": "m"})
        assert client.post("/api/transforms/join/source", json={"path": path}).status_code == 200
        before = _state(client)
        refused = client.post("/api/transforms/join", json=body)
        return refused, before, _state(client)

    refused, before, after = _run(table, tmp_path / "cache", test)
    assert (refused.status_code, refused.json()) == (status, {"detail": detail})
    assert after == before
    assert sorted(p.name for p in (tmp_path / "cache" / "transforms").iterdir()) == ["1.parquet"]


def test_a_join_before_the_joined_table_is_read_is_409(table: tuple[str, ...], tmp_path: Path) -> None:
    """No joined table read: 409, and nothing changes."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        before = _state(client)
        return client.post("/api/transforms/join", json=KEY), before, _state(client)

    refused, before, after = _run(table, tmp_path / "cache", test)
    assert (refused.status_code, refused.json()) == (409, {"detail": "Choose the joined table first."})
    assert after == before


@pytest.mark.parametrize(
    ("name", "detail"),
    [("missing", '"{path}" was not found.'), ("empty", 'No .parquet files in "{path}" or its subfolders.'), ("blank", '"{path}" was not found.')],
)
def test_a_path_that_cannot_be_opened_is_refused_and_forgets_the_joined_table(
    table: tuple[str, ...], joined: str, tmp_path: Path, name: str, detail: str
) -> None:
    """A path missing, a folder without Parquet, or a blank path (which would name the current folder) is refused as the Viewer refuses to open it; the joined table read before is then forgotten."""
    path = "  " if name == "blank" else tmp_path / name
    if name == "empty":
        path.mkdir()
        (path / "notes.txt").write_text("x", encoding="utf-8")

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        client.post("/api/transforms/join/source", json={"path": joined})
        refused = client.post("/api/transforms/join/source", json={"path": str(path)})
        return refused, client.post("/api/transforms/join", json=KEY)

    refused, join = _run(table, tmp_path / "cache", test)
    assert (refused.status_code, refused.json()) == (400, {"detail": detail.format(path=path)})
    assert join.status_code == 409


def test_a_child_that_fails_is_told_and_leaves_nothing(table: tuple[str, ...], joined: str, tmp_path: Path) -> None:
    """A joined table's file broken after it was read: ``Could not join: ...``; nothing changes and no file is left."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        client.post("/api/transforms/join/source", json={"path": joined})
        (Path(joined) / "1.parquet").write_bytes(b"broken")
        before = _state(client)
        refused = client.post("/api/transforms/join", json=KEY)
        return refused, before, _state(client)

    refused, before, after = _run(table, tmp_path / "cache", test)
    assert refused.status_code == 400
    assert refused.json()["detail"].startswith("Could not join: ")
    assert after == before
    assert _no_files(tmp_path / "cache")


def test_a_second_join_is_refused_until_the_first_is_removed(table: tuple[str, ...], joined: str, tmp_path: Path) -> None:
    """With a join in the list, another is 400 ``Remove the current join first.``; once removed, a join is made again."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        client.post("/api/transforms/join/source", json={"path": joined})
        client.post("/api/transforms/join", json=KEY)
        second = client.post("/api/transforms/join", json=KEY)
        removed = client.delete("/api/transforms/1")
        again = client.post("/api/transforms/join", json=KEY)
        return second, removed.status_code, again.json(), _state(client)

    second, removed, again, (listed, columns) = _run(table, tmp_path / "cache", test)
    assert (second.status_code, second.json()) == (400, {"detail": "Remove the current join first."})
    assert removed == 204
    assert again["id"] == 2
    assert [t["id"] for t in listed["transforms"]] == [2]
    assert columns == ["n", "x", "s", "_joined", "v"]


def test_a_column_by_expression_reads_the_join_and_is_removed_before_it(table: tuple[str, ...], joined: str, tmp_path: Path) -> None:
    """A column by expression reads a column the join added; removing the join is 409 until that column is removed, then 204."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        client.post("/api/transforms/join/source", json={"path": joined})
        client.post("/api/transforms/join", json=KEY)
        made = client.post("/api/transforms/expression", json={"expr": 'pl.col("v") + pl.col("n")', "name": "w"})
        read = client.post("/api/table/read", json={"seq": 1, "rows": [2, 4], "columns": [5, 6]}).json()
        refused = client.delete("/api/transforms/1")
        later = client.delete("/api/transforms/2")
        first = client.delete("/api/transforms/1")
        return made.json(), read, refused, later.status_code, first.status_code, _state(client)

    made, read, refused, later, first, after = _run(table, tmp_path / "cache", test)
    assert made == {"id": 2, "columns": ["w"]}
    assert read["cells"] == [[None, "33"]]
    assert (refused.status_code, refused.json()) == (409, {"detail": '"w" reads "v". Remove it first.'})
    assert (later, first) == (204, 204)
    assert after == ({"transforms": []}, ["n", "x", "s"])


def test_reading_a_joined_table_while_a_transform_is_made_is_busy(table: tuple[str, ...], joined: str, tmp_path: Path) -> None:
    """While a column is written, reading a joined table is 409 busy (it would kill the writing child); the column is still made."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        broker.hold = True
        made = THREADS.submit(client.post, "/api/transforms/expression", json={"expr": 'pl.col("n") + 1', "name": "a"})
        assert broker.writing.wait(WAIT)
        busy = client.post("/api/transforms/join/source", json={"path": joined})
        broker.release.set()
        return busy, made.result(WAIT)

    busy, made = _run(table, tmp_path / "cache", test)
    assert (busy.status_code, busy.json()) == (409, {"detail": "Another transform is running."})
    assert made.status_code == 200


def test_a_cancel_refuses_the_join_and_leaves_no_file_and_no_working_folder(table: tuple[str, ...], joined: str, tmp_path: Path) -> None:
    """While the join is written (its partial file and working folder there), a cancel makes it 409 ``cancelled`` and leaves nothing under ``transforms``."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        client.post("/api/transforms/join/source", json={"path": joined})
        before = _state(client)
        broker.hold = True
        made = THREADS.submit(client.post, "/api/transforms/join", json=KEY)
        assert broker.writing.wait(WAIT)
        path = transform_file(tmp_path / "cache", 1)
        assert partial_file(path).exists()
        assert work_folder(path).is_dir()
        cancel = client.post("/api/transforms/cancel")
        return cancel, made.result(WAIT), before, _state(client)

    cancel, refused, before, after = _run(table, tmp_path / "cache", test)
    assert (cancel.status_code, refused.status_code, refused.json()) == (204, 409, {"detail": "cancelled"})
    assert after == before
    assert _no_files(tmp_path / "cache")
