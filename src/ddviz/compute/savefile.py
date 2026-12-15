"""Write a file of rows to save, a chunk after another (`write_rows`): the rows of a plot (`ddviz.compute.tasks.plotdata`) or of a join (`ddviz.compute.joinrows`).

The rows are read a chunk after another, so that only a chunk's values or
two are held at once: a chunk ends where its values reach its budget,
measured before they are read (`_cut`). A CSV cuts and appends each chunk
and reports it written; a chunk with nested or binary values, which a CSV
cannot hold, is written in `JSON_PIECES` pieces of its rows, each turned
into texts only while it is written (`_csv_value`). A Parquet file cuts
every chunk first, keeping their rows alone, then streams them to a sink
(`ddviz.compute.chunksink`), which writes one while the next is read, so
that its chunks take half the budget; its row groups are kept within the
rows of the fewest of a chunk (`_row_group_rows`), and it reports each
chunk the sink receives. A caller that has the bytes of every row of the
file already cuts them alike (`cut_rows`) and writes its tables of the
chunks (`write_cut_tables`).
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

import numpy as np
import polars as pl

from ddviz.compute.chunksink import PARQUET_ROW_GROUP_ROWS, sink_chunks, write_chunks

# Name of the row index column of a file, unless a column has it
# (`index_name`).
INDEX_NAME = "index"
# Bytes of values a chunk of a CSV holds at most (`_cut`), and its rows at
# most; a chunk of a Parquet file holds half of each.
CHUNK_BYTES = 512 * 2**20
MAX_CHUNK_ROWS = 10_000_000
# Bytes counted for each value besides those of texts, binaries and nested
# values (`value_bytes`): a number, or the offset of a text or a list.
VALUE_BYTES = 8
# Pieces of its rows a chunk of a CSV with nested or binary values is
# written in (`_csv_value`): their texts, as JSON, take about 3 times the
# bytes of the values, so a chunk turned into texts at once would hold them
# all; 6 million rows of lists of 10 floats (526 MiB) peaked 1.6 GiB above
# the chunk at once, 0.24 GiB in 16 pieces.
JSON_PIECES = 16

# Reads a chunk of the rows (`write_rows`): given the chunk of the rows'
# frame and whether to measure, the table to write, or with `measure` the
# bytes of its values of variable size, one column for each such column
# (none when there are none).
ReadChunk = Callable[[pl.DataFrame, bool], pl.DataFrame]


def numbered(base: str, taken: Iterable[str]) -> str:
    """Return `base`, or ``<base>_2``, ``<base>_3``, ... when a column of `taken` has it: the name of a column a file to save adds."""
    taken = set(taken)
    name, n = base, 1
    while name in taken:
        n += 1
        name = f"{base}_{n}"
    return name


def index_name(columns: list[str]) -> str:
    """Return the name of the row index column of a file of `columns`: ``index``, or ``index_2``, ... when a column has it."""
    return numbered(INDEX_NAME, columns)


def value_bytes(value: pl.Expr, dtype: pl.DataType) -> pl.Expr | None:
    """Return the bytes of each value of a column besides `VALUE_BYTES`, or None for a type of fixed size.

    A text or binary value takes its bytes. A nested value counts its items
    as values themselves, down to their texts: a list (or an array) takes
    `VALUE_BYTES` and the bytes besides of each item, a struct those of
    each field.
    """
    if dtype == pl.String:
        size = value.str.len_bytes()
    elif dtype == pl.Binary:
        size = value.bin.size()
    elif isinstance(dtype, pl.Array):
        return value_bytes(value.arr.to_list(), pl.List(dtype.inner))
    elif isinstance(dtype, pl.List):
        size = value.list.len().cast(pl.UInt64) * VALUE_BYTES
        inner = value_bytes(pl.element(), dtype.inner)
        if inner is not None:
            size = size + value.list.eval(inner).list.sum()
    elif isinstance(dtype, pl.Struct):
        fields = [
            value_bytes(value.struct.field(f.name), f.dtype) for f in dtype.fields
        ]
        parts = [f for f in fields if f is not None]
        extra = VALUE_BYTES * (len(dtype.fields) - 1)
        if not parts and extra <= 0:
            return None
        size = pl.sum_horizontal(pl.lit(extra, dtype=pl.UInt64), *parts)
    else:
        return None
    return size.cast(pl.UInt64).fill_null(0)


def _has_binary(dtype: pl.DataType) -> bool:
    """Return whether a type is binary, or a list, an array or a struct with binary values inside."""
    if dtype == pl.Binary:
        return True
    if isinstance(dtype, (pl.List, pl.Array)):
        return _has_binary(dtype.inner)
    if isinstance(dtype, pl.Struct):
        return any(_has_binary(f.dtype) for f in dtype.fields)
    return False


def _binary_as_hex(value: pl.Expr, dtype: pl.DataType) -> pl.Expr:
    """Return the values with their binaries, outside or inside nested values, as lowercase hexadecimal texts.

    An array becomes a list; a part without binaries is left as it is, and a
    null struct stays null.
    """
    if not _has_binary(dtype):
        return value
    if dtype == pl.Binary:
        return value.bin.encode("hex")
    if isinstance(dtype, pl.Array):
        return _binary_as_hex(value.arr.to_list(), pl.List(dtype.inner))
    if isinstance(dtype, pl.List):
        return value.list.eval(_binary_as_hex(pl.element(), dtype.inner))
    fields = [
        _binary_as_hex(value.struct.field(f.name), f.dtype).alias(f.name)
        for f in dtype.fields
    ]
    return pl.when(value.is_not_null()).then(pl.struct(fields))


def _csv_value(name: str, dtype: pl.DataType) -> pl.Expr | None:
    """Return the texts a CSV holds for the values of a nested, binary or duration column, or None for a column of another type.

    A binary value is its lowercase hexadecimal text (`_binary_as_hex`); a
    list, an array or a struct is its JSON, as polars encodes a struct,
    with its binaries as those texts (polars cannot encode a binary inside).
    A duration is its ISO 8601 text (``PT2.5S``, ``-P1DT1H1M1.001S``):
    polars writes no duration to a CSV. A null value stays null: an empty
    cell.
    """
    if isinstance(dtype, pl.Duration):
        return pl.col(name).dt.to_string().alias(name)
    if not (dtype == pl.Binary or isinstance(dtype, (pl.List, pl.Array, pl.Struct))):
        return None
    value = _binary_as_hex(pl.col(name), dtype)
    if isinstance(dtype, pl.Struct):
        value = value.struct.json_encode()
    elif dtype != pl.Binary:
        # A list in a struct of a field, the struct's `{"v":` and `}` cut off.
        value = pl.struct(value.alias("v")).struct.json_encode().str.slice(5).str.head(-1)
    return pl.when(pl.col(name).is_not_null()).then(value).alias(name)


def _cut(
    chunk: pl.DataFrame,
    bytes_of: Callable[[pl.DataFrame], pl.Series | None],
    fixed: int,
    budget: int,
) -> tuple[int, np.ndarray | None]:
    """Return how many rows of `chunk`, from the first, a chunk takes: as many as `budget` bytes hold, at least one.

    `fixed` is the bytes of every row; `bytes_of` returns the bytes of the
    values of variable size of each row, or None when there are none. The
    bytes of each row taken come too, or None when every row has `fixed`.
    """
    sizes = bytes_of(chunk)
    if sizes is None:
        return max(1, min(len(chunk), budget // fixed)), None
    rows = (sizes + fixed).cast(pl.Int64)
    taken = _taken(rows.cum_sum().to_numpy(), 0, budget, len(chunk))
    return taken, rows[:taken].to_numpy()


def _taken(ends: np.ndarray, start: int, budget: int, max_rows: int) -> int:
    """Return how many rows from `start` a chunk takes: as many as `budget` bytes hold, `max_rows` at most, at least one.

    `ends` is the running sum of the bytes of each row; rows are left from
    `start` on.
    """
    held = int(ends[start - 1]) if start else 0
    fits = int(np.searchsorted(ends, held + budget, side="right")) - start
    return max(1, min(fits, max_rows, len(ends) - start))


def cut_rows(sizes: np.ndarray, budget: int, max_rows: int) -> list[int]:
    """Return the rows of each chunk of rows of known bytes, in order, cut as a chunk of `write_rows` is (`_cut`).

    Parameters
    ----------
    sizes : numpy.ndarray
        The bytes of each row, counted as `write_rows` counts them.
    budget : int
        The bytes a chunk holds at most, but for a chunk of one row.
    max_rows : int
        The rows a chunk holds at most.

    Returns
    -------
    list of int
        The rows of each chunk: at least one chunk, of no row when there
        are none.
    """
    ends = np.cumsum(sizes, dtype=np.int64)
    chunks: list[int] = []
    start = 0
    while start < len(ends):
        chunks.append(_taken(ends, start, budget, max_rows))
        start += chunks[-1]
    return chunks or [0]


def _across(before: np.ndarray, after: np.ndarray, rows: int, budget: int) -> int:
    """Return the most rows, at most `rows`, that every run of as many rows from the end of a chunk into the next holds within `budget` bytes.

    `before` and `after` are the bytes of each row of the two chunks, from
    the end of the one (at least `rows` rows) and from the start of the
    other. The rows found are at least 1, and within 1/1024 of the most.
    """
    tail = before[len(before) - (rows - 1) :] if rows > 1 else before[:0]
    near = np.concatenate([tail, after[: rows - 1]])
    sums = np.concatenate([[0], np.cumsum(near)])
    t = len(tail)

    def fits(m: int) -> bool:
        """Return whether every run of `m` rows across the end of the chunk holds within the budget."""
        # Runs ending after the first row of the next chunk and starting
        # before it: sums[e] - sums[e - m] for t < e < t + m.
        last = min(t + m - 1, len(near))
        if last <= t:
            return True
        return int((sums[t + 1 : last + 1] - sums[t + 1 - m : last + 1 - m]).max()) <= budget

    if fits(rows):
        return rows
    lo, hi = 1, rows
    while hi - lo > max(1, hi >> 10):
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if fits(mid) else (lo, mid)
    return lo


def _row_group_rows(sizes: list[int], most: int) -> int | None:
    """Return the rows of a row group of a Parquet file of chunks of `sizes` rows, or None for a row group for each chunk.

    Every chunk but the last holds at least the fewest rows of them (those
    of the only chunk when there is one; 1 when it has none), so that many
    rows of a chunk are within its budget, as are those of the last chunk.
    `most` keeps the rows of a row group across two chunks within the
    budget too (`_across`), and within `PARQUET_ROW_GROUP_ROWS`. When row
    groups of these rows would be more than twice as many as the chunks or
    as row groups of `PARQUET_ROW_GROUP_ROWS` rows (rows far larger than
    the others make a chunk of few rows), None.
    """
    rows = min(most, max(1, min(sizes[:-1] or sizes)))
    return _unless_many(rows, sum(sizes), len(sizes))


def _unless_many(rows: int, total: int, chunks: int) -> int | None:
    """Return `rows`, the rows of a row group of a Parquet file of `total` rows in `chunks` chunks, or None when its row groups would be more than twice as many as the chunks or as row groups of `PARQUET_ROW_GROUP_ROWS` rows."""
    least = max(chunks, -(-total // PARQUET_ROW_GROUP_ROWS))
    return rows if -(-total // rows) <= 2 * least else None


def chunk_budget(file_format: str) -> tuple[int, int]:
    """Return the bytes and the rows a chunk of a file of `file_format` holds at most.

    A Parquet file's chunks take half of those of a CSV: its sink makes
    the next chunk while it writes one (`_write_parquet`).
    """
    if file_format == "csv":
        return CHUNK_BYTES, MAX_CHUNK_ROWS
    return CHUNK_BYTES // 2, MAX_CHUNK_ROWS // 2


class _Chunks:
    """The chunks of the rows of a file, cut within a budget of bytes (`_cut`), and their tables."""

    def __init__(self, rows: pl.LazyFrame, total: int, fixed: int, read: ReadChunk) -> None:
        self.rows = rows
        self.total = total
        self.fixed = fixed
        self.read = read
        # Whether no column has values of variable size, once a chunk found it.
        self.fixed_only = False

    def bytes_of(self, chunk: pl.DataFrame) -> pl.Series | None:
        """Return the bytes of the values of variable size of the rows of `chunk`, or None without such values."""
        if self.fixed_only:
            return None
        lengths = self.read(chunk, True)
        if lengths.width == 0:
            self.fixed_only = True
            return None
        return lengths.sum_horizontal()

    def cuts(self, budget: int, max_rows: int) -> Iterator[tuple[pl.DataFrame, np.ndarray | None]]:
        """Yield the rows of each chunk of the file, in order: at least one chunk, of no row when there are none.

        The bytes of each row of the chunk come too, or None when every
        row has `fixed` (`_cut`). Only the rows a chunk can take are read:
        every row has `fixed` bytes at least, so no more than
        `budget // fixed` rows fit.
        """
        start = 0
        rows = min(max_rows, max(1, budget // self.fixed))
        while True:
            chunk = self.rows.slice(start, rows).collect()
            held = None
            if len(chunk):
                taken, held = _cut(chunk, self.bytes_of, self.fixed, budget)
                chunk = chunk[:taken]
            start += len(chunk)
            yield chunk, held
            del chunk, held
            if start >= self.total:
                return

    def tables(self, chunks: Iterable[pl.DataFrame]) -> Iterator[pl.DataFrame]:
        """Yield the table of the rows of each chunk."""
        for chunk in chunks:
            table = self.read(chunk, False)
            # Only the chunk handed on is held while the next is made.
            del chunk
            yield table
            del table


def _write_csv(chunks: _Chunks, path: Path, received: Callable[[int], None]) -> None:
    """Write the chunks as a CSV, reporting the rows written after each."""
    cut = (chunk for chunk, _ in chunks.cuts(*chunk_budget("csv")))
    _write_csv_tables(chunks.tables(cut), path, received)


def _write_csv_tables(
    tables: Iterable[pl.DataFrame], path: Path, received: Callable[[int], None]
) -> None:
    """Write tables of the same columns one after another as a CSV, reporting none written before the first and the rows written after each."""
    received(0)
    done = 0
    # The texts of the nested and binary columns, found from the first
    # table: every table has its types.
    texts: list[pl.Expr] | None = None
    with path.open("wb") as csv:
        for i, table in enumerate(tables):
            if texts is None:
                texts = [
                    e for c, d in table.schema.items() if (e := _csv_value(c, d)) is not None
                ]
            if texts and table.height:
                # Only a piece's texts are held at once.
                pieces = table.iter_slices(-(-table.height // JSON_PIECES))
            else:
                pieces = iter([table])
            for j, piece in enumerate(pieces):
                first = i == 0 and j == 0
                piece.with_columns(texts).write_csv(
                    csv, include_bom=first, include_header=first
                )
                del piece
            done += table.height
            received(done)


def _write_parquet(
    chunks: _Chunks, path: Path, cut: Callable[[int], None], received: Callable[[int], None]
) -> None:
    """Write the chunks as a Parquet file, reporting the rows cut into chunks, then the rows the sink received.

    The sink makes the next chunk while it writes one: half the bytes and
    rows keep the two within those of a CSV chunk. Every chunk is cut
    first, its rows alone kept, so that the rows of a row group are known
    before it is written (`_row_group_rows`); the bytes of the rows of a
    chunk are kept only until the next is cut, to keep a row group across
    the two within the budget (`_across`).
    """
    budget, max_rows = chunk_budget("parquet")

    def cuts() -> Iterator[tuple[int, np.ndarray | None]]:
        """Yield the rows of each chunk and their bytes, the chunk's rows let go before the next is cut, reporting the rows cut."""
        done = 0
        cut(done)
        for chunk, held in chunks.cuts(budget, max_rows):
            rows = len(chunk)
            del chunk
            done += rows
            cut(done)
            yield rows, held

    sizes, group = _row_groups(cuts(), budget)
    starts = itertools.accumulate(sizes[:-1], initial=0)
    tables = chunks.tables(
        chunks.rows.slice(start, rows).collect()
        for start, rows in zip(starts, sizes, strict=True)
    )
    _write_parquet_tables(tables, path, group, chunks.total, received)


def _row_groups(
    cuts: Iterable[tuple[int, np.ndarray | None]], budget: int
) -> tuple[list[int], int | None]:
    """Return the rows of each chunk of a Parquet file and the rows of its row groups (`_row_group_rows`).

    `cuts` gives the rows of each chunk, in order, with the bytes of each
    row, or None when every row has the same bytes; the bytes of a chunk
    are kept only until the next one comes, to keep a row group across the
    two within `budget` (`_across`).
    """
    sizes: list[int] = []
    most = PARQUET_ROW_GROUP_ROWS
    before = None
    for rows, held in cuts:
        if sizes:
            # The chunk before is not the last one.
            most = min(most, sizes[-1])
            if before is not None and held is not None:
                most = _across(before, held, most, budget)
        sizes.append(rows)
        before = None if held is None else held[-PARQUET_ROW_GROUP_ROWS:]
        del held
    return sizes, _row_group_rows(sizes, most)


def _write_parquet_tables(
    tables: Iterable[pl.DataFrame],
    path: Path,
    group: int | None,
    total: int,
    received: Callable[[int], None],
) -> None:
    """Write tables of the same columns, `total` rows, one after another as a Parquet file, reporting none received before the first, then the rows the sink received.

    The row groups have `group` rows (`sink_chunks`), or are the tables
    when it is None (`write_chunks`).
    """
    received(0)
    if group is None:
        write_chunks(tables, path, received)
    else:
        sink_chunks(tables, path, group, received)
    received(total)


def write_rows(
    rows: pl.LazyFrame,
    total: int,
    fixed: int,
    read: ReadChunk,
    path: Path,
    file_format: str,
    cut: Callable[[int], None],
    received: Callable[[int], None],
) -> None:
    """Write the rows of a file to save, a chunk after another.

    A CSV holds a nested value (a list, an array or a struct) as its JSON,
    and a binary value, outside or inside, as its lowercase hexadecimal
    text; a null value is an empty cell, and a NaN or an infinity inside a
    nested value is null in its JSON. A Parquet file holds the values with
    their types.

    Parameters
    ----------
    rows : polars.LazyFrame
        What tells the rows of the file apart, in their order: a chunk of
        it is what `read` reads.
    total : int
        The rows of `rows`.
    fixed : int
        The bytes every row takes besides its values of variable size
        (`VALUE_BYTES` a value).
    read : callable
        Reads a chunk of the rows (`ReadChunk`).
    path : pathlib.Path
        The file to write.
    file_format : str
        ``"csv"`` or ``"parquet"``.
    cut : callable
        For a Parquet file, called with 0 and then the rows cut into chunks
        after each, all of them cut before any is written.
    received : callable
        Called with 0 before the first row is written, then with the rows
        written so far (for a Parquet file, those the sink received), and
        with `total` at the end of a Parquet file.
    """
    chunks = _Chunks(rows, total, fixed, read)
    if file_format == "csv":
        _write_csv(chunks, path, received)
    else:
        _write_parquet(chunks, path, cut, received)


def write_tables(
    tables: Iterable[pl.DataFrame],
    chunks: int,
    total: int,
    most: int | None,
    path: Path,
    file_format: str,
    received: Callable[[int], None],
) -> None:
    """Write tables of the rows of a file to save, already cut into chunks, one after another.

    The values are written as `write_rows` writes them. A row group of a
    Parquet file holds as many rows as the budget of a chunk
    (`chunk_budget`) holds of its largest row, `PARQUET_ROW_GROUP_ROWS` at
    most; when they would be too many (`_unless_many`), or the largest row
    is unknown, a row group for each table instead.

    Parameters
    ----------
    tables : iterable of polars.DataFrame
        The tables, each within the budget of a chunk of a CSV; at least
        one.
    chunks : int
        The tables.
    total : int
        Their rows.
    most : int or None
        The bytes of the largest row, counted as `write_rows` counts them;
        None when unknown.
    path : pathlib.Path
        The file to write.
    file_format : str
        ``"csv"`` or ``"parquet"``.
    received : callable
        Called as `write_rows` calls it.
    """
    if file_format == "csv":
        _write_csv_tables(tables, path, received)
        return
    if most is None:
        _write_parquet_tables(tables, path, None, total, received)
        return
    budget, _ = chunk_budget(file_format)
    rows = max(1, min(PARQUET_ROW_GROUP_ROWS, budget // max(1, most)))
    _write_parquet_tables(tables, path, _unless_many(rows, total, chunks), total, received)


def write_cut_tables(
    tables: Iterable[pl.DataFrame],
    chunks: list[int],
    sizes: np.ndarray,
    path: Path,
    file_format: str,
    received: Callable[[int], None],
) -> None:
    """Write tables of the rows of a file to save, cut into chunks by the bytes of each row (`cut_rows`), one after another.

    The values are written as `write_rows` writes them, and the row groups
    of a Parquet file are found from the bytes of each row as it finds
    them (`_row_group_rows`).

    Parameters
    ----------
    tables : iterable of polars.DataFrame
        The table of each chunk.
    chunks : list of int
        The rows of each chunk (`cut_rows`).
    sizes : numpy.ndarray
        The bytes of each row of the file, counted as `write_rows` counts
        them.
    path : pathlib.Path
        The file to write.
    file_format : str
        ``"csv"`` or ``"parquet"``.
    received : callable
        Called as `write_rows` calls it.
    """
    if file_format == "csv":
        _write_csv_tables(tables, path, received)
        return
    budget, _ = chunk_budget(file_format)
    starts = itertools.accumulate(chunks[:-1], initial=0)
    cuts = (
        (rows, sizes[start : start + rows]) for start, rows in zip(starts, chunks, strict=True)
    )
    _, group = _row_groups(cuts, budget)
    _write_parquet_tables(tables, path, group, sum(chunks), received)
