"""Tests of the task broker with fake pools that end their tasks at once."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from ddviz.server.admission import Admission, refusal_message
from ddviz.server.broker import STANDBYS, WORKER_MODULE, TaskBroker
from ddviz.server.idletimer import MINUTE
from ddviz.server.settings import ServerSettings
from ddviz.shared.tasks import SchemaTask
from ddviz.workers.runner import worker_command
from tests.server.conftest import Clock

TASK = SchemaTask(["data.parquet"])


class _FakeStandbys:
    """Standbys that start no worker: they count their sleeps and tell whether they were closed."""

    def __init__(self, job: object, log: object, command: list[str], count: int) -> None:
        self.command = command
        self.count = count
        self.slept = 0
        self.closed = False

    def sleep(self) -> None:
        self.slept += 1

    def close(self) -> None:
        self.closed = True


class _FakePool:
    """A pool that ends each task from another thread, before or after `submit` returns.

    Each task ends as the next of `script` says (its last message, and
    whether it ends before `submit` returns), or done afterwards.
    """

    def __init__(
        self,
        root: Path,
        on_event: Callable[[int, dict], None],
        standbys: _FakeStandbys,
        *,
        reuse: bool = False,
    ) -> None:
        self.root = root
        self.on_event = on_event
        self.standbys = standbys
        self.reuse = reuse
        self.next_id = 0
        self.cancelled = 0
        self.released = 0
        self.closed = False
        self.script: list[tuple[dict, bool]] = []
        self.submitted: list[dict] = []
        #: Seconds before a task that does not end early ends.
        self.delay = 0.05

    def submit(self, task: dict) -> int:
        self.submitted.append(task)
        self.next_id += 1
        task_id = self.next_id
        end, early = self.script.pop(0) if self.script else ({"type": "done"}, False)
        messages = [{"type": "progress", "stage": "x"}, end]
        if early:
            for m in messages:
                self.on_event(task_id, m)
        else:
            threading.Timer(
                self.delay, lambda: [self.on_event(task_id, m) for m in messages]
            ).start()
        return task_id

    def cancel(self) -> None:
        self.cancelled += 1

    def release(self) -> None:
        self.released += 1

    def close(self) -> None:
        self.closed = True


def _started(
    tmp_path: Path, admission: Admission | None = None, clock: Clock | None = None
) -> tuple[TaskBroker, dict[str, _FakePool]]:
    """Return a broker started on fake pools (letting heavy tasks in with `admission`), and the pools by name.

    With `clock`, the standbys stop after 5 minutes without a task on that
    clock; without it, never.
    """
    pools: dict[str, _FakePool] = {}

    def make(root: Path, on_event: Callable, standbys: _FakeStandbys, *, reuse: bool = False) -> _FakePool:
        pools[root.name] = _FakePool(root, on_event, standbys, reuse=reuse)
        return pools[root.name]

    broker = TaskBroker(tmp_path)
    broker.start(
        None,
        None,
        make,
        _FakeStandbys,
        admission,
        idle_minutes=lambda: 0 if clock is None else 5,
        schedule=None if clock is None else clock.schedule,
    )
    return broker, pools


def test_only_the_table_reads_pool_reuses_its_worker(tmp_path: Path) -> None:
    """The ``tableread`` pool reuses its worker; every other pool hands each task to a new worker."""

    async def main() -> None:
        broker, pools = _started(tmp_path)
        try:
            assert {name for name, pool in pools.items() if pool.reuse} == {"tableread"}
        finally:
            broker.close()

    asyncio.run(main())


def test_every_pool_shares_one_set_of_standbys(tmp_path: Path) -> None:
    """All seven pools take their workers from the same standbys: `STANDBYS` (4) of the app's worker, started without arguments of their own."""

    async def main() -> None:
        broker, pools = _started(tmp_path)
        try:
            assert len(pools) == 7
            (standbys,) = {id(pool.standbys): pool.standbys for pool in pools.values()}.values()
            assert standbys.count == STANDBYS == 4
            assert standbys.command == worker_command(WORKER_MODULE)
        finally:
            broker.close()
        assert standbys.closed

    asyncio.run(main())


def test_release_stops_the_kept_worker_of_its_pool_only(tmp_path: Path) -> None:
    """``release`` asks the pool named to stop the worker it keeps, and no other pool."""

    async def main() -> None:
        broker, pools = _started(tmp_path)
        try:
            await broker.release("tableread")
            assert {name: pool.released for name, pool in pools.items() if pool.released} == {"tableread": 1}
        finally:
            broker.close()

    asyncio.run(main())


def test_run_waits_for_the_end(tmp_path: Path) -> None:
    """A task's end reaches its request, whether it comes before or after the wait."""

    async def main() -> None:
        broker, pools = _started(tmp_path)
        pools["tasks"].script = [({"type": "done"}, False), ({"type": "done"}, True)]
        pools["table"].script = [({"type": "error", "message": "boom"}, False)]
        late = await broker.run(TASK)
        early = await broker.run(TASK)
        failed = await broker.run(TASK, "table")
        assert pools["tasks"].submitted[0] == {
            "kind": "schema",
            "paths": ["data.parquet"],
        }
        assert (late.task_id, late.type) == (1, "done")
        assert late.out == tmp_path / "tasks" / "1"
        assert (early.task_id, early.type) == (2, "done")
        assert (failed.type, failed.error) == ("error", "boom")
        assert failed.out == tmp_path / "table" / "1"
        await broker.cancel("summary")
        assert pools["summary"].cancelled == 1
        broker.close()
        assert all(p.closed for p in pools.values())

    asyncio.run(main())


def test_listeners_get_the_plot_pool_messages(tmp_path: Path) -> None:
    """Progress listeners get every message of the plot pool and none of the others."""

    async def main() -> None:
        broker, _ = _started(tmp_path)
        queue = broker.listen()
        await broker.run(TASK, "table")
        await broker.run(TASK)
        got = [queue.get_nowait() for _ in range(queue.qsize())]
        assert got == [
            {"task": 1, "type": "progress", "stage": "x"},
            {"task": 1, "type": "done"},
        ]
        broker.unlisten(queue)
        await broker.run(TASK)
        assert queue.empty()

    asyncio.run(main())


def test_listeners_get_the_progress_of_an_export(tmp_path: Path) -> None:
    """A message of another pool that carries ``export`` (the plot's data written) reaches the listeners."""

    async def main() -> None:
        broker, pools = _started(tmp_path)
        queue = broker.listen()
        progress = {"type": "progress", "stage": "export", "export": "t", "done": 1}
        pools["table"].on_event(7, progress)
        while queue.empty():
            await asyncio.sleep(0.01)
        assert queue.get_nowait() == {"task": 7, **progress}
        broker.unlisten(queue)

    asyncio.run(main())


def test_events_after_the_loop_closed_are_dropped(tmp_path: Path) -> None:
    """A worker killed at shutdown reports into a closed loop without raising."""

    async def main() -> Callable[[int, dict], None]:
        _, pools = _started(tmp_path)
        return pools["tasks"].on_event

    on_event = asyncio.run(main())
    on_event(1, {"type": "error", "message": "worker exited with code 1"})


# One second of waiting, in the tests.
TICK = 0.01


class _FakeSlots:
    """A machine-wide slot that is free while `free` is set; a process's tasks share it."""

    def __init__(self) -> None:
        self.free = threading.Event()
        self.free.set()
        self.held = 0
        self.closed = False

    def acquire(self, cancelled: threading.Event) -> bool:
        if self.held:
            self.held += 1
            return True
        while not self.free.wait(0.005):
            if cancelled.is_set():
                return False
        self.held = 1
        return True

    def release(self) -> None:
        self.held -= 1

    def close(self) -> None:
        self.closed = True


@dataclass(frozen=True)
class _ExportTask:
    """A task that writes the plot's data, as the broker sees it: it carries ``export``."""

    KIND: ClassVar[str] = "plot_data"
    export: str


def _admitted(
    tmp_path: Path, free: list[float], clock: Clock | None = None, **server: object
) -> tuple[TaskBroker, dict[str, _FakePool], _FakeSlots]:
    """Return a broker whose heavy tasks wait for a fake slot and for `free[0]` of the memory (and whose standbys stop on `clock`, as `_started`)."""
    slots = _FakeSlots()
    admission = Admission(slots, ServerSettings(**server), lambda: free[0], tick=TICK)
    broker, pools = _started(tmp_path, admission, clock)
    return broker, pools, slots


def _messages(queue: asyncio.Queue) -> list[dict]:
    """Return the messages in `queue` so far."""
    return [queue.get_nowait() for _ in range(queue.qsize())]


async def _messages_until_waited(queue: asyncio.Queue, seconds: int) -> list[dict]:
    """Return the messages in `queue` up to the first that says it has waited `seconds`.

    Waits for the count itself, not for a fixed time: how many ticks fit in
    a sleep depends on the machine's timer and load.
    """
    messages: list[dict] = []
    while not messages or messages[-1].get("seconds", 0) < seconds:
        messages.append(await queue.get())
    return messages


def test_a_heavy_task_waits_for_the_slot_and_says_so(tmp_path: Path) -> None:
    """While the slot is taken a plot task is not submitted and says each second how long it has waited; once free, it runs and gives the slot back."""

    async def main() -> None:
        broker, pools, slots = _admitted(tmp_path, [1.0])
        queue = broker.listen()
        slots.free.clear()
        running = asyncio.ensure_future(broker.run(TASK))
        await asyncio.sleep(TICK * 10)
        assert pools["tasks"].submitted == []
        waiting = _messages(queue)
        assert len(waiting) >= 3
        assert waiting[:3] == [
            {"task": 0, "type": "progress", "stage": "waiting_slot", "seconds": n}
            for n in (1, 2, 3)
        ]
        slots.free.set()
        end = await running
        assert (end.task_id, end.type) == (1, "done")
        assert len(pools["tasks"].submitted) == 1
        assert slots.held == 0
        broker.close()
        assert slots.closed

    asyncio.run(main())


def test_a_newer_task_or_a_cancel_ends_a_waiting_task(tmp_path: Path) -> None:
    """A task still waiting ends as cancelled, with id 0, when a newer task of its pool comes or the pool is cancelled."""

    async def main() -> None:
        broker, pools, slots = _admitted(tmp_path, [1.0])
        slots.free.clear()
        older = asyncio.ensure_future(broker.run(TASK))
        await asyncio.sleep(TICK * 3)
        newer = asyncio.ensure_future(broker.run(TASK))
        end = await asyncio.wait_for(older, 5)
        assert (end.task_id, end.type) == (0, "cancelled")
        assert end.out == tmp_path / "tasks" / "0"
        await asyncio.sleep(TICK * 3)
        await broker.cancel("plot")
        end = await asyncio.wait_for(newer, 5)
        assert (end.task_id, end.type) == (0, "cancelled")
        assert pools["tasks"].submitted == []
        assert slots.held == 0

    asyncio.run(main())


def test_only_the_plot_and_table_pools_wait(tmp_path: Path) -> None:
    """With the slot taken, the summary, levels and check pools still run at once; the table's summaries wait like its reads."""

    async def main() -> None:
        broker, pools, slots = _admitted(tmp_path, [1.0])
        slots.free.clear()
        for pool in ("summary", "levels", "check"):
            end = await asyncio.wait_for(broker.run(TASK, pool), 5)
            assert end.type == "done"
            assert len(pools[pool].submitted) == 1
        stats = asyncio.ensure_future(broker.run(TASK, "tablestats"))
        await asyncio.sleep(TICK * 3)
        assert pools["tablestats"].submitted == []
        slots.free.set()
        end = await asyncio.wait_for(stats, 5)
        assert end.type == "done"
        assert len(pools["tablestats"].submitted) == 1

    asyncio.run(main())


def test_the_tasks_of_this_process_share_its_slot(tmp_path: Path) -> None:
    """A table task while this process's plot task runs takes no other slot and does not wait."""

    async def main() -> None:
        broker, pools, slots = _admitted(tmp_path, [1.0])
        pools["tasks"].delay = 1.0
        plot = asyncio.ensure_future(broker.run(TASK))
        while not pools["tasks"].submitted:
            await asyncio.sleep(0.005)
        slots.free.clear()
        table = await asyncio.wait_for(broker.run(TASK, "table"), 0.8)
        assert table.type == "done"
        assert not plot.done()
        await plot
        assert slots.held == 0

    asyncio.run(main())


def test_too_little_free_memory_refuses_by_default(tmp_path: Path) -> None:
    """With 3% free and 5% asked, a heavy task ends with the English error without running, and gives the slot back."""

    async def main() -> None:
        broker, pools, slots = _admitted(tmp_path, [0.03])
        end = await broker.run(TASK)
        assert (end.task_id, end.type) == (0, "error")
        assert end.error == refusal_message(0.03, 0.05)
        assert end.error == (
            "Not enough free memory to start: 3% of physical memory is free, and "
            "server.min_free_ratio is 5%. Close other applications, or try again later."
        )
        assert pools["tasks"].submitted == []
        assert slots.held == 0

    asyncio.run(main())


def test_wait_waits_until_enough_memory_is_free(tmp_path: Path) -> None:
    """``"wait"`` keeps waiting, saying so, past any time; once enough is free, the task runs."""

    async def main() -> None:
        free = [0.03]
        broker, pools, _ = _admitted(tmp_path, free, low_memory_action="wait")
        queue = broker.listen()
        running = asyncio.ensure_future(broker.run(TASK))
        waiting = await asyncio.wait_for(_messages_until_waited(queue, 31), 5)
        assert pools["tasks"].submitted == []
        assert waiting[0] == {
            "task": 0, "type": "progress", "stage": "waiting_memory", "seconds": 1
        }
        assert waiting[-1]["seconds"] > 30
        free[0] = 0.10
        end = await asyncio.wait_for(running, 5)
        assert end.type == "done"

    asyncio.run(main())


def test_wait_then_run_runs_after_its_seconds(tmp_path: Path) -> None:
    """``"wait_then_run"`` runs the task once it has waited ``low_memory_wait_seconds``, though memory is still short."""

    async def main() -> None:
        broker, _, _ = _admitted(
            tmp_path,
            [0.03],
            low_memory_action="wait_then_run",
            low_memory_wait_seconds=30,
        )
        queue = broker.listen()
        end = await asyncio.wait_for(broker.run(TASK), 5)
        assert end.type == "done"
        waiting = [m for m in _messages(queue) if m.get("stage") == "waiting_memory"]
        assert [m["seconds"] for m in waiting] == list(range(1, 31))

    asyncio.run(main())


def _entering(
    slots: _FakeSlots,
    free: list[float],
    notify: Callable[[threading.Event, str, int], None] = lambda *_: None,
    **server: object,
) -> tuple[asyncio.Future, threading.Event]:
    """Start letting a task in through an `Admission`; return the wait and its cancel, which `notify` also gets."""
    admission = Admission(slots, ServerSettings(**server), lambda: free[0], tick=TICK)
    cancelled = threading.Event()
    entering = admission.enter(cancelled, lambda stage, n: notify(cancelled, stage, n))
    return asyncio.ensure_future(entering), cancelled


def test_a_cancel_wins_over_memory_freed_meanwhile(tmp_path: Path) -> None:
    """A wait cancelled while memory frees is cancelled, not let in, and holds no slot."""

    async def main() -> None:
        slots, free = _FakeSlots(), [0.03]
        entering, cancelled = _entering(slots, free, low_memory_action="wait")
        await asyncio.sleep(TICK * 3)
        cancelled.set()
        free[0] = 0.10
        assert await asyncio.wait_for(entering, 5) == {"type": "cancelled"}
        assert slots.held == 0

    asyncio.run(main())


def test_a_cancel_wins_over_the_end_of_wait_then_run(tmp_path: Path) -> None:
    """A wait cancelled as its seconds run out (at the third second of three) is cancelled, not let in, and gives the slot back."""

    def cancel_at_the_end(cancelled: threading.Event, stage: str, seconds: int) -> None:
        if stage == "waiting_memory" and seconds == 3:
            cancelled.set()

    async def main() -> None:
        slots = _FakeSlots()
        entering, _ = _entering(
            slots,
            [0.03],
            cancel_at_the_end,
            low_memory_action="wait_then_run",
            low_memory_wait_seconds=3,
        )
        assert await asyncio.wait_for(entering, 5) == {"type": "cancelled"}
        assert slots.held == 0

    asyncio.run(main())


def test_a_cancel_wins_over_a_slot_taken_meanwhile(tmp_path: Path) -> None:
    """A slot taken as the wait is cancelled is given back, and the task is not let in."""

    async def main() -> None:
        # The fake slot is free, so it is taken although the wait is already
        # cancelled, as a slot freed at the same moment would be.
        slots = _FakeSlots()
        entering, cancelled = _entering(slots, [1.0])
        cancelled.set()
        assert await asyncio.wait_for(entering, 5) == {"type": "cancelled"}
        assert slots.held == 0

    asyncio.run(main())


def test_no_minimum_does_not_check_the_memory(tmp_path: Path) -> None:
    """``min_free_ratio`` 0 lets the task in whatever is free."""

    async def main() -> None:
        broker, _, _ = _admitted(tmp_path, [0.0], min_free_ratio=0)
        assert (await broker.run(TASK)).type == "done"

    asyncio.run(main())


def test_the_wait_of_an_export_carries_its_export(tmp_path: Path) -> None:
    """The waiting messages of a task that writes the plot's data carry its ``export``, so the save's toast hears them."""

    async def main() -> None:
        broker, _, slots = _admitted(tmp_path, [1.0])
        queue = broker.listen()
        slots.free.clear()
        running = asyncio.ensure_future(broker.run(_ExportTask("e1"), "table"))
        while queue.empty():
            await asyncio.sleep(TICK)
        assert queue.get_nowait() == {
            "task": 0,
            "type": "progress",
            "stage": "waiting_slot",
            "seconds": 1,
            "export": "e1",
        }
        slots.free.set()
        assert (await running).type == "done"

    asyncio.run(main())


async def _until_slept(pools: dict[str, _FakePool]) -> None:
    """Wait until the standbys the pools share slept, failing after 5 seconds."""
    async with asyncio.timeout(5):
        while not pools["tasks"].standbys.slept:
            await asyncio.sleep(TICK)


def test_the_shared_standbys_stop_after_the_idle_minutes(tmp_path: Path, clock: Clock) -> None:
    """5 minutes after the last task ended, and not before, the broker puts the standbys the pools share to sleep, once."""

    async def main() -> None:
        broker, pools = _started(tmp_path, clock=clock)
        try:
            await broker.run(TASK)
            await broker.run(TASK, "summary")
            await clock.advance(5 * MINUTE - 1)
            assert pools["tasks"].standbys.slept == 0
            await clock.advance(1)
            await _until_slept(pools)
            assert pools["tasks"].standbys.slept == 1
        finally:
            broker.close()

    asyncio.run(main())


def test_the_standbys_do_not_sleep_while_a_heavy_task_waits_to_be_let_in(tmp_path: Path, clock: Clock) -> None:
    """A task waiting for the slot counts as running: the standbys do not sleep however long it waits, and the minutes count from its end."""

    async def main() -> None:
        broker, pools, slots = _admitted(tmp_path, [1.0], clock=clock)
        try:
            await broker.run(TASK, "summary")
            slots.free.clear()
            waiting = asyncio.ensure_future(broker.run(TASK))
            await asyncio.sleep(TICK * 3)
            await clock.advance(60 * MINUTE)
            assert pools["tasks"].submitted == []
            assert [c for c in clock.calls if not c.cancelled] == []
            assert pools["tasks"].standbys.slept == 0
            slots.free.set()
            assert (await waiting).type == "done"
            await clock.advance(5 * MINUTE)
            await _until_slept(pools)
        finally:
            broker.close()

    asyncio.run(main())

