"""JS: plural.js writes a count with its noun, singular for one and plural otherwise."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


def test_one_is_singular_and_any_other_count_plural(js_page: Page) -> None:
    """0, 2 and many take the plural, 1 the singular; the number takes thousands separators; a given plural replaces the "s"."""
    result = js_page.evaluate(
        """async () => {
          const { counted } = await import("/static/js/plural.js");
          return [
            counted(0, "row"), counted(1, "row"), counted(2, "row"), counted(1234567, "row"),
            counted(1, "non-null row"), counted(3, "box", "boxes"), counted(1, "box", "boxes"),
          ];
        }"""
    )
    assert result == ["0 rows", "1 row", "2 rows", "1,234,567 rows", "1 non-null row", "3 boxes", "1 box"]
