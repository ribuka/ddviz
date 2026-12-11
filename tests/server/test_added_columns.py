"""The column list's tab of the columns added to the input: ``/api/columns?kind=added`` (Issue #635)."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient

from tests.server.test_source_columns import plot_body, write_parquet_file


@pytest.fixture
def data(tmp_path: Path) -> Path:
    """Return a folder of 2 files, 6 rows: numbers ``x`` and ``t``, a text ``label``; the files add ``source`` and ``filename``."""
    root = tmp_path / "data"
    for name, rows in (("a.parquet", range(3)), ("b.parquet", range(3, 6))):
        frame = pl.DataFrame({"x": [float(i) for i in rows], "t": [float(i % 3) for i in rows], "label": [f"p{i % 2}" for i in rows]})
        write_parquet_file(root / name, frame)
    return root


@pytest.fixture
def joined(tmp_path: Path) -> Path:
    """Return a table of 6 rows to join by rows: a number ``w`` and a text ``tag``."""
    frame = pl.DataFrame({"w": [0.5, 1.0, 2.0, 3.0, 4.0, 5.0], "tag": list("abcabc")})
    return write_parquet_file(tmp_path / "right.parquet", frame)


def _post(client: TestClient, path: str, body: dict) -> None:
    response = client.post(path, json=body)
    assert response.status_code == 200, response.text


def _add_every_kind(client: TestClient, joined: Path) -> None:
    """Join `joined` by rows, make a flag of each kind and transform the input's ``t``."""
    _post(client, "/api/join/source", {"paths": [str(joined)]})
    _post(client, "/api/join", {"kind": "rows"})
    _post(client, "/api/flags", {"column": "x", "op": "ge", "value": 2, "name": "x_flag"})
    _post(client, "/api/flags/expression", {"expr": 'pl.col("label") + "!"', "name": "expr_flag"})
    task = plot_body(client, {"x": ["x"], "y": ["x"]}, filters=[])["meta"]["task"]
    _post(client, "/api/selection", {"task": task, "panel": 0, "x_range": [0.5, 2.5], "y_range": [-100.0, 100.0]})
    _post(client, "/api/flags/selection", {"label": None, "base": None, "name": "painted"})
    _post(client, "/api/flags/duplicate", {"columns": ["label"], "name": "dup_flag"})
    _post(client, "/api/transforms", {"column": "t", "expr": 'pl.col("t") * 2'})


def _names(client: TestClient, **params: str) -> list[str]:
    found = client.get("/api/columns", params=params).json()
    assert found["matched"] == len(found["columns"])
    return [c["name"] for c in found["columns"]]


def test_the_tab_keeps_the_flags_the_joined_and_the_transformed_columns(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path, joined: Path
) -> None:
    """``kind=added`` lists the column transformed, the joined columns and the flags of every kind, in the list's order; the input's other columns, those the files add included, are left out."""
    with serve([data]) as client:
        _add_every_kind(client, joined)
        assert _names(client) == ["x", "t", "label", "source", "filename", "w", "tag", "x_flag", "expr_flag", "painted", "dup_flag"]
        assert _names(client, kind="added") == ["t", "w", "tag", "x_flag", "expr_flag", "painted", "dup_flag"]


def test_the_keywords_narrow_the_tab(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path, joined: Path
) -> None:
    """The keywords narrow ``kind=added`` as the other tabs: ``flag`` keeps the flags named so, not ``painted``; a word no added column holds keeps none."""
    with serve([data]) as client:
        _add_every_kind(client, joined)
        assert _names(client, kind="added", q="FLAG") == ["x_flag", "expr_flag", "dup_flag"]
        assert _names(client, kind="added", q="x flag") == ["x_flag", "expr_flag"]
        assert _names(client, kind="added", q="label") == []


def test_the_tab_is_empty_with_nothing_added(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """Before any column is added, ``kind=added`` lists none of the input's columns."""
    with serve([data]) as client:
        found = client.get("/api/columns", params={"kind": "added"}).json()
        assert (found["total"], found["matched"], found["columns"]) == (5, 0, [])


def test_a_column_restored_leaves_the_tab(serve: Callable[..., AbstractContextManager[TestClient]], data: Path) -> None:
    """A column transformed is in the tab until it is restored to its values in the files."""
    with serve([data]) as client:
        _post(client, "/api/transforms", {"column": "label", "expr": 'pl.col("label") + "!"'})
        assert _names(client, kind="added") == ["label"]
        _post(client, "/api/transforms/restore", {"column": "label"})
        assert _names(client, kind="added") == []
