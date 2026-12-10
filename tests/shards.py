"""Split a CI job's tests into shards: each job of a matrix keeps one of them.

A job names its shard in an environment variable, `<i>/<n>` (the i-th of n,
from 1): `E2E_SHARD` for the E2E jobs (`tests/e2e/conftest.py`), `TEST_SHARD`
for the Test jobs (`tests/conftest.py`). Without the variable, every test runs.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence

import pytest


def other_shards[T](items: Sequence[T], shard: str | None, dealt: Callable[[T], bool]) -> set[T]:
    """Return the items of `items` that `dealt` selects and that the shard `shard` (`<i>/<n>`) does not keep.

    The selected items are dealt in turn, in the given order: the slow tests
    of a file go to different shards. Without `shard`, none is dropped. A
    `shard` not of the form `<i>/<n>` raises `ValueError`; an `i` outside 1 to
    `n` keeps none.
    """
    if not shard:
        return set()
    index, count = (int(part) for part in shard.split("/"))
    selected = [item for item in items if dealt(item)]
    return {item for i, item in enumerate(selected) if i % count != index - 1}


def keep_shard(config: pytest.Config, items: list[pytest.Item], variable: str, dealt: Callable[[pytest.Item], bool]) -> None:
    """Deselect the tests that `dealt` selects and that the shard in the environment variable `variable` does not keep."""
    dropped = other_shards(items, os.environ.get(variable), dealt)
    if not dropped:
        return
    config.hook.pytest_deselected(items=[item for item in items if item in dropped])
    items[:] = [item for item in items if item not in dropped]
