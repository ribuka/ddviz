"""Tests of the task that writes the rows of a plot as a file to save."""

from __future__ import annotations

import io
import itertools
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import numpy as np
import polars as pl
import pyarrow.parquet as pq
import pytest
from polars.testing import assert_frame_equal

from ddviz.compute import keyorder, rowsread, savefile
from ddviz.compute.savefile import index_name
from ddviz.compute.tasks.columns import run_schema
from ddviz.compute.tasks.plot import run_plot
from ddviz.compute.tasks.plotdata import run_plot_data
from ddviz.server.derive import box_selection, selection_spec
from ddviz.shared.cache import SCHEMA
from ddviz.shared.inputs import parquet_files
from ddviz.shared.joined import BOTH, LEFT_ONLY, MAP_COLUMN
from ddviz.shared.manifest import PlotManifest, read_manifest
from ddviz.shared.scatter import (
    HIST_AXIS,
    ONE_BAND,
    PSEUDO_COLUMNS,
    Filter,
    Histogram,
    ScatterSpec,
)
from ddviz.shared.tasks import JoinedFiles, PlotDataTask, SourceFiles

# Every column in the cache: no source file is read.
NO_SOURCE = SourceFiles([], [], "", {}, {})
# The value of a temporal column, without a time zone.
AT = datetime.fromisoformat("2026-01-02T03:04:05")


def _export(
    tmp_path: Path,
    spec: ScatterSpec,
    rows: str = "drawn",
    columns: list[str] | None = None,
    source: SourceFiles = NO_SOURCE,
    file_format: str = "parquet",
    messages: list[dict] | None = None,
) -> pl.DataFrame:
    """Draw a spec, write its rows as a file and return the file read back.

    Without `columns`, the spec's columns but the pseudo columns, all read
    from the cache.
    """
    result = tmp_path / "plot"
    result.mkdir(exist_ok=True)
    run_plot(spec, result, lambda _: None)
    if columns is None:
        columns = [c for c in spec.files if c not in PSEUDO_COLUMNS]
    parts = {c: spec.files[c] for c in columns if c in spec.files}
    out = tmp_path / f"data-{len(list(tmp_path.glob('data-*')))}"
    out.mkdir()
    # The spec the server takes from the drawn result.
    drawn = PlotManifest.read(result).spec
    task = PlotDataTask(file_format, rows, columns, parts, source, "token", drawn)
    run_plot_data(task, out, (messages if messages is not None else []).append)
    file = out / read_manifest(out)["file"]
    assert sorted(p.name for p in out.iterdir()) == sorted(["manifest.json", file.name])
    if file_format == "csv":
        content = file.read_bytes()
        assert content.startswith("﻿".encode())
        return pl.read_csv(io.BytesIO(content), try_parse_dates=True)
    return pl.read_parquet(file)


def _chunk(file_format: str, order: str, value: int) -> int:
    """Return the bytes or rows at most of a chunk of a file of a format in an order, those of a CSV given: half of them for Parquet in row order, whose sink holds two; a segment in the order of x holds those of a CSV in either format (`ddviz.compute.keyorder`)."""
    return value // 2 if file_format == "parquet" and order == "row" else value


def _written(messages: list[dict]) -> list[int]:
    """Return the rows written of each progress message of the step that writes the rows (``write``)."""
    return [m["done"] for m in messages if m["step"] == "write"]


def _indexed(frame: pl.DataFrame) -> pl.DataFrame:
    """Return a frame with its row index first, as the file names it."""
    return frame.with_row_index("index")


def _in_key_order(frame: pl.DataFrame, key: str = "x") -> pl.DataFrame:
    """Return the rows of a frame with a row index in the order of a file of X `key`: by the key, then by row index, rows of no value (null, NaN, an infinity) last."""
    value = pl.col(key)
    missing = value.is_null() | ~value.is_finite() if frame.schema[key].is_float() else value.is_null()
    return frame.sort([missing, pl.when(~missing).then(value), pl.col("index")], nulls_last=True)


def _ordered(spec: ScatterSpec, order: str) -> ScatterSpec:
    """Return a spec whose file is in the order of its X (``"key"``) or in row order (``"row"``, `_in_row_order`)."""
    return spec if order == "key" else _in_row_order(spec)


def _in_row_order(spec: ScatterSpec) -> ScatterSpec:
    """Return a spec whose X is the empty band, whose file is in row order."""
    return replace(
        spec,
        files={**spec.files, ONE_BAND: []},
        x=[ONE_BAND],
        categorical=[*spec.categorical, ONE_BAND],
    )


def test_drawn_rows_are_those_the_plot_draws(
    tmp_path: Path, scatter_spec: ScatterSpec, scatter_frame: pl.DataFrame
) -> None:
    """The drawn rows leave out a null or infinite x, a null color and the rows the filter leaves; the count is the plot's."""
    spec = replace(scatter_spec, filters=[Filter("facet", levels=["p"])])
    saved = _export(tmp_path, spec)
    expected = _indexed(scatter_frame).filter(
        pl.col("x").is_finite(),
        pl.col("y").is_finite(),
        pl.col("color").is_not_null(),
        pl.col("facet") == "p",
    )
    assert saved.equals(_in_key_order(expected))
    assert "null-color" not in saved["label"]
    assert saved.height == PlotManifest.read(tmp_path / "plot").rows

    # A color whose missing rows are drawn keeps them.
    shown = _export(tmp_path, replace(spec, null_roles=["color"]))
    assert "null-color" in shown["label"]
    assert "null-x" not in shown["label"]


def test_the_histograms_of_x_alone_save_the_rows_on_x_without_the_counts_axis(
    tmp_path: Path, scatter_spec: ScatterSpec, scatter_frame: pl.DataFrame
) -> None:
    """X alone (`HIST_AXIS` as y) saves the rows the filter keeps with x on its axis, whatever their y, without a column of the counts' axis."""
    spec = replace(
        scatter_spec,
        y=[HIST_AXIS],
        files={**{c: p for c, p in scatter_spec.files.items() if c != "y"}, HIST_AXIS: []},
        points=False,
        hist=Histogram("x", 10),
        hover=["x", "color", "facet"],
        filters=[Filter("facet", levels=["p"])],
    )
    saved = _export(tmp_path, spec, file_format="csv")
    assert HIST_AXIS not in saved.columns
    assert "y" not in saved.columns
    expected = _indexed(scatter_frame).filter(
        pl.col("x").is_finite(),
        pl.col("color").is_not_null(),
        pl.col("facet") == "p",
    )
    assert saved["index"].to_list() == _in_key_order(expected)["index"].to_list()
    assert saved.height == PlotManifest.read(tmp_path / "plot").rows


def test_filtered_rows_are_those_the_filter_keeps(
    tmp_path: Path, scatter_spec: ScatterSpec, scatter_frame: pl.DataFrame
) -> None:
    """All filtered rows keep the null and infinite values, last; without a filter, every row."""
    spec = replace(scatter_spec, filters=[Filter("facet", levels=["p"])])
    saved = _export(tmp_path, spec, rows="filtered")
    assert saved.equals(_in_key_order(_indexed(scatter_frame).filter(pl.col("facet") == "p")))
    assert saved["label"].tail(2).to_list() == ["null-x", "inf-x"]
    assert "null-color" in saved["label"]
    every = _export(tmp_path, scatter_spec, rows="filtered")
    assert every.equals(_in_key_order(_indexed(scatter_frame)))


@pytest.mark.parametrize("file_format", ["csv", "parquet"])
def test_selected_rows_are_those_the_selection_table_lists(
    tmp_path: Path,
    scatter_frame: pl.DataFrame,
    file_format: str,
    read_selected: Callable[[ScatterSpec, list[str]], dict],
) -> None:
    """The selected rows are the table's rows, once each in the order of the first X column, with the columns asked after the row index."""
    frame = scatter_frame.with_columns(x2=pl.col("x") * 0.5 + pl.col("y"))
    path = tmp_path / "pairs.parquet"
    frame.write_parquet(path, row_group_size=500)
    spec = ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["x", "x2"],
        y=["y"],
        color="color",
        row=None,
        col=None,
        width=400,
        height=300,
        hover=["x", "x2", "y", "color"],
        filters=[Filter("facet", levels=["p"])],
    )
    result = tmp_path / "plot"
    result.mkdir()
    run_plot(spec, result, lambda _: None)
    manifest = PlotManifest.read(result)
    # The box on the panel of x2.
    selected = selection_spec(manifest, box_selection(manifest, 1, (-1.0, 1.5), (-0.5, 2.0)))

    table = read_selected(selected, [])["row_numbers"]
    assert 100 < len(table) < frame.height

    columns = ["x", "x2", "label"]
    out = tmp_path / "data"
    out.mkdir()
    task = PlotDataTask(
        file_format,
        "selected",
        columns,
        {c: selected.files[c] for c in columns},
        NO_SOURCE,
        "token",
        selected,
    )
    run_plot_data(task, out, lambda _: None)
    file = out / read_manifest(out)["file"]
    saved = pl.read_csv(file) if file_format == "csv" else pl.read_parquet(file)
    assert saved.columns == ["index", *columns]
    assert sorted(saved["index"].to_list()) == table
    # By x, the first X column, though the box is on the panel of x2.
    expected = _in_key_order(_indexed(frame)[table]).select("index", *columns)
    assert_frame_equal(saved, expected, check_dtypes=False)


def test_a_log_axis_draws_only_its_positive_rows(tmp_path: Path) -> None:
    """On a log x, a row whose x is 0 or negative is not drawn."""
    frame = pl.DataFrame({"x": [-1.0, 0.0, 1e-3, 1.0, 1e3], "y": [1.0] * 5})
    path = tmp_path / "log.parquet"
    frame.write_parquet(path)
    spec = ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["x"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=300,
        height=200,
        hover=["x", "y"],
        log_x=["x"],
    )
    saved = _export(tmp_path, spec)
    assert saved["index"].to_list() == [2, 3, 4]


def test_a_row_on_several_panels_is_saved_once(tmp_path: Path) -> None:
    """With two x columns, a row drawn on either panel is one row of the file, in the order of the first, rows without it last."""
    frame = pl.DataFrame(
        {
            "a": [1.0, None, None, 4.0],
            "b": [None, 2.0, None, 4.0],
            "y": [1.0, 2.0, 3.0, 4.0],
        }
    )
    path = tmp_path / "two.parquet"
    frame.write_parquet(path)
    spec = ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["a", "b"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=300,
        height=200,
        hover=["a", "b", "y"],
    )
    assert _export(tmp_path, spec)["index"].to_list() == [0, 3, 1]


def _keyed_spec(
    tmp_path: Path, frame: pl.DataFrame, categorical: list[str] | None = None
) -> ScatterSpec:
    """Return a spec that draws x and y of a frame, written as a file of row groups of 100 rows, with every column."""
    path = tmp_path / "keyed.parquet"
    frame.write_parquet(path, row_group_size=100)
    return ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["x"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=300,
        height=200,
        hover=list(frame.columns),
        categorical=categorical or [],
    )


@pytest.mark.parametrize("file_format", ["csv", "parquet"])
def test_rows_are_in_the_order_of_x_cut_into_ranges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, file_format: str
) -> None:
    """Rows of x with ties, NaN, infinities and nulls come by x, then by row index, the rows without a value last; ranges of a few bounds, a value of many rows and the rows without a value are cut within a chunk."""
    rng = np.random.default_rng(1)
    n = 3_000
    x = rng.normal(0, 1, n).round(2)
    x[rng.random(n) < 0.2] = 5.0
    x[rng.random(n) < 0.03] = np.nan
    x[rng.random(n) < 0.02] = np.inf
    x[rng.random(n) < 0.02] = -np.inf
    frame = pl.DataFrame({"x": x, "y": rng.normal(0, 1, n)}).with_columns(
        pl.when(pl.int_range(pl.len()) % 97 == 0).then(None).otherwise(pl.col("x")).alias("x")
    )
    spec = _keyed_spec(tmp_path, frame)
    monkeypatch.setattr(keyorder, "BOUNDS", 8)
    monkeypatch.setattr(keyorder, "SAMPLE_ROWS", 64)
    # 128 rows of the row index, x and y in a segment of either format.
    monkeypatch.setattr(savefile, "CHUNK_BYTES", 128 * 3 * savefile.VALUE_BYTES)
    messages: list[dict] = []
    saved = _export(tmp_path, spec, rows="filtered", file_format=file_format, messages=messages)
    assert saved.equals(_in_key_order(_indexed(frame)))
    done = _written(messages)
    chunks = [b - a for a, b in itertools.pairwise(done)]
    assert sum(chunks) == n
    assert max(chunks) <= 128
    # 600 rows of 5.0 and over 200 without a value are cut by row index.
    assert len(chunks) > n // 128


@pytest.mark.parametrize("file_format", ["csv", "parquet"])
def test_rows_of_the_same_x_keep_their_row_order(tmp_path: Path, file_format: str) -> None:
    """Rows of the same x are in row order, whichever the order of their other values."""
    frame = pl.DataFrame({"x": [2.0, 1.0, 2.0, 1.0, 2.0], "y": [5.0, 4.0, 3.0, 2.0, 1.0]})
    saved = _export(tmp_path, _keyed_spec(tmp_path, frame), file_format=file_format)
    assert saved["index"].to_list() == [1, 3, 0, 2, 4]


def test_a_temporal_x_orders_the_rows_by_its_time(tmp_path: Path) -> None:
    """A temporal x orders the rows by its time, keeping its values; null times come last."""
    at = [AT.replace(day=d) if d else None for d in [3, 1, 0, 2, 1, 0]]
    frame = pl.DataFrame({"x": at, "y": [float(i) for i in range(6)]})
    for file_format in ("parquet", "csv"):
        saved = _export(tmp_path, _keyed_spec(tmp_path, frame), rows="filtered", file_format=file_format)
        assert saved["index"].to_list() == [1, 4, 3, 0, 2, 5]
        assert saved["x"].to_list() == [at[i] for i in [1, 4, 3, 0, 2, 5]]


@pytest.mark.parametrize("file_format", ["csv", "parquet"])
def test_a_datetime_x_orders_the_rows_by_its_nanoseconds(tmp_path: Path, file_format: str) -> None:
    """Datetimes 1 ns apart, the same millisecond, come in the order of their nanoseconds."""
    at = pl.Series([2, 1, 0], dtype=pl.Int64) + 1_767_225_600_000_000_000
    frame = pl.DataFrame({"x": at.cast(pl.Datetime("ns")), "y": [0.0, 1.0, 2.0]})
    saved = _export(tmp_path, _keyed_spec(tmp_path, frame), file_format=file_format)
    assert saved["index"].to_list() == [2, 1, 0]


@pytest.mark.parametrize("file_format", ["csv", "parquet"])
def test_an_x_named_as_a_column_read_beside_the_input_orders_the_rows(
    tmp_path: Path, file_format: str
) -> None:
    """An x named as the columns of the file are named while they are read keeps its values and orders the rows."""
    frame = pl.DataFrame({"__ddviz_out_0": [2.0, 0.0, 1.0], "y": [0.0, 1.0, 2.0]})
    spec = replace(_keyed_spec(tmp_path, frame), x=["__ddviz_out_0"])
    saved = _export(tmp_path, spec, rows="filtered", file_format=file_format)
    assert saved.equals(_indexed(frame)[[1, 2, 0]])

@pytest.mark.parametrize("file_format", ["csv", "parquet"])
def test_a_categorical_x_orders_the_rows_by_the_natural_order_of_its_levels(
    tmp_path: Path, file_format: str
) -> None:
    """A categorical x orders the rows as its bands: ``a2`` before ``a10``, null levels last."""
    levels = ["a10", "b", "a2", None, "a10", "a2", "B1"]
    frame = pl.DataFrame({"x": levels, "y": [float(i) for i in range(len(levels))]})
    spec = _keyed_spec(tmp_path, frame, categorical=["x"])
    saved = _export(tmp_path, spec, rows="filtered", file_format=file_format)
    assert saved["x"].to_list() == ["a2", "a2", "a10", "a10", "b", "B1", None]
    assert saved["index"].to_list() == [2, 5, 0, 4, 1, 6, 3]
    # Drawn rows leave out the null level.
    drawn = _export(tmp_path, spec, file_format=file_format)
    assert drawn["index"].to_list() == [2, 5, 0, 4, 1, 6]


@pytest.mark.parametrize("file_format", ["csv", "parquet"])
def test_the_empty_band_as_x_keeps_the_row_order(
    tmp_path: Path, scatter_spec: ScatterSpec, scatter_frame: pl.DataFrame, file_format: str
) -> None:
    """With the empty band as X, the rows are in row order."""
    saved = _export(tmp_path, _in_row_order(scatter_spec), rows="filtered", file_format=file_format)
    assert saved.equals(_indexed(scatter_frame))


def _joined_source(tmp_path: Path, left: Path, right: pl.DataFrame, rows: list[int | None]) -> SourceFiles:
    """Return the source files of `left`, with its column s, joined by keys to `right`: `rows` is the row of `right` of each row of `left`.

    The join adds ``name``, `right`'s column, and ``_joined``, the indicator.
    """
    found = {}
    for name, path in (("left", left), ("right", tmp_path / "right.parquet")):
        if name == "right":
            right.write_parquet(path)
        schema_dir = tmp_path / f"schema-{name}"
        schema_dir.mkdir()
        run_schema([str(path)], schema_dir, lambda _: None)
        found[name] = (path, read_manifest(schema_dir), schema_dir / SCHEMA)
    rows_path = tmp_path / "map.parquet"
    pl.DataFrame({MAP_COLUMN: pl.Series(rows, dtype=pl.UInt64)}).write_parquet(rows_path)
    path, manifest, schema = found["right"]
    dtypes = {c["name"]: c["dtype"] for c in manifest["columns"]}
    joined = JoinedFiles(
        {"name": "name", "_joined": None},
        [str(rows_path)],
        {},
        SourceFiles([str(path)], manifest["rows"], str(schema), {"name": dtypes["name"]}, {}),
    )
    path, manifest, schema = found["left"]
    dtypes = {c["name"]: c["dtype"] for c in manifest["columns"]}
    return SourceFiles([str(path)], manifest["rows"], str(schema), {"s": dtypes["s"]}, {}, joined)


@pytest.mark.parametrize("file_format", ["csv", "parquet"])
def test_columns_of_the_cache_the_source_files_and_a_join_follow_their_rows_in_the_order_of_x(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, file_format: str
) -> None:
    """All columns of the cache (x, y), the source files (s) and a join (name, _joined) keep each row's values in the order of x, cut into several segments.

    Rows join the same row of the joined table or none, and the long names
    of the rows of one x take many times a segment's budget, planned for
    their mean: their tables keep within it.
    """
    n = 400
    rows = [None if i % 5 == 0 else i % 7 for i in range(n)]
    # Descending x, the rows of the long name at the least x.
    x = [-1.0 if r == 3 else float(n - i) for i, r in enumerate(rows)]
    frame = pl.DataFrame({"x": x, "y": [float(i % 3) for i in range(n)], "s": [f"s{i}" for i in range(n)]})
    left = tmp_path / "left.parquet"
    frame.write_parquet(left, row_group_size=100)
    names = [f"r{j}" for j in range(7)]
    names[3] = "w" * 2_000
    source = _joined_source(tmp_path, left, pl.DataFrame({"name": names}), rows)
    spec = ScatterSpec(
        files={c: [str(left)] for c in ("x", "y")},
        x=["x"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=300,
        height=200,
        hover=["x", "y"],
    )
    monkeypatch.setattr(keyorder, "BOUNDS", 8)
    monkeypatch.setattr(keyorder, "SAMPLE_ROWS", 64)
    budget = 16 * 2**10
    monkeypatch.setattr(savefile, "CHUNK_BYTES", budget)
    columns = ["x", "y", "s", "name", "_joined"]
    messages: list[dict] = []
    saved = _export(
        tmp_path, spec, rows="filtered", columns=columns, source=source,
        file_format=file_format, messages=messages,
    )
    joined = pl.DataFrame(
        {
            "name": [None if r is None else names[r] for r in rows],
            "_joined": [LEFT_ONLY if r is None else BOTH for r in rows],
        }
    )
    expected = _in_key_order(_indexed(pl.concat([frame, joined], how="horizontal")))
    assert saved.equals(expected)
    # Several segments, each table within the budget: the row index and 5
    # columns, besides the texts.
    done = _written(messages)
    tables = [b - a for a, b in itertools.pairwise(done)]
    assert sum(tables) == n
    sizes = (
        6 * savefile.VALUE_BYTES
        + expected["s"].str.len_bytes()
        + expected["name"].str.len_bytes().fill_null(0)
        + expected["_joined"].str.len_bytes()
    ).to_list()
    starts = list(itertools.accumulate(tables[:-1], initial=0))
    held = [sum(sizes[a : a + rows]) for a, rows in zip(starts, tables, strict=True)]
    assert len(tables) > 3
    assert max(held) <= budget
    # Rows of the long name, about 46 KiB together, at one x.
    assert sum(sizes[: rows.count(3)]) > 2 * budget


def test_the_columns_are_those_listed_after_the_row_index(
    tmp_path: Path, scatter_spec: ScatterSpec, scatter_frame: pl.DataFrame
) -> None:
    """The file has the row index, then the columns in their order; a column named index pushes it to index_2."""
    saved = _export(tmp_path, scatter_spec, columns=["y", "color"])
    assert saved.columns == ["index", "y", "color"]

    frame = scatter_frame.with_columns(
        pl.int_range(pl.len()).mul(10).alias("index"),
        pl.datetime(2026, 1, 2, 3, 4, 5).alias("at"),
    )
    path = tmp_path / "indexed.parquet"
    frame.write_parquet(path)
    spec = replace(
        scatter_spec,
        files={c: [str(path)] for c in frame.columns},
        hover=list(frame.columns),
    )
    for file_format in ("parquet", "csv"):
        saved = _export(
            tmp_path, spec, rows="filtered", columns=list(frame.columns),
            file_format=file_format,
        )
        assert saved.columns == ["index_2", *frame.columns]
        saved = saved.sort("index_2")
        assert saved["index_2"].to_list() == list(range(frame.height))
        assert saved["index"].to_list() == frame["index"].to_list()
        # A temporal column keeps its values: a type in Parquet, text in CSV.
        assert saved.schema["at"] == pl.Datetime("us")
        assert saved["at"].unique().to_list() == [AT]
    assert index_name(["index", "index_2"]) == "index_3"


def test_all_columns_of_a_folder_are_cast_or_null(
    tmp_path: Path,
    scatter_spec: ScatterSpec,
    folder_path: Path,
    folder_frame: pl.DataFrame,
) -> None:
    """Columns read from the files of a folder take the input's type; a file lacking one gives nulls; a generated column its file's value."""
    single = tmp_path / "single.parquet"
    folder_frame.write_parquet(single)
    spec = replace(scatter_spec, files={c: [str(single)] for c in scatter_spec.files})
    files = parquet_files([folder_path])
    schema_dir = tmp_path / "schema"
    schema_dir.mkdir()
    run_schema([str(f) for f in files], schema_dir, lambda _: None)
    found = read_manifest(schema_dir)
    dtypes = {c["name"]: c["dtype"] for c in found["columns"]}
    source = SourceFiles(
        [str(f) for f in files],
        found["rows"],
        str(schema_dir / SCHEMA),
        {"n": dtypes["n"], "label": dtypes["label"], "file": "String"},
        {"file": "filename"},
    )
    saved = _export(
        tmp_path, spec, rows="filtered", columns=["x", "n", "label", "file"],
        source=source,
    )
    assert saved.columns == ["index", "x", "n", "label", "file"]
    saved = saved.sort("index")
    assert saved.schema["n"] == pl.Int64
    assert saved["n"].to_list() == folder_frame["n"].to_list()
    assert saved["label"].to_list() == folder_frame["label"].to_list()
    assert saved["file"].unique(maintain_order=True).to_list() == [
        f.stem for f in files
    ]


@pytest.mark.parametrize("order", ["key", "row"])
@pytest.mark.parametrize("file_format", ["parquet", "csv"])
def test_chunks_write_the_same_file_and_report_progress(
    order: str,
    tmp_path: Path,
    scatter_spec: ScatterSpec,
    monkeypatch: pytest.MonkeyPatch,
    file_format: str,
) -> None:
    """Small chunks write the same rows and values as one; ``done`` adds up the rows of the chunks until ``total``.

    A Parquet file's chunks take half the rows, and ``done`` counts those
    the sink received: once for each chunk and at the end, as for a CSV.
    """
    whole = _export(tmp_path, _ordered(scatter_spec, order), file_format=file_format)
    monkeypatch.setattr(savefile, "MAX_CHUNK_ROWS", 14)
    messages: list[dict] = []
    chunked = _export(
        tmp_path, _ordered(scatter_spec, order), file_format=file_format, messages=messages
    )
    assert chunked.equals(whole)
    assert all(m["export"] == "token" and m["stage"] == "export" for m in messages)
    assert messages[0]["step"] == "rows"
    assert "total" not in messages[0]
    done = _written(messages)
    rows = _chunk(file_format, order, 14)
    assert whole.height > 2 * rows
    # One message before the first chunk is written, then one for each chunk.
    assert done == [*range(0, whole.height, rows), whole.height]
    assert all(m["total"] == whole.height for m in messages if "total" in m)


@pytest.mark.parametrize(
    ("order", "file_format", "steps"),
    [
        ("row", "parquet", ["rows", "cut", "write"]),
        ("row", "csv", ["rows", "write"]),
        ("key", "parquet", ["rows", "ranges", "write"]),
    ],
)
def test_progress_says_the_step_of_the_export(
    tmp_path: Path,
    scatter_spec: ScatterSpec,
    monkeypatch: pytest.MonkeyPatch,
    order: str,
    file_format: str,
    steps: list[str],
) -> None:
    """Every progress message says its step, in order; ``cut`` and ``write`` count from 0 up to the rows written, a message for each chunk, and the other steps count nothing."""
    monkeypatch.setattr(savefile, "MAX_CHUNK_ROWS", 14)
    messages: list[dict] = []
    saved = _export(
        tmp_path, _ordered(scatter_spec, order), file_format=file_format, messages=messages
    )
    assert [step for step, _ in itertools.groupby(m["step"] for m in messages)] == steps
    counting = {"cut", "write"}
    assert all(("done" in m) == ("total" in m) == (m["step"] in counting) for m in messages)
    for step in counting & set(steps):
        found = [m for m in messages if m["step"] == step]
        done = [m["done"] for m in found]
        assert done[0] == 0
        assert done[-1] == saved.height
        assert done == sorted(done)
        # Three chunks or more.
        assert len(set(done)) >= 4
        assert all(m["total"] == saved.height for m in found)


@pytest.mark.parametrize("order", ["key", "row"])
@pytest.mark.parametrize("file_format", ["parquet", "csv"])
@pytest.mark.parametrize("short", [0, 10])
def test_long_texts_make_chunks_of_fewer_rows(
    order: str,
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, short: int, file_format: str
) -> None:
    """A column of 1 KiB texts keeps every chunk within the bytes of a chunk (half for Parquet), also after `short` rows of short texts."""
    n = 2_000
    texts = [f"{i:04d}" + ("" if i < short else "w" * 1020) for i in range(n)]
    frame = pl.DataFrame(
        {"x": [float(i) for i in range(n)], "y": [1.0] * n, "s": texts}
    )
    path = tmp_path / "texts.parquet"
    frame.write_parquet(path)
    spec = ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["x"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=300,
        height=200,
        hover=list(frame.columns),
    )
    monkeypatch.setattr(savefile, "CHUNK_BYTES", 64 * 2**10)
    budget = _chunk(file_format, order, 64 * 2**10)
    messages: list[dict] = []
    saved = _export(tmp_path, _ordered(spec, order), file_format=file_format, messages=messages)
    assert saved.drop("index").equals(frame)
    done = _written(messages)
    row_bytes = [4 * savefile.VALUE_BYTES + len(t) for t in texts]
    chunks = [row_bytes[a:b] for a, b in itertools.pairwise(done)]
    assert sum(len(c) for c in chunks) == n
    assert all(0 < sum(c) <= budget for c in chunks)
    # Each chunk ends where the next row would not fit.
    assert all(sum(c) + nxt[0] > budget for c, nxt in itertools.pairwise(chunks))


@pytest.mark.parametrize("order", ["key", "row"])
def test_a_row_group_of_many_columns_is_within_the_first_chunk(
    order: str,
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Parquet file of many columns has row groups of at most the rows of the first chunk, and the same rows and values."""
    n = 500
    frame = pl.DataFrame(
        {"x": [float(i) for i in range(n)], "y": [1.0] * n}
        | {f"c{j}": [float(i * j) for i in range(n)] for j in range(100)}
    )
    path = tmp_path / "wide.parquet"
    frame.write_parquet(path)
    spec = ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["x"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=300,
        height=200,
        hover=list(frame.columns),
    )
    monkeypatch.setattr(savefile, "CHUNK_BYTES", 64 * 2**10)
    messages: list[dict] = []
    saved = _export(tmp_path, _ordered(spec, order), rows="filtered", messages=messages)
    assert saved.drop("index").equals(frame)
    # Before the second chunk, the rows of the first.
    first = _written(messages)[1]
    assert 0 < first < n
    (file,) = tmp_path.glob("data-*/data.parquet")
    meta = pq.ParquetFile(file).metadata
    groups = [meta.row_group(i).num_rows for i in range(meta.num_row_groups)]
    assert sum(groups) == n
    assert max(groups) <= first


@pytest.mark.parametrize("file_format", ["parquet", "csv"])
def test_cutting_the_chunks_of_many_columns_reads_the_bytes_of_no_more_rows_than_a_chunk_takes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, file_format: str
) -> None:
    """In row order, each chunk's bytes are read for at most `budget // fixed` rows, not all the rows left: no row takes fewer than `fixed` bytes."""
    n = 500
    frame = pl.DataFrame(
        {"x": [float(i) for i in range(n)], "y": [1.0] * n, "s": [f"t{i}" for i in range(n)]}
        | {f"c{j}": [float(i * j) for i in range(n)] for j in range(100)}
    )
    path = tmp_path / "wide.parquet"
    frame.write_parquet(path)
    spec = ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["x"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=300,
        height=200,
        hover=list(frame.columns),
    )
    monkeypatch.setattr(savefile, "CHUNK_BYTES", 64 * 2**10)
    budget, _ = savefile.chunk_budget(file_format)
    measured: list[tuple[int, int]] = []
    init = savefile._Chunks.__init__

    def counting(
        chunks: savefile._Chunks, rows: pl.LazyFrame, total: int, fixed: int, read: savefile.ReadChunk
    ) -> None:
        """Make the chunks with a `read` that keeps the rows of each chunk whose bytes it reads."""

        def counted(chunk: pl.DataFrame, lengths: bool) -> pl.DataFrame:
            if lengths:
                measured.append((len(chunk), fixed))
            return read(chunk, lengths)

        init(chunks, rows, total, fixed, counted)

    monkeypatch.setattr(savefile._Chunks, "__init__", counting)
    saved = _export(
        tmp_path, _in_row_order(spec), rows="filtered", file_format=file_format
    )
    assert saved.drop("index").equals(frame)
    # Several chunks, each of many fewer rows than the file.
    assert len(measured) > 2
    assert all(rows <= max(1, budget // fixed) for rows, fixed in measured)


def _texts_spec(tmp_path: Path, texts: list[str]) -> tuple[pl.DataFrame, ScatterSpec]:
    """Return a frame of x, y and the texts `s`, written as a file, and a spec that draws it with every column."""
    n = len(texts)
    frame = pl.DataFrame({"x": [float(i) for i in range(n)], "y": [1.0] * n, "s": texts})
    path = tmp_path / "texts.parquet"
    frame.write_parquet(path)
    spec = ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["x"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=300,
        height=200,
        hover=list(frame.columns),
    )
    return frame, spec


def _groups(tmp_path: Path) -> list[tuple[int, int]]:
    """Return the first row and the rows of each row group of the only Parquet file written."""
    (file,) = tmp_path.glob("data-*/data.parquet")
    meta = pq.ParquetFile(file).metadata
    rows = [meta.row_group(i).num_rows for i in range(meta.num_row_groups)]
    return list(zip(itertools.accumulate(rows[:-1], initial=0), rows, strict=True))


def test_a_row_group_of_long_texts_after_short_ones_is_within_a_chunk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Texts of 1 KiB after short ones keep every row group of a Parquet file within half the bytes of a chunk, as the chunks after the first are."""
    texts = ["a"] * 992 + ["w" * 1024] * 1_984
    frame, spec = _texts_spec(tmp_path, texts)
    monkeypatch.setattr(savefile, "CHUNK_BYTES", 64 * 2**10)
    saved = _export(tmp_path, _in_row_order(spec), rows="filtered")
    assert saved.drop("index").equals(frame)
    groups = _groups(tmp_path)
    assert sum(rows for _, rows in groups) == len(texts)
    # The row index, x, y and the offset of s, besides the longest s.
    estimates = [
        rows * (4 * savefile.VALUE_BYTES + max(map(len, texts[start : start + rows])))
        for start, rows in groups
    ]
    assert max(estimates) <= 32 * 2**10
    # The first chunk holds 992 rows, the others 31: row groups of 31 rows.
    assert {rows for _, rows in groups[:-1]} == {31}


def test_a_row_group_across_two_chunks_is_within_a_chunk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Long texts at the end of a chunk and the start of the next keep a row group across the two within half the bytes of a chunk."""
    lengths = [1, 1, 1, 31_968, 15_968, 7_968, 7_968, 15_968, 7_968, 7_968]
    texts = [f"{i}" + "w" * (n - 1) for i, n in enumerate(lengths)]
    frame, spec = _texts_spec(tmp_path, texts)
    monkeypatch.setattr(savefile, "CHUNK_BYTES", 64 * 2**10)
    messages: list[dict] = []
    saved = _export(tmp_path, _in_row_order(spec), rows="filtered", messages=messages)
    assert saved.drop("index").equals(frame)
    done = _written(messages)
    # Chunks of 4, 3 and 3 rows: a row group of 3 rows would hold rows 3 to 5.
    assert [b - a for a, b in itertools.pairwise(done)] == [4, 3, 3]
    row_bytes = [4 * savefile.VALUE_BYTES + n for n in lengths]
    groups = _groups(tmp_path)
    assert sum(rows for _, rows in groups) == len(texts)
    assert max(sum(row_bytes[a : a + rows]) for a, rows in groups) <= 32 * 2**10


def test_a_row_group_in_the_order_of_x_is_within_a_chunk_of_a_csv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Texts of 1 KiB after short ones, written in the order of x, keep every row group of a Parquet file within the bytes of a chunk of a CSV, those of a range of x read at once."""
    texts = ["a"] * 992 + ["w" * 1024] * 1_984
    frame, spec = _texts_spec(tmp_path, texts)
    monkeypatch.setattr(savefile, "CHUNK_BYTES", 64 * 2**10)
    saved = _export(tmp_path, spec, rows="filtered")
    assert saved.drop("index").equals(frame)
    # The row index, x, y and the offset of s, besides s.
    row_bytes = [4 * savefile.VALUE_BYTES + len(t) for t in texts]
    groups = _groups(tmp_path)
    assert sum(rows for _, rows in groups) == len(texts)
    assert max(sum(row_bytes[a : a + rows]) for a, rows in groups) <= 64 * 2**10


def test_row_groups_of_their_most_rows_are_not_rows_far_larger() -> None:
    """Chunks of the same rows, more than `PARQUET_ROW_GROUP_ROWS`, take row groups of those rows, not a row group for each chunk."""
    rows = savefile.PARQUET_ROW_GROUP_ROWS
    # 100 million rows of 7 numbers: 24 chunks, 96 row groups.
    sizes = [4 * rows] * 23 + [100_000_000 - 23 * 4 * rows]
    assert savefile._row_group_rows(sizes, rows) == rows
    # One row far larger than the others: a row group for each chunk.
    assert savefile._row_group_rows([1_000, 1, *[1_000] * 10], rows) is None


def test_runs_across_two_chunks_are_kept_within_the_budget() -> None:
    """`_across` gives the most rows of which every run across the end of a chunk is within the budget."""
    before = np.array([1, 1, 1, 10])
    after = np.array([10, 1, 1, 1])
    # Runs of 3 rows: 1 + 10 + 10 and 10 + 10 + 1; of 2 rows: 10 + 10.
    assert savefile._across(before, after, 3, 21) == 3
    assert savefile._across(before, after, 3, 20) == 2
    assert savefile._across(before, after, 3, 19) == 1
    # Of the same bytes, every run of the rows of a chunk fits.
    assert savefile._across(np.full(8, 4), np.full(8, 4), 8, 32) == 8


def test_a_row_far_larger_than_the_others_makes_a_row_group_for_each_chunk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A text larger than a chunk among short ones writes a row group for each chunk, not one for each row."""
    texts = ["a"] * 3_000
    texts[1_500] = "w" * 40_000
    frame, spec = _texts_spec(tmp_path, texts)
    monkeypatch.setattr(savefile, "CHUNK_BYTES", 64 * 2**10)
    messages: list[dict] = []
    saved = _export(tmp_path, _in_row_order(spec), rows="filtered", messages=messages)
    assert saved.drop("index").equals(frame)
    done = _written(messages)
    chunks = [b - a for a, b in itertools.pairwise(done)]
    # The long text is a chunk of its own.
    assert 1 in chunks[:-1]
    assert [rows for _, rows in _groups(tmp_path)] == chunks


@pytest.mark.parametrize("order", ["key", "row"])
@pytest.mark.parametrize(
    "nested",
    [
        lambda text: [text],
        lambda text: {"s": text, "n": 1},
        lambda text: [{"s": text}],
    ],
    ids=["list", "struct", "list-of-struct"],
)
def test_texts_inside_nested_values_count_in_a_chunk(
    order: str,
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, nested: Callable
) -> None:
    """A column of all columns read from the source files, nesting 1 KiB texts in lists or structs, keeps every chunk of a Parquet file within its bytes (`_chunk`)."""
    n = 2_000
    frame = pl.DataFrame(
        {
            "x": [float(i) for i in range(n)],
            "y": [1.0] * n,
            "t": [nested(f"{i:04d}" + "w" * 1020) for i in range(n)],
        }
    )
    path = tmp_path / "nested.parquet"
    frame.write_parquet(path)
    spec = ScatterSpec(
        files={c: [str(path)] for c in ("x", "y")},
        x=["x"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=300,
        height=200,
        hover=["x", "y"],
    )
    schema_dir = tmp_path / "schema"
    schema_dir.mkdir()
    run_schema([str(path)], schema_dir, lambda _: None)
    found = read_manifest(schema_dir)
    dtypes = {c["name"]: c["dtype"] for c in found["columns"]}
    source = SourceFiles(
        [str(path)], found["rows"], str(schema_dir / SCHEMA), {"t": dtypes["t"]}, {}
    )
    monkeypatch.setattr(savefile, "CHUNK_BYTES", 64 * 2**10)
    messages: list[dict] = []
    saved = _export(
        tmp_path, _ordered(spec, order), columns=["x", "y", "t"], source=source, messages=messages
    )
    assert saved.drop("index").equals(frame)
    done = _written(messages)
    sizes = [b - a for a, b in itertools.pairwise(done)]
    assert sum(sizes) == n
    # A row holds more than 1 KiB of text, and less than 1 KiB and 64 bytes.
    budget = _chunk("parquet", order, 64 * 2**10)
    assert budget // (2**10 + 64) <= max(sizes) < budget // 2**10


def test_no_rows_give_the_columns_alone(
    tmp_path: Path, scatter_spec: ScatterSpec
) -> None:
    """A filter that keeps no row gives a file of the columns and no row."""
    spec = replace(scatter_spec, filters=[Filter("facet", levels=["none"])])
    for file_format in ("parquet", "csv"):
        saved = _export(tmp_path, spec, rows="filtered", file_format=file_format)
        assert saved.height == 0
        assert saved.columns == ["index", *scatter_spec.files]


def test_an_error_reading_a_chunk_comes_out_as_it_is(
    tmp_path: Path, scatter_spec: ScatterSpec, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An error reading the second chunk of a Parquet file comes out of the task with its own type."""
    monkeypatch.setattr(savefile, "MAX_CHUNK_ROWS", 14)
    read = keyorder._read
    calls: list[int] = []

    def failing(*args: object) -> pl.DataFrame:
        """Fail on the second segment read."""
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("out of memory")
        return read(*args)

    monkeypatch.setattr(keyorder, "_read", failing)
    with pytest.raises(RuntimeError, match="out of memory"):
        _export(tmp_path, scatter_spec)
    assert len(calls) == 2


def test_an_error_reading_a_chunk_in_row_order_comes_out_as_it_is(
    tmp_path: Path, scatter_spec: ScatterSpec, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the empty band as X, an error reading the second chunk of a Parquet file comes out of the task with its own type."""
    monkeypatch.setattr(savefile, "MAX_CHUNK_ROWS", 14)
    cached = rowsread._cached
    calls: list[int] = []

    def failing(
        parts: dict[str, list[str]], index: pl.Series, lo: int, hi: int, *, measure: bool
    ) -> pl.DataFrame:
        """Pass through size measurements and fail on the second value read."""
        if not measure:
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("out of memory")
        return cached(parts, index, lo, hi, measure=measure)

    monkeypatch.setattr(rowsread, "_cached", failing)
    with pytest.raises(RuntimeError, match="out of memory"):
        _export(tmp_path, _in_row_order(scatter_spec))
    assert len(calls) == 2


def _nested_spec(
    tmp_path: Path, frame: pl.DataFrame, read_from: str = "source"
) -> tuple[ScatterSpec, SourceFiles]:
    """Return a spec that draws the x and y of a frame, written as a file, and the source to read its other columns from.

    With `read_from` ``"cache"``, every column is in the spec's files, as
    the column cache holds them, and no source file is read.
    """
    path = tmp_path / "nested.parquet"
    frame.write_parquet(path)
    cache = list(frame.columns) if read_from == "cache" else ["x", "y"]
    spec = ScatterSpec(
        files={c: [str(path)] for c in cache},
        x=["x"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=300,
        height=200,
        hover=["x", "y"],
    )
    if read_from == "cache":
        return spec, NO_SOURCE
    schema_dir = tmp_path / "schema"
    schema_dir.mkdir()
    run_schema([str(path)], schema_dir, lambda _: None)
    found = read_manifest(schema_dir)
    dtypes = {
        c["name"]: c["dtype"] for c in found["columns"] if c["name"] not in cache
    }
    source = SourceFiles(
        [str(path)], found["rows"], str(schema_dir / SCHEMA), dtypes, {}
    )
    return spec, source


def _export_csv(
    tmp_path: Path,
    frame: pl.DataFrame,
    read_from: str = "source",
    rows: str = "filtered",
    messages: list[dict] | None = None,
) -> bytes:
    """Write every column of a frame as a CSV (`_nested_spec`) and return its bytes after the BOM."""
    spec, source = _nested_spec(tmp_path, frame, read_from)
    _export(
        tmp_path,
        spec,
        rows=rows,
        columns=list(frame.columns),
        source=source,
        file_format="csv",
        messages=messages,
    )
    (file,) = tmp_path.glob("data-*/data.csv")
    return file.read_bytes().removeprefix("﻿".encode())


@pytest.mark.parametrize("read_from", ["source", "cache"])
@pytest.mark.parametrize("rows", ["drawn", "filtered"])
def test_nested_columns_are_written_as_json(
    tmp_path: Path, read_from: str, rows: str
) -> None:
    """Lists, structs, arrays and lists of structs are written to a CSV as their JSON, which reads back as the values; a null value is an empty cell."""
    frame = pl.DataFrame(
        {
            "x": [0.0, 1.0, 2.0, 3.0],
            "y": [1.0] * 4,
            "li": [[1, 2], [], None, [3]],
            "st": [
                {"a": 1, "b": 'x,"y'},
                {"a": None, "b": "z"},
                None,
                {"a": 2, "b": ""},
            ],
            "ar": [[3.0, None], [1.0, 2.0], None, [0.5, -1.0]],
            "ls": [[{"s": "a"}], [], None, [{"s": None}, None]],
        },
        schema_overrides={"ar": pl.Array(pl.Float64, 2)},
    )
    content = _export_csv(tmp_path, frame, read_from, rows)
    saved = pl.read_csv(io.BytesIO(content), infer_schema=False)
    assert saved.columns == ["index", *frame.columns]
    for c in ("li", "st", "ar", "ls"):
        dtype = frame.schema[c]
        if isinstance(dtype, pl.Array):
            dtype = pl.List(dtype.inner)
        assert saved[c].str.json_decode(dtype).equals(frame[c].cast(dtype)), c
    lines = content.decode().splitlines()
    # No whitespace in the JSON; the row of null values is empty cells.
    assert lines[1] == (
        '0,0.0,1.0,"[1,2]","{""a"":1,""b"":""x,\\""y""}","[3.0,null]","[{""s"":""a""}]"'
    )
    assert lines[2].startswith("1,1.0,1.0,[],")
    assert lines[3] == "2,2.0,1.0,,,,"


@pytest.mark.parametrize("read_from", ["source", "cache"])
def test_binary_values_are_written_as_hexadecimal(
    tmp_path: Path, read_from: str
) -> None:
    """A binary value, outside or inside a nested value, is its lowercase hexadecimal text; a null value is an empty cell, an empty binary and an empty list are not."""
    frame = pl.DataFrame(
        {
            "x": [0.0, 1.0, 2.0],
            "y": [1.0] * 3,
            "b": [b"\x00a\xff", None, b""],
            "lb": [[b"\x01", None], None, []],
            "sb": [{"k": b"\x02", "n": 1}, None, {"k": None, "n": 2}],
            "ab": [[b"\x03", b"\x04"], None, [None, b""]],
        },
        schema_overrides={"ab": pl.Array(pl.Binary, 2)},
    )
    content = _export_csv(tmp_path, frame, read_from)
    assert content.decode().splitlines() == [
        "index,x,y,b,lb,sb,ab",
        '0,0.0,1.0,0061ff,"[""01"",null]","{""k"":""02"",""n"":1}","[""03"",""04""]"',
        "1,1.0,1.0,,,,",
        '2,2.0,1.0,"",[],"{""k"":null,""n"":2}","[null,""""]"',
    ]


@pytest.mark.parametrize("read_from", ["source", "cache"])
def test_durations_are_written_as_iso_texts(tmp_path: Path, read_from: str) -> None:
    """A duration is its ISO 8601 text in a CSV, which polars cannot write a duration to; a null value is an empty cell (Issue #750)."""
    frame = pl.DataFrame(
        {
            "x": [0.0, 1.0, 2.0],
            "y": [1.0] * 3,
            "d": pl.Series([2500, None, -90061001]).cast(pl.Duration("ms")),
        }
    )
    content = _export_csv(tmp_path, frame, read_from)
    assert content.decode().splitlines() == [
        "index,x,y,d",
        "0,0.0,1.0,PT2.5S",
        "1,1.0,1.0,",
        "2,2.0,1.0,-P1DT1H1M1.001S",
    ]


def test_nan_and_infinity_inside_a_nested_value_are_null(tmp_path: Path) -> None:
    """A NaN or an infinity inside a list is null in its JSON."""
    frame = pl.DataFrame(
        {"x": [0.0], "y": [1.0], "lf": [[float("nan"), float("inf"), 1.5]]}
    )
    content = _export_csv(tmp_path, frame)
    assert content.decode().splitlines()[1] == '0,0.0,1.0,"[null,null,1.5]"'


@pytest.mark.parametrize("nested", [True, False], ids=["nested", "flat"])
def test_a_chunk_with_nested_values_is_written_in_pieces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, nested: bool
) -> None:
    """A chunk with a nested column is written in pieces of at most 1/16 of its rows, the BOM and header in the first alone, as a chunk at once writes it; ``done`` counts the chunks. Without one, a chunk is written at once."""
    n = 2_000
    frame = pl.DataFrame(
        {
            "x": [float(i) for i in range(n)],
            "y": [1.0] * n,
            "v": [list(range(i, i + 10)) for i in range(n)] if nested else [0.5] * n,
        }
    )
    (tmp_path / "whole").mkdir()
    whole = _export_csv(tmp_path / "whole", frame)
    monkeypatch.setattr(savefile, "CHUNK_BYTES", 32 * 2**10)
    calls: list[tuple[int, bool, bool]] = []
    write_csv = pl.DataFrame.write_csv

    def recording(
        self: pl.DataFrame,
        file: object = None,
        *,
        include_bom: bool = False,
        include_header: bool = True,
        **kwargs: object,
    ) -> str | None:
        """Record the rows written, and whether with the BOM and the header."""
        calls.append((self.height, include_bom, include_header))
        return write_csv(
            self, file, include_bom=include_bom, include_header=include_header, **kwargs
        )

    monkeypatch.setattr(pl.DataFrame, "write_csv", recording)
    messages: list[dict] = []
    chunked = _export_csv(tmp_path, frame, messages=messages)
    assert chunked == whole
    done = _written(messages)
    sizes = [b - a for a, b in itertools.pairwise(done)]
    assert done[0] == 0
    assert sum(sizes) == n
    assert len(sizes) >= 2
    assert [(bom, header) for _, bom, header in calls] == [(True, True)] + [
        (False, False)
    ] * (len(calls) - 1)
    pieces = [rows for rows, _, _ in calls]
    if not nested:
        assert pieces == sizes
        return
    # The pieces of each chunk, in order.
    left = iter(pieces)
    for size in sizes:
        written = 0
        while written < size:
            rows = next(left)
            assert rows <= -(-size // savefile.JSON_PIECES)
            written += rows
        assert written == size
    assert next(left, None) is None


def test_no_rows_with_nested_columns_give_the_header_alone(tmp_path: Path) -> None:
    """A filter that keeps no row writes the header of the nested and binary columns alone."""
    frame = pl.DataFrame({"x": [0.0], "y": [1.0], "li": [[1]], "b": [b"\x01"]})
    spec, source = _nested_spec(tmp_path, frame)
    saved = _export(
        tmp_path,
        replace(spec, filters=[Filter("x", range=[5.0, 6.0])]),
        rows="filtered",
        columns=list(frame.columns),
        source=source,
        file_format="csv",
    )
    assert saved.height == 0
    assert saved.columns == ["index", "x", "y", "li", "b"]
