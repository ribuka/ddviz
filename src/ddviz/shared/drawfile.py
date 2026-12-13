"""The file of the drawing settings: the settings of a graph and where its data was (Issue #287).

The graph's page saves its drawing settings (`captureSettings()` of
``static/js/app.js``) with the input it loaded and the table joined to it
(Issue #345) as JSON; the window's chooser opens such a file, finds the data
and loads it with the settings, which the page joins again first
(``docs/spec/ui-state.md``, "描画設定のファイル"). This module builds the file
(`build`), reads it (`parse`) and finds its data (`resolve`); it touches the
file system only in `resolve`.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path, PurePath

from ddviz.shared.flags import OPS, RANGE_OP, TEXT_OPS
from ddviz.shared.joined import SAME_NAMES
from ddviz.shared.scatter import BAR_ERRORS, BAR_POSITIONS, BAR_STATS

#: The value of the file's ``format``.
FORMAT = "ddviz-draw-settings"
#: The version of the format this ddviz writes and reads; raised with every change of the format.
VERSION = 18
#: The suffix of the file's default name, after the first input's name.
SUFFIX = ".ddviz.json"


@dataclass(frozen=True)
class DrawFile:
    """A file of the drawing settings, as `parse` read it.

    Attributes
    ----------
    paths : list of str
        Absolute paths of the input, in the order loaded.
    relative : list of str or None
        The same paths from the file's folder, or None when one could not be
        made relative (or the file was downloaded by a browser).
    recursive : bool
        For a folder, whether its subfolders were read too.
    content : dict
        The whole file, which the page reads its ``settings`` and
        ``columns`` from.
    join : dict or None
        The table joined to the input (``source.join``): ``{"paths",
        "recursive", "relative", "kind", "keys", "columns", "same_names"}``;
        None when not joined.
    """

    paths: list[str]
    relative: list[str] | None
    recursive: bool
    content: dict
    join: dict | None


@dataclass(frozen=True)
class Missing:
    """The inputs of a file of the drawing settings found at neither of their paths.

    Attributes
    ----------
    paths : list of str
        Their absolute paths, in the order of the input.
    """

    paths: list[str]


def column_kind(column: dict) -> str:
    """Return the kind of a column the drawing settings compare: as the page tells them apart.

    Parameters
    ----------
    column : dict
        A column of the schema (``{"name", "dtype", "numeric", "temporal"}``,
        `ddviz.server.source.Source.schema`).

    Returns
    -------
    str
        ``"temporal:<kind>"`` (`ddviz.shared.temporal.KINDS`) for a temporal
        column, else ``"numeric"`` or ``"categorical"``.
    """
    if column.get("temporal"):
        return f"temporal:{column['temporal']}"
    return "numeric" if column["numeric"] else "categorical"


def default_name(path: PurePath, is_dir: bool) -> str:
    """Return the default name of the file for an input whose first item is `path`.

    Parameters
    ----------
    path : pathlib.PurePath
        The first input's path.
    is_dir : bool
        Whether it is a folder, whose name has no extension to drop.

    Returns
    -------
    str
        ``<name without its extension>.ddviz.json``.
    """
    return f"{path.name if is_dir else path.stem}{SUFFIX}"


def _same(a: str, b: str, flavor: type[PurePath]) -> bool:
    """Return whether two parts of a path are the same for the paths of `flavor` (Windows: in any case)."""
    return flavor(a) == flavor(b)


def relative_paths(paths: list[PurePath], json_path: PurePath) -> list[str] | None:
    """Return the paths of the input from the folder of the file `json_path`.

    Parameters
    ----------
    paths : list of pathlib.PurePath
        Absolute paths of the input.
    json_path : pathlib.PurePath
        Absolute path of the file of the drawing settings; of the same flavor
        as `paths` (Windows paths compare in any case).

    Returns
    -------
    list of str or None
        Each path from the file's folder (``..`` to go up), or None when any
        path is on another drive or root than the file.
    """
    folder = json_path.parent
    flavor = type(folder)
    found = []
    for path in paths:
        if not _same(path.anchor, folder.anchor, flavor):
            return None
        own, base = path.parts[1:], folder.parts[1:]
        common = 0
        while common < min(len(own), len(base)) and _same(own[common], base[common], flavor):
            common += 1
        parts = [".."] * (len(base) - common) + list(own[common:])
        found.append(str(flavor(*parts)) if parts else ".")
    return found


def build(
    settings: dict,
    columns: dict[str, str],
    paths: list[str],
    recursive: bool,
    json_path: PurePath | None,
    app_version: str,
    saved_at: dt.datetime | None = None,
    join: dict | None = None,
    flags: list[dict] | None = None,
) -> dict:
    """Return the content of the file of the drawing settings.

    Parameters
    ----------
    settings : dict
        The drawing settings (`captureSettings()` of the page).
    columns : dict
        Every column the settings refer to, with its kind (`column_kind`).
    paths : list of str
        Absolute paths of the input, in the order loaded.
    recursive : bool
        For a folder, whether its subfolders were read too.
    json_path : pathlib.PurePath or None
        Where the file is written, for ``source.relative``; None when it is
        not known (a browser's download), which leaves it None.
    app_version : str
        ddviz's version.
    saved_at : datetime.datetime, optional
        When it was saved; now, in the local zone, by default.
    join : dict, optional
        The table joined to the input as it was joined, ``{"paths",
        "recursive", "kind", "keys", "columns", "same_names"}``: the
        absolute paths and the subfolders' choice given to ``POST
        /api/join/source``, and the kind, the pairs of keys (``{"left",
        "right"}``) and the columns to add given to ``POST /api/join``. None, by default, when not joined. Its ``relative`` is
        made as ``source.relative`` is.
    flags : list of dict, optional
        The flag columns in the order made, ``{"kind", "column", "op",
        "value", "labels", "name"}`` each, ``{"kind", "expr", "name"}``
        for one by expression, ``{"kind", "name", "base", "steps"}`` for
        one of the selected rows, ``{"kind", "columns", "labels", "name"}``
        for one of duplicates, or ``{"kind", "filter", "labels", "name"}``
        for one of a card of the local filter (Issue #387, #403, #404,
        #464, #538, #680), and the
        transformations of columns among them, ``{"kind": "transform",
        "column", "expr"}`` (Issue #632); None, by default, for none.

    Returns
    -------
    dict
        The file's content (``docs/spec/ui-state.md``, "描画設定のファイル").
    """
    when = saved_at or dt.datetime.now().astimezone()
    relative = None
    if json_path is not None:
        relative = relative_paths([type(json_path)(p) for p in paths], json_path)
    joined = None
    if join is not None:
        joined_relative = None
        if json_path is not None:
            joined_relative = relative_paths([type(json_path)(p) for p in join["paths"]], json_path)
        joined = {
            "paths": list(join["paths"]),
            "recursive": join["recursive"],
            "relative": joined_relative,
            "kind": join["kind"],
            "keys": [{"left": k["left"], "right": k["right"]} for k in join["keys"]],
            "columns": None if join["columns"] is None else list(join["columns"]),
            "same_names": join["same_names"],
        }
    return {
        "format": FORMAT,
        "version": VERSION,
        "app_version": app_version,
        "saved_at": when.isoformat(timespec="seconds"),
        "source": {
            "paths": list(paths),
            "relative": relative,
            "recursive": recursive,
            "join": joined,
            "flags": [{k: f[k] for k in _KIND_KEYS[f["kind"]]} for f in flags or []],
        },
        "columns": dict(columns),
        "settings": settings,
    }


def _unreadable(reason: str) -> ValueError:
    return ValueError(f"Could not read the drawing settings file: {reason}")


@dataclass(frozen=True)
class _List:
    """A JSON array whose items each have the shape `item`."""

    item: object


@dataclass(frozen=True)
class _Pair:
    """A JSON array of two items of the shapes `first` and `second` (an entry of a `Map`)."""

    first: object
    second: object


@dataclass(frozen=True)
class _OneOf:
    """One of `values`."""

    values: tuple


@dataclass(frozen=True)
class _Optional:
    """Null, or a value of the shape `shape`."""

    shape: object


@dataclass(frozen=True)
class _Keyed:
    """An object of the shape `having` when it has the key `key`, else of the shape `lacking`."""

    key: str
    having: object
    lacking: object


#: Any value, which must only be there: one the page passes on to the
#: server, which refuses a wrong one (the plot fails and the empty graph
#: stays), or only shows.
_ANY = object()
_NAMES = _List(str)
_COLUMN = (str, type(None))
_NUMBER = (int, float)
_OPTIONAL_NUMBER = (int, float, type(None))
#: A reference line of an axis dialog (`LINE_TYPES` of ``static/js/axisdialog.js``).
_LINE = {"type": _OneOf(("value", "sigma", "quantile", "range", "sigma_band", "quantile_band")), "value": _ANY, "color": _ANY, "dash": _ANY}
#: The settings of an axis dialog (`emptySettings()` of ``static/js/axisdialog.js``).
_DIALOG = {
    "dtick": _ANY,
    "unit": _ANY,
    "minor": _ANY,
    "lines": _List(_LINE),
    "format": str,
    "digits": _ANY,
    "separators": bool,
}

#: The shape of ``settings`` (`captureSettings()` of ``static/js/app.js``)
#: that the page needs to apply them (`applySettings`) and to check their
#: columns (``static/js/drawfile.js``): an object's keys, the types of the
#: values the page reads, and arrays and objects it goes through. A file
#: without it is refused on the chooser before its data opens.
SETTINGS_SHAPE = {
    "zones": {
        "encoding": {
            "x": _NAMES,
            "y": _NAMES,
            "color": _COLUMN,
            "symbol": _COLUMN,
            "row": _COLUMN,
            "col": _COLUMN,
            "wrap": _COLUMN,
            "elements": _NAMES,
        },
        "numeric": _List(_Pair(str, (bool, type(None)))),
        "temporal": _List(_Pair(str, _COLUMN)),
        "stashed": _NAMES,
    },
    "elements": {"chosen": _NAMES, "blocked": _NAMES},
    "options": {
        "colorBins": _Optional({"n": _ANY, "by": _ANY}),
        # `METHODS`, `COEFS` and `BANDS` of ``static/js/smoothmenu.js``,
        # whose text the icon shows, and the intercept it shows of a line
        # through a fixed one (the server checks csaps' p and lowess' frac).
        "smoothing": {
            "method": _OneOf(("gcv", "csaps", "lowess", "ols", "ols_fixed", "tls")),
            "intercept": _NUMBER,
            "coef": _OneOf(("pearson", "spearman")),
            "band": _OneOf(("none", "prediction", "confidence")),
        },
        # `AXES`, `STATS`, `FRONTS`, `KINDS` and `MULTIPLES` of
        # ``static/js/histmenu.js``, whose text the icon shows; the server
        # checks the bins (`ddviz.server.plotoptions.parse_histogram`).
        "histogram": {
            "axis": _OneOf(("x", "y")),
            "bins": _ANY,
            "stat": _OneOf(("ratio", "ratio_panel", "count")),
            "front": _OneOf(("points", "hist")),
            "kind": _OneOf(("hist", "ecdf")),
            "multiple": _OneOf(("layer", "stack", "dodge", "fill")),
        },
        # `STATS`, `POSITIONS` and `ERRORS` of ``static/js/barmenu.js``, whose names the icon shows,
        # and whether the page writes the bars' value labels.
        "bar": {
            "stat": _OneOf(BAR_STATS),
            "position": _OneOf(BAR_POSITIONS),
            "error": _OneOf(BAR_ERRORS),
            "labels": bool,
        },
        "shapeSize": _OPTIONAL_NUMBER,
        "lineWidth": _OPTIONAL_NUMBER,
        "lineAggregation": str,
        "showNullRows": dict,
        "keepLevels": dict,
        "wrapCols": _OPTIONAL_NUMBER,
        "levelSizes": _List(_Pair(str, dict)),
        "levelShapes": _Optional({"column": str, "shapes": dict}),
    },
    "axes": {
        "dialog": _List(_Pair(str, _DIALOG)),
        "angles": _List(_Pair(str, _NUMBER)),
        "logs": {"x": _NAMES, "y": _NAMES},
        "reversed": {"x": _NAMES, "y": _NAMES},
        "keepLevels": _NAMES,
    },
    # A card of a column, or of an expression (`filterSettings` of
    # ``static/js/filters.js``, Issue #633).
    "filters": _List(
        _Keyed(
            "expr",
            {"id": str, "expr": str, "columns": _NAMES, "stashed": bool},
            {
                "name": str,
                "numeric": bool,
                "range": (list, type(None)),
                "levels": list,
                "contains": str,
                "nulls": dict,
                "mode": str,
                "query": str,
                "order": str,
                "stashed": bool,
            },
        )
    ),
}


def _check(value: object, shape: object, path: str) -> None:  # noqa: C901, PLR0912
    """Raise the chooser's `ValueError` unless `value` (at the key `path`) has the shape `shape`.

    A shape is `_ANY`, a type or a tuple of types, a dict of the shapes of
    an object's keys (others may be there too), `_List`, `_Pair`, `_OneOf`,
    `_Optional` or `_Keyed`.
    """
    if shape is _ANY:
        return
    if isinstance(shape, _Keyed):
        _check(value, shape.having if isinstance(value, dict) and shape.key in value else shape.lacking, path)
        return
    if isinstance(shape, _OneOf):
        if not any(value == v and type(value) is type(v) for v in shape.values):
            raise _unreadable(f"key {path} has a value of the wrong shape")
        return
    if isinstance(shape, _Optional):
        if value is not None:
            _check(value, shape.shape, path)
        return
    if isinstance(shape, dict):
        if not isinstance(value, dict):
            raise _unreadable(f"key {path} has a value of the wrong shape")
        for key, inner in shape.items():
            if key not in value:
                raise _unreadable(f"key {path}.{key} is missing")
            _check(value[key], inner, f"{path}.{key}")
        return
    if isinstance(shape, _List):
        if not isinstance(value, list):
            raise _unreadable(f"key {path} has a value of the wrong shape")
        for index, item in enumerate(value):
            _check(item, shape.item, f"{path}[{index}]")
        return
    if isinstance(shape, _Pair):
        if not isinstance(value, list) or len(value) != 2:
            raise _unreadable(f"key {path} has a value of the wrong shape")
        _check(value[0], shape.first, f"{path}[0]")
        _check(value[1], shape.second, f"{path}[1]")
        return
    types = shape if isinstance(shape, tuple) else (shape,)
    # JSON's true and false are not the numbers a shape of int means.
    if not isinstance(value, types) or (isinstance(value, bool) and bool not in types):
        raise _unreadable(f"key {path} has a value of the wrong shape")


def _strings(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


#: The keys of a ``source.join`` that is not null.
_JOIN_KEYS = ("paths", "recursive", "relative", "kind", "keys", "columns", "same_names")


def _added_shaped(join: dict) -> bool:
    """Return whether the columns to add of a ``source.join`` have their shape.

    ``columns`` null with ``same_names`` one of
    `ddviz.shared.joined.SAME_NAMES`, or a list of strings, not empty, with
    ``same_names`` null.
    """
    columns, same_names = join["columns"], join["same_names"]
    if columns is None:
        return isinstance(same_names, str) and same_names in SAME_NAMES
    return _strings(columns) and bool(columns) and same_names is None


def _join_shaped(join: object) -> bool:
    """Return whether `join` has the shape of a ``source.join`` that is not null.

    An object of the keys `_JOIN_KEYS`, its columns to add shaped
    (`_added_shaped`): ``paths`` a list of strings, not
    empty; ``recursive`` a bool; ``relative`` null or a list of strings as
    long as ``paths``; ``kind`` ``"key"`` or ``"rows"``; ``keys`` a list of
    ``{"left", "right"}`` of strings, at least one for ``"key"`` and none
    for ``"rows"``.
    """
    if not isinstance(join, dict) or any(key not in join for key in _JOIN_KEYS):
        return False
    paths, relative, keys = join["paths"], join["relative"], join["keys"]
    if not _strings(paths) or not paths or not isinstance(join["recursive"], bool):
        return False
    if relative is not None and (not _strings(relative) or len(relative) != len(paths)):
        return False
    if join["kind"] not in ("key", "rows") or not isinstance(keys, list) or not _added_shaped(join):
        return False
    pairs = all(
        isinstance(k, dict) and isinstance(k.get("left"), str) and isinstance(k.get("right"), str)
        for k in keys
    )
    return pairs and bool(keys) == (join["kind"] == "key")


#: The keys of an item of ``source.flags``: a flag of one condition, one by expression, one of the selected rows, one of duplicates, and one of a card of the local filter.
_FLAG_KEYS = ("kind", "column", "op", "value", "labels", "name")
_EXPRESSION_KEYS = ("kind", "expr", "name")
_SELECTION_KEYS = ("kind", "name", "base", "steps")
_DUPLICATE_KEYS = ("kind", "columns", "labels", "name")
_FILTER_KEYS = ("kind", "filter", "labels", "name")
_TRANSFORM_KEYS = ("kind", "column", "expr")
_KIND_KEYS = {
    "condition": _FLAG_KEYS,
    "expression": _EXPRESSION_KEYS,
    "selection": _SELECTION_KEYS,
    "duplicate": _DUPLICATE_KEYS,
    "filter": _FILTER_KEYS,
    "transform": _TRANSFORM_KEYS,
}


def _finite(value: object) -> bool:
    """Return whether `value` is a finite number, not a bool."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    return math.isfinite(value) if isinstance(value, float) else True


def _condition_value_shaped(op: str, value: object) -> bool:
    """Return whether `value` has the shape `op` takes: a range ``[lo, hi]`` with ``lo <= hi``, a string, or a finite number."""
    if op == RANGE_OP:
        return isinstance(value, list) and len(value) == 2 and all(_finite(v) for v in value) and value[0] <= value[1]
    if op in TEXT_OPS:
        return isinstance(value, str)
    return _finite(value)


def _expression_shaped(flag: dict) -> bool:
    """Return whether `flag` has the shape of a flag by expression: the keys `_EXPRESSION_KEYS` alone, ``expr`` and ``name`` strings not empty."""
    if set(flag) != set(_EXPRESSION_KEYS):
        return False
    return all(isinstance(flag[k], str) and flag[k] for k in ("expr", "name"))


def _labels_shaped(labels: object) -> bool:
    """Return whether `labels` are the two values of a flag: two strings not empty."""
    return isinstance(labels, list) and len(labels) == 2 and all(isinstance(t, str) and t for t in labels)


def _duplicate_shaped(flag: dict) -> bool:
    """Return whether `flag` has the shape of a flag of duplicates (Issue #538): the keys `_DUPLICATE_KEYS` alone, ``columns`` a list not empty of strings not empty, each once, ``labels`` two strings not empty, ``name`` a string not empty."""
    if set(flag) != set(_DUPLICATE_KEYS):
        return False
    columns, name = flag["columns"], flag["name"]
    if not (isinstance(columns, list) and columns and all(isinstance(c, str) and c for c in columns)):
        return False
    return len(set(columns)) == len(columns) and _labels_shaped(flag["labels"]) and isinstance(name, str) and bool(name)


def _filter_shaped(flag: dict) -> bool:
    """Return whether `flag` has the shape of a flag of a card of the local filter (Issue #680): the keys `_FILTER_KEYS` alone, ``filter`` an object, ``labels`` two strings not empty, ``name`` a string not empty.

    What the condition holds is checked when the server makes the flag
    again (``POST /api/flags/filter``).
    """
    if set(flag) != set(_FILTER_KEYS):
        return False
    name = flag["name"]
    return isinstance(flag["filter"], dict) and _labels_shaped(flag["labels"]) and isinstance(name, str) and bool(name)


def _read_shaped(read: object) -> bool:
    """Return whether `read` has the shape of the flags a step of a flag of the selected rows read: an object of names to items of ``source.flags`` without ``name`` (`_flag_shaped`)."""
    return isinstance(read, dict) and all(
        isinstance(definition, dict) and "name" not in definition and _flag_shaped({**definition, "name": name})
        for name, definition in read.items()
    )


def _selection_shaped(flag: dict) -> bool:
    """Return whether `flag` has the shape of a flag of the selected rows: the keys `_SELECTION_KEYS` alone, ``name`` and ``base`` strings not empty, ``steps`` a list not empty of objects of ``label`` (a string not empty), ``spec`` (an object) and ``refs`` (`_read_shaped`) alone.

    What the specs hold is checked when the server makes the flag again
    (``POST /api/flags/selection/restore``).
    """
    if set(flag) != set(_SELECTION_KEYS):
        return False
    if not all(isinstance(flag[k], str) and flag[k] for k in ("name", "base")):
        return False
    steps = flag["steps"]
    return (
        isinstance(steps, list)
        and bool(steps)
        and all(
            isinstance(step, dict)
            and set(step) == {"label", "spec", "refs"}
            and isinstance(step["label"], str)
            and bool(step["label"])
            and isinstance(step["spec"], dict)
            and _read_shaped(step["refs"])
            for step in steps
        )
    )


def _made_shaped(item: object) -> bool:
    """Return whether `item` has the shape of an item of ``source.flags``: a flag column (`_flag_shaped`), or a transformation of a column (Issue #632), the keys `_TRANSFORM_KEYS` alone, ``kind`` ``"transform"``, ``column`` and ``expr`` strings not empty."""
    if isinstance(item, dict) and item.get("kind") == "transform":
        return set(item) == set(_TRANSFORM_KEYS) and all(isinstance(item[k], str) and item[k] for k in ("column", "expr"))
    return _flag_shaped(item)


def _flag_shaped(flag: object) -> bool:
    """Return whether `flag` has the shape of a flag column of ``source.flags``.

    A flag by expression (`_expression_shaped`, ``kind``
    ``"expression"``), one of the selected rows (`_selection_shaped`,
    ``kind`` ``"selection"``), one of duplicates (`_duplicate_shaped`,
    ``kind`` ``"duplicate"``), one of a card of the local filter
    (`_filter_shaped`, ``kind`` ``"filter"``), or an object of the keys `_FLAG_KEYS` alone:
    ``kind`` ``"condition"``, ``column`` and ``name`` strings not empty,
    ``op`` one of `ddviz.shared.flags.OPS` with a value of its shape
    (`_condition_value_shaped`), ``labels`` two strings not empty.
    """
    if not isinstance(flag, dict):
        return False
    if flag.get("kind") == "expression":
        return _expression_shaped(flag)
    if flag.get("kind") == "selection":
        return _selection_shaped(flag)
    if flag.get("kind") == "duplicate":
        return _duplicate_shaped(flag)
    if flag.get("kind") == "filter":
        return _filter_shaped(flag)
    if set(flag) != set(_FLAG_KEYS) or flag["kind"] != "condition":
        return False
    column, name, labels = flag["column"], flag["name"], flag["labels"]
    if not (isinstance(column, str) and column and isinstance(name, str) and name):
        return False
    if not _labels_shaped(labels):
        return False
    op = flag["op"]
    return isinstance(op, str) and op in OPS and _condition_value_shaped(op, flag["value"])


def parse(text: str) -> DrawFile:  # noqa: C901, PLR0912
    """Read the content of a file of the drawing settings.

    Parameters
    ----------
    text : str
        The file's text.

    Returns
    -------
    DrawFile
        What it holds.

    Raises
    ------
    ValueError
        With the message the chooser shows: ``Could not read the drawing settings file: <reason>``
        for text that is not JSON, another ``format`` or a key missing or of
        the wrong type, and ``These drawing settings cannot be read (version <N>; this ddviz reads version 12).``
        for another ``version``.
    """
    try:
        content = json.loads(text)
    except json.JSONDecodeError as error:
        raise _unreadable(f"not JSON ({error})") from error
    if not isinstance(content, dict):
        raise _unreadable("not a JSON object")
    if content.get("format") != FORMAT:
        raise _unreadable(f"format is not {FORMAT}")
    if "version" not in content:
        raise _unreadable("key version is missing")
    version = content["version"]
    if version != VERSION or isinstance(version, bool):
        raise ValueError(f"These drawing settings cannot be read (version {version}; this ddviz reads version {VERSION}).")
    for key, kind in (("source", dict), ("columns", dict), ("settings", dict)):
        if key not in content:
            raise _unreadable(f"key {key} is missing")
        if not isinstance(content[key], kind):
            raise _unreadable(f"key {key} has a value of the wrong shape")
    source = content["source"]
    for key in ("paths", "relative", "recursive", "join", "flags"):
        if key not in source:
            raise _unreadable(f"key source.{key} is missing")
    paths, relative, recursive = source["paths"], source["relative"], source["recursive"]
    if not _strings(paths) or not paths:
        raise _unreadable("key source.paths has a value of the wrong shape")
    if relative is not None and (not _strings(relative) or len(relative) != len(paths)):
        raise _unreadable("key source.relative has a value of the wrong shape")
    if not isinstance(recursive, bool):
        raise _unreadable("key source.recursive has a value of the wrong shape")
    join = source["join"]
    if join is not None and not _join_shaped(join):
        raise _unreadable("key source.join has a value of the wrong shape")
    flags = source["flags"]
    if not isinstance(flags, list) or not all(_made_shaped(f) for f in flags):
        raise _unreadable("key source.flags has a value of the wrong shape")
    if not all(isinstance(v, str) for v in content["columns"].values()):
        raise _unreadable("key columns has a value of the wrong shape")
    _check(content["settings"], SETTINGS_SHAPE, "settings")
    return DrawFile(paths=paths, relative=relative, recursive=recursive, content=content, join=join)


def _exists(path: Path) -> bool:
    return path.is_file() or path.is_dir()


def resolve(paths: list[str], relative: list[str] | None, json_path: Path) -> list[Path] | Missing:
    """Find data of a file of the drawing settings: at its absolute path, else at its path from the file.

    The input (``source.paths``, ``source.relative``) and the table joined
    to it (``source.join.paths``, ``source.join.relative``) are found alike.

    Parameters
    ----------
    paths : list of str
        The data's absolute paths.
    relative : list of str or None
        The same paths from the file's folder, or None.
    json_path : pathlib.Path
        Where the file is, which its relative paths start from.

    Returns
    -------
    list of pathlib.Path or Missing
        The path found for each of `paths`, in order; or the absolute paths
        of those found at neither.
    """
    found: list[Path] = []
    missing: list[str] = []
    for index, absolute in enumerate(paths):
        candidates = [Path(absolute)]
        if relative is not None:
            # Taken apart lexically, as Windows does: the folders that `..`
            # goes up from need not exist.
            candidates.append(Path(os.path.normpath(json_path.parent / relative[index])))
        path = next((c for c in candidates if _exists(c)), None)
        if path is None:
            missing.append(absolute)
        else:
            found.append(path)
    return Missing(missing) if missing else found


@dataclass(frozen=True)
class Opened:
    """A file of the drawing settings opened on the window's chooser (`DrawFileIO.read`).

    Attributes
    ----------
    content : dict
        The whole file, for the page.
    recursive : bool
        For a folder, whether its subfolders were read too.
    found : list of str
        The path found for each input, in order; empty when any is missing.
    missing : list of str
        The absolute paths of the inputs found at neither of their paths.
    join_found : list of str
        The path found for each of the table joined (``source.join.paths``),
        in order; empty when any is missing or the input was not joined.
    join_missing : list of str
        The absolute paths of the table joined found at neither of their
        paths.
    """

    content: dict
    recursive: bool
    found: list[str]
    missing: list[str]
    join_found: list[str]
    join_missing: list[str]


def _found(resolved: list[Path] | Missing) -> tuple[list[str], list[str]]:
    """Return the paths `resolve` found and those it did not; one of the two is empty."""
    if isinstance(resolved, Missing):
        return [], resolved.paths
    return [str(p) for p in resolved], []


class DrawFileIO:
    """What the window does with files of the drawing settings: open one on the chooser, name and write one saved.

    ``__main__`` hands it to the window (``ddviz.desktop.window.run_window``),
    which does not import `ddviz.shared`.
    """

    def read(self, json_path: Path) -> Opened:
        """Read the file `json_path` and find its data (`parse`, `resolve`).

        Parameters
        ----------
        json_path : pathlib.Path
            The file picked or dropped.

        Returns
        -------
        Opened
            The file and its data found or missing.

        Raises
        ------
        ValueError
            With the message the chooser shows, also for a file that cannot
            be read or is not UTF-8.
        """
        try:
            text = json_path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as error:
            raise _unreadable(str(error)) from error
        draw = parse(text)
        found, missing = _found(resolve(draw.paths, draw.relative, json_path))
        join_found: list[str] = []
        join_missing: list[str] = []
        if draw.join is not None:
            join_found, join_missing = _found(resolve(draw.join["paths"], draw.join["relative"], json_path))
        return Opened(draw.content, draw.recursive, found, missing, join_found, join_missing)

    def default_name(self, first: Path) -> str:
        """Return the default name of the file for an input whose first item is `first` (`default_name`)."""
        return default_name(first, first.is_dir())

    def write(self, content: dict, target: Path) -> None:
        """Write the file's `content` at `target`, with the paths of the input and of the table joined from there (`relative_paths`).

        Raises
        ------
        OSError
            When it cannot be written.
        """
        paths = [Path(p) for p in content["source"]["paths"]]
        source = {**content["source"], "relative": relative_paths(paths, target)}
        join = source["join"]
        if join is not None:
            joined = [Path(p) for p in join["paths"]]
            source["join"] = {**join, "relative": relative_paths(joined, target)}
        text = json.dumps({**content, "source": source}, ensure_ascii=False, indent=2)
        target.write_text(text + "\n", encoding="utf-8")
