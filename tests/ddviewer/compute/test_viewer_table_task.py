"""Tests of answering the table's tasks with the large table's reader, in this process."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from ddviewer.compute.table import answer, table_reader
from ddviewer.shared.dataset import dataset_files
from ddviewer.shared.tasks import TableTask
from ddviewer.shared.transforms import Transform


def _task(path: Path, cache: Path, op: str, request: dict | None = None) -> dict:
    """Return the JSON of a task of the dataset at `path`."""
    cache.mkdir(exist_ok=True)
    return TableTask(op, tuple(dataset_files(str(path))), str(cache), request or {}).to_dict()


def test_info_names_the_columns_and_counts_the_rows(table_file: Path, tmp_path: Path) -> None:
    """The columns in the file's order with their types, and every row."""
    info = answer(_task(table_file, tmp_path / "cache", "info"))["response"]
    assert info["total_rows"] == 25
    assert [(c["name"], c["type"]) for c in info["columns"]] == [("n", "i64"), ("name", "str"), ("kind", "str")]


def test_a_folder_is_one_table_without_the_partition_columns(hive_folder: Path, tmp_path: Path) -> None:
    """The partitions' files are read one after another; ``year`` and ``month`` are not columns."""
    info = answer(_task(hive_folder, tmp_path / "cache", "info"))["response"]
    assert info["total_rows"] == 5
    assert [c["name"] for c in info["columns"]] == ["n"]
    read = answer(_task(hive_folder, tmp_path / "cache", "read", {"seq": 1, "rows": [0, 5], "columns": [0, 1]}))
    assert read["response"]["cells"] == [["0", "1", "2", "3", "4"]]


def test_a_read_across_row_groups_returns_its_cells_by_column(table_file: Path, tmp_path: Path) -> None:
    """Rows 8 to 12 cross the row group of 10; the cells come by column, as text."""
    read = answer(_task(table_file, tmp_path / "cache", "read", {"seq": 7, "rows": [8, 12], "columns": [1, 3]}))
    response = read["response"]
    assert response["seq"] == 7
    assert response["cells"] == [["r8", "r9", "r10", "r11"], ["c", "a", "b", "c"]]
    assert response["row_numbers"] == [8, 9, 10, 11]


@pytest.mark.usefixtures("no_os_time_zones")
def test_a_column_with_a_time_zone_reads_the_time_on_its_zones_clock(time_zone_frame: pl.DataFrame, tmp_path: Path) -> None:
    """Columns of times with a time zone (us and ms) read as the time on the column's zone's clock, without the offset, and their nulls, with no time zone data of the OS (as on Windows; Issue #567)."""
    path = tmp_path / "zones.parquet"
    time_zone_frame.write_parquet(path)
    read = answer(_task(path, tmp_path / "cache", "read", {"seq": 1, "rows": [0, 2], "columns": [0, 2]}))
    assert read["response"]["cells"] == [["2026-01-01 09:00:00", None], ["2025-12-31 19:00:00", None]]


def test_a_sorted_read_goes_through_its_cache(table_file: Path, tmp_path: Path) -> None:
    """A sort makes its cache of row numbers in the process's folder, and no copy of the table (``copy_mode="never"``); a later task reads through it."""
    request = {"seq": 2, "rows": [0, 3], "columns": [0, 1], "view": {"sort": {"column": "n", "descending": True}, "filters": {}}}
    cache = tmp_path / "cache"
    first = answer(_task(table_file, cache, "read", request))["response"]
    assert first["cells"] == [["24", "23", "22"]]
    assert list(cache.iterdir())
    again = answer(_task(table_file, cache, "read", request))["response"]
    assert again["row_numbers"] == [24, 23, 22]
    assert not list(cache.glob("*.copy.parquet"))


def test_stats_count_a_column(table_file: Path, tmp_path: Path) -> None:
    """The summary of ``n`` spans 0 to 24, and its bins count every row."""
    stats = answer(_task(table_file, tmp_path / "cache", "stats", {"seq": 4, "column": 0}))["response"]
    assert stats["seq"] == 4
    assert (stats["rows"], stats["nulls"]) == (25, 0)
    histogram = stats["histogram"]
    assert (histogram["minimum"], histogram["maximum"]) == ("0", "24")
    assert sum(b["count"] for b in histogram["bins"]) == 25


@pytest.mark.parametrize(
    ("op", "request_", "error"),
    [
        ("read", {"seq": 1, "rows": [0, 1], "columns": [0, 1], "view": {"sort": {"column": "nope", "descending": False}, "filters": {}}}, "unknown sort column: 'nope'"),
        ("read", {"seq": 1, "rows": [0, 1], "columns": [0, 1], "view": {"sort": None, "filters": {"ranges": {"name": ["1", None]}}}}, "filter ranges does not fit column 'name'"),
        ("stats", {"seq": 1, "column": 3}, "column must be below 3, not 3"),
        ("stats", {"seq": 1, "column": 0, "view": {"sort": None, "filters": {"ranges": {"n": ["x", None]}}}}, "invalid bound for ranges.n"),
    ],
)
def test_a_request_that_does_not_fit_the_table_is_an_error(
    table_file: Path, tmp_path: Path, op: str, request_: dict, error: str
) -> None:
    """A view or a column the table does not have answers its error, not a crash."""
    assert error in answer(_task(table_file, tmp_path / "cache", op, request_))["error"]


def test_a_file_that_is_not_parquet_raises(tmp_path: Path) -> None:
    """The error of polars goes up: the child reports it as its error."""
    path = tmp_path / "data.parquet"
    path.write_bytes(b"not parquet")
    with pytest.raises(Exception, match=r"(?i)parquet|magic|eof|file"):
        answer(_task(path, tmp_path / "cache", "info"))


def _added(table_file: Path, transform_id: int) -> Transform:
    """Write a column ``e<id>`` (``n`` times the id) beside `table_file` and return its transform."""
    path = table_file.parent / f"added-{transform_id}.parquet"
    name = f"e{transform_id}"
    pl.read_parquet(table_file).select((pl.col("n") * transform_id).alias(name)).write_parquet(path)
    definition = {"name": name, "expr": f'pl.col("n") * {transform_id}'}
    return Transform(transform_id, "expression", definition, (name,), ("n",), str(path))


def test_tasks_of_the_same_table_read_with_the_same_reader(table_file: Path, tmp_path: Path) -> None:
    """The process keeps the reader: a task of the same files, cache folder and transforms reads with it."""
    cache = tmp_path / "cache"
    cache.mkdir()
    files = tuple(dataset_files(str(table_file)))
    added = (_added(table_file, 2),)
    first = table_reader(TableTask("info", files, str(cache), {}, added))
    request = {"seq": 1, "rows": [0, 2], "columns": [3, 4]}
    assert table_reader(TableTask("read", files, str(cache), request, added)) is first
    answered = answer(TableTask("read", files, str(cache), request, added).to_dict())
    assert answered["response"]["cells"] == [["0", "2"]]


def test_adding_or_removing_a_transform_makes_a_new_reader(table_file: Path, tmp_path: Path) -> None:
    """A new key makes a new reader, which reads the table as the task has it; the reader before is not kept."""
    cache = tmp_path / "cache"
    cache.mkdir()
    files = tuple(dataset_files(str(table_file)))
    plain = table_reader(TableTask("info", files, str(cache)))
    one = (_added(table_file, 2),)
    two = (*one, _added(table_file, 3))
    with_one = table_reader(TableTask("info", files, str(cache), {}, one))
    with_two = table_reader(TableTask("info", files, str(cache), {}, two))
    without = table_reader(TableTask("info", files, str(cache)))
    assert len({id(plain), id(with_one), id(with_two), id(without)}) == 4
    assert [len(r.info().columns) for r in (plain, with_one, with_two, without)] == [3, 4, 5, 3]
    info = answer(TableTask("info", files, str(cache), {}, one).to_dict())["response"]
    assert [c["name"] for c in info["columns"]] == ["n", "name", "kind", "e2"]
