"""Split a CI job's tests into shards: each job of a matrix keeps one of them.

A job names its shard in an environment variable, `<i>/<n>` (the i-th of n,
from 1): `E2E_SHARD` for the E2E jobs (`tests/e2e/conftest.py`), `TEST_SHARD`
for the Test jobs (`tests/conftest.py`). Without the variable, every test runs.

The Test jobs deal the tests in turn, in the order collected (`in_turn`). The
E2E jobs deal them by the seconds recorded in `tests/e2e/durations.json`
(`by_durations`; `scripts/e2e_durations.py` writes the file), and in turn
when the file is missing or cannot be read.
"""

from __future__ import annotations

import heapq
import json
import math
import os
import statistics
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import pytest

type Deal[T] = Callable[[Sequence[T], int], list[list[T]]]
"""Deal items into `n` shards (the second argument): return each shard's items."""


def in_turn[T](items: Sequence[T], count: int) -> list[list[T]]:
    """Deal `items` in turn, in the given order: the slow tests of a file go to different shards."""
    return [list(items[index::count]) for index in range(count)]


def longest_first[T](items: Sequence[T], count: int, seconds: Mapping[str, float], name: Callable[[T], str]) -> list[list[T]]:
    """Deal `items` longest first, each to the shard with the smallest total so far.

    An item's seconds are `seconds[name(item)]`; an item not in `seconds` takes
    their median. Equal seconds go in the order of `name`, equal totals to the
    shard of the smaller number: the result depends on the items, not on the
    order they come in. Each shard keeps its items in the given order.
    """
    if count <= 0:
        return []
    median = statistics.median(seconds.values())
    order = sorted(items, key=lambda item: (-seconds.get(name(item), median), name(item)))
    totals = [(0.0, index) for index in range(count)]
    shard_of: dict[str, int] = {}
    for item in order:
        total, index = heapq.heappop(totals)
        shard_of[name(item)] = index
        heapq.heappush(totals, (total + seconds.get(name(item), median), index))
    return [[item for item in items if shard_of[name(item)] == index] for index in range(count)]


def read_durations(path: Path) -> dict[str, float] | None:
    """Return the seconds recorded per test name in the JSON file `path`, or None when it is missing, cannot be read, or holds none.

    The file must be an object of names to finite seconds of 0 or more.
    """
    try:
        recorded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(recorded, dict) or not recorded:
        return None
    if not all(is_seconds(value) for value in recorded.values()):
        return None
    return {str(key): float(value) for key, value in recorded.items()}


def is_seconds(value: object) -> bool:
    """Return whether `value` (read from JSON) is a finite number of seconds, 0 or more."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def by_durations(path: Path) -> Deal[pytest.Item]:
    """Return a deal of tests by the seconds recorded in `path` per node id (`longest_first`), or in turn when there are none (`read_durations`).

    The file is read when the deal runs, so a run without a shard does not read it.
    """

    def deal(items: Sequence[pytest.Item], count: int) -> list[list[pytest.Item]]:
        seconds = read_durations(path)
        if seconds is None:
            return in_turn(items, count)
        return longest_first(items, count, seconds, lambda item: item.nodeid)

    return deal


def other_shards[T](items: Sequence[T], shard: str | None, dealt: Callable[[T], bool], deal: Deal[T] = in_turn) -> set[T]:
    """Return the items of `items` that `dealt` selects and that the shard `shard` (`<i>/<n>`) does not keep.

    `deal` splits the selected items into the `n` shards. Without `shard`, none
    is dropped. A `shard` not of the form `<i>/<n>` raises `ValueError`; an `i`
    outside 1 to `n` keeps none.
    """
    if not shard:
        return set()
    index, count = (int(part) for part in shard.split("/"))
    selected = [item for item in items if dealt(item)]
    shards = deal(selected, count)
    kept = set(shards[index - 1]) if 1 <= index <= count else set()
    return {item for item in selected if item not in kept}


def keep_shard(config: pytest.Config, items: list[pytest.Item], variable: str, dealt: Callable[[pytest.Item], bool], deal: Deal[pytest.Item] = in_turn) -> None:
    """Deselect the tests that `dealt` selects and that the shard in the environment variable `variable` does not keep (dealt by `deal`)."""
    dropped = other_shards(items, os.environ.get(variable), dealt, deal)
    if not dropped:
        return
    config.hook.pytest_deselected(items=[item for item in items if item in dropped])
    items[:] = [item for item in items if item not in dropped]
