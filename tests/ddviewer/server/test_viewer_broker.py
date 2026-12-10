"""Tests of the Viewer's broker of the table's tasks, with fake pools whose tasks the test ends."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path

from ddcommon.workers.runner import worker_command
from ddviewer.server.broker import WORKER_MODULE, TableBroker
from ddviewer.workers.worker import REUSE


class _FakePool:
    """A pool whose task runs until the test ends it, a newer task replaces it, or a cancel kills it."""

    def __init__(
        self,
        root: Path,
        on_event: Callable[[int, dict], None],
        job: object,
        log: object,
        command: list[str],
        *,
        reuse: bool,
    ) -> None:
        self.root = root
        self.command = command
        self.reuse = reuse
        self._on_event = on_event
        self._next = 0
        self.running: int | None = None
        self.cancels = 0

    def submit(self, task: dict) -> int:
        if self.running is not None:
            self._on_event(self.running, {"type": "cancelled"})
        self._next += 1
        self.running = self._next
        return self._next

    def end(self, message: dict) -> None:
        """End the running task with its last message."""
        task_id, self.running = self.running, None
        self._on_event(task_id, message)

    def cancel(self) -> None:
        self.cancels += 1
        if self.running is not None:
            self.end({"type": "cancelled"})

    def close(self) -> None:
        pass


def _started(tmp_path: Path) -> tuple[TableBroker, dict[str, _FakePool]]:
    """Return a broker started on fake pools, and the pools by name."""
    pools: dict[str, _FakePool] = {}

    def make(root: Path, *rest: object, reuse: bool) -> _FakePool:
        pools[root.name] = _FakePool(root, *rest, reuse=reuse)
        return pools[root.name]

    broker = TableBroker(tmp_path)
    broker.start(None, None, make)
    return broker, pools


async def _until(condition: Callable[[], bool]) -> None:
    """Wait until `condition` holds, letting the loop run."""
    while not condition():
        await asyncio.sleep(0)


def test_the_pools_are_the_table_the_stats_and_the_transform_with_the_viewer_s_children(tmp_path: Path) -> None:
    """Three pools, whose children run the Viewer's entry point; the table's child is reused, told so by its argument."""

    async def main() -> dict[str, _FakePool]:
        return _started(tmp_path)[1]

    pools = asyncio.run(main())
    assert sorted(pools) == ["stats", "table", "transform"]
    assert (pools["table"].reuse, pools["table"].command) == (True, [*worker_command(WORKER_MODULE), REUSE])
    for name in ("stats", "transform"):
        assert (pools[name].reuse, pools[name].command) == (False, worker_command(WORKER_MODULE))


def test_a_task_s_end_reaches_its_request(tmp_path: Path) -> None:
    """The ``done`` message with the answer is what `run` returns."""

    async def main() -> dict:
        broker, pools = _started(tmp_path)
        run = asyncio.create_task(broker.run("table", {"op": "info"}, None))
        await _until(lambda: pools["table"].running is not None)
        pools["table"].end({"type": "done", "answer": {"response": 1}})
        return await run

    assert asyncio.run(main()) == {"type": "done", "answer": {"response": 1}}


def test_a_cancel_kills_the_running_task_of_its_seq_only(tmp_path: Path) -> None:
    """Cancelling the read's ``seq`` ends the read as cancelled; the summary running beside it goes on."""

    async def main() -> tuple[dict, bool, dict, int]:
        broker, pools = _started(tmp_path)
        read = asyncio.create_task(broker.run("table", {"op": "read"}, 5))
        stats = asyncio.create_task(broker.run("stats", {"op": "stats"}, 6))
        await _until(lambda: pools["table"].running is not None and pools["stats"].running is not None)
        cancelled = await broker.cancel(5)
        read_end = await read
        pools["stats"].end({"type": "done", "answer": {}})
        return read_end, cancelled, await stats, pools["stats"].cancels

    read_end, cancelled, stats_end, stats_cancels = asyncio.run(main())
    assert read_end == {"type": "cancelled"}
    assert cancelled is True
    assert stats_end["type"] == "done"
    assert stats_cancels == 0


def test_a_cancel_of_a_seq_not_running_does_nothing(tmp_path: Path) -> None:
    """A ``seq`` that ended, or that never ran, kills nothing: the newer read goes on."""

    async def main() -> tuple[bool, bool, dict, int]:
        broker, pools = _started(tmp_path)
        first = asyncio.create_task(broker.run("table", {"op": "read"}, 1))
        await _until(lambda: pools["table"].running is not None)
        pools["table"].end({"type": "done", "answer": {}})
        await first
        second = asyncio.create_task(broker.run("table", {"op": "read"}, 2))
        await _until(lambda: pools["table"].running is not None)
        ended = await broker.cancel(1)
        never = await broker.cancel(3)
        pools["table"].end({"type": "done", "answer": {}})
        return ended, never, await second, pools["table"].cancels

    ended, never, second_end, cancels = asyncio.run(main())
    assert (ended, never) == (False, False)
    assert second_end["type"] == "done"
    assert cancels == 0


def test_a_newer_read_ends_the_older_as_cancelled(tmp_path: Path) -> None:
    """The pool kills the older read; a cancel of its ``seq`` then kills nothing."""

    async def main() -> tuple[dict, bool]:
        broker, pools = _started(tmp_path)
        older = asyncio.create_task(broker.run("table", {"op": "read"}, 1))
        await _until(lambda: pools["table"].running == 1)
        newer = asyncio.create_task(broker.run("table", {"op": "read"}, 2))
        older_end = await older
        cancelled = await broker.cancel(1)
        pools["table"].end({"type": "done", "answer": {}})
        await newer
        return older_end, cancelled

    assert asyncio.run(main()) == ({"type": "cancelled"}, False)


def test_a_cancel_of_a_pool_kills_its_task_only(tmp_path: Path) -> None:
    """The transform's task ends as cancelled, whatever its ``seq``; the read beside it goes on."""

    async def main() -> tuple[dict, dict, int]:
        broker, pools = _started(tmp_path)
        made = asyncio.create_task(broker.run("transform", {"op": "expression-write"}, None))
        read = asyncio.create_task(broker.run("table", {"op": "read"}, 1))
        await _until(lambda: pools["transform"].running is not None and pools["table"].running is not None)
        await broker.cancel_pool("transform")
        pools["table"].end({"type": "done", "answer": {}})
        return await made, await read, pools["table"].cancels

    made_end, read_end, table_cancels = asyncio.run(main())
    assert made_end == {"type": "cancelled"}
    assert read_end["type"] == "done"
    assert table_cancels == 0


def test_a_cancel_of_a_pool_that_runs_nothing_does_nothing(tmp_path: Path) -> None:
    """A pool whose task ended is not told to cancel."""

    async def main() -> int:
        broker, pools = _started(tmp_path)
        made = asyncio.create_task(broker.run("transform", {"op": "expression-check"}, None))
        await _until(lambda: pools["transform"].running is not None)
        pools["transform"].end({"type": "done", "answer": {"response": {}}})
        await made
        await broker.cancel_pool("transform")
        return pools["transform"].cancels

    assert asyncio.run(main()) == 0
