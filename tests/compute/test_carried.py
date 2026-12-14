"""An overview that carries what an open result found (`ddviz.shared.scatter.ScatterSpec.carried`) draws what it would find itself, without finding it again (Issue #734)."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import asdict, is_dataclass, replace
from itertools import count
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from ddviz.compute import aggregate as aggregate_module
from ddviz.compute.aggregate import Aggregation, aggregate
from ddviz.compute.tasks.plot import run_plot
from ddviz.server.derive import LOOKS, carried
from ddviz.shared.manifest import PlotManifest
from ddviz.shared.scatter import (
    RANGE_EXCLUDED,
    RANGE_EXCLUDED_LABEL,
    RANGE_INCLUDED_LABEL,
    BarSpec,
    Binning,
    Filter,
    Histogram,
    RefStat,
    ScatterSpec,
    Smoothing,
)

N = 600
# Small row groups, so that the rows are read in many parts.
ROW_GROUP = 50
# What the overview finds (`ddviz.compute.found.Found`), as the result tells it.
FOUND = (
    "x_auto",
    "y_auto",
    "levels",
    "all_levels",
    "cuts",
    "color_range",
    "axis_levels",
    "nonpositive",
)
# What a carried result is compared on: what is found, the ranges the points
# span, the elements and the bins.
COMPARED = (
    *FOUND,
    "x_ranges",
    "y_ranges",
    "x_shown_auto",
    "y_shown_auto",
    "boxes",
    "smooths",
    "hists",
    "bars",
    "ref_stats",
)
# The elements of a plot of a numeric x and y.
NUMERIC_ELEMENTS = {
    "smooth": Smoothing("ols"),
    "hist": Histogram(),
    "ref_stats": [RefStat("y", moments=True, quantiles=[50.0], sigma=1.0)],
}


@pytest.fixture
def path(tmp_path: Path) -> Path:
    """Write the rows of the tests in row groups of `ROW_GROUP` rows and return the file.

    ``x`` and ``y`` are numeric with a few nulls (``x`` has values not
    positive); ``c`` numeric; ``g`` three levels with nulls; ``f`` the facet,
    whose level ``r`` holds only rows of an ``x`` above 1.5; ``k`` a
    categorical x; ``range_excluded`` flags the rows of an ``|y|`` above 2.
    """
    rng = np.random.default_rng(734)
    x = rng.normal(size=N)
    y = rng.normal(size=N) + 0.5 * x
    g = rng.choice(["a", "b", "c"], size=N).astype(object)
    g[rng.random(N) < 0.05] = None
    frame = pl.DataFrame(
        {
            "x": x,
            "y": y,
            "c": rng.normal(size=N),
            "g": g,
            "f": np.where(x > 1.5, "r", rng.choice(["p", "q"], size=N)),
            "k": rng.choice(["u", "v", "w"], size=N),
            RANGE_EXCLUDED: np.where(
                np.abs(y) > 2, RANGE_EXCLUDED_LABEL, RANGE_INCLUDED_LABEL
            ),
        }
    ).with_columns(
        pl.when(pl.int_range(pl.len()) % 97 == 0).then(None).otherwise(pl.col("x")).alias("x"),
        pl.when(pl.int_range(pl.len()) % 89 == 0).then(None).otherwise(pl.col("y")).alias("y"),
    )
    out = tmp_path / "carried.parquet"
    frame.write_parquet(out, row_group_size=ROW_GROUP)
    return out


def _spec(path: Path, **fields: object) -> ScatterSpec:
    """Return a spec of x × y over the rows of `path`, with `fields`."""
    columns = ["x", "y", "c", "g", "f", "k", RANGE_EXCLUDED]
    return ScatterSpec(
        files={c: [str(path)] for c in columns},
        **{
            "x": ["x"],
            "y": ["y"],
            "color": None,
            "row": None,
            "col": None,
            "width": 300,
            "height": 200,
            "hover": ["x", "y"],
            **fields,
        },
    )


CASES = {
    "plain": {"color": "g", "col": "f", **NUMERIC_ELEMENTS},
    # The filter leaves no row of the facet level r.
    "filter": {
        "color": "g",
        "col": "f",
        "filters": [Filter("x", range=[-1.0, 1.0])],
        **NUMERIC_ELEMENTS,
    },
    "range_exclude": {
        "color": "g",
        "col": "f",
        "range_exclude": RANGE_EXCLUDED,
        **NUMERIC_ELEMENTS,
    },
    "color_by_rows": {
        "color": "c",
        "binned": {"color": Binning(4)},
        "col": "f",
        **NUMERIC_ELEMENTS,
    },
    # The page hovers the color column of a gradient, which colors the pixels.
    "gradient": {"color": "c", "gradient": True, "hover": ["x", "y", "c"], **NUMERIC_ELEMENTS},
    "categorical_axis": {
        "x": ["k"],
        "categorical": ["k"],
        "color": "g",
        "box": True,
        "bar": BarSpec(),
        "ref_stats": [RefStat("y", moments=True, quantiles=[50.0], sigma=1.0)],
    },
    "log_axis": {"color": "g", "log_x": ["x"], **NUMERIC_ELEMENTS},
    "null_rows": {"color": "g", "null_roles": ["color"], **NUMERIC_ELEMENTS},
}


@pytest.fixture
def drawn(tmp_path: Path) -> Callable[[ScatterSpec], PlotManifest]:
    """Return a function that draws a spec as the worker does (`run_plot`) and returns the result's manifest."""
    runs = count()

    def draw(spec: ScatterSpec) -> PlotManifest:
        out = tmp_path / f"run-{next(runs)}"
        out.mkdir()
        run_plot(spec, out, lambda _: None)
        return PlotManifest.read(out)

    return draw


def _carrying(spec: ScatterSpec, manifest: PlotManifest) -> ScatterSpec:
    """Return `spec` with what it carries from `manifest` (`carried`), as the worker gets it: through JSON."""
    found = carried(spec, [manifest, None])
    assert found is not None
    sent = json.loads(json.dumps(replace(spec, carried=found).to_dict()))
    return ScatterSpec.from_dict(sent)


def _close(a: object, b: object) -> bool:
    """Return whether two values are the same, their dataclasses as dicts, tuples as lists and floats to a relative 1e-9."""
    if is_dataclass(a) and not isinstance(a, type):
        a = asdict(a)
    if is_dataclass(b) and not isinstance(b, type):
        b = asdict(b)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_close(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_close(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, float) and isinstance(b, float):
        return (math.isnan(a) and math.isnan(b)) or math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
    return type(a) is type(b) and a == b


def _assert_same(carrying: Aggregation, finding: Aggregation, names: tuple[str, ...]) -> None:
    """Assert that two results are the same in `names`.

    The floats to a relative 1e-9: the streaming sums of an aggregation
    differ in their last bits from run to run, as their parts are added in
    another order.
    """
    for name in names:
        assert _close(getattr(carrying, name), getattr(finding, name)), name


@pytest.mark.parametrize("case", list(CASES))
def test_a_carried_overview_draws_what_it_would_find(
    path: Path, drawn: Callable[[ScatterSpec], PlotManifest], case: str
) -> None:
    """With another point size, the overview that carries the first result's ranges, levels and elements draws the same as one that finds them."""
    spec = _spec(path, **CASES[case])
    larger = replace(spec, shape_size=7)
    carrying = aggregate(_carrying(larger, drawn(spec)))
    finding = aggregate(larger)
    _assert_same(carrying, finding, COMPARED)
    assert carrying.bins.equals(finding.bins)


# A value other than the default of each field of `LOOKS` the page sets on
# a plot. A view, a selection and what is carried are no setting of the
# page: they are tasks of another kind (`ddviz.server.derive`).
LOOK_VALUES = {
    "width": 500,
    "height": 400,
    "margin_left": 90,
    "margin_bottom": 70,
    "hover": ["x", "y", "c", "g"],
    "hover_bytes": 10_000,
    "colors": ["#ff0000", "#00ff00"],
    "wrap_cols": 2,
    "points": False,
    "box": True,
    "smooth": Smoothing("gcv"),
    "hist": Histogram("y", 20),
    "bar": BarSpec("sum"),
    "line_width": 3,
    "line_aggregation": "mean",
    "shape_size": 9,
    "shape_sizes": {"a": 11},
    "level_shapes": {"a": "square"},
    "ref_stats": [RefStat("y", moments=True, quantiles=[10.0, 90.0], sigma=3.0)],
}
NOT_SET_BY_THE_PAGE = {"view", "selection", "carried"}


def test_every_look_has_a_value() -> None:
    """Each field of `LOOKS` has a value in `LOOK_VALUES`, or is no setting of the page: a field added to `LOOKS` is checked too."""
    assert set(LOOK_VALUES) == LOOKS - NOT_SET_BY_THE_PAGE


@pytest.mark.parametrize("field", list(LOOK_VALUES))
def test_a_look_does_not_change_what_is_found(path: Path, field: str) -> None:
    """Another value of a field of `LOOKS` finds the same ranges, levels, cuts, color scale and log axes not positive: so a result can carry them."""
    spec = _spec(
        path,
        color="c",
        binned={"color": Binning(3)},
        col="f",
        filters=[Filter("x", range=[-1.0, 1.0])],
        log_y=["y"],
    )
    _assert_same(
        aggregate(replace(spec, **{field: LOOK_VALUES[field]})), aggregate(spec), FOUND
    )


def _stages(spec: ScatterSpec) -> list[str]:
    """Aggregate a spec and return the stages it went through; a pass over the log axes fails the test."""

    def no_pass(spec: ScatterSpec) -> None:
        raise AssertionError("the log axes were scanned again")

    went: list[str] = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(aggregate_module, "log_axes", no_pass)
        aggregate(spec, progress=went.append)
    return went


ELEMENT_SPEC = {
    "color": "c",
    "binned": {"color": Binning(5)},
    "col": "f",
    "filters": [Filter("c", range=[-1.0, 1.0])],
    "log_y": ["y"],
    "smooth": Smoothing("gcv"),
    "hist": Histogram(),
    "ref_stats": [RefStat("x", moments=True)],
}
BAR_SPEC = {"x": ["k"], "categorical": ["k"], "color": "g", "box": True, "bar": BarSpec()}


@pytest.mark.parametrize(
    ("fields", "change", "found"),
    [
        (ELEMENT_SPEC, {"shape_size": 7}, []),
        (BAR_SPEC, {"shape_size": 7}, []),
        (ELEMENT_SPEC, {"line_width": 2}, ["lines"]),
        (ELEMENT_SPEC, {"smooth": Smoothing("ols")}, ["smooth"]),
        (ELEMENT_SPEC, {"hist": Histogram(bins=20)}, ["hist"]),
        (ELEMENT_SPEC, {"ref_stats": [RefStat("x", moments=True, quantiles=[50.0])]}, ["ref_stats"]),
        (BAR_SPEC, {"bar": BarSpec("median")}, ["bar"]),
    ],
)
def test_a_carried_overview_finds_only_the_elements_of_other_settings(
    path: Path,
    drawn: Callable[[ScatterSpec], PlotManifest],
    fields: dict,
    change: dict,
    found: list[str],
) -> None:
    """No pass over the levels, ranges, cuts, facets or log axes, nor over the elements of the same settings: only those of the changed setting, then the bins and their rows; what is found again is what the overview finds itself."""
    spec = _spec(path, **fields)
    changed = replace(spec, **change)
    carrying = _carrying(changed, drawn(spec))
    assert _stages(carrying) == [*found, "bins", "rows"]
    _assert_same(
        aggregate(carrying),
        aggregate(changed),
        ("boxes", "smooths", "hists", "bars", "ref_stats"),
    )
