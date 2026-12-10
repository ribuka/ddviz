"""The transforms of the Viewer's table: their list, making a column by expression, a flag of duplicates, a join or a replacement of a column, removing one, and saving the table.

The UI server keeps the list for the life of the process, in the order made
(`ddviewer.shared.transforms.Transform`); each table task carries it, so
that the children read the table with the transforms' columns. A transform
runs in the ``transform`` pool, one at a time: submitting a task to a pool
kills the task running in it, so a request to make or remove a transform,
to check an expression, or to read a joined table, while one is made is
refused with 409 `BUSY`. A check (or a reading of a joined table) killed by
a newer one (or by a transform made) is refused with 409 `CANCELLED`; the
page uses the answer of its latest request only.

A transform reads the columns of the files and the columns of the readable
transforms. A column by expression and a flag of duplicates are not
readable, so that a transform depends on another one step at most (as
ddviz's flags by expression do not read the flag columns); a join is, and
its keys are columns of the files (replaced or not). A replacement of a
column (Issue #578) is readable as the column it replaces was, and reads
that column even when it is not readable. A transform may be removed while
no later one reads its columns: a replacement counts as reading the column
it replaces. The checks of a flag of duplicates are in
`ddviewer.server.duplicates`, those of a join in `ddviewer.server.join`.

A save (Issue #561) writes the table to a file chosen, in a child of the
``transform`` pool too: it is one of the "one at a time". The child writes
a temporary name; this server renames it to the file chosen only when no
cancel came, so that a cancel or a failure leaves the file that was there.
The checks of the file chosen are in `ddviewer.server.save`.
"""

from __future__ import annotations

import contextlib
import os
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from ddcommon.shared.flagexpr import ExpressionError, Position, check_expression
from ddviewer.server import duplicates, join, save
from ddviewer.server.broker import TableBroker
from ddviewer.server.join import JoinSource
from ddviewer.shared.dataset import dataset_files, open_problem
from ddviewer.shared.tasks import (
    DuplicateWriteTask,
    ExpressionCheckTask,
    ExpressionWriteTask,
    JoinSourceTask,
    JoinTask,
    SaveTask,
)
from ddviewer.shared.transforms import (
    JoinedFiles,
    Kind,
    Transform,
    partial_file,
    read_files,
    transform_file,
    work_folder,
)

#: The refusal of a transform while another one is made.
BUSY = "Another transform is running."
#: The refusal of a transform or a check that was cancelled.
CANCELLED = "cancelled"
#: The refusal of a save without ``overwrite`` to a file that exists (409).
EXISTS = "exists"


@dataclass(frozen=True)
class Made:
    """What a transform's task made (`Plan.made`).

    Parameters
    ----------
    columns : tuple of str
        The columns it adds.
    joined : JoinedFiles or None
        Where its columns are read from when the task wrote no file (a join
        by rows); None for its file.
    told : dict
        What the page is told besides its id and columns.
    """

    columns: tuple[str, ...]
    joined: JoinedFiles | None = None
    told: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Plan:
    """What a request checked makes (`Transforms._make`).

    Parameters
    ----------
    kind : str
        The transform's kind.
    definition : dict
        What made it, as the page wrote it.
    reads : tuple of str
        The columns of the table it reads.
    task : callable
        Returns the task that makes its columns, given the absolute path of
        the file to write them to, as JSON.
    made : callable
        Returns what the task made, given the child's answer.
    readable : bool
        Whether other transforms may read its columns.
    sources : tuple of str
        The files besides the table's that its columns are made from
        (`Transform.sources`).
    """

    kind: Kind
    definition: dict
    reads: tuple[str, ...]
    task: Callable[[str], dict]
    made: Callable[[dict], Made]
    readable: bool = False
    sources: tuple[str, ...] = ()


class TransformError(Exception):
    """A request of a transform that is refused, with its status and what the page is told.

    Attributes
    ----------
    status : int
        The HTTP status.
    detail : str
        What is wrong.
    start, end : dict or None
        Where, in the expression as written (``{"line", "column"}``), for a
        column by expression; None otherwise.
    """

    def __init__(self, status: int, detail: str, start: dict | None = None, end: dict | None = None) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.start = start
        self.end = end


def _place(position: Position | None) -> dict | None:
    """Return a place in an expression as JSON: ``{"line", "column"}``, or None."""
    return None if position is None else {"line": position.line, "column": position.column}


def name_problem(name: str, taken: list[str]) -> str | None:
    """Return what is wrong with the name of a new column, or None.

    Parameters
    ----------
    name : str
        The name as written, its white space kept.
    taken : list of str
        The table's columns, those of the transforms included.

    Returns
    -------
    str or None
        ``Name is required.`` for a blank name, ``This name cannot be a
        column name: <name>`` for one starting with NUL, ``A column named
        "<name>" already exists.`` for a column of the table (case counts).
    """
    if not name.strip():
        return "Name is required."
    if name.startswith("\0"):
        return f"This name cannot be a column name: {name}"
    if name in taken:
        return f'A column named "{name}" already exists.'
    return None


class Transforms:
    """The list of the transforms, and the requests that make, check and remove them.

    Parameters
    ----------
    broker : TableBroker
        Runs the transforms' tasks in its ``transform`` pool.
    files : tuple of str
        Absolute paths of the dataset's files.
    cache_dir : pathlib.Path
        The process's cache folder: the transforms' files go in its
        ``transforms`` folder.
    info : callable
        Returns the table's ``TableInfo`` as JSON, with the transforms'
        columns (`ddviewer.server.api_table.TableAnswers.info`).
    changed : callable
        Called after a transform is added or removed: the table's columns
        kept are then read again.
    """

    def __init__(
        self,
        broker: TableBroker,
        files: tuple[str, ...],
        cache_dir: Path,
        info: Callable[[], Awaitable[dict]],
        changed: Callable[[], None],
    ) -> None:
        self._broker = broker
        self._files = files
        self._cache_dir = cache_dir
        self._info = info
        self._changed = changed
        self._list: list[Transform] = []
        self._last_id = 0
        # Whether a transform is being made, and whether its cancel came.
        self._making = False
        self._cancelled = False
        # The joined table read last (`load_join_source`).
        self._source: JoinSource | None = None

    def current(self) -> tuple[Transform, ...]:
        """Return the transforms, in the order made."""
        return tuple(self._list)

    def listed(self) -> list[dict]:
        """Return the transforms as ``GET /api/transforms`` lists them (`Transform.listed`)."""
        return [t.listed() for t in self._list]

    def _unreadable(self) -> set[str]:
        """Return the columns a transform may not read: those of the transforms not readable."""
        return {c for t in self._list if not t.readable for c in t.columns}

    async def _columns(self) -> tuple[list[str], set[str]]:
        """Return the table's columns, and those a transform may read."""
        taken = [c["name"] for c in (await self._info())["columns"]]
        unreadable = self._unreadable()
        return taken, {c for c in taken if c not in unreadable}

    async def readable_columns(self) -> list[str]:
        """Return the columns a transform may read, in the table's order (``GET /api/transforms/columns``)."""
        taken, readable = await self._columns()
        return [c for c in taken if c in readable]

    async def _expression_problem(self, expr: str, name: str | None, *, making: bool, column: str | None = None) -> list[str]:
        """Check a column by expression, or a replacement of a column, and return the columns it reads.

        In turn: the text (`check_expression`), the column replaced, the
        columns it reads, the name (`name_problem`), and the types, in a
        child of the ``transform`` pool (`ExpressionCheckTask`).

        Parameters
        ----------
        expr : str
            The expression, as written.
        name : str or None
            The column's name, as written; None for a replacement.
        column : str or None
            The column a replacement replaces, which it may read even when
            no transform may; None for a column by expression.
        making : bool
            Whether it is the check of the transform being made; a check of
            the page is refused if a transform began to be made meanwhile,
            so that it does not kill it.

        Raises
        ------
        TransformError
            400 with what is wrong and where; 409 `BUSY`; 409 `CANCELLED`
            when a newer task of the pool killed the check; 500 when the
            child failed.
        """
        try:
            checked = check_expression(expr)
        except ExpressionError as error:
            raise TransformError(400, error.message, _place(error.start), _place(error.end)) from error
        taken, readable = await self._columns()
        if column is not None:
            if column not in taken:
                raise TransformError(400, f"Column not found: {column}")
            readable.add(column)
        for read in checked.columns:
            if read in readable:
                continue
            start, end = (_place(p) for p in checked.places[read])
            if read in taken:
                message = f'"{read}" is a column added by an expression or a flag of duplicates and cannot be read.'
            else:
                message = f"Column not found: {read}"
            raise TransformError(400, message, start, end)
        problem = None if name is None else name_problem(name, taken)
        if problem is not None:
            raise TransformError(400, problem)
        if self._making and not making:
            raise TransformError(409, BUSY)
        await self._run(ExpressionCheckTask(self._files, self.current(), expr, replace=column is not None).to_dict())
        return checked.columns

    async def _run(self, task: dict) -> dict:
        """Run a task in the ``transform`` pool, and return the child's answer (its ``response``).

        Raises
        ------
        TransformError
            400 with the child's refusal; 409 `CANCELLED`; 500 when the
            child failed.
        """
        end = await self._broker.run("transform", task, None)
        if end["type"] == "cancelled":
            raise TransformError(409, CANCELLED)
        if end["type"] == "error":
            raise TransformError(500, end["message"])
        if "error" in end["answer"]:
            raise TransformError(400, end["answer"]["error"])
        return end["answer"]["response"]

    async def check_expression(self, expr: str, name: str) -> dict:
        """Return whether a column by expression can be made (``POST /api/transforms/expression/check``).

        Returns
        -------
        dict
            ``{"ok": true}``, or ``{"ok": false, "message", "start", "end"}``
            with where it went wrong in the text (``{"line", "column"}``, or
            null).

        Raises
        ------
        TransformError
            409 `BUSY` while a transform is made; 409 `CANCELLED` when a
            newer check killed this one; 500 when the child failed.
        """
        return await self._checked(lambda: self._expression_problem(expr, name, making=False))

    async def check_replace(self, column: str, expr: str) -> dict:
        """Return whether a replacement of a column can be made (``POST /api/transforms/replace/check``).

        Returns
        -------
        dict
            As `check_expression`; ``Column not found: <column>`` without a
            place for a column not in the table.

        Raises
        ------
        TransformError
            As `check_expression`.
        """
        return await self._checked(lambda: self._expression_problem(expr, None, making=False, column=column))

    async def _checked(self, problem: Callable[[], Awaitable[list[str]]]) -> dict:
        """Return the answer of a check of the page: ``{"ok": true}``, or what `problem` refused with 400."""
        if self._making:
            raise TransformError(409, BUSY)
        try:
            await problem()
        except TransformError as error:
            if error.status != 400:
                raise
            return {"ok": False, "message": error.detail, "start": error.start, "end": error.end}
        return {"ok": True}

    async def _make(self, plan: Callable[[], Awaitable[Plan]]) -> dict:
        """Make a transform: check it, write its columns in a child of the ``transform`` pool, and add it to the list.

        A cancel, or a child that fails, leaves no file, no working folder
        and no transform.

        Parameters
        ----------
        plan : callable
            Checks the request (refusing it with `TransformError`) and
            returns what to make.

        Returns
        -------
        dict
            ``{"id", "columns"}``: the transform's id and its columns, and
            what else its task tells (`Made.told`).

        Raises
        ------
        TransformError
            409 `BUSY` while another transform is made; as `plan` refuses;
            400 with the child's refusal; 409 `CANCELLED` after a cancel;
            500 when the child failed.
        """
        if self._making:
            raise TransformError(409, BUSY)
        self._making, self._cancelled = True, False
        try:
            made = await plan()
            if self._cancelled:
                raise TransformError(409, CANCELLED)
            transform_id = self._last_id + 1
            path = transform_file(self._cache_dir, transform_id)
            try:
                answer = await self._run(made.task(str(path)))
                # A cancel that came while the task was handed to the pool
                # killed nothing: the column made is dropped.
                if self._cancelled:
                    raise TransformError(409, CANCELLED)
            except TransformError:
                with contextlib.suppress(OSError):
                    path.unlink(missing_ok=True)
                raise
            finally:
                # A cancel kills the child before its file is renamed, and
                # before it removes its working folder.
                with contextlib.suppress(OSError):
                    partial_file(path).unlink(missing_ok=True)
                shutil.rmtree(work_folder(path), ignore_errors=True)
        finally:
            self._making = False
        self._last_id = transform_id
        result = made.made(answer)
        file = None if result.joined is not None else str(path)
        transform = Transform(
            transform_id,
            made.kind,
            made.definition,
            result.columns,
            made.reads,
            file,
            made.readable,
            result.joined,
            made.sources,
        )
        self._list.append(transform)
        self._changed()
        return {"id": transform_id, "columns": list(result.columns), **result.told}

    async def create_expression(self, expr: str, name: str) -> dict:
        """Add a column by expression after the table's columns (``POST /api/transforms/expression``).

        The expression is checked again, then its values written over every
        row in a child of the ``transform`` pool (`_make`). A cancel, or an
        expression that fails on a value, leaves no file and no transform.

        Returns
        -------
        dict
            ``{"id", "columns": [<name>]}``.

        Raises
        ------
        TransformError
            409 `BUSY` while another transform is made; 400 as
            `check_expression` tells, or ``Could not make the column:
            <polars' message>``; 409 `CANCELLED` after a cancel; 500 when
            the child failed.
        """

        async def plan() -> Plan:
            reads = await self._expression_problem(expr, name, making=True)
            current = self.current()
            return Plan(
                "expression",
                {"name": name, "expr": expr},
                tuple(reads),
                lambda path: ExpressionWriteTask(self._files, current, expr, name, path).to_dict(),
                lambda _: Made((name,)),
            )

        return await self._make(plan)

    async def create_replace(self, column: str, expr: str) -> dict:
        """Replace a column's values by an expression's, keeping its name and place (``POST /api/transforms/replace``).

        The expression is checked again, then its values written over every
        row in a child of the ``transform`` pool (`_make`), as polars'
        ``with_columns`` gives them. The column may be one of the files' or
        one a transform added or replaced; the table, and every later
        transform, then read the values written. A cancel, or an expression
        that fails on a value, leaves no file and no transform.

        Returns
        -------
        dict
            ``{"id", "columns": [<column>]}``.

        Raises
        ------
        TransformError
            As `create_expression`; 400 ``Column not found: <column>``.
        """

        async def plan() -> Plan:
            reads = await self._expression_problem(expr, None, making=True, column=column)
            current = self.current()
            return Plan(
                "replace",
                {"column": column, "expr": expr},
                tuple(dict.fromkeys([column, *reads])),
                lambda path: ExpressionWriteTask(self._files, current, expr, column, path, replace=True).to_dict(),
                lambda _: Made((column,)),
                readable=column not in self._unreadable(),
            )

        return await self._make(plan)

    async def _duplicate_plan(self, columns: list[str], labels: list[str] | None, name: str | None) -> Plan:
        """Check a flag of duplicates and return what it makes.

        In turn: the columns, the values, another flag of the same
        definition, the name, and the rows (`ddviewer.server.duplicates`).

        Raises
        ------
        TransformError
            400 with what is wrong.
        """
        taken, readable = await self._columns()
        try:
            subset = duplicates.check_columns(columns, taken, readable)
            pair = duplicates.check_labels(labels)
            duplicates.check_new(subset, pair, self._list)
            named = duplicates.flag_name(name, taken)
            problem = name_problem(named, taken)
            if problem is not None:
                raise ValueError(problem)
            duplicates.check_rows((await self._info())["total_rows"])
        except ValueError as error:
            raise TransformError(400, str(error)) from error
        current = self.current()
        return Plan(
            "duplicate",
            {"name": named, "subset": list(subset), "labels": list(pair)},
            subset,
            lambda path: DuplicateWriteTask(self._files, current, subset, pair, named, path).to_dict(),
            lambda _: Made((named,)),
        )

    async def create_duplicate(self, columns: list[str], labels: list[str] | None, name: str | None) -> dict:
        """Add a flag of duplicates after the table's columns (``POST /api/transforms/duplicate``).

        Its values are written over every row in a child of the
        ``transform`` pool (`_make`), which keeps its intermediate files in
        the file's working folder. A cancel, or a flag that cannot be made,
        leaves no file, no working folder and no transform.

        Parameters
        ----------
        columns : list of str
            The columns chosen.
        labels : list of str or None
            The values of the rows duplicated and of the others, as sent;
            None for ``duplicated`` and ``unique``.
        name : str or None
            The column's name, as sent; None or blank for the first free
            one of ``duplicated``, ``duplicated_2``, ...

        Returns
        -------
        dict
            ``{"id", "columns": [<name>]}``.

        Raises
        ------
        TransformError
            409 `BUSY` while another transform is made; 400 as
            `_duplicate_plan` tells, or ``Could not make the flag of
            duplicates: <the message>``; 409 `CANCELLED` after a cancel;
            500 when the child failed.
        """
        return await self._make(lambda: self._duplicate_plan(columns, labels, name))

    async def load_join_source(self, path: str) -> dict:
        """Read the joined table of a path in a child of the ``transform`` pool, and keep it for the next join (``POST /api/transforms/join/source``).

        The path is read as the Viewer opens one (`ddviewer.shared.dataset`).
        A path refused, or files that cannot be read, leave no joined table.

        Returns
        -------
        dict
            ``{"path", "rows", "columns": [{"name", "type"}]}``.

        Raises
        ------
        TransformError
            409 `BUSY` while a transform is made; 400 ``"<path>" was not
            found.``, ``No .parquet files in "<path>" or its subfolders.``,
            or ``Could not read the joined table: <the message>``; 409
            `CANCELLED` when a newer task of the pool killed the reading;
            500 when the child failed.
        """
        if self._making:
            raise TransformError(409, BUSY)
        # A blank path would name the current folder.
        problem = open_problem(path) if path.strip() else f'"{path}" was not found.'
        if problem is not None:
            self._source = None
            raise TransformError(400, problem)
        files = tuple(dataset_files(path))
        try:
            read = await self._run(JoinSourceTask(files, str(self._cache_dir)).to_dict())
        except TransformError as error:
            if error.status != 409:
                self._source = None
            raise
        self._source = JoinSource(path, files, read["rows"], tuple(read["columns"]))
        return self._source.told()

    async def _join_plan(self, kind: str, keys: list[dict]) -> Plan:
        """Check a join and return what it makes.

        In turn: the kind and its keys, another join, the joined table, the
        keys' columns, and the rows of a join by rows
        (`ddviewer.server.join`).

        Raises
        ------
        TransformError
            400 with what is wrong; 409 `join.NO_SOURCE` before a joined
            table is read.
        """
        source = self._source
        try:
            join.check_kind(kind, keys, self._list)
            if source is None:
                raise TransformError(409, join.NO_SOURCE)
            info = await self._info()
            taken = tuple(c["name"] for c in info["columns"])
            # A column of the files replaced is still one of the files.
            added = {c for t in self._list if t.kind != "replace" for c in t.columns}
            join.check_keys(keys, [c for c in taken if c not in added], [c["name"] for c in source.columns])
            if kind == "rows":
                join.check_rows(info["total_rows"], source.rows)
        except ValueError as error:
            raise TransformError(400, str(error)) from error
        pairs = tuple({"left": k["left"], "right": k["right"]} for k in keys)
        current = self.current()

        def made(answer: dict) -> Made:
            names = answer["names"]
            told = {"rows": info["total_rows"], "matched": answer["matched"], "skipped": answer["skipped"]}
            return Made(tuple(names), JoinedFiles(source.files, names) if kind == "rows" else None, told)

        return Plan(
            "join",
            {"path": source.path, "by": kind, "keys": [dict(p) for p in pairs]},
            tuple(p["left"] for p in pairs),
            lambda path: JoinTask(self._files, current, kind, pairs, source.files, source.rows, taken, path).to_dict(),
            made,
            readable=True,
            sources=source.files,
        )

    async def create_join(self, kind: str, keys: list[dict]) -> dict:
        """Join the joined table read last to the table, after its columns (``POST /api/transforms/join``).

        A join by keys writes ``_joined`` and the columns added in a child
        of the ``transform`` pool (`_make`), which keeps its intermediate
        files in the file's working folder; a join by rows writes no file.
        A refusal, a cancel or a child that fails leaves no file, no working
        folder and no transform.

        Parameters
        ----------
        kind : str
            ``"key"`` or ``"rows"``.
        keys : list of dict
            The pairs ``{"left", "right"}`` of a join by keys.

        Returns
        -------
        dict
            ``{"id", "columns", "rows", "matched", "skipped"}``: the columns
            added, the table's rows, those a row of the joined table
            matched, and the columns of the joined table not added for
            holding the same values as the table's named alike.

        Raises
        ------
        TransformError
            409 `BUSY` while another transform is made; 400 or 409 as
            `_join_plan` tells; 400 with the child's refusal, or ``Could not
            join: <the message>``; 409 `CANCELLED` after a cancel; 500 when
            the child failed.
        """
        return await self._make(lambda: self._join_plan(kind, keys))

    async def save(self, path: str, overwrite: bool) -> dict:
        """Write the table, every row and column in its order, to a Parquet file (``POST /api/transforms/save``).

        The child of the ``transform`` pool writes the temporary name
        (`ddviewer.server.save.temporary_file`), then this server renames it
        to `path` (`ddviewer.server.save.move_into`). A cancel or a failure
        removes the temporary file and leaves the file that was at `path`;
        without `overwrite`, so does a file made at `path` meanwhile.

        Parameters
        ----------
        path : str
            Absolute path of the file to write, as sent.
        overwrite : bool
            Whether a file at `path` may be replaced.

        Returns
        -------
        dict
            ``{"path", "rows", "columns"}``: the file written and its rows
            and columns.

        Raises
        ------
        TransformError
            409 `BUSY` while a transform is made or saved; 400 as
            `ddviewer.server.save.check_target` tells; 409 `EXISTS` when a
            file is at `path` and `overwrite` is false, before or after the
            file is written; 400 ``Could not
            save: <the message>``; 409 `CANCELLED` after a cancel; 500 when
            the child failed.
        """
        if self._making:
            raise TransformError(409, BUSY)
        try:
            save.check_target(path, read_files(self._files, self._list))
        except ValueError as error:
            raise TransformError(400, str(error)) from error
        if not overwrite and os.path.isfile(path):
            raise TransformError(409, EXISTS)
        temporary = save.temporary_file(path)
        self._making, self._cancelled = True, False
        try:
            written = await self._run(SaveTask(self._files, self.current(), str(temporary)).to_dict())
            # A cancel that came while the task was handed to the pool
            # killed nothing: the file written is dropped.
            if self._cancelled:
                raise TransformError(409, CANCELLED)
            try:
                save.move_into(temporary, path, overwrite)
            except FileExistsError as error:
                # Another save made the file while this one was written.
                if os.path.isfile(path):
                    raise TransformError(409, EXISTS) from error
                raise TransformError(400, f"Could not save: {error}") from error
            except OSError as error:
                raise TransformError(400, f"Could not save: {error}") from error
        finally:
            self._making = False
            # A cancel kills the child before it could remove its file.
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)
        return {"path": path, "rows": written["rows"], "columns": written["columns"]}

    async def cancel(self) -> None:
        """Kill the transform being made or the save, if any (``POST /api/transforms/cancel``); its request is refused with 409 `CANCELLED`.

        The request is refused even when its task was not running yet (still
        being handed to the pool) or ended before the kill: the column it
        made is then removed.
        """
        if self._making:
            self._cancelled = True
            await self._broker.cancel_pool("transform")

    def remove(self, transform_id: int) -> None:
        """Remove a transform and its file (``DELETE /api/transforms/{id}``).

        A file that cannot be removed (a child reading it) is left: the
        process's cache folder goes when the window closes.

        Raises
        ------
        TransformError
            409 `BUSY` while a transform is made; 404 for an id not in the
            list; 409 ``"<column>" reads "<its column>". Remove it first.``
            while a later transform reads its columns, or ``"<its column>"
            is transformed later. Remove that first.`` while a later
            replacement replaces one.
        """
        if self._making:
            raise TransformError(409, BUSY)
        found = next((t for t in self._list if t.id == transform_id), None)
        if found is None:
            raise TransformError(404, f"Transform {transform_id} was not found.")
        # Only a later transform read the columns as `found` made them: an
        # earlier one read them before (the values a replacement replaced).
        for other in self._list[self._list.index(found) + 1 :]:
            read = [c for c in other.reads if c in found.columns]
            if not read:
                continue
            if other.columns[0] == read[0]:
                raise TransformError(409, f'"{read[0]}" is transformed later. Remove that first.')
            raise TransformError(409, f'"{other.columns[0]}" reads "{read[0]}". Remove it first.')
        self._list.remove(found)
        if found.file is not None:
            with contextlib.suppress(OSError):
                Path(found.file).unlink(missing_ok=True)
        self._changed()
