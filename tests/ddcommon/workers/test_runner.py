"""Tests of the worker pool with real worker processes."""

from __future__ import annotations

import gc
import queue
import subprocess
import sys
import time
import weakref
from collections.abc import Iterator
from pathlib import Path

import pytest

from ddcommon.workers import runner
from ddcommon.workers.jobs import WorkerJob
from ddcommon.workers.runner import WorkerPool, exit_message, worker_command
from ddviz.shared.manifest import read_manifest
from ddviz.shared.scatter import ScatterSpec
from ddviz.shared.tasks import ConvertTask, task_to_dict

TIMEOUT = 60


@pytest.fixture
def pool(tmp_path: Path) -> Iterator[tuple[WorkerPool, queue.Queue]]:
    """Start a pool whose events land in a queue."""
    events: queue.Queue = queue.Queue()
    job = WorkerJob(None)
    with open(tmp_path / "workers.log", "ab") as log:
        started = WorkerPool(
            tmp_path / "tasks",
            lambda i, m: events.put((i, m)),
            job,
            log,
            worker_command("ddviz.workers.worker"),
        )
        yield started, events
        started.close()
        job.close()


def _until_end(events: queue.Queue, task_id: int) -> dict:
    """Return the final message of a task, skipping progress."""
    while True:
        got, message = events.get(timeout=TIMEOUT)
        if got == task_id and message["type"] in ("done", "error", "cancelled"):
            return message


def test_schema_task_writes_its_manifest(
    pool: tuple, scatter_path: Path, tmp_path: Path
) -> None:
    """A schema task ends with done and lists the columns."""
    workers, events = pool
    task_id = workers.submit({"kind": "schema", "paths": [str(scatter_path)]})
    assert _until_end(events, task_id) == {"type": "done"}
    columns = read_manifest(tmp_path / "tasks" / str(task_id))["columns"]
    assert [c["name"] for c in columns] == ["x", "y", "label", "color", "facet"]


def test_a_new_task_kills_the_running_one(
    pool: tuple, scatter_spec: ScatterSpec, tmp_path: Path
) -> None:
    """Submitting again cancels the first task and removes its output; the second completes."""
    workers, events = pool
    first = workers.submit({"kind": "plot", "spec": scatter_spec.to_dict()})
    second = workers.submit({"kind": "plot", "spec": scatter_spec.to_dict()})
    assert _until_end(events, first) == {"type": "cancelled"}
    assert not (tmp_path / "tasks" / str(first)).exists()
    assert _until_end(events, second) == {"type": "done"}
    assert read_manifest(tmp_path / "tasks" / str(second))["kind"] == "plot"


def test_cancel_kills_the_running_task(
    pool: tuple, scatter_spec: ScatterSpec, tmp_path: Path
) -> None:
    """Cancelling ends the running task as cancelled and removes its output."""
    workers, events = pool
    task_id = workers.submit({"kind": "plot", "spec": scatter_spec.to_dict()})
    workers.cancel()
    assert _until_end(events, task_id) == {"type": "cancelled"}
    assert not (tmp_path / "tasks" / str(task_id)).exists()
    workers.cancel()


def test_a_failing_task_reports_an_error(pool: tuple, tmp_path: Path) -> None:
    """A task on a missing file ends with an error message."""
    workers, events = pool
    task_id = workers.submit(
        {"kind": "schema", "paths": [str(tmp_path / "missing.parquet")]}
    )
    message = _until_end(events, task_id)
    assert message["type"] == "error"


def test_convert_task_writes_each_column(
    pool: tuple, scatter_path: Path, tmp_path: Path
) -> None:
    """A convert task reports progress per column and leaves one file each."""
    workers, events = pool
    files = {c: str(tmp_path / "parts" / f"{c}.parquet") for c in ("x", "label")}
    task = ConvertTask(
        str(tmp_path / "schema.parquet"),
        {"x": "Float64", "label": "String"},
        [str(scatter_path)],
        [files],
        {},
    )
    task_id = workers.submit(task_to_dict(task))
    seen = []
    while True:
        got, message = events.get(timeout=TIMEOUT)
        if got != task_id:
            continue
        if message["type"] != "progress":
            break
        seen.append(message["column"])
    assert message == {"type": "done"}
    assert seen == ["x", "label"]
    assert all(Path(f).exists() for f in files.values())


def test_a_new_task_keeps_the_output_of_a_finished_one(
    pool: tuple, scatter_spec: ScatterSpec, tmp_path: Path
) -> None:
    """A task submitted right after another's done, while its worker still exits, leaves that output and gets no cancel."""
    workers, events = pool
    first = workers.submit({"kind": "plot", "spec": scatter_spec.to_dict()})
    assert _until_end(events, first) == {"type": "done"}
    second = workers.submit({"kind": "plot", "spec": scatter_spec.to_dict()})
    assert read_manifest(tmp_path / "tasks" / str(first))["kind"] == "plot"
    assert _until_end(events, second) == {"type": "done"}
    assert (tmp_path / "tasks" / str(first)).exists()


# A worker that takes its task and ends as polars does when an allocation
# fails past the job's memory cap: a fail-fast abort.
_ABORTING_WORKER = (
    'import os, sys; print(\'{"type": "ready"}\', flush=True); '
    "sys.stdin.readline(); os._exit(-1073740791)"
)


@pytest.mark.skipif(sys.platform != "win32", reason="a Windows exit code")
def test_a_worker_aborted_past_the_memory_cap_is_told_in_words(tmp_path: Path) -> None:
    """A worker that ends with 0xC0000409 before its task ends reports the memory cap, not the bare code."""
    events: queue.Queue = queue.Queue()
    job = WorkerJob(16 * 2**30)
    with open(tmp_path / "workers.log", "ab") as log:
        workers = WorkerPool(
            tmp_path / "tasks",
            lambda i, m: events.put((i, m)),
            job,
            log,
            [sys.executable, "-c", _ABORTING_WORKER],
        )
        try:
            task_id = workers.submit({"kind": "schema", "paths": []})
            message = _until_end(events, task_id)
        finally:
            workers.close()
            job.close()
    assert message == {"type": "error", "message": exit_message(0xC0000409, 16 * 2**30)}
    assert "It likely exceeded the memory limit (16.0 GB" in message["message"]


@pytest.fixture
def unraisable(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Collect the exceptions Python ignores (as in a file's finalizer) while the test runs."""
    seen: list[str] = []
    monkeypatch.setattr(sys, "unraisablehook", lambda raised: seen.append(repr(raised.exc_value)))
    return seen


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


def _collect(started: list[subprocess.Popen]) -> None:
    """Drop the started workers and wait until the GC has finalized each one's stdin.

    Call once the test holds no other reference to the pool or its
    workers: a reader thread still ending holds its task's worker a moment.
    """
    pipes = [weakref.ref(p.stdin) for p in started if p.stdin is not None]
    started.clear()
    deadline = time.monotonic() + TIMEOUT
    while any(pipe() is not None for pipe in pipes):
        assert time.monotonic() < deadline, "a worker's stdin was never collected"
        gc.collect()
        time.sleep(0.01)


def test_a_closed_pool_ends_a_task_cancelled_without_a_worker(
    tmp_path: Path, unraisable: list[str], started: list[subprocess.Popen]
) -> None:
    """A task given after close ends cancelled, starts no worker, and leaves nothing half written for the finalizer (Issue #593)."""
    events: queue.Queue = queue.Queue()
    job = WorkerJob(None)
    with open(tmp_path / "workers.log", "ab") as log:
        workers = WorkerPool(
            tmp_path / "tasks",
            lambda i, m: events.put((i, m)),
            job,
            log,
            worker_command("ddviz.workers.worker"),
        )
        workers.close()
        before = len(started)
        task_id = workers.submit({"kind": "schema", "paths": []})
        assert _until_end(events, task_id) == {"type": "cancelled"}
        assert len(started) == before
        assert events.empty()
        job.close()
    del workers
    _collect(started)
    assert unraisable == []


def test_a_task_given_to_a_dead_standby_ends_as_its_exit(
    tmp_path: Path, unraisable: list[str], started: list[subprocess.Popen]
) -> None:
    """A standby that died before its task is told as an exit with its code, not raised, and its pipe is closed (Issue #593)."""
    events: queue.Queue = queue.Queue()
    job = WorkerJob(None)
    with open(tmp_path / "workers.log", "ab") as log:
        workers = WorkerPool(
            tmp_path / "tasks",
            lambda i, m: events.put((i, m)),
            job,
            log,
            [sys.executable, "-c", "pass"],
        )
        try:
            standby = started[0]
            standby.wait(TIMEOUT)
            task_id = workers.submit({"kind": "schema", "paths": []})
            message = _until_end(events, task_id)
        finally:
            workers.close()
            job.close()
    assert message == {"type": "error", "message": exit_message(0, None)}
    del workers, standby
    _collect(started)
    assert unraisable == []


@pytest.mark.parametrize(
    ("limit", "shown"),
    [(8 * 2**30, "(8.0 GB, 50% of physical memory)"), (4 * 2**30, "(4.0 GB, 25% of physical memory)")],
)
def test_a_fail_fast_abort_names_the_memory_cap_and_its_share(
    monkeypatch: pytest.MonkeyPatch, limit: int, shown: str
) -> None:
    """A fail-fast abort names, in English, the cap in GB and its share of the physical memory."""
    monkeypatch.setattr(runner, "physical_memory", lambda: 16 * 2**30)
    assert exit_message(0xC0000409, limit) == (
        "The worker process exited abnormally (exit code 0xC0000409). "
        f"It likely exceeded the memory limit {shown}. "
        "Aggregating data with many rows can exceed the memory limit."
    )


def test_exit_messages_name_the_cause_they_can() -> None:
    """Without a cap a fail-fast abort tells of memory in English; other codes show themselves, in hex when large."""
    message = exit_message(0xC0000409, None)
    assert message == (
        "The worker process exited abnormally (exit code 0xC0000409). "
        "It likely ran out of memory. "
        "Aggregating data with many rows can exceed the memory limit."
    )
    assert message.isascii()
    assert exit_message(1, None) == "処理のプロセスが異常終了した（終了コード 1）"
    assert exit_message(0xC0000005, None) == (
        "処理のプロセスが異常終了した（終了コード 0xC0000005）"
    )


def test_a_worker_is_started_without_the_splash(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The worker, the same exe, starts with the bootloader's splash turned off."""
    import subprocess
    import types

    started: list[dict] = []

    def popen(command: list[str], **kwargs: object) -> object:
        started.append(kwargs)
        return types.SimpleNamespace(pid=1)

    monkeypatch.setattr(runner.subprocess, "Popen", popen)
    monkeypatch.setenv("DDVIZ_TEST_KEPT", "yes")
    job = types.SimpleNamespace(creationflags=0, adopt=lambda pid: None)
    WorkerPool(tmp_path, lambda i, m: None, job, subprocess.DEVNULL, ["worker"])
    (kwargs,) = started
    assert kwargs["env"]["PYINSTALLER_SUPPRESS_SPLASH_SCREEN"] == "1"
    assert kwargs["env"]["DDVIZ_TEST_KEPT"] == "yes"


def test_a_worker_runs_the_app_module_or_the_exe_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside the exe a worker runs the module the app names; the exe starts itself with ``--worker``."""
    assert worker_command("app.workers.worker") == [
        sys.executable,
        "-m",
        "app.workers.worker",
    ]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert worker_command("app.workers.worker") == [sys.executable, "--worker"]
