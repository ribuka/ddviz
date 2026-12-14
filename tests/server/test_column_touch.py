"""Tests that the columns a plot used are marked as used in the column cache in the background (`ddviz.server.source.Source.touch_later`)."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ddviz.server import source as source_module
from ddviz.server.settings import CacheSettings
from ddviz.server.source import NONNULL, SCHEMA_JSON, TOUCH_INTERVAL_SECONDS, Source
from ddviz.shared.cache import DAY, ColumnCache
from ddviz.shared.inputs import parquet_files

SIZE = {"width": 400, "height": 300}
HIDE_NULLS = {"show_null_rows": {"color": False, "symbol": False}}
# A day ago: within the limit of unused days, so that reading the input does
# not evict the parts.
OLD = time.time() - DAY


def test_the_answers_do_not_wait_for_the_touch(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A plot, a view and an overview answer while the touch of their columns still runs, which the plot started once for the columns drawn."""
    release = threading.Event()
    finished = threading.Event()
    calls = []

    def touch(self: Source, columns: list[str]) -> None:
        calls.append(sorted(columns))
        assert release.wait(30)
        finished.set()

    monkeypatch.setattr(Source, "touch", touch)
    encoding = {"x": ["x"], "y": ["y"], "color": "color", "col": "facet"}
    with serve([scatter_path]) as client:
        try:
            plot = client.post("/api/plot", json={"encoding": encoding, **SIZE, **HIDE_NULLS})
            view = client.post(
                "/api/view", json={**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [[-1, 1]]}
            )
            overview = client.post("/api/overview", json={"width": 800, "height": 600})
            assert [plot.status_code, view.status_code, overview.status_code] == [200] * 3
            assert view.json()["meta"]["task_seconds"] > 0
            assert overview.json()["meta"]["task_seconds"] > 0
            assert not release.is_set()
        finally:
            release.set()
        assert finished.wait(30)
    assert calls == [["color", "facet", "x", "y"]]


def _write_stored_schema(cache: ColumnCache, files: list[Path]) -> None:
    """Store the schema and non-null counts of ``x`` and ``y`` in the cache, so that reading the input runs no task."""
    columns = [{"name": c, "dtype": "Float64", "numeric": True, "temporal": None} for c in ("x", "y")]
    stored = {"columns": columns, "rows": [1] * len(files), "casts": [], "generated": {}}
    (cache.dir / SCHEMA_JSON).write_text(json.dumps(stored), encoding="utf-8")
    (cache.dir / NONNULL).write_text(json.dumps({"counts": {}, "rows": 0}), encoding="utf-8")


@pytest.fixture
def folder_source(tmp_path: Path, folder_path: Path) -> Source:
    """Return a source of the 3 files of `folder_path` with its columns read, ``x`` and ``y`` of type Float64, and no parts yet."""
    files = parquet_files([folder_path], False)
    _write_stored_schema(ColumnCache(tmp_path / "cache", [folder_path], files), files)
    source = Source(
        [str(folder_path)], False, tmp_path / "cache", tmp_path / "index", CacheSettings, None, tmp_path / "types"
    )
    asyncio.run(source.schema())
    return source


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Return the time `ddviz.server.source` reads as ``monotonic``, which a test advances."""
    now = [1000.0]
    monkeypatch.setattr(source_module, "monotonic", lambda: now[0])
    return now


def _parts(source: Source, column: str) -> list[Path]:
    return source.cache.parts(column, source._key(column))


def _make_old(source: Source, *columns: str) -> None:
    """Write the parts of `columns`, last used a day ago."""
    for column in columns:
        for part in _parts(source, column):
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(b"0")
            os.utime(part, (OLD, OLD))


def _touch_later(source: Source, columns: list[str]) -> None:
    """Call `Source.touch_later` and wait for the touch it starts."""

    async def run() -> None:
        source.touch_later(columns)
        await asyncio.gather(*source._background)

    asyncio.run(run())


def _used_now(source: Source, column: str) -> list[bool]:
    """Return whether each part of `column` was used within the last minute."""
    return [abs(p.stat().st_mtime - time.time()) < 60 for p in _parts(source, column)]


def test_a_column_is_touched_once_within_the_interval(folder_source: Source, clock: list[float]) -> None:
    """Every part of a column is touched; again within the interval, none is; once the interval has passed, all are again."""
    _make_old(folder_source, "x")
    _touch_later(folder_source, ["x"])
    assert _used_now(folder_source, "x") == [True] * 3
    _make_old(folder_source, "x")
    clock[0] += TOUCH_INTERVAL_SECONDS - 1
    _touch_later(folder_source, ["x"])
    assert _used_now(folder_source, "x") == [False] * 3
    clock[0] += 1
    _touch_later(folder_source, ["x"])
    assert _used_now(folder_source, "x") == [True] * 3


def test_a_new_column_is_touched_alone(folder_source: Source, clock: list[float]) -> None:
    """A column not touched yet is touched, beside one touched within the interval, which is not."""
    _make_old(folder_source, "x", "y")
    _touch_later(folder_source, ["x"])
    _make_old(folder_source, "x")
    _touch_later(folder_source, ["x", "y"])
    assert _used_now(folder_source, "x") == [False] * 3
    assert _used_now(folder_source, "y") == [True] * 3


def test_reading_the_input_again_forgets_the_touches(folder_source: Source, clock: list[float]) -> None:
    """After the input is read again, a column touched within the interval is touched again: its parts may be elsewhere."""
    _make_old(folder_source, "x")
    _touch_later(folder_source, ["x"])
    _make_old(folder_source, "x")
    folder_source._schema = None
    asyncio.run(folder_source.schema())
    _touch_later(folder_source, ["x"])
    assert _used_now(folder_source, "x") == [True] * 3


def test_an_error_of_the_touch_is_logged_and_dropped(
    folder_source: Source, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """An `OSError` of the touch in the background goes to the log, not to the caller."""

    def touch(self: Source, columns: list[str]) -> None:
        raise OSError("disk gone")

    monkeypatch.setattr(Source, "touch", touch)
    _touch_later(folder_source, ["x"])
    assert "disk gone" in caplog.text
