"""The flag columns of the input: what defines one, the checks of a new one and its name (Issue #387, #403, #404, #464, #538, #680).

A flag column cuts a column of the input (or one a join added) by one
condition (`ddviz.shared.flags`): a numeric or temporal column by a
threshold or a range, a categorical one by a value or keywords. Its values
and its name are those given, or by default the condition's
(`flag_texts`) and the first free one of ``<column>_<op>_<v>``, ``..._2``,
``..._3`` among every column, as a join names the columns it adds
(`ddviz.shared.names.free_name`). A flag by expression is one polars
expression over columns of the input, named apart from it
(`ddviz.shared.flagexpr`). A flag of the selected rows holds a value for
the rows a selection picked and another for the others; painted again
under its name, the rows the selection then picks take a new value. Each
step keeps the flags it read as they were then, so that its rows are
picked again alike once they changed or were removed (Issue #464). A flag
of duplicates holds a value for the rows whose values of the columns chosen
another row of the whole input holds, and another for the others (Issue
#538). A flag of a card of the local filter holds a value for the rows the
card's condition keeps, and another for the others (Issue #680).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, replace
from typing import ClassVar

from fastapi import HTTPException

from ddviz.server.plan import parse_filters
from ddviz.shared.flagexpr import ExpressionError, check_expression, close_name
from ddviz.shared.flags import (
    NUMBER_OPS,
    OPS,
    RANGE_OP,
    TEXT_OPS,
    definition_text,
    filter_flag_name,
    filter_text,
    flag_name,
    flag_texts,
)
from ddviz.shared.keywords import keywords
from ddviz.shared.names import free_name
from ddviz.shared.scatter import (
    PSEUDO_COLUMNS,
    ExpressionFilter,
    Filter,
    LocalFilter,
    ScatterSpec,
)

# The start of the refusal of a flag whose definition another has, by
# condition and by expression: the page takes a flag of a file of the
# drawing settings so refused as made (`createFlags` of flagdialog.js).
SAME_FLAG = "The same flag already exists: "
SAME_EXPRESSION = "A flag column of the same expression already exists: "
# The default name of a flag of the selected rows, and its default values:
# those of the rows a step picks, and of the others (Issue #464).
SELECTION_NAME = "selection"
SELECTION_LABELS = ("selected", "unselected")
# The default name of a flag of duplicates, and its default values: those
# of the rows duplicated, and of the others (Issue #538).
DUPLICATE_NAME = "duplicated"
DUPLICATE_LABELS = ("duplicated", "unique")
# The default values of a flag of a card of the local filter: those of the
# rows its condition keeps, and of the others (Issue #680).
FILTER_LABELS = ("True", "False")
# The most rows a flag of duplicates is made over: polars numbers the rows
# in 32 bits (`polars-runtime-32`), and may panic beyond.
MAX_ROWS = 2**32 - 1


def _string_type() -> dict:
    """Return the type the schema gives a flag column whose values are strings: ``{"dtype": "String", "numeric": False, "temporal": None}``."""
    return {"dtype": "String", "numeric": False, "temporal": None}

@dataclass(frozen=True)
class Flag:
    """A flag column, as ``POST /api/flags`` made it.

    Attributes
    ----------
    column : str
        The column it cuts.
    op : str
        The operator (`ddviz.shared.flags.OPS`).
    value : float or tuple of float or str
        The threshold (finite), the range ``(lo, hi)`` or the text; a
        temporal column's as its number.
    labels : tuple of str
        The value of the rows the condition holds of, then that of the
        others.
    name : str
        Its name.
    """

    column: str
    op: str
    value: float | tuple[float, float] | str
    labels: tuple[str, str]
    name: str
    #: Whether no row of it is null: the rows of a null value of its column are.
    every_row: ClassVar[bool] = False

    @property
    def columns(self) -> tuple[str, ...]:
        """Return the columns it reads: the one it cuts."""
        return (self.column,)

    def same(self, other: AnyFlag) -> bool:
        """Return whether `other` has its definition: the column, the condition as written (`definition_text`) and the values."""
        return isinstance(other, Flag) and (self.column, definition_text(self.op, self.value), self.labels) == (
            other.column,
            definition_text(other.op, other.value),
            other.labels,
        )

    def definition(self) -> dict:
        """Return ``{"kind": "condition", "column", "op", "value", "labels"}``, a range and the values as lists."""
        value = list(self.value) if isinstance(self.value, tuple) else self.value
        return {"kind": "condition", "column": self.column, "op": self.op, "value": value, "labels": list(self.labels)}

    def listed(self) -> dict:
        """Return what ``/api/columns`` tells of it: its definition."""
        return self.definition()

    def schema_type(self) -> dict:
        """Return the type the schema gives it (`_string_type`)."""
        return _string_type()


@dataclass(frozen=True)
class ExpressionFlag:
    """A flag column by expression, as ``POST /api/flags/expression`` made it (Issue #404).

    Attributes
    ----------
    expr : str
        The expression as written (`ddviz.shared.flagexpr`).
    columns : tuple of str
        The columns it reads, in the order first written.
    name : str
        Its name, written apart from the expression.
    dtype, numeric, temporal
        The type of its values as the schema lists it, as the check of its
        types found it (`typed`; ``String``, False and None until then):
        a number or temporal result keeps its type, any other is a string
        (`ddviz.compute.flagexpr.kept_type`, Issue #534).
    """

    expr: str
    columns: tuple[str, ...]
    name: str
    dtype: str = "String"
    numeric: bool = False
    temporal: str | None = None
    #: Whether no row of it is null: the rows the expression gives null are.
    every_row: ClassVar[bool] = False

    def same(self, other: AnyFlag) -> bool:
        """Return whether `other` is a flag of the same expression, white space at either end aside."""
        return isinstance(other, ExpressionFlag) and other.expr.strip() == self.expr.strip()

    def definition(self) -> dict:
        """Return ``{"kind": "expression", "expr"}``."""
        return {"kind": "expression", "expr": self.expr}

    def listed(self) -> dict:
        """Return what ``/api/columns`` tells of it: its definition."""
        return self.definition()

    def schema_type(self) -> dict:
        """Return the type the schema gives it: that of its values, ``{"dtype", "numeric", "temporal"}`` (Issue #534)."""
        return {"dtype": self.dtype, "numeric": self.numeric, "temporal": self.temporal}

    def typed(self, found: dict) -> ExpressionFlag:
        """Return the flag with the type of its values the check of its types answered (``{"dtype", "numeric", "temporal"}``)."""
        return replace(self, dtype=found["dtype"], numeric=found["numeric"], temporal=found["temporal"])


@dataclass(frozen=True)
class SelectionStep:
    """A painting of a flag of the selected rows: the rows a selection picked, given a value (Issue #464).

    Attributes
    ----------
    label : str
        The value of the rows it picked.
    spec : dict
        The spec of the selection layer (`ddviz.shared.scatter.ScatterSpec.to_dict`)
        as JSON, ``files`` the names of the columns it reads: a path of the
        cache would not hold in another run.
    keys : dict of str to str
        What named the parts of each of those columns besides its name when
        it was painted (`ddviz.server.source.Source._key`), but the flag
        itself (as the steps before left it) and the columns no files hold.
    refs : dict of str to Flag, ExpressionFlag or SelectionFlag
        Each flag column it read, but the flag itself, as it was when it
        was painted: its parts are written again from it once the column
        changed (another flag of the selected rows painted over) or was
        removed.
    """

    label: str
    spec: dict
    keys: dict[str, str]
    refs: dict[str, AnyFlag]

    @property
    def columns(self) -> list[str]:
        """Return the columns it reads that files hold, in order: the flag itself, read by a later step, among them."""
        return [c for c in self.spec["files"] if c not in PSEUDO_COLUMNS]


@dataclass(frozen=True)
class SelectionFlag:
    """A flag of the selected rows, as ``POST /api/flags/selection`` made and painted it (Issue #464).

    Attributes
    ----------
    name : str
        Its name.
    base : str
        The value of the rows no step picked.
    steps : tuple of SelectionStep
        Its paintings in order: a row holds the value of the last that
        picked it.
    """

    name: str
    base: str
    steps: tuple[SelectionStep, ...]
    #: Whether no row of it is null: a row no step picked holds `base`.
    every_row: ClassVar[bool] = True

    def same(self, other: AnyFlag) -> bool:
        """Return whether `other` is a flag of the selected rows of the same base value and steps (values, specs and the keys of the columns read)."""
        return isinstance(other, SelectionFlag) and (self.base, self._painted()) == (other.base, other._painted())

    def _painted(self) -> list[tuple[str, dict, dict[str, str]]]:
        """Return the value, the spec and the keys of the columns read of each step."""
        return [(step.label, step.spec, step.keys) for step in self.steps]

    def definition(self) -> dict:
        """Return ``{"kind": "selection", "base", "steps": [{"label", "spec", "refs"}]}``, ``refs`` the definition of each flag a step read by name."""
        steps = [
            {"label": s.label, "spec": s.spec, "refs": {c: f.definition() for c, f in s.refs.items()}} for s in self.steps
        ]
        return {"kind": "selection", "base": self.base, "steps": steps}

    def before(self, count: int) -> SelectionFlag:
        """Return the flag as its first `count` steps left it."""
        return SelectionFlag(self.name, self.base, self.steps[:count])

    def listed(self) -> dict:
        """Return what ``/api/columns`` tells of it: ``{"kind": "selection", "base", "labels"}``, the value of each step (no spec)."""
        return {"kind": "selection", "base": self.base, "labels": [s.label for s in self.steps]}

    def schema_type(self) -> dict:
        """Return the type the schema gives it (`_string_type`)."""
        return _string_type()

    def painted(self, step: SelectionStep) -> SelectionFlag:
        """Return the flag painted over by `step`."""
        return SelectionFlag(self.name, self.base, (*self.steps, step))


@dataclass(frozen=True)
class DuplicateFlag:
    """A flag of duplicates, as ``POST /api/flags/duplicate`` made it (Issue #538).

    Attributes
    ----------
    columns : tuple of str
        The columns chosen, in the order chosen.
    labels : tuple of str
        The value of the rows whose values of `columns` another row holds,
        then that of the others.
    name : str
        Its name.
    """

    columns: tuple[str, ...]
    labels: tuple[str, str]
    name: str
    #: Whether no row of it is null: every row holds one of its values.
    every_row: ClassVar[bool] = True

    def same(self, other: AnyFlag) -> bool:
        """Return whether `other` is a flag of duplicates of the same columns, in any order, and the same values."""
        return isinstance(other, DuplicateFlag) and (set(self.columns), self.labels) == (
            set(other.columns),
            other.labels,
        )

    def definition(self) -> dict:
        """Return ``{"kind": "duplicate", "columns", "labels"}``."""
        return {"kind": "duplicate", "columns": list(self.columns), "labels": list(self.labels)}

    def listed(self) -> dict:
        """Return what ``/api/columns`` tells of it: its definition."""
        return self.definition()

    def schema_type(self) -> dict:
        """Return the type the schema gives it (`_string_type`)."""
        return _string_type()


def filter_body(condition: LocalFilter) -> dict:
    """Return a condition of the local filter as the page sends it (`ddviz.server.plan.parse_filters`).

    ``{"expr"}``; ``{"column", "range" | "contains" | "levels"}`` with
    ``"nulls": true`` when the missing rows pass too; ``{"column", "nulls"}``
    without a condition on the values.
    """
    if isinstance(condition, ExpressionFilter):
        return {"expr": condition.expr}
    body: dict = {"column": condition.column}
    if condition.range is not None:
        body["range"] = list(condition.range)
    elif condition.contains is not None:
        body["contains"] = condition.contains
    elif condition.levels:
        body["levels"] = list(condition.levels)
    else:
        return {**body, "nulls": condition.nulls}
    return {**body, "nulls": True} if condition.nulls else body


@dataclass(frozen=True)
class FilterFlag:
    """A flag of a card of the local filter, as ``POST /api/flags/filter`` made it (Issue #680).

    Attributes
    ----------
    name : str
        Its name.
    condition : Filter or ExpressionFilter
        The card's condition when it was made: the flag does not follow
        the card.
    labels : tuple of str
        The value of the rows the condition keeps, then that of the others.
    temporal : str or None
        The kind of the column of a condition on a temporal column, which
        writes the ends of its range (`ddviz.shared.flags.filter_flag_name`);
        None for another.
    """

    name: str
    condition: Filter | ExpressionFilter
    labels: tuple[str, str]
    temporal: str | None = None
    #: Whether no row of it is null: a row the condition does not keep holds the second value.
    every_row: ClassVar[bool] = True

    @property
    def columns(self) -> tuple[str, ...]:
        """Return the columns of the data its condition reads."""
        return tuple(self.condition.columns)

    def body(self) -> dict:
        """Return its condition as the page sends it (`filter_body`)."""
        return filter_body(self.condition)

    def same(self, other: AnyFlag) -> bool:
        """Return whether `other` is a flag of a card of the same condition (the levels as a set, `filter_text`) and values."""
        return isinstance(other, FilterFlag) and (filter_text(self.body()), self.labels) == (
            filter_text(other.body()),
            other.labels,
        )

    def definition(self) -> dict:
        """Return ``{"kind": "filter", "filter", "labels"}``."""
        return {"kind": "filter", "filter": self.body(), "labels": list(self.labels)}

    def listed(self) -> dict:
        """Return what ``/api/columns`` tells of it: its definition and ``temporal``, which the title of its mark writes a range with."""
        return {**self.definition(), "temporal": self.temporal}

    def schema_type(self) -> dict:
        """Return the type the schema gives it (`_string_type`): `temporal` is the kind of the column of its condition, not of its values."""
        return _string_type()


#: A flag column of any kind.
type AnyFlag = Flag | ExpressionFlag | SelectionFlag | DuplicateFlag | FilterFlag


def step_spec(spec: ScatterSpec) -> dict:
    """Return the spec of a step: ``ScatterSpec.to_dict`` as JSON, ``files`` the names of its columns."""
    return json.loads(json.dumps({**spec.to_dict(), "files": list(spec.files)}))


def read_step_spec(raw: dict) -> dict:
    """Return the spec of a step a file of the drawing settings holds, read as a spec and written again (`step_spec`).

    Raises
    ------
    fastapi.HTTPException
        400 ``Cannot read the definition of the selection flag: <reason>`` for one that is
        no spec.
    """
    try:
        names = raw["files"]
        if not isinstance(names, list) or not all(isinstance(c, str) for c in names):
            raise ValueError("files must be a list of column names")
        spec = ScatterSpec.from_dict({**raw, "files": {c: [] for c in names}})
        if spec.selection is None or spec.view is None:
            raise ValueError("no selection")
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(400, f"Cannot read the definition of the selection flag: {error}") from error
    return step_spec(spec)


def read_definition(
    name: str, definition: dict, schema: dict[str, dict]
) -> Flag | ExpressionFlag | DuplicateFlag | FilterFlag:
    """Return the flag by condition, by expression, of duplicates or of a card of the local filter `name` of a definition a step of a flag of the selected rows holds (`Flag.definition`, `ExpressionFlag.definition`, `DuplicateFlag.definition`, `FilterFlag.definition`).

    Its column (by condition) is checked as a new flag's; the columns and the
    types of an expression, and the columns of a flag of duplicates or of a
    card, by `ddviz.server.source.Source._restored_read`, which gives an
    expression the type of its values.

    Raises
    ------
    fastapi.HTTPException
        400 as `check_condition`, `check_labels` and
        `ddviz.server.plan.parse_filters` refuse, and for an expression
        `ddviz.shared.flagexpr.check_expression` refuses.
    KeyError, TypeError
        For a definition of the wrong shape.
    """
    if definition["kind"] == "expression":
        try:
            checked = check_expression(definition["expr"])
        except ExpressionError as error:
            raise HTTPException(400, str(error)) from error
        return ExpressionFlag(definition["expr"], tuple(checked.columns), name)
    if definition["kind"] == "duplicate":
        return _read_duplicate(name, definition)
    if definition["kind"] == "filter":
        return _read_filter(name, definition, schema)
    if definition["kind"] != "condition":
        raise TypeError(f"unknown kind: {definition['kind']}")
    column, op = definition["column"], definition["op"]
    value, _ = check_condition(column, op, definition["value"], schema)
    if definition["labels"] is None:
        raise TypeError("labels must be two strings")
    return Flag(column, op, value, check_labels(definition["labels"], ("", "")), name)


def _read_duplicate(name: str, definition: dict) -> DuplicateFlag:
    """Return the flag of duplicates `name` of a definition (`DuplicateFlag.definition`), its values checked as a new flag's.

    Raises
    ------
    fastapi.HTTPException
        400 as `check_labels` refuses.
    TypeError
        For columns that are not a list of strings, not empty, each once.
    """
    columns = definition["columns"]
    if not isinstance(columns, list) or not columns or not all(isinstance(c, str) for c in columns):
        raise TypeError("columns must be a list of column names")
    if len(set(columns)) != len(columns):
        raise TypeError("columns must name each column once")
    if definition["labels"] is None:
        raise TypeError("labels must be two strings")
    return DuplicateFlag(tuple(columns), check_labels(definition["labels"], ("", "")), name)


def _read_filter(name: str, definition: dict, schema: dict[str, dict]) -> FilterFlag:
    """Return the flag of a card of the local filter `name` of a definition (`FilterFlag.definition`), its condition and values checked as a new flag's; the flag columns it reads are refused by `ddviz.server.source.Source._restored_read`.

    Raises
    ------
    fastapi.HTTPException
        400 as `ddviz.server.plan.parse_filters` and `check_labels` refuse.
    TypeError
        For labels that are null.
    """
    if definition["labels"] is None:
        raise TypeError("labels must be two strings")
    condition = read_filter(definition["filter"], schema)
    labels = check_labels(definition["labels"], ("", ""))
    return FilterFlag(name, condition, labels, _filter_temporal(condition, schema))


def read_filter(raw: object, schema: dict[str, dict]) -> Filter | ExpressionFilter:
    """Return the condition of a card of the local filter as the page sent it, checked (`ddviz.server.plan.parse_filters`).

    Raises
    ------
    fastapi.HTTPException
        400 with what `parse_filters` refuses.
    """
    numeric = {c: found["numeric"] for c, found in schema.items()}
    try:
        [condition] = parse_filters([raw], numeric)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    return condition


def _filter_temporal(condition: Filter | ExpressionFilter, schema: dict[str, dict]) -> str | None:
    """Return the temporal kind of the column of a condition on one column, None for another or an expression."""
    return schema[condition.column]["temporal"] if isinstance(condition, Filter) else None


def flag_read_text(column: str) -> str:
    """Return what is told of an expression that reads the flag column `column`."""
    return f"Flag column {column} cannot be read in an expression. Write it with the original columns"


def new_filter_flag(
    condition: Filter | ExpressionFilter,
    labels: object,
    name: str | None,
    schema: dict[str, dict],
    flags: list[AnyFlag],
) -> FilterFlag:
    """Return a new flag of a card of the local filter named apart from every column, refusing one that cannot be made (Issue #680).

    Parameters
    ----------
    condition : Filter or ExpressionFilter
        The card's condition, checked (`read_filter`).
    labels : object
        The values as sent (`check_labels`); None for `FILTER_LABELS`.
    name : str or None
        The name as sent, kept white space included; None or blank for the
        first free one of its default (`ddviz.shared.flags.filter_flag_name`).
    schema : dict of str to dict
        Every column of the input by name, those of a join and the flags
        included (`ddviz.server.source.Source.schema`).
    flags : list
        The flags already made.

    Returns
    -------
    FilterFlag
        The flag.

    Raises
    ------
    fastapi.HTTPException
        400 for a condition on a flag column, an expression that reads one,
        as `check_labels` and the name refuse, and when a flag of a card of
        the same condition and values is there (`SAME_FLAG`).
    """
    for column in condition.columns:
        if schema[column]["flag"]:
            if isinstance(condition, ExpressionFilter):
                raise HTTPException(400, flag_read_text(column))
            raise HTTPException(400, f"Not for flag columns: {column}")
    temporal = _filter_temporal(condition, schema)
    flag = FilterFlag("", condition, check_labels(labels, FILTER_LABELS), temporal)
    for other in flags:
        if other.same(flag):
            raise HTTPException(400, f"{SAME_FLAG}{other.name}")
    return replace(flag, name=_column_name(name, filter_flag_name(flag.body(), temporal), set(schema)))


def check_label(label: str) -> str:
    """Return the value a step paints, without white space at either end.

    Raises
    ------
    fastapi.HTTPException
        400 for a blank one.
    """
    held = label.strip()
    if not held:
        raise HTTPException(400, "Enter the value labels")
    return held


def selection_flag_name(
    name: str | None, flags: list[AnyFlag], taken: list[str]
) -> tuple[str, SelectionFlag | None]:
    """Return the name of a flag of the selected rows to make or paint over, and the flag of that name to paint over.

    Parameters
    ----------
    name : str or None
        The name as sent, kept white space included; None or blank for the
        first free one of ``selection``, ``selection_2``, ...
    flags : list
        The flags already made.
    taken : list of str
        Every column of the input, those of a join and the flags included.

    Returns
    -------
    tuple
        The name, and the flag of the selected rows of that name (None for a
        new name).

    Raises
    ------
    fastapi.HTTPException
        400 for a name starting with NUL and one of a column but a flag of
        the selected rows.
    """
    if name is None or not name.strip():
        return free_name(SELECTION_NAME, SELECTION_NAME, set(taken)), None
    if name.startswith("\0"):
        raise HTTPException(400, f"Not a usable column name: {name}")
    painted = next((f for f in flags if f.name == name), None)
    if isinstance(painted, SelectionFlag):
        return name, painted
    if name in taken:
        raise HTTPException(400, f"Column name already exists: {name} (only a selection flag can be painted over)")
    return name, None


def _finite(value: object, refused: HTTPException) -> float:
    """Return a number sent as a float, refusing a bool, another type and a value that is not finite."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise refused
    try:
        number = float(value)
    except OverflowError as error:
        raise refused from error
    if not math.isfinite(number):
        raise refused
    return number


def _number_value(op: str, value: object) -> float | tuple[float, float]:
    """Return the threshold of a numeric or temporal column, or its range ``(lo, hi)`` with ``lo <= hi``."""
    if op != RANGE_OP:
        return _finite(value, HTTPException(400, "Make the value a finite number"))
    refused = HTTPException(400, "Make the range [lower, upper]")
    if not isinstance(value, list | tuple) or len(value) != 2:
        raise refused
    lo, hi = (_finite(v, refused) for v in value)
    if lo > hi:
        raise refused
    return lo, hi


def _text_value(op: str, value: object) -> str:
    """Return the text of a categorical column's condition: any string to compare with, or keywords to contain."""
    if op == "contains":
        if not isinstance(value, str) or not keywords(value):
            raise HTTPException(400, "Enter the text to contain")
    elif not isinstance(value, str):
        raise HTTPException(400, "Make the value a string")
    return value


def check_condition(
    column: str, op: str, value: object, schema: dict[str, dict]
) -> tuple[float | tuple[float, float] | str, str | None]:
    """Return the value of a new flag's condition and the kind of its column, refusing a condition that cannot be made.

    Parameters
    ----------
    column : str
        The column to cut.
    op : str
        The operator.
    value : object
        The threshold, the range or the text as sent.
    schema : dict of str to dict
        Every column of the input by name (`ddviz.server.source.Source.schema`).

    Returns
    -------
    tuple
        The value (`Flag.value`), and the column's temporal kind (None for
        a numeric or categorical one).

    Raises
    ------
    fastapi.HTTPException
        400 for a column the input lacks, a flag column, an unknown
        operator, one the column's kind does not take, and a value of the
        wrong shape.
    """
    found = schema.get(column)
    if found is None:
        raise HTTPException(400, f"Column not in the data: {column}")
    if found["flag"]:
        raise HTTPException(400, f"Not for flag columns: {column}")
    if op not in OPS:
        raise HTTPException(400, f"Unknown operator: {op}")
    if op not in (NUMBER_OPS if found["numeric"] else TEXT_OPS):
        raise HTTPException(400, f"Operator not for this column: {op}")
    if found["numeric"]:
        return _number_value(op, value), found["temporal"]
    return _text_value(op, value), None


def check_labels(labels: object, default: tuple[str, str]) -> tuple[str, str]:
    """Return the values of a new flag: those sent without white space at either end, or `default` for None.

    Raises
    ------
    fastapi.HTTPException
        400 for anything but two strings, an empty one, and two alike.
    """
    if labels is None:
        return default
    if not isinstance(labels, list | tuple) or len(labels) != 2 or not all(isinstance(t, str) for t in labels):
        raise HTTPException(400, "Make the value labels two strings")
    held, other = (check_label(t) for t in labels)
    if held == other:
        raise HTTPException(400, "Make the two value labels different")
    return held, other


def _column_name(name: str | None, default: str, taken: set[str]) -> str:
    """Return the name of a new flag: `name` as given, or the first free one of `default` when it is None or blank.

    A name is kept as given, white space included, so that a default name
    saved (``city_eq_Tokyo `` of the text ``Tokyo ``) and sent back by the
    file of the drawing settings names the flag alike.

    Raises
    ------
    fastapi.HTTPException
        400 for a name starting with NUL and one a column has.
    """
    if name is None or not name.strip():
        return free_name(default, default, taken)
    if name.startswith("\0"):
        raise HTTPException(400, f"Not a usable column name: {name}")
    if name in taken:
        raise HTTPException(400, f"Column name already exists: {name}")
    return name


def new_flag(
    condition: tuple[str, str, float | tuple[float, float] | str],
    temporal: str | None,
    labels: object,
    name: str | None,
    flags: list[Flag],
    taken: list[str],
) -> Flag:
    """Return a new flag named apart from every column, refusing one of the definition of another.

    Parameters
    ----------
    condition : tuple
        The column, the operator and the value, checked (`check_condition`).
    temporal : str or None
        The column's temporal kind.
    labels : object
        The values as sent (`check_labels`); None for the default.
    name : str or None
        The name as sent; None or blank for the default.
    flags : list of Flag
        The flags already made.
    taken : list of str
        Every column of the input, those of a join and the flags included.

    Returns
    -------
    Flag
        The flag.

    Raises
    ------
    fastapi.HTTPException
        400 when a flag of the same definition is there, and as
        `check_labels` and the name refuse.
    """
    column, op, value = condition
    chosen = check_labels(labels, flag_texts(op, value, temporal))
    flag = Flag(column, op, value, chosen, "")
    for other in flags:
        if other.same(flag):
            raise HTTPException(400, f"{SAME_FLAG}{other.name}")
    named = _column_name(name, flag_name(column, op, value, temporal), set(taken))
    return Flag(column, op, value, chosen, named)


def check_duplicate_columns(columns: list[str], schema: dict[str, dict]) -> None:
    """Refuse the columns of a new flag of duplicates that cannot make one.

    Raises
    ------
    fastapi.HTTPException
        400 for no column, a column given twice, a column the input lacks
        and a flag column.
    """
    if not columns:
        raise HTTPException(400, "Pick one or more columns")
    seen: set[str] = set()
    for column in columns:
        if column in seen:
            raise HTTPException(400, f"Column picked twice: {column}")
        seen.add(column)
        found = schema.get(column)
        if found is None:
            raise HTTPException(400, f"Column not in the data: {column}")
        if found["flag"]:
            raise HTTPException(400, f"Not for flag columns: {column}")


def new_duplicate_flag(
    columns: list[str],
    labels: object,
    name: str | None,
    schema: dict[str, dict],
    flags: list[AnyFlag],
) -> DuplicateFlag:
    """Return a new flag of duplicates named apart from every column, refusing one that cannot be made (Issue #538).

    Parameters
    ----------
    columns : list of str
        The columns chosen, in order (`check_duplicate_columns`).
    labels : object
        The values as sent (`check_labels`); None for `DUPLICATE_LABELS`.
    name : str or None
        The name as sent, kept white space included; None or blank for the
        first free one of ``duplicated``, ``duplicated_2``, ...
    schema : dict of str to dict
        Every column of the input by name, those of a join and the flags
        included (`ddviz.server.source.Source.schema`).
    flags : list
        The flags already made.

    Returns
    -------
    DuplicateFlag
        The flag.

    Raises
    ------
    fastapi.HTTPException
        400 as `check_duplicate_columns`, `check_labels` and the name
        refuse, and when a flag of duplicates of the same columns and
        values is there (`SAME_FLAG`).
    """
    check_duplicate_columns(columns, schema)
    flag = DuplicateFlag(tuple(columns), check_labels(labels, DUPLICATE_LABELS), "")
    for other in flags:
        if other.same(flag):
            raise HTTPException(400, f"{SAME_FLAG}{other.name}")
    return replace(flag, name=_column_name(name, DUPLICATE_NAME, set(schema)))


def check_duplicate_rows(rows: int) -> None:
    """Refuse a flag of duplicates over more rows than `MAX_ROWS`.

    Raises
    ------
    fastapi.HTTPException
        400 ``A duplicate flag takes at most 4,294,967,295 rows (<rows> rows)``.
    """
    if rows > MAX_ROWS:
        raise HTTPException(400, f"A duplicate flag takes at most {MAX_ROWS:,} rows ({rows:,} rows)")


def read_expression_flag(
    expr: str, name: str, schema: dict[str, dict], flags: list[AnyFlag], taken: list[str]
) -> ExpressionFlag:
    """Return a new flag by expression, refusing an expression or a name that cannot make one; its types are not checked here.

    Parameters
    ----------
    expr : str
        The expression as written.
    name : str
        The name as written, kept white space included.
    schema : dict of str to dict
        Every column of the input by name (`ddviz.server.source.Source.schema`).
    flags : list
        The flags already made.
    taken : list of str
        Every column of the input, those of a join and the flags included.

    Returns
    -------
    ExpressionFlag
        The flag.

    Raises
    ------
    ddviz.shared.flagexpr.ExpressionError
        As `check_expression` refuses; for a column the input lacks or a
        flag column it reads (at its ``pl.col``), an expression of another
        flag, and a name blank, starting with NUL or taken (no place: the
        name is not in the expression).
    """
    checked = check_expression(expr)
    for column in checked.columns:
        found = schema.get(column)
        if found is None:
            raise ExpressionError(_missing(column, schema), *checked.places[column])
        if found["flag"]:
            raise ExpressionError(flag_read_text(column), *checked.places[column])
    flag = ExpressionFlag(expr, tuple(checked.columns), name)
    for other in flags:
        if other.same(flag):
            raise ExpressionError(f"{SAME_EXPRESSION}{other.name}")
    if not flag.name.strip():
        raise ExpressionError("Write a column name in Name")
    if flag.name.startswith("\0"):
        raise ExpressionError(f"This name cannot be a column name: {flag.name}")
    if flag.name in taken:
        raise ExpressionError(f"Column name {flag.name} already exists. Write another name in Name")
    return flag


def _missing(column: str, schema: dict[str, dict]) -> str:
    """Return what is told of a column an expression reads that the input lacks, with the column of the input (no flag) it may mean."""
    meant = close_name(column, (c for c, found in schema.items() if not found["flag"]))
    return f"Column {column} not in the data" + (f" (did you mean \"{meant}\"?)" if meant else "")
