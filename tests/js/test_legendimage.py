"""JS: legendimage.js draws a level without rows with its name struck through, without a note (Issue #449)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


def test_a_level_without_rows_is_struck_through_without_a_note(js_page: Page) -> None:
    """The rows have the names alone; one line is drawn through the name of the level without rows, at its row's middle, and none through the others."""
    result = js_page.evaluate(
        """async () => {
          const { drawLegend, legendLayout } = await import("/static/js/legendimage.js");
          const ctx = document.createElement("canvas").getContext("2d");
          const item = (i, text, empty) => ({
            type: "item", legend: "color", i, text, color: "#123456", kernel: null, inactive: false, empty,
          });
          const entries = [
            { type: "title", text: "g", legend: "color", scale: false },
            item(0, "a", false),
            item(1, "b", true),
            item(2, "c", false),
          ];
          const layout = legendLayout(ctx, entries);
          const rects = [];
          const fillRect = ctx.fillRect.bind(ctx);
          ctx.fillRect = (x, y, width, height) => {
            rects.push({ x, y, width, height });
            fillRect(x, y, width, height);
          };
          drawLegend(ctx, layout, 0, 0);
          const struck = layout.rows[2];
          ctx.font = '13px "Segoe UI", sans-serif';
          return {
            texts: layout.rows.map((row) => row.text),
            rects,
            middle: struck.y + struck.height / 2,
            nameWidth: ctx.measureText("b").width,
          };
        }"""
    )
    assert result["texts"] == ["g", "a", "b", "c"]
    assert len(result["rects"]) == 1
    rect = result["rects"][0]
    assert rect["x"] == 30
    assert rect["height"] == 1
    assert rect["width"] == pytest.approx(result["nameWidth"])
    assert abs(rect["y"] + rect["height"] / 2 - result["middle"]) <= 1


def test_the_warning_mark_of_fewer_intervals_is_left_out_of_the_image(js_page: Page) -> None:
    """A color title with a warning (Issue #720) is laid out and drawn as one without: the same rows, size and drawing calls."""
    result = js_page.evaluate(
        """async () => {
          const { drawLegend, legendLayout } = await import("/static/js/legendimage.js");
          const item = (i, text) => ({
            type: "item", legend: "color", i, text, color: "#123456", kernel: null, inactive: false, empty: false,
          });
          const draw = (warning) => {
            const ctx = document.createElement("canvas").getContext("2d");
            const calls = [];
            for (const name of ["fillText", "fillRect", "arc", "drawImage"]) {
              const call = ctx[name].bind(ctx);
              ctx[name] = (...args) => {
                calls.push([name, ...args.filter((a) => typeof a !== "object")]);
                call(...args);
              };
            }
            const entries = [
              { type: "title", text: "c", legend: "color", scale: true, warning },
              item(0, "[0, 1)"),
              item(1, "[1, 12]"),
            ];
            const layout = legendLayout(ctx, entries);
            drawLegend(ctx, layout, 0, 0);
            return { width: layout.width, height: layout.height, texts: layout.rows.map((r) => r.text), calls };
          };
          return { warned: draw("Only 2 of 5 intervals: tied values"), plain: draw(null) };
        }"""
    )
    assert result["warned"] == result["plain"]
    assert "Only" not in str(result["warned"]["calls"])
