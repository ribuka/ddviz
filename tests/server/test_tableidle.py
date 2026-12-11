"""Tests of when the table's resident worker stops (`ddviz.server.tableidle.TableIdle`), on a clock of the test's own."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from ddviz.server.tableidle import MINUTE, TableIdle


class _Clock:
    """Calls scheduled for later, run as the test moves the time on."""

    def __init__(self) -> None:
        self.now = 0.0
        self.calls: list[_Call] = []

    def schedule(self, delay: float, call: Callable[[], None]) -> _Call:
        scheduled = _Call(self.now + delay, call)
        self.calls.append(scheduled)
        return scheduled

    async def advance(self, seconds: float) -> None:
        """Move the time on, run the calls due, and let the stops they start end."""
        self.now += seconds
        for scheduled in [c for c in self.calls if c.at <= self.now and not c.cancelled]:
            self.calls.remove(scheduled)
            scheduled.call()
        for _ in range(3):
            await asyncio.sleep(0)


class _Call:
    """A call scheduled at `at`."""

    def __init__(self, at: float, call: Callable[[], None]) -> None:
        self.at = at
        self.call = call
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True


def _idle(minutes: list[int]) -> tuple[TableIdle, _Clock, list[str]]:
    """Return a `TableIdle` whose idle minutes are ``minutes[0]``, its clock, and the list its stops are noted in."""
    clock = _Clock()
    stops: list[str] = []

    async def stop() -> None:
        stops.append("stop")

    return TableIdle(stop, lambda: minutes[0], clock.schedule), clock, stops


def test_the_worker_stops_once_the_idle_minutes_pass_after_the_last_request() -> None:
    """With 5 minutes, the worker stops 5 minutes after the last request ended, not before; a request in between counts the minutes again."""

    async def main() -> None:
        idle, clock, stops = _idle([5])
        idle.begin()
        idle.end()
        await clock.advance(4 * MINUTE)
        idle.begin()
        idle.end()
        await clock.advance(4 * MINUTE)
        assert stops == []
        await clock.advance(1 * MINUTE)
        assert stops == ["stop"]

    asyncio.run(main())


def test_no_stop_runs_while_a_request_runs() -> None:
    """The minutes count from the end of the last request: a request that runs long keeps the worker."""

    async def main() -> None:
        idle, clock, stops = _idle([1])
        idle.begin()
        idle.begin()
        idle.end()
        await clock.advance(10 * MINUTE)
        assert stops == []
        idle.end()
        await clock.advance(1 * MINUTE)
        assert stops == ["stop"]

    asyncio.run(main())


def test_0_minutes_never_stops_the_worker_by_time() -> None:
    """With 0 minutes, no time without a request stops the worker; hiding the table does."""

    async def main() -> None:
        idle, clock, stops = _idle([0])
        idle.begin()
        idle.end()
        await clock.advance(24 * 60 * MINUTE)
        assert stops == []
        assert clock.calls == []
        await idle.hidden()
        assert stops == ["stop"]

    asyncio.run(main())


def test_the_minutes_in_effect_are_read_when_a_request_ends() -> None:
    """A change of the setting applies from the end of the next request."""

    async def main() -> None:
        minutes = [0]
        idle, clock, stops = _idle(minutes)
        idle.begin()
        idle.end()
        minutes[0] = 2
        idle.begin()
        idle.end()
        await clock.advance(2 * MINUTE)
        assert stops == ["stop"]

    asyncio.run(main())


def test_hiding_the_table_stops_the_worker_at_once_and_cancels_the_timer() -> None:
    """Hidden with no request running, the worker stops at once, and no stop by time follows."""

    async def main() -> None:
        idle, clock, stops = _idle([5])
        idle.begin()
        idle.end()
        await idle.hidden()
        assert stops == ["stop"]
        await clock.advance(10 * MINUTE)
        assert stops == ["stop"]

    asyncio.run(main())


def test_hiding_the_table_while_a_request_runs_stops_the_worker_once_it_ends() -> None:
    """Hidden while a request runs, the worker stops when the request ends, not in it."""

    async def main() -> None:
        idle, clock, stops = _idle([5])
        idle.begin()
        await idle.hidden()
        assert stops == []
        idle.end()
        await clock.advance(0)
        assert stops == ["stop"]
        await clock.advance(10 * MINUTE)
        assert stops == ["stop"]

    asyncio.run(main())


def test_a_request_after_the_hiding_keeps_the_worker() -> None:
    """A request that starts after the table was hidden, while an earlier one ran, keeps the worker: the table is shown again."""

    async def main() -> None:
        idle, clock, stops = _idle([5])
        idle.begin()
        await idle.hidden()
        idle.begin()
        idle.end()
        idle.end()
        await clock.advance(1 * MINUTE)
        assert stops == []
        await clock.advance(4 * MINUTE)
        assert stops == ["stop"]

    asyncio.run(main())
