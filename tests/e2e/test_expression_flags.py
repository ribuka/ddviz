"""E2E: the flags by expression (Issue #404, #414, #418, #444): opened with Ctrl+Shift+J, an error told where it is and how to write it, a check once nothing is wrong, the list of what may be written, made and placed on Color, and made again from the file of the drawing settings, whose expression outside the allow list is refused unrun."""

from __future__ import annotations

from pathlib import Path

import pytest
from playwright.sync_api import Locator, Page, expect

from ddviz.server.settings_store import SettingsStore
from tests.e2e.test_draw_file import drawn_file, opened_with
from tests.e2e.test_flag_columns import LEGEND_NAMES, color_by, listed, made
from tests.e2e.test_scatter import wait_idle, watch_errors
from tests.e2e.test_undo import chip_names, x_and_y

pytestmark = pytest.mark.e2e

UNGROUPED = '比較を & や | でつなぐときは、比較をそれぞれ ( ) で囲んでください。例：(pl.col("a") >= 1) & (pl.col("b") >= 1)'
EXPR = 'pl.when((pl.col("x") > 0) & (pl.col("color") == "a"))\n  .then(pl.lit("pos-a"))\n  .otherwise(pl.lit("other"))'


def open_dialog(page: Page) -> Locator:
    """Open the dialog with Ctrl+Shift+J, the focus out of any field."""
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press("Control+Shift+J")
    dialog = page.locator("#flag-expression")
    expect(dialog).to_be_visible()
    return dialog


def make(page: Page) -> None:
    """Make the flag `EXPR` named ``xa`` in its dialog, wrong expressions typed first (comparisons joined without parentheses told how to write them), and put it on Color."""
    dialog = open_dialog(page)
    field = dialog.locator(".flag-expression-text")
    dialog.locator(".flag-expression-name").fill("xa")
    field.fill('pl.col("x")\n  .mean()')
    expect(dialog.locator(".flag-expression-problem")).to_have_text("2 行 4 文字目：.mean は使えません（ほかの行を読むため）")
    expect(dialog.locator(".flag-create")).to_be_disabled()
    dialog.locator(".flag-expression-problem").click()
    assert field.evaluate("(f) => f.value.slice(f.selectionStart, f.selectionEnd)") == "mean"
    field.fill('(pl.col("x") > 0 & pl.col("color") == "a")')
    expect(dialog.locator(".flag-expression-problem")).to_have_text(f"1 行 2 文字目：{UNGROUPED}")
    field.fill(EXPR)
    expect(dialog.locator(".flag-expression-ok")).to_be_visible()
    expect(dialog.locator(".flag-create")).to_be_enabled()
    dialog.locator(".flag-create").click()
    made(page, "xa")
    color_by(page, "xa")


def test_a_flag_by_expression_is_made_and_colors_the_graph(app_page: Page) -> None:
    """Ctrl+Shift+J opens the dialog; a method out of the allow list is told at its place; the flag made is marked with its expression and colors the graph."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    make(page)
    expect(listed(page).last.locator(".flag")).to_have_attribute("title", f"式：{EXPR}")
    expect(page.locator(LEGEND_NAMES)).to_have_text(["other", "pos-a"])
    assert errors == []


def test_a_flag_by_expression_is_made_again_from_the_file(
    page: Page, app_page: Page, tmp_path: Path, scatter_path: Path, settings_store: SettingsStore
) -> None:
    """The file keeps the expression; opened, the flag is made again and colors the first plot; an expression outside the allow list is told in the status bar, unrun."""
    x_and_y(app_page)
    make(app_page)
    content = drawn_file(app_page)
    assert content["source"]["flags"] == [{"kind": "expression", "expr": EXPR, "name": "xa"}]
    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_request("**/api/plot") as request:
            page.goto(url)
        assert request.value.post_data_json["encoding"]["color"] == "xa"
        wait_idle(page)
        assert chip_names(page, "color") == ["xa"]
        expect(page.locator(LEGEND_NAMES)).to_have_text(["other", "pos-a"])
    content["source"]["flags"][0]["expr"] = '__import__("os").system("exit 1")'
    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_request("**/api/plot") as request:
            page.goto(url)
        assert request.value.post_data_json["encoding"]["color"] is None
        wait_idle(page)
        expect(page.locator("#toasts .toast")).to_contain_text(
            ["描画設定のフラグを作れませんでした（xa：.system は使えません）"]
        )


def test_the_list_shows_a_method_that_makes_a_flag(app_page: Page) -> None:
    """The ? button lists what may be written, ``.ge`` among the methods; a flag written with it is made (Issue #414)."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    dialog = open_dialog(page)
    dialog.locator(".flag-help-button").click()
    item = dialog.locator(".flag-help-item").filter(has=page.get_by_text(".ge", exact=True))
    expect(item).to_contain_text("以上（>= と同じ）")
    dialog.locator(".flag-expression-name").fill("x_ge")
    dialog.locator(".flag-expression-text").fill('pl.col("x").ge(0)')
    expect(dialog.locator(".flag-expression-ok")).to_be_visible()
    dialog.locator(".flag-create").click()
    made(page, "x_ge")
    assert errors == []


def test_a_flag_by_a_piece_of_a_split(app_page: Page) -> None:
    """The ? button lists ``.list.get``; a flag of a piece of ``str.split`` is made though most rows lack it (null), and colors the graph (Issue #444)."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    dialog = open_dialog(page)
    dialog.locator(".flag-help-button").click()
    item = dialog.locator(".flag-help-item").filter(has=page.get_by_text(".list.get", exact=True))
    expect(item).to_contain_text("n 番目の要素")
    dialog.locator(".flag-expression-name").fill("tail")
    dialog.locator(".flag-expression-text").fill('pl.col("label").str.split("-").list.get(1).fill_null(pl.lit("none"))')
    expect(dialog.locator(".flag-expression-ok")).to_be_visible()
    dialog.locator(".flag-create").click()
    made(page, "tail")
    color_by(page, "tail")
    # The rows ``r<n>`` lack a piece after "-"; ``null-x``, ``inf-x`` and ``null-color`` have one.
    expect(page.locator(LEGEND_NAMES)).to_have_text(["color", "none", "x"])
    assert errors == []
