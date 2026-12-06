"""The flags of duplicates in the child: whether another row of every source file holds the same values of the columns chosen (`ddviz.compute.duplicateflags`, Issue #538)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

from ddviz.compute.duplicateflags import WORK, run_duplicate_flag
from ddviz.shared.manifest import read_manifest
from ddviz.shared.tasks import DuplicateFlagTask

NAN = float("nan")
AT = datetime(2026, 12, 7, 9, 30, tzinfo=UTC)
LATER = datetime(2026, 12, 8, 9, 30, tzinfo=UTC)

#: The rows of the 3 source files: Int64, Float64 with null, NaN, 0.0 and
#: -0.0, String with null, Datetime. Rows of one file repeat those of
#: another (`(1, 0.0, "a", AT)` in files 0 and 1, `(3, NaN, ...)` in files 0
#: and 2), and the floats differ only by the sign of 0 or by NaN.
FILES = [
    pl.DataFrame(
        {
            "i": [1, 2, 3, 4],
            "f": [0.0, None, NAN, 1.5],
            "s": ["a", "b", None, "c"],
            "t": [AT, AT, LATER, None],
        },
        schema={"i": pl.Int64, "f": pl.Float64, "s": pl.String, "t": pl.Datetime("us")},
    ),
    pl.DataFrame(
        {
            "i": [1, 2, 5],
            "f": [-0.0, None, 2.5],
            "s": ["a", "x", "c"],
            "t": [AT, AT, None],
        },
        schema={"i": pl.Int64, "f": pl.Float64, "s": pl.String, "t": pl.Datetime("us")},
    ),
    pl.DataFrame(
        {
            "i": [3, 6, 4, 7, 6],
            "f": [NAN, 0.0, 1.5, None, 0.0],
            "s": [None, "d", "c", None, "e"],
            "t": [LATER, LATER, None, AT, LATER],
        },
        schema={"i": pl.Int64, "f": pl.Float64, "s": pl.String, "t": pl.Datetime("us")},
    ),
]
LABELS = ["duplicated", "unique"]


def _parts(tmp_path: Path, files: list[pl.DataFrame]) -> dict[str, list[str]]:
    """Write a part per column and source file, as the column cache holds them."""
    found: dict[str, list[str]] = {}
    for i, frame in enumerate(files):
        for column in frame.columns:
            path = tmp_path / "cache" / f"{column}{i}.parquet"
            path.parent.mkdir(exist_ok=True)
            frame.select(column).write_parquet(path)
            found.setdefault(column, []).append(str(path))
    return found


def _run(tmp_path: Path, files: list[pl.DataFrame], columns: list[str], labels: list[str]) -> tuple[list[str], Path]:
    """Run the task over the columns chosen; return the parts written and the task's directory."""
    sources = _parts(tmp_path, files)
    parts = [str(tmp_path / "flag" / f"dup{i}.parquet") for i in range(len(files))]
    out = tmp_path / "task"
    out.mkdir()
    task = DuplicateFlagTask({c: sources[c] for c in columns}, "dup", labels, parts, [f.height for f in files])
    run_duplicate_flag(task, out, lambda _message: None)
    return parts, out


def _expected(files: list[pl.DataFrame], columns: list[str], labels: list[str]) -> list[str]:
    """Return the values of every row by polars' ``is_duplicated`` over the files one after another."""
    flagged = pl.concat(files).select(pl.struct(columns).is_duplicated())[:, 0].to_list()
    return [labels[0] if f else labels[1] for f in flagged]


@pytest.mark.parametrize("columns", [["i"], ["f"], ["s"], ["t"], ["i", "s"], ["f", "s"], ["i", "f", "t"], ["t", "s", "f"]])
def test_the_parts_hold_is_duplicated_over_every_file(tmp_path: Path, columns: list[str]) -> None:
    """Each part holds the values `is_duplicated` gives over the files one after another, rows of other files compared alike."""
    parts, _ = _run(tmp_path, FILES, columns, LABELS)
    written = [pl.read_parquet(p) for p in parts]
    assert [w.height for w in written] == [f.height for f in FILES]
    assert all(w.schema == pl.Schema({"dup": pl.String}) for w in written)
    assert pl.concat(written)["dup"].to_list() == _expected(FILES, columns, LABELS)


def test_null_nan_and_negative_zero_are_compared_as_polars_helpers_does(tmp_path: Path) -> None:
    """Null equals null, NaN equals NaN and 0.0 equals -0.0: the floats alone flag those rows duplicated."""
    parts, _ = _run(tmp_path, FILES, ["f"], LABELS)
    values = pl.concat([pl.read_parquet(p) for p in parts])["dup"].to_list()
    # f: 0.0, None, NaN, 1.5 | -0.0, None, 2.5 | NaN, 0.0, 1.5, None, 0.0
    assert values == [
        "duplicated", "duplicated", "duplicated", "duplicated",
        "duplicated", "duplicated", "unique",
        "duplicated", "duplicated", "duplicated", "duplicated", "duplicated",
    ]  # fmt: skip


def test_the_example_of_the_issue_across_two_files(tmp_path: Path) -> None:
    """``(1, mon), (2, mon), (1, mon), (3, tue), (2, tue), (1, wed)`` give duplicated, unique, duplicated, unique, unique, unique, the 2nd and 3rd rows in other files."""
    files = [
        pl.DataFrame({"id": [1, 2], "day": ["mon", "mon"]}),
        pl.DataFrame({"id": [1, 3, 2, 1], "day": ["mon", "tue", "tue", "wed"]}),
    ]
    parts, _ = _run(tmp_path, files, ["id", "day"], LABELS)
    values = pl.concat([pl.read_parquet(p) for p in parts])["dup"].to_list()
    assert values == ["duplicated", "unique", "duplicated", "unique", "unique", "unique"]


def test_the_values_given_are_written(tmp_path: Path) -> None:
    """The values given take the place of the defaults, non-ASCII text included."""
    labels = ["重複 ✓", "一意"]
    parts, _ = _run(tmp_path, FILES, ["i"], labels)
    values = pl.concat([pl.read_parquet(p) for p in parts])["dup"].to_list()
    assert values == _expected(FILES, ["i"], labels)
    assert set(values) == set(labels)


def test_no_row_is_null_and_the_manifest_counts_every_row(tmp_path: Path) -> None:
    """No value is null; the manifest's ``nonnull`` is the rows of each part."""
    parts, out = _run(tmp_path, FILES, ["s"], LABELS)
    assert sum(pl.read_parquet(p)["dup"].null_count() for p in parts) == 0
    manifest = read_manifest(out)
    assert manifest["kind"] == "duplicate_flag"
    assert manifest["nonnull"] == {p: f.height for p, f in zip(parts, FILES, strict=True)}


def test_the_files_of_the_flagging_are_removed(tmp_path: Path) -> None:
    """Nothing of ``duplicates/`` is left in the task's directory."""
    _, out = _run(tmp_path, FILES, ["i", "s"], LABELS)
    assert not (out / WORK).exists()


def test_a_column_named_like_the_mark_is_compared(tmp_path: Path) -> None:
    """A column named as the mark of duplicates is chosen as any other: the mark takes another name."""
    files = [pl.DataFrame({"__ddviz_duplicated": [True, False, True]})]
    parts, _ = _run(tmp_path, files, ["__ddviz_duplicated"], LABELS)
    assert pl.read_parquet(parts[0])["dup"].to_list() == ["duplicated", "unique", "duplicated"]


def test_a_file_with_no_rows_gets_an_empty_part(tmp_path: Path) -> None:
    """A source file of no rows gets a part of no rows; the rows of the others are compared alike."""
    files = [pl.DataFrame({"i": [1, 2]}), pl.DataFrame({"i": []}, schema={"i": pl.Int64}), pl.DataFrame({"i": [2]})]
    parts, _ = _run(tmp_path, files, ["i"], LABELS)
    assert [pl.read_parquet(p)["dup"].to_list() for p in parts] == [["unique", "duplicated"], [], ["duplicated"]]
