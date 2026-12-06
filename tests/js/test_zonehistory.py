"""JS: zonehistory.js keeps the columns that left each zone, newest first."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


def _call(page: Page, body: str) -> object:
    """Return what `body` (the body of a function of `h`, a new `ZoneHistory`) returns."""
    return page.evaluate(
        f"""async () => {{
          const m = await import("/static/js/zonehistory.js");
          const h = new m.ZoneHistory();
          const all = () => true;
          {body}
        }}"""
    )


def test_an_empty_history_offers_nothing(js_page: Page) -> None:
    """A role nothing left offers no column and keeps no settings."""
    result = _call(js_page, 'return [h.names("color", [], all), h.settings("color", "a")];')
    assert result == [[], None]


def test_the_newest_comes_first(js_page: Page) -> None:
    """Columns added in turn are offered newest first."""
    result = _call(
        js_page,
        """for (const name of ["a", "b", "c"]) h.add("x", name, null);
        return h.names("x", [], all);""",
    )
    assert result == ["c", "b", "a"]


def test_five_are_kept_and_a_sixth_drops_the_oldest(js_page: Page) -> None:
    """Five columns are all kept; the sixth drops the oldest."""
    result = _call(
        js_page,
        """const five = ["a", "b", "c", "d", "e"];
        for (const name of five) h.add("color", name, null);
        const kept = h.names("color", [], all);
        h.add("color", "f", null);
        return [m.HISTORY_SIZE, kept, h.names("color", [], all)];""",
    )
    assert result == [5, ["e", "d", "c", "b", "a"], ["f", "e", "d", "c", "b"]]


def test_a_column_added_again_moves_first_with_its_new_settings(js_page: Page) -> None:
    """A column already in the history is kept once, moved first, with the settings it came back with."""
    result = _call(
        js_page,
        """h.add("color", "a", { bins: 3 });
        h.add("color", "b", null);
        h.add("color", "a", { bins: 5 });
        return [h.names("color", [], all), h.settings("color", "a"), h.settings("color", "b")];""",
    )
    assert result == [["a", "b"], {"bins": 5}, None]


def test_a_column_moved_first_does_not_count_twice(js_page: Page) -> None:
    """With five columns kept, one of them added again drops none of the others."""
    result = _call(
        js_page,
        """for (const name of ["a", "b", "c", "d", "e"]) h.add("y", name, null);
        h.add("y", "a", null);
        return h.names("y", [], all);""",
    )
    assert result == ["a", "e", "d", "c", "b"]


def test_the_columns_on_the_zone_and_those_gone_are_not_offered(js_page: Page) -> None:
    """The columns on the zone now and those the data no longer has are left out; they stay in the history."""
    result = _call(
        js_page,
        """for (const name of ["a", "b", "c", "d"]) h.add("x", name, null);
        const offered = h.names("x", ["b", "z"], (name) => name !== "c");
        return [offered, h.names("x", [], all)];""",
    )
    assert result == [["d", "a"], ["d", "c", "b", "a"]]


def test_each_role_has_its_own_history(js_page: Page) -> None:
    """A column added to one role is not offered on another."""
    result = _call(
        js_page,
        """h.add("row", "a", null);
        h.add("col", "b", null);
        return [h.names("row", [], all), h.names("col", [], all), h.names("wrap", [], all)];""",
    )
    assert result == [["a"], ["b"], []]


def test_names_of_any_script_are_kept_as_they_are(js_page: Page) -> None:
    """Non-ASCII names, a long one and `__proto__` are columns like the others."""
    result = _call(
        js_page,
        """const names = ["温度", "café", "🌡", "x".repeat(300), "__proto__"];
        for (const name of names) h.add("symbol", name, { name });
        return [h.names("symbol", [], all), h.settings("symbol", "__proto__")];""",
    )
    assert result == [["__proto__", "x" * 300, "🌡", "café", "温度"], {"name": "__proto__"}]
