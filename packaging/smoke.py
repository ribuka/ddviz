r"""Check that the built exes run: ``dist\ddviz\ddviz.exe`` and ``ddviewer.exe``.

Run from the repository root with ``uv run packaging/smoke.py`` after
``packaging/build.py``, or ``uv run packaging/smoke.py <exe>`` for an exe
elsewhere (an unzipped release). It checks that the notices and
``ddviewer.exe`` are next to the exe, that the two exes share one
``_internal``, that no WebView2 Runtime is, that the .NET Standard support files of
``packaging/netfx`` are next to pythonnet's ``Python.Runtime.dll``, and that
``licenses`` has pyarrow's ``NOTICE.txt`` and Python's ``LICENSE.txt``, that
no distribution that the build leaves out (``packaging/excluded_packages.py``)
is in ``_internal`` or ``licenses``, and
that the large table's script and stylesheet are in ``_internal`` byte for
byte as in the installed ``awesome_datatable_large`` (its ``STATIC_DIR``), with
``awesome_datatable``'s templates beside them, and the Viewer's and the
shared static files byte for byte as in ``src/ddviewer/static`` and
``src/ddcommon/static``. It then
writes a small Parquet file, starts ``ddviz.exe --worker`` and has it count
the non-null values (polars and pyarrow, inside the exe), then checks the
counts. It also has workers write
the index of a column's levels and search it (the filter card's candidates,
`ddviz.compute.levelindex`), and checks what they found, has one join
two tables by keys (polars-helpers, `ddviz.compute.join`), and has one write
the parts of a flag of duplicates over two files (polars-helpers,
`ddviz.compute.duplicateflags`), and has one read the selected rows of a
box for the selection table, a column of times with a time zone among them
(awesome_datatable_large's reader, `ddviz.compute.tasks.largetable`). It starts ``ddviewer.exe --worker`` for
the table's columns, for its cells, for both in one child started with
``--reuse`` (the ``table`` pool's, which answers task after task), for a
column by expression written to a
file and for the cells of the table with that column, and for a flag of
duplicates (polars-helpers, `ddviewer.compute.duplicates`) and the cells of
the table with it, and for a join by keys (polars-helpers,
`ddviewer.compute.join`) and the cells of the table with it, and for the cells
of columns of times with a time zone, and checks the answers
(`ddviewer.compute.tasks`). The times with a time zone show that the exe has
the ``tzdata`` package: Windows has no IANA time zone data of its own (Issue
#567). Last, it copies the
folder under ``tmp\exe-smoke\``, marks the copy's DLLs as from the internet
and checks that its ``ddviz.exe --check-desktop-runtime`` unblocks them and
loads pythonnet and the WebView2 SDK (`desktop_check`). The window is not
opened: a CI runner has no desktop to show it on.
"""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import desktop_check
import pyarrow as pa
import pyarrow.parquet as pq
from awesome_datatable_large import STATIC_DIR
from bundled_licenses import normalized_name
from excluded_packages import EXCLUDED

from ddviewer.shared.tasks import (
    DuplicateWriteTask,
    ExpressionWriteTask,
    JoinTask,
    TableTask,
)
from ddviewer.shared.transforms import Transform, transform_file
from ddviewer.workers.worker import REUSE
from ddviz.shared.scatter import ScatterSpec, Selection
from ddviz.shared.tasks import LargeTableTask, SourceFiles, task_to_dict
from ddviz.workers.worker import REUSE as DDVIZ_REUSE

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "dist" / "ddviz" / "ddviz.exe"
#: The Viewer's exe, next to EXE.
VIEWER = "ddviewer.exe"
#: The static files of the Viewer and those both apps share (the title
#: bar's row): their sources, and where they are in the exe.
STATIC_FILES = (
    (ROOT / "src" / "ddviewer" / "static", Path("_internal") / "ddviewer" / "static"),
    (ROOT / "src" / "ddcommon" / "static", Path("_internal") / "ddcommon" / "static"),
)
#: Where the copies with marked DLLs are made, one folder per run.
WORK = ROOT / "tmp" / "exe-smoke"
TIMEOUT_S = 120
#: 2026-01-01 00:00:00 UTC and a null, the values of the times with a time zone.
UTC_TIMES = [dt.datetime(2026, 1, 1, tzinfo=dt.UTC), None]
NOTICES = (
    "LICENSE-WebView2-SDK.txt",
    "LICENSE-NETStandard.txt",
    "THIRD-PARTY-NOTICES-NETStandard.txt",
    "NOTICE.txt",
)
#: The .NET Standard support files that the build puts in PYTHONNET_RUNTIME.
NETFX = ROOT / "packaging" / "netfx"
PYTHONNET_RUNTIME = Path("_internal") / "pythonnet" / "runtime"
#: The large table's files in the exe: where its STATIC_DIR points there.
LARGE_TABLE_STATIC = Path("_internal") / "awesome_datatable_large" / "static"
LARGE_TABLE_FILES = ("large_table.js", "large_table.css", "column_index.js")
#: A template of awesome_datatable, which the large table's reader imports.
DATATABLE_TEMPLATE = Path("_internal") / "awesome_datatable" / "templates" / "datatable" / "macros.html"


def run_worker(exe: Path, *tasks: dict, args: tuple[str, ...] = ()) -> list[dict]:
    """Run tasks in ``exe --worker`` and return its protocol messages.

    Parameters
    ----------
    exe : pathlib.Path
        The ddviz or the Viewer's exe.
    *tasks : dict
        The tasks, as the exe's child takes them: one, unless ``args`` has
        the child answer task after task.
    args : tuple of str
        Arguments after ``--worker``.

    Returns
    -------
    list of dict
        The messages the worker wrote to stdout, in order.
    """
    proc = subprocess.run(
        [str(exe), "--worker", *args],
        env=desktop_check.no_splash_env(),
        input="".join(json.dumps(task) + "\n" for task in tasks),
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"worker exited {proc.returncode}: {proc.stderr}")
    return [json.loads(line) for line in proc.stdout.splitlines() if line]


def run_task(exe: Path, task: dict, out: Path) -> dict:
    """Run one task in ``exe --worker`` and return its manifest.

    Parameters
    ----------
    exe : pathlib.Path
        The ddviz exe.
    task : dict
        The task with its ``"kind"``.
    out : pathlib.Path
        Directory the task writes into.

    Returns
    -------
    dict
        The manifest the task wrote.
    """
    messages = run_worker(exe, {**task, "out": str(out)})
    kinds = [m["type"] for m in messages]
    if kinds[0] != "ready" or kinds[-1] != "done":
        raise RuntimeError(f"unexpected messages: {messages}")
    return json.loads((out / "manifest.json").read_text(encoding="utf-8"))


def check_levels(exe: Path, tmp: Path) -> None:
    """Fail unless workers write the index of a column's levels and find the levels of a search.

    Parameters
    ----------
    exe : pathlib.Path
        The ddviz exe.
    tmp : pathlib.Path
        An empty directory to write into.
    """
    data = tmp / "levels.parquet"
    values = ["ID10", "ID2", "abc", "ABC-1", "ID2", None, "ID10", "ID10"]
    pq.write_table(pa.table({"g": values}), data)
    index = tmp / "index.parquet"
    task = {"kind": "level_index", "parts": [str(data)], "column": "g", "index": str(index)}
    built = run_task(exe, task, tmp / "index")
    if built["index"] != str(index) or built["n_levels"] != 4 or not index.is_file():
        raise RuntimeError(f"unexpected index: {built}")
    task = {"kind": "level_search", "index": str(index), "query": "id", "order": "count"}
    found = run_task(exe, task, tmp / "search")
    expected = {"levels": [["ID10", 3], ["ID2", 2]], "truncated": False, "n_levels": 4}
    if {k: found[k] for k in expected} != expected:
        raise RuntimeError(f"unexpected search: {found}")


def check_join(exe: Path, tmp: Path) -> None:
    """Fail unless a worker joins two tables by keys and writes the map of the rows and ``_joined``.

    Parameters
    ----------
    exe : pathlib.Path
        The ddviz exe.
    tmp : pathlib.Path
        An empty directory to write into.
    """
    left, right = tmp / "left.parquet", tmp / "right.parquet"
    pq.write_table(pa.table({"k": pa.array([1, 2, 3, None], pa.int64())}), left)
    pq.write_table(pa.table({"lot": pa.array([3, 2, 9], pa.int32())}), right)
    maps, joined = tmp / "map.parquet", tmp / "joined.parquet"
    task = {
        "kind": "join",
        "keys": [{"left": "k", "right": "lot"}],
        "left": {"k": [str(left)]},
        "right": {"lot": [str(right)]},
        "rows": [4],
        "right_rows": 3,
        "maps": [str(maps)],
        "indicator": "_joined",
        "indicators": [str(joined)],
    }
    found = run_task(exe, task, tmp / "join")
    rows = pq.read_table(maps).column("row").to_pylist()
    indicator = pq.read_table(joined).column("_joined").to_pylist()
    if (found["matched"], rows, indicator) != (
        2,
        [None, 1, 0, None],
        ["left_only", "both", "both", "left_only"],
    ):
        raise RuntimeError(f"unexpected join: {found}, {rows}, {indicator}")


def check_duplicate_flag(exe: Path, tmp: Path) -> None:
    """Fail unless a worker writes the parts of a flag of duplicates over two files, a row of one repeated in the other.

    Parameters
    ----------
    exe : pathlib.Path
        The ddviz exe.
    tmp : pathlib.Path
        An empty directory to write into.
    """
    ids = [[1, 2, 1], [3, 2]]
    days = [["mon", "mon", "mon"], ["tue", "mon"]]
    sources: dict[str, list[str]] = {"id": [], "day": []}
    for i, (id_, day) in enumerate(zip(ids, days, strict=True)):
        for column, values in (("id", pa.array(id_, pa.int64())), ("day", pa.array(day))):
            path = tmp / f"{column}{i}.parquet"
            pq.write_table(pa.table({column: values}), path)
            sources[column].append(str(path))
    parts = [str(tmp / f"duplicated{i}.parquet") for i in range(2)]
    task = {
        "kind": "duplicate_flag",
        "sources": sources,
        "name": "duplicated",
        "labels": ["duplicated", "unique"],
        "parts": parts,
        "rows": [3, 2],
    }
    out = tmp / "duplicate"
    found = run_task(exe, task, out)
    values = [pq.read_table(p).column("duplicated").to_pylist() for p in parts]
    expected = [["duplicated", "duplicated", "duplicated"], ["unique", "duplicated"]]
    if (found["nonnull"], values, (out / "duplicates").exists()) != (dict(zip(parts, [3, 2], strict=True)), expected, False):
        raise RuntimeError(f"unexpected flag of duplicates: {found}, {values}")


def check_large_table(exe: Path, tmp: Path) -> None:
    """Fail unless a worker reads the rows a box selects for the selection table, with their row numbers and values.

    Its column of times with a time zone needs the ``tzdata`` package in the
    exe: the reader makes Python's times of them, which look the zone up.

    Parameters
    ----------
    exe : pathlib.Path
        The ddviz exe.
    tmp : pathlib.Path
        An empty directory to write into.
    """
    files = {}
    tokyo = pa.array(UTC_TIMES * 2 + UTC_TIMES[1:], pa.timestamp("us", tz="Asia/Tokyo"))
    for column, values in (
        ("x", [0.5, 2.0, 1.5, None, 1.0]),
        ("y", [1.0, 1.0, 9.0, 1.0, 1.0]),
        ("g", ["a", "b", "c", "d", None]),
        ("t", tokyo),
    ):
        files[column] = [str(tmp / f"table-{column}.parquet")]
        pq.write_table(pa.table({column: values}), files[column][0])
    spec = ScatterSpec(
        files=files,
        x=["x"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=100,
        height=100,
        hover=["x", "y"],
        selection=Selection(x="x", y="y", x_range=[0.0, 1.5], y_range=[0.0, 2.0]),
    )
    cache = tmp / "table-cache"
    cache.mkdir()
    view = {"filters": {"equals": {"__selected__": ["true"]}}}
    task = LargeTableTask(
        op="read",
        spec=spec,
        columns=["x", "g", "t"],
        dtypes={},
        total_columns=3,
        parts={c: files[c] for c in ("x", "g", "t")},
        source=SourceFiles([], [], "", {}, {}),
        selected="__selected__",
        request={"seq": 1, "rows": [0, 10], "columns": [0, 3], "view": view},
        cache_dir=str(cache),
        version=0,
        table="selection",
    )
    found = run_task(exe, task_to_dict(task), tmp / "table")
    response = found.get("response", {})
    cells = [["0.5", "1"], ["a", None], ["2026-01-01 09:00:00", None]]
    if (response.get("row_numbers"), response.get("cells")) != ([0, 4], cells):
        raise RuntimeError(f"unexpected read of the table: {found}")
    check_large_table_reused(exe, task, tmp)


def check_large_table_reused(exe: Path, task: LargeTableTask, tmp: Path) -> None:
    """Fail unless ddviz's worker started to be reused (``--worker --reuse``, the ``tableread`` pool's) answers two reads of the table in turn, the second of another row.

    Parameters
    ----------
    exe : pathlib.Path
        The ddviz exe.
    task : LargeTableTask
        The read of `check_large_table` (the rows 0 and 4 selected).
    tmp : pathlib.Path
        The directory of `check_large_table`.
    """
    second = LargeTableTask(**{**vars(task), "request": {**task.request, "seq": 2, "rows": [1, 2]}})
    outs = [tmp / "reused-1", tmp / "reused-2"]
    tasks = [{**task_to_dict(t), "out": str(out)} for t, out in zip((task, second), outs, strict=True)]
    messages = run_worker(exe, *tasks, args=(DDVIZ_REUSE,))
    if [m["type"] for m in messages if m["type"] != "progress"] != ["ready", "done", "done"]:
        raise RuntimeError(f"unexpected messages of ddviz's reused worker: {messages}")
    found = [json.loads((out / "manifest.json").read_text(encoding="utf-8")).get("response", {}) for out in outs]
    answers = [(r.get("row_numbers"), r.get("cells")) for r in found]
    cells = [["0.5", "1"], ["a", None], ["2026-01-01 09:00:00", None]]
    if answers != [([0, 4], cells), ([4], [["1"], [None], [None]])]:
        raise RuntimeError(f"unexpected answers of ddviz's reused worker: {found}")


def run_viewer_task(exe: Path, task: TableTask | ExpressionWriteTask | DuplicateWriteTask | JoinTask) -> dict:
    """Run one task in the Viewer's ``exe --worker`` and return its answer's ``response``.

    Parameters
    ----------
    exe : pathlib.Path
        The Viewer's exe.
    task : TableTask, ExpressionWriteTask, DuplicateWriteTask or JoinTask
        The task (`ddviewer.shared.tasks`).

    Returns
    -------
    dict
        The answer's ``response``.
    """
    messages = run_worker(exe, task.to_dict())
    if [m["type"] for m in messages] != ["ready", "done"] or "response" not in messages[-1]["answer"]:
        raise RuntimeError(f"unexpected messages of {exe}: {messages}")
    return messages[-1]["answer"]["response"]


def check_viewer(exe: Path, tmp: Path) -> None:
    """Fail unless the Viewer's child answers the columns and the cells of a small file, adds a column by expression to it, flags the duplicates of the file read twice, and joins another file to it by keys.

    The answers show that the bootloader started Python from the shared
    ``_internal``, that ``ddviewer.__main__`` ran its child entry point, and
    that polars, the expressions' modules (`ddcommon.compute`),
    polars-helpers and the large table's reader read and write files inside
    the exe. The window is not opened.

    Parameters
    ----------
    exe : pathlib.Path
        The Viewer's exe.
    tmp : pathlib.Path
        An empty directory to write into.
    """
    data = tmp / "viewer.parquet"
    pq.write_table(pa.table({"n": pa.array([1, 2, None], pa.int64()), "g": ["a", None, "c"]}), data)
    cache = tmp / "viewer-cache"
    cache.mkdir()
    files = (str(data),)
    info = run_viewer_task(exe, TableTask("info", files, str(cache)))
    names = [column["name"] for column in info["columns"]]
    if (info["total_rows"], names) != (3, ["n", "g"]):
        raise RuntimeError(f"unexpected columns of the Viewer: {info}")
    request = {"seq": 1, "rows": [0, 3], "columns": [0, 2]}
    read = run_viewer_task(exe, TableTask("read", files, str(cache), request))
    if read["cells"] != [["1", "2", None], ["a", None, "c"]]:
        raise RuntimeError(f"unexpected cells of the Viewer: {read}")
    check_viewer_reused(exe, files, cache)
    expr, path = 'pl.col("n") * 10', transform_file(cache, 1)
    run_viewer_task(exe, ExpressionWriteTask(files, (), expr, "m", str(path)))
    added = Transform(1, "expression", {"name": "m", "expr": expr}, ("m",), ("n",), str(path))
    request = {"seq": 2, "rows": [0, 3], "columns": [0, 3]}
    read = run_viewer_task(exe, TableTask("read", files, str(cache), request, (added,)))
    if read["cells"] != [["1", "2", None], ["a", None, "c"], ["10", "20", None]]:
        raise RuntimeError(f"unexpected cells of the Viewer's column by expression: {read}")
    # The file twice: every row of one is a row of the other, its null too.
    twice, path = (str(data), str(data)), transform_file(cache, 2)
    run_viewer_task(exe, DuplicateWriteTask(twice, (), ("n", "g"), ("duplicated", "unique"), "d", str(path)))
    definition = {"name": "d", "subset": ["n", "g"], "labels": ["duplicated", "unique"]}
    flag = Transform(2, "duplicate", definition, ("d",), ("n", "g"), str(path))
    request = {"seq": 3, "rows": [0, 6], "columns": [2, 3]}
    read = run_viewer_task(exe, TableTask("read", twice, str(cache), request, (flag,)))
    if read["cells"] != [["duplicated"] * 6]:
        raise RuntimeError(f"unexpected cells of the Viewer's flag of duplicates: {read}")
    check_viewer_join(exe, files, cache)


def check_viewer_reused(exe: Path, files: tuple[str, ...], cache: Path) -> None:
    """Fail unless the Viewer's child started to be reused (``--worker --reuse``, the ``table`` pool's) answers two tasks of the table in turn.

    Parameters
    ----------
    exe : pathlib.Path
        The Viewer's exe.
    files : tuple of str
        The small file of `check_viewer` (``n`` 1, 2, null and ``g``).
    cache : pathlib.Path
        The process's cache folder.
    """
    tasks = (
        TableTask("info", files, str(cache)).to_dict(),
        TableTask("read", files, str(cache), {"seq": 5, "rows": [1, 3], "columns": [0, 1]}).to_dict(),
    )
    messages = run_worker(exe, *tasks, args=(REUSE,))
    if [m["type"] for m in messages] != ["ready", "done", "done"]:
        raise RuntimeError(f"unexpected messages of the Viewer's reused child: {messages}")
    info, read = (m["answer"].get("response", {}) for m in messages[1:])
    if (info.get("total_rows"), read.get("cells")) != (3, [["2", None]]):
        raise RuntimeError(f"unexpected answers of the Viewer's reused child: {messages}")


def check_viewer_join(exe: Path, files: tuple[str, ...], cache: Path) -> None:
    """Fail unless the Viewer's child joins a file by keys to the small file of `check_viewer`, and the table reads the columns it added.

    Parameters
    ----------
    exe : pathlib.Path
        The Viewer's exe.
    files : tuple of str
        The small file (``n`` 1, 2, null and ``g``).
    cache : pathlib.Path
        The process's cache folder.
    """
    joined = cache.parent / "viewer-joined.parquet"
    pq.write_table(pa.table({"k": pa.array([2, 1, 5], pa.int32()), "v": ["two", "one", "five"]}), joined)
    path, keys = transform_file(cache, 3), ({"left": "n", "right": "k"},)
    made = run_viewer_task(exe, JoinTask(files, (), "key", keys, (str(joined),), 3, ("n", "g"), str(path)))
    if (made["names"], made["matched"]) != ({"_joined": None, "v": "v"}, 2):
        raise RuntimeError(f"unexpected join of the Viewer: {made}")
    definition = {"path": str(joined), "by": "key", "keys": list(keys)}
    join = Transform(3, "join", definition, ("_joined", "v"), ("n",), str(path), True)
    request = {"seq": 4, "rows": [0, 3], "columns": [2, 4]}
    read = run_viewer_task(exe, TableTask("read", files, str(cache), request, (join,)))
    if read["cells"] != [["both", "both", "left_only"], ["one", "two", None]]:
        raise RuntimeError(f"unexpected cells of the Viewer's join: {read}")


def check_viewer_time_zones(exe: Path, tmp: Path) -> None:
    """Fail unless the Viewer's child reads columns of times with a time zone as the time on the zone's clock.

    The reader makes Python's times of them, which look the zone up: this
    needs the ``tzdata`` package in the exe, as Windows has no IANA time
    zone data of its own (Issue #567).

    Parameters
    ----------
    exe : pathlib.Path
        The Viewer's exe.
    tmp : pathlib.Path
        An empty directory to write into.
    """
    data = tmp / "viewer-zones.parquet"
    tokyo = pa.array(UTC_TIMES, pa.timestamp("us", tz="Asia/Tokyo"))
    new_york = pa.array(UTC_TIMES, pa.timestamp("ms", tz="America/New_York"))
    pq.write_table(pa.table({"tokyo": tokyo, "new_york": new_york}), data)
    cache = tmp / "viewer-zones-cache"
    cache.mkdir()
    request = {"seq": 1, "rows": [0, 2], "columns": [0, 2]}
    read = run_viewer_task(exe, TableTask("read", (str(data),), str(cache), request))
    if read["cells"] != [["2026-01-01 09:00:00", None], ["2025-12-31 19:00:00", None]]:
        raise RuntimeError(f"unexpected cells of the Viewer's times with a time zone: {read}")


def check_static_assets(folder: Path, static: Path, target: Path) -> None:
    """Fail unless a folder of static files is in the exe, byte for byte.

    Parameters
    ----------
    folder : pathlib.Path
        The folder of the exes.
    static : pathlib.Path
        The folder of the files' sources.
    target : pathlib.Path
        Where the files are in the exe, relative to `folder`.
    """
    sources = sorted(p for p in static.rglob("*") if p.is_file())
    if not sources:
        raise RuntimeError(f"no static files in {static}")
    for source in sources:
        copy = folder / target / source.relative_to(static)
        if not copy.is_file() or copy.read_bytes() != source.read_bytes():
            raise RuntimeError(f"missing or changed: {copy}")


def check_layout(folder: Path, netfx: Path = NETFX) -> None:
    """Fail unless the folder has both exes on one ``_internal``, the notices, the .NET Standard support files and no WebView2 Runtime.

    Parameters
    ----------
    folder : pathlib.Path
        The folder of the exe.
    netfx : pathlib.Path
        The folder of the support files whose copies must be next to
        pythonnet's ``Python.Runtime.dll``, byte for byte.
    """
    if not (folder / VIEWER).is_file():
        raise RuntimeError(f"missing: {folder / VIEWER}")
    others = sorted(p.name for p in folder.glob("_internal*") if p.name != "_internal")
    if others or not (folder / "_internal").is_dir():
        raise RuntimeError(f"not one _internal in {folder}: _internal and {others}")
    for name in NOTICES:
        path = folder / name
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"missing or empty: {path}")
    if (folder / "webview2").exists():
        raise RuntimeError(f"a WebView2 Runtime is bundled: {folder / 'webview2'}")
    dlls = sorted(netfx.glob("*.dll"))
    if not dlls:
        raise RuntimeError(f"no .NET Standard support files in {netfx}")
    for dll in dlls:
        copy = folder / PYTHONNET_RUNTIME / dll.name
        if not copy.is_file() or copy.read_bytes() != dll.read_bytes():
            raise RuntimeError(f"missing or changed: {copy}")


def check_large_table_assets(folder: Path, static: Path = STATIC_DIR) -> None:
    """Fail unless the large table's files are in the exe, byte for byte, with awesome_datatable's template.

    Parameters
    ----------
    folder : pathlib.Path
        The folder of the exe.
    static : pathlib.Path
        The installed package's folder of the script and stylesheet.
    """
    for name in LARGE_TABLE_FILES:
        copy = folder / LARGE_TABLE_STATIC / name
        if not copy.is_file() or copy.read_bytes() != (static / name).read_bytes():
            raise RuntimeError(f"missing or changed: {copy}")
    if not (folder / DATATABLE_TEMPLATE).is_file():
        raise RuntimeError(f"missing or changed: {folder / DATATABLE_TEMPLATE}")


def check_licenses(folder: Path) -> None:
    r"""Fail unless ``licenses`` has pyarrow's ``NOTICE.txt`` and Python's ``LICENSE.txt``.

    ``build.py`` copies them there (`bundled_licenses`): pyarrow's notice,
    which Apache-2.0 requires with its license, and Python's license, which
    no distribution's metadata holds.

    Parameters
    ----------
    folder : pathlib.Path
        The folder of the exe.
    """
    for pattern in ("pyarrow-*/NOTICE.txt", "python-*/LICENSE.txt"):
        found = [p for p in (folder / "licenses").glob(pattern) if p.stat().st_size > 0]
        if not found:
            raise RuntimeError(f"missing or empty: {folder / 'licenses' / pattern}")


def check_excluded(folder: Path, excluded: dict[str, tuple[str, ...]] = EXCLUDED) -> None:
    r"""Fail if a distribution that the build leaves out is in the folder.

    Looks for its top-level modules in ``_internal`` (a folder, or a file such
    as an extension module), its ``.dist-info`` in ``_internal`` and its
    folder in ``licenses`` (``<name>-<version>``: ``build.py`` makes one for
    each distribution that a bundled file comes from, the PYZ's modules too).

    Parameters
    ----------
    folder : pathlib.Path
        The folder of the exe.
    excluded : dict of str to tuple of str
        The distributions by normalized name, and their top-level modules.
    """
    internal = folder / "_internal"
    modules = {module for names in excluded.values() for module in names}
    found = [p for p in internal.iterdir() if p.name.split(".")[0] in modules]
    found += [
        p for p in internal.glob("*.dist-info") if normalized_name(p.name.split("-")[0]) in excluded
    ]
    licenses = folder / "licenses"
    found += [p for p in licenses.iterdir() if normalized_name(p.name.rsplit("-", 1)[0]) in excluded]
    if found:
        raise RuntimeError(f"left out of the build but bundled: {', '.join(map(str, sorted(found)))}")


def main(argv: list[str]) -> int:
    """Run the check.

    Parameters
    ----------
    argv : list of str
        The command line arguments: the exe, or none for ``dist``.

    Returns
    -------
    int
        Exit code.
    """
    exe = Path(argv[0]).resolve() if argv else EXE
    check_layout(exe.parent)
    check_large_table_assets(exe.parent)
    for static, target in STATIC_FILES:
        check_static_assets(exe.parent, static, target)
    check_licenses(exe.parent)
    check_excluded(exe.parent)
    with tempfile.TemporaryDirectory(prefix="ddviz-smoke-") as tmp:
        data = Path(tmp) / "data.parquet"
        pq.write_table(pa.table({"x": [1.0, None, 3.0], "g": ["a", "b", None]}), data)
        task = {
            "kind": "nonnull",
            "paths": [str(data)],
            "names": ["x", "g"],
            "generated": [],
        }
        manifest = run_task(exe, task, Path(tmp) / "out")
        if manifest["rows"] != 3 or manifest["counts"] != [2, 2]:
            raise RuntimeError(f"unexpected result: {manifest}")
        check_levels(exe, Path(tmp))
        check_join(exe, Path(tmp))
        check_duplicate_flag(exe, Path(tmp))
        check_large_table(exe, Path(tmp))
        check_viewer(exe.parent / VIEWER, Path(tmp))
        check_viewer_time_zones(exe.parent / VIEWER, Path(tmp))
    n_dlls = desktop_check.check_marked_copy(exe.parent, WORK)
    print(
        f"ok: {exe} ran a nonnull task, the tasks of the levels, a join, a flag of duplicates and a read of the table;"
        f" {VIEWER} ran the tasks of the table's columns and cells, times with a time zone among them; a copy with {n_dlls} marked DLLs unblocked them and loaded the window's DLLs",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
