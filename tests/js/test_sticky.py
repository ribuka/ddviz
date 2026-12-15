"""JS: sticky.js keeps the labels of a grid that scrolls in strips, moving them with the scroll without making them anew."""

from __future__ import annotations

from typing import Any

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# Defines `make(angleOf)`, async: app.css (the strips' rules) and a box of 400 x 300 px holding a scroller (overflow
# auto) of a figure of 1000 x 800 px, the fake `gd` of a 2 x 2 grid, and the
# `StickyLabels` of both, shown. The figure's margins are l 50, r 30, t 30,
# b 30. Panel columns start at x 50 and 300, panel rows at y 30 and 330; each
# axis puts its ticks 0, 1, 2 at 0, 100 and 200 px from its offset. The facet
# column label sits at 0.5 of the plot's width (x 275), the facet row label
# at 0.5 of its height (y 305). `scroll(left, top)` scrolls and sends the
# scroll event; `centers(side)` gives `[panel, value, text, x, y]` of each
# label of a strip, its box's center relative to the box; `done()` removes
# the elements and the style.
MAKE = """
  const { StickyLabels } = await import("/static/js/sticky.js");
  const make = async (angleOf) => {
    const style = Object.assign(document.createElement("link"), { rel: "stylesheet", href: "/static/app.css" });
    await new Promise((resolve) => { style.onload = resolve; document.head.append(style); });
    const box = document.createElement("div");
    box.style.cssText = "position: absolute; left: 0; top: 0; width: 400px; height: 300px";
    const scroller = document.createElement("div");
    scroller.style.cssText = "position: absolute; inset: 0; overflow: auto";
    const gd = document.createElement("div");
    gd.style.cssText = "width: 1000px; height: 800px";
    scroller.append(gd);
    box.append(scroller);
    document.body.append(box);
    const axis = (offset) => ({
      _offset: offset,
      _length: 200,
      l2p: (v) => v * 100,
      _vals: [0, 1, 2].map((x) => ({ x, text: `t${x}` })),
    });
    gd._fullLayout = {
      margin: { l: 50, r: 30, t: 30, b: 30 },
      _size: { l: 50, t: 30, w: 450, h: 550 },
      xaxis: axis(50), yaxis: axis(30),
      xaxis2: axis(300), yaxis2: axis(30),
      xaxis3: axis(50), yaxis3: axis(330),
      xaxis4: axis(300), yaxis4: axis(330),
    };
    const handlers = {};
    gd.on = (event, handler) => { handlers[event] = handler; };
    const meta = {
      scroll: true,
      ncol: 2,
      panels: ["", "2", "3", "4"].map((s) => ({ xaxis: `x${s}`, yaxis: `y${s}`, x: 0, y: 0 })),
      y_categorical: [false],
      axis_levels: {},
      x_columns: ["a"],
      y_columns: ["b"],
      facet_labels: [
        { text: "C", x: 0.5, y: 1, textangle: 0 },
        { text: "R", x: 1, y: 0.5, textangle: 90 },
      ],
    };
    const sticky = new StickyLabels(scroller, gd, angleOf);
    sticky.set(meta);
    const origin = box.getBoundingClientRect();
    const scroll = (left, top) => {
      scroller.scrollLeft = left;
      scroller.scrollTop = top;
      scroller.dispatchEvent(new Event("scroll"));
    };
    const centers = (side) => [...sticky.strips[side].querySelectorAll("span")].map((span) => {
      const r = span.getBoundingClientRect();
      const at = (v) => Math.round(v * 100) / 100;
      return [
        span.dataset.panel === undefined ? null : Number(span.dataset.panel),
        span.dataset.value === undefined ? null : Number(span.dataset.value),
        span.textContent,
        at(r.left + r.width / 2 - origin.left),
        at(r.top + r.height / 2 - origin.top),
      ];
    });
    const done = () => { box.remove(); style.remove(); };
    return { box, scroller, gd, sticky, meta, handlers, scroll, centers, done };
  };
"""


def run(page: Page, body: str) -> dict[str, Any]:
    """Run `body` (JS, with `make` defined) on the page and return its result, an object."""
    return page.evaluate("async () => {" + MAKE + body + "}")


def test_a_scroll_keeps_the_label_elements(js_page: Page) -> None:
    """A scroll neither adds nor removes an element in the strips: the labels are the same elements as before it."""
    result = run(
        js_page,
        """
        const s = await make();
        try {
          const before = [...s.sticky.root.querySelectorAll("span")];
          const observer = new MutationObserver(() => {});
          observer.observe(s.sticky.root, { childList: true, subtree: true });
          s.scroll(70, 100);
          s.scroll(0, 40);
          const records = observer.takeRecords().length;
          observer.disconnect();
          const after = [...s.sticky.root.querySelectorAll("span")];
          return { records, count: before.length, same: after.length === before.length && after.every((span, i) => span === before[i]) };
        } finally { s.done(); }
        """,
    )
    # 6 y ticks (2 left panels), 6 x ticks (2 bottom panels), 2 facet labels.
    assert result == {"records": 0, "count": 14, "same": True}


def test_unscrolled_labels_lie_on_the_figures_margins(js_page: Page) -> None:
    """Unscrolled, each label is centered on its tick (or facet) in figure pixels, as plotly would draw it on the margins."""
    result = run(
        js_page,
        """
        const s = await make();
        try {
          return { left: s.centers("left").map((c) => [c[0], c[1], c[4]]),
                   bottom: s.centers("bottom").map((c) => [c[0], c[1], c[3]]),
                   top: s.centers("top").map((c) => [c[2], c[3]]),
                   right: s.centers("right").map((c) => [c[2], c[4]]) };
        } finally { s.done(); }
        """,
    )
    assert result == {
        "left": [
            [0, 0, 30],
            [0, 1, 130],
            [0, 2, 230],
            [2, 0, 330],
            [2, 1, 430],
            [2, 2, 530],
        ],
        "bottom": [
            [2, 0, 50],
            [2, 1, 150],
            [2, 2, 250],
            [3, 0, 300],
            [3, 1, 400],
            [3, 2, 500],
        ],
        "top": [["C", 275]],
        "right": [["R", 305]],
    }


def test_a_scroll_moves_each_label_by_the_scroll_along_its_strip(js_page: Page) -> None:
    """Scrolled 70 px right and 100 px down, the y ticks and the facet row label move 100 px up and keep their x; the x ticks and the facet column label move 70 px left and keep their y."""
    result = run(
        js_page,
        """
        const s = await make();
        try {
          const before = { left: s.centers("left"), bottom: s.centers("bottom"), top: s.centers("top"), right: s.centers("right") };
          s.scroll(70, 100);
          const after = { left: s.centers("left"), bottom: s.centers("bottom"), top: s.centers("top"), right: s.centers("right") };
          const kept = (side, i) => after[side].every((c, k) => c[i] === before[side][k][i]);
          return {
            left: after.left.map((c) => [c[0], c[1], c[4]]),
            bottom: after.bottom.map((c) => [c[0], c[1], c[3]]),
            top: after.top.map((c) => [c[2], c[3]]),
            right: after.right.map((c) => [c[2], c[4]]),
            keptX: kept("left", 3) && kept("right", 3),
            keptY: kept("bottom", 4) && kept("top", 4),
          };
        } finally { s.done(); }
        """,
    )
    assert result == {
        "left": [
            [0, 0, -70],
            [0, 1, 30],
            [0, 2, 130],
            [2, 0, 230],
            [2, 1, 330],
            [2, 2, 430],
        ],
        "bottom": [
            [2, 0, -20],
            [2, 1, 80],
            [2, 2, 180],
            [3, 0, 230],
            [3, 1, 330],
            [3, 2, 430],
        ],
        "top": [["C", 205]],
        "right": [["R", 205]],
        "keptX": True,
        "keptY": True,
    }


def test_after_a_scroll_tick_at_finds_the_moved_label(js_page: Page) -> None:
    """After a scroll, the center of a y tick and of an x tick, where they moved to, gives that tick; the place the y tick left gives none."""
    result = run(
        js_page,
        """
        const s = await make();
        try {
          const old = s.centers("left").find((c) => c[0] === 0 && c[1] === 2);
          s.scroll(70, 100);
          const origin = s.box.getBoundingClientRect();
          const at = (c) => {
            const hit = s.sticky.tickAt(origin.left + c[3], origin.top + c[4]);
            return hit && [hit.axis, s.meta.panels.indexOf(hit.panel), hit.value];
          };
          const y = s.centers("left").find((c) => c[0] === 0 && c[1] === 2);
          const x = s.centers("bottom").find((c) => c[0] === 3 && c[1] === 0);
          return { y: at(y), x: at(x), left: at(old) };
        } finally { s.done(); }
        """,
    )
    # The y tick moved from 230 to 130; at 230 is panel 2's tick 0, scrolled from 330.
    assert result == {"y": ["y", 0, 2], "x": ["x", 3, 0], "left": ["y", 2, 0]}


def test_a_scroll_keeps_the_room_the_labels_take(js_page: Page) -> None:
    """`labelsWidth` and `labelsHeight` (x labels at 30°, measured) give the same after a scroll as before it, and more than 0."""
    result = run(
        js_page,
        """
        const s = await make((meta, role) => (role === "x" ? 30 : null));
        try {
          const before = [s.sticky.labelsWidth(), s.sticky.labelsHeight()];
          s.scroll(70, 100);
          return { before, after: [s.sticky.labelsWidth(), s.sticky.labelsHeight()] };
        } finally { s.done(); }
        """,
    )
    assert result["after"] == result["before"]
    assert min(result["before"]) > 0


def test_a_change_of_the_axes_during_a_pan_makes_the_labels_anew(js_page: Page) -> None:
    """When the ticks of an axis change and plotly sends `plotly_relayouting` (a pan drag), the strip shows the new ticks' text."""
    result = run(
        js_page,
        """
        const s = await make();
        try {
          s.sticky.attach();
          s.scroll(70, 100);
          s.gd._fullLayout.xaxis3._vals = [{ x: 0.5, text: "n0" }, { x: 1.5, text: "n1" }];
          s.handlers.plotly_relayouting();
          return { bottom: s.centers("bottom").map((c) => [c[0], c[2], c[3]]) };
        } finally { s.done(); }
        """,
    )
    assert result["bottom"] == [
        [2, "n0", 30],
        [2, "n1", 130],
        [3, "t0", 230],
        [3, "t1", 330],
        [3, "t2", 430],
    ]


def test_a_scroll_leaves_the_strips_hidden_without_a_grid_that_scrolls(
    js_page: Page,
) -> None:
    """With a meta whose grid fits, or none, a scroll does not show the strips."""
    result = run(
        js_page,
        """
        const s = await make();
        try {
          s.sticky.set({ ...s.meta, scroll: false });
          s.scroll(70, 100);
          const fits = s.sticky.root.hidden;
          s.sticky.set(null);
          s.scroll(0, 40);
          return { fits, none: s.sticky.root.hidden, shown: s.sticky.shown };
        } finally { s.done(); }
        """,
    )
    assert result == {"fits": True, "none": True, "shown": False}
