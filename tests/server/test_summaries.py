"""`POST /api/summaries`: the summaries of the filter cards of drawing settings at once, with real worker processes."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient

from ddviz.compute.tasks import columns as column_tasks
from ddviz.compute.tasks.columns import run_summary
from ddviz.server.broker import TaskBroker, TaskEnd
from ddviz.shared.tasks import ConvertTask, SummaryTask, Task
from tests.server.test_source_columns import wait_shares

Serve = Callable[..., AbstractContextManager[TestClient]]


@pytest.fixture
def path(tmp_path: Path) -> Path:
    """Write one file of a number with null and NaN, a categorical column with null and a date."""
    frame = pl.DataFrame(
        {
            "n": [1.5, None, float("nan"), 4.0, -2.0],
            "g": ["b", "a", None, "b", "c"],
            "d": [dt.date(2026, 1, d) for d in (3, 1, 2, 5, 4)],
        }
    )
    written = tmp_path / "input.parquet"
    frame.write_parquet(written)
    return written


@pytest.fixture
def tasks(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, type]]:
    """Record the pool and the type of each task sent."""
    sent: list[tuple[str, type]] = []
    run = TaskBroker.run

    async def spy(self: TaskBroker, task: Task, pool: str = "plot") -> TaskEnd:
        sent.append((pool, type(task)))
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", spy)
    return sent


def _summary(client: TestClient, column: str) -> dict:
    """Return the summary of a column by `GET /api/summary`, which succeeds."""
    answer = client.get("/api/summary", params={"column": column})
    assert answer.status_code == 200, answer.text
    return answer.json()


def _summaries(client: TestClient, columns: list[str]) -> dict:
    """Return the answer of `POST /api/summaries`, which succeeds."""
    answer = client.post("/api/summaries", json={"columns": columns})
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_the_columns_are_converted_and_summarized_in_one_task_each(
    serve: Serve, path: Path, tmp_path: Path, tasks: list[tuple[str, type]]
) -> None:
    """Two columns not converted and one converted are converted in one task and summarized in another, as `/api/summary` summarizes each."""
    with serve([path]) as client:
        _summary(client, "d")
    with serve([path]) as client:
        wait_shares(client)
        tasks.clear()
        found = _summaries(client, ["n", "g", "d", "n"])
        sent = list(tasks)
    with serve([path], cache=tmp_path / "other") as client:
        expected = {c: _summary(client, c) for c in ("n", "g", "d")}
    assert sent == [("summary", ConvertTask), ("summary", SummaryTask)]
    assert found == {"summaries": expected, "errors": {}}


def test_a_column_known_is_not_summarized_again(
    serve: Serve, path: Path, tasks: list[tuple[str, type]]
) -> None:
    """A column summarized before is answered without a task; only the others are summarized."""
    with serve([path]) as client:
        wait_shares(client)
        first = _summary(client, "n")
        tasks.clear()
        found = _summaries(client, ["n", "g"])
        assert tasks == [("summary", ConvertTask), ("summary", SummaryTask)]
        tasks.clear()
        assert _summaries(client, ["g", "n"]) == found
        assert tasks == []
    assert found["summaries"]["n"] == first


def test_an_unknown_column_fails_alone(serve: Serve, path: Path) -> None:
    """An unknown column is 400 with the text of `/api/summary`; the others are summarized."""
    with serve([path]) as client:
        found = _summaries(client, ["nope", "g"])
        assert found["errors"] == {"nope": {"status": 400, "detail": "unknown column: nope"}}
        assert list(found["summaries"]) == ["g"]
        answer = client.get("/api/summary", params={"column": "nope"})
        assert (answer.status_code, answer.json()) == (400, {"detail": "unknown column: nope"})


@pytest.mark.parametrize(
    ("body", "status"), [({"columns": []}, 400), ({"columns": "n"}, 422), ({}, 422)]
)
def test_a_request_without_columns_is_refused(serve: Serve, path: Path, body: dict, status: int) -> None:
    """An empty list is 400; a body without a list of columns is refused."""
    with serve([path]) as client:
        assert client.post("/api/summaries", json=body).status_code == status


def test_a_column_that_fails_leaves_the_others_and_is_summarized_again(
    serve: Serve,
    path: Path,
    tmp_path: Path,
    tasks: list[tuple[str, type]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A column whose summary fails is in ``errors`` while the other is summarized; the next request summarizes it again.

    The summary task runs in this process, where the summary of ``g`` raises.
    """
    real = column_tasks.summarize_column

    def broken(files: list[str], column: str) -> dict:
        if column == "g":
            raise ValueError("broken g")
        return real(files, column)

    monkeypatch.setattr(column_tasks, "summarize_column", broken)
    run = TaskBroker.run
    outs = iter(range(100))

    async def here(self: TaskBroker, task: Task, pool: str = "plot") -> TaskEnd:
        if not isinstance(task, SummaryTask):
            return await run(self, task, pool)
        tasks.append((pool, SummaryTask))
        out = tmp_path / "here" / str(next(outs))
        out.mkdir(parents=True)
        run_summary(task.parts, task.columns, out, lambda message: None)
        return TaskEnd(0, out, {"type": "done"})

    monkeypatch.setattr(TaskBroker, "run", here)
    with serve([path]) as client:
        found = _summaries(client, ["n", "g"])
        assert found["errors"] == {"g": {"status": 500, "detail": "ValueError: broken g"}}
        assert list(found["summaries"]) == ["n"]
        answer = client.get("/api/summary", params={"column": "g"})
        assert (answer.status_code, answer.json()) == (500, {"detail": "ValueError: broken g"})
    assert [t for t in tasks if t[1] is SummaryTask] == [("summary", SummaryTask)] * 2


def test_a_failed_task_fails_every_column_it_was_for(
    serve: Serve, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A summary task killed by a newer one fails each of its columns with 409, as `/api/summary` does; the next request summarizes them."""
    run = TaskBroker.run
    killed: list[Task] = []

    async def kill_once(self: TaskBroker, task: Task, pool: str = "plot") -> TaskEnd:
        if isinstance(task, SummaryTask) and not killed:
            killed.append(task)
            return TaskEnd(0, Path("none"), {"type": "cancelled"})
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", kill_once)
    with serve([path]) as client:
        found = _summaries(client, ["n", "g"])
        cancelled = {"status": 409, "detail": "cancelled"}
        assert found == {"summaries": {}, "errors": {"n": cancelled, "g": cancelled}}
        again = _summaries(client, ["n", "g"])
    assert list(again["summaries"]) == ["n", "g"]
    assert again["errors"] == {}
