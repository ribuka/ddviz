"""The manifest a task writes last into its output directory.

Most tasks' manifests are plain dicts that the UI server hands on to the
page; those of a plot and of a selection, which the server reads itself,
have types (`PlotManifest`, `SelectionManifest`).
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ddviz.shared.keys import BinGrid
from ddviz.shared.layout import AxisGrid, GridLayout
from ddviz.shared.scatter import (
    Bars,
    Boxes,
    Hists,
    RefStats,
    ScatterSpec,
    Selection,
    Smooths,
)

MANIFEST = "manifest.json"
# File of a plot task holding the PNG of every panel and series one after
# another; the manifest gives the offset and length of each.
IMAGES = "images.bin"


def write_manifest(out: Path, manifest: dict) -> None:
    """Write a manifest atomically; its presence marks the result complete.

    Parameters
    ----------
    out : pathlib.Path
        The task's output directory.
    manifest : dict
        JSON-ready description of the result.
    """
    tmp = out / (MANIFEST + ".tmp")
    tmp.write_text(json.dumps(manifest), encoding="utf-8")
    os.replace(tmp, out / MANIFEST)


def read_manifest(out: Path) -> dict:
    """Read the manifest of a task.

    Parameters
    ----------
    out : pathlib.Path
        The task's output directory.

    Returns
    -------
    dict
        The manifest.
    """
    return json.loads((out / MANIFEST).read_text(encoding="utf-8"))


@dataclass(frozen=True)
class HoverColumn:
    """A hover column of a plot task's result.

    Parameters
    ----------
    name : str
        The column.
    file : str
        The ``.npy`` file in the task's directory holding the column's value
        of each bin's representative row.
    labels : list or None
        The text of each code, for a non-numeric column stored as codes.
    """

    name: str
    file: str
    labels: list | None


@dataclass(frozen=True)
class PlotManifest:
    """Manifest of a plot task: what it drew and what the overview found.

    Parameters
    ----------
    spec : ScatterSpec
        The task's spec.
    grid : BinGrid
        Key space of the bins.
    layout : GridLayout
        Panels in the figure.
    axes : AxisGrid
        Facet cell and pair of axis columns of each panel.
    x_ranges, y_ranges : list of list of float
        Data range of each x and each y column the bins cover (positions of
        a column on a log axis: the log10 of its values).
    x_auto, y_auto : list of list of float
        Automatic range of each x and each y column over the rows of the
        spec's local filter, in the same coordinates
        (`ddviz.compute.aggregate.Aggregation.x_auto`): what a later view
        of that filter reuses.
    x_shown_auto, y_shown_auto : list of list of float
        Automatic range shown of each x and each y column, holding the
        lines of the standard deviations
        (`ddviz.compute.aggregate.Aggregation.x_shown_auto`): where Reset
        axes goes back to, and the range a later view of that filter spans
        a column without a range given over.
    range_exclude : bool
        Whether the automatic ranges, the color scale and the cuts of the
        result left out the rows its flag marks
        (`ddviz.shared.scatter.ScatterSpec.range_exclude`): the page reuses
        them only while the rows it leaves out are the same.
    levels : dict
        Levels of the color, symbol, row and col roles as drawn
        (`ddviz.compute.aggregate.Aggregation.levels`).
    all_levels : dict
        Levels of the roles over every row
        (`ddviz.compute.aggregate.Aggregation.all_levels`).
    cuts : dict
        Cuts of each binned role (`ddviz.compute.cuts`).
    color_range : list of float or None
        For a gradient, the finite minimum and maximum of the color column.
    colors : list of str
        Color of each series.
    columns : list of HoverColumn
        The hover columns.
    images : list
        ``[offset, length]`` of each series' PNG in the images file
        (`IMAGES`), or None for a series without bins.
    line_images : list
        ``[offset, length]`` of the PNG of the lines of each color level in
        the images file, after those of the series
        (`ddviz.compute.tasks.images.write_lines`), or None for a level
        without lines; empty without lines.
    outlier_images : list
        ``[offset, length]`` of the mask of the outliers of the box plots
        over points of each series in the images file, after those of the
        lines (`ddviz.compute.tasks.images.write_outliers`), or None for a
        series without them; empty without box plots over points.
    rows : int
        Number of rows drawn.
    hover_files : bool
        Whether the hover files were written; not when even the axis columns
        passed ``spec.hover_bytes``.
    hover_dropped : list of str
        Hover columns of the spec left out to keep within ``spec.hover_bytes``.
    hover_bytes : int
        Bytes of the hover files written.
    axis_levels : dict
        Levels of each categorical axis column
        (`ddviz.compute.aggregate.Aggregation.axis_levels`).
    boxes : list of Boxes
        Box plots of the pairs of a categorical x and a numeric y
        (`ddviz.compute.aggregate.Aggregation.boxes`).
    smooths : list of Smooths
        Smoothing lines of the pairs of a numeric x and a numeric y
        (`ddviz.compute.aggregate.Aggregation.smooths`).
    hists : list of Hists
        Histograms behind the points of each pair
        (`ddviz.compute.aggregate.Aggregation.hists`).
    bars : list of Bars
        Bar charts of the pairs of a categorical x and a numeric y
        (`ddviz.compute.aggregate.Aggregation.bars`).
    ref_stats : list of RefStats
        Statistics of the reference lines of each pair and role
        (`ddviz.compute.aggregate.Aggregation.ref_stats`).
    nonpositive : list of list of str
        The role and the name of each column on a log axis with a value
        not positive among the rows of the local filter
        (`ddviz.compute.aggregate.Aggregation.nonpositive`).
    empty_levels : dict or None
        For a view of another filter than the overview's, the index of each
        color and symbol level without a row among the rows of the filter
        (`ddviz.shared.scatter.View.empty_levels`); None otherwise.
    """

    spec: ScatterSpec
    grid: BinGrid
    layout: GridLayout
    axes: AxisGrid
    x_ranges: list[list[float]]
    y_ranges: list[list[float]]
    x_auto: list[list[float]]
    y_auto: list[list[float]]
    x_shown_auto: list[list[float]]
    y_shown_auto: list[list[float]]
    range_exclude: bool
    levels: dict[str, list]
    all_levels: dict[str, list]
    cuts: dict[str, dict]
    color_range: list[float] | None
    colors: list[str]
    columns: list[HoverColumn]
    images: list[list[int] | None]
    rows: int
    line_images: list[list[int] | None] = field(default_factory=list)
    outlier_images: list[list[int] | None] = field(default_factory=list)
    hover_files: bool = True
    hover_dropped: list[str] = field(default_factory=list)
    hover_bytes: int = 0
    axis_levels: dict[str, list[str]] = field(default_factory=dict)
    boxes: list[Boxes] = field(default_factory=list)
    smooths: list[Smooths] = field(default_factory=list)
    hists: list[Hists] = field(default_factory=list)
    bars: list[Bars] = field(default_factory=list)
    ref_stats: list[RefStats] = field(default_factory=list)
    nonpositive: list[list[str]] = field(default_factory=list)
    empty_levels: dict[str, list[int]] | None = None

    def write(self, out: Path) -> None:
        """Write the manifest into a task's directory (`write_manifest`)."""
        write_manifest(out, {"kind": "plot", **asdict(self)})

    @classmethod
    def read(cls, out: Path) -> PlotManifest:
        """Read the manifest of a plot task.

        Parameters
        ----------
        out : pathlib.Path
            The task's output directory.

        Returns
        -------
        PlotManifest
            The manifest.
        """
        data = read_manifest(out)
        color_range = data["color_range"]
        return cls(
            spec=ScatterSpec.from_dict(data["spec"]),
            grid=BinGrid(**data["grid"]),
            layout=GridLayout(**data["layout"]),
            axes=AxisGrid(**data["axes"]),
            x_ranges=[list(r) for r in data["x_ranges"]],
            y_ranges=[list(r) for r in data["y_ranges"]],
            x_auto=[list(r) for r in data["x_auto"]],
            y_auto=[list(r) for r in data["y_auto"]],
            x_shown_auto=[list(r) for r in data["x_shown_auto"]],
            y_shown_auto=[list(r) for r in data["y_shown_auto"]],
            range_exclude=data["range_exclude"],
            levels=data["levels"],
            all_levels=data["all_levels"],
            cuts=data["cuts"],
            color_range=None if color_range is None else list(color_range),
            colors=data["colors"],
            columns=[HoverColumn(**c) for c in data["columns"]],
            images=data["images"],
            line_images=data["line_images"],
            outlier_images=data["outlier_images"],
            rows=data["rows"],
            hover_files=data["hover_files"],
            hover_dropped=data["hover_dropped"],
            hover_bytes=data["hover_bytes"],
            axis_levels=data["axis_levels"],
            boxes=[Boxes(**b) for b in data["boxes"]],
            smooths=[Smooths(**k) for k in data["smooths"]],
            hists=[Hists(**h) for h in data["hists"]],
            bars=[Bars(**b) for b in data["bars"]],
            ref_stats=[RefStats(**r) for r in data["ref_stats"]],
            nonpositive=[list(p) for p in data["nonpositive"]],
            empty_levels=data["empty_levels"],
        )


@dataclass(frozen=True)
class SelectionManifest:
    """Manifest of a selection task: the layer of the selected rows over a result.

    Parameters
    ----------
    selection : Selection
        The selected rows.
    grid : BinGrid
        Key space of the bins, the result's.
    images : list
        ``[offset, length]`` of each series' PNG in the images file, or None.
    rows : int
        Number of selected rows; a row in several panels counts once.
    hists : list of Hists
        For the histograms of x alone, those of the selected rows in the
        result's bins (`ddviz.compute.aggregate.Aggregation.selected_hists`),
        whose layer has no points; none otherwise.
    """

    selection: Selection
    grid: BinGrid
    images: list[list[int] | None]
    rows: int
    hists: list[Hists] = field(default_factory=list)

    def write(self, out: Path) -> None:
        """Write the manifest into a task's directory (`write_manifest`)."""
        write_manifest(out, {"kind": "selection", **asdict(self)})

    @classmethod
    def read(cls, out: Path) -> SelectionManifest:
        """Read the manifest of a selection task.

        Parameters
        ----------
        out : pathlib.Path
            The task's output directory.

        Returns
        -------
        SelectionManifest
            The manifest.
        """
        data = read_manifest(out)
        return cls(
            selection=Selection(**data["selection"]),
            grid=BinGrid(**data["grid"]),
            images=data["images"],
            rows=data["rows"],
            hists=[Hists(**h) for h in data["hists"]],
        )
