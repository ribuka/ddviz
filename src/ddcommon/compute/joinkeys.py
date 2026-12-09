"""The keys of a join by keys: the pieces a joined table is split in, and the sets of key values more than one of its rows hold.

A joined table of up to `ONE_BUCKET_ROWS` rows is merged, and its duplicate
keys found, in one piece; a larger one in `BUCKETS` pieces split on disk by
the hash of its keys (`hash_pieces`), so that a set of key values lies in
one piece only. ddviz's join (`ddviz.compute.join`, and its dry run,
`ddviz.compute.joinsummary`) and the Viewer's (`ddviewer.compute.join`)
count the keys alike.
"""

from __future__ import annotations

import shutil
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import polars as pl

# Examples of duplicate keys a refusal shows.
DUPLICATE_EXAMPLES = 5
# A joined table of up to this many rows is merged, and its duplicate keys
# found, in one piece; a larger one in `BUCKETS` pieces by the hash of its
# keys. On 100M rows joined with 1M-10M, one piece was faster and used less
# memory than 16; on 100M with 100M, one piece does not fit 8 GiB.
ONE_BUCKET_ROWS = 10_000_000
BUCKETS = 16
# The count of a key in the check of duplicates, and the piece of a key,
# named apart from the keys (`free_column`).
_COUNT = "__ddviz_count"
_BUCKET = "__ddviz_bucket"


def bucket_count(rows: int) -> int:
    """Return the pieces a table of `rows` rows is merged and counted in: 1 up to `ONE_BUCKET_ROWS` rows, else `BUCKETS`."""
    return 1 if rows <= ONE_BUCKET_ROWS else BUCKETS


def free_column(name: str, taken: set[str]) -> str:
    """Return `name`, or it with underscores before, until no column of `taken` has it."""
    while name in taken:
        name = "_" + name
    return name


def _text(row: tuple) -> str:
    """Return a key's values as a refusal shows them: a value alone, or ``(a, b)``."""
    if len(row) == 1:
        return str(row[0])
    return "(" + ", ".join(str(v) for v in row) + ")"


def _duplicates(right: pl.LazyFrame, keys: list[str]) -> tuple[int, list[tuple]]:
    """Return the sets of key values more than one row of `right` holds, and the first of them, counted in memory."""
    count = free_column(_COUNT, set(keys))
    found = (
        right.group_by(keys)
        .agg(pl.len().alias(count))
        .filter(pl.col(count) > 1)
        .select(keys)
        .sort(keys)
        .collect()
    )
    return found.height, found.head(DUPLICATE_EXAMPLES).rows()


@contextmanager
def hash_pieces(frame: pl.LazyFrame, keys: list[str], buckets: int, work: Path) -> Generator[list[list[Path]]]:
    """Split the rows of `frame` on disk by the hash of their `keys` into `buckets` pieces, and yield the files of each piece.

    One streaming sink writes the pieces; a set of key values lies in one
    piece only. The pieces are removed when the context ends.

    Parameters
    ----------
    frame : polars.LazyFrame
        The rows to split.
    keys : list of str
        The columns whose values decide the piece of a row.
    buckets : int
        The pieces.
    work : pathlib.Path
        Directory for the pieces, removed at the end.

    Yields
    ------
    list of list of pathlib.Path
        The files of each piece holding rows.
    """
    bucket = free_column(_BUCKET, set(frame.collect_schema().names()))
    try:
        frame.with_columns(
            (pl.struct(keys).hash(seed=0) % buckets).alias(bucket)
        ).sink_parquet(
            pl.PartitionBy(work, key=bucket, include_key=False), engine="streaming"
        )
        # A piece may be written as several files in its directory
        # (``<bucket>=<n>/``): it is read with all of them.
        pieces: dict[Path, list[Path]] = {}
        for file in sorted(work.rglob("*.parquet")):
            pieces.setdefault(file.parent, []).append(file)
        yield list(pieces.values())
    finally:
        shutil.rmtree(work, ignore_errors=True)


def duplicate_keys(
    right: pl.LazyFrame, keys: list[str], buckets: int, work: Path
) -> tuple[int, list[str]]:
    """Return the sets of key values more than one row of the joined table holds, and the first of them.

    A set with a null is left out: it matches no row. With several
    `buckets`, the keys are split on disk by their hash with one streaming
    sink, and each piece is counted in memory: on 100M rows, counting at
    once took 6.28 GiB for Int64 keys and over 9 GiB for String keys, and in
    16 pieces 1.12 GiB and 1.69 GiB. A set lies in one piece only, so the
    first sets of all are among the first of each piece.

    Parameters
    ----------
    right : polars.LazyFrame
        The joined table's keys.
    keys : list of str
        The keys.
    buckets : int
        The pieces the keys are counted in.
    work : pathlib.Path
        Directory for the pieces, removed before returning; unused with one
        bucket.

    Returns
    -------
    count : int
        The sets held by several rows.
    examples : list of str
        The first `DUPLICATE_EXAMPLES` of them, in ascending order (`_text`).
    """
    right = right.select(keys).drop_nulls()
    if buckets == 1:
        count, first = _duplicates(right, keys)
        return count, [_text(r) for r in first]
    count, first = 0, []
    with hash_pieces(right, keys, buckets, work) as pieces:
        for files in pieces:
            found, rows = _duplicates(pl.scan_parquet(files), keys)
            count += found
            first += rows
    examples = pl.DataFrame(first, schema=right.collect_schema(), orient="row").sort(keys)
    return count, [_text(r) for r in examples.head(DUPLICATE_EXAMPLES).rows()]
