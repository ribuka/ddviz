"""The names and values of the flag columns (`ddviz.shared.flags`, Issue #387)."""

from __future__ import annotations

import pytest

from ddviz.shared.flags import flag_name, flag_part_key, flag_texts, value_text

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


def test_the_name_and_the_values_of_each_operator() -> None:
    """The name is ``<column>_<op>_<v>``; the values are the condition and its opposite, in ASCII."""
    assert flag_name("Temperature", "ge", 10.0) == "Temperature_ge_10"
    assert flag_name("Temperature", "lt", -3) == "Temperature_lt_-3"
    assert flag_texts("ge", 10) == (">= 10", "< 10")
    assert flag_texts("gt", 10) == ("> 10", "<= 10")
    assert flag_texts("le", 10) == ("<= 10", "> 10")
    assert flag_texts("lt", 10) == ("< 10", ">= 10")


def test_the_part_key_follows_the_definition() -> None:
    """The same definition, the threshold typed apart, names the same parts; another column, operator, threshold or source key others."""
    key = flag_part_key("t", "k", "ge", 10)
    assert flag_part_key("t", "k", "ge", 10.0) == key
    others = [
        flag_part_key("u", "k", "ge", 10),
        flag_part_key("t", "k2", "ge", 10),
        flag_part_key("t", "k", "gt", 10),
        flag_part_key("t", "k", "ge", 10.5),
    ]
    assert key not in others
    assert len(set(others)) == len(others)
