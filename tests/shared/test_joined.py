"""What tells a join apart from another (`ddviz.shared.joined`)."""

from __future__ import annotations

from ddviz.shared.joined import join_id


def test_a_join_id_changes_with_what_it_depends_on() -> None:
    """The id of a join changes with its kind, the joined table, its files, its keys and their types, and the paths as given."""
    keys = [{"left": "a", "right": "b", "left_dtype": "Int64", "right_dtype": "Int32"}]
    files = {"x.parquet": {"size": 1, "mtime_ns": 2}}
    paths = ["c:\\in", "c:\\t"]
    orders = [["a.parquet"], ["x.parquet"]]
    base = join_id("key", "c:\\t", files, keys, [], paths, orders)
    assert base == join_id("key", "c:\\t", files, keys, [], paths, orders)
    assert base != join_id("rows", "c:\\t", files, [], [], paths, orders)
    assert base != join_id("key", "c:\\u", files, keys, [], paths, orders)
    changed = {"x.parquet": {"size": 1, "mtime_ns": 3}}
    assert base != join_id("key", "c:\\t", changed, keys, [], paths, orders)
    retyped = [{**keys[0], "right_dtype": "Int64"}]
    assert base != join_id("key", "c:\\t", files, retyped, [], paths, orders)
    spelled = ["c:\\x\\..\\in", "c:\\t"]
    assert base != join_id("key", "c:\\t", files, keys, [], spelled, orders)
    by_rows = join_id("rows", "c:\\t", files, [], [1, 2], paths, orders)
    assert by_rows != join_id("rows", "c:\\t", files, [], [2, 1], paths, orders)


def test_a_join_id_changes_with_the_order_of_either_table() -> None:
    """Either table read in another order makes another join; the same order, the same (Issue #590).

    A join by keys holds row numbers of the joined table, and a join by
    rows cuts the joined table by the rows of the input's files before.
    """
    files = {"x.parquet": {"size": 1, "mtime_ns": 2}, "y.parquet": {"size": 3, "mtime_ns": 4}}
    paths = ["c:\\in", "c:\\t"]
    left, right = ["a.parquet", "b.parquet"], ["x.parquet", "y.parquet"]
    for kind in ("key", "rows"):
        base = join_id(kind, "c:\\t", files, [], [1, 2], paths, [left, right])
        assert base == join_id(kind, "c:\\t", files, [], [1, 2], paths, [left, right])
        assert base != join_id(kind, "c:\\t", files, [], [1, 2], paths, [left[::-1], right])
        assert base != join_id(kind, "c:\\t", files, [], [1, 2], paths, [left, right[::-1]])
