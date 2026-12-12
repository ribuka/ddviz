"""Tests of writing a plot's file a batch of its columns after another (`ddviz.compute.batchwrite`)."""

from __future__ import annotations

import io
import itertools
from datetime import datetime
from pathlib import Path

import numpy as np
import polars as pl
import pyarrow.parquet as pq
import pytest
from polars.testing import assert_frame_equal

from ddviz.compute import batchwrite, savefile
from ddviz.compute.batchwrite import BATCHES, batch_plan
from ddviz.compute.tasks.columns import run_schema
from ddviz.compute.tasks.plot import run_plot
from ddviz.compute.tasks.plotdata import run_plot_data
from ddviz.server.derive import box_selection, selection_spec
from ddviz.shared.cache import SCHEMA
from ddviz.shared.joined import MAP_COLUMN
from ddviz.shared.manifest import PlotManifest, read_manifest
from ddviz.shared.scatter import ONE_BAND, Filter, ScatterSpec
from ddviz.shared.tasks import JoinedFiles, PlotDataTask, SourceFiles, every_row_spec

# Rows of the input, in 3 files of a folder.
N = 300
FILE_ROWS = 100
# Rows of the joined table of a join by keys.
RIGHT_ROWS = 40
# The columns of the column cache, of the folder, and of the join.
CACHED = ["x", "y", "t", "level", "text", "items", "blob"]
FROM_FILES = ["n", "label", "nested", "bin2", "source", "filename"]
JOINED = ["name", "w", "_joined"]


def _cache_frame() -> pl.DataFrame:
    """Return the columns of the column cache: a float x with null, NaN and infinities, a datetime t apart by nanoseconds, a categorical level, texts, lists and binaries."""
    rng = np.random.default_rng(3)
    i = np.arange(N)
    x = np.round(rng.normal(size=N), 1)
    x[::29] = np.nan
    x[5::31] = np.inf
    x[7::37] = -np.inf
    at = datetime.fromisoformat("2026-01-02T03:04:05")
    return pl.DataFrame(
        {
            "x": pl.Series(x).set(pl.Series(i % 41 == 3), None),
            "y": rng.normal(size=N),
            "t": pl.Series([at] * N, dtype=pl.Datetime("ns"))
            + pl.Series((i * 7919) % 50, dtype=pl.Duration("ns")),
            "level": [None if k % 17 == 0 else f"L{k % 12}" for k in range(N)],
            "text": ["s" * (k % 9) for k in range(N)],
            "items": [None if k % 13 == 0 else [f"a{j}" for j in range(k % 4)] for k in range(N)],
            "blob": [bytes([k % 256]) * (k % 3) for k in range(N)],
        }
    ).with_columns(pl.when(pl.int_range(pl.len()) % 23 == 1).then(None).otherwise(pl.col("t")).alias("t"))


def _folder(tmp_path: Path) -> list[Path]:
    """Write the folder's 3 files: n is Int32 then Int64 and lacking in the last, label lacks in the second."""
    folder = tmp_path / "folder"
    folder.mkdir()
    paths = []
    for f in range(N // FILE_ROWS):
        k = np.arange(f * FILE_ROWS, (f + 1) * FILE_ROWS)
        part = pl.DataFrame(
            {
                "n": k,
                "label": [f"label{v % 5}" for v in k],
                "nested": [{"a": int(v), "b": f"b{v % 4}"} for v in k],
                "bin2": [bytes([v % 7]) for v in k],
            }
        )
        if f == 0:
            part = part.with_columns(pl.col("n").cast(pl.Int32))
        elif f == 1:
            part = part.drop("label")
        else:
            part = part.drop("n")
        paths.append(folder / f"part-{f}.parquet")
        part.write_parquet(paths[-1], row_group_size=30)
    return paths


def _schema(tmp_path: Path, name: str, paths: list[Path]) -> tuple[dict, Path]:
    """Return the manifest and the schema file of files read as one input."""
    out = tmp_path / f"schema-{name}"
    out.mkdir()
    run_schema([str(p) for p in paths], out, lambda _: None)
    return read_manifest(out), out / SCHEMA


def _source(tmp_path: Path, join: str) -> SourceFiles:
    """Return the folder's files, joined by keys (some rows of none) or by rows to a table of name and w, w in the joined table's column cache."""
    paths = _folder(tmp_path)
    manifest, schema = _schema(tmp_path, "left", paths)
    dtypes = {c["name"]: c["dtype"] for c in manifest["columns"]}
    right_rows = RIGHT_ROWS if join == "keys" else N
    right = tmp_path / "right.parquet"
    pl.DataFrame(
        {
            "name": [f"name{r}-" + "z" * (r % 11) for r in range(right_rows)],
            "w": np.arange(right_rows) * 0.5,
        }
    ).write_parquet(right, row_group_size=16)
    maps = []
    if join == "keys":
        rows = [None if k % 5 == 0 else (k * 7) % RIGHT_ROWS for k in range(N)]
        path = tmp_path / "map.parquet"
        pl.DataFrame({MAP_COLUMN: pl.Series(rows, dtype=pl.UInt64)}).write_parquet(path)
        maps = [str(path)]
    found, right_schema = _schema(tmp_path, "right", [right])
    right_types = {c["name"]: c["dtype"] for c in found["columns"]}
    joined = JoinedFiles(
        {"name": "name", "w": "w", "_joined": None},
        maps,
        {"w": [str(right)]},
        SourceFiles([str(right)], found["rows"], str(right_schema), {"name": right_types["name"]}, {}),
    )
    return SourceFiles(
        [str(p) for p in paths],
        manifest["rows"],
        str(schema),
        {c: dtypes[c] for c in FROM_FILES},
        {"source": "source", "filename": "filename"},
        joined,
    )


def _spec(cache: Path, x: str, drawn: tuple[str, ...] = ("x", "y", "t", "level")) -> ScatterSpec:
    """Return a spec drawing `x` (or the empty band) and y of the cache's file, whose columns `drawn` it reads."""
    files = {c: [str(cache)] for c in drawn}
    if x == ONE_BAND:
        files[ONE_BAND] = []
    return ScatterSpec(
        files=files,
        x=[x],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=300,
        height=200,
        hover=["y"],
        categorical=[c for c in (x,) if c in ("level", ONE_BAND)],
    )


def _drawn(tmp_path: Path, spec: ScatterSpec, rows: str) -> ScatterSpec:
    """Return the spec of a drawn result, or of a box selecting its rows of y above -0.5 for ``"selected"``."""
    result = tmp_path / "plot"
    result.mkdir()
    run_plot(spec, result, lambda _: None)
    manifest = PlotManifest.read(result)
    if rows != "selected":
        return manifest.spec
    box = box_selection(manifest, 0, (-1e300, 1e300), (-0.5, 1e300))
    return selection_spec(manifest, box)


def _write(task: PlotDataTask, out: Path) -> Path:
    """Write a task's file into `out` and return it."""
    out.mkdir()
    run_plot_data(task, out, lambda _: None)
    assert sorted(p.name for p in out.iterdir()) == ["data." + task.file_format, "manifest.json"]
    return out / read_manifest(out)["file"]


@pytest.mark.parametrize("join", ["keys", "rows"])
@pytest.mark.parametrize("rows", ["drawn", "filtered", "selected"])
@pytest.mark.parametrize("file_format", ["csv", "parquet"])
@pytest.mark.parametrize("x", ["t", "level", "x", ONE_BAND])
def test_batches_write_the_file_rows_do(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, x: str, file_format: str, rows: str, join: str
) -> None:
    """A file written a batch of its columns after another is the file written a chunk of its rows after another.

    Columns of the column cache, of a folder's files (cast, lacking, added)
    and of a join, of texts, nested values and binaries, in the order of a
    datetime X, a categorical X or a float X with rows of no value, or in
    row order; several batches of each and several chunks.
    """
    cache = tmp_path / "cache.parquet"
    _cache_frame().write_parquet(cache, row_group_size=50)
    source = _source(tmp_path, join)
    spec = _drawn(tmp_path, _spec(cache, x), rows)
    # The columns of each origin among those of the others.
    columns = [*CACHED[:3], JOINED[1], *FROM_FILES[:2], *CACHED[3:], *FROM_FILES[2:], JOINED[0], JOINED[2]]
    parts = {c: [str(cache)] for c in CACHED}
    task = PlotDataTask(file_format, rows, columns, parts, source, "token", spec)
    monkeypatch.setattr(savefile, "CHUNK_BYTES", 16 * 2**10)
    assert batch_plan(task) is None
    by_rows = _write(task, tmp_path / "rows")

    monkeypatch.setattr(batchwrite, "BATCH_MIN_BYTES", 0)
    plan = batch_plan(task)
    assert plan is not None
    # Batches of a column or two of 8 bytes a row, a longer column alone:
    # the plan kept, made for batches of any column.
    monkeypatch.setattr("ddviz.compute.tasks.plotdata.batch_plan", lambda _: plan)
    monkeypatch.setattr(batchwrite, "BATCH_BYTES", 2.5 * plan.size("x"))
    batches: list[list[str]] = []
    chunks: list[list[int]] = []
    split, cut = batchwrite._batches, batchwrite.cut_rows
    monkeypatch.setattr(batchwrite, "_batches", lambda *a: batches.extend(split(*a)) or split(*a))
    monkeypatch.setattr(batchwrite, "cut_rows", lambda *a: chunks.append(cut(*a)) or chunks[-1])
    by_batches = _write(task, tmp_path / "batches")
    assert list(itertools.chain(*batches)) == [c for c in columns if c in CACHED] + [
        c for c in columns if c in FROM_FILES
    ] + [c for c in columns if c in JOINED]
    assert len(batches) >= 9
    assert max(len(b) for b in batches) > 1
    assert len(chunks[0]) > 1

    if file_format == "csv":
        assert by_batches.read_bytes() == by_rows.read_bytes()
        saved = pl.read_csv(io.BytesIO(by_rows.read_bytes()), infer_schema=False)
    else:
        saved = pl.read_parquet(by_rows)
        assert_frame_equal(pl.read_parquet(by_batches), saved)
    assert saved.columns == ["index", *columns]
    assert 0 < saved.height <= N


@pytest.mark.parametrize("file_format", ["csv", "parquet"])
def test_chunks_and_row_groups_of_batches_are_within_the_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, file_format: str
) -> None:
    """The chunks of a file written a batch after another, and the row groups of a Parquet one, hold the budget of a chunk, long texts gathered at the end."""
    n = 400
    frame = pl.DataFrame(
        {
            "x": np.arange(n, dtype=np.float64),
            "y": np.ones(n),
            "s": ["a" * (1 if i < 300 else 2_000) for i in range(n)],
        }
    )
    path = tmp_path / "long.parquet"
    frame.write_parquet(path)
    spec = _drawn(tmp_path, _spec(path, "x", ("x", "y")), "filtered")
    columns = ["x", "y", "s"]
    source = SourceFiles([str(path)], [n], "", {}, {})
    task = PlotDataTask(
        file_format, "filtered", columns, {c: [str(path)] for c in columns}, source, "token", spec
    )
    monkeypatch.setattr(batchwrite, "BATCH_MIN_BYTES", 0)
    budget = 32 * 2**10
    monkeypatch.setattr(savefile, "CHUNK_BYTES", budget)
    messages: list[dict] = []
    out = tmp_path / "out"
    out.mkdir()
    run_plot_data(task, out, messages.append)
    file = out / read_manifest(out)["file"]
    each = [4 * savefile.VALUE_BYTES + len(s) for s in frame["s"]]
    most, _ = savefile.chunk_budget(file_format)
    if file_format == "csv":
        done = [m["done"] for m in messages if m["step"] == "write"]
        groups = [b - a for a, b in itertools.pairwise(done)]
    else:
        meta = pq.ParquetFile(file).metadata
        groups = [meta.row_group(i).num_rows for i in range(meta.num_row_groups)]
    starts = itertools.accumulate(groups[:-1], initial=0)
    held = [sum(each[a : a + rows]) for a, rows in zip(starts, groups, strict=True)]
    assert sum(groups) == n
    assert len(groups) > 3
    assert all(h <= most or rows == 1 for h, rows in zip(held, groups, strict=True))


@pytest.mark.parametrize("filters", [[], [Filter("x", range=[10.0, 189.0])]])
def test_the_whole_table_is_written_in_row_order_by_batches_and_by_chunks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, filters: list[Filter]
) -> None:
    """A spec of no plot (the whole table, `every_row_spec`) writes the rows its filter keeps, or every row, in row order, by chunks and by batches alike (Issue #634)."""
    n = 250
    frame = pl.DataFrame({"x": np.arange(n, dtype=np.float64)[::-1], "s": [f"s{i % 7}" * (i % 5) for i in range(n)]})
    path = tmp_path / "table.parquet"
    frame.write_parquet(path, row_group_size=40)
    columns = ["x", "s"]
    spec = every_row_spec(filters, {f.column: [str(path)] for f in filters})
    source = SourceFiles([str(path)], [n], "", {}, {})
    task = PlotDataTask("parquet", "filtered", columns, {c: [str(path)] for c in columns}, source, "token", spec)
    monkeypatch.setattr(savefile, "CHUNK_BYTES", 2 * 2**10)
    assert batch_plan(task) is None
    by_rows = pl.read_parquet(_write(task, tmp_path / "rows"))
    monkeypatch.setattr(batchwrite, "BATCH_MIN_BYTES", 0)
    assert batch_plan(task) is not None
    by_batches = pl.read_parquet(_write(task, tmp_path / "batches"))

    # x runs from 249 down to 0: the filter keeps rows 60 to 239.
    kept = range(60, 240) if filters else range(n)
    expected = frame[list(kept)].select(pl.Series("index", list(kept), dtype=pl.UInt32), *columns)
    assert_frame_equal(by_rows, expected)
    assert_frame_equal(by_batches, expected)


@pytest.mark.parametrize("file_format", ["csv", "parquet"])
def test_progress_says_the_step_of_a_file_written_a_batch_after_another(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, file_format: str
) -> None:
    """Every progress message says its step, in order: ``rows``, ``batches``, counting the batches written from 0 to all, then ``write``, counting the rows from 0 to all."""
    n = 400
    frame = pl.DataFrame({"x": np.arange(n, dtype=np.float64), "y": np.ones(n), "s": ["abc"] * n})
    path = tmp_path / "three.parquet"
    frame.write_parquet(path)
    spec = _drawn(tmp_path, _spec(path, "x", ("x", "y")), "filtered")
    columns = ["x", "y", "s"]
    source = SourceFiles([str(path)], [n], "", {}, {})
    task = PlotDataTask(
        file_format, "filtered", columns, {c: [str(path)] for c in columns}, source, "token", spec
    )
    monkeypatch.setattr(batchwrite, "BATCH_MIN_BYTES", 0)
    # A batch for each column: each holds 400 values of 8 bytes, and 3 bytes
    # more of texts, within 5,000 bytes; two do not.
    monkeypatch.setattr(batchwrite, "BATCH_BYTES", 5_000)
    messages: list[dict] = []
    out = tmp_path / "out"
    out.mkdir()
    run_plot_data(task, out, messages.append)
    assert [s for s, _ in itertools.groupby(m["step"] for m in messages)] == ["rows", "batches", "write"]
    assert all(("done" in m) == ("total" in m) == (m["step"] != "rows") for m in messages)
    batches = [(m["done"], m["total"]) for m in messages if m["step"] == "batches"]
    assert batches == [(0, 3), (1, 3), (2, 3), (3, 3)]
    written = [(m["done"], m["total"]) for m in messages if m["step"] == "write"]
    assert written[0] == (0, n)
    assert written[-1] == (n, n)


def _plan_task(tmp_path: Path, right_rows: int, columns: tuple[str, ...] = ("x", "name")) -> PlotDataTask:
    """Return a task of 1,000 rows of `columns` of x (cache), a text of 4 bytes read through a join by keys to a table of `right_rows` rows, and `_joined` (not converted)."""
    n = 1_000
    path = tmp_path / "left.parquet"
    pl.DataFrame({"x": np.arange(n, dtype=np.float64), "y": np.ones(n)}).write_parquet(path)
    right = tmp_path / f"right-{right_rows}.parquet"
    pl.DataFrame({"name": ["abcd"] * right_rows}).write_parquet(right)
    found, schema = _schema(tmp_path, f"right-{right_rows}", [right])
    maps = tmp_path / f"map-{right_rows}.parquet"
    pl.DataFrame({MAP_COLUMN: pl.Series(range(n), dtype=pl.UInt64)}).write_parquet(maps)
    joined = JoinedFiles(
        {"name": "name", "_joined": None},
        [str(maps)],
        {},
        SourceFiles([str(right)], found["rows"], str(schema), {"name": "String"}, {}),
    )
    source = SourceFiles([str(path)], [n], "", {}, {}, joined)
    spec = _spec(path, "x", ("x", "y"))
    return PlotDataTask("csv", "filtered", list(columns), {"x": [str(path)]}, source, "token", spec)


def test_a_plan_is_made_only_for_columns_within_a_batch_and_large_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file is written a batch after another only when every column's rows (those of the joined table for a column of it) are within a batch, and its values are large enough."""
    task = _plan_task(tmp_path, 1_000)
    # 1,000 rows of x (8 bytes each) and of name (8 + 4 bytes): 20,000 bytes.
    monkeypatch.setattr(batchwrite, "BATCH_BYTES", 12_000)
    monkeypatch.setattr(batchwrite, "BATCH_MIN_BYTES", 20_000)
    plan = batch_plan(task)
    assert plan is not None
    assert plan.bytes == {"x": 8.0, "name": 12.0}
    assert plan.rows == {"x": 1_000, "name": 1_000}

    # The values fall short.
    monkeypatch.setattr(batchwrite, "BATCH_MIN_BYTES", 20_001)
    assert batch_plan(task) is None
    monkeypatch.setattr(batchwrite, "BATCH_MIN_BYTES", 20_000)
    # A column beyond a batch.
    monkeypatch.setattr(batchwrite, "BATCH_BYTES", 11_999)
    assert batch_plan(task) is None
    monkeypatch.setattr(batchwrite, "BATCH_BYTES", 12_000)
    # The joined table's rows take the column beyond a batch: 1,001 rows
    # of 12 bytes.
    assert batch_plan(_plan_task(tmp_path, 1_001)) is None


def test_joined_is_counted_on_the_rows_of_the_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`_joined`, made from the map a row of the input each, is counted on the input's rows, not on those of the joined table."""
    # 1,000 rows of x and of _joined (8 + 4 bytes): 20,000 bytes.
    monkeypatch.setattr(batchwrite, "BATCH_BYTES", 12_000)
    monkeypatch.setattr(batchwrite, "BATCH_MIN_BYTES", 20_000)
    for right_rows in (2_000, 10):
        plan = batch_plan(_plan_task(tmp_path, right_rows, ("x", "_joined")))
        assert plan is not None
        assert plan.rows == {"x": 1_000, "_joined": 1_000}
    # Within a batch only on the input's rows: 10 rows of the joined table
    # would take it within 11,999 bytes.
    monkeypatch.setattr(batchwrite, "BATCH_BYTES", 11_999)
    alone = tmp_path / "alone"
    alone.mkdir()
    assert batch_plan(_plan_task(alone, 10, ("_joined",))) is None


def _cleanup_task(tmp_path: Path) -> PlotDataTask:
    """Return a task of 3 columns of the cache, written a batch of one column after another."""
    n = 200
    path = tmp_path / "plain.parquet"
    pl.DataFrame(
        {"x": np.arange(n, dtype=np.float64), "y": np.ones(n), "s": ["v"] * n}
    ).write_parquet(path)
    columns = ["x", "y", "s"]
    spec = _spec(path, "x", ("x", "y"))
    source = SourceFiles([str(path)], [n], "", {}, {})
    return PlotDataTask(
        "parquet", "filtered", columns, {c: [str(path)] for c in columns}, source, "token", spec
    )


def test_batches_are_removed_once_written_or_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The batches' folder is gone once the file is written, and when reading the second batch fails, whose error comes out as it is."""
    task = _cleanup_task(tmp_path)
    monkeypatch.setattr(batchwrite, "BATCH_MIN_BYTES", 0)
    # A batch of each column: s takes 9 bytes a row.
    monkeypatch.setattr(batchwrite, "BATCH_BYTES", 9 * 200)
    written = _write(task, tmp_path / "written")
    assert pl.read_parquet(written).height == 200
    assert not (written.parent / BATCHES).exists()

    gathered = batchwrite._gathered
    calls = []

    def failing(frame: pl.LazyFrame, order: pl.Series) -> pl.DataFrame:
        calls.append(order)
        if len(calls) == 2:
            raise RuntimeError("broken batch")
        return gathered(frame, order)

    monkeypatch.setattr(batchwrite, "_gathered", failing)
    out = tmp_path / "failed"
    out.mkdir()
    with pytest.raises(RuntimeError, match="broken batch"):
        run_plot_data(task, out, lambda _: None)
    assert len(calls) == 2
    assert list(out.iterdir()) == []


def test_too_little_free_space_refuses_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Batches that would not fit in the free space of the task's drive write nothing: the manifest says why, in GB of 10^9 bytes."""
    task = _cleanup_task(tmp_path)
    usage = batchwrite.shutil.disk_usage(tmp_path)
    monkeypatch.setattr(
        batchwrite.shutil, "disk_usage", lambda _: usage._replace(free=12_345_678_901)
    )
    # 200 rows of 3 columns of 6 GB a row together.
    huge = batchwrite.BatchPlan(dict.fromkeys(task.columns, 2e9), dict.fromkeys(task.columns, 200))
    monkeypatch.setattr("ddviz.compute.tasks.plotdata.batch_plan", lambda _: huge)
    out = tmp_path / "out"
    out.mkdir()
    run_plot_data(task, out, lambda _: None)
    assert read_manifest(out) == {
        "kind": "plot_data",
        "refused": "Not enough free disk space (the temporary files need 1200.0 GB, 12.3 GB free)",
    }
    assert sorted(p.name for p in out.iterdir()) == ["manifest.json"]
