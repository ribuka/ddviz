"""Tests of when the standby workers stop (`ddviz.server.workeridle.WorkerIdle`), on a clock of the test's own."""

from __future__ import annotations

import asyncio

from ddviz.server.tableidle import MINUTE
from ddviz.server.workeridle import WorkerIdle
from tests.server.conftest import Clock


def _idle(clock: Clock, minutes: list[int]) -> tuple[WorkerIdle, list[str]]:
    """Return a `WorkerIdle` on `clock` whose idle minutes are ``minutes[0]``, and the list its stops are noted in."""
    stops: list[str] = []

    async def stop() -> None:
        stops.append("stop")

    return WorkerIdle(stop, lambda: minutes[0], clock.schedule), stops


def test_the_standbys_stop_once_the_idle_minutes_pass_after_the_last_task(clock: Clock) -> None:
    """With 5 minutes, the standbys stop 5 minutes after the last task ended, not before; a task in between counts the minutes again."""

    async def main() -> None:
        idle, stops = _idle(clock, [5])
        idle.begin()
        idle.end()
        await clock.advance(4 * MINUTE)
        idle.begin()
        idle.end()
        await clock.advance(5 * MINUTE - 1)
        assert stops == []
        await clock.advance(1)
        assert stops == ["stop"]

    asyncio.run(main())


def test_no_stop_runs_while_a_task_runs(clock: Clock) -> None:
    """The minutes count from the end of the last task running: a task that runs long, as one waiting to be let in, keeps the standbys."""

    async def main() -> None:
        idle, stops = _idle(clock, [1])
        idle.begin()
        idle.begin()
        idle.end()
        await clock.advance(10 * MINUTE)
        assert stops == []
        idle.end()
        await clock.advance(1 * MINUTE)
        assert stops == ["stop"]

    asyncio.run(main())


def test_0_minutes_never_stops_the_standbys(clock: Clock) -> None:
    """With 0 minutes, no time without a task stops the standbys, and nothing is scheduled."""

    async def main() -> None:
        idle, stops = _idle(clock, [0])
        idle.begin()
        idle.end()
        await clock.advance(24 * 60 * MINUTE)
        assert stops == []
        assert clock.calls == []

    asyncio.run(main())


def test_the_minutes_in_effect_are_read_when_the_last_task_ends(clock: Clock) -> None:
    """A change of the setting applies from the end of the next task."""

    async def main() -> None:
        minutes = [0]
        idle, stops = _idle(clock, minutes)
        idle.begin()
        idle.end()
        minutes[0] = 2
        await clock.advance(10 * MINUTE)
        assert stops == []
        idle.begin()
        idle.end()
        await clock.advance(2 * MINUTE)
        assert stops == ["stop"]

    asyncio.run(main())


def test_the_standbys_stop_once_per_idle_time(clock: Clock) -> None:
    """After a stop, no other follows until a task ran and the minutes passed again."""

    async def main() -> None:
        idle, stops = _idle(clock, [5])
        with idle.using():
            pass
        await clock.advance(5 * MINUTE)
        await clock.advance(60 * MINUTE)
        assert stops == ["stop"]
        with idle.using():
            pass
        await clock.advance(5 * MINUTE)
        assert stops == ["stop", "stop"]

    asyncio.run(main())


def test_a_task_that_fails_still_ends(clock: Clock) -> None:
    """A task that raises counts as ended: the standbys stop after the minutes."""

    async def main() -> None:
        idle, stops = _idle(clock, [5])
        try:
            with idle.using():
                raise RuntimeError("boom")
        except RuntimeError:
            pass
        await clock.advance(5 * MINUTE)
        assert stops == ["stop"]

    asyncio.run(main())
