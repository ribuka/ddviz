"""Tests of the large table's task of the selected rows and of every row (`ddviz.compute.tasks.largetable`, `ddviz.compute.tableframe`)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import polars as pl
import pyarrow.parquet as pq
import pytest
from awesome_datatable.formatting import format_value

from ddviz.compute.rowfilter import filter_conditions
from ddviz.compute.tableframe import parse_dtype
from ddviz.compute.tasks.columns import run_schema
from ddviz.shared.cache import SCHEMA
from ddviz.shared.manifest import read_manifest
from ddviz.shared.scatter import Filter, ScatterSpec, Selection
from ddviz.shared.tasks import SourceFiles, every_row_spec
from tests.compute.conftest import KEEP_SELECTED, SELECTED, RunTable

# Rows of the first file of the input; the second holds the others.
FIRST = 1000
# The columns of the table read here: from the source files (x and y, as a
# plot's columns in the column cache, n of two types, label missing from the
# second file, the file's name), and from parts (a flag column and a
# column a join added, both converted).
COLUMNS = ["x", "y", "n", "label", "filename", "flag", "joined_v"]


@pytest.fixture
def frame(scatter_frame: pl.DataFrame) -> pl.DataFrame:
    """Return `scatter_frame` with a second X, a count, a flag and a joined column; label missing in the second file's rows."""
    n = pl.int_range(pl.len())
    return scatter_frame.with_columns(
        (pl.col("x") * 2).alias("x2"),
        n.alias("n"),
        pl.when(pl.col("y") > 0).then(pl.lit("up")).otherwise(pl.lit("down")).alias("flag"),
        (n * 10).alias("joined_v"),
        pl.when(n < FIRST).then(pl.col("label")).alias("label"),
    )


@pytest.fixture
def table_input(tmp_path: Path, frame: pl.DataFrame) -> tuple[ScatterSpec, SourceFiles, dict[str, list[str]]]:
    """Write `frame` as an input of two files, its plot's columns as one file, and the flag and joined columns as parts, one per file.

    Returns the spec selecting a box on panel ``q`` of a plot of two X,
    colored, with a local filter on the color; the source files; the parts.
    """
    folder = tmp_path / "input"
    folder.mkdir()
    plain = frame.drop("flag", "joined_v")
    first, second = plain[:FIRST].with_columns(pl.col("n").cast(pl.Int32)), plain[FIRST:].drop("label")
    paths = [folder / "part-1.parquet", folder / "part-2.parquet"]
    first.write_parquet(paths[0], row_group_size=300)
    second.write_parquet(paths[1], row_group_size=300)
    schema = tmp_path / "schema"
    schema.mkdir()
    run_schema([str(p) for p in paths], schema, lambda _: None)
    found = read_manifest(schema)
    dtypes = {c["name"]: c["dtype"] for c in found["columns"]}
    source = SourceFiles(
        [str(p) for p in paths],
        found["rows"],
        str(schema / SCHEMA),
        {c: dtypes[c] for c in ("x", "y", "n", "label", "filename")},
        {"filename": "filename"},
    )
    parts = {}
    for column in ("flag", "joined_v"):
        files = [tmp_path / f"{column}-1.parquet", tmp_path / f"{column}-2.parquet"]
        frame.select(column)[:FIRST].write_parquet(files[0])
        frame.select(column)[FIRST:].write_parquet(files[1])
        parts[column] = [str(f) for f in files]
    plot = tmp_path / "plot.parquet"
    frame.select("x", "x2", "y", "color", "facet").write_parquet(plot, row_group_size=300)
    spec = ScatterSpec(
        files={c: [str(plot)] for c in ["x", "x2", "y", "color", "facet"]},
        x=["x", "x2"],
        y=["y"],
        color="color",
        row=None,
        col="facet",
        width=400,
        height=300,
        hover=["x", "x2", "y", "color", "facet"],
        filters=[Filter("color", levels=["a", "b"])],
        selection=Selection(x="x", y="y", x_range=[-1.0, 1.0], y_range=[-0.5, 1.5], col="q"),
    )
    return spec, source, parts


def _selected(frame: pl.DataFrame) -> pl.DataFrame:
    """Return the rows the spec of `table_input` selects, with their row number ``i``, found apart from the task."""
    return frame.with_row_index("i").filter(
        pl.col("x").is_between(-1.0, 1.0),
        pl.col("y").is_between(-0.5, 1.5),
        pl.col("facet") == "q",
        pl.col("color").is_in(["a", "b"]),
    )


def _cells(values: pl.Series) -> list[str | None]:
    """Return values as the large table shows them."""
    return [None if v is None else format_value(v) for v in values.to_list()]


def _read(run: RunTable, table: tuple, request: dict) -> dict:
    """Run a read of `COLUMNS` of `table_input` and return the manifest."""
    spec, source, parts = table
    plain = [c for c in COLUMNS if c not in parts]
    return run("read", spec, COLUMNS, request, parts=parts, source=replace(source, dtypes={c: source.dtypes[c] for c in plain if c != "filename"}))


def test_a_read_lists_every_selected_row_with_its_row_number_and_values(
    run_table_task: RunTable, table_input: tuple, frame: pl.DataFrame
) -> None:
    """The rows are those the selection picks, in row order, numbered by their row in the input; each column's values are the input's, whether read from the source files (of two types, missing from a file, added) or from parts."""
    request = {"seq": 3, "rows": [0, 5000], "columns": [0, len(COLUMNS)], "view": KEEP_SELECTED}
    response = _read(run_table_task, table_input, request)["response"]
    rows = _selected(frame)
    assert {r < FIRST for r in rows["i"]} == {True, False}
    assert response["seq"] == 3
    assert response["total_rows"] == rows.height
    assert response["rows"] == [0, rows.height]
    assert response["row_numbers"] == rows["i"].to_list()
    assert [c["name"] for c in response["columns"]] == COLUMNS
    names = ["part-1" if i < FIRST else "part-2" for i in rows["i"]]
    expected = {**{c: _cells(rows[c]) for c in COLUMNS if c != "filename"}, "filename": names}
    assert dict(zip(COLUMNS, response["cells"], strict=True)) == expected


def test_a_range_of_columns_reads_those_columns_of_the_table(
    run_table_task: RunTable, table_input: tuple, frame: pl.DataFrame
) -> None:
    """The task reads its columns, the table's from the request's first column on, and answers the table's count of columns."""
    spec, source, parts = table_input
    request = {"seq": 1, "rows": [2, 4], "columns": [10, 12], "view": KEEP_SELECTED}
    found = run_table_task("read", spec, ["n", "flag"], request, parts={"flag": parts["flag"]}, source=replace(source, dtypes={"n": "Int64"}), total=40)
    response = found["response"]
    rows = _selected(frame)[2:4]
    assert response["total_columns"] == 40
    assert response["row_numbers"] == rows["i"].to_list()
    assert [c["name"] for c in response["columns"]] == ["n", "flag"]
    assert response["cells"] == [_cells(rows["n"]), _cells(rows["flag"])]


def test_a_sort_and_a_range_filter_work_within_the_selected_rows(
    run_table_task: RunTable, table_input: tuple, frame: pl.DataFrame
) -> None:
    """Sorted by n descending and filtered on a range of y, the rows are the selected ones in that range, in that order; a second read uses the cache made by the first."""
    view = {
        "sort": {"column": "n", "descending": True},
        "filters": {"equals": {SELECTED: ["true"]}, "ranges": {"y": ["0", "1"]}},
    }
    request = {"seq": 1, "rows": [0, 5000], "columns": [0, len(COLUMNS)], "view": view}
    rows = _selected(frame).filter(pl.col("y").is_between(0.0, 1.0)).sort("n", descending=True, nulls_last=True, maintain_order=True)
    for _ in range(2):
        response = _read(run_table_task, table_input, request)["response"]
        assert response["total_rows"] == rows.height
        assert response["row_numbers"] == rows["i"].to_list()
        assert response["cells"][COLUMNS.index("n")] == _cells(rows["n"])


def test_a_sort_puts_missing_values_last_and_keeps_the_order_of_ties(
    run_table_task: RunTable, table_input: tuple, frame: pl.DataFrame
) -> None:
    """Sorted by label (missing in the second file's rows) ascending, the missing labels come last in row order; sorted by flag, its ties keep row order."""
    for column in ("label", "flag"):
        view = {"sort": {"column": column, "descending": False}, "filters": {"equals": {SELECTED: ["true"]}}}
        request = {"seq": 1, "rows": [0, 5000], "columns": [0, len(COLUMNS)], "view": view}
        response = _read(run_table_task, table_input, request)["response"]
        rows = _selected(frame).sort(column, nulls_last=True, maintain_order=True)
        assert response["row_numbers"] == rows["i"].to_list(), column


def test_the_summary_of_a_column_counts_the_selected_rows(
    run_table_task: RunTable, table_input: tuple, frame: pl.DataFrame
) -> None:
    """A summary counts the selected rows only: its rows are their count, its histogram counts their values, and its missing values are theirs; the hidden column's filter is not one of the table's."""
    spec, source, _ = table_input
    request = {"seq": 7, "column": 0, "view": KEEP_SELECTED}
    found = run_table_task("stats", spec, ["n"], request, source=replace(source, dtypes={"n": "Int64"}), total=7)
    response = found["response"]
    rows = _selected(frame)
    assert response["seq"] == 7
    assert response["column"]["name"] == "n"
    assert response["rows"] == rows.height
    assert response["nulls"] == 0
    assert sum(b["count"] for b in response["histogram"]["bins"]) == rows.height
    assert all(b["in_filter"] for b in response["histogram"]["bins"])
    labels = run_table_task("stats", spec, ["label"], request, source=replace(source, dtypes={"label": "String"}))
    assert labels["response"]["rows"] == rows.height
    assert labels["response"]["nulls"] == rows["label"].null_count() > 0


def test_the_summary_marks_the_bins_of_the_tables_own_filter(
    run_table_task: RunTable, table_input: tuple, frame: pl.DataFrame
) -> None:
    """A range filter of the table on the summary's column marks the bins it keeps, and the counts stay those of every selected row."""
    spec, source, _ = table_input
    view = {"filters": {"equals": {SELECTED: ["true"]}, "ranges": {"n": ["0", "999"]}}}
    request = {"seq": 7, "column": 0, "view": view}
    response = run_table_task("stats", spec, ["n"], request, source=replace(source, dtypes={"n": "Int64"}))["response"]
    bins = response["histogram"]["bins"]
    assert sum(b["count"] for b in bins) == _selected(frame).height
    assert {b["in_filter"] for b in bins} == {True, False}


def test_a_view_that_does_not_fit_a_column_is_an_error_of_the_request(
    run_table_task: RunTable, table_input: tuple
) -> None:
    """A range filter on a text column, or a bound that is no number, is answered as an error, not read."""
    for filters in ({"ranges": {"label": ["a", None]}}, {"ranges": {"n": ["abc", None]}}):
        view = {"filters": {**filters, "equals": {SELECTED: ["true"]}}}
        request = {"seq": 1, "rows": [0, 10], "columns": [0, len(COLUMNS)], "view": view}
        found = _read(run_table_task, table_input, request)
        assert set(found) == {"kind", "error"}, filters


def test_a_selection_without_rows_reads_no_row(run_table_task: RunTable, table_input: tuple) -> None:
    """A box where no row is gives no rows and empty columns."""
    spec, source, parts = table_input
    empty = replace(spec, selection=replace(spec.selection, x_range=[50.0, 60.0]))
    request = {"seq": 1, "rows": [0, 100], "columns": [0, len(COLUMNS)], "view": KEEP_SELECTED}
    response = _read(run_table_task, (empty, source, parts), request)["response"]
    assert response["total_rows"] == 0
    assert response["row_numbers"] == []
    assert response["cells"] == [[] for _ in COLUMNS]


@pytest.mark.usefixtures("no_os_time_zones")
def test_a_column_with_a_time_zone_reads_the_time_on_its_zones_clock(
    run_table_task: RunTable, tmp_path: Path, time_zone_frame: pl.DataFrame
) -> None:
    """The table of every row reads columns of times with a time zone (us and ms) as the time on the column's zone's clock, without the offset, and their nulls, with no time zone data of the OS (as on Windows; Issue #567)."""
    path = tmp_path / "zones.parquet"
    time_zone_frame.write_parquet(path)
    schema = tmp_path / "schema"
    schema.mkdir()
    run_schema([str(path)], schema, lambda _: None)
    found = read_manifest(schema)
    columns = list(time_zone_frame.columns)
    dtypes = {c["name"]: c["dtype"] for c in found["columns"] if c["name"] in columns}
    source = SourceFiles([str(path)], found["rows"], str(schema / SCHEMA), dtypes, {})
    request = {"seq": 1, "rows": [0, 10], "columns": [0, len(columns)], "view": {}}
    response = run_table_task("read", every_row_spec([], {}), columns, request, source=source, selected="")["response"]
    assert response["cells"] == [["2026-01-01 09:00:00", None], ["2025-12-31 19:00:00", None]]


# Conditions of the local filter of the table of every row: a range of a
# numeric column, and levels of a categorical one.
FILTERS = [Filter("x", range=[-1.0, 0.5]), Filter("color", levels=["a", "c"])]


def _every_row(run: RunTable, table: tuple, filters: list[Filter], view: dict) -> dict:
    """Read every row of `COLUMNS` of `table_input` in the table of every row passing `filters`; return the response."""
    spec, source, parts = table
    files = {f.column: spec.files[f.column] for f in filters}
    plain = [c for c in COLUMNS if c not in parts]
    request = {"seq": 2, "rows": [0, 10**6], "columns": [0, len(COLUMNS)], "view": view}
    found = run(
        "read",
        every_row_spec(filters, files),
        COLUMNS,
        request,
        parts=parts,
        source=replace(source, dtypes={c: source.dtypes[c] for c in plain if c != "filename"}),
        selected=SELECTED if filters else "",
    )
    return found["response"]


def _expected(response: dict, rows: pl.DataFrame) -> None:
    """Check that `response` lists `rows` (with their row number ``i``), every column's values the input's."""
    assert response["total_rows"] == rows.height
    assert response["row_numbers"] == rows["i"].to_list()
    names = ["part-1" if i < FIRST else "part-2" for i in rows["i"]]
    expected = {**{c: _cells(rows[c]) for c in COLUMNS if c != "filename"}, "filename": names}
    assert dict(zip(COLUMNS, response["cells"], strict=True)) == expected


def test_the_table_of_every_row_lists_the_rows_that_pass_the_local_filter(
    run_table_task: RunTable, table_input: tuple, frame: pl.DataFrame
) -> None:
    """With a range and levels of the local filter, the rows are those that pass it, found apart with polars (`filter_conditions`), numbered by their row in the input, from both files; no plot is needed and the missing colors of the plot's role stay out only by the condition."""
    response = _every_row(run_table_task, table_input, FILTERS, KEEP_SELECTED)
    rows = frame.with_row_index("i").filter(*filter_conditions(FILTERS))
    assert {r < FIRST for r in rows["i"]} == {True, False}
    _expected(response, rows)


def test_the_table_of_every_row_without_a_condition_lists_every_row(
    run_table_task: RunTable, table_input: tuple, frame: pl.DataFrame
) -> None:
    """Without a condition, the table has no hidden column: its rows are every row of the input, a row of a missing color among them, and a sort of the table orders them all."""
    response = _every_row(run_table_task, table_input, [], {})
    _expected(response, frame.with_row_index("i"))
    view = {"sort": {"column": "n", "descending": True}}
    response = _every_row(run_table_task, table_input, [], view)
    assert response["row_numbers"] == list(range(frame.height))[::-1]


def test_the_summary_of_the_table_of_every_row_counts_its_rows(
    run_table_task: RunTable, table_input: tuple, frame: pl.DataFrame
) -> None:
    """A summary of the table of every row counts the rows that pass the local filter, and every row without a condition."""
    spec, source, _ = table_input
    n = replace(source, dtypes={"n": "Int64"})
    files = {f.column: spec.files[f.column] for f in FILTERS}
    request = {"seq": 4, "column": 0, "view": KEEP_SELECTED}
    found = run_table_task("stats", every_row_spec(FILTERS, files), ["n"], request, source=n)
    assert found["response"]["rows"] == frame.filter(*filter_conditions(FILTERS)).height
    request = {"seq": 5, "column": 0, "view": {}}
    found = run_table_task("stats", every_row_spec([], {}), ["n"], request, source=n, selected="")
    assert found["response"]["rows"] == frame.height


def test_the_information_lists_the_columns_with_their_types_and_filters(
    run_table_task: RunTable, table_input: tuple
) -> None:
    """The columns are those given, in their order, each with its type's label and the kind of filter it takes; the hidden column is not among them."""
    spec, source, _ = table_input
    dtypes = {
        "x": "Float64",
        "n": "Int64",
        "label": "String",
        "when": "Datetime(time_unit='us', time_zone=None)",
        "kind": "Categorical",
        "ok": "Boolean",
        "items": "List(Int64)",
    }
    found = run_table_task("info", spec, list(dtypes), {}, source=source, dtypes=dtypes)
    columns = found["response"]["columns"]
    assert [(c["name"], c["type"], c["filter"]) for c in columns] == [
        ("x", "f64", "number"),
        ("n", "i64", "number"),
        ("label", "str", "text"),
        ("when", "datetime[μs]", "datetime"),
        ("kind", "cat", "choice"),
        ("ok", "bool", "choice"),
        ("items", "list[i64]", None),
    ]


def test_a_type_is_read_from_its_text() -> None:
    """The text of a polars type gives the type back, nested and with parameters; other text is refused without being run."""
    for dtype in (
        pl.Float64(),
        pl.String(),
        pl.Datetime("ns", "Asia/Tokyo"),
        pl.Duration("ms"),
        pl.Enum(["a", "b"]),
        pl.List(pl.Int32()),
        pl.Array(pl.Float32(), 3),
        pl.Struct({"a": pl.Int64(), "b": pl.List(pl.String())}),
        pl.Decimal(10, 2),
    ):
        assert parse_dtype(str(dtype)) == dtype
    for text in ("print('x')", "Float64(", "__import__('os')", "1 + 2"):
        with pytest.raises(ValueError, match="not a polars type|unexpected text"):
            parse_dtype(text)


def test_reads_in_one_process_answer_their_own_columns_and_rows(
    run_table_task: RunTable, table_input: tuple, frame: pl.DataFrame
) -> None:
    """The reader one read keeps in the process answers no read of other columns or of another box: each read answers its own columns and rows, and the first read again reads as before."""
    spec, source, parts = table_input
    plain = replace(source, dtypes={"n": "Int64", "x": source.dtypes["x"]})
    request = {"seq": 1, "rows": [0, 4], "columns": [0, 2], "view": KEEP_SELECTED}
    other = replace(spec, selection=replace(spec.selection, x_range=[0.0, 1.0]))
    reads = [
        (spec, ["n", "flag"], _selected(frame)),
        (spec, ["x", "n"], _selected(frame)),
        (other, ["x", "n"], _selected(frame).filter(pl.col("x") >= 0)),
        (spec, ["n", "flag"], _selected(frame)),
    ]
    for read_spec, columns, rows in reads:
        found = run_table_task("read", read_spec, columns, request, parts={"flag": parts["flag"]}, source=plain)
        response = found["response"]
        assert response["row_numbers"] == rows["i"][:4].to_list()
        assert response["cells"] == [_cells(rows[c][:4]) for c in columns]


def _spoil_last_group(path: Path) -> None:
    """Overwrite the pages of the last row group of every column of the Parquet file `path`: reading its values fails, while its footer still reads."""
    meta = pq.ParquetFile(path).metadata
    group = meta.row_group(meta.num_row_groups - 1)
    with path.open("r+b") as file:
        for i in range(group.num_columns):
            chunk = group.column(i)
            file.seek(chunk.dictionary_page_offset or chunk.data_page_offset)
            file.write(b"\xff" * chunk.total_compressed_size)


def _one_file_input(tmp_path: Path, frame: pl.DataFrame, plain: str, cached: list[str]) -> tuple[SourceFiles, dict[str, list[str]]]:
    """Write column `plain` of `frame` as an input of one file, and the columns `cached` as parts of the column cache, a file each; all in row groups of 100 rows.

    Returns the source files and the parts.
    """
    folder = tmp_path / "input"
    folder.mkdir()
    data = folder / "data.parquet"
    frame.select(plain).write_parquet(data, row_group_size=100)
    schema = tmp_path / "schema"
    schema.mkdir()
    run_schema([str(data)], schema, lambda _: None)
    found = read_manifest(schema)
    dtypes = {c["name"]: c["dtype"] for c in found["columns"]}
    source = SourceFiles([str(data)], found["rows"], str(schema / SCHEMA), {plain: dtypes[plain]}, {})
    parts = {}
    for i, column in enumerate(cached):
        part = tmp_path / f"part-{i}.parquet"
        frame.select(column).write_parquet(part, row_group_size=100)
        parts[column] = [str(part)]
    return source, parts


@pytest.mark.parametrize("filters", [[], [Filter("x", range=[0.0, 49.0])]], ids=["every row", "local filter"])
def test_a_read_counts_the_rows_of_the_table_without_reading_the_values_of_rows_it_does_not_read(
    run_table_task: RunTable, tmp_path: Path, filters: list[Filter]
) -> None:
    """A read of the first rows of columns of a source file beside a flag column and a joined column (two files of the column cache) reads no value of the last row group of any of those files, which cannot be read: the reader counts the rows of the table without reading the input whole (Issue #703). The rows are every row of the input, or those that pass the local filter, read through the plot's column."""
    frame = pl.DataFrame({"x": [float(i) for i in range(300)]}).with_columns(
        pl.when(pl.col("x") % 3 == 0).then(pl.lit("three")).otherwise(pl.lit("other")).alias("flag"),
        (pl.col("x") * 10).cast(pl.Int64).alias("joined_v"),
    )
    source, parts = _one_file_input(tmp_path, frame, "x", ["flag", "joined_v"])
    plot = tmp_path / "plot.parquet"
    frame.select("x").write_parquet(plot)
    for path in (*source.paths, *(p[0] for p in parts.values())):
        _spoil_last_group(Path(path))
    with pytest.raises(pl.exceptions.ComputeError):
        pl.read_parquet(parts["flag"])
    columns = ["x", "flag", "joined_v"]
    request = {"seq": 1, "rows": [0, 50], "columns": [0, 3], "view": KEEP_SELECTED if filters else {}}
    spec = every_row_spec(filters, {"x": [str(plot)]} if filters else {})
    read = run_table_task("read", spec, columns, request, parts=parts, source=source, selected=SELECTED if filters else "")
    response = read["response"]
    assert response["total_rows"] == (50 if filters else 300)
    assert response["row_numbers"] == list(range(50))
    assert response["cells"] == [_cells(frame[c][:50]) for c in columns]


def test_columns_named_like_the_row_indexes_of_the_scans_read_their_values(run_table_task: RunTable, tmp_path: Path) -> None:
    """A column of the source file and a flag column named as the frame's row indexes would be named without them (``__ddviz_count0`` and ``__ddviz_count1``) read their own values and count every row: the row indexes take names no column of the table starts with."""
    first, second = "__ddviz_count0", "__ddviz_count1"
    frame = pl.DataFrame({first: [float(i) for i in range(300)], second: [f"v{i % 7}" for i in range(300)]})
    source, parts = _one_file_input(tmp_path, frame, first, [second])
    columns = [first, second]
    request = {"seq": 1, "rows": [100, 250], "columns": [0, 2], "view": {}}
    read = run_table_task("read", every_row_spec([], {}), columns, request, parts=parts, source=source, selected="")
    response = read["response"]
    assert response["total_rows"] == 300
    assert response["row_numbers"] == list(range(100, 250))
    assert response["cells"] == [_cells(frame[c][100:250]) for c in columns]
