"""Tests of a transform's record: as the page lists it, its files, and the key of the table (`ddviewer.shared.transforms`)."""

from __future__ import annotations

from pathlib import Path

from ddviewer.shared.transforms import (
    JoinedFiles,
    Transform,
    cache_key,
    partial_file,
    transform_file,
)


def test_a_transform_is_listed_with_its_definition() -> None:
    """``{"id", "kind", "columns"}`` and its definition's keys."""
    made = Transform(3, "expression", {"name": "m", "expr": 'pl.col("n")'}, ("m",), ("n",), "C:/c/transforms/3.parquet")
    assert made.listed() == {"id": 3, "kind": "expression", "columns": ["m"], "name": "m", "expr": 'pl.col("n")'}


def test_a_transform_s_files_are_in_the_cache_folder(tmp_path: Path) -> None:
    """``transforms/<id>.parquet``, written first as ``<id>.parquet.part``."""
    path = transform_file(tmp_path, 4)
    assert path == tmp_path / "transforms" / "4.parquet"
    assert partial_file(path) == tmp_path / "transforms" / "4.parquet.part"


def test_the_cache_key_changes_with_the_files(tmp_path: Path) -> None:
    """A file written again (another size or time) gives another key."""
    data = tmp_path / "a.parquet"
    data.write_bytes(b"1")
    first = cache_key([str(data)], ())
    data.write_bytes(b"22")
    assert cache_key([str(data)], ()) != first


def test_the_cache_key_of_a_join_by_rows_changes_with_the_joined_table_s_files(tmp_path: Path) -> None:
    """A join by rows has no file of its own: a joined table's file written again, or other names, give another key."""
    data, joined = tmp_path / "a.parquet", tmp_path / "j.parquet"
    data.write_bytes(b"1")
    joined.write_bytes(b"1")

    def key(names: dict[str, str]) -> str:
        by_rows = Transform(1, "join", {"path": str(joined), "by": "rows", "keys": []}, tuple(names), (), None, True, JoinedFiles((str(joined),), names))
        return cache_key([str(data)], (by_rows,))

    first = key({"v": "v"})
    assert key({"v": "v"}) == first
    assert key({"v_joined": "v"}) != first
    joined.write_bytes(b"22")
    assert key({"v": "v"}) != first
