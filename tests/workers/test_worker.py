"""Tests of the worker's entry point run as a process: its protocol over stdin and stdout."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from ddviz.shared.manifest import read_manifest
from ddviz.workers.runner import worker_command

TIMEOUT = 60


def _start() -> subprocess.Popen:
    """Start a worker the way the pools do, with pipes for its stdin and stdout."""
    return subprocess.Popen(
        worker_command("ddviz.workers.worker"),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )


def _task(scatter_path: Path, out: Path, **extra: object) -> bytes:
    """Return the line of a schema task of `scatter_path` writing into `out`, with the `extra` keys (``reuse``)."""
    task = {"kind": "schema", "paths": [str(scatter_path)], "out": str(out), **extra}
    return (json.dumps(task) + "\n").encode()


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


def test_a_worker_runs_tasks_to_reuse_it_one_after_another_until_stdin_closes(tmp_path: Path, scatter_path: Path) -> None:
    """Given tasks with ``"reuse": true``, the worker runs a task, an error and another task in turn, and exits 0 once stdin closes."""
    worker = _start()
    bad = {"kind": "schema", "paths": [str(tmp_path / "none.parquet")], "out": str(tmp_path / "bad"), "reuse": True}
    tasks = _task(scatter_path, tmp_path / "first", reuse=True) + (json.dumps(bad) + "\n").encode()
    tasks += _task(scatter_path, tmp_path / "second", reuse=True)
    stdout, _ = worker.communicate(tasks, timeout=TIMEOUT)
    assert worker.returncode == 0
    assert _types(stdout) == ["ready", "done", "error", "done"]
    for out in ("first", "second"):
        names = [c["name"] for c in read_manifest(tmp_path / out)["columns"]]
        assert names == ["x", "y", "label", "color", "facet"]


def test_a_worker_exits_after_a_task_without_reuse(tmp_path: Path, scatter_path: Path) -> None:
    """After a task with ``"reuse": true``, a task without it is the worker's last: it exits 0 and leaves the next line unread."""
    worker = _start()
    tasks = _task(scatter_path, tmp_path / "first", reuse=True) + _task(scatter_path, tmp_path / "second")
    tasks += _task(scatter_path, tmp_path / "third")
    stdout, _ = worker.communicate(tasks, timeout=TIMEOUT)
    assert worker.returncode == 0
    assert _types(stdout) == ["ready", "done", "done"]
    assert not (tmp_path / "third").exists()
