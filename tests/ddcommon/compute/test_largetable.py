"""The large table's reader without its copy of the table (`ddcommon.compute.largetable`)."""

from __future__ import annotations

from pathlib import Path

import polars as pl
from awesome_datatable_large import ReadRequest, View, ViewSort

from ddcommon.compute.largetable import reader_without_copy


def test_a_sorted_read_reads_the_table_and_writes_no_copy(tmp_path: Path) -> None:
    """A sorted read returns the sorted rows; the cache folder then holds the sort's row numbers alone, no copy of the table."""
    table = tmp_path / "t.parquet"
    pl.DataFrame({"n": [3, 1, 2], "s": ["c", "a", "b"]}).write_parquet(table)
    cache = tmp_path / "cache"
    cache.mkdir()
    reader = reader_without_copy([table], cache_dir=cache)
    view = View(sort=ViewSort(column="n", descending=False))
    response = reader.read(ReadRequest(seq=1, rows=(0, 3), columns=(0, 2), view=view)).to_json()
    assert response["cells"] == [["1", "2", "3"], ["a", "b", "c"]]
    names = [path.name for path in cache.iterdir()]
    assert len(names) == 1
    assert not any(name.endswith(".copy.parquet") for name in names)
    assert not reader.copy_path().exists()


def test_a_lazy_frame_reads_with_its_key_without_a_copy(tmp_path: Path) -> None:
    """A lazy frame with its key: a sorted read leaves no copy of the table."""
    cache = tmp_path / "cache"
    cache.mkdir()
    frame = pl.LazyFrame({"n": [2, 1]})
    reader = reader_without_copy(frame, cache_dir=cache, cache_key="k")
    view = View(sort=ViewSort(column="n", descending=True))
    response = reader.read(ReadRequest(seq=1, rows=(0, 2), columns=(0, 1), view=view)).to_json()
    assert response["cells"] == [["2", "1"]]
    assert not reader.copy_path().exists()
