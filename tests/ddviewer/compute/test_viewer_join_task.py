"""Tests of a join in the child: reading the joined table, the columns added by keys and by rows, the columns named alike, and the refusals (Issue #560)."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from ddcommon.compute import joinkeys
from ddviewer.compute.tasks import answer
from ddviewer.compute.transforms import table_frame
from ddviewer.shared.tasks import JoinSourceTask, JoinTask
from ddviewer.shared.transforms import (
    JoinedFiles,
    Transform,
    partial_file,
    transform_file,
    work_folder,
)

# The table: 3 files of 5, 4 and 3 rows. ``s`` and ``n`` (Int32) the keys,
# null in a row; ``x`` a value; ``same`` the joined table's ``same`` in
# every row matched, ``differ`` not.
TABLE = pl.DataFrame(
    {
        "s": ["a", "b", "c", None, "a", "b", "d", "e", "c", "a", "z", "b"],
        "n": [1, 1, 2, 2, 2, 3, 1, 9, None, 1, 4, 1],
        "x": [float(i) for i in range(12)],
    },
    schema={"s": pl.String, "n": pl.Int32, "x": pl.Float64},
)
TABLE_ROWS = (5, 4, 3)
# The joined table: 2 files of 4 and 3 rows, keys unique; ``n`` Int64; a
# null key matches no row.
JOINED = pl.DataFrame(
    {
        "n": [1, 2, 3, 4, None, 9, 5],
        "s": ["a", "a", "b", "z", "e", "e", "c"],
        "v": [10.0, 20.0, None, 40.0, 50.0, 90.0, 22.0],
        "label": ["one", "two", "three", "four", "null", "nine", "two c"],
    },
    schema={"n": pl.Int64, "s": pl.String, "v": pl.Float64, "label": pl.String},
)
JOINED_ROWS = (4, 3)


def _write(frame: pl.DataFrame, folder: Path, rows: tuple[int, ...]) -> tuple[str, ...]:
    """Write `frame` as files of `rows` rows in row groups of 2, and return their paths."""
    folder.mkdir(parents=True, exist_ok=True)
    paths, start = [], 0
    for i, n in enumerate(rows):
        path = folder / f"{i}.parquet"
        frame.slice(start, n).write_parquet(path, row_group_size=2)
        paths.append(str(path))
        start += n
    return tuple(paths)


@pytest.fixture
def table(tmp_path: Path) -> tuple[str, ...]:
    """Write the table's files."""
    return _write(TABLE, tmp_path / "table", TABLE_ROWS)


@pytest.fixture
def joined(tmp_path: Path) -> tuple[str, ...]:
    """Write the joined table's files."""
    return _write(JOINED, tmp_path / "joined", JOINED_ROWS)


@pytest.fixture(params=["one", "buckets"])
def buckets(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Merge in one piece (the default), or in `joinkeys.BUCKETS` pieces with `ONE_BUCKET_ROWS` at 0."""
    if request.param == "buckets":
        monkeypatch.setattr(joinkeys, "ONE_BUCKET_ROWS", 0)
    return request.param


def _join(
    table: tuple[str, ...],
    right: tuple[str, ...],
    tmp_path: Path,
    by: str,
    keys: list[tuple[str, str]],
    transforms: tuple[Transform, ...] = (),
) -> tuple[dict, Path]:
    """Run a join task and return the answer and the transform's file."""
    taken = tuple(table_frame(table, transforms).collect_schema().names())
    rows = pl.scan_parquet(list(right)).select(pl.len()).collect().item()
    path = transform_file(tmp_path / "cache", 1)
    task = JoinTask(
        table, transforms, by, tuple({"left": a, "right": b} for a, b in keys), right, rows, taken, str(path)
    )
    return answer(task.to_dict()), path


def _left_join(left: pl.DataFrame, right: pl.DataFrame, keys: list[tuple[str, str]]) -> pl.DataFrame:
    """Return polars' left join of `left` and `right` on `keys` (both cast to Int64 for ``n``), keeping the rows of `left` in order."""

    def key(name: str) -> pl.Expr:
        return pl.col(name).cast(pl.Int64) if name == "n" else pl.col(name)

    marked = right.with_columns(pl.lit("both").alias("__found"))
    return left.join(
        marked,
        left_on=[key(a) for a, _ in keys],
        right_on=[key(b) for _, b in keys],
        how="left",
        maintain_order="left",
        suffix="__right",
    )


@pytest.mark.parametrize(
    "keys",
    [[("n", "n")], [("s", "s"), ("n", "n")]],
    ids=["one key Int32 with Int64", "two keys"],
)
def test_a_join_by_keys_writes_the_values_of_a_left_join(
    table: tuple[str, ...], joined: tuple[str, ...], tmp_path: Path, buckets: str, keys: list[tuple[str, str]]
) -> None:
    """``_joined`` is ``both`` where the keys match and ``left_only`` elsewhere (null keys too), the columns those of polars' left join, in the table's order; the working folder is gone."""
    answered, path = _join(table, joined, tmp_path, "key", keys)

    expected = _left_join(TABLE, JOINED, keys)
    plain = [c for c in JOINED.columns if c not in {b for _, b in keys}]
    names = {"_joined": None} | {(c if c not in TABLE.columns else f"{c}_joined"): c for c in plain}
    matched = int(expected["__found"].is_not_null().sum())
    assert answered == {"response": {"names": names, "skipped": [], "matched": matched}}
    written = pl.read_parquet(path)
    assert written.columns == list(names)
    assert written["_joined"].dtype == pl.String
    assert written["_joined"].to_list() == ["both" if f else "left_only" for f in expected["__found"].to_list()]
    for name, column in names.items():
        if column is not None:
            held = column if column not in TABLE.columns or column in {b for _, b in keys} else f"{column}__right"
            assert written[name].to_list() == expected[held].to_list(), name
    assert not partial_file(path).exists()
    assert not work_folder(path).exists()


def test_the_table_reads_the_columns_of_a_join_by_keys(table: tuple[str, ...], joined: tuple[str, ...], tmp_path: Path) -> None:
    """The table with the join's file has the table's rows with the columns added on their right."""
    answered, path = _join(table, joined, tmp_path, "key", [("n", "n")])
    names = answered["response"]["names"]
    transform = Transform(1, "join", {}, tuple(names), ("n",), str(path), readable=True)
    frame = table_frame(table, (transform,)).collect()
    assert frame.columns == [*TABLE.columns, *names]
    assert frame.height == TABLE.height


def test_a_join_by_rows_reads_the_same_rows_of_the_joined_table(
    table: tuple[str, ...], joined: tuple[str, ...], tmp_path: Path
) -> None:
    """Joined by rows, files and row groups cut elsewhere than the table's, each added column holds the joined table's value of the same row; no file is written."""
    other = _write(JOINED.vstack(JOINED.head(5)), tmp_path / "rows", (5, 7))
    answered, path = _join(table, other, tmp_path, "rows", [])

    names = {"n_joined": "n", "s_joined": "s", "v": "v", "label": "label"}
    assert answered == {"response": {"names": names, "skipped": [], "matched": 12}}
    assert not path.exists()
    transform = Transform(1, "join", {}, tuple(names), (), None, readable=True, joined=JoinedFiles(other, names))
    frame = table_frame(table, (transform,)).collect()
    whole = pl.concat([pl.read_parquet(f) for f in other])
    assert frame.columns == [*TABLE.columns, *names]
    for name, column in names.items():
        assert frame[name].to_list() == whole[column].to_list()


def _with_alike(table: tuple[str, ...], tmp_path: Path, same: list, differ: list, keys: list) -> tuple[str, ...]:
    """Write a joined table of keys ``k`` (one per row of the table: 0, 1, ...) and columns named like the table's."""
    frame = pl.DataFrame({"k": keys, "x": same, "s": differ}, schema={"k": pl.Int64, "x": pl.Float32, "s": pl.String})
    return _write(frame, tmp_path / "alike", (frame.height,))


@pytest.fixture
def keyed(tmp_path: Path) -> tuple[str, ...]:
    """Write the table with a key ``k`` (0 to 11) besides its columns."""
    return _write(TABLE.with_row_index("k").with_columns(pl.col("k").cast(pl.Int64)), tmp_path / "keyed", TABLE_ROWS)


def test_a_column_of_the_same_values_in_the_rows_matched_is_not_added(keyed: tuple[str, ...], tmp_path: Path) -> None:
    """By keys, ``x`` (Float32 against Float64) equal in the rows matched is left out and listed in ``skipped``; ``s`` differing in one row is added as ``s_joined``."""
    keys = [0, 2, 3, 5, 100]
    same = [float(k) for k in keys]
    differ = [TABLE["s"][k] for k in keys[:-2]] + ["other", "q"]
    right = _with_alike(keyed, tmp_path, same, differ, keys)
    answered, path = _join(keyed, right, tmp_path, "key", [("k", "k")])
    assert answered == {"response": {"names": {"_joined": None, "s_joined": "s"}, "skipped": ["x"], "matched": 4}}
    assert pl.read_parquet(path)["s_joined"][5] == "other"


def test_columns_named_alike_are_added_when_no_row_matches(keyed: tuple[str, ...], tmp_path: Path) -> None:
    """By keys with no row matched, a column named alike is added even though no row differs."""
    right = _with_alike(keyed, tmp_path, [1.0], ["a"], [100])
    answered, _ = _join(keyed, right, tmp_path, "key", [("k", "k")])
    assert answered["response"]["names"] == {"_joined": None, "x_joined": "x", "s_joined": "s"}
    assert answered["response"]["matched"] == 0


def test_a_join_by_keys_with_every_column_alike_adds_joined_only(keyed: tuple[str, ...], tmp_path: Path) -> None:
    """By keys, when every column is left out, ``_joined`` alone is added, under ``_joined_2`` when ``_joined`` is taken."""
    frame = pl.DataFrame({"k": [1, 2], "x": [1.0, 2.0]})
    right = _write(frame, tmp_path / "same", (2,))
    renamed = _write(
        TABLE.with_row_index("k").with_columns(pl.col("k").cast(pl.Int64), pl.lit("t").alias("_joined")),
        tmp_path / "taken",
        TABLE_ROWS,
    )
    answered, path = _join(renamed, right, tmp_path, "key", [("k", "k")])
    assert answered == {"response": {"names": {"_joined_2": None}, "skipped": ["x"], "matched": 2}}
    assert pl.read_parquet(path).columns == ["_joined_2"]


def test_a_join_by_rows_compares_every_row(table: tuple[str, ...], tmp_path: Path) -> None:
    """By rows, ``x`` equal in every row (nulls alike) is left out; one with a row differing is added as ``x_joined``."""
    same = _write(TABLE.select("x", pl.col("s").alias("t")), tmp_path / "same", (12,))
    answered, _ = _join(table, same, tmp_path, "rows", [])
    assert answered == {"response": {"names": {"t": "t"}, "skipped": ["x"], "matched": 12}}
    changed = TABLE.select("x").with_columns(pl.when(pl.int_range(12) == 11).then(-1.0).otherwise(pl.col("x")).alias("x"))
    differ = _write(changed, tmp_path / "differ", (12,))
    answered, _ = _join(table, differ, tmp_path, "rows", [])
    assert answered["response"]["names"] == {"x_joined": "x"}


def test_a_join_by_rows_with_nothing_to_add_is_refused(table: tuple[str, ...], tmp_path: Path) -> None:
    """By rows, a joined table whose every column is the table's with the same values is refused."""
    right = _write(TABLE.select("s", "x"), tmp_path / "same", (12,))
    answered, _ = _join(table, right, tmp_path, "rows", [])
    assert answered == {
        "error": "No column to add: every column of the joined table is in the table with the same values."
    }


def test_nested_columns_named_alike_are_added_without_a_comparison(tmp_path: Path) -> None:
    """A List column named like the table's is added renamed, not compared."""
    frame = pl.DataFrame({"k": [1, 2], "l": [[1], [2]]})
    table = _write(frame, tmp_path / "t", (2,))
    right = _write(frame, tmp_path / "r", (2,))
    answered, _ = _join(table, right, tmp_path, "key", [("k", "k")])
    assert answered["response"]["names"] == {"_joined": None, "l_joined": "l"}


def test_the_join_of_a_readable_column_is_compared_with_the_table_with_transforms(
    table: tuple[str, ...], joined: tuple[str, ...], tmp_path: Path
) -> None:
    """A column of the joined table named like a column a transform added is compared with that column."""
    added = tmp_path / "added.parquet"
    TABLE.select(pl.col("x").alias("v")).write_parquet(added)
    transform = Transform(1, "expression", {"name": "v", "expr": "x"}, ("v",), ("x",), str(added))
    answered, _ = _join(table, joined, tmp_path, "key", [("n", "n")], (transform,))
    assert "v_joined" in answered["response"]["names"]


@pytest.mark.parametrize(
    ("keys", "message"),
    [
        ([("n", "b")], "Key types do not match: n (Int32) and b (Binary)."),
        ([("s", "l")], '"l" cannot be a key (List(Int64)).'),
    ],
    ids=["types", "nested"],
)
def test_keys_of_no_common_type_or_nested_are_refused(
    table: tuple[str, ...], tmp_path: Path, keys: list[tuple[str, str]], message: str
) -> None:
    """A pair of no common type, or a nested key, is refused; nothing is left."""
    right = _write(pl.DataFrame({"s": ["a"], "l": [[1]], "b": [b"1"]}), tmp_path / "r", (1,))
    answered, path = _join(table, right, tmp_path, "key", keys)
    assert answered == {"error": message}
    assert not path.exists()
    assert not work_folder(path).exists()


def test_duplicate_keys_are_refused_alike_in_one_piece_and_in_buckets(
    table: tuple[str, ...], tmp_path: Path, buckets: str
) -> None:
    """A joined table whose rows hold the same keys is refused with the sets and the first 5 of them; a set with a null is not counted."""
    pairs = [("c", 1), ("a", 2), ("b", 1), ("a", 1), ("d", 5), ("b", 3)]
    rows = [*pairs, *pairs, ("a", None), ("a", None)]
    right = _write(
        pl.DataFrame({"s": [s for s, _ in rows], "n": [n for _, n in rows]}, schema={"s": pl.String, "n": pl.Int64}),
        tmp_path / "dup",
        (len(rows),),
    )
    answered, path = _join(table, right, tmp_path, "key", [("s", "s"), ("n", "n")])
    assert answered == {
        "error": "Keys are duplicated in the joined table: 6 sets (e.g. (a, 1), (a, 2), (b, 1), (b, 3), (c, 1))"
    }
    assert not path.exists()
    assert not work_folder(path).exists()


def test_a_join_that_fails_is_told_and_leaves_nothing(table: tuple[str, ...], tmp_path: Path) -> None:
    """A joined table file that cannot be read is told as ``Could not join: ...``; no file is left."""
    broken = tmp_path / "broken.parquet"
    broken.write_bytes(b"not parquet")
    path = transform_file(tmp_path / "cache", 1)
    task = JoinTask(table, (), "key", ({"left": "n", "right": "n"},), (str(broken),), 1, tuple(TABLE.columns), str(path))
    answered = answer(task.to_dict())
    assert answered["error"].startswith("Could not join: ")
    assert not path.exists()
    assert not partial_file(path).exists()


def test_the_joined_table_is_read_with_its_rows_and_types(joined: tuple[str, ...], tmp_path: Path) -> None:
    """The joined table's rows and its columns' names and types, written as the table's."""
    answered = answer(JoinSourceTask(joined, str(tmp_path)).to_dict())
    assert answered == {
        "response": {
            "rows": 7,
            "columns": [
                {"name": "n", "type": "i64"},
                {"name": "s", "type": "str"},
                {"name": "v", "type": "f64"},
                {"name": "label", "type": "str"},
            ],
        }
    }


def test_a_joined_table_that_cannot_be_read_is_told(tmp_path: Path) -> None:
    """Files that are no Parquet are told as ``Could not read the joined table: ...``."""
    broken = tmp_path / "broken.parquet"
    broken.write_bytes(b"not parquet")
    answered = answer(JoinSourceTask((str(broken),), str(tmp_path)).to_dict())
    assert answered["error"].startswith("Could not read the joined table: ")
