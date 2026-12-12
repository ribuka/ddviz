"""The allow list of the flags by expression as a table, with what each item does and what may not be written (Issue #414).

The check (`ddviz.shared.flagexpr`) takes the names it lets through from
this table, and the dialog lists the same table (``GET /api/flags/allowed``),
so that what is listed and what is checked never differ. Every item is
worked out within one row: a flag's part is written per file, so anything
reading other rows (an aggregation, a window, a shift) would give a value
per file; those are listed as refused instead.
"""

from __future__ import annotations

from dataclasses import dataclass

# The kinds of the items, in the order listed.
PL_FUNCTION = "pl functions"
TYPE = "Types"
OPERATOR = "Operators"
METHOD = "Methods"
STR_METHOD = ".str methods"
LIST_METHOD = ".list methods"
STRUCT_METHOD = ".struct methods"
DT_METHOD = ".dt methods"
KEYWORD = "Keyword arguments"
KINDS = (PL_FUNCTION, TYPE, OPERATOR, METHOD, STR_METHOD, LIST_METHOD, STRUCT_METHOD, DT_METHOD, KEYWORD)


@dataclass(frozen=True)
class Allowed:
    """An item of the allow list.

    Attributes
    ----------
    kind : str
        One of `KINDS`.
    name : str
        As it is written: ``pl.col``, ``pl.Int64``, ``>=``, ``.ge``,
        ``.str.replace``, ``.list.get``, ``.dt.quarter``, ``literal=``.
    text : str
        What it does, in one line.
    """

    kind: str
    name: str
    text: str


@dataclass(frozen=True)
class Refused:
    """A kind of what may not be written.

    Attributes
    ----------
    names : str
        What is refused, as written.
    reason : str
        Why.
    instead : str
        What to write instead (``none`` when nothing does it).
    """

    names: str
    reason: str
    instead: str


def _items(kind: str, prefix: str, rows: tuple[tuple[str, str], ...]) -> tuple[Allowed, ...]:
    """Return the items of `kind`, each name written after `prefix`."""
    return tuple(Allowed(kind, f"{prefix}{name}", text) for name, text in rows)


_PL_FUNCTIONS = (
    ("col", 'Reads a column (one column name as a string. Example: pl.col("temperature"))'),
    ("lit", 'A value as it is (example: pl.lit("hot"))'),
    ("when", "Splits by a condition: pl.when(condition).then(value).otherwise(value)"),
    ("datetime", "A datetime value (example: pl.datetime(2026, 1, 2, 3))"),
    ("date", "A date value (example: pl.date(2026, 1, 2))"),
    ("time", "A time value (example: pl.time(12, 30))"),
    ("duration", "A length of time (example: pl.duration(hours=1))"),
    ("coalesce", "The first value in the row that is not null"),
    ("all_horizontal", "Whether all the conditions in the row are true"),
    ("any_horizontal", "Whether any of the conditions in the row is true"),
    ("min_horizontal", "The minimum of the values in the row"),
    ("max_horizontal", "The maximum of the values in the row"),
    ("sum_horizontal", "The sum of the values in the row"),
    ("mean_horizontal", "The mean of the values in the row"),
    ("concat_str", "Joins the values in the row as text (separator= for a separator)"),
    ("format", 'Puts the values in the row into a format (example: pl.format("{}-{}", pl.col("a"), pl.col("b")))'),
)
_TYPES = (
    *((f"Int{n}", f"{n}-bit integer") for n in (8, 16, 32, 64)),
    *((f"UInt{n}", f"{n}-bit unsigned integer") for n in (8, 16, 32, 64)),
    ("Float32", "32-bit decimal"),
    ("Float64", "64-bit decimal"),
    ("String", "Text"),
    ("Boolean", "True or false"),
    ("Date", "Date"),
    ("Datetime", "Datetime"),
    ("Time", "Time"),
    ("Duration", "Length of time"),
)
_OPERATORS = (
    ("==", "Equal to"),
    ("!=", "Not equal to"),
    ("<", "Less than"),
    ("<=", "Less than or equal to"),
    (">", "Greater than"),
    (">=", "Greater than or equal to"),
    ("&", "And (put each comparison in ( ))"),
    ("|", "Or (put each comparison in ( ))"),
    ("^", "Exactly one of the two"),
    ("~", "Negates a condition"),
    ("+", "Adds (also the sign +)"),
    ("-", "Subtracts (also the sign -)"),
    ("*", "Multiplies"),
    ("/", "Divides"),
    ("//", "Divides and rounds down"),
    ("%", "The remainder of a division"),
    ("**", "Power"),
)
_METHODS = (
    ("then", "After pl.when(condition), the value of the rows where the condition is true"),
    ("when", "After .then(…), the next condition"),
    ("otherwise", "The value of the rows where no condition is true"),
    ("ge", "Greater than or equal to (same as >=)"),
    ("gt", "Greater than (same as >)"),
    ("le", "Less than or equal to (same as <=)"),
    ("lt", "Less than (same as <)"),
    ("eq", "Equal to (same as ==)"),
    ("ne", "Not equal to (same as !=)"),
    ("eq_missing", "Equal to (nulls are equal to each other)"),
    ("ne_missing", "Not equal to (nulls are equal to each other)"),
    ("and_", "And (same as &)"),
    ("or_", "Or (same as |)"),
    ("xor", "Exactly one of the two (same as ^)"),
    ("not_", "Negates a condition (same as ~)"),
    ("add", "Adds (same as +)"),
    ("sub", "Subtracts (same as -)"),
    ("mul", "Multiplies (same as *)"),
    ("truediv", "Divides (same as /)"),
    ("floordiv", "Divides and rounds down (same as //)"),
    ("mod", "The remainder of a division (same as %)"),
    ("pow", "Power (same as **)"),
    ("neg", "Negates the sign"),
    ("is_between", 'Whether it is within a range (example: .is_between(1, 3, closed="left"))'),
    ("is_in", "Whether it is one of a list of constants (example: .is_in([1, 2, 3]))"),
    ("is_null", "Whether it is null"),
    ("is_not_null", "Whether it is not null"),
    ("is_nan", "Whether it is NaN (a NaN in a decimal column read becomes null first)"),
    ("is_not_nan", "Whether it is not NaN"),
    ("is_finite", "Whether it is a finite number"),
    ("is_infinite", "Whether it is infinite"),
    ("fill_null", "Fills nulls with a value (example: .fill_null(0))"),
    ("fill_nan", "Fills NaNs with a value"),
    ("replace", 'Replaces values (constants only. Example: .replace({"a": "b"}))'),
    ("replace_strict", "Replaces values; a value not in the mapping becomes default= (constants only)"),
    ("abs", "Absolute value"),
    ("sign", "Sign (-1, 0, 1)"),
    ("round", "Rounds (decimals= for the digits)"),
    ("round_sig_figs", "Rounds to significant figures"),
    ("floor", "Rounds down"),
    ("ceil", "Rounds up"),
    ("clip", "Limits to a range (lower_bound=, upper_bound=)"),
    ("sqrt", "Square root"),
    ("cbrt", "Cube root"),
    ("log", "Logarithm (base= for the base; e by default)"),
    ("log10", "Common logarithm"),
    ("exp", "Exponential function"),
    ("cast", "Changes the type (example: .cast(pl.Int64, strict=False))"),
)
_STR_METHODS = (
    ("contains", "Whether it contains a text (a regular expression by default; literal=True for the text as it is)"),
    ("contains_any", "Whether it contains any of the texts in a list"),
    ("starts_with", "Whether it starts with a text"),
    ("ends_with", "Whether it ends with a text"),
    ("count_matches", "The number of matches"),
    ("find", "The position of the first match"),
    ("extract", "The text matching a group of a regular expression"),
    ("replace", "Replaces the first match (n= for the count)"),
    ("replace_all", "Replaces all matches"),
    ("to_lowercase", "Converts to lowercase"),
    ("to_uppercase", "Converts to uppercase"),
    ("strip_chars", "Removes characters (whitespace by default) at both ends"),
    ("strip_chars_start", "Removes characters at the start"),
    ("strip_chars_end", "Removes characters at the end"),
    ("zfill", "Pads the start with 0 to a length"),
    ("pad_start", "Pads the start to a length (fill_char=)"),
    ("pad_end", "Pads the end to a length (fill_char=)"),
    ("head", "The first n characters"),
    ("tail", "The last n characters"),
    ("slice", "Cuts out by position and length"),
    ("reverse", "Reverses the characters"),
    ("len_chars", "The number of characters"),
    ("len_bytes", "The number of bytes"),
    ("to_integer", "Converts to an integer (base= for the base)"),
    ("strptime", 'Converts to a datetime (needs a format. Example: .str.strptime(pl.Date, "%Y-%m-%d"))'),
    ("to_date", 'Converts to a date (needs a format. Example: .str.to_date("%Y-%m-%d"))'),
    ("to_datetime", "Converts to a datetime (needs a format)"),
    (
        "split",
        'Splits by a separator. Write .list.get(n), .list.first(), .list.last() or .list.len() right after it (example: .str.split("/").list.get(2))',
    ),
    (
        "splitn",
        'Splits by a separator into at most n pieces, the last one taking the rest. Write .struct.field("field_k") right after it (example: .str.splitn("/", 3).struct.field("field_2"))',
    ),
)
# The methods of the pieces of ``str.split`` and ``str.splitn``, written
# only right after them (Issue #444).
_LIST_METHODS = (
    ("get", "The nth element (from 0; a negative number counts from the end; null when there is none)"),
    ("first", "The first element"),
    ("last", "The last element"),
    ("len", "The number of elements"),
)
_STRUCT_METHODS = (("field", 'The kth element ("field_0" – "field_{n-1}"; null when there are too few)'),)
_DT_METHODS = (
    ("year", "Year"),
    ("iso_year", "Year of the ISO week"),
    ("quarter", "Quarter (1–4)"),
    ("month", "Month"),
    ("week", "ISO week number"),
    ("ordinal_day", "Day of the year"),
    ("day", "Day"),
    ("weekday", "Day of the week (Monday is 1)"),
    ("hour", "Hour"),
    ("minute", "Minute"),
    ("second", "Second"),
    ("millisecond", "Millisecond"),
    ("microsecond", "Microsecond"),
    ("nanosecond", "Nanosecond"),
    ("is_leap_year", "Whether it is a leap year"),
    ("date", "The date part"),
    ("time", "The time part"),
    ("month_start", "The start of the month"),
    ("month_end", "The end of the month"),
    ("truncate", 'Rounds down to an interval (example: .dt.truncate("1h"))'),
    ("round", "Rounds to an interval"),
    ("offset_by", 'Shifts by an interval (example: .dt.offset_by("1d"))'),
    ("strftime", 'Converts to text in a format (example: .dt.strftime("%Y-%m"))'),
    ("to_string", "Converts to text in a format (same as strftime)"),
    ("epoch", "The number since 1970-01-01 (time_unit= for the unit)"),
    ("timestamp", "The time since 1970-01-01 (time_unit= for the unit)"),
    ("total_days", "A length of time in days"),
    ("total_hours", "A length of time in hours"),
    ("total_minutes", "A length of time in minutes"),
    ("total_seconds", "A length of time in seconds"),
)
_KEYWORDS = (
    ("literal", "Searches for the text as it is (str.contains, str.replace)"),
    ("closed", 'Which ends is_between includes ("both", "left", "right", "none")'),
    ("strict", "Whether a value that cannot be converted is an error, in cast and the datetime conversions"),
    ("exact", "Whether the whole text must match the format, in the datetime conversions"),
    ("format", "The datetime format (str.strptime, str.to_date, str.to_datetime)"),
    ("decimals", "The digits of round"),
    ("base", "The base of log, of str.to_integer"),
    ("default", "The value of replace_strict for a value not in the mapping"),
    ("return_dtype", "The type of the result of replace_strict"),
    ("lower_bound", "The lower bound of clip"),
    ("upper_bound", "The upper bound of clip"),
    ("n", "The count of str.replace"),
    ("fill_char", "The character str.pad_start and str.pad_end pad with"),
    ("separator", "The separator of pl.concat_str"),
    ("ignore_nulls", "Whether pl.concat_str and pl.*_horizontal skip nulls"),
    ("every", "The interval of dt.truncate and dt.round"),
    ("time_unit", "The unit of dt.epoch, dt.timestamp and pl.duration"),
    ("weeks", "The weeks of pl.duration"),
    ("days", "The days of pl.duration"),
    ("hours", "The hours of pl.duration"),
    ("minutes", "The minutes of pl.duration"),
    ("seconds", "The seconds of pl.duration"),
    ("milliseconds", "The milliseconds of pl.duration"),
    ("microseconds", "The microseconds of pl.duration"),
    ("nanoseconds", "The nanoseconds of pl.duration"),
)

# The allow list, by kind in the order of `KINDS`.
ALLOWED = (
    *_items(PL_FUNCTION, "pl.", _PL_FUNCTIONS),
    *_items(TYPE, "pl.", _TYPES),
    *_items(OPERATOR, "", _OPERATORS),
    *_items(METHOD, ".", _METHODS),
    *_items(STR_METHOD, ".str.", _STR_METHODS),
    *_items(LIST_METHOD, ".list.", _LIST_METHODS),
    *_items(STRUCT_METHOD, ".struct.", _STRUCT_METHODS),
    *_items(DT_METHOD, ".dt.", _DT_METHODS),
    *((Allowed(KEYWORD, f"{name}=", text)) for name, text in _KEYWORDS),
)

# The methods that read other rows, by what they do: refused, and told why.
# Names starting with `ROW_PREFIXES` are such families.
AGGREGATIONS = ("mean", "sum", "max", "min", "median", "std", "var", "quantile", "count", "len", "n_unique", "first", "last")
ACROSS_ROWS = ("over", "shift", "diff", "pct_change", "rank", "sort", "unique", "is_duplicated", "is_unique")
FILLS = ("forward_fill", "backward_fill", "interpolate")
ROW_METHODS = frozenset((*AGGREGATIONS, *ACROSS_ROWS, *FILLS))
ROW_PREFIXES = ("cum_", "rolling_")

# What may not be written, with why and what to write instead.
REFUSED = (
    Refused(", ".join(AGGREGATIONS), "They read other rows and give a value per file", "Write a constant threshold"),
    Refused(", ".join((*ACROSS_ROWS, *(f"{p}*" for p in ROW_PREFIXES))), "They read other rows", "none"),
    Refused(f"strategy of fill_null, {', '.join(FILLS)}", "They read the rows before or after", "fill_null(value)"),
    Refused(
        "An expression passed to is_in or replace",
        "The values of all the rows of the file become the set or the mapping",
        "Write a list or dictionary of constants",
    ),
    Refused("and, or, not", "Python's booleans, not values of the expression", "&, |, ~"),
    Refused(
        "a < b < c (chained comparisons), in, is",
        "Python's comparisons, not an expression",
        "(a < b) & (b < c), is_between, is_in, is_null",
    ),
    Refused("map_elements, map_batches, pl.sql_expr", "They run any code or SQL", "none"),
    Refused(
        "An expression ending as a list or struct, a method of list or struct not right after str.split or str.splitn",
        "The result is not a column of text",
        '.str.split(…).list.get(n), .str.splitn(…).struct.field("field_k")',
    ),
    Refused(
        "str.strptime, str.to_date, str.to_datetime without a format",
        "The format is guessed from the first value of the column, so it differs by file",
        "Write format",
    ),
    Refused(
        "pl.col of a regular expression or of several columns, pl.col reading a flag column",
        "One column at a time; a flag column cannot be read",
        "Write the columns one at a time. Write the original columns of the flag column",
    ),
)


def names(kind: str, prefix: str = "", suffix: str = "") -> frozenset[str]:
    """Return the names of the items of `kind` as the check takes them, without `prefix` and `suffix`."""
    return frozenset(a.name.removeprefix(prefix).removesuffix(suffix) for a in ALLOWED if a.kind == kind)


def allow_list() -> dict:
    """Return the table as ``GET /api/flags/allowed`` answers it.

    Returns
    -------
    dict
        ``groups``, a ``{"title", "items": [{"name", "text"}]}`` per kind in
        the order of `KINDS`, and ``refused``, ``[{"names", "reason",
        "instead"}]``.
    """
    groups = [
        {"title": kind, "items": [{"name": a.name, "text": a.text} for a in ALLOWED if a.kind == kind]}
        for kind in KINDS
    ]
    refused = [{"names": r.names, "reason": r.reason, "instead": r.instead} for r in REFUSED]
    return {"groups": groups, "refused": refused}
