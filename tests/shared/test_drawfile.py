"""The file of the drawing settings: build, read and find its data (`ddviz.shared.drawfile`, Issue #287, #345)."""

from __future__ import annotations

import copy
import datetime as dt
import json
import sys
from pathlib import Path, PureWindowsPath

import pytest

from ddviz.shared.drawfile import (
    DrawFile,
    DrawFileIO,
    Missing,
    build,
    column_kind,
    default_name,
    parse,
    relative_paths,
    resolve,
)

#: Drawing settings of the page's shape (`captureSettings()` of app.js).
SETTINGS = {
    "zones": {
        "encoding": {
            "x": ["amount"],
            "y": ["shop"],
            "color": None,
            "symbol": "shop",
            "row": None,
            "col": None,
            "wrap": None,
            "elements": ["points"],
        },
        "numeric": [["amount", True], ["shop", False]],
        "temporal": [["amount", None], ["shop", None]],
        "stashed": ["symbol"],
    },
    "elements": {"chosen": ["points"], "blocked": ["smooth"]},
    "options": {
        "colorBins": None,
        "smoothing": {"method": "lowess", "frac": 0.3, "intercept": 2.5, "coef": "spearman", "band": "prediction"},
        "histogram": {
            "axis": "y",
            "bins": 20,
            "stat": "ratio_panel",
            "front": "hist",
            "kind": "ecdf",
            "multiple": "stack",
        },
        "bar": {"stat": "sum", "position": "fill", "error": "none", "labels": True},
        "shapeSize": 9,
        "lineWidth": None,
        "lineAggregation": "mean",
        "showNullRows": {"color": True},
        "keepLevels": {"color": False, "symbol": False},
        "wrapCols": None,
        "levelSizes": [["shop", {"a": 4}]],
        "levelShapes": {"column": "shop", "shapes": {"a": "square"}},
    },
    "axes": {
        "dialog": [
            [
                "amount",
                {
                    "dtick": None,
                    "unit": None,
                    "minor": None,
                    "lines": [{"type": "sigma", "value": 2, "color": "#c00", "dash": "dash"}],
                    "format": "auto",
                    "digits": None,
                    "separators": False,
                },
            ]
        ],
        "angles": [["x:amount", 45]],
        "logs": {"x": ["amount"], "y": []},
        "reversed": {"x": [], "y": []},
        "keepLevels": [],
    },
    "filters": [
        {
            "name": "shop",
            "numeric": False,
            "range": None,
            "levels": ["a"],
            "contains": "",
            "nulls": {"pick": False},
            "mode": "pick",
            "query": "",
            "order": "name",
            "stashed": False,
        }
    ],
}
COLUMNS = {"amount": "numeric", "shop": "categorical"}


def _with(path: str, value: object) -> dict:
    """Return `SETTINGS` with the key at the dotted `path` set to `value`, or removed for `...`."""
    settings = copy.deepcopy(SETTINGS)
    *parents, last = path.split(".")
    place = settings
    for key in parents:
        place = place[int(key)] if isinstance(place, list) else place[key]
    if value is ...:
        del place[last]
    else:
        place[last] = value
    return settings


def _text(**changes: object) -> str:
    """Return the text of a valid file, with `changes` to its keys (None removes one)."""
    content = build(SETTINGS, COLUMNS, [r"D:\data\a.parquet"], False, None, "0.1.6")
    for key, value in changes.items():
        if value is None:
            del content[key]
        else:
            content[key] = value
    return json.dumps(content)


def test_build_writes_the_format_and_the_paths_from_the_file() -> None:
    """The file holds the format, the input with its paths from the file's folder, the columns and the settings."""
    saved_at = dt.datetime(2026, 11, 18, 14, 30, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    content = build(
        SETTINGS,
        COLUMNS,
        [r"D:\data\sales\2026.parquet", r"d:\DATA\other"],
        True,
        PureWindowsPath(r"D:\data\graph.ddviz.json"),
        "0.1.6",
        saved_at,
    )
    assert content == {
        "format": "ddviz-draw-settings",
        "version": 18,
        "app_version": "0.1.6",
        "saved_at": "2026-11-18T14:30:00+09:00",
        "source": {
            "paths": [r"D:\data\sales\2026.parquet", r"d:\DATA\other"],
            "relative": [r"sales\2026.parquet", "other"],
            "recursive": True,
            "join": None,
            "flags": [],
        },
        "columns": COLUMNS,
        "settings": SETTINGS,
    }


def test_relative_paths_go_up_and_are_none_on_another_drive() -> None:
    """A path above the file goes up with `..`; any path on another drive makes them all None."""
    json_path = PureWindowsPath(r"C:\work\graphs\g.json")
    paths = [PureWindowsPath(r"C:\work\data\a.parquet"), PureWindowsPath(r"C:\work\graphs")]
    assert relative_paths(paths, json_path) == [r"..\data\a.parquet", "."]
    paths.append(PureWindowsPath(r"D:\data\b.parquet"))
    assert relative_paths(paths, json_path) is None
    assert (
        build(SETTINGS, COLUMNS, [str(p) for p in paths], False, json_path, "0")["source"]["relative"]
        is None
    )


def test_a_browsers_file_has_no_relative_paths() -> None:
    """Without where the file goes (a download), `relative` is null."""
    content = build(SETTINGS, COLUMNS, [r"C:\a.parquet"], False, None, "0")
    assert content["source"]["relative"] is None


def test_parse_reads_what_build_wrote() -> None:
    """A file built reads back with its input and content."""
    draw = parse(_text())
    assert draw == DrawFile(
        paths=[r"D:\data\a.parquet"],
        relative=None,
        recursive=False,
        content=json.loads(_text()),
        join=None,
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("{", "Could not read the drawing settings file: not JSON ("),
        ("[]", "Could not read the drawing settings file: not a JSON object"),
        (
            _text(format="other"),
            "Could not read the drawing settings file: format is not ddviz-draw-settings",
        ),
        (_text(version=None), "Could not read the drawing settings file: key version is missing"),
        (_text(settings=None), "Could not read the drawing settings file: key settings is missing"),
        (_text(columns=None), "Could not read the drawing settings file: key columns is missing"),
        (
            _text(source={"paths": ["a"], "recursive": False, "join": None, "flags": []}),
            "Could not read the drawing settings file: key source.relative is missing",
        ),
        (
            _text(source={"paths": [], "relative": None, "recursive": False, "join": None, "flags": []}),
            "Could not read the drawing settings file: key source.paths has a value of the wrong shape",
        ),
        (_text(version=1), "These drawing settings cannot be read (version 1; this ddviz reads version 18)."),
        (_text(version=2), "These drawing settings cannot be read (version 2; this ddviz reads version 18)."),
        (_text(version=3), "These drawing settings cannot be read (version 3; this ddviz reads version 18)."),
        (_text(version=4), "These drawing settings cannot be read (version 4; this ddviz reads version 18)."),
        (_text(version=5), "These drawing settings cannot be read (version 5; this ddviz reads version 18)."),
        (_text(version=6), "These drawing settings cannot be read (version 6; this ddviz reads version 18)."),
        (_text(version=7), "These drawing settings cannot be read (version 7; this ddviz reads version 18)."),
        (_text(version=8), "These drawing settings cannot be read (version 8; this ddviz reads version 18)."),
        (_text(version=9), "These drawing settings cannot be read (version 9; this ddviz reads version 18)."),
        (_text(version=10), "These drawing settings cannot be read (version 10; this ddviz reads version 18)."),
        (_text(version=12), "These drawing settings cannot be read (version 12; this ddviz reads version 18)."),
        (_text(version=13), "These drawing settings cannot be read (version 13; this ddviz reads version 18)."),
        (_text(version=14), "These drawing settings cannot be read (version 14; this ddviz reads version 18)."),
        (_text(version=15), "These drawing settings cannot be read (version 15; this ddviz reads version 18)."),
        (_text(version=16), "These drawing settings cannot be read (version 16; this ddviz reads version 18)."),
        (_text(version=17), "These drawing settings cannot be read (version 17; this ddviz reads version 18)."),
    ],
    ids=[
        "broken", "not-object", "format", "version-key", "settings", "columns", "relative", "paths", "version-1",
        "version-2", "version-3", "version-4", "version-5", "version-6", "version-7", "version-8", "version-9",
        "version-10", "version-12", "version-13", "version-14", "version-15", "version-16", "version-17",
    ],

)
def test_parse_refuses_with_the_message_shown(text: str, message: str) -> None:
    """Broken JSON, another format, a key missing or of the wrong form and another version are refused with the chooser's message."""
    with pytest.raises(ValueError) as caught:
        parse(text)
    assert str(caught.value).startswith(message)


@pytest.mark.parametrize(
    ("path", "value", "reason"),
    [
        ("elements", ..., "key settings.elements is missing"),
        ("zones.encoding.x", "amount", "key settings.zones.encoding.x has a value of the wrong shape"),
        ("zones.encoding.wrap", ..., "key settings.zones.encoding.wrap is missing"),
        ("zones.numeric", [["amount"]], "key settings.zones.numeric[0] has a value of the wrong shape"),
        ("options.levelSizes", None, "key settings.options.levelSizes has a value of the wrong shape"),
        ("options.levelShapes", {"column": "shop"}, "key settings.options.levelShapes.shapes is missing"),
        ("axes.logs", {"x": []}, "key settings.axes.logs.y is missing"),
        ("axes.dialog", [["amount", 1]], "key settings.axes.dialog[0][1] has a value of the wrong shape"),
        ("filters.0.name", ..., "key settings.filters[0].name is missing"),
        ("filters.0.numeric", 0, "key settings.filters[0].numeric has a value of the wrong shape"),
        ("options.smoothing", None, "key settings.options.smoothing has a value of the wrong shape"),
        ("options.smoothing", {}, "key settings.options.smoothing.method is missing"),
        ("options.smoothing.method", "spline", "key settings.options.smoothing.method has a value of the wrong shape"),
        ("options.smoothing.intercept", ..., "key settings.options.smoothing.intercept is missing"),
        ("options.smoothing.intercept", "2.5", "key settings.options.smoothing.intercept has a value of the wrong shape"),
        ("options.smoothing.coef", ..., "key settings.options.smoothing.coef is missing"),
        ("options.smoothing.coef", "kendall", "key settings.options.smoothing.coef has a value of the wrong shape"),
        ("options.smoothing.band", ..., "key settings.options.smoothing.band is missing"),
        ("options.smoothing.band", "both", "key settings.options.smoothing.band has a value of the wrong shape"),
        ("options.histogram", ..., "key settings.options.histogram is missing"),
        ("options.histogram", None, "key settings.options.histogram has a value of the wrong shape"),
        ("options.histogram.axis", "z", "key settings.options.histogram.axis has a value of the wrong shape"),
        ("options.histogram.stat", "density", "key settings.options.histogram.stat has a value of the wrong shape"),
        ("options.histogram.bins", ..., "key settings.options.histogram.bins is missing"),
        ("options.histogram.front", ..., "key settings.options.histogram.front is missing"),
        ("options.histogram.front", "bars", "key settings.options.histogram.front has a value of the wrong shape"),
        ("options.histogram.kind", ..., "key settings.options.histogram.kind is missing"),
        ("options.histogram.kind", "kde", "key settings.options.histogram.kind has a value of the wrong shape"),
        ("options.histogram.multiple", ..., "key settings.options.histogram.multiple is missing"),
        ("options.histogram.multiple", "overlay", "key settings.options.histogram.multiple has a value of the wrong shape"),
        ("options.bar", ..., "key settings.options.bar is missing"),
        ("options.bar", None, "key settings.options.bar has a value of the wrong shape"),
        ("options.bar.stat", ..., "key settings.options.bar.stat is missing"),
        ("options.bar.stat", "max", "key settings.options.bar.stat has a value of the wrong shape"),
        ("options.bar.position", ..., "key settings.options.bar.position is missing"),
        ("options.bar.position", "overlay", "key settings.options.bar.position has a value of the wrong shape"),
        ("options.bar.error", ..., "key settings.options.bar.error is missing"),
        ("options.bar.error", "range", "key settings.options.bar.error has a value of the wrong shape"),
        ("options.bar.labels", ..., "key settings.options.bar.labels is missing"),
        ("options.bar.labels", "yes", "key settings.options.bar.labels has a value of the wrong shape"),
        ("options.colorBins", 5, "key settings.options.colorBins has a value of the wrong shape"),
        ("options.shapeSize", "9", "key settings.options.shapeSize has a value of the wrong shape"),
        ("options.lineAggregation", None, "key settings.options.lineAggregation has a value of the wrong shape"),
        ("axes.dialog.0.1.lines", [{"type": "mean"}], "key settings.axes.dialog[0][1].lines[0].type has a value of the wrong shape"),
        ("axes.dialog.0.1.format", ..., "key settings.axes.dialog[0][1].format is missing"),
        ("axes.angles", [["x:amount", "45"]], "key settings.axes.angles[0][1] has a value of the wrong shape"),
        ("filters.0.mode", None, "key settings.filters[0].mode has a value of the wrong shape"),
        ("filters.0.stashed", ..., "key settings.filters[0].stashed is missing"),
        ("filters.0.stashed", 0, "key settings.filters[0].stashed has a value of the wrong shape"),
    ],
    ids=[
        "elements", "x", "wrap", "numeric", "level-sizes", "level-shapes", "logs", "dialog", "card-name",
        "card-numeric", "smoothing-null", "smoothing-empty", "smoothing-method", "smoothing-intercept-missing",
        "smoothing-intercept", "smoothing-coef-missing", "smoothing-coef", "smoothing-band-missing", "smoothing-band",
        "histogram-missing",
        "histogram-null", "histogram-axis", "histogram-stat", "histogram-bins", "histogram-front-missing",
        "histogram-front", "histogram-kind-missing", "histogram-kind", "histogram-multiple-missing",
        "histogram-multiple", "bar-missing", "bar-null", "bar-stat-missing", "bar-stat", "bar-position-missing",
        "bar-position", "bar-error-missing", "bar-error", "bar-labels-missing", "bar-labels", "color-bins", "shape-size",
        "line-aggregation", "line-type", "dialog-format", "angle", "card-mode",
        "card-stashed-missing", "card-stashed",
    ],
)
def test_parse_refuses_settings_the_page_cannot_apply(path: str, value: object, reason: str) -> None:
    """A key of the settings the page reads, missing or of the wrong form, is refused before the data opens (review of PR #336)."""
    with pytest.raises(ValueError) as caught:
        parse(_text(settings=_with(path, value)))
    assert str(caught.value) == f"Could not read the drawing settings file: {reason}"


def test_parse_takes_the_optional_and_any_values() -> None:
    """No shapes of the symbol levels, and any value of a setting the page passes on, are read."""
    settings = _with("options.levelShapes", None)
    settings["options"]["colorBins"] = {"n": 5, "by": "quantile"}
    settings["options"]["smoothing"] = {"method": "csaps", "p": None, "intercept": 0, "coef": "pearson", "band": "none"}
    assert parse(_text(settings=settings)).content["settings"] == settings


def test_parse_reads_the_bands_of_an_axis_dialog() -> None:
    """The lines of a dialog take the bands: a range, a band of σ and a band of quantiles (Issue #463)."""
    bands = [
        {"type": "range", "value": [1.5, 2.5], "color": "#c00", "dash": "dash"},
        {"type": "sigma_band", "value": 3, "color": "#0c0", "dash": "dash"},
        {"type": "quantile_band", "value": [5, 95], "color": "#00c", "dash": "dash"},
    ]
    settings = _with("axes.dialog.0.1.lines", bands)
    assert parse(_text(settings=settings)).content["settings"] == settings


def test_resolve_takes_the_absolute_path_then_the_relative_one(tmp_path: Path) -> None:
    """Each input is found at its absolute path, else from the file's folder; a folder counts as found."""
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.parquet").touch()
    (tmp_path / "moved").mkdir()
    (tmp_path / "moved" / "b.parquet").touch()
    json_path = tmp_path / "graphs" / "g.json"
    paths = [str(tmp_path / "data" / "a.parquet"), str(tmp_path / "gone" / "b.parquet"), str(tmp_path / "data")]
    relative = ["../data/x.parquet", "../moved/b.parquet", "../nothing"]
    assert resolve(paths, relative, json_path) == [
        tmp_path / "data" / "a.parquet",
        tmp_path / "moved" / "b.parquet",
        tmp_path / "data",
    ]


def test_resolve_returns_the_absolute_paths_found_nowhere(tmp_path: Path) -> None:
    """An input at neither path is missing, by its absolute path; so is any without relative paths."""
    (tmp_path / "a.parquet").touch()
    gone = str(tmp_path / "gone.parquet")
    assert resolve([str(tmp_path / "a.parquet"), gone], None, tmp_path / "g.json") == Missing([gone])
    assert resolve([gone], ["also-gone.parquet"], tmp_path / "g.json") == Missing([gone])


def test_column_kind_and_default_name() -> None:
    """The kinds are the page's three; the default name drops a file's extension, not a folder's."""
    assert column_kind({"numeric": True, "temporal": "date"}) == "temporal:date"
    assert column_kind({"numeric": True, "temporal": None}) == "numeric"
    assert column_kind({"numeric": False, "temporal": None}) == "categorical"
    assert default_name(PureWindowsPath(r"D:\data\2026.parquet"), False) == "2026.ddviz.json"
    assert default_name(PureWindowsPath(r"D:\data\v1.2"), True) == "v1.2.ddviz.json"


# ---- the table joined to the input (Issue #345, #358) ----

#: A join by keys, as the file's `build` is given it.
JOIN = {
    "paths": [r"D:\data\lots\a.parquet", r"D:\data\lots\b.parquet"],
    "recursive": False,
    "kind": "key",
    "keys": [{"left": "lot", "right": "lot_id"}],
    "columns": None,
    "same_names": "skip_equal",
}


def _joined(**changes: object) -> dict:
    """Return the ``source.join`` of a valid file, with `changes` to its keys (``...`` removes one)."""
    join = {**JOIN, "relative": None}
    for key, value in changes.items():
        if value is ...:
            del join[key]
        else:
            join[key] = value
    return join


def _source(join: object, flags: object = ()) -> dict:
    return {"paths": [r"D:\data\a.parquet"], "relative": None, "recursive": False, "join": join, "flags": list(flags)}


def test_build_writes_the_join_with_its_paths_from_the_file() -> None:
    """The join is kept as it was given, with its paths from the file's folder; null on another drive or without where the file goes."""
    json_path = PureWindowsPath(r"D:\data\graph.ddviz.json")
    content = build(SETTINGS, COLUMNS, [r"D:\data\a.parquet"], False, json_path, "0", join=JOIN)
    assert content["source"]["join"] == {**JOIN, "relative": [r"lots\a.parquet", r"lots\b.parquet"]}
    other = {**JOIN, "paths": [r"D:\data\lots\a.parquet", r"E:\b.parquet"]}
    content = build(SETTINGS, COLUMNS, [r"D:\data\a.parquet"], False, json_path, "0", join=other)
    assert content["source"]["join"]["relative"] is None
    content = build(SETTINGS, COLUMNS, [r"D:\data\a.parquet"], False, None, "0", join=JOIN)
    assert content["source"]["join"] == {**JOIN, "relative": None}
    assert build(SETTINGS, COLUMNS, [r"D:\data\a.parquet"], False, json_path, "0")["source"]["join"] is None
    for added in (
        {"columns": ["yield", "line"], "same_names": None},
        {"columns": None, "same_names": "skip"},
        {"columns": None, "same_names": "skip_equal"},
    ):
        content = build(SETTINGS, COLUMNS, [r"D:\data\a.parquet"], False, None, "0", join={**JOIN, **added})
        assert content["source"]["join"] == {**JOIN, **added, "relative": None}


@pytest.mark.parametrize(
    "join",
    [
        None,
        _joined(),
        _joined(kind="rows", keys=[]),
        _joined(relative=["a", "b"], recursive=True),
        _joined(columns=["yield", "line"], same_names=None),
        _joined(same_names="skip"),
        _joined(same_names="skip_equal"),
    ],
    ids=["null", "key", "rows", "relative", "columns", "skip", "skip-equal"],
)
def test_parse_reads_a_join(join: dict | None) -> None:
    """A null join, or one of either kind with or without relative paths, all its columns or some, reads back."""
    assert parse(_text(source=_source(join))).join == join


@pytest.mark.parametrize(
    ("join", "reason"),
    [
        ("absent", "key source.join is missing"),
        (_joined(keys=...), "key source.join has a value of the wrong shape"),
        (_joined(relative=...), "key source.join has a value of the wrong shape"),
        (_joined(kind="outer"), "key source.join has a value of the wrong shape"),
        (_joined(keys=[]), "key source.join has a value of the wrong shape"),
        (_joined(kind="rows"), "key source.join has a value of the wrong shape"),
        (_joined(relative=["a"]), "key source.join has a value of the wrong shape"),
        (_joined(paths=[]), "key source.join has a value of the wrong shape"),
        (_joined(recursive=None), "key source.join has a value of the wrong shape"),
        (_joined(keys=[{"left": "lot"}]), "key source.join has a value of the wrong shape"),
        ([], "key source.join has a value of the wrong shape"),
        (_joined(columns=[]), "key source.join has a value of the wrong shape"),
        (_joined(columns=["yield", 1]), "key source.join has a value of the wrong shape"),
        (_joined(columns="yield"), "key source.join has a value of the wrong shape"),
        (_joined(same_names="drop"), "key source.join has a value of the wrong shape"),
        (_joined(same_names="rename"), "key source.join has a value of the wrong shape"),
        (_joined(same_names=None), "key source.join has a value of the wrong shape"),
        (_joined(columns=["yield"], same_names="skip_equal"), "key source.join has a value of the wrong shape"),
        (_joined(columns=["yield"], same_names="skip"), "key source.join has a value of the wrong shape"),
        (_joined(columns=["yield"], same_names="rename"), "key source.join has a value of the wrong shape"),
        (_joined(columns=...), "key source.join has a value of the wrong shape"),
        (_joined(same_names=...), "key source.join has a value of the wrong shape"),
    ],
    ids=[
        "absent", "keys-missing", "relative-missing", "kind", "key-without-keys", "rows-with-keys",
        "relative-length", "paths-empty", "recursive", "pair", "not-object", "columns-empty", "columns-not-text",
        "columns-text", "same-names", "rename", "same-names-null", "columns-with-skip-equal", "columns-with-skip",
        "columns-with-rename", "columns-missing",
        "same-names-missing",
    ],
)
def test_parse_refuses_a_join_of_the_wrong_form(join: object, reason: str) -> None:
    """A join missing a key, of another kind, with keys that do not fit its kind or relative paths of another length is refused."""
    source = _source(join)
    if join == "absent":
        del source["join"]
    with pytest.raises(ValueError) as caught:
        parse(_text(source=source))
    assert str(caught.value) == f"Could not read the drawing settings file: {reason}"


def test_draw_file_io_finds_the_join_and_writes_its_paths_from_the_file(tmp_path: Path) -> None:
    """`write` fills the join's relative paths from where it is saved; `read` finds the table joined there once moved, or tells the paths missing."""
    old = tmp_path / "old"
    (old / "lots").mkdir(parents=True)
    (old / "a.parquet").touch()
    (old / "lots" / "b.parquet").touch()
    join = {**JOIN, "paths": [str(old / "lots" / "b.parquet")]}
    content = build(SETTINGS, COLUMNS, [str(old / "a.parquet")], False, None, "0", join=join)
    io = DrawFileIO()
    io.write(content, old / "graph.json")
    written = json.loads((old / "graph.json").read_text(encoding="utf-8"))
    assert written["source"]["join"] == {**join, "relative": [str(Path("lots") / "b.parquet")]}

    new = tmp_path / "new"
    old.rename(new)
    opened = io.read(new / "graph.json")
    assert (opened.found, opened.missing) == ([str(new / "a.parquet")], [])
    assert (opened.join_found, opened.join_missing) == ([str(new / "lots" / "b.parquet")], [])
    (new / "lots" / "b.parquet").unlink()
    opened = io.read(new / "graph.json")
    assert (opened.join_found, opened.join_missing) == ([], [str(old / "lots" / "b.parquet")])
    io.write(build(SETTINGS, COLUMNS, [str(new / "a.parquet")], False, None, "0"), new / "plain.json")
    assert io.read(new / "plain.json").join_missing == []


@pytest.mark.skipif(sys.platform != "win32", reason="drives are Windows'")
def test_draw_file_io_writes_no_relative_join_on_another_drive(tmp_path: Path) -> None:
    """A table joined on another drive than where the file is saved has no relative paths."""
    drive = "Z:" if tmp_path.drive.upper() != "Z:" else "Y:"
    join = {**JOIN, "paths": [rf"{drive}\lots\b.parquet"]}
    content = build(SETTINGS, COLUMNS, [str(tmp_path / "a.parquet")], False, None, "0", join=join)
    DrawFileIO().write(content, tmp_path / "graph.json")
    written = json.loads((tmp_path / "graph.json").read_text(encoding="utf-8"))
    assert written["source"]["join"]["relative"] is None
    assert written["source"]["relative"] == ["a.parquet"]


# ---- the flag columns (Issue #387, #403) ----

#: A flag column, as the file's `build` is given it and keeps it.
FLAG = {"kind": "condition", "column": "temp", "op": "ge", "value": 10.0, "labels": [">= 10", "< 10"], "name": "temp_ge_10"}


def test_build_writes_the_flags_in_their_order() -> None:
    """The flag columns are kept in the order given, their 6 keys only; none is an empty list."""
    other = {**FLAG, "op": "lt", "value": -3, "name": "temp_lt_-3", "extra": 1}
    content = build(SETTINGS, COLUMNS, [r"D:\data.parquet"], False, None, "0", flags=[FLAG, other])
    assert content["source"]["flags"] == [FLAG, {k: other[k] for k in FLAG}]
    assert build(SETTINGS, COLUMNS, [r"D:\data.parquet"], False, None, "0")["source"]["flags"] == []


def test_parse_reads_the_flags() -> None:
    """Flags of each operator, with the value of its shape, read back in their order."""
    values = (
        ("gt", 1), ("ge", 10.5), ("lt", -3), ("le", 0), ("between", [1, 10.5]), ("between", [2, 2]),
        ("eq", "Tokyo"), ("eq", ""), ("ne", "x"), ("contains", "abc def"),
    )
    flags = [{**FLAG, "op": op, "value": value} for op, value in values]
    draw = parse(_text(source=_source(None, flags)))
    assert draw.content["source"]["flags"] == flags


@pytest.mark.parametrize(
    ("flags", "reason"),
    [
        ("absent", "key source.flags is missing"),
        (None, "key source.flags has a value of the wrong shape"),
        ({"0": FLAG}, "key source.flags has a value of the wrong shape"),
        ([[FLAG]], "key source.flags has a value of the wrong shape"),
        ([{k: v for k, v in FLAG.items() if k != "name"}], "key source.flags has a value of the wrong shape"),
        ([{k: v for k, v in FLAG.items() if k not in ("kind", "labels")}], "key source.flags has a value of the wrong shape"),
        ([{**FLAG, "extra": 1}], "key source.flags has a value of the wrong shape"),
        ([{**FLAG, "kind": "expression"}], "key source.flags has a value of the wrong shape"),
        ([{**FLAG, "column": ""}], "key source.flags has a value of the wrong shape"),
        ([{**FLAG, "name": 1}], "key source.flags has a value of the wrong shape"),
        ([{**FLAG, "op": "in"}], "key source.flags has a value of the wrong shape"),
        ([{**FLAG, "value": True}], "key source.flags has a value of the wrong shape"),
        ([{**FLAG, "value": "10"}], "key source.flags has a value of the wrong shape"),
        ([{**FLAG, "value": None}], "key source.flags has a value of the wrong shape"),
        ([{**FLAG, "op": "between", "value": 1}], "key source.flags has a value of the wrong shape"),
        ([{**FLAG, "op": "between", "value": [3, 1]}], "key source.flags has a value of the wrong shape"),
        ([{**FLAG, "op": "between", "value": [1, True]}], "key source.flags has a value of the wrong shape"),
        ([{**FLAG, "op": "eq", "value": 1}], "key source.flags has a value of the wrong shape"),
        ([{**FLAG, "labels": [">= 10"]}], "key source.flags has a value of the wrong shape"),
        ([{**FLAG, "labels": [">= 10", ""]}], "key source.flags has a value of the wrong shape"),
        ([{**FLAG, "labels": [">= 10", 1]}], "key source.flags has a value of the wrong shape"),
        ([FLAG, {**FLAG, "op": None}], "key source.flags has a value of the wrong shape"),
    ],
    ids=[
        "absent", "null", "object", "nested", "name-missing", "former-shape", "extra-key", "kind", "column-empty",
        "name-not-text", "op", "value-bool", "value-text", "value-null", "range-number", "range-reversed",
        "range-bool", "eq-number", "labels-one", "labels-empty", "labels-not-text", "second",
    ],
)
def test_parse_refuses_flags_of_the_wrong_form(flags: object, reason: str) -> None:
    """Flags that are not a list of the 6 keys of their types are refused."""
    source = _source(None)
    if flags == "absent":
        del source["flags"]
    else:
        source["flags"] = flags
    with pytest.raises(ValueError) as caught:
        parse(_text(source=source))
    assert str(caught.value) == f"Could not read the drawing settings file: {reason}"


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_parse_refuses_a_threshold_that_is_not_finite(value: str) -> None:
    """JSON's NaN and infinities (which Python writes and reads) are no threshold."""
    text = _text(source=_source(None, [{**FLAG, "value": 0.5}])).replace('"value": 0.5', f'"value": {value}')
    with pytest.raises(ValueError, match="key source.flags has a value of the wrong shape"):
        parse(text)


#: A flag by expression, as the file's `build` is given it and keeps it (Issue #404).
EXPRESSION_FLAG = {"kind": "expression", "expr": '(pl.col("t") > 1)', "name": "f"}


def test_flags_by_expression_are_written_and_read() -> None:
    """A flag by expression keeps its 3 keys among the flags of a condition, in their order."""
    content = build(SETTINGS, COLUMNS, [r"D:\data\a.parquet"], False, None, "0", flags=[FLAG, {**EXPRESSION_FLAG, "x": 1}])
    assert content["source"]["flags"] == [FLAG, EXPRESSION_FLAG]
    draw = parse(_text(source=_source(None, [EXPRESSION_FLAG, FLAG])))
    assert draw.content["source"]["flags"] == [EXPRESSION_FLAG, FLAG]


@pytest.mark.parametrize(
    "flag",
    [
        {**EXPRESSION_FLAG, "expr": ""},
        {**EXPRESSION_FLAG, "expr": 1},
        {**EXPRESSION_FLAG, "name": ""},
        {k: v for k, v in EXPRESSION_FLAG.items() if k != "name"},
        {**EXPRESSION_FLAG, "column": "t"},
    ],
    ids=["expr-empty", "expr-number", "name-empty", "name-missing", "extra-key"],
)
def test_a_flag_by_expression_of_the_wrong_form_is_refused(flag: dict) -> None:
    """A flag by expression is its 3 keys alone, the expression and the name strings not empty."""
    with pytest.raises(ValueError, match="key source.flags has a value of the wrong shape"):
        parse(_text(source=_source(None, [flag])))


#: A flag of the selected rows, as the file's `build` is given it and keeps it (Issue #464), a step reading flags of each kind; the server reads its specs.
SELECTION_FLAG = {
    "kind": "selection",
    "name": "selection",
    "base": "unselected",
    "steps": [
        {"label": "selected", "spec": {"files": ["x", "y"]}, "refs": {}},
        {
            "label": "B",
            "spec": {},
            "refs": {
                "f": {k: v for k, v in FLAG.items() if k != "name"},
                "e": {"kind": "expression", "expr": "pl.col('x') > 1"},
                "s": {"kind": "selection", "base": "u", "steps": [{"label": "a", "spec": {}, "refs": {}}]},
            },
        },
    ],
}


def _read(refs: object) -> dict:
    """Return `SELECTION_FLAG` whose first step read `refs`."""
    return {**SELECTION_FLAG, "steps": [{"label": "a", "spec": {}, "refs": refs}]}


def test_flags_of_the_selected_rows_are_written_and_read() -> None:
    """A flag of the selected rows keeps its 4 keys among the other flags, in their order."""
    content = build(
        SETTINGS, COLUMNS, [r"D:\data.parquet"], False, None, "0", flags=[FLAG, {**SELECTION_FLAG, "labels": ["B"]}]
    )
    assert content["source"]["flags"] == [FLAG, SELECTION_FLAG]
    draw = parse(_text(source=_source(None, [SELECTION_FLAG, EXPRESSION_FLAG, FLAG])))
    assert draw.content["source"]["flags"] == [SELECTION_FLAG, EXPRESSION_FLAG, FLAG]


@pytest.mark.parametrize(
    "flag",
    [
        {k: v for k, v in SELECTION_FLAG.items() if k != "base"},
        {**SELECTION_FLAG, "labels": ["selected"]},
        {**SELECTION_FLAG, "name": ""},
        {**SELECTION_FLAG, "base": ""},
        {**SELECTION_FLAG, "base": 1},
        {**SELECTION_FLAG, "steps": []},
        {**SELECTION_FLAG, "steps": {"label": "a", "spec": {}, "refs": {}}},
        {**SELECTION_FLAG, "steps": [{"label": "a", "refs": {}}]},
        {**SELECTION_FLAG, "steps": [{"label": "a", "spec": {}}]},
        {**SELECTION_FLAG, "steps": [{"label": "a", "spec": {}, "refs": {}, "extra": 1}]},
        {**SELECTION_FLAG, "steps": [{"label": "", "spec": {}, "refs": {}}]},
        {**SELECTION_FLAG, "steps": [{"label": 1, "spec": {}, "refs": {}}]},
        {**SELECTION_FLAG, "steps": [{"label": "a", "spec": [], "refs": {}}]},
        {**SELECTION_FLAG, "steps": [{"label": "a", "spec": None, "refs": {}}]},
        {**SELECTION_FLAG, "steps": ["a"]},
        _read([]),
        _read({"f": FLAG}),
        _read({"f": {"kind": "expression", "expr": ""}}),
        _read({"f": {"kind": "other"}}),
        _read({"s": {"kind": "selection", "base": "u", "steps": []}}),
    ],
    ids=[
        "base-missing", "extra-key", "name-empty", "base-empty", "base-number", "steps-empty", "steps-object",
        "spec-missing", "refs-missing", "step-extra-key", "label-empty", "label-number", "spec-list", "spec-null",
        "step-text", "refs-list", "read-named", "read-expression-empty", "read-kind", "read-selection-no-step",
    ],
)
def test_a_flag_of_the_selected_rows_of_the_wrong_form_is_refused(flag: dict) -> None:
    """A flag of the selected rows is its 4 keys alone: name and base strings not empty, steps a list not empty of a label (not empty), a spec (an object) and the flags read (an object of names to flags of the shape of ``source.flags`` but the name) alone."""
    with pytest.raises(ValueError, match="key source.flags has a value of the wrong shape"):
        parse(_text(source=_source(None, [flag])))


#: A flag of duplicates, as the file's `build` is given it and keeps it (Issue #538).
DUPLICATE_FLAG = {"kind": "duplicate", "columns": ["id", "day"], "labels": ["duplicated", "unique"], "name": "duplicated"}


def test_flags_of_duplicates_are_written_and_read() -> None:
    """A flag of duplicates keeps its 4 keys among the other flags, in their order, and a step of a flag of the selected rows may read one."""
    content = build(SETTINGS, COLUMNS, [r"D:\data.parquet"], False, None, "0", flags=[FLAG, {**DUPLICATE_FLAG, "x": 1}])
    assert content["source"]["flags"] == [FLAG, DUPLICATE_FLAG]
    read = _read({"d": {k: v for k, v in DUPLICATE_FLAG.items() if k != "name"}})
    draw = parse(_text(source=_source(None, [DUPLICATE_FLAG, read, FLAG])))
    assert draw.content["source"]["flags"] == [DUPLICATE_FLAG, read, FLAG]


@pytest.mark.parametrize(
    "flag",
    [
        {**DUPLICATE_FLAG, "columns": []},
        {**DUPLICATE_FLAG, "columns": "id"},
        {**DUPLICATE_FLAG, "columns": ["id", ""]},
        {**DUPLICATE_FLAG, "columns": ["id", 1]},
        {**DUPLICATE_FLAG, "columns": ["id", "id"]},
        {**DUPLICATE_FLAG, "labels": ["d"]},
        {**DUPLICATE_FLAG, "labels": ["d", ""]},
        {**DUPLICATE_FLAG, "labels": "d"},
        {**DUPLICATE_FLAG, "name": ""},
        {k: v for k, v in DUPLICATE_FLAG.items() if k != "labels"},
        {**DUPLICATE_FLAG, "expr": "x"},
        _read({"d": {"kind": "duplicate", "columns": [], "labels": ["d", "u"]}}),
    ],
    ids=[
        "columns-empty", "columns-text", "column-empty", "column-number", "column-twice", "labels-one",
        "label-empty", "labels-text", "name-empty", "labels-missing", "extra-key", "read-columns-empty",
    ],
)
def test_a_flag_of_duplicates_of_the_wrong_form_is_refused(flag: dict) -> None:
    """A flag of duplicates is its 4 keys alone: columns a list not empty of strings not empty, each once, labels two strings not empty, name a string not empty."""
    with pytest.raises(ValueError, match="key source.flags has a value of the wrong shape"):
        parse(_text(source=_source(None, [flag])))


#: A flag of a card of the local filter, as the file's `build` is given it and keeps it (Issue #680).
FILTER_FLAG = {"kind": "filter", "filter": {"column": "g", "levels": ["a", "b"]}, "labels": ["True", "False"], "name": "g_in_a_b"}


def test_flags_of_cards_are_written_and_read() -> None:
    """A flag of a card keeps its 4 keys among the other flags, in their order, and a step of a flag of the selected rows may read one."""
    content = build(SETTINGS, COLUMNS, [r"D:\data.parquet"], False, None, "0", flags=[FLAG, {**FILTER_FLAG, "x": 1}])
    assert content["source"]["flags"] == [FLAG, FILTER_FLAG]
    read = _read({"g_in_a_b": {k: v for k, v in FILTER_FLAG.items() if k != "name"}})
    draw = parse(_text(source=_source(None, [FILTER_FLAG, read, FLAG])))
    assert draw.content["source"]["flags"] == [FILTER_FLAG, read, FLAG]


@pytest.mark.parametrize(
    "flag",
    [
        {**FILTER_FLAG, "filter": "g"},
        {**FILTER_FLAG, "filter": None},
        {**FILTER_FLAG, "labels": ["True"]},
        {**FILTER_FLAG, "labels": ["True", ""]},
        {**FILTER_FLAG, "name": ""},
        {k: v for k, v in FILTER_FLAG.items() if k != "labels"},
        {**FILTER_FLAG, "expr": "x"},
        _read({"f": {"kind": "filter", "filter": [], "labels": ["a", "b"]}}),
    ],
    ids=["filter-text", "filter-null", "labels-one", "label-empty", "name-empty", "labels-missing", "extra-key", "read-filter-list"],
)
def test_a_flag_of_a_card_of_the_wrong_form_is_refused(flag: dict) -> None:
    """A flag of a card is its 4 keys alone: filter an object, labels two strings not empty, name a string not empty; what the filter holds is checked by the server."""
    with pytest.raises(ValueError, match="key source.flags has a value of the wrong shape"):
        parse(_text(source=_source(None, [flag])))


#: A card of a filter by an expression (Issue #633), as `filterSettings` of ``static/js/filters.js`` keeps it.
EXPRESSION_CARD = {"id": "c1", "expr": 'pl.col("amount") > pl.col("tax")', "columns": ["amount", "tax"], "stashed": True}


def test_parse_reads_a_card_of_an_expression_beside_a_column_card() -> None:
    """A card of an expression (an id, its text and the columns it reads) is read beside a card of a column."""
    settings = copy.deepcopy(SETTINGS)
    settings["filters"].append(EXPRESSION_CARD)
    assert parse(_text(settings=settings)).content["settings"]["filters"][1] == EXPRESSION_CARD


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"id": None}, "key settings.filters[0].id has a value of the wrong shape"),
        ({"columns": "amount"}, "key settings.filters[0].columns has a value of the wrong shape"),
        ({"expr": 1}, "key settings.filters[0].expr has a value of the wrong shape"),
        ({"columns": ...}, "key settings.filters[0].columns is missing"),
        ({"stashed": ...}, "key settings.filters[0].stashed is missing"),
        ({"stashed": None}, "key settings.filters[0].stashed has a value of the wrong shape"),
    ],
    ids=["id", "columns", "expr", "no-columns", "no-stashed", "stashed"],
)
def test_parse_refuses_a_card_of_an_expression_of_the_wrong_form(change: dict, reason: str) -> None:
    """A card with ``expr`` is checked as a card of an expression, not of a column."""
    card = {**EXPRESSION_CARD, **change}
    card = {k: v for k, v in card.items() if v is not ...}
    with pytest.raises(ValueError) as caught:
        parse(_text(settings=_with("filters", [card])))
    assert str(caught.value) == f"Could not read the drawing settings file: {reason}"
