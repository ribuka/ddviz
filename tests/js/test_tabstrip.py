"""JS: tabstrip.js draws the row of the graph tabs again without losing the focus (Issue #765)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


def test_a_tab_focused_keeps_the_focus_when_the_row_is_drawn_again(js_page: Page) -> None:
    """A render replaces the tabs' elements: the tab focused before is focused after, and a focus outside the row stays where it is."""
    assert js_page.evaluate(
        """async () => {
          const { GraphTabs } = await import("/static/js/tabs.js");
          const { TabStrip } = await import("/static/js/tabstrip.js");
          const root = document.createElement("div");
          const outside = document.createElement("input");
          document.body.append(root, outside);
          const tabs = new GraphTabs(5, "p1");
          tabs.add("p2");
          const page = { filtered: () => false, blocked: () => false };
          const strip = new TabStrip(root, tabs, page, document.body);
          const element = (id) => root.querySelector(`.titlebar-tab[data-id="${id}"]`);
          const focused = () => document.activeElement.dataset.id ?? document.activeElement.tagName;
          const before = element(2);
          before.tabIndex = 0;
          before.focus();
          strip.render();
          const tab = [element(2) !== before, focused()];
          outside.focus();
          strip.render();
          return [...tab, focused()];
        }"""
    ) == [True, "2", "INPUT"]
