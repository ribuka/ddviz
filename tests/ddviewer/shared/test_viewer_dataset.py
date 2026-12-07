"""Tests of the dataset a Viewer opens: whether it can be opened, its files and its name."""

from __future__ import annotations

from pathlib import Path

import polars as pl

from ddviewer.shared.dataset import dataset_files, dataset_label, open_problem


def test_a_missing_path_cannot_be_opened(tmp_path: Path) -> None:
    """A path that does not exist is named in ddviz's words."""
    missing = str(tmp_path / "nope.parquet")
    assert open_problem(missing) == f'"{missing}" was not found.'


def test_a_folder_without_parquet_cannot_be_opened(tmp_path: Path) -> None:
    """A folder whose files and subfolders hold no Parquet file to read is named with its subfolders."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "notes.txt").write_text("", encoding="utf-8")
    (tmp_path / "_SUCCESS").write_text("", encoding="utf-8")
    assert open_problem(str(tmp_path)) == f'No .parquet files in "{tmp_path}" or its subfolders.'


def test_a_folder_with_parquet_only_in_a_subfolder_can_be_opened(hive_folder: Path) -> None:
    """The subfolders are looked in, as the folder is read with them."""
    assert open_problem(str(hive_folder)) is None


def test_a_file_can_be_opened_whatever_its_name(tmp_path: Path) -> None:
    """A file is not checked further: the table tells when it cannot be read."""
    path = tmp_path / "data.bin"
    path.write_bytes(b"")
    assert open_problem(str(path)) is None


def test_a_folder_reads_its_subfolders_in_natural_order_without_hidden_files(hive_folder: Path) -> None:
    """The files of the partitions, as absolute paths; hidden folders and ``_`` files are left out."""
    assert dataset_files(str(hive_folder)) == [
        str((hive_folder / "year=2024" / "part-0.parquet").resolve()),
        str((hive_folder / "year=2025" / "month=10" / "part-0.parquet").resolve()),
    ]


def test_natural_order_puts_2_before_10(tmp_path: Path) -> None:
    """Numbers in names compare by value."""
    for name in ("p10.parquet", "p2.parquet", "P1.parquet"):
        pl.DataFrame({"n": [1]}).write_parquet(tmp_path / name)
    assert [Path(f).name for f in dataset_files(str(tmp_path))] == ["P1.parquet", "p2.parquet", "p10.parquet"]


def test_a_file_is_its_only_file(table_file: Path) -> None:
    """A file is read alone, by its absolute path."""
    assert dataset_files(str(table_file)) == [str(table_file.resolve())]


def test_the_label_is_the_name_of_the_file_or_folder(table_file: Path, hive_folder: Path) -> None:
    """The window's title names the file or the folder, non-ASCII names too."""
    named = table_file.with_name("データ 表.parquet")
    table_file.rename(named)
    assert dataset_label(str(named)) == "データ 表.parquet"
    assert dataset_label(str(hive_folder)) == "hive"
