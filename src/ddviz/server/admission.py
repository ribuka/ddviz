"""Lets the heavy tasks in: a machine-wide slot, then enough free memory (`docs/spec/architecture.md`, "重い処理の枠と空きメモリの確認").

A heavy task (the plot, table, tableread and tablestats pools) first takes this process's share of
a slot (`ddviz.workers.slots.HeavySlots`), then checks the free physical
memory against ``server.min_free_ratio``; when less is free it refuses,
waits, or waits and then runs, as ``server.low_memory_action`` says. While
it waits, it says so once a second, and it can be cancelled.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from typing import Protocol

from ddviz.server.settings import ServerSettings
from ddviz.workers.system_memory import free_memory_ratio

# The pools whose tasks are heavy.
HEAVY_POOLS = frozenset({"plot", "table", "tableread", "tablestats"})
# Says what the task waits for (``"waiting_slot"`` or ``"waiting_memory"``)
# and for how many seconds it has waited.
Notify = Callable[[str, int], None]


class Slots(Protocol):
    """The machine-wide slot (`ddviz.workers.slots.HeavySlots`); tests give their own."""

    def acquire(self, cancelled: threading.Event) -> bool:
        """Take this process's share of a slot; False when cancelled first."""

    def release(self) -> None:
        """Give back one share."""

    def close(self) -> None:
        """Give back the slot and stop."""


def refusal_message(free: float, minimum: float) -> str:
    """Return the error of a heavy task refused for too little free memory.

    Parameters
    ----------
    free : float
        Share of the physical memory that is free.
    minimum : float
        ``server.min_free_ratio``.

    Returns
    -------
    str
        The message, in English.
    """
    return (
        f"Not enough free memory to start: {free * 100:.3g}% of physical memory "
        f"is free, and server.min_free_ratio is {minimum * 100:.3g}%. "
        "Close other applications, or try again later."
    )


class Admission:
    """Lets the heavy tasks of this UI server in.

    Parameters
    ----------
    slots : Slots
        The machine-wide slot.
    server : ServerSettings
        ``min_free_ratio``, ``low_memory_action`` and
        ``low_memory_wait_seconds``, as the server read them when it started.
    free_ratio : callable, optional
        Returns the share of the physical memory that is free, or None when
        unknown; `free_memory_ratio` by default.
    tick : float, optional
        Length of one second of waiting; tests shorten it.
    """

    def __init__(
        self,
        slots: Slots,
        server: ServerSettings,
        free_ratio: Callable[[], float | None] = free_memory_ratio,
        tick: float = 1.0,
    ) -> None:
        self._slots = slots
        self._server = server
        self._free_ratio = free_ratio
        self._tick = tick

    async def enter(self, cancelled: threading.Event, notify: Notify) -> dict | None:
        """Wait for the slot and then for the memory.

        Parameters
        ----------
        cancelled : threading.Event
            Set to give up waiting.
        notify : callable
            Told once a second what the task waits for and for how long.

        Returns
        -------
        dict or None
            None when the task may start: pair it with `leave`. Otherwise the
            end to give the task (``{"type": "cancelled"}`` or an error),
            with nothing held.
        """
        if not await self._take_slot(cancelled, notify):
            return {"type": "cancelled"}
        refusal = await self._wait_for_memory(cancelled, notify)
        if refusal is not None:
            self._slots.release()
        return refusal

    def leave(self) -> None:
        """Give back the share of the slot of a task that ended."""
        self._slots.release()

    def close(self) -> None:
        """Give back the slot and stop; cancel every wait first."""
        self._slots.close()

    async def _take_slot(self, cancelled: threading.Event, notify: Notify) -> bool:
        """Take a share of the slot, saying once a second how long it has waited."""
        taking = asyncio.ensure_future(asyncio.to_thread(self._slots.acquire, cancelled))
        seconds = 0
        while True:
            done, _ = await asyncio.wait({taking}, timeout=self._tick)
            if done:
                return taking.result()
            seconds += 1
            notify("waiting_slot", seconds)

    async def _wait_for_memory(
        self, cancelled: threading.Event, notify: Notify
    ) -> dict | None:
        """Return None once enough memory is free (or ``"wait_then_run"`` waited long enough); else the end of the task.

        A cancel wins over letting the task in: it is checked first, also
        just after the slot was taken.
        """
        server = self._server
        seconds = 0
        while True:
            if cancelled.is_set():
                return {"type": "cancelled"}
            free = self._free_ratio() if server.min_free_ratio > 0 else None
            if free is None or free >= server.min_free_ratio:
                return None
            if server.low_memory_action == "refuse":
                return {
                    "type": "error",
                    "message": refusal_message(free, server.min_free_ratio),
                }
            if (
                server.low_memory_action == "wait_then_run"
                and seconds >= server.low_memory_wait_seconds
            ):
                return None
            await asyncio.sleep(self._tick)
            seconds += 1
            notify("waiting_memory", seconds)
