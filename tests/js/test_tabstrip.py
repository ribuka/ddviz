"""JS: tabstrip.js draws the row of the tabs: the Table tab first (Issue #796), and again without losing the focus (Issue #765)."""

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
          const tabs = new GraphTabs(5, "t", "p1");
          tabs.add("p2");
          const page = { blocked: () => false };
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


def test_the_table_tab_is_an_icon_first_without_close_menu_rename_nor_drag(js_page: Page) -> None:
    """The first tab is the Table tab, named `Table` but showing no text, without ×; a right click opens no menu, a double click no box, and a drag moves nothing, while a graph tab has its name and ×."""
    result = js_page.evaluate(
        """async () => {
          const { GraphTabs } = await import("/static/js/tabs.js");
          const { TabStrip } = await import("/static/js/tabstrip.js");
          const root = document.createElement("div");
          document.body.append(root);
          const tabs = new GraphTabs(5, "t", "p1");
          tabs.add("p2");
          const strip = new TabStrip(root, tabs, { blocked: () => false }, document.body);
          const [first, second] = root.querySelectorAll('[role="tab"]');
          const out = [
            first.getAttribute("aria-label"),
            first.title,
            first.textContent,
            first.querySelectorAll(".titlebar-tab-close").length,
            second.querySelector(".titlebar-tab-name").textContent,
            second.querySelectorAll(".titlebar-tab-close").length,
          ];
          first.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
          out.push(document.querySelectorAll(".tab-menu").length);
          first.dispatchEvent(new MouseEvent("dblclick", { bubbles: true }));
          out.push(root.querySelectorAll("input").length);
          first.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 0, clientX: 10 }));
          first.dispatchEvent(new PointerEvent("pointermove", { bubbles: true, clientX: 200 }));
          out.push(strip.press, first.classList.contains("dragging"));
          root.remove();
          return out;
        }"""
    )
    assert result == ["Table", "Table", "", 0, "Graph 1", 1, 0, 0, None, False]
