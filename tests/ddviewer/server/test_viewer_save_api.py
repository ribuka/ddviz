"""Tests of the routes of a save (Issue #561), with the broker of `test_viewer_transforms_api.py` that answers the tasks with the children's code in this process."""

from __future__ import annotations

import hashlib
import os
import sys
from collections.abc import Callable
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient

from ddviewer.compute import transforms as compute_transforms
from ddviewer.server import save
from ddviewer.server.transforms import Transforms
from ddviewer.shared.tasks import SAVE
from ddviewer.shared.transforms import transform_file
from tests.ddviewer.server.test_viewer_transforms_api import (
    THREADS,
    WAIT,
    _InProcess,
    _run,
    _state,
)

#: What a file at the path of a save holds before it.
BEFORE = b"the file that was there"


@pytest.fixture
def table(tmp_path: Path) -> tuple[str, ...]:
    """Write a file of 12 rows in row groups of 5: ``n`` 0 to 11, ``x`` floats, ``s`` text."""
    path = tmp_path / "data" / "t.parquet"
    path.parent.mkdir()
    pl.DataFrame({"n": list(range(12)), "x": [i / 4 for i in range(12)], "s": [f"v{i}" for i in range(12)]}).write_parquet(
        path, row_group_size=5
    )
    return (str(path),)


def _snapshot(folder: Path) -> dict[str, tuple[int, int, str]]:
    """Return each file under `folder`: its size, modification time (ns) and SHA-256."""
    found = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            stat = path.stat()
            found[str(path.relative_to(folder))] = (stat.st_size, stat.st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
    return found


def _temporary(folder: Path) -> list[Path]:
    """Return the temporary files of a save left in `folder`."""
    return list(folder.glob("*.tmp"))


def test_the_offered_path_is_beside_the_opened_one(table: tuple[str, ...], tmp_path: Path) -> None:
    """``GET /api/transforms/save``: ``<name without the extension>_transformed.parquet`` in the opened file's folder."""
    found = _run(table, tmp_path / "cache", lambda client, *_: client.get("/api/transforms/save").json())
    assert found == {"path": str(tmp_path / "data" / "t_transformed.parquet")}


@pytest.mark.parametrize(
    ("opened", "offered"),
    [("t.parquet", "t_transformed.parquet"), ("sales.parquet/", "sales_transformed.parquet")],
    ids=["file", "folder"],
)
def test_the_offered_name_leaves_out_the_extension_of_a_file_or_a_folder(tmp_path: Path, opened: str, offered: str) -> None:
    """A folder named like a Parquet file is offered beside it in its parent, without its extension."""
    assert save.default_path(f"{tmp_path}/{opened}") == str(tmp_path / offered)


def test_a_save_writes_the_table_with_its_columns(table: tuple[str, ...], tmp_path: Path) -> None:
    """200 with the file, its rows and columns; the file is the table with the column added; the list and the table are as before; no temporary file is left."""

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        client.post("/api/transforms/expression", json={"expr": 'pl.col("n") * 2', "name": "m"})
        before = _state(client)
        saved = client.post("/api/transforms/save", json={"path": str(path)})
        return saved.status_code, saved.json(), before, _state(client), broker.ops

    path = tmp_path / "out" / "saved.data"
    path.parent.mkdir()
    status, body, before, after, ops = _run(table, tmp_path / "cache", test)
    assert (status, body) == (200, {"path": str(path), "rows": 12, "columns": 4})
    written = pl.read_parquet(path)
    assert written.columns == ["n", "x", "s", "m"]
    assert written["m"].to_list() == [2 * i for i in range(12)]
    assert after == before
    assert ("transform", SAVE) in ops
    assert _temporary(path.parent) == []


def test_a_file_that_exists_needs_overwrite(table: tuple[str, ...], tmp_path: Path) -> None:
    """Without ``overwrite``, 409 ``exists`` and the file stays; with it, the file is replaced."""
    path = tmp_path / "saved.parquet"
    path.write_bytes(BEFORE)

    def test(client: TestClient, *_: object) -> tuple:
        refused = client.post("/api/transforms/save", json={"path": str(path)})
        kept = path.read_bytes()
        saved = client.post("/api/transforms/save", json={"path": str(path), "overwrite": True})
        return (refused.status_code, refused.json()), kept, saved.status_code

    refused, kept, status = _run(table, tmp_path / "cache", test)
    assert refused == (409, {"detail": "exists"})
    assert kept == BEFORE
    assert status == 200
    assert pl.read_parquet(path).height == 12


@pytest.mark.parametrize(
    "target",
    [
        lambda opened: str(opened),
        pytest.param(
            lambda opened: str(opened).upper(),
            marks=pytest.mark.skipif(sys.platform != "win32", reason="another case names the same file on Windows only"),
        ),
        lambda opened: str(opened.parent / ".." / opened.parent.name / opened.name),
    ],
    ids=["same", "other case", "dot dot"],
)
@pytest.mark.parametrize("overwrite", [False, True])
def test_a_file_the_table_reads_is_refused_leaving_the_opened_files_as_they_were(
    table: tuple[str, ...], tmp_path: Path, target: Callable[[Path], str], overwrite: bool
) -> None:
    """The opened file, written as it is, in another case or with ``..``, is refused with 400 before anything is written."""
    opened = Path(table[0])
    path = target(opened)
    before = _snapshot(opened.parent)

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        refused = client.post("/api/transforms/save", json={"path": path, "overwrite": overwrite})
        return refused.status_code, refused.json(), broker.ops

    status, body, ops = _run(table, tmp_path / "cache", test)
    assert (status, body) == (400, {"detail": f"Cannot overwrite a file the table reads: {path}"})
    assert ("transform", SAVE) not in ops
    assert _snapshot(opened.parent) == before


def test_the_files_of_the_transforms_and_of_the_joined_table_are_refused(table: tuple[str, ...], tmp_path: Path) -> None:
    """A transform's file, and the joined table's file of a join by keys (not read after the join) and of a join by rows, are refused."""
    joined = tmp_path / "joined" / "j.parquet"
    joined.parent.mkdir()
    pl.DataFrame({"k": list(range(12)), "v": list(range(12))}).write_parquet(joined)

    def save(client: TestClient, path: Path) -> dict:
        return client.post("/api/transforms/save", json={"path": str(path), "overwrite": True}).json()

    def test(client: TestClient, *_: object) -> list:
        client.post("/api/transforms/expression", json={"expr": 'pl.col("n") * 2', "name": "m"})
        found = [save(client, transform_file(tmp_path / "cache", 1))]
        assert client.post("/api/transforms/join/source", json={"path": str(joined)}).status_code == 200
        made = client.post("/api/transforms/join", json={"kind": "key", "keys": [{"left": "n", "right": "k"}]}).json()
        found.append(save(client, joined))
        assert client.delete(f"/api/transforms/{made['id']}").status_code == 204
        assert client.post("/api/transforms/join", json={"kind": "rows"}).status_code == 200
        found.append(save(client, joined))
        return found

    found = _run(table, tmp_path / "cache", test)
    assert found == [
        {"detail": f"Cannot overwrite a file the table reads: {transform_file(tmp_path / 'cache', 1)}"},
        {"detail": f"Cannot overwrite a file the table reads: {joined}"},
        {"detail": f"Cannot overwrite a file the table reads: {joined}"},
    ]
    assert pl.read_parquet(joined)["v"].to_list() == list(range(12))


@pytest.mark.parametrize(
    ("path", "detail"),
    [
        ("", "Path is required."),
        ("saved.parquet", "Path must be absolute: saved.parquet"),
    ],
)
def test_a_path_that_is_not_absolute_is_refused(table: tuple[str, ...], tmp_path: Path, path: str, detail: str) -> None:
    """A blank path and a relative one are refused with 400."""
    found = _run(table, tmp_path / "cache", lambda client, *_: client.post("/api/transforms/save", json={"path": path}))
    assert (found.status_code, found.json()) == (400, {"detail": detail})


def test_a_missing_folder_is_refused(table: tuple[str, ...], tmp_path: Path) -> None:
    """400 ``Folder not found: <folder>``; the folder is not made."""
    folder = tmp_path / "missing"
    found = _run(table, tmp_path / "cache", lambda client, *_: client.post("/api/transforms/save", json={"path": str(folder / "a.parquet")}))
    assert (found.status_code, found.json()) == (400, {"detail": f"Folder not found: {folder}"})
    assert not folder.exists()


def test_a_cancel_keeps_the_file_that_was_there_and_leaves_no_temporary_file(table: tuple[str, ...], tmp_path: Path) -> None:
    """While the save is written, other transforms are refused; a cancel makes it 409 ``cancelled``, the file that was there is the same, and the temporary file is gone."""
    path = tmp_path / "saved.parquet"
    path.write_bytes(BEFORE)

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        broker.hold = True
        saving = THREADS.submit(client.post, "/api/transforms/save", json={"path": str(path), "overwrite": True})
        assert broker.writing.wait(WAIT)
        assert len(_temporary(tmp_path)) == 1
        busy = client.post("/api/transforms/expression", json={"expr": 'pl.col("n")', "name": "m"})
        again = client.post("/api/transforms/save", json={"path": str(path), "overwrite": True})
        client.post("/api/transforms/cancel")
        refused = saving.result(WAIT)
        return [(r.status_code, r.json()) for r in (busy, again, refused)]

    busy, again, refused = _run(table, tmp_path / "cache", test)
    assert busy == again == (409, {"detail": "Another transform is running."})
    assert refused == (409, {"detail": "cancelled"})
    assert path.read_bytes() == BEFORE
    assert _temporary(tmp_path) == []


def test_a_file_made_while_the_save_is_written_is_not_replaced_without_overwrite(table: tuple[str, ...], tmp_path: Path) -> None:
    """Another window's file made at the path while the save is written: without ``overwrite`` the save is 409 ``exists``, that file stays, and no temporary file is left."""
    path = tmp_path / "saved.parquet"

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        broker.hold = True
        saving = THREADS.submit(client.post, "/api/transforms/save", json={"path": str(path)})
        assert broker.writing.wait(WAIT)
        path.write_bytes(BEFORE)
        broker.release.set()
        refused = saving.result(WAIT)
        return refused.status_code, refused.json()

    assert _run(table, tmp_path / "cache", test) == (409, {"detail": "exists"})
    assert path.read_bytes() == BEFORE
    assert _temporary(tmp_path) == []


def test_a_cancel_while_the_save_is_handed_to_the_pool_keeps_the_file_that_was_there(table: tuple[str, ...], tmp_path: Path) -> None:
    """A cancel that kills nothing (the save not running yet) still makes it 409 ``cancelled``: the file written is not renamed and is removed."""
    path = tmp_path / "saved.parquet"
    path.write_bytes(BEFORE)

    def test(client: TestClient, broker: _InProcess, transforms: Transforms) -> tuple:
        run = broker.run

        async def cancelled_while_handed(pool: str, task: dict, seq: int | None) -> dict:
            if task["op"] == SAVE:
                await transforms.cancel()
            return await run(pool, task, seq)

        broker.run = cancelled_while_handed
        refused = client.post("/api/transforms/save", json={"path": str(path), "overwrite": True})
        return refused.status_code, refused.json(), broker.ops

    status, body, ops = _run(table, tmp_path / "cache", test)
    assert (status, body) == (409, {"detail": "cancelled"})
    assert ("transform", SAVE) in ops
    assert path.read_bytes() == BEFORE
    assert _temporary(tmp_path) == []


class _Failing:
    """A table whose writing leaves half a file, then fails as a full disk does."""

    def sink_parquet(self, path: Path) -> None:
        Path(path).write_bytes(b"half")
        raise OSError("No space left on device\n\nmore")


def test_a_save_the_child_cannot_write_keeps_the_file_that_was_there(
    table: tuple[str, ...], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """400 ``Could not save: <the first paragraph>``; the file that was there is the same, and no temporary file is left."""
    path = tmp_path / "saved.parquet"
    path.write_bytes(BEFORE)
    monkeypatch.setattr(compute_transforms, "table_frame", lambda files, transforms: _Failing())
    found = _run(table, tmp_path / "cache", lambda client, *_: client.post("/api/transforms/save", json={"path": str(path), "overwrite": True}))
    assert (found.status_code, found.json()) == (400, {"detail": "Could not save: No space left on device"})
    assert path.read_bytes() == BEFORE
    assert _temporary(tmp_path) == []


def test_a_rename_that_fails_is_told_and_leaves_no_temporary_file(table: tuple[str, ...], tmp_path: Path) -> None:
    """A folder at the path cannot be replaced by the file: 400 ``Could not save: …``, the folder stays, and no temporary file is left."""
    path = tmp_path / "taken"
    path.mkdir()
    found = _run(table, tmp_path / "cache", lambda client, *_: client.post("/api/transforms/save", json={"path": str(path)}))
    assert found.status_code == 400
    assert found.json()["detail"].startswith("Could not save: ")
    assert path.is_dir()
    assert _temporary(tmp_path) == []
    assert os.listdir(path) == []
