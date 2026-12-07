"""Tests of the flags of duplicates in the child: their values over the table, the working folder, and a flag that cannot be made (Issue #559)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import polars as pl
import pytest

from ddviewer.compute.tasks import answer
from ddviewer.shared.tasks import DuplicateWriteTask
from ddviewer.shared.transforms import (
    Transform,
    partial_file,
    transform_file,
    work_folder,
)

START = dt.datetime(2026, 1, 1)  # noqa: DTZ001 - a naive datetime, as a Parquet one without a time zone
ROWS = 40


@pytest.fixture
def files(tmp_path: Path) -> tuple[str, ...]:
    """Write two files of 21 and 19 rows in row groups of 4, whose rows repeat across the files.

    ``n`` takes 7 values; ``x`` null, NaN, ``0.0``, ``-0.0`` and 1.5; ``s``
    text with null; ``t`` 3 datetimes; ``u`` is unique.
    """
    rows = range(ROWS)
    x_values = [None, float("nan"), 0.0, -0.0, 1.5]
    frame = pl.DataFrame(
        {
            "n": [i % 7 for i in rows],
            "x": [x_values[i % 5] for i in rows],
            "s": [None if i % 9 == 0 else f"v{i % 3}" for i in rows],
            "t": [START + dt.timedelta(hours=i % 3) for i in rows],
            "u": list(rows),
        },
        schema={"n": pl.Int64, "x": pl.Float64, "s": pl.String, "t": pl.Datetime("us"), "u": pl.Int64},
    )
    paths = (tmp_path / "a.parquet", tmp_path / "b.parquet")
    frame.slice(0, 21).write_parquet(paths[0], row_group_size=4)
    frame.slice(21).write_parquet(paths[1], row_group_size=4)
    return tuple(str(p) for p in paths)


def _write(
    files: tuple[str, ...],
    tmp_path: Path,
    subset: tuple[str, ...],
    labels: tuple[str, str] = ("duplicated", "unique"),
    transforms: tuple[Transform, ...] = (),
    transform_id: int = 1,
) -> tuple[dict, Path]:
    """Write a flag of duplicates named ``d`` and return the answer and its file."""
    path = transform_file(tmp_path / "cache", transform_id)
    task = DuplicateWriteTask(files, transforms, subset, labels, "d", str(path))
    return answer(task.to_dict()), path


def _expected(files: tuple[str, ...], subset: tuple[str, ...], labels: tuple[str, str]) -> list[str]:
    """Return the flag of each row of the files read as one, by ``is_duplicated`` of the columns chosen."""
    marks = pl.concat([pl.read_parquet(f) for f in files]).select(pl.struct(subset).is_duplicated())
    return [labels[0] if mark else labels[1] for mark in marks.to_series()]


@pytest.mark.parametrize(
    "subset",
    [("n",), ("x",), ("s",), ("t",), ("u",), ("n", "x"), ("s", "t"), ("x", "s", "t"), ("n", "s", "u")],
    ids=["int", "float", "string", "datetime", "unique", "int float", "string datetime", "three", "three unique"],
)
def test_the_flag_is_that_of_is_duplicated_over_every_row_in_order(
    files: tuple[str, ...], tmp_path: Path, subset: tuple[str, ...]
) -> None:
    """Each row's value is that of ``is_duplicated`` of the columns chosen over both files, rows of one file repeating those of the other; no value is null; the working folder is gone."""
    answered, path = _write(files, tmp_path, subset)
    assert answered == {"response": {}}
    written = pl.read_parquet(path)
    assert written.columns == ["d"]
    assert written.schema["d"] == pl.String
    assert written["d"].null_count() == 0
    assert written["d"].to_list() == _expected(files, subset, ("duplicated", "unique"))
    assert not work_folder(path).exists()
    assert not partial_file(path).exists()


def test_the_values_written_are_those_given(files: tuple[str, ...], tmp_path: Path) -> None:
    """The values of the rows duplicated and of the others are those of the task."""
    answered, path = _write(files, tmp_path, ("n", "s"), ("again", "once"))
    assert answered == {"response": {}}
    assert pl.read_parquet(path)["d"].to_list() == _expected(files, ("n", "s"), ("again", "once"))


def test_null_nan_and_signed_zero_compare_as_flag_duplicates_on_disk_does(files: tuple[str, ...], tmp_path: Path) -> None:
    """In ``x``, null equals null, NaN equals NaN, and ``0.0`` equals ``-0.0``; a NaN or a null alone is unique."""
    head = tmp_path / "head.parquet"
    pl.read_parquet(files[0]).slice(0, 5).vstack(pl.read_parquet(files[0]).slice(5, 5)).write_parquet(head)
    answered, path = _write((str(head),), tmp_path, ("x",))
    assert answered == {"response": {}}
    # Rows 0-4 hold null, NaN, 0.0, -0.0, 1.5, and rows 5-9 the same again.
    assert pl.read_parquet(path)["d"].to_list() == ["duplicated"] * 10
    one = tmp_path / "one.parquet"
    pl.DataFrame({"x": [0.0, -0.0, float("nan"), None]}).write_parquet(one)
    answered, path = _write((str(one),), tmp_path, ("x",), transform_id=2)
    assert pl.read_parquet(path)["d"].to_list() == ["duplicated", "duplicated", "unique", "unique"]


def test_the_columns_of_a_readable_transform_are_read(files: tuple[str, ...], tmp_path: Path) -> None:
    """A column of a readable transform's file (a join's) is read beside the dataset's columns."""
    added = transform_file(tmp_path / "cache", 1)
    added.parent.mkdir(parents=True)
    pl.DataFrame({"k": [i % 2 for i in range(ROWS)]}).write_parquet(added)
    joined = Transform(1, "expression", {}, ("k",), (), str(added), readable=True)
    answered, path = _write(files, tmp_path, ("k", "u"), transforms=(joined,), transform_id=2)
    assert answered == {"response": {}}
    assert pl.read_parquet(path)["d"].to_list() == ["unique"] * ROWS
    answered, path = _write(files, tmp_path, ("k", "n"), transforms=(joined,), transform_id=3)
    frame = pl.concat([pl.read_parquet(f) for f in files]).with_columns(pl.read_parquet(added)["k"])
    expected = ["duplicated" if m else "unique" for m in frame.select(pl.struct("k", "n").is_duplicated()).to_series()]
    assert pl.read_parquet(path)["d"].to_list() == expected


def test_a_flag_that_cannot_be_made_leaves_no_file_and_no_working_folder(files: tuple[str, ...], tmp_path: Path) -> None:
    """A column the table lacks is told with the first paragraph of polars' message; no file, partial file or working folder is left."""
    answered, path = _write(files, tmp_path, ("missing",))
    assert answered["error"].startswith("Could not make the flag of duplicates: ")
    assert "missing" in answered["error"]
    assert "\n\n" not in answered["error"]
    assert not path.exists()
    assert not partial_file(path).exists()
    assert not work_folder(path).exists()
