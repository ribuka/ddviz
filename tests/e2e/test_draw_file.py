"""E2E: the file of the drawing settings, saved from the graph's page and applied by a server opened with it (Issue #287, #345).

The window's chooser, which opens the file and the data, is checked in
`tests/desktop/test_window.py`; here a server is started with the file's
content (`create_app(initial_draw=...)`) as the window starts it.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Page, Route, expect

from ddviz.server.settings_store import SettingsStore
from ddviz.shared.drawfile import parse
from tests.e2e.conftest import TOKEN, close_start_table, make_app, served
from tests.e2e.test_app_menu import FAKE_API, GEOMETRY, open_item, popups
from tests.e2e.test_column_menu import item as column_item
from tests.e2e.test_column_menu import open_menu as open_column_menu
from tests.e2e.test_favorites import set_line
from tests.e2e.test_flag_columns import create, made
from tests.e2e.test_join_dialog import (
    join_dialog,
    joined_marks,
    pick,
    pick_added,
    read_source,
    run_join,
)
from tests.e2e.test_plot_image_copy import open_menu as open_plot_menu
from tests.e2e.test_scatter import drop_on_filters, place, wait_idle, watch_errors
from tests.e2e.test_selection_flag_columns import select, summary
from tests.e2e.test_selection_table import table_cells
from tests.e2e.test_undo import REDO, UNDO, chip_names, press, x_and_y

pytestmark = pytest.mark.e2e

# The title bar's `File` item, in the window.
SAVE_MENU_ITEM = "Save drawing settings…"
# Stands in for the window's `save_draw_file`: records the file's content.
FAKE_SAVE = """
window.savedDrawFiles = [];
window.pywebview.api.save_draw_file = async (text) => {
  window.savedDrawFiles.push(text);
  return { saved: "scatter.ddviz.json" };
};
"""


def set_marker_size(page: Page, size: int) -> None:
    """Pick the size of every series' markers in the points' menu, and wait for its plot."""
    page.locator('#elements .element[data-element="points"]').click(button="right")
    with page.expect_request("**/api/plot"):
        page.locator(".shape-menu").get_by_text(f"{size} px", exact=True).click()
    wait_idle(page)


def drawn_file(page: Page) -> dict:
    """Return the file of the drawing settings the window's `File → Save drawing settings…` saves (`window.ddvizDrawFile`)."""
    text = page.evaluate("window.ddvizDrawFile()")
    assert text is not None
    return json.loads(text)


def saved_file(page: Page) -> dict:
    """Draw x against y with 9 px markers and return the file of its drawing settings."""
    x_and_y(page)
    set_marker_size(page, 9)
    return drawn_file(page)


@contextmanager
def opened_with(
    page: Page,
    content: dict,
    tmp_path: Path,
    scatter_path: Path,
    settings_store: SettingsStore,
) -> Generator[str]:
    """Serve the input again, opened with the file `content`, as the window does (its title bar holds the buttons of undo and redo, Issue #521); leave its page before it stops."""
    app = make_app(tmp_path, scatter_path, settings_store, True, content)
    page.add_init_script(GEOMETRY)
    page.add_init_script(FAKE_API)
    with served(app) as url:
        try:
            yield f"{url}/?token={TOKEN}"
        finally:
            page.goto("about:blank")


def test_a_saved_file_draws_the_same_graph_again(
    page: Page, app_page: Page, tmp_path: Path, scatter_path: Path, settings_store: SettingsStore
) -> None:
    """The file saved holds the zones, the size, the filter card, a reference line and the columns; a server opened with it draws them, with no step to undo, and opens no table (Issue #629)."""
    errors = watch_errors(page)
    expect(app_page.locator("#columns .column").first).to_be_visible()
    # Nothing drawn: nothing to save.
    assert page.evaluate("window.ddvizCanSaveDrawFile()") is False
    x_and_y(page)
    set_marker_size(page, 9)
    drop_on_filters(page, page.locator("#columns .column").filter(has=page.get_by_text("label", exact=True)), 1)
    wait_idle(page)
    set_line(page, "0.5")
    content = drawn_file(page)
    assert content["format"] == "ddviz-draw-settings"
    assert content["version"] == 12
    assert content["source"] == {
        "paths": [str(scatter_path)],
        "relative": None,
        "recursive": False,
        "join": None,
        "flags": [],
    }
    assert content["columns"] == {"label": "categorical", "x": "numeric", "y": "numeric"}
    settings = content["settings"]
    assert settings["zones"]["encoding"]["x"] == ["x"]
    assert settings["zones"]["encoding"]["y"] == ["y"]
    assert settings["options"]["shapeSize"] == 9
    assert [[line["type"], line["value"]] for line in dict(settings["axes"]["dialog"])["y"]["lines"]] == [["value", 0.5]]
    # The chooser reads what the page saved (`SETTINGS_SHAPE`).
    assert parse(json.dumps(content)).content == content
    assert errors == []

    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_request("**/api/plot") as request:
            page.goto(url)
        body = request.value.post_data_json
        assert body["encoding"]["x"] == ["x"]
        assert body["encoding"]["y"] == ["y"]
        assert body["shape_size"] == 9
        wait_idle(page)
        assert chip_names(page, "x") == ["x"]
        assert chip_names(page, "y") == ["y"]
        expect(page.locator(".filter-card")).to_have_count(1)
        expect(page.locator("#empty")).to_be_hidden()
        # The file starts on its graph, not on the table of every row.
        expect(page.locator("#table")).to_be_hidden()
        expect(page.locator(".activity-table")).to_have_attribute("aria-pressed", "false")
        # The settings read are the first step: nothing to undo.
        expect(page.get_by_role("button", name=UNDO)).to_be_disabled()
        expect(page.get_by_role("button", name=REDO)).to_be_disabled()
        expect(page.locator("#toasts .toast")).to_have_count(0)


def test_the_first_plot_of_a_file_holds_its_filter_conditions(
    page: Page, app_page: Page, tmp_path: Path, scatter_path: Path, settings_store: SettingsStore
) -> None:
    """The first plot of a file sends the conditions of its filter cards (Issue #342): a range, ticked levels and ticked candidates of a column searched; the pane shows them and nothing is plotted again."""
    content = saved_file(app_page)
    nulls = {"range": True, "pick": False, "contains": False, "listed": False}

    def card(name: str, numeric: bool, **more: object) -> dict:
        entry = {"name": name, "numeric": numeric, "range": None, "levels": [], "contains": ""}
        return {**entry, "nulls": nulls, "mode": "pick", "query": "", "order": "name", **more}

    content["settings"]["filters"] = [
        card("x", True, range=[-1, 1]),
        card("color", False, levels=["a", "b"]),
        card("label", False, levels=["r1", "r2"], query="r", order="count"),
    ]
    content["columns"] |= {"color": "categorical", "label": "categorical"}
    errors = watch_errors(page)
    plots: list[dict] = []
    page.on("request", lambda r: plots.append(r.post_data_json) if r.url.endswith("/api/plot") else None)

    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        page.goto(url)
        expect(page.locator("#empty")).to_be_hidden()
        wait_idle(page)
        assert [body["filters"] for body in plots] == [
            [
                {"column": "color", "levels": ["a", "b"]},
                {"column": "label", "levels": ["r1", "r2"]},
                {"column": "x", "range": [-1, 1], "nulls": True},
            ]
        ]
        expect(page.locator(".filter-card")).to_have_count(3)
        expect(page.locator("#filters .filter-summary")).to_contain_text("（3）")
        # The settings read are the first step: nothing to undo.
        expect(page.get_by_role("button", name=UNDO)).to_be_disabled()
        page.wait_for_timeout(600)
        assert len(plots) == 1

        # The first step holds them too: removing a card and undoing it plots them again.
        color = page.locator(".filter-card").filter(has=page.locator(".filter-card-name", has_text="color"))
        with page.expect_request("**/api/overview") as request:
            color.locator(".filter-card-remove").click()
        assert [f["column"] for f in request.value.post_data_json["filters"]] == ["label", "x"]
        wait_idle(page)
        assert press(page, "Control+z")["filters"] == plots[0]["filters"]
        expect(page.locator(".filter-card")).to_have_count(3)
        expect(page.get_by_role("button", name=UNDO)).to_be_disabled()
        assert errors == []


def test_a_column_the_data_lacks_is_left_out_with_a_warning(
    page: Page, app_page: Page, tmp_path: Path, scatter_path: Path, settings_store: SettingsStore
) -> None:
    """The settings' color column the data lacks is drawn without, and the toast names it."""
    content = saved_file(app_page)
    zones = content["settings"]["zones"]
    zones["encoding"]["color"] = "gone"
    zones["numeric"] = sorted([*zones["numeric"], ["gone", False]])
    zones["temporal"] = sorted([*zones["temporal"], ["gone", None]])
    content["columns"]["gone"] = "categorical"

    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_request("**/api/plot") as request:
            page.goto(url)
        assert request.value.post_data_json["encoding"]["color"] is None
        wait_idle(page)
        expect(page.locator('.zone[data-role="color"] .chip')).to_have_count(0)
        assert chip_names(page, "x") == ["x"]
        expect(page.locator("#toasts .toast")).to_contain_text(
            "描画設定のうち、データに無い列か種類の違う列を外しました：gone"
        )
        expect(page.get_by_role("button", name=UNDO)).to_be_disabled()


def test_a_file_that_fails_to_plot_leaves_the_empty_graph_as_the_first_step(
    page: Page, app_page: Page, tmp_path: Path, scatter_path: Path, settings_store: SettingsStore
) -> None:
    """A failed first plot goes back to the empty graph with nothing to undo; the edits after it undo back to it."""
    content = saved_file(app_page)
    failed: list[str] = []

    def fail_first(route: Route) -> None:
        if failed:
            route.continue_()
        else:
            failed.append(route.request.url)
            route.fulfill(status=500, body="broken")

    page.route("**/api/plot", fail_first)
    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        page.goto(url)
        expect(page.locator("#status")).to_contain_text("broken")
        assert len(failed) == 1
        expect(page.locator('.zone[data-role="x"] .chip')).to_have_count(0)
        expect(page.locator('.zone[data-role="y"] .chip')).to_have_count(0)
        undo = page.get_by_role("button", name=UNDO)
        expect(undo).to_be_disabled()

        x_and_y(page)
        expect(undo).to_be_enabled()
        # x alone (the histograms of X alone, Issue #460) was a step of its
        # own, then x and y.
        assert press(page, "Control+z")["encoding"]["y"] == []
        expect(page.locator('.zone[data-role="y"] .chip')).to_have_count(0)
        page.keyboard.press("Control+z")
        expect(page.locator('.zone[data-role="x"] .chip')).to_have_count(0)
        expect(undo).to_be_disabled()


# The texts of the status bar and of the overlay of a conversion shown, each
# time they change: a message replaced soon after is still seen. The overlay
# shown or hidden, and the answer of `/api/join`, are logged in their order.
WATCH_STATUS = """
window.statusTexts = [];
window.overlayTexts = [];
window.overlayLog = [];
new MutationObserver(() => {
  const status = document.getElementById("status");
  if (status && window.statusTexts.at(-1) !== status.textContent) window.statusTexts.push(status.textContent);
  const overlay = document.getElementById("converting");
  const text = overlay && !overlay.hidden ? overlay.textContent.trim() : null;
  if (text && window.overlayTexts.at(-1) !== text) window.overlayTexts.push(text);
  const state = overlay === null ? null : overlay.hidden ? "hidden" : "shown";
  const last = window.overlayLog.findLast((entry) => entry !== "joined");
  if (state !== null && state !== (last ?? "hidden")) window.overlayLog.push(state);
}).observe(document, { subtree: true, childList: true, characterData: true, attributes: true });
const fetched = window.fetch;
window.fetch = async (...args) => {
  const response = await fetched(...args);
  if (String(args[0]) === "/api/join") window.overlayLog.push("joined");
  return response;
};
"""
DROPPED_SCORE = "描画設定のうち、データに無い列か種類の違う列を外しました：score"


def test_a_file_joined_joins_again_and_draws_its_joined_columns(
    page: Page,
    app_page: Page,
    tmp_path: Path,
    scatter_path: Path,
    settings_store: SettingsStore,
    join_paths: list[Path],
) -> None:
    """A graph of a joined column on X and in a filter saves its join (#345); a server opened with the file joins again, lists the joined columns and draws the same graph, with no toast."""
    errors = watch_errors(page)
    expect(page.locator("#columns .column").first).to_be_visible()
    page.wait_for_function("window.ddvizCanJoin()")
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press("Control+j")
    read_source(page, join_paths)
    pick(page, 0, 0, "lab", "label")
    run_join(page)
    place(page, "score", "x")
    place(page, "y", "y")
    drop_on_filters(page, page.locator("#columns .column").filter(has=page.get_by_text("score", exact=True)), 1)
    wait_idle(page)
    content = drawn_file(page)
    assert content["source"]["join"] == {
        "paths": [str(p) for p in join_paths],
        "recursive": False,
        "relative": None,
        "kind": "key",
        "keys": [{"left": "label", "right": "label"}],
        "columns": None,
        "same_names": "skip_equal",
    }
    assert content["columns"] == {"score": "numeric", "y": "numeric"}
    assert parse(json.dumps(content)).content == content
    # A range of the card, which the first plot must hold.
    (card,) = content["settings"]["filters"]
    card["range"] = [0, 50]
    # The table joined, as the chooser hands it once picked elsewhere: its
    # columns are not read yet, whose progress comes while it is joined.
    moved = tmp_path / "moved"
    moved.mkdir()
    for path in join_paths:
        shutil.copy(path, moved / path.name)
    content["source"]["join"]["paths"] = [str(moved / p.name) for p in join_paths]
    page.add_init_script(WATCH_STATUS)

    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_request("**/api/plot") as request:
            page.goto(url)
        body = request.value.post_data_json
        assert body["encoding"]["x"] == ["score"]
        assert [(f["column"], f["range"]) for f in body["filters"]] == [("score", [0, 50])]
        wait_idle(page)
        assert chip_names(page, "x") == ["score"]
        assert chip_names(page, "y") == ["y"]
        expect(page.locator(".filter-card .filter-card-name")).to_have_text(["score"])
        expect(page.locator("#columns .column .joined")).to_have_count(5)
        expect(page.locator("#empty")).to_be_hidden()
        expect(page.get_by_role("button", name=UNDO)).to_be_disabled()
        expect(page.locator("#toasts .toast")).to_have_count(0)
        assert page.evaluate("window.ddvizCanJoin()") is False
        # The overlay told of the join and stayed until it was answered,
        # through the progress of reading the table's columns.
        assert page.evaluate("window.overlayTexts")[0] == "結合しています…"
        log = page.evaluate("window.overlayLog")
        assert log[: log.index("joined") + 1] == ["shown", "joined"], log
        assert errors == []


def test_a_file_joined_with_columns_picked_joins_them_again(
    page: Page,
    app_page: Page,
    tmp_path: Path,
    scatter_path: Path,
    settings_store: SettingsStore,
    join_paths: list[Path],
) -> None:
    """A join of `score` alone (`選んだ列だけ`) saves its columns; a server opened with the file joins `score` alone again and draws it on X (Issue #358)."""
    page = app_page
    expect(page.locator("#columns .column").first).to_be_visible()
    page.wait_for_function("window.ddvizCanJoin()")
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press("Control+j")
    read_source(page, join_paths)
    pick(page, 0, 0, "lab", "label")
    join_dialog(page).get_by_label("選んだ列だけ").check()
    pick_added(page, 0, "sco", "score")
    run_join(page, "2 列を結合しました。")
    place(page, "score", "x")
    place(page, "y", "y")
    wait_idle(page)
    content = drawn_file(page)
    assert content["source"]["join"]["columns"] == ["score"]
    assert content["source"]["join"]["same_names"] is None

    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_request("**/api/join") as joined, page.expect_request("**/api/plot") as plotted:
            page.goto(url)
        assert joined.value.post_data_json == {
            "kind": "key",
            "keys": [{"left": "label", "right": "label"}],
            "columns": ["score"],
            "same_names": None,
        }
        assert plotted.value.post_data_json["encoding"]["x"] == ["score"]
        wait_idle(page)
        expect(page.locator("#columns .column .joined")).to_have_count(2)
        assert [name for name, _, _ in joined_marks(page)] == ["_joined", "score"]


def test_a_file_joined_on_skip_equal_compares_again(
    page: Page,
    app_page: Page,
    tmp_path: Path,
    scatter_path: Path,
    settings_store: SettingsStore,
    equal_paths: list[Path],
) -> None:
    """A join without touching the radios (`中身が違えば保持`) saves ``"skip_equal"``; a server opened with the file joins with it again and lists the same joined columns (Issue #359, #378)."""
    page = app_page
    expect(page.locator("#columns .column").first).to_be_visible()
    page.wait_for_function("window.ddvizCanJoin()")
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press("Control+j")
    read_source(page, equal_paths, "2 ファイル・1,500 行・6 列")
    pick(page, 0, 0, "lab", "label")
    run_join(page, "元の表と名前も中身も同じ 1 列は保持しませんでした。")
    marks = joined_marks(page)
    place(page, "score", "x")
    place(page, "y", "y")
    wait_idle(page)
    content = drawn_file(page)
    assert content["source"]["join"]["same_names"] == "skip_equal"

    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_request("**/api/join") as joined, page.expect_request("**/api/plot"):
            page.goto(url)
        assert joined.value.post_data_json == {
            "kind": "key",
            "keys": [{"left": "label", "right": "label"}],
            "columns": None,
            "same_names": "skip_equal",
        }
        wait_idle(page)
        expect(page.locator("#columns .column .joined")).to_have_count(len(marks))
        assert joined_marks(page) == marks


def test_a_join_that_fails_opens_the_file_without_it(
    page: Page,
    app_page: Page,
    tmp_path: Path,
    scatter_path: Path,
    settings_store: SettingsStore,
    join_paths: list[Path],
) -> None:
    """With its keys repeated in the table joined, the join fails: the status bar tells why, and the graph draws without the joined column, which the toast names."""
    content = saved_file(app_page)
    content["source"]["join"] = {
        "paths": [str(p) for p in join_paths],
        "recursive": False,
        "relative": None,
        "kind": "key",
        "keys": [{"left": "label", "right": "label"}],
        "columns": None,
        "same_names": "skip_equal",
    }
    nulls = {"range": True, "pick": False, "contains": False, "listed": False}
    content["settings"]["filters"] = [
        {"name": "score", "numeric": True, "range": [0, 50], "levels": [], "contains": "", "nulls": nulls,
         "mode": "pick", "query": "", "order": "name"},
    ]
    content["columns"]["score"] = "numeric"
    # r0 to r499 again: the labels repeat in the table joined.
    pl.DataFrame(
        {"label": [f"r{i}" for i in range(500)], "color": ["a"] * 500, "score": [0.0] * 500}
    ).write_parquet(join_paths[1])
    page.add_init_script(WATCH_STATUS)

    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_request("**/api/plot") as request:
            page.goto(url)
        assert request.value.post_data_json["filters"] == []
        wait_idle(page)
        texts = page.evaluate("window.statusTexts")
        prefix = "エラー: 描画設定の結合ができませんでした（結合する表でキーが重複しています："
        assert any(text.startswith(prefix) for text in texts), texts
        expect(page.locator("#toasts .toast-text").filter(has_text=DROPPED_SCORE)).to_be_visible()
        expect(page.locator(".filter-card")).to_have_count(0)
        assert chip_names(page, "x") == ["x"]
        expect(page.locator("#columns .column .joined")).to_have_count(0)
        expect(page.locator("#empty")).to_be_hidden()


@pytest.mark.parametrize("desktop", [True])
def test_the_window_saves_the_file_from_its_menu(page: Page, app_page: Page) -> None:
    """`File` has `Save drawing settings…` below `New`, disabled on the empty graph; once drawn it hands the file to the window."""
    page.add_init_script(GEOMETRY)
    page.add_init_script(FAKE_API)
    page.add_init_script(FAKE_SAVE)
    page.reload()
    close_start_table(page)
    expect(page.locator("#columns .column").first).to_be_visible()
    open_item(page, "File")
    assert popups(page) == [["File", "Edit", "Data", "Help"], ["New", SAVE_MENU_ITEM, "Save table as Parquet…", "Quit"]]
    expect(page.locator(".titlebar-popup .titlebar-item").filter(has_text=SAVE_MENU_ITEM)).to_be_disabled()
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")

    x_and_y(page)
    open_item(page, "File", SAVE_MENU_ITEM)
    page.wait_for_function("window.savedDrawFiles.length === 1")
    content = json.loads(page.evaluate("window.savedDrawFiles[0]"))
    assert content["settings"]["zones"]["encoding"]["x"] == ["x"]
    assert content["source"]["paths"][0].endswith(".parquet")
    expect(page.locator("#toasts .toast")).to_contain_text("描画設定を保存しました（scatter.ddviz.json）")


# ---- the flag columns (Issue #387) ----


def flagged_file(page: Page) -> dict:
    """Draw x against y colored by the flag of x by >= 0 made in its dialog; return the file of its drawing settings."""
    x_and_y(page)
    create(page, "x", "0")
    made(page, "x_ge_0")
    with page.expect_response("**/api/plot"):
        open_column_menu(page, "x_ge_0")
        column_item(page, "Add to Color").click()
    wait_idle(page)
    return drawn_file(page)


def test_a_file_with_a_flag_makes_it_again(
    page: Page, app_page: Page, tmp_path: Path, scatter_path: Path, settings_store: SettingsStore
) -> None:
    """The file keeps the flag's definition; opened, the flag is made again, marked in the list, and its first plot colors by it."""
    content = flagged_file(app_page)
    assert content["source"]["flags"] == [
        {"kind": "condition", "column": "x", "op": "ge", "value": 0, "labels": [">= 0", "< 0"], "name": "x_ge_0"}
    ]
    assert content["columns"]["x_ge_0"] == "categorical"
    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_request("**/api/plot") as request:
            page.goto(url)
        assert request.value.post_data_json["encoding"]["color"] == "x_ge_0"
        wait_idle(page)
        assert chip_names(page, "color") == ["x_ge_0"]
        row = page.locator("#columns .column").last
        expect(row).to_have_attribute("data-name", "x_ge_0")
        expect(row.locator(".flag")).to_have_text("F")


def test_a_flag_that_cannot_be_made_is_left_out(
    page: Page, app_page: Page, tmp_path: Path, scatter_path: Path, settings_store: SettingsStore
) -> None:
    """A flag of a column the data lacks is told in the status bar, and the color it was is left out with a warning."""
    content = flagged_file(app_page)
    content["source"]["flags"][0]["column"] = "gone"
    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_request("**/api/plot") as request:
            page.goto(url)
        assert request.value.post_data_json["encoding"]["color"] is None
        wait_idle(page)
        expect(page.locator("#toasts .toast")).to_contain_text(
            [
                "描画設定のフラグを作れませんでした（x_ge_0：列がありません：gone）",
                "描画設定のうち、データに無い列か種類の違う列を外しました：x_ge_0",
            ]
        )
        assert chip_names(page, "color") == []


def test_a_file_keeps_the_values_and_the_name_of_a_flag(
    page: Page, app_page: Page, tmp_path: Path, scatter_path: Path, settings_store: SettingsStore
) -> None:
    """A flag of a categorical column with values and a name typed in is kept as made, and made again under its name with its values."""
    x_and_y(app_page)
    open_column_menu(app_page, "color")
    column_item(app_page, "Create flag…").click()
    root = app_page.locator("#flag")
    root.locator(".flag-value").fill("a")
    root.locator(".flag-held").fill("A")
    root.locator(".flag-other").fill("not A")
    root.locator(".flag-name").fill("is_a")
    root.locator(".flag-create").click()
    made(app_page, "is_a")
    with app_page.expect_response("**/api/plot"):
        open_column_menu(app_page, "is_a")
        column_item(app_page, "Add to Color").click()
    wait_idle(app_page)
    content = drawn_file(app_page)
    assert content["source"]["flags"] == [
        {"kind": "condition", "column": "color", "op": "eq", "value": "a", "labels": ["A", "not A"], "name": "is_a"}
    ]
    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_request("**/api/plot") as request:
            page.goto(url)
        assert request.value.post_data_json["encoding"]["color"] == "is_a"
        wait_idle(page)
        expect(page.locator("#legend .legend-item .legend-name")).to_have_text(["A", "not A", "(null)"])


# ---- the flags of the selected rows (Issue #464) ----


def table_column(page: Page, column: str) -> list:
    """Return the cells of `column` in the rows the selection table draws, the table raised to the whole plot area."""
    table = page.locator("#table")
    if "maximized" not in (table.get_attribute("class") or ""):
        page.locator("#table .table-up").click()
    return table_cells(page, column)


def select_all(page: Page) -> None:
    """Select a box just inside the first panel's ranges (`select`)."""
    corners = page.evaluate(
        """() => {
          const { xaxis, yaxis } = document.getElementById("plot")._fullLayout;
          const inside = ([lo, hi], at) => lo + (hi - lo) * at;
          return [0.01, 0.99].map((at) => [inside(xaxis.range, at), inside(yaxis.range, at)]);
        }"""
    )
    select(page, *corners)


def test_a_file_with_a_flag_of_the_selected_rows_paints_it_again(
    page: Page, app_page: Page, tmp_path: Path, scatter_path: Path, settings_store: SettingsStore
) -> None:
    """A flag of two boxes painted over, on Color, is kept with its steps; opened, it is made again with the same levels and values."""
    x_and_y(app_page)
    select(app_page, (-1.0, -1.0), (0.0, 0.0))
    open_plot_menu(app_page)
    app_page.locator(".plot-menu .scale-menu-item", has_text="Create flag from selection…").click()
    root = app_page.locator("#selection-flag")
    root.get_by_role("button", name="Create").click()
    made(app_page, "selection")
    with app_page.expect_response("**/api/plot"):
        open_column_menu(app_page, "selection")
        column_item(app_page, "Add to Color").click()
    wait_idle(app_page)
    select(app_page, (-0.5, -0.5), (1.0, 1.0))
    app_page.locator("#table .table-flag").click()
    root.get_by_role("textbox", name="Name").fill("selection")
    root.get_by_role("textbox", name="選んだ行").fill("B")
    with app_page.expect_response("**/api/plot"):
        root.get_by_role("button", name="Merge").click()
    wait_idle(app_page)
    legend = ["B", "selected", "unselected"]
    expect(app_page.locator("#legend .legend-item .legend-name")).to_have_text(legend)
    levels = summary(app_page, "selection")
    select_all(app_page)
    values = table_column(app_page, "selection")
    assert set(values) == set(legend)
    content = drawn_file(app_page)
    (flag,) = content["source"]["flags"]
    assert (flag["kind"], flag["name"], flag["base"]) == ("selection", "selection", "unselected")
    assert [step["label"] for step in flag["steps"]] == ["selected", "B"]
    assert content["columns"]["selection"] == "categorical"
    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_request("**/api/plot") as request:
            page.goto(url)
        assert request.value.post_data_json["encoding"]["color"] == "selection"
        wait_idle(page)
        expect(page.locator("#legend .legend-item .legend-name")).to_have_text(legend)
        assert summary(page, "selection") == levels
        select_all(page)
        # The same rows from the top; the window may draw more or fewer.
        again = table_column(page, "selection")
        shared = min(len(again), len(values))
        assert shared > 0
        assert again[:shared] == values[:shared]


def test_a_flag_by_expression_of_numbers_once_categorical_is_left_out(
    page: Page, app_page: Page, tmp_path: Path, scatter_path: Path, settings_store: SettingsStore
) -> None:
    """A file whose flag by expression of numbers was a categorical Color (saved before Issue #534) opens: the flag is made again as a numeric column, the Color is left out with the warning, and the rest applies."""
    content = flagged_file(app_page)
    content["source"]["flags"] = [{"kind": "expression", "expr": 'pl.col("x") + 1', "name": "x_ge_0"}]
    assert content["columns"]["x_ge_0"] == "categorical"
    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_request("**/api/plot") as request:
            page.goto(url)
        assert request.value.post_data_json["encoding"]["color"] is None
        wait_idle(page)
        row = page.locator("#columns .column").last
        expect(row).to_have_attribute("data-name", "x_ge_0")
        expect(row.locator(".flag")).to_have_text("F")
        expect(row.locator(".column-type")).to_have_text("#")
        expect(page.locator("#toasts .toast")).to_contain_text(
            "描画設定のうち、データに無い列か種類の違う列を外しました：x_ge_0"
        )
        assert chip_names(page, "color") == []
        assert (chip_names(page, "x"), chip_names(page, "y")) == (["x"], ["y"])
