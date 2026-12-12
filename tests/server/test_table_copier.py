"""Tests of the making of the table's copy in its own pool (`ddviz.server.tablecopier`), with a stand-in for the broker: which copy runs, and what stops it."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from ddviz.server.broker import Pool, TaskEnd
from ddviz.server.tablecopier import TableCopier
from ddviz.shared.tasks import SourceFiles, TableCopy, TableCopyTask

# The file a worker killed in the copy leaves, as the component names it.
UNFINISHED = "a.b.copy.0123456789abcdef.tmp"
TIMEOUT = 30


class Pools:
    """Stands in for the broker: a task runs until the test ends it or the pool's task is cancelled.

    Parameters
    ----------
    out : pathlib.Path
        The directory the tasks' ends name.
    """

    def __init__(self, out: Path) -> None:
        self.out = out
        # Each task run, with its pool, and what the copy's directory held
        # when it was handed to the pool.
        self.runs: list[tuple[TableCopyTask, Pool, list[str]]] = []
        self._ends: list[asyncio.Future] = []

    async def run(self, task: TableCopyTask, pool: Pool) -> TaskEnd:
        """Record the task and wait for its end."""
        self.runs.append((task, pool, sorted(p.name for p in Path(task.copy.dir).iterdir())))
        end = asyncio.get_running_loop().create_future()
        self._ends.append(end)
        return TaskEnd(len(self.runs), self.out, await end)

    async def cancel(self, pool: Pool) -> None:
        """End the running task as killed."""
        assert pool == "tablecopy"
        self.end({"type": "cancelled"})

    def end(self, message: dict) -> None:
        """End the running task with `message`, if one runs."""
        for end in self._ends:
            if not end.done():
                end.set_result(message)

    async def started(self, count: int) -> None:
        """Wait until `count` tasks were handed to the pool."""
        async with asyncio.timeout(TIMEOUT):
            while len(self.runs) < count:
                await asyncio.sleep(0.01)


def _copy(tmp_path: Path, name: str = "copy") -> TableCopy:
    """Return a copy made in a directory of its own under `tmp_path`, which holds the file a killed worker left."""
    directory = tmp_path / name
    directory.mkdir()
    (directory / UNFINISHED).write_bytes(b"part")
    return TableCopy(str(directory), SourceFiles(["data.parquet"], [3], "schema.parquet", {"x": "Int64"}, {}))


@pytest.fixture
def pools(tmp_path: Path) -> Pools:
    """Return the stand-in of the broker."""
    return Pools(tmp_path / "out")


def test_a_copy_is_made_once_in_its_pool_after_the_unfinished_file_goes(tmp_path: Path, pools: Pools) -> None:
    """Wanting a copy removes the file a killed worker left, then runs one task of the ``tablecopy`` pool; wanting it again, while it is made and once it is made, runs none."""
    copy = _copy(tmp_path)

    async def main() -> None:
        copier = TableCopier(pools)
        await copier.want(copy)
        await pools.started(1)
        await copier.want(copy)
        pools.end({"type": "done"})
        await copier.want(copy)
        await copier.close()

    asyncio.run(main())
    assert pools.runs == [(TableCopyTask(copy), "tablecopy", [])]


@pytest.mark.parametrize("end", ["done", "error"])
def test_a_copy_that_ended_is_not_made_again(tmp_path: Path, pools: Pools, end: str) -> None:
    """A copy made, or one that failed, is not made again by the next request of the same data."""
    copy = _copy(tmp_path)

    async def main() -> None:
        copier = TableCopier(pools)
        await copier.want(copy)
        await pools.started(1)
        pools.end({"type": end, "message": "failed"})
        await copier.want(copy)
        await copier.close()

    asyncio.run(main())
    assert len(pools.runs) == 1


def test_no_copy_stops_the_copy_being_made_and_removes_its_unfinished_file(tmp_path: Path, pools: Pools) -> None:
    """Wanting none (the limit lowered) kills the copy being made and removes the file it left; the copy made stays; wanting it again makes it."""
    copy = _copy(tmp_path)
    made = Path(copy.dir) / "a.b.copy.parquet"

    async def main() -> None:
        copier = TableCopier(pools)
        await copier.want(copy)
        await pools.started(1)
        (Path(copy.dir) / UNFINISHED).write_bytes(b"part")
        made.write_bytes(b"made")
        await copier.want(None)
        assert sorted(p.name for p in Path(copy.dir).iterdir()) == [made.name]
        await copier.want(copy)
        await pools.started(2)
        await copier.close()

    asyncio.run(main())
    assert [run[0] for run in pools.runs] == [TableCopyTask(copy), TableCopyTask(copy)]


def test_another_copy_stops_the_one_being_made(tmp_path: Path, pools: Pools) -> None:
    """Wanting the copy of other data kills the copy being made and removes its unfinished file before the other is made."""
    first, second = _copy(tmp_path, "first"), _copy(tmp_path, "second")

    async def main() -> None:
        copier = TableCopier(pools)
        await copier.want(first)
        await pools.started(1)
        (Path(first.dir) / UNFINISHED).write_bytes(b"part")
        await copier.want(second)
        await pools.started(2)
        assert list(Path(first.dir).iterdir()) == []
        await copier.close()

    asyncio.run(main())
    assert [(run[0], run[2]) for run in pools.runs] == [(TableCopyTask(first), []), (TableCopyTask(second), [])]


def test_closing_stops_waiting_for_the_copy(tmp_path: Path, pools: Pools) -> None:
    """Closed while the copy is made (the server stops), the copier waits no more for its end, and leaves its worker to the pools' close."""
    copy = _copy(tmp_path)

    async def main() -> None:
        copier = TableCopier(pools)
        await copier.want(copy)
        await pools.started(1)
        async with asyncio.timeout(TIMEOUT):
            await copier.close()

    asyncio.run(main())
    assert len(pools.runs) == 1
