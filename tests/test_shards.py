"""Tests of `tests/shards.py`: dealing the tests of a CI job into shards."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

import pytest

from tests.shards import keep_shard, other_shards

LETTERS = list("abcdefg")


def every(_: str) -> bool:
    """Select every item."""
    return True


def kept(items: list[str], shard: str, dealt: Callable[[str], bool] = every) -> list[str]:
    """Return the items the shard `shard` keeps, in order."""
    dropped = other_shards(items, shard, dealt)
    return [item for item in items if item not in dropped]


def test_the_items_are_dealt_in_turn_in_the_given_order() -> None:
    """The i-th shard of n keeps the items at i-1, i-1+n, ...: neighbours go to different shards."""
    assert kept(LETTERS, "1/3") == ["a", "d", "g"]
    assert kept(LETTERS, "2/3") == ["b", "e"]
    assert kept(LETTERS, "3/3") == ["c", "f"]


def test_the_shards_together_keep_every_item_once() -> None:
    """Each item is kept by exactly one shard."""
    shards = [kept(LETTERS, f"{index}/2") for index in (1, 2)]
    assert sorted(shards[0] + shards[1]) == LETTERS
    assert not set(shards[0]) & set(shards[1])


def test_the_items_not_selected_stay_in_every_shard() -> None:
    """Only the selected items are dealt; the others are never dropped, and do not take a turn."""
    vowels = {"a", "e"}

    def consonant(item: str) -> bool:
        return item not in vowels

    assert kept(LETTERS, "1/2", consonant) == ["a", "b", "d", "e", "g"]
    assert kept(LETTERS, "2/2", consonant) == ["a", "c", "e", "f"]


@pytest.mark.parametrize("shard", [None, ""])
def test_without_a_shard_no_item_is_dropped(shard: str | None) -> None:
    """Without the environment variable (or with it empty), every test runs."""
    assert other_shards(LETTERS, shard, every) == set()


@pytest.mark.parametrize(("items", "shard", "expected"), [([], "1/2", []), (["a"], "1/2", ["a"]), (["a"], "2/2", [])])
def test_fewer_items_than_shards_leave_some_shards_empty(items: list[str], shard: str, expected: list[str]) -> None:
    """No item, or one item for two shards: the shards past the items keep none."""
    assert kept(items, shard) == expected


@pytest.mark.parametrize("shard", ["0/3", "4/3"])
def test_a_shard_outside_1_to_n_keeps_none(shard: str) -> None:
    """An index outside 1 to n keeps no item (no check: only CI's matrix passes the value)."""
    assert kept(LETTERS, shard) == []


@pytest.mark.parametrize("shard", ["1", "a/2", "1/2/3"])
def test_a_shard_not_of_the_form_i_n_fails(shard: str) -> None:
    """A value not of the form `<i>/<n>` fails the collection with `ValueError`, as the E2E shards did."""
    with pytest.raises(ValueError):
        other_shards(LETTERS, shard, every)


class Hook:
    """Records the items reported to `pytest_deselected`."""

    def __init__(self) -> None:
        self.deselected: list[Any] = []

    def pytest_deselected(self, items: list[Any]) -> None:
        """Record `items`."""
        self.deselected.extend(items)


class Config:
    """The part of `pytest.Config` that `keep_shard` uses."""

    def __init__(self) -> None:
        self.hook = Hook()


def test_keep_shard_reads_the_variable_and_reports_the_deselected_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the variable set, the items keep the shard in order and the others are reported as deselected."""
    monkeypatch.setenv("SOME_SHARD", "2/3")
    config = Config()
    items = list(LETTERS)
    keep_shard(cast(pytest.Config, config), cast(list[pytest.Item], items), "SOME_SHARD", every)
    assert items == ["b", "e"]
    assert config.hook.deselected == ["a", "c", "d", "f", "g"]


def test_keep_shard_without_the_variable_keeps_every_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the variable (a run on a developer's machine), every test runs and none is reported."""
    monkeypatch.delenv("SOME_SHARD", raising=False)
    config = Config()
    items = list(LETTERS)
    keep_shard(cast(pytest.Config, config), cast(list[pytest.Item], items), "SOME_SHARD", every)
    assert items == LETTERS
    assert config.hook.deselected == []
