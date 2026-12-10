"""Tests of the Viewer's child process: started for real, it answers one task of the table, or task after task."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from ddcommon.workers.runner import worker_command
from ddviewer.server.broker import WORKER_MODULE
from ddviewer.shared.dataset import dataset_files
from ddviewer.shared.tasks import TableTask
from ddviewer.workers.worker import REUSE


def _run_child(*tasks: dict, args: tuple[str, ...] = ()) -> tuple[list[dict], int]:
    """Start a child with `args`, give it `tasks` once it is ready, close its stdin, and return its messages and exit code."""
    process = subprocess.Popen(
        [*worker_command(WORKER_MODULE), *args],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
    )
    first = json.loads(process.stdout.readline())
    out, _ = process.communicate("".join(json.dumps(task) + "\n" for task in tasks), timeout=60)
    return [first, *(json.loads(line) for line in out.splitlines())], process.returncode


def _task(path: Path, cache: Path, op: str, request: dict | None = None) -> dict:
    """Return the JSON of a task of the dataset at `path`, with the pool's ``out``."""
    cache.mkdir(exist_ok=True)
    task = TableTask(op, tuple(dataset_files(str(path))), str(cache), request or {})
    return {**task.to_dict(), "out": str(cache / "out")}


def test_the_child_answers_info_after_ready(table_file: Path, tmp_path: Path) -> None:
    """``ready``, then ``done`` with the table's columns and rows, and exit code 0."""
    messages, code = _run_child(_task(table_file, tmp_path / "cache", "info"))
    assert messages[0] == {"type": "ready"}
    assert [m["type"] for m in messages[1:]] == ["done"]
    info = messages[1]["answer"]["response"]
    assert info["total_rows"] == 25
    assert [c["name"] for c in info["columns"]] == ["n", "name", "kind"]
    assert code == 0


def test_the_child_answers_a_read(hive_folder: Path, tmp_path: Path) -> None:
    """The cells of the folder's rows, by column."""
    request = {"seq": 9, "rows": [1, 4], "columns": [0, 1]}
    messages, code = _run_child(_task(hive_folder, tmp_path / "cache", "read", request))
    response = messages[-1]["answer"]["response"]
    assert (response["seq"], response["cells"]) == (9, [["1", "2", "3"]])
    assert code == 0


def test_a_failed_task_is_an_error_message(tmp_path: Path) -> None:
    """A file that cannot be read ends with ``error`` naming the exception, and exit code 1."""
    path = tmp_path / "data.parquet"
    path.write_bytes(b"not parquet")
    messages, code = _run_child(_task(path, tmp_path / "cache", "info"))
    assert messages[-1]["type"] == "error"
    assert messages[-1]["message"]
    assert code == 1


def test_the_child_ends_without_a_task() -> None:
    """A closed stdin ends the standby child with 0 (the pool closing)."""
    process = subprocess.run(
        [sys.executable, "-m", WORKER_MODULE], input="", capture_output=True, text=True, timeout=60, check=False
    )
    assert process.stdout.splitlines() == ['{"type": "ready"}']
    assert process.returncode == 0


def test_a_reused_child_answers_task_after_task_until_stdin_closes(hive_folder: Path, tmp_path: Path) -> None:
    """With `REUSE`, the child answers each task, a failed one too, and exits 0 once stdin is closed."""
    broken = tmp_path / "broken.parquet"
    broken.write_bytes(b"not parquet")
    request = {"seq": 9, "rows": [1, 4], "columns": [0, 1]}
    tasks = (
        _task(hive_folder, tmp_path / "cache", "info"),
        _task(broken, tmp_path / "cache", "info"),
        _task(hive_folder, tmp_path / "cache", "read", request),
    )
    messages, code = _run_child(*tasks, args=(REUSE,))
    assert [m["type"] for m in messages] == ["ready", "done", "error", "done"]
    assert messages[-1]["answer"]["response"]["cells"] == [["1", "2", "3"]]
    assert code == 0


def test_a_child_without_reuse_answers_one_task_only(hive_folder: Path, tmp_path: Path) -> None:
    """Without `REUSE`, the child exits after its first task, the next left unread."""
    task = _task(hive_folder, tmp_path / "cache", "info")
    messages, code = _run_child(task, task)
    assert [m["type"] for m in messages] == ["ready", "done"]
    assert code == 0
