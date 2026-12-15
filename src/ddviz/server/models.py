"""Bodies of the server's POST requests."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictBool

from ddviz.shared.layout import MARGIN_BOTTOM, MARGIN_LEFT


class ShowNullRows(BaseModel):
    """Whether the Color, the Symbol, the Facet row (``row``), the Facet column (``col``) and the Wrap draw their rows with a null or NaN value (`ddviz.shared.missing`); each is true when left out."""

    model_config = ConfigDict(extra="forbid")

    color: StrictBool = True
    symbol: StrictBool = True
    row: StrictBool = True
    col: StrictBool = True
    wrap: StrictBool = True


class PlotRequest(BaseModel):
    """Body of ``POST /api/plot``: the graph (`ddviz.server.encoding.Encoding.to_dict`) and the plot area size.

    ``margin_left`` is the left margin the page asks for, for the y tick
    labels it measured (`ddviz.shared.layout.left_margin`), and
    ``margin_bottom`` the bottom margin, for the x tick labels at an angle
    set (`ddviz.shared.layout.bottom_margin`). ``keep_unfiltered_color_levels``
    keeps the levels of a categorical color column over every row
    (`ddviz.shared.scatter.ScatterSpec.keep_unfiltered_color_levels`),
    ``keep_unfiltered_symbol_levels`` those of a categorical symbol column
    (`ddviz.shared.scatter.ScatterSpec.keep_unfiltered_symbol_levels`), and
    ``keep_unfiltered_axis_levels`` those of the categorical x and y columns
    it names, kept as sent for `ddviz.server.plotoptions.parse_keep_axis_levels`
    to check
    (`ddviz.shared.scatter.ScatterSpec.keep_unfiltered_axis_levels`).
    ``wrap_cols``, ``shape_size`` and ``line_width`` are kept as sent, for
    `ddviz.server.plotoptions` to take JSON integers only, and
    ``line_aggregation`` for it to give the reason of a wrong one. ``hist``
    is how the histograms behind the points are counted, kept as sent
    (`ddviz.server.plotoptions.parse_histogram`); null for the default.
    ``bar`` is how the bar charts aggregate their bars, kept as sent
    (`ddviz.server.plotoptions.parse_bar`); null for the default.
    ``color_scale`` is the color scale of a numeric color column the page
    keeps under the lock of the axes (`ddviz.server.plotoptions.parse_color_scale`),
    kept as sent for it to check; null for that of the filter. ``cuts``
    are so the cuts of the numeric symbol, row and col columns, by role
    (`ddviz.server.plotoptions.parse_cuts`). ``ref_stats`` are the
    statistics of the reference lines of each column, kept as sent
    (`ddviz.server.plotoptions.parse_ref_stats`). ``range_exclude`` leaves
    the rows the flag `ddviz.shared.scatter.RANGE_EXCLUDED` marks out of
    the automatic ranges, the color scale and the cuts, while there is such
    a flag of the selected rows
    (`ddviz.shared.scatter.ScatterSpec.range_exclude`).
    """

    encoding: dict
    width: int
    height: int
    margin_left: int = MARGIN_LEFT
    margin_bottom: int = MARGIN_BOTTOM
    filters: list[dict] = []
    color_bins: dict | None = None
    wrap_cols: object = None
    smooth: dict | None = None
    hist: object = None
    bar: object = None
    shape_size: object = None
    line_width: object = None
    line_aggregation: object = None
    shape_sizes: dict[str, object] | None = None
    level_shapes: dict[str, object] | None = None
    show_null_rows: ShowNullRows = ShowNullRows()
    axis_scales: object = None
    keep_unfiltered_color_levels: StrictBool = False
    keep_unfiltered_symbol_levels: StrictBool = False
    keep_unfiltered_axis_levels: object = []
    color_scale: object = None
    cuts: object = None
    ref_stats: object = {}
    range_exclude: StrictBool = True


class PlotDataRequest(BaseModel):
    """Body of ``POST /api/plot-data/{task}``: the file's format, its rows and columns (`ddviz.shared.tasks.PlotDataTask`), the page's local filter the rows are chosen by (`ddviz.server.plan.parse_filters`), and the page's token for the progress."""

    model_config = ConfigDict(extra="forbid")

    format: Literal["csv", "parquet"]
    rows: Literal["drawn", "filtered"]
    columns: Literal["drawn", "all"]
    filters: list[dict]
    export: str


class StatisticsDataRequest(BaseModel):
    """Body of ``POST /api/plot-data/{task}/statistics``: the file's format, the page's local filter the statistics are of (`ddviz.server.plan.parse_filters`), and the page's token for the progress (`ddviz.shared.tasks.StatisticsTask`)."""

    model_config = ConfigDict(extra="forbid")

    format: Literal["csv", "parquet"]
    filters: list[dict]
    export: str


class SelectionDataRequest(BaseModel):
    """Body of ``POST /api/plot-data/selection``: the file's format and columns, and the page's token for the progress (`PlotDataRequest`); the rows are the selected ones."""

    model_config = ConfigDict(extra="forbid")

    format: Literal["csv", "parquet"]
    columns: Literal["drawn", "all"]
    export: str


class TableDataRequest(BaseModel):
    """Body of ``POST /api/plot-data/table``: the file's format (Parquet alone), its rows (every row the page's local filter keeps, or every row; `ddviz.server.plan.parse_filters`), and the page's token for the progress; the columns are all of them."""

    model_config = ConfigDict(extra="forbid")

    format: Literal["parquet"]
    rows: Literal["filtered", "all"]
    filters: list[dict]
    export: str


class TableAllRequest(BaseModel):
    """Body of ``POST /api/table/all``: the page's local filter the rows of the table of every row pass (`ddviz.server.plan.parse_filters`)."""

    model_config = ConfigDict(extra="forbid")

    filters: list[dict]


class ExportCancel(BaseModel):
    """Body of ``POST /api/plot-data/cancel``: the page's token of the export to cancel."""

    model_config = ConfigDict(extra="forbid")

    export: str


class SizeRequest(BaseModel):
    """Body of ``POST /api/overview``: the size of the plot area in pixels, the left and bottom margins asked for, the local filter, the color scale and the cuts kept, and whether the rows flagged out of the automatic ranges are left out (`PlotRequest`)."""

    width: int
    height: int
    margin_left: int = MARGIN_LEFT
    margin_bottom: int = MARGIN_BOTTOM
    filters: list[dict] = []
    color_scale: object = None
    cuts: object = None
    range_exclude: StrictBool = True


class SelectionRequest(BaseModel):
    """Body of ``POST /api/selection``.

    The box drawn on a panel of the drawn result `task`; without a panel,
    the current selection again, for a new result of the same plot.
    """

    task: int
    panel: int | None = None
    x_range: tuple[float, float] | None = None
    y_range: tuple[float, float] | None = None


class ViewRequest(SizeRequest):
    """Body of ``POST /api/view``: the data range of each x and y column of the zoomed view and the plot area size.

    A null range leaves its column at the automatic range of the request's
    filter (`ddviz.compute.aggregate.Aggregation.x_auto`). ``range_levels``
    gives, for a categorical axis column with a range, the levels its range
    is a position among, kept as sent for the server to check
    (`ddviz.server.plotoptions.parse_range_levels`); null for none.
    """

    x_ranges: list[tuple[float, float] | None]
    y_ranges: list[tuple[float, float] | None]
    range_levels: object = None


class DrawFileRequest(BaseModel):
    """Body of ``POST /api/draw-file``: the drawing settings to save and the names of the columns they refer to."""

    model_config = ConfigDict(extra="forbid")

    settings: dict
    columns: list[str]


class ColumnKindsRequest(BaseModel):
    """Body of ``POST /api/column-kinds``: the names of the columns whose kinds the page asks for."""

    model_config = ConfigDict(extra="forbid")

    names: list[str]


class JoinSourceRequest(BaseModel):
    """Body of ``POST /api/join/source``: the joined table's input, as Load takes one."""

    model_config = ConfigDict(extra="forbid")

    paths: list[str]
    recursive: StrictBool = False


class JoinKey(BaseModel):
    """A pair of keys of a join: a column of the input and one of the joined table."""

    model_config = ConfigDict(extra="forbid")

    left: str
    right: str


class JoinRequest(BaseModel):
    """Body of ``POST /api/join``: ``"key"`` with the pairs of keys, or ``"rows"`` without keys, and the columns to add (`ddviz.server.source.Source.join`).

    ``columns`` null adds all the columns of the joined table but its keys,
    with ``same_names`` deciding on those named like the input's
    (``"skip_equal"``, the default for null, or ``"skip"``); a list adds
    those columns alone, with ``same_names`` null.
    """

    model_config = ConfigDict(extra="forbid")

    kind: str
    keys: list[JoinKey] = []
    columns: list[str] | None = None
    same_names: str | None = None


class JoinCheckRequest(BaseModel):
    """Body of ``POST /api/join/check``: the pairs of keys of a join by keys to try without joining (`ddviz.server.source.Source.check_join`)."""

    model_config = ConfigDict(extra="forbid")

    keys: list[JoinKey]


class JoinRowsRequest(BaseModel):
    """Body of ``POST /api/plot-data/join-rows``: the file's format and columns (``"key"`` or ``"all"``), and the page's token for the progress (`ddviz.shared.tasks.JoinRowsTask`)."""

    model_config = ConfigDict(extra="forbid")

    format: Literal["csv", "parquet"]
    columns: Literal["key", "all"]
    export: str


class FlagRequest(BaseModel):
    """Body of ``POST /api/flags``: the column to cut, the operator, the value, and the flag's values and name (`ddviz.server.source.Source.create_flag`).

    ``op``, ``value`` and ``labels`` are taken as sent and checked by the
    source, which refuses them with its own message
    (`ddviz.server.flags.check_condition`, `check_labels`). ``labels`` and
    ``name`` left out or null take the defaults.
    """

    model_config = ConfigDict(extra="forbid")

    column: str
    op: str
    value: object
    labels: object = None
    name: str | None = None


class FlagExpressionRequest(BaseModel):
    """Body of ``POST /api/flags/check`` and ``POST /api/flags/expression``: the expression of a flag (`ddviz.shared.flagexpr`, Issue #404) and its name."""

    model_config = ConfigDict(extra="forbid")

    expr: str
    name: str


class DuplicateFlagRequest(BaseModel):
    """Body of ``POST /api/flags/duplicate``: the columns of a flag of duplicates, its values and its name (`ddviz.server.source.Source.create_duplicate_flag`, Issue #538).

    ``labels`` is taken as sent and checked by the source
    (`ddviz.server.flags.check_labels`): ``[duplicated, unique]``. ``labels``
    and ``name`` left out or null take the defaults.
    """

    model_config = ConfigDict(extra="forbid")

    columns: list[str]
    labels: object = None
    name: str | None = None


class FilterFlagRequest(BaseModel):
    """Body of ``POST /api/flags/filter``: the condition of a card of the local filter, the flag's values and its name (`ddviz.server.source.Source.create_filter_flag`, Issue #680).

    ``filter`` and ``labels`` are taken as sent and checked by the source,
    which refuses them with its own message
    (`ddviz.server.flags.read_filter`, `check_labels`). ``labels`` and
    ``name`` left out or null take the defaults.
    """

    model_config = ConfigDict(extra="forbid")

    filter: object
    labels: object = None
    name: str | None = None


class FlagDeleteRequest(BaseModel):
    """Body of ``POST /api/flags/delete``: the flag column to remove (`ddviz.server.source.Source.delete_flag`)."""

    model_config = ConfigDict(extra="forbid")

    name: str


class SummariesRequest(BaseModel):
    """Body of ``POST /api/summaries``: the columns whose summaries the filter pane asks for at once (`ddviz.server.source.Source.summaries`, Issue #661)."""

    model_config = ConfigDict(extra="forbid")

    columns: list[str]


class FilterCheckRequest(BaseModel):
    """Body of ``POST /api/filters/check``: the expression of a filter of the rows (`ddviz.server.source.Source.check_filter`, Issue #633)."""

    model_config = ConfigDict(extra="forbid")

    expr: str


class TransformRequest(BaseModel):
    """Body of ``POST /api/transforms/check`` and ``POST /api/transforms``: the column to transform and the expression of its values (`ddviz.server.source.Source.transform`, Issue #632)."""

    model_config = ConfigDict(extra="forbid")

    column: str
    expr: str


class TransformRestoreRequest(BaseModel):
    """Body of ``POST /api/transforms/restore``: the column whose last transformation to remove (`ddviz.server.source.Source.restore`, Issue #632)."""

    model_config = ConfigDict(extra="forbid")

    column: str


class SelectionFlagRequest(BaseModel):
    """Body of ``POST /api/flags/selection``: the value of the selected rows, that of the others and the name (`ddviz.server.source.Source.create_selection_flag`, Issue #464); null for the defaults."""

    model_config = ConfigDict(extra="forbid")

    label: str | None = None
    base: str | None = None
    name: str | None = None


class SelectionFlagStep(BaseModel):
    """A step of a flag of the selected rows a file of the drawing settings holds: its value, the spec of its selection layer, ``files`` the names of its columns, and the definition of each flag it read by name (`ddviz.server.flags.SelectionStep`)."""

    model_config = ConfigDict(extra="forbid")

    label: str
    spec: dict
    refs: dict[str, dict]


class SelectionFlagRestore(BaseModel):
    """Body of ``POST /api/flags/selection/restore``: a flag of the selected rows of a file of the drawing settings (`ddviz.server.source.Source.restore_selection_flag`)."""

    model_config = ConfigDict(extra="forbid")

    name: str
    base: str
    steps: list[SelectionFlagStep]
