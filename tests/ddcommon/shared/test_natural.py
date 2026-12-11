"""Tests of the natural order of text."""

from __future__ import annotations

from ddcommon.shared.natural import natural_key


def test_numbers_compare_by_value() -> None:
    """Runs of digits compare by value, so ``2_`` comes before ``10_``."""
    assert sorted(["10_", "1_", "2_"], key=natural_key) == ["1_", "2_", "10_"]


def test_letters_compare_without_case_and_digits_come_before_text() -> None:
    """Letters compare without case; at the same place, digits sort before text (Issue #590)."""
    names = ["b", "A2", "a10", "a", "1", ""]
    assert sorted(names, key=natural_key) == ["", "1", "a", "A2", "a10", "b"]


def test_signs_and_points_are_text() -> None:
    """``-`` and ``.`` are text: ``-1`` after the numbers, ``1.5`` after ``1`` (Issue #590)."""
    names = ["x", "Lot10", "lot2", "1", "01", "-1", "1.5", "A", "a"]
    assert sorted(names, key=natural_key) == [
        "01",
        "1",
        "1.5",
        "-1",
        "A",
        "a",
        "lot2",
        "Lot10",
        "x",
    ]


def test_the_order_is_total() -> None:
    """Texts equal but for case or leading zeros keep a fixed order whatever the input order."""
    expected = ["01", "1", "A", "a"]
    for names in (["a", "A", "1", "01"], ["1", "01", "A", "a"]):
        assert sorted(names, key=natural_key) == expected


def test_other_decimal_digits_and_superscripts() -> None:
    """Decimal digits of other scripts count by value; a superscript is text, not a number (no error)."""
    assert sorted(["x²", "x١٠", "x٢"], key=natural_key) == ["x٢", "x١٠", "x²"]


def test_long_runs_of_digits_compare_by_value() -> None:
    """Runs longer than ``int`` takes (4300 digits) still compare by value, leading zeros aside."""
    long = "1" * 5000
    names = [long, "2", "0" + long, "9" * 4999]
    assert sorted(names, key=natural_key) == ["2", "9" * 4999, "0" + long, long]
