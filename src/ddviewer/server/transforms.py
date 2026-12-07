"""The transforms of the Viewer's table: their list, making a column by expression or a flag of duplicates, and removing one.

The UI server keeps the list for the life of the process, in the order made
(`ddviewer.shared.transforms.Transform`); each table task carries it, so
that the children read the table with the transforms' columns. A transform
runs in the ``transform`` pool, one at a time: submitting a task to a pool
kills the task running in it, so a request to make or remove a transform,
or to check an expression, while one is made is refused with 409
`BUSY`. A check killed by a newer check (or by a transform made) is
refused with 409 `CANCELLED`; the page uses the answer of its latest check
only.

A transform reads the columns of the files and the columns of the readable
transforms. A column by expression and a flag of duplicates are not
readable, so that a transform depends on another one step at most (as
ddviz's flags by expression do not read the flag columns). The checks of a
flag of duplicates are in `ddviewer.server.duplicates`.
"""

from __future__ import annotations

import contextlib
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from ddcommon.shared.flagexpr import ExpressionError, Position, check_expression
from ddviewer.server import duplicates
from ddviewer.server.broker import TableBroker
from ddviewer.shared.tasks import (
    DuplicateWriteTask,
    ExpressionCheckTask,
    ExpressionWriteTask,
)
from ddviewer.shared.transforms import (
    Kind,
    Transform,
    partial_file,
    transform_file,
    work_folder,
)

#: The refusal of a transform while another one is made.
BUSY = "Another transform is running."
#: The refusal of a transform or a check that was cancelled.
CANCELLED = "cancelled"


@dataclass(frozen=True)
class Plan:
    """What a request checked makes (`Transforms._make`).

    Parameters
    ----------
    kind : str
        The transform's kind.
    definition : dict
        What made it, as the page wrote it.
    columns : tuple of str
        The columns it adds.
    reads : tuple of str
        The columns of the table it reads.
    task : callable
        Returns the task that writes its columns to a file (an absolute
        path), as JSON.
    """

    kind: Kind
    definition: dict
    columns: tuple[str, ...]
    reads: tuple[str, ...]
    task: Callable[[str], dict]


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

    def current(self) -> tuple[Transform, ...]:
        """Return the transforms, in the order made."""
        return tuple(self._list)

    def listed(self) -> list[dict]:
        """Return the transforms as ``GET /api/transforms`` lists them (`Transform.listed`)."""
        return [t.listed() for t in self._list]

    async def _columns(self) -> tuple[list[str], set[str]]:
        """Return the table's columns, and those a transform may read."""
        taken = [c["name"] for c in (await self._info())["columns"]]
        unreadable = {c for t in self._list if not t.readable for c in t.columns}
        return taken, {c for c in taken if c not in unreadable}

    async def readable_columns(self) -> list[str]:
        """Return the columns a transform may read, in the table's order (``GET /api/transforms/columns``)."""
        taken, readable = await self._columns()
        return [c for c in taken if c in readable]

    async def _expression_problem(self, expr: str, name: str, *, making: bool) -> list[str]:
        """Check a column by expression and return the columns it reads.

        In turn: the text (`check_expression`), the columns it reads, the
        name (`name_problem`), and the types, in a child of the
        ``transform`` pool (`ExpressionCheckTask`).

        Parameters
        ----------
        expr, name : str
            The expression and the column's name, as written.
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
        for column in checked.columns:
            if column in readable:
                continue
            start, end = (_place(p) for p in checked.places[column])
            if column in taken:
                message = f'"{column}" is a column added by an expression or a flag of duplicates and cannot be read.'
            else:
                message = f"Column not found: {column}"
            raise TransformError(400, message, start, end)
        problem = name_problem(name, taken)
        if problem is not None:
            raise TransformError(400, problem)
        if self._making and not making:
            raise TransformError(409, BUSY)
        await self._run(ExpressionCheckTask(self._files, self.current(), expr).to_dict())
        return checked.columns

    async def _run(self, task: dict) -> None:
        """Run a task in the ``transform`` pool.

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
        if self._making:
            raise TransformError(409, BUSY)
        try:
            await self._expression_problem(expr, name, making=False)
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
            ``{"id", "columns"}``: the transform's id and its columns.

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
                await self._run(made.task(str(path)))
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
        transform = Transform(transform_id, made.kind, made.definition, made.columns, made.reads, str(path))
        self._list.append(transform)
        self._changed()
        return {"id": transform_id, "columns": list(made.columns)}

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
                (name,),
                tuple(reads),
                lambda path: ExpressionWriteTask(self._files, current, expr, name, path).to_dict(),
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
            (named,),
            subset,
            lambda path: DuplicateWriteTask(self._files, current, subset, pair, named, path).to_dict(),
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

    async def cancel(self) -> None:
        """Kill the transform being made, if any (``POST /api/transforms/cancel``); its request is refused with 409 `CANCELLED`.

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
            while another transform reads its columns.
        """
        if self._making:
            raise TransformError(409, BUSY)
        found = next((t for t in self._list if t.id == transform_id), None)
        if found is None:
            raise TransformError(404, f"Transform {transform_id} was not found.")
        for other in self._list:
            read = [c for c in other.reads if c in found.columns]
            if other is not found and read:
                raise TransformError(409, f'"{other.columns[0]}" reads "{read[0]}". Remove it first.')
        self._list.remove(found)
        with contextlib.suppress(OSError):
            Path(found.file).unlink(missing_ok=True)
        self._changed()
