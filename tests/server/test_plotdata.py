"""Tests of the plot's data as a file to save."""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient
from polars.testing import assert_frame_equal

from ddviz.server.plotdata import JOIN_ROWS, SELECTED, STATISTICS, file_name
from tests.server.test_source_columns import (
    plot_body,
    selected_table,
    write_parquet_file,
)

MOMENT = datetime(2026, 10, 30, 9, 5, 7, tzinfo=UTC)


@pytest.mark.parametrize(
    ("kind", "suffix"),
    [("", ""), (SELECTED, "_selected"), (JOIN_ROWS, "_join_rows"), (STATISTICS, "_statistics")],
)
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ([str(Path("data") / "run 1.parquet")], "run_1{}_20261030-090507.csv"),
        ([str(Path("data") / "lots")], "lots{}_20261030-090507.csv"),
        ([str(Path("data") / ".parquet")], "ddviz{}_20261030-090507.csv"),
        (
            [str(Path("data") / f"data_{i}.parquet") for i in (10, 2, 1)],
            "data_1_and_2_more{}_20261030-090507.csv",
        ),
    ],
)
def test_file_name_is_the_inputs_name_and_the_time(
    source: list[str],
    expected: str,
    kind: str,
    suffix: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The name is the input's without ``.parquet``, its unusable characters as ``_``, then the time.

    Several files are named by the first in reading order and how many more:
    they are listed, so they exist. The selected rows add ``_selected``
    before the time, the rows of a join ``_join_rows``.
    """
    monkeypatch.chdir(tmp_path)
    if len(source) > 1:
        for path in source:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).touch()
    name = file_name(source, "csv", MOMENT, kind)
    assert name == expected.format(suffix)


def _saved(client: TestClient, url: str, file_format: str, **fields: str) -> tuple[str, pl.DataFrame]:
    """Write a file of rows at `url` and fetch it; return its name and the file read back, a CSV as texts."""
    written = client.post(url, json={"format": file_format, "export": "t", **fields})
    assert written.status_code == 200, written.text
    found = written.json()
    fetched = client.get(f"/api/plot-data/file/{found['file']}")
    assert fetched.status_code == 200
    if file_format == "csv":
        return found["name"], pl.read_csv(io.BytesIO(fetched.content), infer_schema=False)
    return found["name"], pl.read_parquet(io.BytesIO(fetched.content))


#: The address of the file of the rows of both tables.
JOIN_ROWS_URL = "/api/plot-data/join-rows"
#: The keys of the dry run of `_tables`.
LOT_KEYS = [{"left": "lot", "right": "lot_id"}]


@pytest.fixture
def tables(tmp_path: Path) -> tuple[Path, Path]:
    """Return the input ``lots.parquet`` (``lot`` with a key twice, one missing on the right and a null) and the table to join by ``lot_id``."""
    left = write_parquet_file(
        tmp_path / "lots.parquet",
        pl.DataFrame({"lot": ["A", "A", "B", None], "x": [0.0, 1.0, 2.0, 3.0], "y": [0.0, 1.0, 2.0, 3.0]}),
    )
    right = write_parquet_file(tmp_path / "right.parquet", pl.DataFrame({"lot_id": ["A", "C", None]}))
    return left, right


def _join_rows() -> pl.DataFrame:
    """Return the key columns of the rows of both tables, matched by `LOT_KEYS`, worked out by hand."""
    index = pl.get_index_type()
    return pl.DataFrame(
        {
            "_joined": ["both", "both", "left_only", "left_only", "right_only", "right_only"],
            "index": pl.Series([0, 1, 2, 3, None, None], dtype=index),
            "index_joined": pl.Series([0, 0, None, None, 1, 2], dtype=index),
            "lot": ["A", "A", "B", None, None, None],
            "lot_id": ["A", "A", None, None, "C", None],
        }
    )


def _dry_run(client: TestClient, right: Path) -> None:
    """Read the table to join `right` and run the dry run of the join by `LOT_KEYS`."""
    client.post("/api/join/source", json={"paths": [str(right)]})
    checked = client.post("/api/join/check", json={"keys": LOT_KEYS})
    assert checked.status_code == 200, checked.text


def test_the_rows_of_both_tables_are_refused_before_a_dry_run(
    serve: Callable[..., AbstractContextManager[TestClient]], tables: tuple[Path, Path]
) -> None:
    """Before a dry run, the file of the rows of both tables is refused (409 ``no join check``)."""
    left, right = tables
    with serve([left]) as client:
        client.post("/api/join/source", json={"paths": [str(right)]})
        refused = client.post(JOIN_ROWS_URL, json={"format": "csv", "columns": "key", "export": "t"})
        assert (refused.status_code, refused.json()["detail"]) == (409, "no join check")


@pytest.mark.parametrize("file_format", ["parquet", "csv"])
def test_the_rows_of_both_tables_are_saved_after_a_dry_run(
    serve: Callable[..., AbstractContextManager[TestClient]], tables: tuple[Path, Path], file_format: str
) -> None:
    """After a dry run, the key columns of the rows of both tables come as a saved plot's file, named ``_join_rows``."""
    left, right = tables
    expected = _join_rows()
    with serve([left]) as client:
        _dry_run(client, right)
        name, found = _saved(client, JOIN_ROWS_URL, file_format, columns="key")
        assert re.fullmatch(rf"lots_join_rows_\d{{8}}-\d{{6}}\.{file_format}", name), name
        if file_format == "parquet":
            assert_frame_equal(found, expected)
        else:
            texts = pl.read_csv(io.BytesIO(expected.write_csv().encode()), infer_schema=False)
            assert_frame_equal(found, texts)


def test_every_column_of_the_rows_of_both_tables_is_saved_after_a_dry_run(
    serve: Callable[..., AbstractContextManager[TestClient]], tables: tuple[Path, Path]
) -> None:
    """After a dry run, every column of both tables comes after the key columns."""
    left, right = tables
    with serve([left]) as client:
        _dry_run(client, right)
        _, every = _saved(client, JOIN_ROWS_URL, "parquet", columns="all")
        assert every.columns == [*_join_rows().columns[:4], "lot_id", "x", "y"]


def test_a_selection_s_file_keeps_its_name_after_a_dry_run(
    serve: Callable[..., AbstractContextManager[TestClient]], tables: tuple[Path, Path]
) -> None:
    """After a dry run, a selection's file is still named ``_selected``."""
    left, right = tables
    with serve([left]) as client:
        _dry_run(client, right)
        task = plot_body(client, {"x": ["x"], "y": ["y"]})["meta"]["task"]
        selected_table(client, task)
        name, _ = _saved(client, "/api/plot-data/selection", "csv", columns="all")
        assert re.fullmatch(r"lots_selected_\d{8}-\d{6}\.csv", name), name


def test_the_rows_of_both_tables_are_refused_after_the_join(
    serve: Callable[..., AbstractContextManager[TestClient]], tables: tuple[Path, Path]
) -> None:
    """After the join that follows a dry run, the file of the rows of both tables is refused (409 ``already joined``)."""
    left, right = tables
    with serve([left]) as client:
        _dry_run(client, right)
        joined = client.post("/api/join", json={"kind": "key", "keys": LOT_KEYS})
        assert joined.status_code == 200, joined.text
        refused = client.post(JOIN_ROWS_URL, json={"format": "csv", "columns": "key", "export": "t"})
        assert (refused.status_code, refused.json()["detail"]) == (409, "already joined")
