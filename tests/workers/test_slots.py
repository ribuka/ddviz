"""Tests of the machine-wide slots of the heavy tasks: real mutexes shared with another process."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterator

import pytest

from ddviz.workers.slots import HeavySlots

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")

TIMEOUT = 30

# A process that takes the slot, says so, then gives it back ("release") or
# ends without giving it back ("exit") when told.
_HOLDER = """
import os, sys, threading
from ddviz.workers.slots import HeavySlots
slots = HeavySlots(1, sys.argv[1])
assert slots.acquire(threading.Event())
print("held", flush=True)
command = sys.stdin.readline().strip()
if command == "exit":
    os._exit(0)
slots.release()
slots.close()
print("released", flush=True)
"""


@pytest.fixture
def prefix() -> str:
    """Return slot names of this test alone."""
    return f"Local\\ddviz-test-heavy-{uuid.uuid4().hex}-"


@pytest.fixture
def holder(prefix: str) -> Iterator[subprocess.Popen]:
    """Start another process that holds the only slot."""
    process = subprocess.Popen(
        [sys.executable, "-c", _HOLDER, prefix],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert process.stdout.readline().strip() == "held"
    yield process
    process.kill()
    process.wait()


def _acquire_in_thread(slots: HeavySlots, cancelled: threading.Event) -> list[bool]:
    """Start taking a slot in a thread; the list gets the result."""
    result: list[bool] = []
    threading.Thread(target=lambda: result.append(slots.acquire(cancelled)), daemon=True).start()
    return result


def _wait_for(result: list[bool]) -> bool:
    """Return the result once it is there."""
    deadline = time.monotonic() + TIMEOUT
    while not result:
        assert time.monotonic() < deadline
        time.sleep(0.02)
    return result[0]


@windows
def test_a_slot_held_by_another_process_waits_until_given_back(
    prefix: str, holder: subprocess.Popen
) -> None:
    """With the only slot held elsewhere, taking it waits; once given back, it is taken."""
    slots = HeavySlots(1, prefix)
    try:
        result = _acquire_in_thread(slots, threading.Event())
        time.sleep(0.5)
        assert result == []
        holder.stdin.write("release\n")
        holder.stdin.flush()
        assert holder.stdout.readline().strip() == "released"
        assert _wait_for(result) is True
        slots.release()
    finally:
        slots.close()


@windows
def test_a_slot_whose_holder_ended_is_taken(prefix: str, holder: subprocess.Popen) -> None:
    """A holder that ends without giving the slot back leaves it to the next (abandoned)."""
    slots = HeavySlots(1, prefix)
    try:
        result = _acquire_in_thread(slots, threading.Event())
        time.sleep(0.3)
        assert result == []
        holder.stdin.write("exit\n")
        holder.stdin.flush()
        holder.wait(TIMEOUT)
        assert _wait_for(result) is True
        slots.release()
    finally:
        slots.close()


@windows
def test_the_tasks_of_a_process_share_its_slot(prefix: str) -> None:
    """A second request of the same process takes no other slot; the slot goes back with the last release."""
    slots = HeavySlots(1, prefix)
    other = HeavySlots(1, prefix)
    try:
        assert slots.acquire(threading.Event()) is True
        assert slots.acquire(threading.Event()) is True
        waiting = _acquire_in_thread(other, threading.Event())
        slots.release()
        time.sleep(0.5)
        assert waiting == []
        slots.release()
        assert _wait_for(waiting) is True
        other.release()
    finally:
        slots.close()
        other.close()


@windows
def test_a_waiting_request_can_be_cancelled(prefix: str, holder: subprocess.Popen) -> None:
    """A request still waiting ends as cancelled soon after it is cancelled, holding nothing."""
    slots = HeavySlots(1, prefix)
    try:
        cancelled = threading.Event()
        result = _acquire_in_thread(slots, cancelled)
        time.sleep(0.3)
        cancelled.set()
        started = time.monotonic()
        assert _wait_for(result) is False
        assert time.monotonic() - started < 2
    finally:
        slots.close()


@windows
def test_two_slots_let_two_processes_run(prefix: str, holder: subprocess.Popen) -> None:
    """With two slots, one held elsewhere, this process takes the other at once."""
    slots = HeavySlots(2, prefix)
    try:
        assert slots.acquire(threading.Event()) is True
        slots.release()
    finally:
        slots.close()


def test_without_slots_every_request_succeeds_at_once() -> None:
    """No slots (one user), or off Windows: a request succeeds at once and starts no thread."""
    slots = HeavySlots(None)
    cancelled = threading.Event()
    cancelled.set()
    assert slots.acquire(cancelled) is True
    slots.release()
    slots.close()
