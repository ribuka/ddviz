"""JS: keywords.js matches values to a search input as `ddviz.shared.keywords` does."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

from ddviz.shared.keywords import keywords, matches

pytestmark = pytest.mark.js

# Values with symbols of patterns, letters whose lower case is not ASCII,
# full-width letters and the empty text.
VALUES = ["ABC-123", "abc", "a.c", "Straße", "ÄÖ", "ＡＢＣ", ""]
# Inputs of one or more words, a dot taken literally, a blank input, and words
# split by an ideographic space (U+3000).
QUERIES = ["abc", "ABC 123", ".", "ä", "ａｂ", "  ", "abc　123", "ａ　ｃ"]


def test_the_page_matches_as_the_server_does(js_page: Page) -> None:
    """Every pair of a value and an input matches in the page exactly when it does in Python."""
    pairs = [[value, query] for value in VALUES for query in QUERIES]
    page = js_page.evaluate(
        """async (pairs) => {
          const { keywords, matches } = await import("/static/js/keywords.js");
          return pairs.map(([value, query]) => matches(value, keywords(query)));
        }""",
        pairs,
    )
    server = [matches(value, keywords(query)) for value, query in pairs]
    assert page == server
    # Both sides find matches and misses, so the comparison says something.
    assert any(server)
    assert not all(server)
