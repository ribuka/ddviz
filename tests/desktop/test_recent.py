"""Tests of the list of what was opened recently (`ddviz.desktop.recent`)."""

from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path

import pytest

from ddviz.desktop.recent import RecentFiles

JST = dt.timezone(dt.timedelta(hours=9))
START = dt.datetime(2026, 12, 16, 14, 30, 5, tzinfo=JST)


class _Clock:
    """A local time that the test moves."""

    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> dt.datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += dt.timedelta(**delta)


class _Limits:
    """The limits of the settings, which the test changes between calls."""

    def __init__(self, max_entries: int = 1000, max_days: int = 183) -> None:
        self.max_entries = max_entries
        self.max_days = max_days

    def __call__(self) -> tuple[int, int]:
        return self.max_entries, self.max_days


@pytest.fixture
def clock() -> _Clock:
    """Return the time of the list, from `START`."""
    return _Clock()


@pytest.fixture
def limits() -> _Limits:
    """Return the limits of the list, the defaults at first."""
    return _Limits()


@pytest.fixture
def recent(tmp_path: Path, clock: _Clock, limits: _Limits) -> RecentFiles:
    """Return a list in a folder of its own that does not exist yet."""
    return RecentFiles(tmp_path / "ddviz" / "recent.json", limits, clock)


def _shown(recent: RecentFiles) -> list[tuple]:
    """Return the kind, paths and subfolders of each item, in order."""
    return [(e["kind"], e["paths"], e["recursive"]) for e in recent.entries()]


def _file(recent: RecentFiles) -> dict:
    """Return the file as JSON."""
    return json.loads(recent.path.read_text(encoding="utf-8"))


def test_a_missing_file_is_an_empty_list(recent: RecentFiles) -> None:
    """Without the file the list is empty, the subfolders were not read, and nothing is written."""
    assert recent.entries() == []
    assert recent.last_recursive() is False
    assert not recent.path.exists()


def test_an_item_is_written_in_the_files_format(recent: RecentFiles) -> None:
    """The first item creates the folder and the file, with the local time to the second and its offset."""
    recent.add("folder", [r"\\server\share\lot42"], True)
    assert _file(recent) == {
        "format": "ddviz-recent",
        "version": 1,
        "last_recursive": False,
        "entries": [
            {
                "kind": "folder",
                "paths": [r"\\server\share\lot42"],
                "recursive": True,
                "opened_at": "2026-12-16T14:30:05+09:00",
                "missing": False,
            }
        ],
    }
    assert list(recent.path.parent.iterdir()) == [recent.path]


def test_the_newest_item_comes_first(recent: RecentFiles, clock: _Clock) -> None:
    """Items are listed in the order opened, newest first."""
    recent.add("files", [r"C:\data\a.parquet", r"C:\data\b.parquet"], False)
    clock.advance(minutes=1)
    recent.add("draw", [r"C:\work\lot42.ddviz.json"], False)
    clock.advance(minutes=1)
    recent.add("folder", [r"C:\data"], False)
    assert _shown(recent) == [
        ("folder", [r"C:\data"], False),
        ("draw", [r"C:\work\lot42.ddviz.json"], False),
        ("files", [r"C:\data\a.parquet", r"C:\data\b.parquet"], False),
    ]


def test_the_same_item_added_again_moves_first_and_is_listed_once(
    recent: RecentFiles, clock: _Clock
) -> None:
    """Opening an item again moves it first with the new time, not a second line."""
    recent.add("files", [r"C:\data\a.parquet"], False)
    clock.advance(minutes=1)
    recent.add("folder", [r"C:\data"], False)
    clock.advance(minutes=1)
    recent.add("files", [r"C:\data\a.parquet"], False)
    assert _shown(recent) == [("files", [r"C:\data\a.parquet"], False), ("folder", [r"C:\data"], False)]
    assert recent.entries()[0]["opened_at"] == "2026-12-16T14:32:05+09:00"


@pytest.mark.skipif("os.name != 'nt'", reason="Windows compares paths without case")
def test_paths_differing_in_case_are_the_same_item(recent: RecentFiles) -> None:
    r"""As Windows compares paths, `C:\Data\A.parquet` is the item of `c:\data\a.parquet`; the newer spelling stays."""
    recent.add("files", [r"c:\data\a.parquet"], False)
    recent.add("files", [r"C:\Data\A.parquet"], False)
    assert _shown(recent) == [("files", [r"C:\Data\A.parquet"], False)]


def test_items_differing_in_kind_order_or_subfolders_are_kept_apart(recent: RecentFiles) -> None:
    """The same folder with and without its subfolders, and the same files in another order, are other items."""
    recent.add("folder", [r"C:\data"], False)
    recent.add("folder", [r"C:\data"], True)
    recent.add("files", [r"C:\a.parquet", r"C:\b.parquet"], False)
    recent.add("files", [r"C:\b.parquet", r"C:\a.parquet"], False)
    assert len(recent.entries()) == 4


def test_items_past_max_entries_are_dropped_and_then_removed(
    recent: RecentFiles, limits: _Limits, clock: _Clock
) -> None:
    """With `max_entries` lowered, the oldest items past it are not listed, and the next write removes them from the file."""
    for name in "abcd":
        recent.add("files", [rf"C:\{name}.parquet"], False)
        clock.advance(seconds=1)
    assert len(_file(recent)["entries"]) == 4
    limits.max_entries = 3
    assert [e["paths"][0] for e in recent.entries()] == [r"C:\d.parquet", r"C:\c.parquet", r"C:\b.parquet"]
    assert len(_file(recent)["entries"]) == 4
    recent.add("files", [r"C:\e.parquet"], False)
    assert [e["paths"][0] for e in _file(recent)["entries"]] == [
        r"C:\e.parquet",
        r"C:\d.parquet",
        r"C:\c.parquet",
    ]


def test_max_entries_of_one_keeps_the_newest(recent: RecentFiles, limits: _Limits) -> None:
    """At 1 the list keeps only the item opened last."""
    limits.max_entries = 1
    recent.add("files", [r"C:\a.parquet"], False)
    recent.add("files", [r"C:\b.parquet"], False)
    assert _shown(recent) == [("files", [r"C:\b.parquet"], False)]


def test_items_older_than_max_days_are_dropped_and_then_removed(
    recent: RecentFiles, limits: _Limits, clock: _Clock
) -> None:
    """An item opened exactly `max_days` ago stays; one a second older is not listed, and the next write removes it."""
    limits.max_days = 2
    recent.add("files", [r"C:\old.parquet"], False)
    clock.advance(seconds=1)
    recent.add("files", [r"C:\new.parquet"], False)
    clock.advance(days=2)
    assert [e["paths"][0] for e in recent.entries()] == [r"C:\new.parquet"]
    assert len(_file(recent)["entries"]) == 2
    recent.set_last_recursive(True)
    assert [e["paths"][0] for e in _file(recent)["entries"]] == [r"C:\new.parquet"]


def test_a_missing_item_is_marked_and_cleared_when_added_again(recent: RecentFiles, clock: _Clock) -> None:
    """`mark_missing` marks the item in its place and time; added again, it is found and first."""
    recent.add("folder", [r"\\server\share"], True)
    clock.advance(minutes=1)
    recent.add("files", [r"C:\a.parquet"], False)
    recent.mark_missing("folder", [r"\\server\share"], True)
    marked = recent.entries()
    assert [e["missing"] for e in marked] == [False, True]
    assert marked[1]["opened_at"] == "2026-12-16T14:30:05+09:00"
    clock.advance(minutes=1)
    recent.add("folder", [r"\\server\share"], True)
    assert [(e["paths"][0], e["missing"]) for e in recent.entries()] == [
        (r"\\server\share", False),
        (r"C:\a.parquet", False),
    ]


def test_marking_an_item_not_listed_changes_nothing(recent: RecentFiles) -> None:
    """The same folder with other subfolders is another item: it is not marked."""
    recent.add("folder", [r"C:\data"], True)
    recent.mark_missing("folder", [r"C:\data"], False)
    assert [e["missing"] for e in recent.entries()] == [False]


def test_clear_removes_the_items_and_keeps_the_subfolders_choice(recent: RecentFiles) -> None:
    """`clear` empties the list; the last choice of the subfolders stays."""
    recent.add("folder", [r"C:\data"], True)
    recent.set_last_recursive(True)
    recent.clear()
    assert recent.entries() == []
    assert recent.last_recursive() is True
    assert _file(recent)["entries"] == []


def test_the_subfolders_choice_keeps_the_items(recent: RecentFiles) -> None:
    """Writing the choice of the subfolders keeps the items, and reads back."""
    recent.add("files", [r"C:\a.parquet"], False)
    recent.set_last_recursive(True)
    assert recent.last_recursive() is True
    recent.set_last_recursive(False)
    assert recent.last_recursive() is False
    assert _shown(recent) == [("files", [r"C:\a.parquet"], False)]


def test_non_ascii_paths_are_kept(recent: RecentFiles) -> None:
    """Paths in Japanese and with emoji are written as UTF-8 and read back."""
    recent.add("files", ["C:\\データ\\結果😀.parquet"], False)
    assert _shown(recent) == [("files", ["C:\\データ\\結果😀.parquet"], False)]
    assert "データ" in recent.path.read_text(encoding="utf-8")


GOOD_ENTRY = {
    "kind": "files",
    "paths": [r"C:\a.parquet"],
    "recursive": False,
    "opened_at": "2026-12-16T14:00:00+09:00",
    "missing": False,
}


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "",
        json.dumps([]),
        json.dumps({"format": "other", "version": 1, "last_recursive": True, "entries": []}),
        json.dumps({"format": "ddviz-recent", "version": 2, "last_recursive": True, "entries": []}),
        json.dumps({"format": "ddviz-recent", "version": 1, "entries": []}),
        json.dumps({"format": "ddviz-recent", "version": 1, "last_recursive": True, "entries": {}}),
        json.dumps({"format": "ddviz-recent", "version": 1, "last_recursive": True, "entries": [{**GOOD_ENTRY, "kind": "table"}]}),
        json.dumps({"format": "ddviz-recent", "version": 1, "last_recursive": True, "entries": [{**GOOD_ENTRY, "paths": []}]}),
        json.dumps({"format": "ddviz-recent", "version": 1, "last_recursive": True, "entries": [{**GOOD_ENTRY, "opened_at": "yesterday"}]}),
        json.dumps({"format": "ddviz-recent", "version": 1, "last_recursive": True, "entries": [{**GOOD_ENTRY, "opened_at": "2026-12-16T14:00:00"}]}),
        json.dumps({"format": "ddviz-recent", "version": 1, "last_recursive": True, "entries": [{**GOOD_ENTRY, "missing": None}]}),
    ],
    ids=[
        "not-json",
        "empty",
        "not-an-object",
        "other-format",
        "other-version",
        "no-last-recursive",
        "entries-not-a-list",
        "unknown-kind",
        "no-paths",
        "bad-time",
        "time-without-offset",
        "missing-not-bool",
    ],
)
def test_a_broken_file_is_an_empty_list_until_the_next_write(
    recent: RecentFiles, text: str, caplog: pytest.LogCaptureFixture
) -> None:
    """A file that is not JSON or not of this format and shape reads as empty with a warning; the next `add` writes a good file."""
    recent.path.parent.mkdir()
    recent.path.write_text(text, encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="ddviz.desktop.recent"):
        assert recent.entries() == []
        assert recent.last_recursive() is False
    assert caplog.records
    recent.add("files", [r"C:\a.parquet"], False)
    written = _file(recent)
    assert written["format"] == "ddviz-recent"
    assert written["version"] == 1
    assert _shown(recent) == [("files", [r"C:\a.parquet"], False)]


def test_a_good_file_written_by_hand_is_read(recent: RecentFiles) -> None:
    """A file of this format, as another run wrote it, is listed as it is."""
    recent.path.parent.mkdir()
    recent.path.write_text(
        json.dumps({"format": "ddviz-recent", "version": 1, "last_recursive": True, "entries": [GOOD_ENTRY]}),
        encoding="utf-8",
    )
    assert recent.entries() == [GOOD_ENTRY]
    assert recent.last_recursive() is True


def test_a_failed_write_is_logged_and_keeps_the_file(
    recent: RecentFiles, caplog: pytest.LogCaptureFixture
) -> None:
    """When the folder cannot be made (a file is in its place), nothing is raised; the warning names the file."""
    recent.path.parent.write_text("", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="ddviz.desktop.recent"):
        recent.add("files", [r"C:\a.parquet"], False)
    assert str(recent.path) in caplog.text
    assert recent.path.parent.is_file()
