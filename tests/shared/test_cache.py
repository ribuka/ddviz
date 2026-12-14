"""Tests of the column cache's layout, invalidation and eviction."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from ddviz.shared.cache import DAY, DERIVED, SCHEMA, ColumnCache, evict


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """Return a folder of stand-in source files; the cache only looks at their size and time."""
    path = tmp_path / "data"
    (path / "sub").mkdir(parents=True)
    for name in ("a.parquet", "b.parquet", "sub/c.parquet"):
        (path / name).write_bytes(b"0" * 10)
    return path


def _files(folder: Path) -> list[Path]:
    return [folder / "a.parquet", folder / "b.parquet", folder / "sub" / "c.parquet"]


def _fill(cache: ColumnCache, column: str, files: dict[int, tuple[int, float]]) -> None:
    """Write parts of a column: per file position, its size and last use."""
    parts = cache.parts(column, "Float64")
    for i, (size, mtime) in files.items():
        parts[i].parent.mkdir(parents=True, exist_ok=True)
        parts[i].write_bytes(b"0" * size)
        os.utime(parts[i], (mtime, mtime))


def test_parts_are_per_file_and_kept_across_opens(tmp_path: Path, folder: Path) -> None:
    """A column has a part per file, named by its name and type; parts survive reopening."""
    cache = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    parts = cache.parts("b/c", "Float64")
    assert len({p.parent for p in parts}) == 3
    assert len({p.name for p in parts}) == 1
    assert cache.parts("b/c", "String")[0] != parts[0]
    assert cache.missing({"a": "Int64", "b/c": "Float64"}) == {
        "a": [0, 1, 2],
        "b/c": [0, 1, 2],
    }
    _fill(cache, "b/c", {0: (1, 0.0), 2: (1, 0.0)})
    reopened = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    assert reopened.missing({"b/c": "Float64"}) == {"b/c": [1]}


def test_a_changed_file_discards_only_its_parts(tmp_path: Path, folder: Path) -> None:
    """Rewriting one file drops its parts and the files made from all files; others stay."""
    cache = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    _fill(cache, "x", {0: (1, 0.0), 1: (1, 0.0), 2: (1, 0.0)})
    (cache.dir / SCHEMA).write_bytes(b"x")
    (folder / "b.parquet").write_bytes(b"0" * 20)
    reopened = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    assert reopened.missing({"x": "Float64"}) == {"x": [1]}
    assert not (cache.dir / SCHEMA).exists()


def test_added_and_removed_files_keep_the_others_parts(
    tmp_path: Path, folder: Path
) -> None:
    """A file added before the others shifts positions but not the parts of the others."""
    cache = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    _fill(cache, "x", {0: (1, 0.0), 1: (1, 0.0), 2: (1, 0.0)})
    (cache.dir / SCHEMA).write_bytes(b"x")
    (folder / "0.parquet").write_bytes(b"0")
    (folder / "b.parquet").unlink()
    files = [folder / "0.parquet", folder / "a.parquet", folder / "sub" / "c.parquet"]
    reopened = ColumnCache(tmp_path / "cache", [folder], files)
    assert reopened.missing({"x": "Float64"}) == {"x": [0]}
    assert not (cache.dir / SCHEMA).exists()


def test_an_unchanged_input_keeps_its_schema(tmp_path: Path, folder: Path) -> None:
    """Reopening the cache of unchanged files keeps the files made from all of them."""
    cache = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    (cache.dir / SCHEMA).write_bytes(b"x")
    ColumnCache(tmp_path / "cache", [folder], _files(folder))
    assert (cache.dir / SCHEMA).exists()


def test_a_single_file_is_an_input_of_one(tmp_path: Path, folder: Path) -> None:
    """A file input has its own directory, with one part per column."""
    source = folder / "a.parquet"
    cache = ColumnCache(tmp_path / "cache", [source], [source])
    assert len(cache.parts("x", "Float64")) == 1
    assert cache.dir != ColumnCache(tmp_path / "cache", [folder], _files(folder)).dir


def test_an_unfinished_conversion_is_removed(tmp_path: Path, folder: Path) -> None:
    """A partial file left by a killed conversion goes when the cache opens."""
    cache = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    part = cache.parts("x", "Float64")[1]
    part.parent.mkdir(parents=True)
    partial = part.with_name(part.name + ".tmp")
    partial.write_bytes(b"x")
    ColumnCache(tmp_path / "cache", [folder], _files(folder))
    assert not partial.exists()


def test_evict_removes_unused_then_least_recently_used(
    tmp_path: Path, folder: Path
) -> None:
    """Old parts go first, then the oldest until the total fits; kept parts stay."""
    now = 1_000 * DAY
    cache = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    _fill(cache, "a", {0: (10, now - 31 * DAY)})
    _fill(cache, "b", {1: (10, now - 3 * DAY)})
    _fill(cache, "c", {2: (10, now - 2 * DAY)})
    _fill(cache, "d", {0: (10, now - 1 * DAY)})
    old, lru = cache.parts("a", "Float64")[0], cache.parts("b", "Float64")[1]
    kept, recent = cache.parts("c", "Float64")[2], cache.parts("d", "Float64")[0]
    removed = evict(tmp_path / "cache", 20, 30, keep=[kept], now=now)
    assert removed == [old, lru]
    assert kept.exists() and recent.exists()


def test_evict_keeps_the_parts_of_the_cache_even_with_no_room(tmp_path: Path, folder: Path) -> None:
    """The parts `ColumnCache.parts` gives stay at a size limit of 0; the others go."""
    cache = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    _fill(cache, "a", {0: (1, 0.0), 1: (1, 0.0), 2: (1, 0.0)})
    _fill(cache, "b", {0: (1, 0.0)})
    kept = cache.parts("a", "Float64")
    assert evict(tmp_path / "cache", 0, 30, keep=kept) == [cache.parts("b", "Float64")[0]]
    assert all(p.exists() for p in kept)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' file names ignore case")
def test_evict_keeps_a_part_named_in_another_case(tmp_path: Path, folder: Path) -> None:
    """On Windows a part to keep given in another case is the same file, so it stays."""
    cache = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    _fill(cache, "a", {0: (1, 0.0)})
    part = cache.parts("a", "Float64")[0]
    assert evict(tmp_path / "cache", 0, 30, keep=[Path(str(part).upper())]) == []
    assert part.exists()


def test_touch_marks_a_column_as_used(tmp_path: Path, folder: Path) -> None:
    """Touched parts are not evicted for age."""
    cache = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    _fill(cache, "a", {0: (1, 0.0), 1: (1, 0.0), 2: (1, 0.0)})
    cache.touch({"a": "Float64"})
    assert evict(tmp_path / "cache", 100, 30) == []
    assert all(p.exists() for p in cache.parts("a", "Float64"))


def _used_now(parts: list[Path]) -> list[bool]:
    """Return whether each part was used within the last minute."""
    return [abs(p.stat().st_mtime - time.time()) < 60 for p in parts]


def test_touch_skips_a_part_that_is_gone(tmp_path: Path, folder: Path) -> None:
    """A part removed meanwhile (by another request's eviction) is skipped, and the others are touched."""
    cache = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    _fill(cache, "a", {0: (1, 0.0), 1: (1, 0.0), 2: (1, 0.0)})
    parts = cache.parts("a", "Float64")
    parts[1].unlink()
    cache.touch({"a": "Float64"})
    assert _used_now([parts[0], parts[2]]) == [True, True]
    assert not parts[1].exists()


def test_touch_skips_a_part_it_may_not_change(
    tmp_path: Path, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A part another process holds open (`PermissionError`) is skipped, and the others are touched."""
    cache = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    _fill(cache, "a", {0: (1, 0.0), 1: (1, 0.0), 2: (1, 0.0)})
    parts = cache.parts("a", "Float64")
    utime = os.utime

    def held(path: Path, *args: object) -> None:
        if path == parts[1]:
            raise PermissionError(13, "held open", str(path))
        utime(path, *args)

    monkeypatch.setattr(os, "utime", held)
    cache.touch({"a": "Float64"})
    monkeypatch.undo()
    assert _used_now(parts) == [True, False, True]


def test_several_files_are_an_input_by_their_set(tmp_path: Path, folder: Path) -> None:
    """Several files share a directory only with the same files, in any order.

    It is neither the folder's nor that of another choice of files; a changed
    file loses only its own parts.
    """
    files = _files(folder)
    cache = ColumnCache(tmp_path / "cache", files[:2], files[:2])
    assert len({p.parent for p in cache.parts("x", "Float64")}) == 2
    _fill(cache, "x", {0: (1, 0.0), 1: (1, 0.0)})
    assert cache.dir != ColumnCache(tmp_path / "cache", [folder], files).dir
    other = ColumnCache(tmp_path / "cache", files[1:], files[1:])
    assert other.dir != cache.dir
    (files[1]).write_bytes(b"1" * 20)
    reopened = ColumnCache(tmp_path / "cache", files[1::-1], files[:2])
    assert reopened.dir == cache.dir
    assert reopened.missing({"x": "Float64"}) == {"x": [1]}


def test_another_order_discards_what_is_made_from_all_files(
    tmp_path: Path, folder: Path
) -> None:
    """The same files in another order drop the files made from all of them, not the parts (Issue #590).

    The schema holds the rows of each file in reading order, so another
    order makes it wrong; each part holds one file's values, so it stays.
    """
    files = _files(folder)
    cache = ColumnCache(tmp_path / "cache", [folder], files)
    _fill(cache, "x", {0: (1, 0.0), 1: (1, 0.0), 2: (1, 0.0)})
    for name in DERIVED:
        (cache.dir / name).write_bytes(b"x")
    reordered = ColumnCache(tmp_path / "cache", [folder], files[::-1])
    assert reordered.dir == cache.dir
    assert not any((cache.dir / name).exists() for name in DERIVED)
    assert reordered.missing({"x": "Float64"}) == {}


def test_the_same_order_discards_nothing(tmp_path: Path, folder: Path) -> None:
    """Reopening with the files in the same order keeps every file made from them."""
    cache = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    for name in DERIVED:
        (cache.dir / name).write_bytes(b"x")
    ColumnCache(tmp_path / "cache", [folder], _files(folder))
    assert all((cache.dir / name).exists() for name in DERIVED)


def test_a_record_without_the_order_discards_what_is_made_from_all_files(
    tmp_path: Path, folder: Path
) -> None:
    """A ``source.json`` written before it had the order is read again, keeping the parts (Issue #590)."""
    cache = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    _fill(cache, "x", {0: (1, 0.0), 1: (1, 0.0), 2: (1, 0.0)})
    marker = cache.dir / "source.json"
    old = json.loads(marker.read_text(encoding="utf-8"))
    del old["order"]
    marker.write_text(json.dumps(old), encoding="utf-8")
    (cache.dir / SCHEMA).write_bytes(b"x")
    reopened = ColumnCache(tmp_path / "cache", [folder], _files(folder))
    assert not (cache.dir / SCHEMA).exists()
    assert reopened.missing({"x": "Float64"}) == {}


def test_a_file_through_a_link_is_named_by_its_path_as_listed(
    tmp_path: Path, folder: Path, folder_link: Callable[[Path, Path], None]
) -> None:
    """A file in a linked folder outside the input has its own parts, named through the link (Issue #590)."""
    target = tmp_path / "elsewhere"
    target.mkdir()
    (target / "d.parquet").write_bytes(b"0" * 10)
    folder_link(folder / "link", target)
    files = [*_files(folder), folder / "link" / "d.parquet"]
    cache = ColumnCache(tmp_path / "cache", [folder], files)
    assert len({p.parent for p in cache.parts("x", "Float64")}) == 4
    assert cache.identity["order"][-1] == "link/d.parquet"
    assert cache.key == ColumnCache(tmp_path / "cache", [folder.resolve()], files).key
