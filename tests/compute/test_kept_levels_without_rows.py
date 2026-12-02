"""A view of another filter finds the levels without rows of the color and symbol columns that keep the levels of every row (Issue #449)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import polars as pl

from ddviz.compute.aggregate import aggregate
from ddviz.shared.missing import MISSING
from ddviz.shared.scatter import Filter, ScatterSpec, View

N = 120


def _spec(tmp_path: Path, **changes: object) -> ScatterSpec:
    """Return a spec of x against y with the color and symbol ``s``, which keep the levels of every row.

    The rows of ``c`` = ``a`` have ``s`` ``p`` or ``q``; those of ``b``
    have ``r`` or a missing value.
    """
    frame = pl.DataFrame(
        {
            "x": [float(i) for i in range(N)],
            "y": [float(i % 5) for i in range(N)],
            "c": ["a" if i % 2 == 0 else "b" for i in range(N)],
            "s": [
                ("p" if i % 4 == 0 else "q") if i % 2 == 0 else ("r" if i % 3 else None)
                for i in range(N)
            ],
        }
    )
    path = tmp_path / "levels.parquet"
    frame.write_parquet(path)
    spec = ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["x"],
        y=["y"],
        color="s",
        row=None,
        col=None,
        width=300,
        height=200,
        hover=["x", "y", "s"],
        symbol="s",
        null_roles=["color", "symbol"],
        keep_unfiltered_color_levels=True,
        keep_unfiltered_symbol_levels=True,
    )
    return replace(spec, **changes)


def _view(spec: ScatterSpec, filters: list[Filter], **view: object) -> ScatterSpec:
    """Return the spec of a view of `spec`'s overview with `filters`, zoomed to x in [0, 10]."""
    levels = aggregate(spec).all_levels
    return replace(
        spec,
        filters=filters,
        view=View(x_ranges=[[0.0, 10.0]], y_ranges=[None], levels=levels, **view),
    )


def test_a_view_finds_the_kept_levels_without_rows_of_its_filter(tmp_path: Path) -> None:
    """Over every row the levels are p, q, r and the missing one; the rows of ``a`` have neither r nor a missing value, those of ``b`` neither p nor q."""
    spec = _spec(tmp_path)
    assert aggregate(spec).all_levels["color"] == ["p", "q", "r", MISSING]
    of_a = aggregate(_view(spec, [Filter("c", levels=["a"])], find_empty_levels=True))
    assert of_a.empty_levels == {"color": [2, 3], "symbol": [2, 3]}
    of_b = aggregate(_view(spec, [Filter("c", levels=["b"])], find_empty_levels=True))
    assert of_b.empty_levels == {"color": [0, 1], "symbol": [0, 1]}


def test_only_the_roles_that_keep_the_levels_of_every_row_have_them(tmp_path: Path) -> None:
    """The color's levels found among the rows of the filter have rows: the symbol's alone are told."""
    spec = _spec(tmp_path, keep_unfiltered_color_levels=False)
    found = aggregate(_view(spec, [Filter("c", levels=["a"])], find_empty_levels=True))
    assert found.empty_levels == {"color": [], "symbol": [2, 3]}


def test_the_levels_known_are_carried_and_the_overview_has_none(tmp_path: Path) -> None:
    """A view that knows them carries them without a pass; the overview and a view that neither asks for nor knows them have none."""
    spec = _spec(tmp_path)
    assert aggregate(spec).empty_levels is None
    filters = [Filter("c", levels=["a"])]
    known = {"color": [1], "symbol": []}
    assert aggregate(_view(spec, filters, empty_levels=known)).empty_levels == known
    assert aggregate(_view(spec, filters)).empty_levels is None
