"""Tests of reading columns not in the column cache over every row of an input (`ddviz.compute.rowscan`)."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from ddviz.compute import rowscan
from ddviz.compute.rowscan import SourceScans, scan_source
from ddviz.compute.tasks.columns import run_schema
from ddviz.shared.cache import SCHEMA
from ddviz.shared.manifest import read_manifest
from ddviz.shared.tasks import SourceFiles


def _source(tmp_path: Path, files: dict[str, pl.DataFrame], columns: list[str]) -> SourceFiles:
    """Write frames as the files of an input, in order, and return them as its source files, `columns` read as their input's types and ``file`` as the file's name."""
    paths = []
    for name, frame in files.items():
        path = tmp_path / name
        frame.write_parquet(path)
        paths.append(str(path))
    schema_dir = tmp_path / "schema"
    schema_dir.mkdir()
    run_schema(paths, schema_dir, lambda _: None)
    found = read_manifest(schema_dir)
    dtypes = {c["name"]: c["dtype"] for c in found["columns"]}
    return SourceFiles(
        paths,
        found["rows"],
        str(schema_dir / SCHEMA),
        {c: dtypes[c] for c in columns} | {"file": "String"},
        {"file": "filename"},
    )


def test_files_of_the_same_types_are_read_with_one_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Files after one another whose columns read have the same types share a scan, whatever their other columns and the order of their columns; every row keeps its file's values, a column a file lacks is null, and one of another type is cast."""
    files = {
        "f1.parquet": pl.DataFrame({"a": [1, 2], "b": ["p", "q"], "w": [0.5, 1.5]}),
        "f2.parquet": pl.DataFrame({"a": [3, 4, 5], "b": ["r", "s", "t"], "w": ["x", "y", "z"]}),
        "f2b.parquet": pl.DataFrame({"b": ["s2"], "a": [9]}),
        "f3.parquet": pl.DataFrame({"a": pl.Series([6], dtype=pl.Int32), "b": ["u"]}),
        # No column read: the values are literals, one for each of its rows.
        "f4.parquet": pl.DataFrame({"z": [7.0, 8.0]}),
    }
    source = _source(tmp_path, files, ["a", "b"])
    scans: list[list[str]] = []
    scan = pl.scan_parquet

    def counted(paths: list[str], **kwargs: object) -> pl.LazyFrame:
        """Record the files of a scan of more than the schema of one."""
        if isinstance(paths, list):
            scans.append([Path(p).stem for p in paths])
        return scan(paths, **kwargs)

    monkeypatch.setattr(rowscan.pl, "scan_parquet", counted)
    found = scan_source(source, ["a", "b", "file"]).collect()
    monkeypatch.undo()
    assert scans == [["f1", "f2", "f2b"], ["f3"], ["f4"]]
    assert found.schema == pl.Schema({"a": pl.Int64, "b": pl.String, "file": pl.String})
    assert found["a"].to_list() == [1, 2, 3, 4, 5, 9, 6, None, None]
    assert found["b"].to_list() == ["p", "q", "r", "s", "t", "s2", "u", None, None]
    assert found["file"].to_list() == ["f1"] * 2 + ["f2"] * 3 + ["f2b", "f3"] + ["f4"] * 2


def test_frames_of_other_columns_from_kept_scans_read_their_values_without_a_new_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Frames of other columns made from the same kept scans read the values of their own columns, files grouped by the types of those columns; a run of files scanned before is not scanned again, nor is a file's schema read again (Issue #670)."""
    files = {
        "f1.parquet": pl.DataFrame({"a": [1, 2], "b": ["p", "q"], "c": [0.5, 1.5]}),
        "f2.parquet": pl.DataFrame({"a": pl.Series([3], dtype=pl.Int32), "b": ["r"], "c": [2.5]}),
    }
    source = _source(tmp_path, files, ["a", "b", "c"])
    scans = SourceScans()
    made: list[object] = []
    scan = pl.scan_parquet

    def counted(paths: object, **kwargs: object) -> pl.LazyFrame:
        """Record every scan, of a schema or of rows."""
        made.append(paths)
        return scan(paths, **kwargs)

    monkeypatch.setattr(rowscan.pl, "scan_parquet", counted)
    reads = [
        (["b", "c"], {"b": ["p", "q", "r"], "c": [0.5, 1.5, 2.5]}),
        (["a", "file"], {"a": [1, 2, 3], "file": ["f1", "f1", "f2"]}),
        (["c", "b"], {"c": [0.5, 1.5, 2.5], "b": ["p", "q", "r"]}),
        (["a"], {"a": [1, 2, 3]}),
    ]
    counts = []
    for columns, expected in reads:
        assert scan_source(source, columns, scans).collect().to_dict(as_series=False) == expected
        counts.append(len(made))
    # The first read reads the schemas of both files and scans them
    # together; the read of a (Int64, then Int32) scans them as two runs,
    # once each; the later reads scan nothing.
    assert counts == [3, 5, 5, 5]
