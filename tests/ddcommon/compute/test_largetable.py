"""The large table's reader without its copy of the table (`ddcommon.compute.largetable`)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import polars as pl
import pytest
from awesome_datatable_large import ReadRequest, View, ViewSort
from awesome_datatable_large.reader import LargeTableReader

from ddcommon.compute.largetable import reader_without_copy


def _join_new_threads(before: set[threading.Thread]) -> None:
    """Wait for every thread started since ``before`` was taken to end."""
    for thread in set(threading.enumerate()) - before:
        thread.join(timeout=30)
        assert not thread.is_alive(), thread.name


@pytest.fixture
def slow_machine(monkeypatch: pytest.MonkeyPatch) -> Iterator[set[threading.Thread]]:
    """Give back the threads alive before the test; `close` of a reader comes only after the reader's background work ends.

    A busy machine (#623) can let the reader's background threads run to
    their end before the next line, such as a `close` right after making the
    reader, runs. Here that always happens, so a reader that writes the
    copy of the table in the background is caught every time.
    """
    before = set(threading.enumerate())
    close = LargeTableReader.close

    def late_close(self: LargeTableReader) -> None:
        _join_new_threads(before)
        close(self)

    monkeypatch.setattr(LargeTableReader, "close", late_close)
    yield before
    _join_new_threads(before)


def test_a_sorted_read_reads_the_table_and_writes_no_copy(tmp_path: Path, slow_machine: set[threading.Thread]) -> None:
    """A sorted read returns the sorted rows; once the reader's background work ends, the cache folder holds the sort's row numbers alone, no copy of the table."""
    table = tmp_path / "t.parquet"
    pl.DataFrame({"n": [3, 1, 2], "s": ["c", "a", "b"]}).write_parquet(table)
    cache = tmp_path / "cache"
    cache.mkdir()
    reader = reader_without_copy([table], cache_dir=cache)
    view = View(sort=ViewSort(column="n", descending=False))
    response = reader.read(ReadRequest(seq=1, rows=(0, 3), columns=(0, 2), view=view)).to_json()
    _join_new_threads(slow_machine)
    assert response["cells"] == [["1", "2", "3"], ["a", "b", "c"]]
    names = [path.name for path in cache.iterdir()]
    assert len(names) == 1
    assert not any(name.endswith(".copy.parquet") for name in names)
    assert not reader.copy_path().exists()


def test_a_lazy_frame_reads_with_its_key_without_a_copy(tmp_path: Path, slow_machine: set[threading.Thread]) -> None:
    """A lazy frame with its key: once the reader's background work ends after a sorted read, no copy of the table is left."""
    cache = tmp_path / "cache"
    cache.mkdir()
    frame = pl.LazyFrame({"n": [2, 1]})
    reader = reader_without_copy(frame, cache_dir=cache, cache_key="k")
    view = View(sort=ViewSort(column="n", descending=True))
    response = reader.read(ReadRequest(seq=1, rows=(0, 2), columns=(0, 1), view=view)).to_json()
    _join_new_threads(slow_machine)
    assert response["cells"] == [["2", "1"]]
    assert not reader.copy_path().exists()
