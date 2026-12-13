"""Tests of the table's resident worker (`ddviz.server.tableidle`, the ``tableread`` pool), with real worker processes: it answers read after read, and stops once the table is hidden, the server ends, or no request comes for a while."""

from __future__ import annotations

import asyncio
import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl
import pytest
from awesome_datatable.formatting import format_value
from fastapi.testclient import TestClient

from ddviz.server import tableidle
from ddviz.server.broker import TaskBroker, TaskEnd
from ddviz.server.settings import Settings, TableSettings
from ddviz.shared.tasks import LargeTableTask
from ddviz.workers import runner
from ddviz.workers.worker import REUSE

if TYPE_CHECKING:
    from httpx2 import Response

ENCODING = {"x": ["x"], "y": ["y"], "color": "color", "col": "facet"}
PLOT = {"encoding": ENCODING, "width": 400, "height": 300, "show_null_rows": {"color": False, "symbol": False}}
# The input's order of columns, the table of every row's.
SOURCE_ORDER = ["x", "y", "label", "color", "facet"]
TIMEOUT = 30


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[subprocess.Popen]:
    """Collect the worker processes the pools start from now on."""
    popen = runner.subprocess.Popen
    found: list[subprocess.Popen] = []

    def counted(*args: object, **kwargs: object) -> subprocess.Popen:
        process = popen(*args, **kwargs)
        found.append(process)
        return process

    monkeypatch.setattr(runner.subprocess, "Popen", counted)
    return found


def _reused(started: list[subprocess.Popen]) -> list[subprocess.Popen]:
    """Return the workers of the pool that reuses them (started with ``--reuse``), in the order they started: the first answers the first read."""
    return [p for p in started if REUSE in p.args]


@pytest.fixture
def client(
    serve: Callable[..., AbstractContextManager[TestClient]], scatter_path: Path, started: list[subprocess.Popen]
) -> Iterator[TestClient]:
    """Serve `scatter_path`, collecting its workers in `started`."""
    with serve([scatter_path]) as served:
        yield served


def _register(client: TestClient, filters: list[dict]) -> dict:
    """Register the table of every row passing `filters` and return the URL's parameters of its requests."""
    response = client.post("/api/table/all", json={"filters": filters})
    assert response.status_code == 200, response.text
    return {"mode": "all", "generation": response.json()["generation"]}


def _read_all(client: TestClient, params: dict, seq: int = 1) -> list[int]:
    """Read every row of the table of `params` and return their row numbers."""
    info = client.get("/api/table/info", params=params)
    assert info.status_code == 200, info.text
    rows = info.json()["total_rows"]
    read = client.post(
        "/api/table/read",
        params={**params, "table": "t"},
        json={"seq": seq, "rows": [0, rows], "columns": [0, len(SOURCE_ORDER)]},
    )
    assert read.status_code == 200, read.text
    return read.json()["row_numbers"]


def _passing(frame: pl.DataFrame, low: float) -> list[int]:
    """Return the row numbers of the rows whose x is from `low` to 1, as polars finds them."""
    return frame.with_row_index("n").filter(pl.col("x").is_between(low, 1))["n"].to_list()


def _x_from(low: float) -> list[dict]:
    """Return the local filter of x from `low` to 1."""
    return [{"column": "x", "range": [low, 1]}]


def test_one_worker_answers_every_read_and_a_new_filter_reads_its_own_rows(
    client: TestClient, started: list[subprocess.Popen], scatter_frame: pl.DataFrame
) -> None:
    """The reads of tables of other filters go to the worker that answered the first one, which reads the rows of each new filter, not the reader it kept."""
    for low in (-1, 0, -1, 0.5):
        assert _read_all(client, _register(client, _x_from(low))) == _passing(scatter_frame, low)
    reused = _reused(started)
    # The first standby answered every read; the second stands by.
    assert len(reused) == 2
    assert reused[0].poll() is None


def test_a_new_box_reads_its_own_rows(
    client: TestClient, started: list[subprocess.Popen], scatter_frame: pl.DataFrame
) -> None:
    """After the selected rows of a box are read, the rows of another box are its own, read by the same worker."""
    plot = client.post("/api/plot", json=PLOT).json()
    numbered = scatter_frame.with_row_index("n")
    for x_range in ([-1, 1], [0, 2], [-1, 1]):
        box = {"task": plot["meta"]["task"], "panel": 0, "x_range": x_range, "y_range": [-1, 1]}
        assert client.post("/api/selection", json=box).status_code == 200
        rows = numbered.filter(
            pl.col("x").is_between(*x_range),
            pl.col("y").is_between(-1, 1),
            pl.col("facet") == "p",
            pl.col("color").is_not_null(),
        )
        read = client.post("/api/table/read", params={"table": "t"}, json={"seq": 1, "rows": [0, len(rows)], "columns": [0, 5]})
        assert read.status_code == 200, read.text
        assert sorted(read.json()["row_numbers"]) == rows["n"].to_list()
    assert len(_reused(started)) == 2


def test_the_tables_read_the_input_and_make_no_copy_of_it(
    client: TestClient, scatter_frame: pl.DataFrame, tmp_path: Path
) -> None:
    """The table of every row with a local filter and the table of a box read their rows, and leave no copy of the input (``*.copy.parquet``) and no directory of one in the column cache (Issue #669)."""
    assert _read_all(client, _register(client, _x_from(0))) == _passing(scatter_frame, 0)
    plot = client.post("/api/plot", json=PLOT).json()
    box = {"task": plot["meta"]["task"], "panel": 0, "x_range": [-1, 1], "y_range": [-1, 1]}
    assert client.post("/api/selection", json=box).status_code == 200
    rows = scatter_frame.with_row_index("n").filter(
        pl.col("x").is_between(-1, 1),
        pl.col("y").is_between(-1, 1),
        pl.col("facet") == "p",
        pl.col("color").is_not_null(),
    )
    read = client.post("/api/table/read", params={"table": "t"}, json={"seq": 2, "rows": [0, len(rows)], "columns": [0, 5]})
    assert read.status_code == 200, read.text
    assert sorted(read.json()["row_numbers"]) == rows["n"].to_list()
    assert _read_all(client, _register(client, _x_from(-1)), seq=3) == _passing(scatter_frame, -1)
    cache = tmp_path / "cache"
    assert list(cache.glob("*/table"))
    assert not list(cache.glob("**/*.copy.parquet"))
    assert not list(cache.glob("**/tablecopy"))

def test_hiding_the_table_stops_its_worker_and_the_next_read_starts_one(
    client: TestClient, started: list[subprocess.Popen], scatter_frame: pl.DataFrame
) -> None:
    """``POST /api/table/hide`` kills the worker that answered the reads; the next read goes to the standby and reads the rows."""
    params = _register(client, _x_from(0))
    assert _read_all(client, params) == _passing(scatter_frame, 0)
    kept = _reused(started)[0]
    assert kept.poll() is None
    assert client.post("/api/table/hide").json() == {}
    assert kept.poll() is not None
    assert _read_all(client, params, seq=2) == _passing(scatter_frame, 0)
    reused = _reused(started)
    assert len(reused) == 3
    assert reused[1].poll() is None


def test_hiding_the_table_without_a_worker_kept_does_nothing(client: TestClient) -> None:
    """Hiding a table before any read, or twice, answers ``{}``."""
    assert client.post("/api/table/hide").json() == {}
    assert client.post("/api/table/hide").json() == {}


def test_the_end_of_the_server_stops_the_tables_worker(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    started: list[subprocess.Popen],
    scatter_frame: pl.DataFrame,
) -> None:
    """The end of the UI server (the window closed, or Load of other data, which starts a new server) kills the worker that answered the reads."""
    with serve([scatter_path]) as served:
        assert _read_all(served, _register(served, _x_from(0))) == _passing(scatter_frame, 0)
        kept = _reused(started)[0]
        assert kept.poll() is None
    assert kept.poll() is not None


def test_minutes_without_a_request_stop_the_worker_and_the_next_read_starts_one(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    started: list[subprocess.Popen],
    scatter_frame: pl.DataFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With ``table.idle_minutes`` of 1 and a minute made 0.2 seconds, the worker stops after the read with the table still shown; the next read starts a worker and reads the rows."""
    monkeypatch.setattr(tableidle, "MINUTE", 0.2)
    with serve([scatter_path], settings=Settings(table=TableSettings(idle_minutes=1))) as served:
        params = _register(served, _x_from(0))
        assert _read_all(served, params) == _passing(scatter_frame, 0)
        kept = _reused(started)[0]
        assert kept.wait(TIMEOUT) is not None
        assert _read_all(served, params, seq=2) == _passing(scatter_frame, 0)
        assert len(_reused(started)) == 3


def test_hiding_the_table_during_its_columns_and_count_stops_the_worker_after_the_request(
    client: TestClient, started: list[subprocess.Popen], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hidden while the columns of a filtered table of every row are read, the worker stops once the whole request ends, its count of rows (a second task of the request) too: the second task does not show the table again."""
    params = _register(client, _x_from(0))
    reached, release = threading.Event(), threading.Event()
    run = TaskBroker.run

    async def held(self: TaskBroker, task: object, pool: str = "plot") -> TaskEnd:
        if isinstance(task, LargeTableTask) and task.op == "info":
            reached.set()
            await asyncio.to_thread(release.wait, TIMEOUT)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", held)
    answer: list[Response] = []
    thread = threading.Thread(target=lambda: answer.append(client.get("/api/table/info", params=params)))
    thread.start()
    try:
        assert reached.wait(TIMEOUT)
        assert client.post("/api/table/hide").json() == {}
    finally:
        release.set()
        thread.join(TIMEOUT)
    assert answer[0].status_code == 200, answer[0].text
    # Every worker of the pool but the standby (started last) ends: none
    # that answered the columns or the count stays.
    reused = _reused(started)
    assert [p.wait(TIMEOUT) is not None for p in reused[:-1]] == [True] * (len(reused) - 1)
    assert reused[-1].poll() is None


@pytest.fixture
def added_input(tmp_path: Path) -> tuple[Path, Path, pl.DataFrame]:
    """Write an input of two files and a table to join to it by rows; return the folder, the table, and every row's values as the table of every row shows them.

    The files hold a number ``x``, a count ``n`` (Int32 in the first file,
    Int64 in the second), a number ``t`` the test transforms, and a text
    ``label`` the second file lacks, in row groups of 3 rows; the input
    adds ``source`` and ``filename``. The table to join holds ``w`` and
    ``tag``. The frame returned has the transform (``t`` doubled), the
    joined columns and the flag ``x_flag`` (x at least 4) the test makes.
    """
    root = tmp_path / "data"
    root.mkdir()
    rows = {"a": range(7), "b": range(7, 12)}
    for name, numbers in rows.items():
        frame = pl.DataFrame({
            "x": [float(i) for i in numbers],
            "n": pl.Series([i * 10 for i in numbers], dtype=pl.Int32 if name == "a" else pl.Int64),
            "t": [i / 4 for i in numbers],
        })
        if name == "a":
            frame = frame.with_columns(label=pl.Series([f"l{i}" for i in numbers]))
        frame.write_parquet(root / f"{name}.parquet", row_group_size=3)
    right = tmp_path / "right.parquet"
    total = sum(len(r) for r in rows.values())
    pl.DataFrame({"w": [i * 1.5 for i in range(total)], "tag": [f"g{i % 3}" for i in range(total)]}).write_parquet(right)
    every = pl.DataFrame({
        "x": [float(i) for i in range(total)],
        "n": [i * 10 for i in range(total)],
        "t": [i / 2 for i in range(total)],
        "label": [f"l{i}" if i < 7 else None for i in range(total)],
        "source": [str(root / ("a.parquet" if i < 7 else "b.parquet")) for i in range(total)],
        "filename": ["a" if i < 7 else "b" for i in range(total)],
        "w": [i * 1.5 for i in range(total)],
        "tag": [f"g{i % 3}" for i in range(total)],
        "x_flag": [">= 4" if i >= 4 else "< 4" for i in range(total)],
    })
    return root, right, every


def test_reads_of_other_columns_of_a_table_read_their_own_values(
    serve: Callable[..., AbstractContextManager[TestClient]],
    added_input: tuple[Path, Path, pl.DataFrame],
    started: list[subprocess.Popen],
) -> None:
    """Reads of one table of every row with a local filter, one range of columns after another (back to the first, as scrolling across and back), each read the values of their own columns and the rows that pass the filter, counted the same with the flag and the joined columns in range or not (Issue #703), in the worker that answered the first: the columns of the source files, of a type that differs between the files, one the second file lacks, those the input adds, the column transformed, the columns joined and a flag (Issue #670)."""
    root, right, every = added_input
    with serve([root]) as client:
        for path, body in (
            ("/api/join/source", {"paths": [str(right)]}),
            ("/api/join", {"kind": "rows"}),
            ("/api/flags", {"column": "x", "op": "ge", "value": 4, "name": "x_flag"}),
            ("/api/transforms", {"column": "t", "expr": 'pl.col("t") * 2'}),
        ):
            response = client.post(path, json=body)
            assert response.status_code == 200, response.text
        params = _register(client, [{"column": "x", "range": [2, 100]}])
        info = client.get("/api/table/info", params=params)
        assert info.status_code == 200, info.text
        names = [c["name"] for c in info.json()["columns"]]
        assert sorted(names) == sorted(every.columns)
        shown = every.with_row_index("i").filter(pl.col("x") >= 2)
        for seq, span in enumerate([(0, 2), (1, 4), (3, 7), (6, 9), (0, 9), (0, 2)], start=1):
            read = client.post(
                "/api/table/read",
                params={**params, "table": "t"},
                json={"seq": seq, "rows": [0, len(shown)], "columns": list(span)},
            )
            assert read.status_code == 200, read.text
            response = read.json()
            columns = names[slice(*span)]
            assert [c["name"] for c in response["columns"]] == columns
            assert response["total_rows"] == len(shown)
            assert response["row_numbers"] == shown["i"].to_list()
            assert response["cells"] == [[None if v is None else format_value(v) for v in shown[c].to_list()] for c in columns]
        assert len(_reused(started)) == 2
