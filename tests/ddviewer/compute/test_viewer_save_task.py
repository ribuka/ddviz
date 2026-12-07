"""Tests of the save of the table in the child (Issue #561): the file written is the table with its transforms' columns, every row and column in order, of the same types."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from ddviewer.compute.tasks import answer
from ddviewer.compute.transforms import table_frame
from ddviewer.shared.tasks import (
    DuplicateWriteTask,
    ExpressionWriteTask,
    JoinTask,
    SaveTask,
)
from ddviewer.shared.transforms import JoinedFiles, Transform, transform_file

#: The rows of each file of the table and of the joined table.
ROWS = (7, 6)


def _write(frame: pl.DataFrame, folder: Path) -> tuple[str, ...]:
    """Write `frame` as files of `ROWS` rows in row groups of 3, and return their paths."""
    folder.mkdir(parents=True)
    paths, start = [], 0
    for i, n in enumerate(ROWS):
        path = folder / f"{i}.parquet"
        frame.slice(start, n).write_parquet(path, row_group_size=3)
        paths.append(str(path))
        start += n
    return tuple(paths)


@pytest.fixture
def table(tmp_path: Path) -> tuple[str, ...]:
    """Write the table's two files: ``n`` 0 to 12, ``x`` floats with null, ``s`` text with duplicates."""
    rows = range(sum(ROWS))
    frame = pl.DataFrame(
        {"n": list(rows), "x": [None if i % 4 == 0 else i / 2 for i in rows], "s": [f"v{i % 5}" for i in rows]},
        schema={"n": pl.Int32, "x": pl.Float64, "s": pl.String},
    )
    return _write(frame, tmp_path / "table")


@pytest.fixture
def joined(tmp_path: Path) -> tuple[str, ...]:
    """Write the joined table's two files: keys ``k`` 12 to 0, values ``v``, of the table's rows."""
    rows = range(sum(ROWS))
    frame = pl.DataFrame({"k": [sum(ROWS) - 1 - i for i in rows], "v": [f"j{i}" for i in rows]})
    return _write(frame, tmp_path / "joined")


def _expression(table: tuple[str, ...], cache: Path, done: tuple[Transform, ...], transform_id: int) -> Transform:
    """Make a column by expression ``e`` (``n * 2``) after `done`."""
    path = transform_file(cache, transform_id)
    assert answer(ExpressionWriteTask(table, done, 'pl.col("n") * 2', "e", str(path)).to_dict()) == {"response": {}}
    return Transform(transform_id, "expression", {"name": "e", "expr": 'pl.col("n") * 2'}, ("e",), ("n",), str(path))


def _duplicate(table: tuple[str, ...], cache: Path, done: tuple[Transform, ...], transform_id: int) -> Transform:
    """Make a flag of duplicates ``d`` of ``s`` after `done`."""
    path = transform_file(cache, transform_id)
    task = DuplicateWriteTask(table, done, ("s",), ("duplicated", "unique"), "d", str(path))
    assert answer(task.to_dict()) == {"response": {}}
    definition = {"name": "d", "subset": ["s"], "labels": ["duplicated", "unique"]}
    return Transform(transform_id, "duplicate", definition, ("d",), ("s",), str(path))


def _join(table: tuple[str, ...], joined: tuple[str, ...], cache: Path, by: str, transform_id: int) -> Transform:
    """Make a join by keys (``n`` = ``k``) or by rows of the joined table, first in the list."""
    keys = ({"left": "n", "right": "k"},) if by == "key" else ()
    path = transform_file(cache, transform_id)
    task = JoinTask(table, (), by, keys, joined, sum(ROWS), ("n", "x", "s"), str(path))
    names = answer(task.to_dict())["response"]["names"]
    definition = {"path": "joined", "by": by, "keys": list(keys)}
    if by == "key":
        return Transform(transform_id, "join", definition, tuple(names), ("n",), str(path), True, sources=joined)
    return Transform(transform_id, "join", definition, tuple(names), (), None, True, JoinedFiles(joined, names), joined)


def _save(table: tuple[str, ...], transforms: tuple[Transform, ...], path: Path) -> dict:
    """Run a save task to `path` and return its answer."""
    return answer(SaveTask(table, transforms, str(path)).to_dict())


@pytest.mark.parametrize("by", [None, "key", "rows"], ids=["no join", "join by keys", "join by rows"])
def test_the_file_saved_is_the_table_with_its_transforms(
    table: tuple[str, ...], joined: tuple[str, ...], tmp_path: Path, by: str | None
) -> None:
    """A join (when any), a column by expression and a flag of duplicates: the file has every row and column of the table, in order, of the same types."""
    cache = tmp_path / "cache"
    done: tuple[Transform, ...] = () if by is None else (_join(table, joined, cache, by, 1),)
    done += (_expression(table, cache, done, 2),)
    done += (_duplicate(table, cache, done, 3),)
    path = tmp_path / "out" / "saved.parquet"
    path.parent.mkdir()
    expected = table_frame(table, done).collect()
    assert _save(table, done, path) == {"response": {"rows": sum(ROWS), "columns": expected.width}}
    assert "e" in expected.columns and "d" in expected.columns
    assert by is None or "v" in expected.columns
    assert_frame_equal(pl.read_parquet(path), expected)


def test_the_file_saved_without_transforms_is_the_files_read_as_one(table: tuple[str, ...], tmp_path: Path) -> None:
    """With no transform, the file is the dataset's files read as one table."""
    path = tmp_path / "saved"
    assert _save(table, (), path) == {"response": {"rows": sum(ROWS), "columns": 3}}
    assert_frame_equal(pl.read_parquet(path), pl.read_parquet(list(table)))


def test_a_save_that_fails_leaves_no_file(table: tuple[str, ...], tmp_path: Path) -> None:
    """A table that cannot be read (a transform's file gone) is told and leaves no file."""
    gone = Transform(1, "expression", {"name": "e", "expr": 'pl.col("n")'}, ("e",), ("n",), str(tmp_path / "gone.parquet"))
    path = tmp_path / "saved.parquet"
    found = _save(table, (gone,), path)
    assert found["error"].startswith("Could not save: ")
    assert "\n" not in found["error"]
    assert not path.exists()
