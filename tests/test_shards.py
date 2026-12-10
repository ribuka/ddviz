"""Tests of `tests/shards.py`: dealing the tests of a CI job into shards."""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from tests.shards import (
    by_durations,
    in_turn,
    keep_shard,
    longest_first,
    other_shards,
    read_durations,
)

LETTERS = list("abcdefg")


def every(_: str) -> bool:
    """Select every item."""
    return True


def kept(items: list[str], shard: str, dealt: Callable[[str], bool] = every) -> list[str]:
    """Return the items the shard `shard` keeps, in order, dealt in turn."""
    dropped = other_shards(items, shard, dealt, in_turn)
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


def by_hand(seconds: dict[str, float], items: list[str], count: int) -> list[list[str]]:
    """Return the shards of `items` dealt longest first by `seconds`, the items named by themselves."""
    return longest_first(items, count, seconds, str)


def test_the_longest_go_first_each_to_the_shard_with_the_smallest_total() -> None:
    """By hand: a 5 → 1st; b 4 → 2nd (4); c 3 → 2nd (7); d 3 → 1st (8); e 2 → 2nd (9); f 1 → 1st (9). Each shard keeps the given order."""
    seconds = {"a": 5, "b": 4, "c": 3, "d": 3, "e": 2, "f": 1}
    assert by_hand(seconds, list("abcdef"), 2) == [["a", "d", "f"], ["b", "c", "e"]]


def test_equal_totals_go_to_the_shard_of_the_smaller_number_and_equal_seconds_in_name_order() -> None:
    """With equal seconds the names decide the order, and each goes to the first of the emptiest shards."""
    assert by_hand({"a": 1, "b": 1, "c": 1}, ["c", "b", "a"], 2) == [["c", "a"], ["b"]]


def test_a_test_not_recorded_takes_the_median_of_the_recorded_seconds() -> None:
    """The missing x counts 5 (the median of 1, 5, 6): c 6 → 1st; b 5 → 2nd; x 5 → 2nd (10); a 1 → 1st (7). As 0 it would join c."""
    assert by_hand({"a": 1, "b": 5, "c": 6}, list("abcx"), 2) == [["a", "c"], ["b", "x"]]


def test_the_deal_does_not_depend_on_the_order_the_tests_come_in() -> None:
    """The same tests, shuffled, go to the same shards: the order collected (which files were named) does not matter."""
    names = [f"t{index:02}" for index in range(40)]
    seconds = {name: float(index % 7) for index, name in enumerate(names[:30])}
    expected = by_hand(seconds, names, 6)
    shuffled = list(names)
    for seed in range(5):
        random.Random(seed).shuffle(shuffled)
        assert [sorted(shard) for shard in by_hand(seconds, shuffled, 6)] == expected


@pytest.mark.parametrize("count", [1, 2, 6, 50])
def test_the_shards_by_durations_together_hold_every_test_once(count: int) -> None:
    """Every test goes to exactly one shard, for fewer, as many as, and more shards than tests."""
    names = [f"t{index:02}" for index in range(40)]
    seconds = {name: float(index % 7) for index, name in enumerate(names[:30])}
    shards = by_hand(seconds, names, count)
    assert len(shards) == count
    assert sorted(name for shard in shards for name in shard) == names


def test_no_test_gives_empty_shards() -> None:
    """No test to deal: every shard is empty."""
    assert by_hand({"a": 1}, [], 3) == [[], [], []]


class Item:
    """The part of `pytest.Item` that `by_durations` uses."""

    def __init__(self, nodeid: str) -> None:
        self.nodeid = nodeid

    def __repr__(self) -> str:
        """Return the node id, which names the item in a failed assertion."""
        return self.nodeid


ITEMS = [Item(name) for name in "abcd"]


def shards_of(path: Path, count: int) -> list[list[str]]:
    """Return the node ids of `ITEMS` in each shard dealt by the file `path`."""
    deal = by_durations(path)
    return [[item.nodeid for item in shard] for shard in deal(cast(list[pytest.Item], ITEMS), count)]


def test_by_durations_deals_the_tests_by_the_seconds_in_the_file(tmp_path: Path) -> None:
    """By hand: d 4 → 1st; c 3 → 2nd; b 2 → 2nd (5); a 1 → 1st (5): by node id, longest first."""
    path = tmp_path / "durations.json"
    path.write_text(json.dumps({"a": 1, "b": 2, "c": 3, "d": 4}), encoding="utf-8")
    assert shards_of(path, 2) == [["a", "d"], ["b", "c"]]


def test_by_durations_without_the_file_deals_in_turn(tmp_path: Path) -> None:
    """No file: the tests are dealt in turn in the order collected, as before the file."""
    assert shards_of(tmp_path / "durations.json", 2) == [["a", "c"], ["b", "d"]]


def test_by_durations_keeps_the_shard_through_other_shards(tmp_path: Path) -> None:
    """`E2E_SHARD`'s `<i>/<n>` keeps the i-th shard of the deal; an `i` outside 1 to n keeps none."""
    path = tmp_path / "durations.json"
    path.write_text(json.dumps({"a": 1, "b": 2, "c": 3, "d": 4}), encoding="utf-8")
    items = cast(list[pytest.Item], ITEMS)
    deal = by_durations(path)
    assert {item.nodeid for item in other_shards(items, "1/2", every, deal)} == {"b", "c"}
    assert {item.nodeid for item in other_shards(items, "3/2", every, deal)} == set("abcd")


def test_the_recorded_seconds_are_read_as_floats_by_name(tmp_path: Path) -> None:
    """Integers and decimals, and names of any text, are read as they are written."""
    path = tmp_path / "durations.json"
    path.write_text(json.dumps({"tests/e2e/test_x.py::test_y[chromium]": 1.25, "test_日本語": 0}, ensure_ascii=False), encoding="utf-8")
    assert read_durations(path) == {"tests/e2e/test_x.py::test_y[chromium]": 1.25, "test_日本語": 0.0}


@pytest.mark.parametrize(
    "text",
    [
        "{",
        "[1, 2]",
        "{}",
        '{"a": "1"}',
        '{"a": true}',
        '{"a": null}',
        '{"a": -1}',
        '{"a": NaN}',
        '{"a": Infinity}',
        "\ufffe\x00",
    ],
)
def test_a_file_that_cannot_be_read_as_seconds_gives_none(tmp_path: Path, text: str) -> None:
    """Broken JSON, not an object, no test, or a value not a finite number of 0 or more: the deal falls back to in turn."""
    path = tmp_path / "durations.json"
    path.write_text(text, encoding="utf-8")
    assert read_durations(path) is None


def test_a_missing_file_or_a_folder_gives_none(tmp_path: Path) -> None:
    """No file, or a path that cannot be read as a file: none."""
    assert read_durations(tmp_path / "durations.json") is None
    assert read_durations(tmp_path) is None


def test_the_recorded_file_of_the_e2e_tests_can_be_read() -> None:
    """`tests/e2e/durations.json` is read, so CI's E2E shards are dealt by it, not silently in turn."""
    seconds = read_durations(Path(__file__).parent / "e2e" / "durations.json")
    assert seconds is not None
    assert all(nodeid.startswith("tests/e2e/") for nodeid in seconds)
