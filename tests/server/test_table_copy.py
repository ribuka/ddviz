"""Tests of the table's copy of the input (`ddviz.compute.tablecopy`) through the server, with real worker processes: where it is made, its limit, and when it goes."""

from __future__ import annotations

import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

import polars as pl
from fastapi.testclient import TestClient

from ddviz.server.settings import CacheSettings, Settings
from ddviz.server.tablecache import COPY_DIR, TABLE_DIR

PLOT = {
    "encoding": {"x": ["x"], "y": ["y"], "color": "color", "col": "facet"},
    "width": 400,
    "height": 300,
    "show_null_rows": {"color": False, "symbol": False},
}
# Columns of the input, the table of every row's.
COLUMNS = 5
TIMEOUT = 30


def _register(client: TestClient, low: float) -> dict:
    """Register the table of every row whose x is from `low` to 1, and return the URL's parameters of its requests."""
    response = client.post("/api/table/all", json={"filters": [{"column": "x", "range": [low, 1]}]})
    assert response.status_code == 200, response.text
    return {"mode": "all", "generation": response.json()["generation"]}


def _read(client: TestClient, params: dict, seq: int) -> list[int]:
    """Open the table of `params` (its columns) and read every row; return their row numbers."""
    info = client.get("/api/table/info", params=params)
    assert info.status_code == 200, info.text
    read = client.post(
        "/api/table/read",
        params={**params, "table": "t"},
        json={"seq": seq, "rows": [0, info.json()["total_rows"]], "columns": [0, COLUMNS]},
    )
    assert read.status_code == 200, read.text
    return read.json()["row_numbers"]


def _passing(frame: pl.DataFrame, low: float) -> list[int]:
    """Return the row numbers of the rows whose x is from `low` to 1."""
    return frame.with_row_index("n").filter(pl.col("x").is_between(low, 1))["n"].to_list()


def _copy_files(cache: Path) -> dict[str, int]:
    """Return the files in the directories of the table's copy under the column cache, with their modification times."""
    return {p.name: p.stat().st_mtime_ns for p in cache.glob(f"*/{COPY_DIR}/*")}


def _made(cache: Path) -> dict[str, int]:
    """Wait for the copy to be made, and return the files of its directory."""
    deadline = time.monotonic() + TIMEOUT
    while True:
        found = _copy_files(cache)
        if any(name.endswith(".copy.parquet") for name in found):
            return found
        assert time.monotonic() < deadline, "the copy was not made"
        time.sleep(0.1)


def test_the_copy_is_made_once_kept_across_filters_and_boxes_and_goes_with_the_server(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    scatter_frame: pl.DataFrame,
    tmp_path: Path,
) -> None:
    """Opening the table makes one copy beside the caches of the table; a new local filter and a new box (which empty those caches) read the rows from it and leave it as it is; it goes when the server ends (the window closed, or Load of other data)."""
    cache = tmp_path / "cache"
    with serve([scatter_path]) as client:
        assert _read(client, _register(client, 0), 1) == _passing(scatter_frame, 0)
        made = _made(cache)
        assert len(made) == 1
        assert not list(cache.glob(f"*/{TABLE_DIR}/*.copy.parquet"))
        assert _read(client, _register(client, -1), 2) == _passing(scatter_frame, -1)
        plot = client.post("/api/plot", json=PLOT).json()
        box = {"task": plot["meta"]["task"], "panel": 0, "x_range": [-1, 1], "y_range": [-1, 1]}
        assert client.post("/api/selection", json=box).status_code == 200
        read = client.post("/api/table/read", params={"table": "s"}, json={"seq": 1, "rows": [0, 10], "columns": [0, 5]})
        assert read.status_code == 200, read.text
        assert _read(client, _register(client, 0.5), 3) == _passing(scatter_frame, 0.5)
        assert _copy_files(cache) == made
    assert _copy_files(cache) == {}


def test_an_input_larger_than_the_limit_has_no_copy(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    scatter_frame: pl.DataFrame,
    tmp_path: Path,
) -> None:
    """With ``cache.copy_max_gb`` below the size of the input's files, the table reads the right rows from the files and no copy is made; 0 makes none either."""
    for limit in (scatter_path.stat().st_size / 2**30 / 2, 0):
        with serve([scatter_path], settings=Settings(cache=CacheSettings(copy_max_gb=limit))) as client:
            assert _read(client, _register(client, 0), 1) == _passing(scatter_frame, 0)
            assert _read(client, _register(client, -1), 2) == _passing(scatter_frame, -1)
            time.sleep(1)
            assert _copy_files(tmp_path / "cache") == {}
            assert not list((tmp_path / "cache").glob("**/*.copy.parquet"))


def test_load_empties_the_directory_of_the_copy(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    scatter_frame: pl.DataFrame,
    tmp_path: Path,
) -> None:
    """A copy a server that did not end left (a crash) goes on the next Load of the input."""
    cache = tmp_path / "cache"
    with serve([scatter_path]) as client:
        assert _read(client, _register(client, 0), 1) == _passing(scatter_frame, 0)
        directory = next(cache.glob(f"*/{COPY_DIR}"))
    left = directory / "left.copy.parquet"
    left.write_bytes(b"left")
    with serve([scatter_path]) as client:
        _register(client, 0)
        assert not left.exists()


def test_the_copy_holds_the_columns_of_the_input_and_no_flag_column(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    scatter_frame: pl.DataFrame,
    tmp_path: Path,
) -> None:
    """With a flag column in the table, the copy holds every column of the input in its order, with its values, and no flag column, which the table reads from the column cache."""
    with serve([scatter_path]) as client:
        assert client.post("/api/flags", json={"column": "x", "op": "ge", "value": 0}).status_code == 200
        params = _register(client, 0)
        info = client.get("/api/table/info", params=params).json()
        assert len(info["columns"]) == COLUMNS + 1
        made = _made(tmp_path / "cache")
        copy = next((tmp_path / "cache").glob(f"*/{COPY_DIR}/{next(iter(made))}"))
        assert pl.read_parquet(copy).equals(scatter_frame)
        read = client.post(
            "/api/table/read",
            params={**params, "table": "t"},
            json={"seq": 1, "rows": [0, 10**6], "columns": [0, COLUMNS + 1]},
        )
        assert read.status_code == 200, read.text
        assert read.json()["row_numbers"] == _passing(scatter_frame, 0)


def test_reading_the_input_as_the_table_to_join_keeps_its_copy(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    scatter_frame: pl.DataFrame,
    tmp_path: Path,
) -> None:
    """The input read again as the table to join shares its folder of the column cache: its Load leaves the copy the table reads as it is."""
    cache = tmp_path / "cache"
    with serve([scatter_path]) as client:
        assert _read(client, _register(client, 0), 1) == _passing(scatter_frame, 0)
        made = _made(cache)
        loaded = client.post("/api/join/source", json={"paths": [str(scatter_path)], "recursive": False})
        assert loaded.status_code == 200, loaded.text
        assert _copy_files(cache) == made
        assert _read(client, _register(client, -1), 2) == _passing(scatter_frame, -1)
        assert _copy_files(cache) == made


def _labels(client: TestClient, params: dict, seq: int) -> list[str]:
    """Open the table of `params` and return the cells of its column ``label`` over every row."""
    info = client.get("/api/table/info", params=params)
    assert info.status_code == 200, info.text
    names = [c["name"] for c in info.json()["columns"]]
    read = client.post(
        "/api/table/read",
        params={**params, "table": "t"},
        json={"seq": seq, "rows": [0, info.json()["total_rows"]], "columns": [0, len(names)]},
    )
    assert read.status_code == 200, read.text
    return read.json()["cells"][names.index("label")]


def test_a_column_transformed_with_the_copy_made_reads_its_values_transformed(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    scatter_frame: pl.DataFrame,
    tmp_path: Path,
) -> None:
    """With the copy made (``ready``), the table reads a column transformed from the column cache, not from the copy: the values transformed, and those of the input after Restore."""
    cache = tmp_path / "cache"
    labels = scatter_frame.filter(pl.col("x").is_between(0, 1))["label"].to_list()
    with serve([scatter_path]) as client:
        assert _labels(client, _register(client, 0), 1) == labels
        made = _made(cache)
        transformed = client.post("/api/transforms", json={"column": "label", "expr": 'pl.col("label") + "!"'})
        assert transformed.status_code == 200, transformed.text
        assert _labels(client, _register(client, 0), 2) == [f"{v}!" for v in labels]
        assert client.post("/api/transforms/restore", json={"column": "label"}).status_code == 200
        assert _labels(client, _register(client, 0), 3) == labels
        assert _copy_files(cache) == made
