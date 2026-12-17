"""The input the server plots, a Parquet file, a folder of them or several files: its schema, column cache and per-column facts.

The schema is read on the first request (Load) and kept in the column cache
until a source file is added, removed or changed. The files of a folder are
read one after another as one table, and so are several files
(`ddviz.shared.inputs`). Columns a plot
uses for the first time are converted into the column cache before the plot
task, and the plot reads them from there. The share of non-null values of
each column is measured once after Load and kept in the cache; the filter
pane's summary of a column is computed once per column, and so is the index
of a column's levels that a filter card searches. Another table can be
joined to the input once (`join`); its columns then come after the input's
and are used as any column (`ddviz.server.join`). A column of the input or
of a join may be transformed (`transform`, `ddviz.server.transforms`): its
parts are then those of its last transformation, written from the parts of
the columns it reads, and every reader of the column reads them.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import shutil
import uuid
from collections.abc import Callable, Collection
from pathlib import Path
from time import monotonic
from typing import assert_never

from fastapi import HTTPException

from ddviz.server.broker import Pool, TaskBroker
from ddviz.server.cancelling import Cancelling
from ddviz.server.errors import ensure_done
from ddviz.server.flags import (
    SAME_FLAG,
    SELECTION_LABELS,
    AnyFlag,
    DuplicateFlag,
    ExpressionFlag,
    FilterFlag,
    Flag,
    SelectionFlag,
    SelectionStep,
    check_condition,
    check_duplicate_rows,
    check_label,
    check_labels,
    new_duplicate_flag,
    new_filter_flag,
    new_flag,
    read_definition,
    read_expression_flag,
    read_filter,
    read_step_spec,
    selection_flag_name,
    step_spec,
)
from ddviz.server.join import (
    Join,
    JoinCheck,
    check_added,
    check_columns,
    check_keys,
    check_rows,
    choose_columns,
)
from ddviz.server.plan import expression_filter, parse_filters
from ddviz.server.settings import CacheSettings
from ddviz.server.tablecache import clear_table_entries, table_dir, table_entries
from ddviz.server.transforms import Made, Transform, check_restore, read_transform
from ddviz.shared.cache import SCHEMA, ColumnCache, evict
from ddviz.shared.flagexpr import ExpressionError
from ddviz.shared.flags import (
    duplicate_part_key,
    expression_part_key,
    filter_part_key,
    flag_part_key,
    selection_part_key,
    transform_part_key,
)
from ddviz.shared.generated import part_key
from ddviz.shared.inputs import input_label, parquet_files, unique
from ddviz.shared.joined import (
    MAP_COLUMN,
    join_id,
    joined_part_key,
    map_part_key,
)
from ddviz.shared.names import joined_names
from ddviz.shared.scatter import (
    PSEUDO_COLUMNS,
    RANGE_EXCLUDED,
    LocalFilter,
    ScatterSpec,
    filter_reads,
    read_column,
)
from ddviz.shared.tasks import (
    CHECK_TYPES,
    CHECKED,
    ConvertTask,
    DuplicateFlagTask,
    FilterFlagTask,
    FlagCheckTask,
    FlagExpressionTask,
    FlagTask,
    JoinConvertTask,
    JoinedFiles,
    JoinEqualTask,
    JoinRowsTask,
    JoinSummaryTask,
    JoinTask,
    LevelIndexTask,
    LevelSearchTask,
    NonnullTask,
    SchemaTask,
    SelectionFlagTask,
    SourceFiles,
    SummaryTask,
)

# Files in the column cache's directory of an input: its columns, the rows
# of each source file and the columns cast to a common type; and the share
# of non-null values of each column. A later Load needs no task; the cache
# discards them when a source file is added, removed or changed.
SCHEMA_JSON = "schema.json"
NONNULL = "nonnull.json"
# The non-null values of each part a join wrote (`Source.join`), in a file
# per join (`ddviz.shared.joined.join_id`).
JOINED_NONNULL = "joined-{}.json"
# The non-null values of each part of a flag column or of a column
# transformed written (`Source._convert_flags`, `Source._write_transform`).
FLAGS_NONNULL = "flags.json"
# Orders of a filter card's levels (`ddviz.compute.levelindex.ORDERS`).
LEVEL_ORDERS = ("name", "count")
# Seconds a column's parts are not touched again after a touch began
# (`Source.touch_later`): their modification times only order the columns
# to evict past the size limit and age them by days for the time limit, so
# touching each part on every zoom would only put work in the threads that
# the requests' conversions and reads use.
TOUCH_INTERVAL_SECONDS = 3600

_log = logging.getLogger(__name__)


class Source:
    """The input of the server and what is known of its columns.

    Parameters
    ----------
    paths : list of str
        Absolute paths of the input: a Parquet file, a folder of Parquet
        files, or several Parquet files read one after another as one table.
    recursive : bool
        For a folder, also read the files in its subfolders.
    cache_root : pathlib.Path
        Directory of the column cache; kept across runs.
    index_dir : pathlib.Path
        Directory of the indexes of the levels a filter card searches, under
        the run's directory, which the server removes when it stops.
    cache_limits : callable
        Returns the limits of the column cache in effect, which each cleaning
        of the cache reads when it starts.
    broker : TaskBroker
        Runs the tasks that read the files.
    types_dir : pathlib.Path
        Directory of the empty Parquet files of the types of the columns
        transformed (`Transform`), under the run's directory, which the
        server removes when it stops.
    """

    def __init__(
        self,
        paths: list[str],
        recursive: bool,
        cache_root: Path,
        index_dir: Path,
        cache_limits: Callable[[], CacheSettings],
        broker: TaskBroker,
        types_dir: Path,
    ) -> None:
        self.paths = [str(p) for p in unique([Path(p) for p in paths])]
        self.recursive = recursive
        self._cache_root = cache_root
        self._index_dir = index_dir
        self._types_dir = types_dir
        self._cache_limits = cache_limits
        self._broker = broker
        self._schema: list[dict] | None = None
        # The reads of a table to join started (`load_join_source`): only
        # the latest keeps its table.
        self._join_reads = 0
        self.files: list[Path] = []
        # Rows of each source file.
        self.rows: list[int] = []
        # Columns whose type differs between the files, with the common type
        # they are read as (`ddviz.compute.tasks.columns.run_schema`).
        self.casts: list[dict] = []
        self._dtypes: dict[str, str] = {}
        # The columns added to an input of several files, with their kinds
        # (`ddviz.shared.generated`).
        self._generated: dict[str, str] = {}
        self.cache: ColumnCache | None = None
        # Non-null values per column and the rows, ``{"counts", "rows"}``
        # (`ddviz.compute.nonnull`), measured after Load; "pending" until
        # then, "failed" when the task failed.
        self.nonnull: dict | None = None
        self.shares_state = "pending"
        # The tasks run in the background (the non-null counts and the
        # touches of the columns used, `touch_later`), shared with
        # every table to join read, so that `close` stops them all.
        self._background: set[asyncio.Task] = set()
        # When the last touch of each column began (`touch_later`), by
        # `time.monotonic`; emptied when the input is read again, whose
        # parts are elsewhere.
        self._touched: dict[str, float] = {}
        # True while the plot pool converts missing parts; plots are refused meanwhile.
        self.converting = False
        # One conversion at a time: the filter pane's and a plot's could
        # write the same parts.
        self._convert_lock = asyncio.Lock()
        # The filter pane's summary of each column (`ddviz.compute.summary`).
        self._summaries: dict[str, dict] = {}
        # One summary pool task at a time: a new task kills the running one.
        self._summary_lock = asyncio.Lock()
        # The index of each column's levels a filter card searched: its path,
        # or None for a column with too many levels, with its levels
        # (`ddviz.compute.levelindex.build_index`).
        self._indexes: dict[str, dict] = {}
        # One levels pool task at a time, as for the summary pool.
        self._levels_lock = asyncio.Lock()
        # One reading of the columns at a time: the page asks for them with
        # several requests at once (the column list, the source, the table
        # of every row), and a second schema task in the plot pool would
        # kill the first, whose request then fails (Issue #571).
        self._schema_lock = asyncio.Lock()
        # The table to join, once read (`load_join_source`), and the join
        # once made (`join`).
        self.join_source: Source | None = None
        self.joined: Join | None = None
        # The last dry run of a join by keys that ended (`check_join`), whose
        # map a join by the same keys takes (`join`).
        self.join_check: JoinCheck | None = None
        # The dry run, the join or the flag of duplicates running, which the
        # page may cancel (`cancel_running`); the joined table's conversions
        # go through it too.
        self.cancelling = Cancelling()
        # The flag columns (`create_flag`) and the transformations of
        # columns (`transform`), in one list in the order made, and the
        # non-null values of their parts written (`FLAGS_NONNULL`).
        self.made: list[Made] = []
        self._flag_nonnull: dict[str, int] | None = None
        # The type of each transformation (`_typed`): the empty Parquet file
        # the check of its types wrote, by the key of its parts.
        self._types: dict[str, Path] = {}
        # How each column transformed was listed before its first
        # transformation (`_retype`).
        self._listed: dict[str, dict] = {}
        # Version of the definitions of the columns, raised whenever a flag
        # column or a join is added, removed or made again, and a column
        # transformed or restored: the selection table's caches of a column
        # made again under its name are not read
        # (`ddviz.compute.tableframe.cache_key`).
        self.columns_version = 0

    @property
    def _columns(self) -> list[dict]:
        """Return the columns `_read_columns` read (`schema`), for the code that runs after it."""
        assert self._schema is not None, "the columns are read first (schema)"
        return self._schema

    @property
    def flags(self) -> list[AnyFlag]:
        """Return the flag columns, in the order made."""
        return [f for f in self.made if not isinstance(f, Transform)]

    @property
    def transforms(self) -> list[Transform]:
        """Return the transformations of columns, in the order made."""
        return [t for t in self.made if isinstance(t, Transform)]

    def _last_transform(self, column: str) -> Transform | None:
        """Return the last transformation of `column`, or None for a column not transformed (a flag column included)."""
        return next((t for t in reversed(self.made) if isinstance(t, Transform) and t.column == column), None)

    def _before(self, transform: Transform) -> Transform | None:
        """Return the transformation of its column before `transform` (the last for one not made yet), or None for its first."""
        position = next((i for i, m in enumerate(self.made) if m is transform), len(self.made))
        earlier = self.made[:position]
        return next((t for t in reversed(earlier) if isinstance(t, Transform) and t.column == transform.column), None)

    async def schema(self) -> list[dict]:
        """Return the columns of the input, reading them on the first call; a call while they are read waits for that read.

        Returns
        -------
        list of dict
            ``{"name", "dtype", "numeric", "temporal", "joined", "flag"}``
            of each column, in the order the columns first appear in the
            files (`ddviz.compute.tasks.columns.run_schema`), then the
            columns a join added (``"joined"`` true), then the flag columns
            in the order made (``"flag"`` true, String). A column transformed
            keeps its place, with the type of its last transformation's
            values.
        """
        if self._schema is None:
            async with self._schema_lock:
                if self._schema is None:
                    await self._read_columns()
        return self._columns

    async def _read_columns(self) -> None:
        """Find the input's files and read their columns into `_schema`, from the column cache when it holds them."""
        paths = [Path(p) for p in self.paths]
        try:
            files = await asyncio.to_thread(parquet_files, paths, self.recursive)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        if not files:
            raise HTTPException(
                400, f"No Parquet files: {self.paths[0]}"
            )
        self.cache = await asyncio.to_thread(
            ColumnCache, self._cache_root, paths, files
        )
        self._touched.clear()
        self.files = files
        stored = self.cache.dir / SCHEMA_JSON
        found = None
        if stored.exists():
            found = json.loads(stored.read_text(encoding="utf-8"))
        # A schema stored before columns had their temporal kind, or
        # before several files had added columns, is read again, and the
        # non-null counts made with it are measured again.
        if (
            found is None
            or "generated" not in found
            or any("temporal" not in c for c in found["columns"])
        ):
            (self.cache.dir / NONNULL).unlink(missing_ok=True)
            found = await self._read_schema()
        self.rows = found["rows"]
        self.casts = found["casts"]
        self._generated = found["generated"]
        self._dtypes = {c["name"]: c["dtype"] for c in found["columns"]}
        await asyncio.to_thread(self.evict, [])
        await self.clear_table_caches()
        self._schema = [{**c, "joined": False, "flag": False} for c in found["columns"]]
        stored = self.cache.dir / NONNULL
        if stored.exists():
            self.nonnull = json.loads(stored.read_text(encoding="utf-8"))
            self.shares_state = "done"
        else:
            task = asyncio.create_task(self._measure_shares())
            self._background.add(task)
            task.add_done_callback(self._background.discard)

    async def close(self) -> None:
        """Cancel the tasks run in the background, of the input and of every table to join read, and wait for their ends; call before the pools close."""
        tasks = list(self._background)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _read_schema(self) -> dict:
        """Run the schema task and keep its result in the column cache."""
        end = await self._broker.run(SchemaTask([str(f) for f in self.files]))
        if end.type != "done":
            end.discard()
            raise HTTPException(500, end.error)
        await asyncio.to_thread(shutil.move, end.out / SCHEMA, self.cache.dir / SCHEMA)
        manifest = end.take()
        found = {k: manifest[k] for k in ("columns", "rows", "casts", "generated")}
        _write_json(self.cache.dir / SCHEMA_JSON, found)
        return found

    def table_cache_dir(self, name: str) -> Path:
        """Return the folder of the caches of the table `name` of the input (`ddviz.server.tablecache`), made if missing; call after Load."""
        directory = table_dir(self.cache.dir) / name
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    async def clear_table_caches(self, shown: Callable[[], Collection[str]] = tuple) -> None:
        """Remove the tables' caches of the input but the folders of the tables `shown` returns, every one by default (`ddviz.server.tablecache`); nothing before Load.

        The folders are listed before `shown` is called: a table no graph
        tab shows then is never shown again, and the folder of a table
        shown later is made after the listing, so it stays.
        """
        if self.cache is None:
            return
        entries = await asyncio.to_thread(table_entries, table_dir(self.cache.dir))
        await asyncio.to_thread(clear_table_entries, entries, shown())

    async def numeric(self) -> dict[str, bool]:
        """Return whether each column is numeric."""
        return {c["name"]: c["numeric"] for c in await self.schema()}

    async def temporal(self) -> dict[str, str]:
        """Return the kind of each temporal column (`ddviz.shared.temporal.KINDS`)."""
        return {c["name"]: c["temporal"] for c in await self.schema() if c["temporal"]}

    def _key(self, column: str) -> str:
        """Return what names the column's parts besides its name (`ddviz.shared.generated.part_key`, `ddviz.shared.joined.joined_part_key`, `ddviz.shared.flags.flag_part_key`, `ddviz.shared.flags.transform_part_key`)."""
        flag = self._flag(column)
        if flag is not None:
            return self._flag_key(flag)
        last = self._last_transform(column)
        if last is not None:
            return self._transform_key(last)
        return self._base_key(column)

    def _transform_key(self, transform: Transform) -> str:
        """Return what names the parts of a transformation besides its column's name, from the keys of the columns it reads: its column as the transformations before left it."""
        return transform_part_key(transform.expr, transform.dtype, [self._read_key(transform, c) for c in transform.columns])

    def _read_key(self, transform: Transform, column: str) -> str:
        """Return the key of the parts of `column` that `transform` reads: its own column's as the transformation before left it, another's as it is now, which no later transformation changes (`ddviz.server.transforms.readers_refusal`)."""
        if column != transform.column:
            return self._key(column)
        before = self._before(transform)
        return self._transform_key(before) if before is not None else self._base_key(column)

    def _base_key(self, column: str) -> str:
        """Return what names the parts of a column of the input or of a join besides its name, before any transformation."""
        if self.joined is not None and column in self.joined.names:
            held = self.joined.names[column]
            return joined_part_key(self._dtypes[column], self.joined.id, held)
        return part_key(self._dtypes[column], self._generated.get(column), self.paths)

    def _flag_key(self, flag: AnyFlag) -> str:
        """Return what names a flag's parts besides its name, from the keys of the columns it reads."""
        if isinstance(flag, ExpressionFlag):
            return expression_part_key(flag.expr, flag.dtype, [self._key(c) for c in flag.columns])
        if isinstance(flag, SelectionFlag):
            return selection_part_key(flag.base, [(s.label, s.spec, s.keys) for s in flag.steps])
        if isinstance(flag, DuplicateFlag):
            return duplicate_part_key(flag.labels, [(c, self._key(c)) for c in flag.columns])
        if isinstance(flag, FilterFlag):
            return filter_part_key(flag.body(), flag.labels, [self._key(c) for c in flag.columns])
        if isinstance(flag, Flag):
            return flag_part_key(flag.column, self._key(flag.column), flag.op, flag.value, flag.labels)
        assert_never(flag)

    def _flag_parts(self, flag: AnyFlag) -> list[str]:
        """Return a flag's parts in the cache, one per source file, whether it is made yet or not."""
        return [str(p) for p in self.cache.parts(flag.name, self._flag_key(flag))]

    def _flag(self, column: str) -> AnyFlag | None:
        """Return the flag named `column`, or None for another column."""
        return next((f for f in self.flags if f.name == column), None)

    def range_excluded(self) -> str | None:
        """Return the flag of the selected rows that leaves rows out of the automatic ranges (`ddviz.shared.scatter.RANGE_EXCLUDED`), None while there is none (`ddviz.shared.scatter.ScatterSpec.range_exclude`).

        Another column of that name, a flag of another kind included,
        leaves no row out.
        """
        flag = self._flag(RANGE_EXCLUDED)
        return RANGE_EXCLUDED if isinstance(flag, SelectionFlag) else None

    def flag_columns(self, columns: list[str]) -> list[str]:
        """Return those of `columns` that are flag columns, in order."""
        names = {f.name for f in self.flags}
        return [c for c in columns if c in names]

    async def convert_flags(self, columns: list[str], pool: Pool) -> None:
        """Convert the flag columns among `columns` (`convert`), which are not read from the source files (`source_files`); nothing without one."""
        flags = self.flag_columns(columns)
        if flags:
            await self.convert(flags, pool)

    def parts(self, column: str) -> list[str]:
        """Return the column's parts in the cache, one per source file: those of its last transformation for a column transformed."""
        return [str(p) for p in self.cache.parts(column, self._key(column))]

    def reads_same(self, files: dict[str, list[str]]) -> bool:
        """Return whether the columns of a spec's `files` (`ScatterSpec.files`) have those parts still.

        A column transformed, restored or deleted since, or a flag painted
        or made again, has other parts, or none: the spec's result is of
        data that changed (docs/spec/ui-state.md, "グラフのタブ").
        """
        try:
            return all(self.parts(c) == parts for c, parts in files.items() if c not in PSEUDO_COLUMNS)
        except KeyError:
            return False

    def _base_parts(self, column: str) -> list[str]:
        """Return the parts of a column of the input or of a join before any transformation, one per source file."""
        return [str(p) for p in self.cache.parts(column, self._base_key(column))]

    def _transform_parts(self, transform: Transform) -> list[str]:
        """Return the parts of a transformation, one per source file, whether written yet or not."""
        return [str(p) for p in self.cache.parts(transform.column, self._transform_key(transform))]

    def _read_parts(self, transform: Transform, column: str) -> list[str]:
        """Return the parts of `column` that `transform` reads (`_read_key`)."""
        return [str(p) for p in self.cache.parts(column, self._read_key(transform, column))]

    def derived_columns(self, columns: list[str]) -> list[str]:
        """Return those of `columns` not read from the source files (`source_files`) but from their parts: the flag columns and the columns transformed, in order."""
        return [c for c in columns if self._flag(c) is not None or self._last_transform(c) is not None]

    def source_files(self, columns: list[str]) -> SourceFiles:
        """Return the source files, for reading columns not in the cache.

        Parameters
        ----------
        columns : list of str
            The columns to read.

        Returns
        -------
        SourceFiles
            The files, their rows and the types of the columns; for columns
            a join added, where the joined table's values are.
        """
        added = self.joined.names if self.joined is not None else {}
        plain = [c for c in columns if c not in added]
        joined = None
        held = {c: added[c] for c in columns if c in added}
        if held:
            right = self.joined.right
            read = [h for h in held.values() if h is not None]
            missing = right.missing(read)
            joined = JoinedFiles(
                held,
                self.joined.maps,
                {h: right.parts(h) for h in read if h not in missing},
                right.source_files([h for h in read if h in missing]),
            )
        return SourceFiles(
            [str(f) for f in self.files],
            self.rows,
            str(self.cache.dir / SCHEMA),
            {c: self._dtypes[c] for c in plain},
            {c: self._generated[c] for c in plain if c in self._generated},
            joined,
        )

    def missing(self, columns: list[str]) -> dict[str, list[int]]:
        """Return the columns with parts not converted yet (`ColumnCache.missing`)."""
        return self.cache.missing({c: self._key(c) for c in dict.fromkeys(columns)})

    def _base_missing(self, columns: list[str]) -> dict[str, list[int]]:
        """Return the columns of the input with parts not converted yet before any transformation (`_base_parts`)."""
        return self.cache.missing({c: self._base_key(c) for c in dict.fromkeys(columns)})

    def touch(self, columns: list[str]) -> None:
        """Mark columns whose parts exist as used now."""
        self.cache.touch({c: self._key(c) for c in dict.fromkeys(columns)})

    def touch_later(self, columns: list[str]) -> None:
        """Mark columns as used now in the background (`touch`), each at most once in `TOUCH_INTERVAL_SECONDS`.

        A column's time is kept when its touch begins, so that the requests
        that follow do not touch it again while it runs. `close` cancels
        the touch; an `OSError` in it is logged and dropped.
        """
        now = monotonic()
        due = [
            c
            for c in dict.fromkeys(columns)
            if c not in self._touched or now - self._touched[c] >= TOUCH_INTERVAL_SECONDS
        ]
        if not due:
            return
        for column in due:
            self._touched[column] = now
        task = asyncio.create_task(self._touch(due))
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _touch(self, columns: list[str]) -> None:
        """Run `touch` in a thread, logging an `OSError` instead of raising it."""
        try:
            await asyncio.to_thread(self.touch, columns)
        except OSError as error:
            _log.warning("Could not mark the cached columns as used: %s", error)

    def evict(self, keep: list[Path]) -> None:
        """Remove old column parts, keeping the given ones and the map and ``_joined`` of the join and of the last dry run."""
        if self.joined is not None:
            keep = [*keep, *self._join_parts()]
        if self.join_check is not None:
            keep = [*keep, *self.join_check.parts]
        limits = self._cache_limits()
        evict(self._cache_root, limits.max_bytes, limits.max_unused_days, keep)

    def _join_parts(self) -> list[Path]:
        """Return the parts the join task writes: the map and ``_joined``."""
        found = [Path(p) for p in self.joined.maps]
        for column, held in self.joined.names.items():
            if held is None:
                found += [Path(p) for p in self._base_parts(column)]
        return found

    async def _measure_shares(self) -> None:
        """Count the non-null values of each column after Load and keep them in the cache.

        The task runs in the summary pool, under its lock, since a new task
        in a pool kills the running one.
        """
        names = [c["name"] for c in self._columns if not c["joined"] and not c["flag"]]
        paths = [str(f) for f in self.files]
        async with self._summary_lock:
            task = NonnullTask(paths, names, list(self._generated))
            end = await self._broker.run(task, "summary")
        if end.type != "done":
            self.shares_state = "failed"
            end.discard()
            return
        manifest = end.take()
        nonnull = {k: manifest[k] for k in ("counts", "rows")}
        _write_json(self.cache.dir / NONNULL, nonnull)
        self.nonnull = nonnull
        self.shares_state = "done"

    async def convert(self, columns: list[str], pool: Pool = "plot") -> None:
        """Convert the parts of columns not in the cache yet.

        Parameters
        ----------
        columns : list of str
            Columns a task is about to read; they stay in the cache. The
            cache is cleaned only after parts were converted: a call that
            converts nothing adds no parts, so it leaves the cache as is.
        pool : str
            Pool to run the conversion in. While the plot pool converts
            parts that were missing, plots are refused, since the page shows
            its progress and takes no edits meanwhile. Checking for missing
            parts refuses nothing: a request let through meanwhile waits for
            the same lock before it sends a task to the plot pool, so it
            kills no conversion.
        """
        async with self._convert_lock:
            missing = await asyncio.to_thread(self.missing, columns)
            if missing:
                plot = pool == "plot"
                if plot:
                    self.converting = True
                try:
                    await self._convert(missing, pool)
                finally:
                    if plot:
                        self.converting = False
        if not missing:
            return
        keep = [Path(p) for c in dict.fromkeys(columns) for p in self.parts(c)]
        await asyncio.to_thread(self.evict, keep)

    async def _convert(self, missing: dict[str, list[int]], pool: Pool) -> None:
        """Run the conversion of the missing parts, one source file after another.

        Columns a join added are converted apart (`_convert_joined`), and
        so are columns transformed (`_write_transform`) and flag columns,
        after the columns they read (`_convert_flags`).
        """
        flags = {c: missing[c] for c in self.flag_columns(list(missing))}
        changed = {c: p for c, p in missing.items() if c not in flags and self._last_transform(c) is not None}
        base = {c: p for c, p in missing.items() if c not in flags and c not in changed}
        if base:
            await self._convert_base(base, pool)
        for column, positions in changed.items():
            await self._write_transform(self._last_transform(column), positions, pool)
        if flags:
            await self._convert_flags(flags, pool)

    async def _convert_base(self, missing: dict[str, list[int]], pool: Pool) -> None:
        """Convert the missing parts of columns of the input and of a join before any transformation (`_base_parts`)."""
        added = self.joined.names if self.joined is not None else {}
        joined = {c: p for c, p in missing.items() if c in added}
        missing = {c: p for c, p in missing.items() if c not in added}
        if missing:
            await self._convert_files(missing, pool)
        if joined:
            await self._convert_joined(joined, pool)

    async def _write_transform(self, transform: Transform, positions: list[int], pool: Pool) -> None:
        """Write the parts of the files `positions` of a transformation from the parts of the columns it reads, written first: its column's as the transformation before left it (`_read_parts`); keep their non-null values.

        Raises
        ------
        fastapi.HTTPException
            400 with polars' message when the expression fails on a value;
            409 when a newer task killed it.
        """
        for column in transform.columns:
            gaps = [i for i in positions if not Path(self._read_parts(transform, column)[i]).exists()]
            if not gaps:
                continue
            before = self._before(transform) if column == transform.column else None
            if before is not None:
                await self._write_transform(before, gaps, pool)
            elif column == transform.column:
                await self._convert_base({column: gaps}, pool)
            else:
                await self._convert({column: gaps}, pool)
        parts = self._transform_parts(transform)
        task = FlagExpressionTask(
            transform.expr,
            transform.column,
            {c: [self._read_parts(transform, c)[i] for i in positions] for c in transform.columns},
            [parts[i] for i in positions],
            replace=True,
        )
        end = await self._broker.run(task, pool)
        if end.type == "error":
            end.discard()
            raise HTTPException(400, end.error.split("\n\n")[0].strip())
        ensure_done(end)
        found = end.take()["nonnull"]
        await asyncio.to_thread(self._keep_flag_nonnull, found)

    async def _convert_flags(self, missing: dict[str, list[int]], pool: Pool) -> None:
        """Convert the missing parts of flag columns, one task per column (per step of a flag of the selected rows), from the parts of the columns they read, converted first; their non-null values are kept (`FLAGS_NONNULL`)."""
        named = {f.name: f for f in self.flags}
        flags = [named[c] for c in missing]
        held: list[str] = []
        for flag in flags:
            if isinstance(flag, SelectionFlag):
                # Its steps convert the columns they read as they are painted.
                continue
            if isinstance(flag, DuplicateFlag):
                self._check_held(flag)
                held.extend(flag.columns)
            elif isinstance(flag, Flag | ExpressionFlag | FilterFlag):
                held.extend(flag.columns)
            else:
                assert_never(flag)
        gaps = await asyncio.to_thread(self.missing, list(dict.fromkeys(held)))
        if gaps:
            await self._convert(gaps, pool)
        for flag in flags:
            if isinstance(flag, SelectionFlag):
                await self._write_selection(flag, flag.name, pool)
            elif isinstance(flag, Flag | ExpressionFlag | DuplicateFlag | FilterFlag):
                await self._write_cut(flag, missing[flag.name], pool)
            else:
                assert_never(flag)

    async def _write_cut(
        self, flag: Flag | ExpressionFlag | DuplicateFlag | FilterFlag, positions: list[int], pool: Pool
    ) -> None:
        """Write the parts of the files `positions` of a flag by condition, by expression, of duplicates (every part of it) or of a card of the local filter from the parts of the columns it reads, converted; keep their non-null values."""
        if isinstance(flag, ExpressionFlag):
            await self._write_expression(flag, positions, pool)
        elif isinstance(flag, DuplicateFlag):
            await self._write_duplicate(flag, pool)
        elif isinstance(flag, FilterFlag):
            await self._write_filter(flag, positions, pool)
        elif isinstance(flag, Flag):
            await self._write_condition(flag, positions, pool)
        else:
            assert_never(flag)

    async def _write_condition(self, flag: Flag, positions: list[int], pool: Pool) -> None:
        """Write the parts of the files `positions` of a flag by condition from the parts of its column, converted; keep their non-null values."""
        sources, parts = self.parts(flag.column), self._flag_parts(flag)
        task = FlagTask(
            flag.column,
            flag.name,
            flag.op,
            list(flag.value) if isinstance(flag.value, tuple) else flag.value,
            list(flag.labels),
            [sources[i] for i in positions],
            [parts[i] for i in positions],
        )
        end = await self._broker.run(task, pool)
        ensure_done(end)
        found = end.take()["nonnull"]
        await asyncio.to_thread(self._keep_flag_nonnull, found)

    async def _write_expression(self, flag: ExpressionFlag, positions: list[int], pool: Pool) -> None:
        """Write the parts of the files `positions` of a flag by expression from the parts of the columns it reads, converted; keep their non-null values.

        Raises
        ------
        fastapi.HTTPException
            400 with polars' message when the expression fails on a value
            (a cast of a text that is no number); 409 when a newer task
            killed it.
        """
        parts = self._flag_parts(flag)
        task = FlagExpressionTask(
            flag.expr,
            flag.name,
            {c: [self.parts(c)[i] for i in positions] for c in flag.columns},
            [parts[i] for i in positions],
        )
        end = await self._broker.run(task, pool)
        if end.type == "error":
            end.discard()
            raise HTTPException(400, end.error.split("\n\n")[0].strip())
        ensure_done(end)
        found = end.take()["nonnull"]
        await asyncio.to_thread(self._keep_flag_nonnull, found)

    async def _write_filter(self, flag: FilterFlag, positions: list[int], pool: Pool) -> None:
        """Write the parts of the files `positions` of a flag of a card of the local filter from the parts of the columns its condition reads, converted; keep their non-null values (Issue #680).

        Raises
        ------
        fastapi.HTTPException
            400 with polars' message when the condition fails on a value
            (an expression whose result is not Boolean); 409 when a newer
            task killed it.
        """
        parts = self._flag_parts(flag)
        sources = {c: self.parts(read_column(c)) for c in filter_reads([flag.condition])}
        task = FilterFlagTask(
            flag.condition,
            {c: [held[i] for i in positions] for c, held in sources.items()},
            flag.name,
            list(flag.labels),
            [parts[i] for i in positions],
        )
        end = await self._broker.run(task, pool)
        if end.type == "error":
            end.discard()
            raise HTTPException(400, end.error.split("\n\n")[0].strip())
        ensure_done(end)
        found = end.take()["nonnull"]
        await asyncio.to_thread(self._keep_flag_nonnull, found)

    def _check_held(self, flag: DuplicateFlag) -> None:
        """Refuse a flag of duplicates whose columns are no longer columns of the input.

        Raises
        ------
        fastapi.HTTPException
            400 ``Duplicate flag <name> lacks its source column: <column>``.
        """
        for column in flag.columns:
            if column not in self._dtypes or self._flag(column) is not None:
                raise HTTPException(400, f"Duplicate flag {flag.name} lacks its source column: {column}")

    async def _write_duplicate(self, flag: DuplicateFlag, pool: Pool) -> None:
        """Write every part of a flag of duplicates from the parts of the columns it reads, converted, since it compares rows across the source files; keep their non-null values (Issue #538).

        The task goes through `cancelling`, so that the making of the flag
        can be cancelled; a task that does not end done leaves no output.

        Raises
        ------
        fastapi.HTTPException
            400 ``Could not make the duplicate flag: <reason>`` when the task fails
            (a type that cannot be hashed, a disk that is full), the first
            paragraph of its error; 409 ``cancelled`` when it was cancelled
            or a newer task killed it.
        """
        parts = self._flag_parts(flag)
        task = DuplicateFlagTask(
            {c: self.parts(c) for c in flag.columns}, flag.name, list(flag.labels), parts, self.rows
        )
        end = await self.cancelling.run(self._broker, task, pool)
        if end.type != "done":
            end.discard()
        if end.type == "error":
            reason = end.error.split("\n\n")[0].strip()
            raise HTTPException(400, f"Could not make the duplicate flag: {reason}")
        ensure_done(end)
        found = end.take()["nonnull"]
        await asyncio.to_thread(self._keep_flag_nonnull, found)

    def _flag_missing(self, flag: AnyFlag) -> list[int]:
        """Return the source files whose part of `flag` is not written."""
        return [i for i, p in enumerate(self._flag_parts(flag)) if not Path(p).exists()]

    async def _convert_read(self, columns: list[str], painted: str, pool: Pool) -> None:
        """Convert the columns of the input a step of the flag of the selected rows `painted` reads.

        Raises
        ------
        fastapi.HTTPException
            400 ``Selection flag <name> lacks its source column: <column>``
            for a column the input lacks.
        """
        for column in columns:
            if column not in self._dtypes:
                raise HTTPException(400, f"Selection flag {painted} lacks its source column: {column}")
        gaps = await asyncio.to_thread(self.missing, columns)
        if gaps:
            await self._convert(gaps, pool)

    async def _write_read(self, flag: AnyFlag, painted: str, pool: Pool) -> None:
        """Write the missing parts of a flag a step of the flag of the selected rows `painted` read, as it was then (`SelectionStep.refs`), from the columns it reads."""
        if isinstance(flag, SelectionFlag):
            await self._write_selection(flag, painted, pool)
        elif isinstance(flag, Flag | ExpressionFlag | DuplicateFlag | FilterFlag):
            positions = await asyncio.to_thread(self._flag_missing, flag)
            if positions:
                await self._convert_read(list(flag.columns), painted, pool)
                await self._write_cut(flag, positions, pool)
        else:
            assert_never(flag)

    async def _write_selection(self, flag: SelectionFlag, painted: str, pool: Pool) -> None:
        """Write the parts of a flag of the selected rows that are missing: its steps painted one at a time over the parts of the steps before, from the last steps whose parts are all there; keep their non-null values.

        A step reads the flags it read when painted (`SelectionStep.refs`),
        their parts written first when missing, and the flag itself as the
        steps before left it. Every part of a step is written, since a step
        picks rows across the source files.

        Parameters
        ----------
        flag : SelectionFlag
            The flag, made or one a step read.
        painted : str
            The flag of the selected rows being written, for the refusal.
        pool : str
            The pool to write in.

        Raises
        ------
        fastapi.HTTPException
            400 ``Selection flag <name> lacks its source column: <column>``
            for a column of the input a step to write reads that the input
            lacks; 409 when a newer task killed it.
        """
        done = len(flag.steps)
        while done > 0 and await asyncio.to_thread(self._flag_missing, flag.before(done)):
            done -= 1
        previous = self._flag_parts(flag.before(done)) if done else None
        for count, step in enumerate(flag.steps[done:], start=done + 1):
            for read in step.refs.values():
                await self._write_read(read, painted, pool)
            own = [c for c in step.columns if c not in step.refs and c != flag.name]
            await self._convert_read(own, painted, pool)
            files = {
                c: previous
                if c == flag.name
                else self._flag_parts(step.refs[c])
                if c in step.refs
                else self.parts(c)
                for c in step.columns
            }
            parts = self._flag_parts(flag.before(count))
            spec = ScatterSpec.from_dict({**step.spec, "files": {c: files.get(c, []) for c in step.spec["files"]}})
            task = SelectionFlagTask(flag.name, flag.base, step.label, spec, previous, parts, self.rows)
            end = await self._broker.run(task, pool)
            ensure_done(end)
            found = end.take()["nonnull"]
            await asyncio.to_thread(self._keep_flag_nonnull, found)
            previous = parts

    def _keep_flag_nonnull(self, found: dict[str, int]) -> None:
        """Keep the non-null values of parts of flag columns written."""
        counts = self._read_flag_nonnull()
        counts.update(found)
        _write_json(self.cache.dir / FLAGS_NONNULL, counts)

    def _read_flag_nonnull(self) -> dict[str, int]:
        """Return the non-null values of the parts of flag columns written, read once from the cache."""
        if self._flag_nonnull is None:
            path = self.cache.dir / FLAGS_NONNULL
            found = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            self._flag_nonnull = found
        return self._flag_nonnull

    async def _convert_files(self, missing: dict[str, list[int]], pool: Pool) -> None:
        """Convert the missing parts of columns of the source files."""
        by_file: dict[int, dict[str, str]] = {}
        for column, positions in missing.items():
            parts = self._base_parts(column)
            for i in positions:
                by_file.setdefault(i, {})[column] = parts[i]
        order = sorted(by_file)
        task = ConvertTask(
            str(self.cache.dir / SCHEMA),
            {c: self._dtypes[c] for c in missing},
            [str(self.files[i]) for i in order],
            [by_file[i] for i in order],
            {c: self._generated[c] for c in missing if c in self._generated},
        )
        end = await self.cancelling.run(self._broker, task, pool)
        end.discard()
        if end.type != "done":
            raise HTTPException(500, end.error)

    async def _convert_joined(self, missing: dict[str, list[int]], pool: Pool) -> None:
        """Convert the missing parts of columns a join added.

        ``_joined`` and the map are written by the join task, run again
        when a part of them is gone. The joined table's columns are
        converted into its column cache first; the parts are made from
        them, and their non-null values are kept (`_keep_nonnull`). The
        tasks go through `cancelling`, so that a flag of duplicates of an
        added column can be cancelled while they run (Issue #538).
        """
        join = self.joined
        if join.task is not None and (
            any(join.names[c] is None for c in missing)
            or not all(Path(p).exists() for p in join.maps)
        ):
            end = await self.cancelling.run(self._broker, join.task, pool)
            ensure_done(end)
            end.discard()
        columns = {c: h for c in missing if (h := join.names[c]) is not None}
        if not columns:
            return
        right = join.right
        held = list(dict.fromkeys(columns.values()))
        gaps = await asyncio.to_thread(right.missing, held)
        if gaps:
            await right._convert(gaps, pool)
        by_file: dict[int, dict[str, str]] = {}
        for column in columns:
            parts = self._base_parts(column)
            for i in missing[column]:
                by_file.setdefault(i, {})[column] = parts[i]
        order = sorted(by_file)
        task = JoinConvertTask(
            columns,
            {h: right.parts(h) for h in held},
            self.rows,
            order,
            [join.maps[i] for i in order] if join.maps else [],
            [by_file[i] for i in order],
        )
        end = await self.cancelling.run(self._broker, task, pool)
        ensure_done(end)
        found = end.take()["nonnull"]
        await asyncio.to_thread(self._keep_nonnull, found)

    def _keep_nonnull(self, found: dict[str, int]) -> None:
        """Keep the non-null values of parts a join wrote, and those of the columns all of whose parts are counted."""
        path = self.cache.dir / JOINED_NONNULL.format(self.joined.id)
        counts = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        counts.update(found)
        _write_json(path, counts)
        self._count_joined(counts)

    def _count_joined(self, counts: dict[str, int]) -> None:
        """Set the exact non-null values of the added columns whose parts all exist and are counted."""
        for column, held in self.joined.names.items():
            if held is None or column in self.joined.exact:
                continue
            parts = self._base_parts(column)
            if all(p in counts and Path(p).exists() for p in parts):
                self.joined.exact[column] = sum(counts[p] for p in parts)

    def nonnull_counts(self) -> dict | None:
        """Return the non-null values per column and the rows (`ddviz.server.columns.search_columns`).

        Those of the input and of a join (`_plain_counts`), a column
        transformed's those of its last transformation once all its parts
        are written and counted (before, those of the column as it was
        read), then those of the flag columns: once all its parts are
        written and counted, the exact count of a flag; before, that of the
        column it cuts.
        """
        found = self._plain_counts()
        if not self.made or found is None:
            return found
        counts = list(found["counts"])
        position = {c["name"]: i for i, c in enumerate(self._columns)}
        written = self._read_flag_nonnull()

        def exact(parts: list[str]) -> int | None:
            if all(p in written and Path(p).exists() for p in parts):
                return sum(written[p] for p in parts)
            return None

        for column in dict.fromkeys(t.column for t in self.transforms):
            count = exact(self.parts(column))
            if count is not None:
                counts[position[column]] = count
        for flag in self.flags:
            count = exact(self.parts(flag.name))
            if flag.every_row:
                counts.append(found["rows"])
            elif count is not None:
                counts.append(count)
            else:
                counts.append(counts[position[flag.columns[0]]])
        return {"counts": counts, "rows": found["rows"]}

    def _plain_counts(self) -> dict | None:
        """Return the non-null values of the columns of the input and of a join, and the rows.

        Without a join, those counted after Load (`nonnull`). A column a
        join added has its exact count once converted; before, ``_joined``
        has a value in every row, a column joined by rows the count of the
        joined table, and a column joined by keys an estimate: the joined
        table's share times the rows matched. A count not known yet is None.
        """
        join = self.joined
        if join is None:
            return self.nonnull
        rows = sum(self.rows)
        left = len(self._columns) - len(join.names) - len(self.flags)
        counts = list(self.nonnull["counts"]) if self.nonnull else [None] * left
        right = join.right.nonnull
        position = {c["name"]: i for i, c in enumerate(join.right._columns)}
        for column, held in join.names.items():
            if column in join.exact:
                count = join.exact[column]
            elif held is None:
                count = rows
            elif right is None or right["counts"][position[held]] is None:
                count = None
            elif join.kind == "rows":
                count = right["counts"][position[held]]
            elif right["rows"] == 0:
                count = 0
            else:
                count = round(right["counts"][position[held]] / right["rows"] * join.matched)
            counts.append(count)
        return {"counts": counts, "rows": rows}

    async def load_join_source(self, paths: list[str], recursive: bool) -> dict:
        """Read the table to join, in place of one read before.

        Its columns are read as the input's are (`schema`), into the
        column cache of its own input, and their non-null values counted.

        Parameters
        ----------
        paths : list of str
            The table to join: a Parquet file, a folder or several files.
        recursive : bool
            For a folder, also read the files in its subfolders.

        Returns
        -------
        dict
            ``{"paths", "files", "rows", "columns", "casts"}``: its input,
            its files, its rows, the number of its columns and the columns
            cast to a common type.

        Raises
        ------
        fastapi.HTTPException
            409 ``already joined`` after a join, ``superseded`` when another
            read started meanwhile; 400 as Load refuses an input.
        """
        await self.schema()
        if self.joined is not None:
            raise HTTPException(409, "already joined")
        self._join_reads += 1
        read = self._join_reads
        right = Source(
            paths,
            recursive,
            self._cache_root,
            self._index_dir,
            self._cache_limits,
            self._broker,
            self._types_dir,
        )
        # Its non-null count runs in the summary pool, where a new task
        # kills the running one.
        right._summary_lock = self._summary_lock
        right._background = self._background
        right.cancelling = self.cancelling
        columns = await right.schema()
        if self.joined is not None:
            raise HTTPException(409, "already joined")
        # A read started later (the page read other paths meanwhile) wins,
        # whichever ends first.
        if read != self._join_reads:
            raise HTTPException(409, "superseded")
        self.join_source = right
        self.join_check = None
        return {
            "paths": right.paths,
            "files": len(right.files),
            "rows": sum(right.rows),
            "columns": len(columns),
            "casts": right.casts,
        }

    async def join(
        self,
        kind: str,
        keys: list[dict[str, str]],
        columns: list[str] | None = None,
        same_names: str | None = None,
    ) -> dict:
        """Join the table read (`load_join_source`) to the input, once.

        A join by keys runs the join task in the plot pool (plots are
        refused meanwhile, as while converting), after converting the keys
        of both tables. On ``"skip_equal"``, the columns selected by
        `ddviz.server.join.choose_columns` are then compared (`_run_equal`),
        still with plots refused.
        Its columns then follow the input's
        (`ddviz.shared.names.joined_names`). A refused join adds nothing,
        and the table read stays for another try. A join by keys right after
        a dry run of the same keys (`check_join`) takes its map instead of
        running the join task again. A join cancelled (`cancel_running`)
        answers 409 ``cancelled`` and adds nothing; the dry run stays.

        Parameters
        ----------
        kind : str
            ``"key"`` or ``"rows"``.
        keys : list of dict of str to str
            The pairs of keys, ``{"left", "right"}``; empty for ``"rows"``.
        columns : list of str, optional
            The columns of the joined table to add, added in its order; None,
            by default, for all but its keys.
        same_names : str or None, optional
            For all the columns, what to do with one named like a column of
            the input: ``"skip_equal"``, for None by default, leaves it out
            when the rows joined hold the same values in both and adds it
            renamed otherwise, ``"skip"`` leaves it out
            (`ddviz.server.join.choose_columns`). None alone with columns
            chosen (`ddviz.server.join.check_columns`).

        Returns
        -------
        dict
            ``{"added", "rows", "matched", "skipped"}``: the columns added,
            the rows of the input, those a row of the joined table matched,
            and the columns of the joined table left out by name (on
            ``"skip_equal"``, those of the same values).

        Raises
        ------
        fastapi.HTTPException
            409 ``no join source`` before a table is read, ``already joined``
            after a join; 400 for keys given wrong, tables of different rows,
            columns to add given wrong or none left, keys of no common type or duplicated in the joined table; 500
            when the task fails.
        """
        await self.schema()
        async with self._convert_lock:
            right = self._join_source()
            # A flag column is neither a key nor compared: a column of the
            # joined table of its name is added renamed.
            dtypes = self._unflagged_dtypes()
            check_keys(kind, keys, dtypes, right._dtypes)
            self._refuse_transformed(keys)
            if kind == "rows":
                check_rows(sum(self.rows), sum(right.rows))
            same_names = check_columns(columns, same_names, right._dtypes, keys)
            plain, generated, skipped, pairs = choose_columns(
                dtypes, right._dtypes, right._generated, keys, columns, same_names
            )
            id_ = self._join_id(kind, keys, right)
            maps, task, matched, equal = await self._run_tasks(kind, keys, right, id_, pairs)
            if pairs:
                skipped = [c for c in pairs if c in equal]
                plain = [c for c in plain if c not in equal]
            names = joined_names(self._dtypes, plain, generated, kind == "key")
            check_added(kind, names)
            join = Join(right, kind, keys, columns, same_names, names, id_, matched, maps, task)
            self._add_join(join)
            # Nothing takes the dry run's map any more.
            self.join_check = None
        return {"added": list(names), "rows": sum(self.rows), "matched": matched, "skipped": skipped}

    def _refuse_transformed(self, keys: list[dict[str, str]]) -> None:
        """Refuse a join by a key of the input that is transformed (Issue #632).

        A join reads the input's columns as they were before any
        transformation; the file of the drawing settings joins again before
        it transforms.

        Raises
        ------
        fastapi.HTTPException
            400 ``A transformed column cannot be a join key: <column> (restore it with Restore column, then join)``.
        """
        for key in keys:
            if self._last_transform(key["left"]) is not None:
                raise HTTPException(400, f"A transformed column cannot be a join key: {key['left']} (restore it with Restore column, then join)")

    def _unflagged_dtypes(self) -> dict[str, str]:
        """Return the types of the columns but the flag columns, in order."""
        names = {f.name for f in self.flags}
        return {c: t for c, t in self._dtypes.items() if c not in names}

    def _join_source(self) -> Source:
        """Return the table read to join, refusing a dry run or a join without one (409 ``no join source``) or after the join (409 ``already joined``)."""
        if self.joined is not None:
            raise HTTPException(409, "already joined")
        if self.join_source is None:
            raise HTTPException(409, "no join source")
        return self.join_source

    async def check_join(self, keys: list[dict[str, str]]) -> dict:
        """Try a join by `keys` of the table read without joining (a dry run): count the rows of both tables it matches and the sets of keys matching none.

        As a join by keys, it converts the keys of both tables and runs the
        join task in the plot pool, with plots refused meanwhile; then the
        summary (`ddviz.compute.joinsummary`). Nothing is joined. The dry
        run that ends is kept (`join_check`) in place of the last one, whose
        map a join by the same keys takes; one that does not end leaves
        none.

        Parameters
        ----------
        keys : list of dict of str to str
            The pairs of keys, ``{"left", "right"}``.

        Returns
        -------
        dict
            ``{"rows", "matched", "right_rows", "right_matched",
            "left_unmatched", "right_unmatched"}``: the rows of the input and
            those that match, the rows of the joined table and those some row
            of the input matches, and per table the sets of keys of the rows
            matching none (`ddviz.compute.joinsummary.unmatched_keys`).

        Raises
        ------
        fastapi.HTTPException
            As `join` refuses a join by keys; 409 ``cancelled`` when
            cancelled (`cancel_running`).
        """
        await self.schema()
        async with self._convert_lock:
            self.join_check = None
            right = self._join_source()
            check_keys("key", keys, self._unflagged_dtypes(), right._dtypes)
            self._refuse_transformed(keys)
            id_ = self._join_id("key", keys, right)
            task = self._join_task(keys, right, id_)
            self.cancelling.begin()
            self.converting = True
            try:
                matched = await self._run_join(task, keys, right)
                summary = await self._run_summary(task)
            finally:
                self.converting = False
                self.cancelling.end()
            answer = {"rows": sum(self.rows), "matched": matched, "right_rows": sum(right.rows), **summary}
            self.join_check = JoinCheck(id_, keys, task, answer)
        return answer

    async def cancel_running(self) -> None:
        """Cancel the dry run, the join or the flag of duplicates running, if any (`ddviz.server.cancelling.Cancelling`): kill its task in the plot pool, or stop it before the next."""
        if self.cancelling.cancel():
            await self._broker.cancel("plot")

    async def _run_summary(self, join: JoinTask) -> dict:
        """Run the summary of the join task `join` (`ddviz.compute.joinsummary.run_join_summary`) and return what the dry run answers of it."""
        task = JoinSummaryTask(join.keys, join.left, join.right, join.maps, sum(join.rows), join.right_rows)
        end = await self.cancelling.run(self._broker, task, "plot")
        ensure_done(end)
        found = end.take()
        return {k: found[k] for k in ("right_matched", "left_unmatched", "right_unmatched")}

    async def join_rows_task(self, file_format: str, columns: str, export: str) -> JoinRowsTask:
        """Return the task writing the rows of both tables through the map of the last dry run (`ddviz.compute.joinrows`).

        Parameters
        ----------
        file_format : str
            ``"csv"`` or ``"parquet"``.
        columns : str
            ``"key"`` or ``"all"`` (`ddviz.shared.tasks.JoinRowsTask`).
        export : str
            The page's token of the save.

        Returns
        -------
        JoinRowsTask
            The task: each table's columns read from their parts in the
            cache, the others from its files.

        Raises
        ------
        fastapi.HTTPException
            409 ``already joined`` after the join, ``no join check`` without
            a dry run.
        """
        if self.joined is not None:
            raise HTTPException(409, "already joined")
        check = self.join_check
        if check is None:
            raise HTTPException(409, "no join check")
        sides = []
        for table in (self, self.join_source):
            names = [c["name"] for c in await table.schema()]
            derived = table.derived_columns(names)
            if derived:
                await table.convert(derived, "table")
            missing = await asyncio.to_thread(table.missing, names)
            parts = {c: table.parts(c) for c in names if c not in missing}
            files = table.source_files([c for c in names if c not in parts])
            sides.append((names, dict(table._generated), parts, files))
        return JoinRowsTask(file_format, columns, check.keys, check.task.maps, *sides[0], *sides[1], export)

    def _checked(self, id_: str) -> JoinCheck | None:
        """Return the last dry run when it is of the join `id_` and the parts of its map and ``_joined`` are there, else None."""
        check = self.join_check
        if check is None or check.id != id_:
            return None
        return check if all(p.exists() for p in check.parts) else None

    def _join_id(self, kind: str, keys: list[dict[str, str]], right: Source) -> str:
        """Return what tells the join of `right` of `kind` by `keys` apart from another (`ddviz.shared.joined.join_id`)."""
        typed = [
            {**k, "left_dtype": self._dtypes[k["left"]], "right_dtype": right._dtypes[k["right"]]}
            for k in keys
        ]
        files = right.cache.identity["files"]
        rows = self.rows if kind == "rows" else []
        given = [str(Path(p).absolute()) for p in [*self.paths, *right.paths]]
        orders = [self.cache.identity["order"], right.cache.identity["order"]]
        return join_id(kind, right.cache.key, files, typed, rows, given, orders)

    def _join_task(self, keys: list[dict[str, str]], right: Source, id_: str) -> JoinTask:
        """Return the task writing the map and ``_joined`` of the join `id_` of `right` by `keys`, into the parts the join's id names."""
        indicator = next(iter(joined_names(self._dtypes, [], {}, True)))
        return JoinTask(
            keys,
            {k["left"]: self.parts(k["left"]) for k in keys},
            {k["right"]: right.parts(k["right"]) for k in keys},
            self.rows,
            sum(right.rows),
            [str(p) for p in self.cache.parts(MAP_COLUMN, map_part_key(id_))],
            indicator,
            [str(p) for p in self.cache.parts(indicator, joined_part_key("String", id_, None))],
        )

    async def _run_tasks(
        self, kind: str, keys: list[dict[str, str]], right: Source, id_: str, pairs: list[str]
    ) -> tuple[list[str], JoinTask | None, int, set[str]]:
        """Run the tasks of a join, with plots refused meanwhile: the join task by keys, unless the last dry run of the same join left its map (`_checked`), then the comparison of `pairs`.

        Parameters
        ----------
        kind : str
            ``"key"`` or ``"rows"``.
        keys : list of dict of str to str
            The pairs of keys; empty for ``"rows"``.
        right : Source
            The joined table.
        id_ : str
            The join (`ddviz.shared.joined.join_id`).
        pairs : list of str
            The columns named alike in both tables to compare; empty for none.

        Returns
        -------
        tuple of (list of str, JoinTask or None, int, set of str)
            The parts of the map and the join task (by keys; else empty and
            None), the rows of the input matched, and the columns of
            `pairs` holding the same values.
        """
        maps: list[str] = []
        task = None
        matched = sum(self.rows)
        equal: set[str] = set()
        if kind == "rows" and not pairs:
            return maps, task, matched, equal
        self.cancelling.begin()
        self.converting = True
        try:
            if kind == "key":
                check = self._checked(id_)
                if check is None:
                    task = self._join_task(keys, right, id_)
                    matched = await self._run_join(task, keys, right)
                else:
                    task, matched = check.task, check.answer["matched"]
                maps = task.maps
            if pairs:
                equal = await self._run_equal(pairs, right, maps)
        finally:
            self.converting = False
            self.cancelling.end()
        return maps, task, matched, equal

    async def _run_equal(self, pairs: list[str], right: Source, maps: list[str]) -> set[str]:
        """Convert the columns of `pairs` in both tables, compare them in the rows joined and return those of the same values (`ddviz.compute.join.run_join_equal`); the input's as they were before any transformation."""
        gaps = await asyncio.to_thread(self._base_missing, pairs)
        if gaps:
            await self._convert_files(gaps, "plot")
        gaps = await asyncio.to_thread(right.missing, pairs)
        if gaps:
            await right._convert(gaps, "plot")
        task = JoinEqualTask(
            [{"left": c, "right": c} for c in pairs],
            {c: self._base_parts(c) for c in pairs},
            {c: right.parts(c) for c in pairs},
            self.rows,
            maps,
        )
        end = await self.cancelling.run(self._broker, task, "plot")
        ensure_done(end)
        return set(end.take()["equal"])

    async def _run_join(
        self, task: JoinTask, keys: list[dict[str, str]], right: Source
    ) -> int:
        """Convert the keys of both tables, run the join task and return the rows matched."""
        gaps = await asyncio.to_thread(self.missing, [k["left"] for k in keys])
        if gaps:
            await self._convert_files(gaps, "plot")
        gaps = await asyncio.to_thread(right.missing, [k["right"] for k in keys])
        if gaps:
            await right._convert(gaps, "plot")
        end = await self.cancelling.run(self._broker, task, "plot")
        if end.type != "done":
            # The merge's files on disk (up to about 4 GiB on 100M rows)
            # would stay until the app quits.
            end.discard()
        ensure_done(end)
        found = end.take()
        if "refused" in found:
            raise HTTPException(400, found["refused"])
        return found["matched"]

    def _add_join(self, join: Join) -> None:
        """Add the columns of a join after the input's, with the types they have in the joined table."""
        right = {c["name"]: c for c in join.right._columns}
        added = []
        for column, held in join.names.items():
            if held is None:
                found = {"dtype": "String", "numeric": False, "temporal": None}
            else:
                found = {k: right[held][k] for k in ("dtype", "numeric", "temporal")}
            added.append({"name": column, **found, "joined": True, "flag": False})
            self._dtypes[column] = found["dtype"]
        self.joined = join
        self.columns_version += 1
        # A new list: the column search keeps the ranks of the last one
        # (`ddviz.server.columns`). The flag columns stay last.
        before = len(self._columns) - len(self.flags)
        self._schema = [*self._columns[:before], *added, *self._columns[before:]]
        path = self.cache.dir / JOINED_NONNULL.format(join.id)
        if path.exists():
            self._count_joined(json.loads(path.read_text(encoding="utf-8")))

    def join_info(self) -> dict | None:
        """Return the join for ``GET /api/source``, or None without one.

        ``"label"`` names the joined table as the window's title names an
        input (`ddviz.shared.inputs.input_label`); the column list shows it
        on the mark of the joined columns.
        """
        join = self.joined
        if join is None:
            return None
        return {
            "paths": join.right.paths,
            "label": input_label(join.right.paths),
            "recursive": join.right.recursive,
            "kind": join.kind,
            "keys": join.keys,
            "columns": join.columns,
            "same_names": join.same_names,
            "rows": sum(self.rows),
            "matched": join.matched,
            "added": list(join.names),
        }

    async def create_flag(self, column: str, op: str, value: object, labels: object, name: str | None) -> str:
        """Add a flag column after the others (`ddviz.server.flags`); its parts are written when first used.

        Parameters
        ----------
        column : str
            The column to cut.
        op : str
            The operator (`ddviz.shared.flags.OPS`).
        value : object
            The threshold, the range or the text as sent.
        labels : object
            The values as sent; None for the default.
        name : str or None
            The name; None or blank for the default.

        Returns
        -------
        str
            Its name.

        Raises
        ------
        fastapi.HTTPException
            409 ``converting`` while the plot pool converts; 400 as
            `ddviz.server.flags.check_condition` and `new_flag` refuse.
        """
        schema = {c["name"]: c for c in await self.schema()}
        if self.converting:
            raise HTTPException(409, "converting")
        checked, temporal = check_condition(column, op, value, schema)
        flag = new_flag((column, op, checked), temporal, labels, name, self.flags, list(schema))
        self._add_flag(flag)
        return flag.name

    async def create_duplicate_flag(self, columns: list[str], labels: object, name: str | None) -> str:
        """Add a flag of duplicates after the others, its parts written now (Issue #538).

        The columns chosen are converted and its parts written in the plot
        pool, under the overlay of a conversion, as a cancellable work
        (`cancelling`, `cancel_running`): cancelled, it makes no flag.

        Parameters
        ----------
        columns : list of str
            The columns chosen, in order.
        labels : object
            The values as sent; None for the default.
        name : str or None
            The name; None or blank for the default.

        Returns
        -------
        str
            Its name.

        Raises
        ------
        fastapi.HTTPException
            409 ``converting`` while the plot pool converts, ``cancelled``
            when cancelled; 400 as `ddviz.server.flags.new_duplicate_flag`
            and `ddviz.server.flags.check_duplicate_rows` refuse, and when its task
            fails (`_write_duplicate`).
        """
        schema = {c["name"]: c for c in await self.schema()}
        if self.converting:
            raise HTTPException(409, "converting")
        flag = new_duplicate_flag(columns, labels, name, schema, self.flags)
        check_duplicate_rows(sum(self.rows))
        async with self._convert_lock:
            self.cancelling.begin()
            self.converting = True
            try:
                missing = await asyncio.to_thread(self.missing, list(flag.columns))
                if missing:
                    await self._convert(missing, "plot")
                await self._write_duplicate(flag, "plot")
            finally:
                self.converting = False
                self.cancelling.end()
        self._add_flag(flag)
        return flag.name

    async def create_filter_flag(self, condition: object, labels: object, name: str | None) -> str:
        """Add a flag of a card of the local filter after the others (Issue #680); its parts are written when first used.

        Parameters
        ----------
        condition : object
            The card's condition as sent (`ddviz.server.plan.parse_filters`).
        labels : object
            The values as sent; None for the default.
        name : str or None
            The name; None or blank for the default.

        Returns
        -------
        str
            Its name.

        Raises
        ------
        fastapi.HTTPException
            409 ``converting`` while the plot pool converts; 400 as
            `ddviz.server.flags.read_filter` and `new_filter_flag` refuse.
        """
        schema = {c["name"]: c for c in await self.schema()}
        if self.converting:
            raise HTTPException(409, "converting")
        flag = new_filter_flag(read_filter(condition, schema), labels, name, schema, self.flags)
        self._add_flag(flag)
        return flag.name

    def _type_sources(self, columns: tuple[str, ...]) -> tuple[dict[str, list[str]], list[str]]:
        """Return where the type of each column is (a schema file and its name there; a column transformed's, the file of its last transformation's type; a flag by expression's, the file of its type), and the string columns, for `FlagCheckTask`."""
        schemas, texts = {}, []
        joined = self.joined.names if self.joined is not None else {}
        for column in columns:
            last = self._last_transform(column)
            flag = self._flag(column)
            if last is not None:
                schemas[column] = [str(self._types[self._transform_key(last)]), CHECKED]
            elif self._dtypes[column] == "String":
                texts.append(column)
            elif isinstance(flag, ExpressionFlag):
                schemas[column] = [str(self._types[self._flag_key(flag)]), CHECKED]
            elif column in joined:
                schemas[column] = [str(self.joined.right.cache.dir / SCHEMA), joined[column]]
            else:
                schemas[column] = [str(self.cache.dir / SCHEMA), column]
        return schemas, texts

    async def _expression_problem(self, expr: str, name: str) -> tuple[ExpressionFlag | None, dict | None]:
        """Return a new flag by expression with the type of its values, or what is wrong with it: ``{"message", "start", "end"}``.

        The text is read and checked here (`read_expression_flag`); its
        types, in the check pool (`_typed`).
        """
        schema = {c["name"]: c for c in await self.schema()}
        try:
            flag = read_expression_flag(expr, name, schema, self.flags, list(schema))
        except ExpressionError as error:
            where = [None if p is None else {"line": p.line, "column": p.column} for p in (error.start, error.end)]
            return None, {"message": error.message, "start": where[0], "end": where[1]}
        typed, message = await self._typed(flag)
        if message is not None:
            return None, {"message": message, "start": None, "end": None}
        return typed, None

    async def _typed[T: (ExpressionFlag, Transform)](self, flag: T) -> tuple[T | None, str | None]:
        """Return a flag by expression or a transformation with the type of its values, or polars' refusal of its types (Issue #534, #632).

        Checked in the check pool against the types of the columns it reads,
        reading no row (`FlagCheckTask`); those must be columns of the input
        or of a join, transformed or not. The type of the values is kept in
        an empty Parquet file of it (`_types`), which a later check of an
        expression that reads its column reads (a flag's, an expression
        filter's: Issue #633).

        Raises
        ------
        fastapi.HTTPException
            409 ``cancelled`` when a newer check killed this one.
        """
        replace = isinstance(flag, Transform)
        task = FlagCheckTask(flag.expr, *self._type_sources(flag.columns), replace=replace)
        end = await self._broker.run(task, "check")
        ensure_done(end)
        types = self._types_dir / f"{uuid.uuid4().hex}.parquet"
        written = end.out / CHECK_TYPES
        if written.exists():
            await asyncio.to_thread(self._types_dir.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(shutil.move, written, types)
        found = end.take()
        if not found["ok"]:
            return None, found["message"]
        typed = flag.typed(found)
        self._types[self._transform_key(typed) if replace else self._flag_key(typed)] = types
        return typed, None

    async def check_expression_flag(self, expr: str, name: str) -> dict:
        """Return whether a flag by expression can be made (``POST /api/flags/check``, Issue #404).

        Returns
        -------
        dict
            ``{"ok": true, "name"}``, or ``{"ok": false, "message", "start",
            "end"}`` with where it went wrong in the text (``{"line",
            "column"}``, or null).

        Raises
        ------
        fastapi.HTTPException
            409 ``cancelled`` when a newer check killed this one.
        """
        flag, problem = await self._expression_problem(expr, name)
        if problem is not None:
            return {"ok": False, **problem}
        return {"ok": True, "name": flag.name}

    async def create_expression_flag(self, expr: str, name: str) -> str:
        """Add a flag by expression after the others, its parts written now (Issue #404).

        The columns it reads are converted and its parts written in the
        plot pool, under the overlay of a conversion: an expression that
        fails on a value makes no flag.

        Returns
        -------
        str
            Its name.

        Raises
        ------
        fastapi.HTTPException
            409 ``converting`` while the plot pool converts; 400 with what
            is wrong with the expression (`check_expression_flag`), or
            polars' message when it fails on a value.
        """
        await self.schema()
        if self.converting:
            raise HTTPException(409, "converting")
        flag, problem = await self._expression_problem(expr, name)
        if problem is not None:
            raise HTTPException(400, problem["message"])
        async with self._convert_lock:
            self.converting = True
            try:
                missing = await asyncio.to_thread(self.missing, list(flag.columns))
                if missing:
                    await self._convert(missing, "plot")
                await self._write_expression(flag, list(range(len(self.files))), "plot")
            finally:
                self.converting = False
        self._add_flag(flag)
        return flag.name

    async def _transform_problem(self, column: str, expr: str) -> tuple[Transform | None, dict | None]:
        """Return a new transformation of `column` with the type of its values, or what is wrong with it: ``{"message", "start", "end"}`` (Issue #632).

        The column and the text are read and checked here
        (`ddviz.server.transforms.read_transform`); its types, in the check
        pool (`_typed`).
        """
        schema = {c["name"]: c for c in await self.schema()}
        try:
            transform = read_transform(column, expr, schema, self.made)
        except ExpressionError as error:
            where = [None if p is None else {"line": p.line, "column": p.column} for p in (error.start, error.end)]
            return None, {"message": error.message, "start": where[0], "end": where[1]}
        typed, message = await self._typed(transform)
        if message is not None:
            return None, {"message": message, "start": None, "end": None}
        return typed, None

    async def check_transform(self, column: str, expr: str) -> dict:
        """Return whether `column` can be transformed by `expr` (``POST /api/transforms/check``, Issue #632).

        Returns
        -------
        dict
            ``{"ok": true}``, or ``{"ok": false, "message", "start", "end"}``
            with where it went wrong in the text (``{"line", "column"}``, or
            null).

        Raises
        ------
        fastapi.HTTPException
            409 ``cancelled`` when a newer check killed this one.
        """
        _, problem = await self._transform_problem(column, expr)
        if problem is not None:
            return {"ok": False, **problem}
        return {"ok": True}

    async def transform(self, column: str, expr: str) -> None:
        """Transform `column` by `expr` after the flag columns and transformations made, its parts written now (Issue #632).

        The columns it reads are converted and its parts written in the
        plot pool, under the overlay of a conversion: an expression that
        fails on a value transforms nothing. The column keeps its place,
        listed with the type of its values.

        Raises
        ------
        fastapi.HTTPException
            409 ``converting`` while the plot pool converts; 400 with what
            is wrong (`check_transform`), or polars' message when it fails
            on a value.
        """
        await self.schema()
        if self.converting:
            raise HTTPException(409, "converting")
        transform, problem = await self._transform_problem(column, expr)
        if problem is not None:
            raise HTTPException(400, problem["message"])
        async with self._convert_lock:
            self.converting = True
            try:
                positions = await asyncio.to_thread(self._unwritten, transform)
                if positions:
                    await self._write_transform(transform, positions, "plot")
            finally:
                self.converting = False
        self.made.append(transform)
        self._retype(column, transform)

    async def restore(self, column: str) -> None:
        """Remove the last transformation of `column`: it holds the values before it again (Issue #632); its parts stay until the cache is cleaned.

        Raises
        ------
        fastapi.HTTPException
            409 ``converting`` while the plot pool converts; 400 as
            `ddviz.server.transforms.check_restore` refuses.
        """
        await self.schema()
        if self.converting:
            raise HTTPException(409, "converting")
        last = check_restore(column, self.made)
        self.made.remove(last)
        self._retype(column, self._last_transform(column))

    def _unwritten(self, transform: Transform) -> list[int]:
        """Return the source files whose part of `transform` is not written."""
        return [i for i, p in enumerate(self._transform_parts(transform)) if not Path(p).exists()]

    def _retype(self, column: str, transform: Transform | None) -> None:
        """List `column` with the type of the values of `transform`, or with its own type for None, after its transformations changed; what was found of its values is dropped."""
        listed = self._listed.setdefault(column, next(c for c in self._columns if c["name"] == column))
        if transform is not None:
            listed = {**listed, "dtype": transform.dtype, "numeric": transform.numeric, "temporal": transform.temporal}
        self.columns_version += 1
        # A new list, as `_add_join` makes.
        self._schema = [listed if c["name"] == column else c for c in self._columns]
        self._summaries.pop(column, None)
        self._indexes.pop(column, None)

    def transforms_listed(self) -> dict[str, str]:
        """Return the expression of the last transformation of each column transformed, in the order first made, for the column list's mark."""
        return {t.column: self._last_transform(t.column).expr for t in self.transforms}

    def _step(
        self, label: str, spec: dict, name: str, refs: dict[str, AnyFlag], first: bool
    ) -> SelectionStep:
        """Return a step painting the rows the selection of `spec` picks with `label`, with the keys of the columns it reads.

        Parameters
        ----------
        label : str
            The value, checked.
        spec : dict
            The spec of a step (`ddviz.server.flags.step_spec`).
        name : str
            The flag's name: a step but the first reads the flag itself as
            the steps before left it.
        refs : dict
            The flags it reads by name (`SelectionStep.refs`): the others
            are columns of the input.
        first : bool
            Whether it is the flag's first step.

        Raises
        ------
        fastapi.HTTPException
            400 ``Selection flag <name> lacks its source column: <column>`` for
            a column the input lacks, or a flag column `refs` lacks; the
            flag itself read by its first step included.
        """
        step = SelectionStep(label, spec, {}, {})
        keys = {}
        for column in step.columns:
            if column == name and not first:
                continue
            if column in refs:
                keys[column] = self._flag_key(refs[column])
            elif column in self._dtypes and self._flag(column) is None and column != name:
                keys[column] = self._key(column)
            else:
                raise HTTPException(400, f"Selection flag {name} lacks its source column: {column}")
        return SelectionStep(label, spec, keys, {c: refs[c] for c in step.columns if c in refs and c != name})

    async def create_selection_flag(
        self, spec: ScatterSpec, label: str | None, base: str | None, name: str | None
    ) -> dict:
        """Make a flag of the rows the selection of `spec` picks, or paint them over on the flag of the selected rows `name` (Issue #464).

        Its parts are written now, in the plot pool under the overlay of a
        conversion, as a flag by expression's: painted over, the last step
        alone over the parts before. A flag painted over keeps its place
        among the columns; its summary and the index of its levels are
        dropped. The step keeps the flags it reads as they are now.

        Parameters
        ----------
        spec : ScatterSpec
            The spec of the selection layer (`ddviz.server.results.Results.layer`).
        label : str or None
            The value of the rows it picks; None for ``selected``.
        base : str or None
            The value of the other rows of a new flag; None for
            ``unselected``. A flag painted over keeps its own.
        name : str or None
            A new name, that of a flag of the selected rows to paint over, or
            None or blank for the first free one of ``selection``.

        Returns
        -------
        dict
            ``{"name", "merged"}``: its name, and whether it was painted over.

        Raises
        ------
        fastapi.HTTPException
            409 ``converting`` while the plot pool converts; 400 for a blank
            value, values alike, a name taken by another column or starting
            with NUL, and a new flag of the definition of another.
        """
        schema = {c["name"]: c for c in await self.schema()}
        if self.converting:
            raise HTTPException(409, "converting")
        named, before = selection_flag_name(name, self.flags, list(schema))
        held = step_spec(spec)
        refs = {c: f for c in held["files"] if c != named and (f := self._flag(c)) is not None}
        if before is not None:
            text = check_label(SELECTION_LABELS[0] if label is None else label)
            flag = before.painted(self._step(text, held, named, refs, False))
        else:
            labels = [SELECTION_LABELS[0] if label is None else label, SELECTION_LABELS[1] if base is None else base]
            text, other = check_labels(labels, SELECTION_LABELS)
            flag = SelectionFlag(named, other, (self._step(text, held, named, refs, True),))
            self._refuse_same(flag)
        await self._paint(flag, before)
        return {"name": flag.name, "merged": before is not None}

    async def restore_selection_flag(self, name: str, base: str, steps: list[dict]) -> str:
        """Make again a flag of the selected rows a file of the drawing settings holds, from its steps (Issue #464).

        Checked as a new flag (`create_selection_flag`), with the spec of
        each step read (`ddviz.server.flags.read_step_spec`) and the flags it
        read made from their definitions; its parts are written now. A step
        reads those flags as they were, so it is made whatever the flags of
        the input are now, before them or after.

        Parameters
        ----------
        name : str
            Its name.
        base : str
            The value of the rows no step picked.
        steps : list of dict
            ``{"label", "spec", "refs"}`` of each step: the value, the spec,
            ``files`` the names of the columns it reads, and the definition
            of each flag it reads by name (`SelectionFlag.definition`).

        Returns
        -------
        str
            Its name.

        Raises
        ------
        fastapi.HTTPException
            409 ``converting``; 400 as `create_selection_flag` refuses a new
            flag (a name taken by a flag of the selected rows too, with
            `ddviz.server.flags.SAME_FLAG` when of the same definition), for
            no step, and ``Cannot read the definition of the selection flag: <reason>`` for
            a step that cannot be read.
        """
        schema = {c["name"]: c for c in await self.schema()}
        if self.converting:
            raise HTTPException(409, "converting")
        named, before = selection_flag_name(name, self.flags, list(schema))
        flag = await self._restored(named, base, steps, schema)
        self._refuse_same(flag)
        if before is not None:
            raise HTTPException(400, f"Column name already exists: {named} (only a selection flag can be painted over)")
        await self._paint(flag, None)
        return flag.name

    async def _restored(self, name: str, base: str, steps: list[dict], schema: dict[str, dict]) -> SelectionFlag:
        """Return the flag of the selected rows `name` of a definition (`SelectionFlag.definition`), the flags its steps read made from theirs.

        Raises
        ------
        fastapi.HTTPException
            400 as `restore_selection_flag` refuses.
        """
        if not steps:
            raise HTTPException(400, "Cannot read the definition of the selection flag: no step")
        try:
            first, other = check_labels([steps[0]["label"], base], SELECTION_LABELS)
            flag = SelectionFlag(name, other, ())
            for i, step in enumerate(steps):
                label = first if i == 0 else check_label(step["label"])
                refs = {c: await self._restored_read(c, d, schema, name) for c, d in step["refs"].items()}
                flag = flag.painted(self._step(label, read_step_spec(step["spec"]), name, refs, i == 0))
        except (KeyError, TypeError, AttributeError) as error:
            raise HTTPException(400, f"Cannot read the definition of the selection flag: {error!r}") from error
        return flag

    async def _restored_read(
        self, name: str, definition: dict, schema: dict[str, dict], reader: str
    ) -> AnyFlag:
        """Return the flag `name` a step of the flag of the selected rows `reader` read, made from its definition; one by expression with the type of its values (`_typed`).

        Raises
        ------
        fastapi.HTTPException
            400 ``Cannot read the definition of the selection flag: <name>: <reason>`` for
            one that cannot be made, polars' refusal of the types of an
            expression included; ``Selection flag <reader> lacks its source column: <column>``
            for a column an expression or a flag of duplicates reads that
            the input lacks, or a flag column; 409 ``cancelled`` when a newer check of types
            killed that of an expression.
        """
        try:
            if definition["kind"] == "selection":
                return await self._restored(name, definition["base"], definition["steps"], schema)
            flag = read_definition(name, definition, schema)
        except HTTPException as error:
            if error.detail.startswith("Cannot read the definition of the selection flag: "):
                raise
            raise HTTPException(400, f"Cannot read the definition of the selection flag: {name}: {error.detail}") from error
        if isinstance(flag, Flag):
            return flag
        for column in flag.columns:
            if column not in self._dtypes or self._flag(column) is not None:
                raise HTTPException(400, f"Selection flag {reader} lacks its source column: {column}")
        if isinstance(flag, DuplicateFlag | FilterFlag):
            return flag
        if isinstance(flag, ExpressionFlag):
            typed, message = await self._typed(flag)
            if typed is None:
                raise HTTPException(400, f"Cannot read the definition of the selection flag: {name}: {message}")
            return typed
        assert_never(flag)

    def _refuse_same(self, flag: SelectionFlag) -> None:
        """Refuse a new flag of the selected rows of the definition of another (`ddviz.server.flags.SAME_FLAG`)."""
        for other in self.flags:
            if other.same(flag):
                raise HTTPException(400, f"{SAME_FLAG}{other.name}")

    async def _paint(self, flag: SelectionFlag, before: SelectionFlag | None) -> None:
        """Write the parts of a flag of the selected rows under the overlay of a conversion, then add it, or put it in the place of `before`."""
        async with self._convert_lock:
            self.converting = True
            try:
                await self._write_selection(flag, flag.name, "plot")
            finally:
                self.converting = False
        if before is None:
            self._add_flag(flag)
            return
        self.made[self.made.index(before)] = flag
        self.columns_version += 1
        # Its values changed.
        self._summaries.pop(flag.name, None)
        self._indexes.pop(flag.name, None)

    def _add_flag(self, flag: AnyFlag) -> None:
        """Add a flag column after the others, of the type its kind gives (`schema_type`): by expression, that of its values (Issue #534); else a string, of the categorical columns."""
        self.made.append(flag)
        self.columns_version += 1
        added = {"name": flag.name, **flag.schema_type()}
        self._dtypes[flag.name] = added["dtype"]
        # A new list, as `_add_join` makes.
        self._schema = [*self._columns, {**added, "joined": False, "flag": True}]

    async def delete_flag(self, name: str) -> None:
        """Remove the flag column `name`; its parts stay until the cache is cleaned.

        Raises
        ------
        fastapi.HTTPException
            409 ``converting`` while the plot pool converts; 400 for a
            column that is not a flag.
        """
        await self.schema()
        if self.converting:
            raise HTTPException(409, "converting")
        flag = self._flag(name)
        if flag is None:
            raise HTTPException(400, f"Not a flag column: {name}")
        self.made.remove(flag)
        self.columns_version += 1
        del self._dtypes[name]
        # A flag made again under the name may cut another column.
        self._summaries.pop(name, None)
        self._indexes.pop(name, None)
        self._schema = [c for c in self._columns if c["name"] != name]

    async def check_filter(self, expr: str) -> dict:
        """Return whether rows can be filtered by an expression (``POST /api/filters/check``, Issue #633).

        The text is checked here (`ddviz.server.plan.expression_filter`): it
        may read any column, flag columns included. Its result's type is
        checked in the check pool, reading no row (`FlagCheckTask` of the
        values as polars gives them), and must be Boolean.

        Returns
        -------
        dict
            ``{"ok": true, "columns"}`` with the columns it reads, or ``{"ok":
            false, "message", "start", "end"}`` with where it went wrong in
            the text (``{"line", "column"}``, or null).

        Raises
        ------
        fastapi.HTTPException
            409 ``cancelled`` when a newer check killed this one.
        """
        try:
            found = expression_filter({"expr": expr}, await self.numeric())
        except ExpressionError as error:
            where = [None if p is None else {"line": p.line, "column": p.column} for p in (error.start, error.end)]
            return {"ok": False, "message": error.message, "start": where[0], "end": where[1]}
        task = FlagCheckTask(expr, *self._type_sources(tuple(found.columns)), replace=True)
        end = await self._broker.run(task, "check")
        ensure_done(end)
        typed = end.take()
        message = typed.get("message")
        if typed["ok"] and typed["dtype"] != "Boolean":
            message = f"The result of the expression is not Boolean ({typed['dtype']}). Write an expression that gives true or false"
        if message is not None:
            return {"ok": False, "message": message, "start": None, "end": None}
        return {"ok": True, "columns": found.columns}

    async def filters(self, raw: list[dict]) -> list[LocalFilter]:
        """Return the checked conditions of the local filter of a request.

        Parameters
        ----------
        raw : list of dict
            The conditions as the page sent them.

        Returns
        -------
        list of LocalFilter
            The conditions (`ddviz.server.plan.parse_filters`).
        """
        try:
            return parse_filters(raw, await self.numeric())
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    async def summaries(self, columns: list[str]) -> dict:
        """Return what the filter pane shows of columns, over every row.

        The columns without a summary yet are converted in one conversion
        and summarized in one task, so that a drawing settings' cards wait
        for neither a task per card nor the worker each task after the
        first starts (docs/spec/filters.md, "フィルタの要約をまとめて求める"). A
        column not converted yet is converted first, in the summary pool:
        reading a folder's source files one after another with a scan each
        went past 5.9GB at 100 files.

        A column whose summary fails is listed in ``errors`` and summarized
        again on the next request; a failed conversion or task fails every
        column it was for, with the status and detail of `ensure_done`.

        Parameters
        ----------
        columns : list of str
            The columns; one given twice is summarized once.

        Returns
        -------
        dict
            ``summaries``, the summary of each column summarized
            (`ddviz.compute.summary`), and ``errors``, ``{"status",
            "detail"}`` of each other column: 400 for an unknown column.
        """
        numeric = await self.numeric()
        names = list(dict.fromkeys(columns))
        errors = {c: {"status": 400, "detail": f"unknown column: {c}"} for c in names if c not in numeric}
        known = [c for c in names if c not in errors]
        async with self._summary_lock:
            missing = [c for c in known if c not in self._summaries]
            if missing:
                errors.update(await self._summarize(missing))
            summaries = {c: self._summaries[c] for c in known if c not in errors}
        return {"summaries": summaries, "errors": errors}

    async def _summarize(self, columns: list[str]) -> dict:
        """Convert columns and summarize them in one task, keeping each summary; return the errors of the others as `summaries` gives them."""
        try:
            await self.convert(columns, "summary")
            end = await self._broker.run(SummaryTask([self.parts(c) for c in columns], columns), "summary")
            ensure_done(end)
        except HTTPException as error:
            return {c: {"status": error.status_code, "detail": error.detail} for c in columns}
        found = end.take()
        self._summaries.update(found["summaries"])
        return {c: {"status": 500, "detail": text} for c, text in found["errors"].items()}

    async def filter_levels(self, column: str, query: str, order: str) -> dict:
        """Return the levels of a categorical column that match a search, for a filter card.

        The first search of a column converts it if needed and writes the
        index of its levels (`ddviz.compute.levelindex`), which the same
        task searches; later searches read only the index, in a task each.
        A column with too many levels is known as such from then on. A failed index is written again on the next search.

        Parameters
        ----------
        column : str
            A categorical column.
        query : str
            The search input; blank keeps every level.
        order : {"name", "count"}
            The order of the levels.

        Returns
        -------
        dict
            ``levels`` (``[value, count]`` pairs, at most 100; None for a
            column with too many levels), ``truncated`` and ``n_levels``.
        """
        numeric = await self.numeric()
        if column not in numeric:
            raise HTTPException(400, f"unknown column: {column}")
        if numeric[column]:
            raise HTTPException(400, f"not a categorical column: {column}")
        if order not in LEVEL_ORDERS:
            raise HTTPException(400, f"unknown order: {order}")
        async with self._levels_lock:
            index = self._indexes.get(column)
            found = None
            if index is None:
                found = await self._build_index(column, query, order)
                index = {"index": found["index"], "n_levels": found["n_levels"]}
                self._indexes[column] = index
            if index["index"] is None:
                return {"levels": None, "truncated": False, "n_levels": index["n_levels"]}
            if found is None:
                end = await self._broker.run(
                    LevelSearchTask(index["index"], query, order), "levels"
                )
                ensure_done(end)
                found = end.take()
        return {k: found[k] for k in ("levels", "truncated", "n_levels")}

    async def _build_index(self, column: str, query: str, order: str) -> dict:
        """Convert a column if needed, write the index of its levels and search it, in the levels pool.

        The index is named by a hash of the column's parts, which tell its
        type, an added column's kind and the input's paths besides its name.
        The same task answers the first search: a second task would wait
        for the worker it starts (docs/spec/filters.md, "フィルタの要約をまとめて求める").

        Returns
        -------
        dict
            ``index`` (None for a column with too many levels) and
            ``n_levels``; with an index, also the search's ``levels`` and
            ``truncated``.
        """
        await self.convert([column], "levels")
        parts = self.parts(column)
        name = hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:32]
        path = self._index_dir / f"{name}.parquet"
        await asyncio.to_thread(self._index_dir.mkdir, parents=True, exist_ok=True)
        end = await self._broker.run(LevelIndexTask(parts, column, str(path), query, order), "levels")
        if end.type != "done":
            # A killed task may leave its file half written.
            path.with_name(path.name + ".partial").unlink(missing_ok=True)
        ensure_done(end)
        return end.take()


def _write_json(path: Path, value: object) -> None:
    """Write JSON under a temporary name, then rename it."""
    partial = path.with_suffix(".json.tmp")
    partial.write_text(json.dumps(value), encoding="utf-8")
    partial.replace(path)
