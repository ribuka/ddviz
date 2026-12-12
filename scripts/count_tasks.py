"""A pytest plugin that counts the worker tasks and the server starts of each test.

The time of a server test is about ``0.25 s * tasks + 0.7 s * starts``
(`docs/spec/development.md` "サーバーのテスト"): count both before and after rewriting
server tests, rather than timing them, which varies with the machine's load.

Run it serially, from the repository root::

    PYTHONPATH=scripts uv run -m pytest -p count_tasks --count-tasks=tmp/<task-name>/counts.tsv tests/server/<file>.py -q

It writes one line per test to the path given, the node id, the tasks and
the starts separated by tabs, and prints, at the end of the run, each file's
totals and ``0.25 * tasks + 0.7 * starts``. A task is a call of
`ddviz.workers.runner.WorkerPool.submit`; a start is a call of
`ddviz.server.broker.TaskBroker.start`, which the app's lifespan makes once.
With ``-n`` (pytest-xdist) the tests run in other processes, which this
plugin does not see: it then stops the run before any test, counting
nothing. Without ``--count-tasks`` it does nothing.
"""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Callable, Generator
from functools import wraps
from pathlib import Path

import pytest

from ddviz.server.broker import TaskBroker
from ddviz.workers.runner import WorkerPool

# Seconds a task and the rest of a server start take (`docs/spec/development.md` "サーバーのテスト").
TASK_SECONDS = 0.25
START_SECONDS = 0.7


class Counts:
    """The tasks and the server starts of each test, by node id."""

    def __init__(self) -> None:
        self.current: str | None = None
        self.tasks: Counter[str] = Counter()
        self.starts: Counter[str] = Counter()
        self.order: list[str] = []

    def counted(self, counter: Counter[str], method: Callable) -> Callable:
        """Return `method` that first adds 1 to `counter` for the test running."""

        @wraps(method)
        def call(*args: object, **kwargs: object) -> object:
            if self.current is not None:
                counter[self.current] += 1
            return method(*args, **kwargs)

        return call


COUNTS = pytest.StashKey[Counts]()
PATCH = pytest.StashKey[pytest.MonkeyPatch]()


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add ``--count-tasks``, the path to write the counts to."""
    parser.addoption(
        "--count-tasks",
        metavar="PATH",
        default=None,
        help="write the worker tasks and the server starts of each test to PATH (tab separated); run serially",
    )


def pytest_configure(config: pytest.Config) -> None:
    """Count from here on when ``--count-tasks`` is given; refuse a run with ``-n``."""
    if config.getoption("count_tasks") is None:
        return
    workers = getattr(config.option, "numprocesses", None)
    if workers not in (None, 0) or "PYTEST_XDIST_WORKER" in os.environ:
        raise pytest.UsageError("--count-tasks counts only a serial run: drop -n (nothing was counted)")
    counts = Counts()
    patch = pytest.MonkeyPatch()
    patch.setattr(WorkerPool, "submit", counts.counted(counts.tasks, WorkerPool.submit))
    patch.setattr(TaskBroker, "start", counts.counted(counts.starts, TaskBroker.start))
    config.stash[COUNTS] = counts
    config.stash[PATCH] = patch



@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item: pytest.Item) -> Generator[None, object, object]:
    """Count what `item` does, from its setup to its teardown, under its node id."""
    counts = item.config.stash.get(COUNTS, None)
    if counts is None:
        return (yield)
    counts.current = item.nodeid
    counts.order.append(item.nodeid)
    try:
        return (yield)
    finally:
        counts.current = None


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter, config: pytest.Config) -> None:
    """Write the counts of each test and print each file's totals."""
    counts = config.stash.get(COUNTS, None)
    if counts is None:
        return
    path = Path(config.getoption("count_tasks"))
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{nodeid}\t{counts.tasks[nodeid]}\t{counts.starts[nodeid]}\n" for nodeid in counts.order]
    path.write_text("".join(lines), encoding="utf-8", newline="\n")
    files: dict[str, tuple[int, int]] = {}
    for nodeid in counts.order:
        name = nodeid.split("::", 1)[0]
        tasks, starts = files.get(name, (0, 0))
        files[name] = (tasks + counts.tasks[nodeid], starts + counts.starts[nodeid])
    terminalreporter.write_sep("=", "worker tasks and server starts")
    total = (sum(t for t, _ in files.values()), sum(s for _, s in files.values()))
    for name, (tasks, starts) in [*files.items(), ("total", total)]:
        weighted = TASK_SECONDS * tasks + START_SECONDS * starts
        terminalreporter.write_line(f"{name}: tasks {tasks}, starts {starts}, 0.25*tasks+0.7*starts {weighted:.1f}")
    terminalreporter.write_line(f"wrote {len(lines)} tests to {path}")


def pytest_unconfigure(config: pytest.Config) -> None:
    """Put back what `pytest_configure` wrapped."""
    patch = config.stash.get(PATCH, None)
    if patch is not None:
        patch.undo()
