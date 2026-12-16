"""Tests of the worker pool with real worker processes."""

from __future__ import annotations

import gc
import queue
import subprocess
import sys
import time
import weakref
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from ddviz.shared.manifest import read_manifest
from ddviz.shared.scatter import ScatterSpec
from ddviz.shared.tasks import ConvertTask, task_to_dict
from ddviz.workers import runner
from ddviz.workers.jobs import WorkerJob
from ddviz.workers.runner import WorkerPool, exit_message, worker_command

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
    assert exit_message(1, None) == "The worker process exited abnormally (exit code 1)"
    assert exit_message(0xC0000005, None) == (
        "The worker process exited abnormally (exit code 0xC0000005)"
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


# A worker that answers each task with its process id, after sleeping the
# task's ``sleep`` seconds; ``fail`` answers error, and ``exit`` exits after.
# It reads the next task only when started with ``--reuse``.
_ANSWERING_WORKER = """
import json, os, sys, time
print(json.dumps({"type": "ready"}), flush=True)
while line := sys.stdin.readline():
    task = json.loads(line)
    time.sleep(task.get("sleep", 0))
    kind = "error" if task.get("fail") else "done"
    print(json.dumps({"type": kind, "pid": os.getpid()}), flush=True)
    if task.get("exit") or "--reuse" not in sys.argv:
        sys.exit(1 if task.get("fail") else 0)
"""


@pytest.fixture
def answering(tmp_path: Path) -> Iterator[Callable[..., tuple[WorkerPool, queue.Queue]]]:
    """Return a maker of pools of `_ANSWERING_WORKER`, told to reuse its workers when the pool does; close them after."""
    made: list[WorkerPool] = []
    job = WorkerJob(None)
    with open(tmp_path / "workers.log", "ab") as log:

        def make(**kwargs: bool) -> tuple[WorkerPool, queue.Queue]:
            events: queue.Queue = queue.Queue()
            command = [sys.executable, "-c", _ANSWERING_WORKER]
            if kwargs.get("reuse"):
                command.append("--reuse")
            pool = WorkerPool(tmp_path / "tasks", lambda i, m: events.put((i, m)), job, log, command, **kwargs)
            made.append(pool)
            return pool, events

        yield make
        for pool in made:
            pool.close()
        job.close()


def test_a_reusing_pool_answers_task_after_task_with_the_same_worker(answering: Callable) -> None:
    """With ``reuse``, the worker that answered a task, done or error, answers the next ones."""
    workers, events = answering(reuse=True)
    first = _until_end(events, workers.submit({}))
    failed = _until_end(events, workers.submit({"fail": True}))
    third = _until_end(events, workers.submit({}))
    assert [first["type"], failed["type"], third["type"]] == ["done", "error", "done"]
    assert first["pid"] == failed["pid"] == third["pid"]


def test_a_pool_answers_each_task_with_a_new_worker_by_default(answering: Callable) -> None:
    """Without ``reuse`` (False by default), every task goes to the standby, a new worker."""
    workers, events = answering()
    first = _until_end(events, workers.submit({}))
    second = _until_end(events, workers.submit({}))
    assert first["type"] == second["type"] == "done"
    assert first["pid"] != second["pid"]


def test_a_reusing_pool_kills_the_running_task_and_hands_the_next_to_the_standby(answering: Callable) -> None:
    """A task submitted while one runs ends that one cancelled; the standby answers it, and is reused from then on."""
    workers, events = answering(reuse=True)
    kept = _until_end(events, workers.submit({}))
    slow = workers.submit({"sleep": 30})
    second = workers.submit({})
    assert _until_end(events, slow) == {"type": "cancelled"}
    answered = _until_end(events, second)
    assert answered["type"] == "done"
    assert answered["pid"] != kept["pid"]
    assert _until_end(events, workers.submit({}))["pid"] == answered["pid"]


def test_a_reusing_pool_cancels_the_running_task_only(answering: Callable) -> None:
    """``cancel`` kills a running task; with the task answered, it leaves the worker to answer the next."""
    workers, events = answering(reuse=True)
    slow = workers.submit({"sleep": 30})
    workers.cancel()
    assert _until_end(events, slow) == {"type": "cancelled"}
    kept = _until_end(events, workers.submit({}))
    workers.cancel()
    assert _until_end(events, workers.submit({}))["pid"] == kept["pid"]


def test_a_reusing_pool_hands_the_task_after_an_exited_worker_to_the_standby(
    answering: Callable, started: list[subprocess.Popen]
) -> None:
    """A worker that exited after its error does not get the next task: the standby answers it."""
    workers, events = answering(reuse=True)
    failed = _until_end(events, workers.submit({"fail": True, "exit": True}))
    assert failed["type"] == "error"
    started[0].wait(TIMEOUT)  # the first standby took the task
    answered = _until_end(events, workers.submit({}))
    assert answered["type"] == "done"
    assert answered["pid"] != failed["pid"]
    assert events.empty()


def test_closing_a_reusing_pool_kills_the_kept_worker(
    answering: Callable, started: list[subprocess.Popen]
) -> None:
    """``close`` kills the worker kept for the next task, with the standby."""
    workers, events = answering(reuse=True)
    assert _until_end(events, workers.submit({}))["type"] == "done"
    kept = started[0]  # the first standby took the task
    assert kept.poll() is None
    workers.close()
    assert kept.wait(TIMEOUT) is not None
    assert all(p.poll() is not None for p in started)


def test_releasing_a_reusing_pool_kills_the_kept_worker_and_the_standby_answers_next(
    answering: Callable, started: list[subprocess.Popen]
) -> None:
    """``release`` kills the worker kept for the next task; the standby answers the next task, and is kept from then on."""
    workers, events = answering(reuse=True)
    kept = _until_end(events, workers.submit({}))
    workers.release()
    assert started[0].wait(TIMEOUT) is not None  # the first standby took the task
    answered = _until_end(events, workers.submit({}))
    assert answered["type"] == "done"
    assert answered["pid"] != kept["pid"]
    assert _until_end(events, workers.submit({}))["pid"] == answered["pid"]


def test_releasing_a_reusing_pool_leaves_the_running_task(answering: Callable) -> None:
    """``release`` while a task runs leaves it to answer, and without a task it does nothing."""
    workers, events = answering(reuse=True)
    workers.release()
    running = workers.submit({"sleep": 1})
    workers.release()
    assert _until_end(events, running)["type"] == "done"


def test_a_pool_starts_one_standby_by_default(
    answering: Callable, started: list[subprocess.Popen]
) -> None:
    """Without ``standbys``, a new pool starts one worker, its standby."""
    answering()
    assert len(started) == 1


def test_a_pool_with_two_standbys_hands_two_tasks_to_them_oldest_first(
    answering: Callable, started: list[subprocess.Popen]
) -> None:
    """With ``standbys=2``, the two workers started with the pool answer the next two tasks, in the order they started.

    So a task submitted right after another goes to a worker started before
    the first task, not to the one started when it was submitted. A worker
    exits once it answered: the one that exits tells which worker answered
    (the answer's process id is not the started one's where Python starts
    through a launcher).
    """
    workers, events = answering(standbys=2)
    assert len(started) == 2
    assert _until_end(events, workers.submit({}))["type"] == "done"
    assert started[0].wait(TIMEOUT) == 0
    assert started[1].poll() is None
    assert _until_end(events, workers.submit({}))["type"] == "done"
    assert started[1].wait(TIMEOUT) == 0
    assert all(p.poll() is None for p in started[2:])


def test_a_pool_with_two_standbys_keeps_two_and_close_ends_every_worker(
    answering: Callable, started: list[subprocess.Popen]
) -> None:
    """Each task starts one worker, so two standbys stay waiting; ``close`` ends every worker the pool started."""
    workers, events = answering(standbys=2)
    _until_end(events, workers.submit({}))
    assert len(started) == 3
    workers.submit({"sleep": 30})
    assert len(started) == 4
    waiting = started[2:]
    assert all(p.poll() is None for p in waiting)
    workers.close()
    assert all(p.wait(TIMEOUT) is not None for p in started)


@pytest.fixture
def real(tmp_path: Path) -> Iterator[Callable[..., tuple[WorkerPool, queue.Queue, WorkerJob]]]:
    """Return a maker of pools of the app's real worker, with the job they share; close them after."""
    made: list[WorkerPool] = []
    job = WorkerJob(None)
    with open(tmp_path / "workers.log", "ab") as log:

        def make(**kwargs: int) -> tuple[WorkerPool, queue.Queue, WorkerJob]:
            events: queue.Queue = queue.Queue()
            command = worker_command("ddviz.workers.worker")
            pool = WorkerPool(tmp_path / "tasks", lambda i, m: events.put((i, m)), job, log, command, **kwargs)
            made.append(pool)
            return pool, events, job

        yield make
        for pool in made:
            pool.close()
        job.close()


def _wait_for(condition: Callable[[], bool]) -> None:
    """Wait until `condition` holds, failing after `TIMEOUT` seconds."""
    deadline = time.monotonic() + TIMEOUT
    while not condition():
        assert time.monotonic() < deadline, "the condition never held"
        time.sleep(0.01)


def test_sleep_ends_every_standby_and_leaves_no_process_in_the_job(
    real: Callable, started: list[subprocess.Popen]
) -> None:
    """``sleep`` on a pool without a task ends its standbys, and with them every process of the job (on Windows; there is no job elsewhere)."""
    workers, _, job = real(standbys=2)
    assert len(started) == 2
    workers.sleep()
    assert all(p.poll() is not None for p in started)
    _wait_for(lambda: not job.process_ids())


def test_sleep_leaves_the_running_task_to_end_done(
    answering: Callable, started: list[subprocess.Popen]
) -> None:
    """A task running while the pool sleeps is not killed: it ends done; only the standby ends."""
    workers, events = answering()
    running = workers.submit({"sleep": 1})
    workers.sleep()
    assert started[1].poll() is not None  # the standby started for the next task
    assert _until_end(events, running)["type"] == "done"


def test_sleep_leaves_the_kept_worker_to_answer_the_next_task(answering: Callable) -> None:
    """In a pool that reuses its workers, the worker kept after answering survives ``sleep`` and answers the next task."""
    workers, events = answering(reuse=True)
    kept = _until_end(events, workers.submit({}))
    workers.sleep()
    assert _until_end(events, workers.submit({}))["pid"] == kept["pid"]


@pytest.mark.parametrize("standbys", [1, 2])
def test_the_first_task_after_sleep_is_answered_and_the_standbys_are_back(
    real: Callable, started: list[subprocess.Popen], scatter_path: Path, standbys: int
) -> None:
    """After ``sleep`` the next task starts one worker more than the pool keeps and goes to the first: it ends done, and then the pool's standbys alone live, as many as before."""
    workers, events, _ = real(standbys=standbys)
    workers.sleep()
    slept = len(started)
    task_id = workers.submit({"kind": "schema", "paths": [str(scatter_path)]})
    assert _until_end(events, task_id) == {"type": "done"}
    assert len(started) == slept + standbys + 1
    assert started[slept].wait(TIMEOUT) == 0  # the worker that took the task
    assert all(p.poll() is None for p in started[slept + 1 :])
    assert all(p.poll() is not None for p in started[:slept])


def test_sleep_on_a_closed_pool_does_nothing(answering: Callable, started: list[subprocess.Popen]) -> None:
    """A closed pool has no standby to end: ``sleep`` neither raises nor starts a worker."""
    workers, _ = answering()
    workers.close()
    workers.sleep()
    assert len(started) == 1
