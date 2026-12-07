"""The page's stylesheet: colors by role, numbers of one width, one look for what floats."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from ddviz.server import figure

CSS = Path(__file__).resolve().parents[1] / "src" / "ddviz" / "static" / "app.css"
COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(")


def _rules() -> list[tuple[str, str]]:
    """Return the selector and the body of every rule in app.css.

    Returns
    -------
    list of tuple of str
        The selector (whitespace collapsed) and the declarations of each
        innermost rule, rules inside at-rules too.
    """
    text = re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.DOTALL)
    return [(" ".join(sel.split()), body) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text)]


def _rule(selector: str) -> str:
    """Return the body of the first rule with `selector`.

    Parameters
    ----------
    selector : str
        The rule's selector, as written.

    Returns
    -------
    str
        Its declarations. Later rules with the same selector (inside
        `@starting-style` or `@media`) are left out.
    """
    bodies = [body for sel, body in _rules() if sel == selector]
    assert bodies, selector
    return bodies[0]


def test_colors_come_from_root_variables() -> None:
    """Only `:root` writes a color; the other rules use its variables."""
    written = [
        (sel, line.strip())
        for sel, body in _rules()
        if sel != ":root"
        for line in body.split(";")
        if COLOR.search(line)
    ]
    assert written == []


# Set on <html> by a script, not by the stylesheet: the title bar's row height
# (static/js/titlebar.js), which the toasts keep below in the window.
SET_BY_SCRIPT = {"--caption-row"}


def test_used_variables_are_defined() -> None:
    """Every `var(--name)` names a variable that the stylesheet defines, or one a script sets."""
    text = CSS.read_text(encoding="utf-8")
    defined = set(re.findall(r"(--[\w-]+)\s*:", text))
    used = set(re.findall(r"var\((--[\w-]+)", text))
    assert used - defined - SET_BY_SCRIPT == set()


def test_one_accent_blue() -> None:
    """The large table's accent is the page's accent: no second blue is left."""
    text = CSS.read_text(encoding="utf-8").lower()
    assert "#1a73e8" not in text
    body = _rule(".table-body.dt-root")
    assert "--dt-accent: var(--accent);" in body
    assert "--dt-accent-soft: var(--accent-bg);" in body


@pytest.mark.parametrize(
    "selector",
    ["#hover-label", "#statusbar", ".colorbar-ticks", ".column-count", ".sticky-strip"],
)
def test_changing_numbers_have_one_width(selector: str) -> None:
    """Text whose numbers change in place sets its digits to one width."""
    assert "font-variant-numeric: tabular-nums" in _rule(selector)


@pytest.mark.parametrize("selector", [".scale-menu", ".toast", ".axis-dialog"])
def test_floating_elements_share_shadow_and_corners(selector: str) -> None:
    """The right-click menus, the toasts and the axis dialog float with one shadow and one radius."""
    body = _rule(selector)
    assert "box-shadow: var(--shadow-float)" in body
    assert "border-radius: var(--radius-float)" in body


def _root_number(name: str) -> int:
    """Return the integer value of a `:root` variable.

    Parameters
    ----------
    name : str
        The variable's name, with its leading `--`.

    Returns
    -------
    int
        Its value.
    """
    match = re.search(rf"{re.escape(name)}\s*:\s*(\d+)\s*;", _rule(":root"))
    assert match, name
    return int(match.group(1))


def test_stacking_comes_from_root_variables() -> None:
    """Every `z-index` is a `--z-*` variable of `:root`, so the stacking order reads in one place."""
    written = [
        (sel, line.strip())
        for sel, body in _rules()
        for line in body.split(";")
        if line.strip().startswith("z-index") and not line.split(":", 1)[1].strip().startswith("var(--z-")
    ]
    assert written == []


def test_stacking_order() -> None:
    """The toasts sit under the converting cover, the menus over it; the drawer and drop hints under the toasts."""
    page = [_root_number(name) for name in ("--z-toast", "--z-cover", "--z-menu", "--z-saves-panel")]
    assert page == sorted(set(page))
    plot = [_root_number(name) for name in ("--z-table", "--z-drop", "--z-toast")]
    assert plot == sorted(set(plot))


def _root_value(name: str) -> str:
    """Return the value of a `:root` variable as written.

    Parameters
    ----------
    name : str
        The variable's name, with its leading `--`.

    Returns
    -------
    str
        Its value, trimmed.
    """
    match = re.search(rf"{re.escape(name)}\s*:\s*([^;]+);", _rule(":root"))
    assert match, name
    return match.group(1).strip()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("--bg-paper", figure.PAPER_COLOR),
        ("--border-frame", figure.FRAME_COLOR),
        ("--bg-zone", "#f0f2f5"),
        ("--border-separator", "#e4e4e4"),
    ],
)
def test_colors_of_the_figure_and_around_it(name: str, value: str) -> None:
    """The page's paper and frame are the figure's (`ddviz.server.figure`); the drop zones are gray beside the white figure, the right column apart by a faint line."""
    assert _root_value(name) == value
