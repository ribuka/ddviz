"""Tests of the replacements of a column in the child (Issue #578): their values, as polars' ``with_columns`` gives them, the check of their types, and the table, the later transforms and a save reading them."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from ddviewer.compute.tasks import answer
from ddviewer.compute.transforms import table_frame
from ddviewer.shared.tasks import (
    ExpressionCheckTask,
    ExpressionWriteTask,
    SaveTask,
    TableTask,
)
from ddviewer.shared.transforms import (
    JoinedFiles,
    Transform,
    partial_file,
    transform_file,
)


@pytest.fixture
def files(tmp_path: Path) -> tuple[str, ...]:
    """Write two files of 7 and 6 rows in row groups of 3: ``n`` 0 to 12, ``x`` with NaN and null, ``s`` text with null."""
    rows = list(range(13))
    frame = pl.DataFrame(
        {
            "n": rows,
            "x": [float("nan") if i % 5 == 0 else None if i % 4 == 0 else i / 2 for i in rows],
            "s": [None if i % 6 == 0 else f"v{i % 3}" for i in rows],
        }
    )
    paths = (tmp_path / "a.parquet", tmp_path / "b.parquet")
    frame.slice(0, 7).write_parquet(paths[0], row_group_size=3)
    frame.slice(7).write_parquet(paths[1], row_group_size=3)
    return tuple(str(p) for p in paths)


def _write(files: tuple[str, ...], tmp_path: Path, before: tuple[Transform, ...], kind: str, column: str, expr: str) -> Transform:
    """Write a column by expression (`kind` "expression") or a replacement over the table with `before`, and return its transform, the next id."""
    transform_id = len(before) + 1
    path = transform_file(tmp_path / "cache", transform_id)
    replace = kind == "replace"
    found = answer(ExpressionWriteTask(files, before, expr, column, str(path), replace=replace).to_dict())
    assert found == {"response": {}}
    definition = {"column": column, "expr": expr} if replace else {"name": column, "expr": expr}
    return Transform(transform_id, kind, definition, (column,), (column,), str(path), replace)


def _replaced(files: tuple[str, ...], tmp_path: Path, steps: list[tuple[str, str, str]]) -> tuple[Transform, ...]:
    """Make the transforms of `steps` (kind, column, expression) in turn, each over the table the earlier ones make."""
    made: tuple[Transform, ...] = ()
    for kind, column, expr in steps:
        made = (*made, _write(files, tmp_path, made, kind, column, expr))
    return made


def _scan(files: tuple[str, ...]) -> pl.LazyFrame:
    """Return the files read as one, by polars alone."""
    return pl.scan_parquet(list(files))


@pytest.mark.parametrize(
    ("expr", "direct"),
    [
        ('pl.col("n") * 2', pl.col("n") * 2),
        ('pl.col("x") * 2', pl.col("x") * 2),
        ('pl.col("n") > 5', pl.col("n") > 5),
        ('pl.col("n").cast(pl.String)', pl.col("n").cast(pl.String)),
        ('pl.col("s").str.to_uppercase()', pl.col("s").str.to_uppercase()),
        ('pl.col("s").str.len_chars() + pl.col("n")', pl.col("s").str.len_chars() + pl.col("n")),
    ],
    ids=["number", "float with NaN", "boolean", "number to string", "string with null", "other column"],
)
def test_a_column_of_the_files_replaced_is_with_columns_of_the_expression(files: tuple[str, ...], tmp_path: Path, expr: str, direct: pl.Expr) -> None:
    """Values, type and the columns' order are polars' ``with_columns``: NaN kept, the type the expression gives."""
    column = direct.meta.root_names()[0]
    made = _replaced(files, tmp_path, [("replace", column, expr)])
    assert_frame_equal(table_frame(files, made).collect(), _scan(files).with_columns(direct.alias(column)).collect())


def test_the_file_of_a_replacement_holds_its_column_only(files: tuple[str, ...], tmp_path: Path) -> None:
    """The file has the column replaced, every row in order, and no partial file is left."""
    (made,) = _replaced(files, tmp_path, [("replace", "n", 'pl.col("n") - 1')])
    written = pl.read_parquet(made.file)
    assert written.columns == ["n"]
    assert written["n"].to_list() == [i - 1 for i in range(13)]
    assert not partial_file(made.file).exists()


def test_the_same_column_replaced_twice_reads_the_first_replacement(files: tuple[str, ...], tmp_path: Path) -> None:
    """The second replacement reads the values of the first, as two ``with_columns`` in a row."""
    made = _replaced(files, tmp_path, [("replace", "n", 'pl.col("n") * 2'), ("replace", "n", '(pl.col("n") + 1).cast(pl.String)')])
    expected = _scan(files).with_columns(pl.col("n") * 2).with_columns((pl.col("n") + 1).cast(pl.String))
    assert_frame_equal(table_frame(files, made).collect(), expected.collect())


def test_a_column_by_expression_replaced_keeps_its_place(files: tuple[str, ...], tmp_path: Path) -> None:
    """An added column replaced keeps its name and place, after the files' columns and before a later added column."""
    made = _replaced(
        files,
        tmp_path,
        [("expression", "m", 'pl.col("n") * 10'), ("expression", "k", 'pl.col("n") + 100'), ("replace", "m", 'pl.col("m") > 50')],
    )
    expected = _scan(files).with_columns((pl.col("n") * 10).alias("m"), (pl.col("n") + 100).alias("k")).with_columns(pl.col("m") > 50)
    assert_frame_equal(table_frame(files, made).collect(), expected.collect())


def test_a_column_of_a_join_by_rows_replaced_is_with_columns_of_the_expression(files: tuple[str, ...], tmp_path: Path) -> None:
    """A column read from the joined table's files (no file of its own) is replaced in place."""
    joined_path = tmp_path / "joined.parquet"
    pl.DataFrame({"w": [i * 3 for i in range(13)]}).write_parquet(joined_path, row_group_size=4)
    join = Transform(1, "join", {"path": str(joined_path), "by": "rows", "keys": []}, ("w",), (), None, True, JoinedFiles((str(joined_path),), {"w": "w"}))
    replaced = _write(files, tmp_path, (join,), "replace", "w", 'pl.col("w") // 2')
    expected = pl.concat([_scan(files), pl.scan_parquet(joined_path)], how="horizontal").with_columns(pl.col("w") // 2)
    assert_frame_equal(table_frame(files, (join, replaced)).collect(), expected.collect())


def test_a_later_column_by_expression_reads_the_replaced_values(files: tuple[str, ...], tmp_path: Path) -> None:
    """A column by expression made after a replacement reads the replaced values."""
    made = _replaced(files, tmp_path, [("replace", "n", 'pl.col("n") * 2'), ("expression", "e", 'pl.col("n") + 1')])
    assert pl.read_parquet(made[1].file)["e"].to_list() == [i * 2 + 1 for i in range(13)]


def test_the_table_reads_the_replaced_values_in_place(files: tuple[str, ...], tmp_path: Path) -> None:
    """``info`` lists the columns in their order with the replaced type; a read across the row groups and the files, and a sort, read the replaced values."""
    made = _replaced(files, tmp_path, [("replace", "n", '(12 - pl.col("n")).cast(pl.String)')])
    cache = tmp_path / "cache"
    info = answer(TableTask("info", files, str(cache), {}, made).to_dict())["response"]
    assert [(c["name"], c["type"]) for c in info["columns"]] == [("n", "str"), ("x", "f64"), ("s", "str")]
    read = answer(TableTask("read", files, str(cache), {"seq": 1, "rows": [5, 9], "columns": [0, 1]}, made).to_dict())["response"]
    assert read["cells"][0] == ["7", "6", "5", "4"]
    view = {"sort": {"column": "n", "descending": False}, "filters": {}}
    sorted_read = answer(TableTask("read", files, str(cache), {"seq": 2, "rows": [0, 3], "columns": [0, 1], "view": view}, made).to_dict())
    assert sorted_read["response"]["cells"][0] == ["0", "1", "10"]


def test_without_the_replacement_the_table_is_the_files_again(files: tuple[str, ...], tmp_path: Path) -> None:
    """Removing the replacement (the transforms without it) gives the values before it."""
    made = _replaced(files, tmp_path, [("replace", "n", 'pl.col("n") * 2'), ("replace", "n", 'pl.col("n") + 1')])
    assert_frame_equal(table_frame(files, made[:1]).collect(), _scan(files).with_columns(pl.col("n") * 2).collect())
    assert_frame_equal(table_frame(files, ()).collect(), _scan(files).collect())


def test_a_save_writes_the_replaced_values(files: tuple[str, ...], tmp_path: Path) -> None:
    """The file saved has the replaced values, in the column's place."""
    made = _replaced(files, tmp_path, [("replace", "s", 'pl.col("s").fill_null("-")')])
    path = tmp_path / "saved.parquet"
    found = answer(SaveTask(files, made, str(path)).to_dict())
    assert found == {"response": {"rows": 13, "columns": 3}}
    assert_frame_equal(pl.read_parquet(path), _scan(files).with_columns(pl.col("s").fill_null("-")).collect())


@pytest.mark.parametrize(
    ("expr", "ok"),
    [
        ('pl.col("n") > 1', True),
        ('pl.col("s").str.len_chars()', True),
        ('pl.col("n").str.len_chars()', False),
        ('pl.col("n").clip(1, 2, 3)', False),
    ],
    ids=["boolean", "string", "types", "arguments"],
)
def test_the_types_of_a_replacement_are_checked_without_rows(files: tuple[str, ...], expr: str, ok: bool) -> None:
    """The check runs the expression on the types of the columns it reads; a mismatch, or a call polars cannot build, tells polars' message."""
    found = answer(ExpressionCheckTask(files, (), expr, replace=True).to_dict())
    if ok:
        assert found == {"response": {}}
    else:
        assert found["error"].startswith("Types do not match (polars): ")
