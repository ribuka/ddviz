"""The flags of the selected rows in the child: a step paints the rows its selection picks, across the source files, over the parts before (`ddviz.compute.selectionflags`, Issue #464)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from ddviz.compute.aggregate import INDEX, aggregate
from ddviz.compute.scan import scan_columns
from ddviz.compute.selection import selection_columns, selection_filter
from ddviz.compute.selectionflags import run_selection_flag
from ddviz.shared.manifest import read_manifest
from ddviz.shared.scatter import Filter, ScatterSpec, Selection, View
from ddviz.shared.tasks import SelectionFlagTask

#: The rows of each source file.
ROWS = [1100, 1300, 900]
BASE = "unselected"


def _frame() -> pl.DataFrame:
    """Return the rows of the 3 files: x with nulls, Color and Facet column of 2 levels, a categorical axis whose points stack, a column to filter."""
    rng = np.random.default_rng(4)
    n = sum(ROWS)
    x = rng.lognormal(0, 1, n)
    return pl.DataFrame(
        {
            "x": [None if i % 37 == 0 else float(v) for i, v in enumerate(x)],
            "y": rng.lognormal(0, 1, n),
            "c": rng.choice(["a", "b"], n),
            "g": rng.choice(["p", "q"], n),
            "k": rng.choice(["u", "v", "w"], n),
            # Few values, so that the points of a band stack.
            "s": rng.integers(0, 4, n).astype(float),
            "f": rng.uniform(0, 1, n),
        }
    )


@pytest.fixture
def frame() -> pl.DataFrame:
    """Return the rows of the 3 files (`_frame`)."""
    return _frame()


@pytest.fixture
def files(tmp_path: Path, frame: pl.DataFrame) -> dict[str, list[str]]:
    """Write a part per column and source file, as the column cache holds them."""
    found: dict[str, list[str]] = {}
    starts = np.cumsum([0, *ROWS])
    for column in frame.columns:
        for i in range(len(ROWS)):
            path = tmp_path / "cache" / f"{column}{i}.parquet"
            path.parent.mkdir(exist_ok=True)
            frame[starts[i] : starts[i + 1]].select(column).write_parquet(path)
            found.setdefault(column, []).append(str(path))
    return found


def _drawn(spec: ScatterSpec, selection: Selection) -> ScatterSpec:
    """Return the spec of the selection layer of `selection` over the drawn result of `spec`."""
    agg = aggregate(replace(spec, view=None, selection=None))
    view = View(
        x_ranges=[list(r) for r in agg.x_ranges],
        y_ranges=[list(r) for r in agg.y_ranges],
        levels=agg.all_levels,
        facets={"row": agg.levels["row"], "col": agg.levels["col"]},
        axis_levels=agg.axis_levels,
    )
    return replace(spec, view=view, selection=selection)


def _specs(files: dict[str, list[str]]) -> dict[str, ScatterSpec]:
    """Return a spec with a selection per kind of axis: numeric, log and categorical with stacks, colored, by Facet column and filtered."""
    base = ScatterSpec(
        files={c: files[c] for c in ("x", "y", "c", "g", "f")},
        x=["x"],
        y=["y"],
        color="c",
        row=None,
        col="g",
        width=400,
        height=300,
        hover=["x", "y"],
        filters=[Filter("f", range=[0.1, 0.9])],
    )
    numeric = _drawn(base, Selection("x", "y", [0.5, 3.0], [0.2, 2.5], col="q"))
    log = _drawn(replace(base, log_x=["x"], log_y=["y"]), Selection("x", "y", [-0.5, 0.4], [-1.0, 0.3], col="p"))
    banded = replace(
        base, files={c: files[c] for c in ("k", "s", "c", "g", "f")}, x=["k"], y=["s"], hover=["k", "s"], categorical=["k"]
    )
    categorical = _drawn(banded, Selection("k", "s", [0.6, 1.3], [0.5, 2.5], col="q"))
    return {"numeric": numeric, "log": log, "categorical": categorical}


def _picked(spec: ScatterSpec) -> list[int]:
    """Return the rows the selection of `spec` picks, as the selection table finds them."""
    return (
        scan_columns({c: spec.files[c] for c in selection_columns(spec)}, INDEX)
        .filter(*selection_filter(spec, INDEX))
        .collect()[INDEX]
        .to_list()
    )


def _paint(tmp_path: Path, label: str, spec: ScatterSpec, previous: list[str] | None) -> tuple[list[str], dict]:
    """Write the parts of the flag painted by the step of `spec` with `label` over `previous`; return them and the manifest."""
    key = len(list(tmp_path.glob("out*")))
    out = tmp_path / f"out{key}"
    out.mkdir()
    parts = [str(tmp_path / f"flag{key}" / f"{i}.parquet") for i in range(len(ROWS))]
    run_selection_flag(SelectionFlagTask("flag", BASE, label, spec, previous, parts, ROWS), out, lambda _: None)
    return parts, read_manifest(out)


def _values(parts: list[str]) -> list[str | None]:
    return pl.concat([pl.read_parquet(p) for p in parts])["flag"].to_list()


def _expected(paints: list[tuple[str, ScatterSpec]]) -> list[str]:
    """Return the values the steps paint over the base, computed apart."""
    values = [BASE] * sum(ROWS)
    for label, spec in paints:
        for i in _picked(spec):
            values[i] = label
    return values


@pytest.mark.parametrize("kind", ["numeric", "log", "categorical"])
def test_a_flag_holds_the_selected_rows_and_the_base_elsewhere(
    tmp_path: Path, files: dict[str, list[str]], kind: str
) -> None:
    """The rows the selection picks take the value, every other row (filtered out, not drawn) the base: a part per file of its rows, strings, no null."""
    spec = _specs(files)[kind]
    picked = _picked(spec)
    # Some rows of more than one file, not every row.
    assert 0 < len(picked) < sum(ROWS) // 4
    assert len({np.searchsorted(np.cumsum(ROWS), i, side="right") for i in picked}) > 1
    parts, manifest = _paint(tmp_path, "selected", spec, None)
    assert _values(parts) == _expected([("selected", spec)])
    for part, rows in zip(parts, ROWS, strict=True):
        written = pl.read_parquet(part)
        assert written.schema == pl.Schema({"flag": pl.String})
        assert written.height == rows
        assert written["flag"].null_count() == 0
        assert manifest["nonnull"][part] == rows


def test_the_later_step_wins_and_the_base_erases(tmp_path: Path, files: dict[str, list[str]]) -> None:
    """Steps of overlapping boxes painted in order, each over the parts before: the later step wins, and the base erases."""
    numeric = _specs(files)["numeric"]
    a = numeric
    b = replace(numeric, selection=Selection("x", "y", [1.5, 5.0], [1.0, 4.0], col="q"))
    c = replace(numeric, selection=Selection("x", "y", [1.0, 2.0], [0.1, 6.0], col="q"))
    erase = replace(numeric, selection=Selection("x", "y", [0.8, 1.2], [0.0, 10.0], col="q"))
    paints = [("selected", a), ("selected", b), ("C", c), (BASE, erase)]
    assert set(_picked(a)) & set(_picked(b)) and set(_picked(b)) & set(_picked(c))
    assert set(_picked(c)) & set(_picked(erase))
    previous = None
    for count, (label, spec) in enumerate(paints, start=1):
        previous, _ = _paint(tmp_path, label, spec, previous)
        assert _values(previous) == _expected(paints[:count])
    values = _values(previous)
    assert {"selected", "C", BASE} == set(values)
    assert all(values[i] == BASE for i in _picked(erase))


def test_a_step_reads_the_flag_as_the_steps_before_left_it(tmp_path: Path, files: dict[str, list[str]]) -> None:
    """A later step with the flag on Color (filtered to a level) reads it from the parts before, which it paints over."""
    numeric = _specs(files)["numeric"]
    first, _ = _paint(tmp_path, "selected", numeric, None)
    # The flag on Color, keeping its rows of ``selected`` alone.
    colored = replace(
        numeric,
        files={**numeric.files, "flag": first},
        color="flag",
        filters=[Filter("flag", levels=["selected"])],
    )
    later = _drawn(colored, Selection("x", "y", [0.0, 100.0], [0.0, 100.0], col="q"))
    picked = set(_picked(later))
    assert picked and picked <= set(_picked(numeric))
    expected = ["B" if i in picked else v for i, v in enumerate(_values(first))]
    painted, _ = _paint(tmp_path, "B", later, first)
    assert _values(painted) == expected
