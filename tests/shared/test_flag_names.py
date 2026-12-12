"""The names and values of the flag columns, and the keys of their parts (`ddviz.shared.flags`, Issue #387, #403, #534, #680)."""

from __future__ import annotations

import pytest

from ddviz.shared.flags import (
    bound_text,
    expression_part_key,
    filter_flag_name,
    filter_part_key,
    flag_name,
    flag_part_key,
    flag_texts,
    value_text,
)

#: Thresholds as sent, with how a flag writes them; `tests/js/test_flagdialog.py` checks the page's copy against it.
VALUE_TEXTS = [
    (10, "10"),
    (10.0, "10"),
    (10.5, "10.5"),
    (10.50, "10.5"),
    (-3, "-3"),
    (0.00001, "1e-05"),
    (1e16, "1e+16"),
    (0.1, "0.1"),
    (123456.789, "123456.789"),
    (1e-4, "0.0001"),
    (1e15, "1000000000000000"),
    (1.5e-7, "1.5e-07"),
    (-2.5e20, "-2.5e+20"),
    (1e100, "1e+100"),
    (0, "0"),
    (-0.0, "-0"),
]


@pytest.mark.parametrize(("value", "text"), VALUE_TEXTS)
def test_value_text_is_the_repr_without_a_trailing_zero(value: float, text: str) -> None:
    """A threshold is Python's repr of the float without a trailing ``.0``: the same value typed apart is written alike."""
    assert value_text(value) == text


#: 2026-10-31 15:00 and 1970-01-01 15:00 in milliseconds.
AT = 1_793_458_800_000.0
CLOCK = 15 * 3_600_000.0

#: Values of a column of a kind, with how a flag writes them; `tests/js/test_flagdialog.py` checks the page's copy against it.
BOUND_TEXTS = [
    (10.5, None, "10.5"),
    (90.0, "duration", "90"),
    (AT, "datetime", "2026-10-31 15:00"),
    (AT + 30_000, "datetime", "2026-10-31 15:00:30"),
    (AT + 30_500, "datetime", "2026-10-31 15:00:30.5"),
    (AT + 0.001, "datetime", "2026-10-31 15:00:00.000001"),
    (AT - CLOCK, "datetime", "2026-10-31"),
    (AT - CLOCK, "date", "2026-10-31"),
    (CLOCK, "time", "15:00"),
    (CLOCK + 30_500, "time", "15:00:30.5"),
    (0.0, "time", "00:00"),
]


@pytest.mark.parametrize(("value", "temporal", "text"), BOUND_TEXTS)
def test_a_bound_is_written_as_shown_without_the_zeros_at_its_end(value: float, temporal: str | None, text: str) -> None:
    """A datetime, date or time is written as shown, the zeros of its fraction and zero seconds left out, and a datetime at midnight as its date; a number as `value_text`."""
    assert bound_text(value, temporal) == text


#: Conditions, with the default name and values of their flag; `tests/js/test_flagdialog.py` checks the page's copy against it.
NAMES = [
    ("Temperature", "ge", 10.0, None, "Temperature_ge_10", (">= 10", "< 10")),
    ("Temperature", "lt", -3, None, "Temperature_lt_-3", ("< -3", ">= -3")),
    ("t", "gt", 10, None, "t_gt_10", ("> 10", "<= 10")),
    ("t", "le", 10, None, "t_le_10", ("<= 10", "> 10")),
    ("x", "between", [1, 10], None, "x_between_1_10", ("in [1, 10]", "not in [1, 10]")),
    ("at", "ge", AT, "datetime", "at_ge_2026-10-31 15:00", (">= 2026-10-31 15:00", "< 2026-10-31 15:00")),
    (
        "at",
        "between",
        [AT - CLOCK, AT],
        "datetime",
        "at_between_2026-10-31_2026-10-31 15:00",
        ("in [2026-10-31, 2026-10-31 15:00]", "not in [2026-10-31, 2026-10-31 15:00]"),
    ),
    ("day", "lt", AT - CLOCK, "date", "day_lt_2026-10-31", ("< 2026-10-31", ">= 2026-10-31")),
    ("took", "gt", 90.0, "duration", "took_gt_90", ("> 90", "<= 90")),
    ("city", "eq", "Tokyo", None, "city_eq_Tokyo", ("= Tokyo", "!= Tokyo")),
    ("city", "ne", "Tokyo", None, "city_ne_Tokyo", ("!= Tokyo", "= Tokyo")),
    ("city", "eq", "", None, "city_eq_", ("=", "!=")),
    ("city", "contains", "abc", None, "city_contains_abc", ("contains abc", "not contains abc")),
]


@pytest.mark.parametrize(("column", "op", "value", "temporal", "name", "texts"), NAMES)
def test_the_default_name_and_values(
    column: str, op: str, value: float | list | str, temporal: str | None, name: str, texts: tuple[str, str]
) -> None:
    """The name is ``<column>_<op>_<v>`` (a range's two ends); the values are the condition and its opposite, in ASCII."""
    condition = tuple(value) if isinstance(value, list) else value
    assert flag_name(column, op, condition, temporal) == name
    assert flag_texts(op, condition, temporal) == texts


def test_the_part_key_follows_the_definition() -> None:
    """The same definition, the threshold typed apart, names the same parts; another column, operator, value, values or source key others."""
    labels = (">= 10", "< 10")
    key = flag_part_key("t", "k", "ge", 10, labels)
    assert flag_part_key("t", "k", "ge", 10.0, labels) == key
    others = [
        flag_part_key("u", "k", "ge", 10, labels),
        flag_part_key("t", "k2", "ge", 10, labels),
        flag_part_key("t", "k", "gt", 10, labels),
        flag_part_key("t", "k", "ge", 10.5, labels),
        flag_part_key("t", "k", "ge", 10, ("hot", "cold")),
        flag_part_key("t", "k", "between", (10, 20), labels),
        flag_part_key("t", "k", "between", (10, 21), labels),
        flag_part_key("t", "k", "eq", "10", labels),
        flag_part_key("t", "k", "ne", "10", labels),
    ]
    assert key not in others
    assert len(set(others)) == len(others)


def test_the_part_key_of_an_expression_follows_the_type_of_its_values() -> None:
    """The same expression over the same parts names other parts of another type (Issue #534); a string's key is that before the type was kept."""
    expr, sources = 'pl.col("a") + 1', ["k"]
    string = expression_part_key(expr, "String", sources)
    assert string == 'String\0expression:"pl.col(\\"a\\") + 1"\0["k"]'
    assert expression_part_key(f"  {expr}\n", "String", sources) == string
    others = [expression_part_key(expr, t, sources) for t in ("Int64", "Float64", "Datetime(time_unit='us', time_zone=None)")]
    assert string not in others
    assert len(set(others)) == len(others)


#: Conditions of a card of the local filter as the page sends them, the kind of the column of a range, and the default name of their flag (Issue #680); `tests/js/test_flagdialog.py` checks the page's copy against it.
FILTER_NAMES = [
    ({"column": "city", "levels": ["Tokyo"]}, None, "city_in_Tokyo"),
    ({"column": "city", "levels": ["Osaka", "Tokyo"]}, None, "city_in_Osaka_Tokyo"),
    ({"column": "city", "levels": ["Kobe", "Osaka", "Tokyo"]}, None, "city_in_Kobe_Osaka_Tokyo"),
    ({"column": "city", "levels": ["Kobe", "Kyoto", "Osaka", "Tokyo"]}, None, "city_in_4_levels"),
    ({"column": "city", "levels": ["Osaka", "Tokyo"], "nulls": True}, None, "city_in_Osaka_Tokyo_or_null"),
    ({"column": "x", "range": [0, 10]}, None, "x_between_0_10"),
    ({"column": "x", "range": [-0.5, 1e-05]}, None, "x_between_-0.5_1e-05"),
    ({"column": "x", "range": [0, 10], "nulls": True}, None, "x_between_0_10_or_null"),
    ({"column": "at", "range": [AT - CLOCK, AT]}, "datetime", "at_between_2026-10-31_2026-10-31 15:00"),
    ({"column": "id", "contains": "abc"}, None, "id_contains_abc"),
    ({"column": "id", "contains": "ab cd", "nulls": True}, None, "id_contains_ab cd_or_null"),
    ({"column": "city", "nulls": True}, None, "city_is_null"),
    ({"column": "x", "nulls": False}, None, "x_not_null"),
    ({"expr": 'pl.col("x") > 1'}, None, "expr_filter"),
]


@pytest.mark.parametrize(("condition", "temporal", "name"), FILTER_NAMES)
def test_the_default_name_of_a_flag_of_a_card(condition: dict, temporal: str | None, name: str) -> None:
    """The name writes the condition: the levels (counted past 3), the range's ends as a flag's, the text, ``_or_null`` with the missing rows, ``_is_null`` and ``_not_null`` alone; ``expr_filter`` for an expression."""
    assert filter_flag_name(condition, temporal) == name


def test_the_part_key_of_a_flag_of_a_card_follows_its_definition() -> None:
    """The same condition, its levels in another order, names the same parts; another condition, values or source key others."""
    labels = ("True", "False")
    key = filter_part_key({"column": "c", "levels": ["a", "b"]}, labels, ["k"])
    assert filter_part_key({"levels": ["b", "a"], "column": "c"}, labels, ["k"]) == key
    others = [
        filter_part_key({"column": "c", "levels": ["a"]}, labels, ["k"]),
        filter_part_key({"column": "c", "levels": ["a", "b"], "nulls": True}, labels, ["k"]),
        filter_part_key({"column": "d", "levels": ["a", "b"]}, labels, ["k"]),
        filter_part_key({"column": "c", "levels": ["a", "b"]}, ("yes", "no"), ["k"]),
        filter_part_key({"column": "c", "levels": ["a", "b"]}, labels, ["k2"]),
        filter_part_key({"column": "c", "contains": "a"}, labels, ["k"]),
    ]
    assert key not in others
    assert len(set(others)) == len(others)
