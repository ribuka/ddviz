"""Helpers of the tests of the transforms' routes: a broker that answers the tasks with the children's code in this process, a server of the table's and the transforms' routes on it, the table it opens, and a snapshot of the files under a path.

The test files import the helpers from here (`from tests.ddviewer.server.conftest import ...`).
"""

from __future__ import annotations

import asyncio
import hashlib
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
from ddviewer.shared.transforms import partial_file, work_folder

#: Runs a request while the test sends others.
THREADS = ThreadPoolExecutor(1)
#: How long a test waits for a request held, in seconds.
WAIT = 30


class InProcessBroker:
    """A broker that answers each task with the children's code; a write waits for `release` when `hold` is set."""

    def __init__(self) -> None:
        self.hold = False
        self.release = threading.Event()
        self.writing = threading.Event()
        self.ops: list[tuple[str, str]] = []
        self._cancelled = threading.Event()

    async def run(self, pool: str, task: dict, seq: int | None) -> dict:
        """Record the task and answer it as a child would; a held write leaves a partial file and waits for `release` or a cancel."""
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
        """Record the cancel; a held write then answers that it was cancelled."""
        self.ops.append((pool, "cancel"))
        if self.writing.is_set():
            self._cancelled.set()


@contextmanager
def serve_transforms(files: tuple[str, ...], cache: Path) -> Generator[tuple[TestClient, InProcessBroker, Transforms]]:
    """Serve the table's and the transforms' routes until the block ends; give the client, its broker and the server's list."""
    cache.mkdir(exist_ok=True)
    broker = InProcessBroker()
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


def table_state(client: TestClient) -> tuple[dict, list[str]]:
    """Return the list of the transforms and the table's columns."""
    listed = client.get("/api/transforms").json()
    info = client.get("/api/table/info").json()
    return listed, [c["name"] for c in info["columns"]]


def run_served(files: tuple[str, ...], cache: Path, test: Callable) -> object:
    """Run a test with the client, the broker and the list of a server, and return what it returns."""
    with serve_transforms(files, cache) as served:
        return test(*served)


def no_transform_files(cache: Path) -> bool:
    """Return whether the transforms' folder holds no file and no folder."""
    folder = cache / "transforms"
    return not folder.exists() or not any(folder.iterdir())


@pytest.fixture
def table(tmp_path: Path) -> tuple[str, ...]:
    """Write a file of 12 rows in row groups of 5: ``n`` 0 to 11, ``x`` i / 4, ``s`` ``v0`` to ``v11``."""
    path = tmp_path / "data" / "t.parquet"
    path.parent.mkdir()
    pl.DataFrame({"n": list(range(12)), "x": [i / 4 for i in range(12)], "s": [f"v{i}" for i in range(12)]}).write_parquet(
        path, row_group_size=5
    )
    return (str(path),)


def snapshot(folder: Path) -> dict[str, tuple[int, int, str]]:
    """Return each file under `folder` by its relative path: its size, modification time (ns) and SHA-256."""
    return {
        str(f.relative_to(folder)): (f.stat().st_size, f.stat().st_mtime_ns, hashlib.sha256(f.read_bytes()).hexdigest())
        for f in sorted(folder.rglob("*"))
        if f.is_file()
    }
