"""Tests of the worker's entry point run as a process: its protocol over stdin and stdout."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from ddcommon.workers.runner import worker_command
from ddviz.shared.manifest import read_manifest
from ddviz.workers.worker import REUSE

TIMEOUT = 60


def _start() -> subprocess.Popen:
    """Start a worker the way the pools do, with pipes for its stdin and stdout."""
    return subprocess.Popen(
        worker_command("ddviz.workers.worker"),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )


def _task(scatter_path: Path, out: Path) -> bytes:
    """Return the line of a schema task of `scatter_path` writing into `out`."""
    return (json.dumps({"kind": "schema", "paths": [str(scatter_path)], "out": str(out)}) + "\n").encode()


def _types(stdout: bytes) -> list[str]:
    """Return the types of the protocol messages a worker wrote, but ``progress``."""
    messages = [json.loads(line) for line in stdout.splitlines()]
    return [m["type"] for m in messages if m["type"] != "progress"]


def test_a_task_given_while_the_worker_starts_runs(tmp_path: Path, scatter_path: Path) -> None:
    """A task written before ``ready`` (as a pool hands its standby a task at once) runs to ``done``."""
    worker = _start()
    stdout, _ = worker.communicate(_task(scatter_path, tmp_path / "out"), timeout=TIMEOUT)
    assert worker.returncode == 0
    assert _types(stdout) == ["ready", "done"]
    names = [c["name"] for c in read_manifest(tmp_path / "out")["columns"]]
    assert names == ["x", "y", "label", "color", "facet"]


def test_a_task_given_after_ready_runs(tmp_path: Path, scatter_path: Path) -> None:
    """A task written after ``ready``, while the worker imports the tasks' modules ahead, runs to ``done``."""
    worker = _start()
    assert json.loads(worker.stdout.readline()) == {"type": "ready"}
    stdout, _ = worker.communicate(_task(scatter_path, tmp_path / "out"), timeout=TIMEOUT)
    assert worker.returncode == 0
    assert _types(stdout) == ["done"]
    names = [c["name"] for c in read_manifest(tmp_path / "out")["columns"]]
    assert names == ["x", "y", "label", "color", "facet"]


def test_a_worker_whose_stdin_closes_without_a_task_exits_quietly() -> None:
    """Without a task (stdin closed), the worker only says ``ready`` and exits 0."""
    worker = _start()
    stdout, _ = worker.communicate(b"", timeout=TIMEOUT)
    assert worker.returncode == 0
    assert _types(stdout) == ["ready"]


def _start_reused() -> subprocess.Popen:
    """Start a worker as the pool that reuses its workers does (`REUSE`)."""
    return subprocess.Popen(
        [*worker_command("ddviz.workers.worker"), REUSE],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )


def test_a_reused_worker_runs_task_after_task_until_stdin_closes(tmp_path: Path, scatter_path: Path) -> None:
    """Started with ``--reuse``, the worker runs a task, an error and another task in turn, and exits 0 once stdin closes."""
    worker = _start_reused()
    bad = (json.dumps({"kind": "schema", "paths": [str(tmp_path / "none.parquet")], "out": str(tmp_path / "bad")}) + "\n").encode()
    tasks = _task(scatter_path, tmp_path / "first") + bad + _task(scatter_path, tmp_path / "second")
    stdout, _ = worker.communicate(tasks, timeout=TIMEOUT)
    assert worker.returncode == 0
    assert _types(stdout) == ["ready", "done", "error", "done"]
    for out in ("first", "second"):
        names = [c["name"] for c in read_manifest(tmp_path / out)["columns"]]
        assert names == ["x", "y", "label", "color", "facet"]
