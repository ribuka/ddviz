"""E2E: an `expect` waits `EXPECT_TIMEOUT_MS` by default, not Playwright's 5 s (Issue #645)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.e2e

# Past Playwright's default of 5 s, and well within `EXPECT_TIMEOUT_MS`.
SHOWN_AFTER_MS = 6_000


def test_an_expect_waits_past_playwright_s_default(page: Page) -> None:
    """An element the page adds after 6 s is still awaited by an `expect` without its own timeout."""
    page.set_content("<body></body>")
    page.evaluate(
        """ms => setTimeout(() => {
          const late = document.createElement("p");
          late.id = "late";
          document.body.append(late);
        }, ms)""",
        SHOWN_AFTER_MS,
    )
    expect(page.locator("#late")).to_be_attached()
