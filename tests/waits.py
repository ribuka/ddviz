"""The three cases in which a browser test may wait a fixed time.

A browser test waits for the state itself (`.agents/docs/testing-ddviz.md`,
"Time and waits"). It waits a fixed time only in these three cases, each
through its function here, so that the name tells why it waits; this is the
only module that calls Playwright's fixed wait, and `tests/test_fixed_waits.py`
fails on one anywhere else. The E2E and the JS tests import them from here.
"""

from __future__ import annotations

from playwright.sync_api import Page


def nothing_happens_within(page: Page, ms: int) -> None:
    """Wait `ms` milliseconds before checking that something did not happen.

    That something does not happen can be checked only by waiting a set time.
    """
    page.wait_for_timeout(ms)


def pump(page: Page, ms: int = 50) -> None:
    """Let the page handle its events for `ms` milliseconds, inside a loop that waits for state held in Python (a route held, an answer recorded)."""
    page.wait_for_timeout(ms)


def gap(page: Page, ms: int) -> None:
    """Leave `ms` milliseconds between two inputs, when the interval itself is part of the behavior under test."""
    page.wait_for_timeout(ms)
