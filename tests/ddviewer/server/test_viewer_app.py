"""Tests of the Viewer's UI server through HTTP, with real child processes: the token, the page and the table's routes."""

from __future__ import annotations

import threading
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient

from ddviewer.server.app import create_app
from tests.ddviewer.server.conftest import snapshot

TOKEN = "secret-of-the-run"
PORT = 8123
READ = {"seq": 1, "rows": [0, 3], "columns": [0, 2]}


@pytest.fixture
def serve(tmp_path: Path) -> Callable[..., AbstractContextManager[TestClient]]:
    """Return a function that serves a dataset until its block ends, with the process's cache folder under `tmp_path`."""

    @contextmanager
    def start(path: Path, *, desktop: bool = False, visit: bool = True) -> Generator[TestClient]:
        cache = tmp_path / "cache"
        cache.mkdir(exist_ok=True)
        with TestClient(create_app(str(path), cache, TOKEN, PORT, desktop)) as client:
            if visit:
                assert client.get("/", params={"token": TOKEN}).status_code == 200
            yield client

    return start


@pytest.mark.parametrize(
    "url", ["/", "/api/table/info", "/static/viewer.js", "/large/large_table.js", "/common/caption.js"]
)
def test_requests_without_the_token_are_refused(serve: Callable, table_file: Path, url: str) -> None:
    """Neither the token nor its cookie: 403, the page and the files too."""
    with serve(table_file, visit=False) as client:
        assert client.get(url).status_code == 403


@pytest.mark.parametrize("name", ["caption.js", "titlebar.css"])
def test_the_shared_files_of_the_title_bar_are_served(serve: Callable, table_file: Path, name: str) -> None:
    """The title bar's row, which both apps share (`src/ddcommon/static`), is at `/common/`."""
    with serve(table_file) as client:
        response = client.get(f"/common/{name}")
    assert response.status_code == 200
    assert response.text == (Path(__file__).parents[3] / "src" / "ddcommon" / "static" / name).read_text(encoding="utf-8")


def test_the_first_url_moves_the_token_into_a_cookie_named_after_the_port(serve: Callable, table_file: Path) -> None:
    """``ddviewer-token-<port>``, HttpOnly and SameSite=Strict; later requests pass with it alone."""
    with serve(table_file, visit=False) as client:
        first = client.get("/", params={"token": TOKEN}, follow_redirects=False)
        assert first.status_code == 303
        cookie = first.headers["set-cookie"]
        assert cookie.startswith(f"ddviewer-token-{PORT}={TOKEN};")
        assert "HttpOnly" in cookie
        assert "samesite=strict" in cookie.lower()
        assert client.get("/api/table/info").status_code == 200


def test_the_cookie_of_another_port_is_refused(serve: Callable, table_file: Path) -> None:
    """Another Viewer's cookie (another port) does not pass, even with the same value."""
    with serve(table_file, visit=False) as client:
        client.cookies.set("ddviewer-token-9999", TOKEN)
        assert client.get("/api/table/info").status_code == 403


def test_info_reads_the_file_s_columns_and_rows(serve: Callable, table_file: Path) -> None:
    """The columns in the file's order, and its 25 rows."""
    with serve(table_file) as client:
        info = client.get("/api/table/info").json()
    assert info["total_rows"] == 25
    assert [c["name"] for c in info["columns"]] == ["n", "name", "kind"]


def test_a_folder_is_read_with_its_subfolders(serve: Callable, hive_folder: Path) -> None:
    """The partitions' 5 rows, without the partition columns, and their cells in order."""
    with serve(hive_folder) as client:
        info = client.get("/api/table/info").json()
        read = client.post("/api/table/read", json={"seq": 2, "rows": [0, 5], "columns": [0, 1]}).json()
    assert (info["total_rows"], [c["name"] for c in info["columns"]]) == (5, ["n"])
    assert read["cells"] == [["0", "1", "2", "3", "4"]]


def test_a_read_returns_the_cells(serve: Callable, table_file: Path) -> None:
    """The range asked, by column, with the row numbers and the request's seq."""
    with serve(table_file) as client:
        read = client.post("/api/table/read", json={"seq": 4, "rows": [9, 12], "columns": [1, 3]}).json()
    assert read["seq"] == 4
    assert read["cells"] == [["r9", "r10", "r11"], ["a", "b", "c"]]
    assert read["row_numbers"] == [9, 10, 11]


def test_stats_count_the_column(serve: Callable, table_file: Path) -> None:
    """The summary of ``n`` over every row."""
    with serve(table_file) as client:
        stats = client.post("/api/table/stats", json={"seq": 5, "column": 0}).json()
    assert (stats["seq"], stats["rows"], stats["nulls"]) == (5, 25, 0)
    assert sum(b["count"] for b in stats["histogram"]["bins"]) == 25


@pytest.mark.parametrize(
    ("url", "body", "detail"),
    [
        ("/api/table/read", b"{not json", "the body is not JSON"),
        ("/api/table/read", b'{"seq": 1, "rows": [0, 3]}', "read request lacks columns"),
        ("/api/table/read", b'{"seq": -1, "rows": [0, 3], "columns": [0, 1]}', "seq"),
        ("/api/table/stats", b'{"seq": 1}', "lacks column"),
        ("/api/table/cancel", b'{"seq": "1"}', "seq"),
        ("/api/table/cancel", b"[]", "cancel request"),
    ],
)
def test_a_body_that_is_not_the_request_is_400(serve: Callable, table_file: Path, url: str, body: bytes, detail: str) -> None:
    """The package's check names what is wrong, in ``error`` (what the page's table reads)."""
    with serve(table_file) as client:
        response = client.post(url, content=body)
    assert response.status_code == 400
    assert detail in response.json()["error"]


@pytest.mark.parametrize(
    ("url", "body", "detail"),
    [
        ("/api/table/read", {**READ, "view": {"sort": {"column": "nope", "descending": False}, "filters": {}}}, "unknown sort column"),
        ("/api/table/stats", {"seq": 1, "column": 3}, "column must be below 3"),
    ],
)
def test_a_request_that_does_not_fit_the_table_is_400(serve: Callable, table_file: Path, url: str, body: dict, detail: str) -> None:
    """The child's error for a view or column the table does not have."""
    with serve(table_file) as client:
        response = client.post(url, json=body)
    assert response.status_code == 400
    assert detail in response.json()["error"]


def test_a_file_that_cannot_be_read_is_500(serve: Callable, tmp_path: Path) -> None:
    """The child's failure, with its message."""
    path = tmp_path / "broken.parquet"
    path.write_bytes(b"not parquet")
    with serve(path) as client:
        response = client.get("/api/table/info")
    assert response.status_code == 500
    assert response.json()["detail"]


def test_a_cancel_of_no_running_request_is_204_and_kills_nothing(serve: Callable, table_file: Path) -> None:
    """A ``seq`` that ended is left alone, and the next read is answered."""
    with serve(table_file) as client:
        assert client.post("/api/table/read", json=READ).status_code == 200
        cancel = client.post("/api/table/cancel", json={"seq": 1})
        read = client.post("/api/table/read", json={**READ, "seq": 2})
    assert (cancel.status_code, cancel.content) == (204, b"")
    assert read.json()["cells"] == [["0", "1", "2"], ["r0", "r1", "r2"]]


@pytest.fixture
def long_file(tmp_path: Path) -> Path:
    """Write a Parquet file of 3 million shuffled numbers, whose sort takes a child a while."""
    path = tmp_path / "long.parquet"
    pl.DataFrame({"x": pl.int_range(3_000_000, eager=True).shuffle(seed=1)}).write_parquet(path)
    return path


def test_a_cancel_of_a_running_read_answers_it_as_cancelled(serve: Callable, long_file: Path) -> None:
    """The read of a sort is cancelled by its ``seq`` while its child runs: ``{"seq", "cancelled": true}``.

    The cancel is sent again until the read answers: one that comes before
    the child has the task kills nothing.
    """
    sorted_read = {"seq": 7, "rows": [0, 3], "columns": [0, 1], "view": {"sort": {"column": "x", "descending": True}, "filters": {}}}
    with serve(long_file) as client:
        answers: list[dict] = []
        reading = threading.Thread(target=lambda: answers.append(client.post("/api/table/read", json=sorted_read).json()))
        reading.start()
        while reading.is_alive():
            assert client.post("/api/table/cancel", json={"seq": 7}).status_code == 204
            reading.join(0.01)
        after = client.post("/api/table/read", json={"seq": 8, "rows": [0, 1], "columns": [0, 1]})
    assert answers == [{"seq": 7, "cancelled": True}]
    assert after.status_code == 200


def test_the_window_s_page_has_its_title_and_the_window_s_mark(serve: Callable, tmp_path: Path, table_file: Path) -> None:
    """In the window, ``<html class="desktop">`` (room for the caption buttons, the menu's window items) and ``ddviewer - <absolute path>`` as the page's and the row's title, escaped; no toolbar."""
    folder = tmp_path / "a&b"
    folder.mkdir()
    path = folder / "t.parquet"
    table_file.rename(path)
    title = f"ddviewer - {path}".replace("&", "&amp;")
    with serve(path, desktop=True) as client:
        page = client.get("/").text
    assert '<html lang="en" class="desktop">' in page
    assert f"<title>{title}</title>" in page
    assert f'<span class="titlebar-title">{title}</span>' in page
    assert "viewer-toolbar" not in page


def test_the_browser_s_page_has_the_title_bar_without_the_window_s_mark(serve: Callable, table_file: Path) -> None:
    """With ``--port`` the page is not marked for the window, but has the row with its `…` and the same title."""
    with serve(table_file) as client:
        page = client.get("/").text
    assert 'class="desktop"' not in page
    assert f"<title>ddviewer - {table_file}</title>" in page
    assert '<button type="button" class="titlebar-menu"' in page


def test_a_column_by_expression_is_made_and_removed_by_the_children_leaving_the_opened_files_as_they_were(
    serve: Callable, hive_folder: Path, tmp_path: Path
) -> None:
    """The children check and write the column, the table reads it, removing it gives the files' columns back, and no file under the opened path changes (Issue #558)."""
    before = snapshot(hive_folder)
    with serve(hive_folder) as client:
        check = client.post("/api/transforms/expression/check", json={"expr": 'pl.col("n") * 1.5', "name": "m"}).json()
        made = client.post("/api/transforms/expression", json={"expr": 'pl.col("n") * 1.5', "name": "m"}).json()
        info = client.get("/api/table/info").json()
        read = client.post("/api/table/read", json={"seq": 1, "rows": [0, 5], "columns": [0, 2]}).json()
        assert client.delete(f"/api/transforms/{made['id']}").status_code == 204
        after = client.get("/api/table/info").json()
    assert check == {"ok": True}
    assert made == {"id": 1, "columns": ["m"]}
    assert [c["name"] for c in info["columns"]] == ["n", "m"]
    assert read["cells"] == [["0", "1", "2", "3", "4"], ["0", "1.5", "3", "4.5", "6"]]
    assert [c["name"] for c in after["columns"]] == ["n"]
    assert not any((tmp_path / "cache" / "transforms").iterdir())
    assert snapshot(hive_folder) == before


def test_the_reused_child_reads_the_table_as_a_transform_is_added_and_removed(serve: Callable, hive_folder: Path) -> None:
    """The ``table`` child, kept between reads, reads the added column once it is added and no longer once it is removed (Issue #568)."""

    def read(client: TestClient, seq: int) -> list[list[str]]:
        return client.post("/api/table/read", json={"seq": seq, "rows": [0, 2], "columns": [0, 3]}).json()["cells"]

    with serve(hive_folder) as client:
        before = (client.get("/api/table/info").json(), read(client, 1))
        made = client.post("/api/transforms/expression", json={"expr": 'pl.col("n") * 2', "name": "m"}).json()
        added = (client.get("/api/table/info").json(), read(client, 2))
        assert client.delete(f"/api/transforms/{made['id']}").status_code == 204
        removed = (client.get("/api/table/info").json(), read(client, 3))
    assert [[c["name"] for c in info["columns"]] for info, _ in (before, added, removed)] == [["n"], ["n", "m"], ["n"]]
    assert [cells for _, cells in (before, added, removed)] == [[["0", "1"]], [["0", "1"], ["0", "2"]], [["0", "1"]]]


def test_a_flag_of_duplicates_is_made_and_removed_by_the_children_leaving_the_opened_files_as_they_were(
    serve: Callable, hive_folder: Path, tmp_path: Path
) -> None:
    """A child flags the duplicates with polars-helpers, the table reads the flag, removing it gives the files' columns back, and no file under the opened path changes (Issue #559)."""
    before = snapshot(hive_folder)
    with serve(hive_folder) as client:
        made = client.post("/api/transforms/duplicate", json={"columns": ["n"], "labels": ["d", "u"]}).json()
        info = client.get("/api/table/info").json()
        read = client.post("/api/table/read", json={"seq": 1, "rows": [0, 5], "columns": [0, 2]}).json()
        assert client.delete(f"/api/transforms/{made['id']}").status_code == 204
        after = client.get("/api/table/info").json()
    assert made == {"id": 1, "columns": ["duplicated"]}
    assert [c["name"] for c in info["columns"]] == ["n", "duplicated"]
    assert read["cells"] == [["0", "1", "2", "3", "4"], ["u"] * 5]
    assert [c["name"] for c in after["columns"]] == ["n"]
    assert not any((tmp_path / "cache" / "transforms").iterdir())
    assert snapshot(hive_folder) == before


def _joined_folder(tmp_path: Path) -> Path:
    """Write a joined table of 2 files in a hive folder: ``k`` 4, 0, 2 (Int32) and ``v`` 40.0, 0.0, 20.0, then ``k`` 9, 1 and ``v`` 90.0, 10.0."""
    folder = tmp_path / "joined" / "day=1"
    folder.mkdir(parents=True)
    pl.DataFrame({"k": [4, 0, 2], "v": [40.0, 0.0, 20.0]}, schema={"k": pl.Int32, "v": pl.Float64}).write_parquet(folder / "a.parquet")
    pl.DataFrame({"k": [9, 1], "v": [90.0, 10.0]}, schema={"k": pl.Int32, "v": pl.Float64}).write_parquet(folder / "b.parquet")
    return tmp_path / "joined"


@pytest.mark.parametrize(
    ("kind", "keys", "columns", "cells", "matched"),
    [
        ("key", [{"left": "n", "right": "k"}], ["_joined", "v"], [["both", "both", "both", "left_only", "both"], ["0", "10", "20", None, "40"]], 4),
        ("rows", [], ["k", "v"], [["4", "0", "2", "9", "1"], ["40", "0", "20", "90", "10"]], 5),
    ],
    ids=["by keys", "by rows"],
)
def test_a_join_is_made_and_removed_by_the_children_leaving_both_paths_as_they_were(
    serve: Callable, hive_folder: Path, tmp_path: Path, kind: str, keys: list, columns: list, cells: list, matched: int
) -> None:
    """A child reads the joined table (its folder names no column) and joins it, the table reads the columns added, removing it gives the files' columns back, and no file under either path changes (Issue #560)."""
    joined = _joined_folder(tmp_path)
    before = snapshot(hive_folder), snapshot(joined)
    with serve(hive_folder) as client:
        source = client.post("/api/transforms/join/source", json={"path": str(joined)}).json()
        made = client.post("/api/transforms/join", json={"kind": kind, "keys": keys}).json()
        info = client.get("/api/table/info").json()
        read = client.post("/api/table/read", json={"seq": 1, "rows": [0, 5], "columns": [1, 3]}).json()
        assert client.delete(f"/api/transforms/{made['id']}").status_code == 204
        after = client.get("/api/table/info").json()
    assert source == {"path": str(joined), "rows": 5, "columns": [{"name": "k", "type": "i32"}, {"name": "v", "type": "f64"}]}
    assert made == {"id": 1, "columns": columns, "rows": 5, "matched": matched, "skipped": []}
    assert [c["name"] for c in info["columns"]] == ["n", *columns]
    assert read["cells"] == cells
    assert [c["name"] for c in after["columns"]] == ["n"]
    folder = tmp_path / "cache" / "transforms"
    assert not folder.exists() or not any(folder.iterdir())
    assert (snapshot(hive_folder), snapshot(joined)) == before
