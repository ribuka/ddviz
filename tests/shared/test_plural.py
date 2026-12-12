"""ddviz.shared.plural writes a count with its noun, singular for one and plural otherwise."""

from __future__ import annotations

import pytest

from ddviz.shared.plural import counted


@pytest.mark.parametrize(
    ("count", "expected"),
    [(0, "0 levels"), (1, "1 level"), (2, "2 levels"), (1234567, "1,234,567 levels")],
)
def test_one_is_singular_and_any_other_count_plural(count: int, expected: str) -> None:
    """0, 2 and many take the plural, 1 the singular; the number takes thousands separators."""
    assert counted(count, "level") == expected


def test_a_given_plural_replaces_the_s() -> None:
    """A noun whose plural is not singular + "s" gives its own."""
    assert [counted(1, "box", "boxes"), counted(3, "box", "boxes")] == ["1 box", "3 boxes"]
