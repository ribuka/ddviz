"""The items of the Preferences dialog, and what the dialog reads and saves through the window.

The dialog itself is ``static/js/preferences.js``; it draws the items of
`ITEMS` in their order and checks the inputs by their ``input``. Every
setting (`ddviz.server.settings.setting_keys`) is an item, or is in
`EXCLUDED` with the reason; ``config/settings.toml`` has every setting
(tests/server/test_preference_items.py checks the three agree).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

from ddviz.server.settings import IMAGE_COPY_DPIS, values_of
from ddviz.server.settings_store import SettingsStore

#: The groups of the dialog, in their order.
GROUPS = ("Graph", "Column list", "Table", "Workers", "Cache", "Hover", "Recently opened")

#: The message of a save that failed, before its reason.
SAVE_FAILED = "Could not save the settings: "


@dataclass(frozen=True)
class PreferenceItem:
    """An item of the Preferences dialog.

    Parameters
    ----------
    key : str
        Dotted key of the setting.
    group : str
        One of `GROUPS`.
    label : str
        Name shown.
    input : {"percent", "integer", "number", "choice"}
        ``"percent"``: a slider and a number from 0 to 100 % in steps of 1,
        saved divided by 100; ``"integer"``: an integer from `minimum`;
        ``"number"``: a finite number, fractions allowed, from `minimum`;
        ``"choice"``: one of `choices`.
    timing : str
        When the value takes effect, always shown.
    unit : str
        Unit shown after the input; empty for none.
    minimum : float
        Least value of an ``"integer"`` or a ``"number"``.
    above_minimum : bool
        A ``"number"`` must be above `minimum`, not equal to it.
    note : str
        Explanation shown under the item; empty for none.
    choices : tuple of int
        The values of a ``"choice"``, in the order shown.
    """

    key: str
    group: str
    label: str
    input: Literal["percent", "integer", "number", "choice"]
    timing: str
    unit: str = ""
    minimum: float = 0
    above_minimum: bool = False
    note: str = ""
    choices: tuple[int, ...] = ()


#: The items, in the order of the dialog (`docs/spec/ui-state.md`, "Preferences").
ITEMS = (
    PreferenceItem(
        "plot.legend.inactive_opacity",
        "Graph",
        "Opacity of inactive series",
        "percent",
        "Takes effect on Apply",
        unit="%",
        note="0% hides them, 100% draws them as active ones",
    ),
    PreferenceItem(
        "plot.max_levels",
        "Graph",
        "Maximum levels of color, symbol, and groups",
        "integer",
        "Takes effect from the next plot or filter change; the maximum number of Color intervals, on Apply",
        note="Applies to Color / Symbol / Facet column / Facet row / Wrap",
        minimum=1,
    ),
    PreferenceItem(
        "plot.max_axis_levels",
        "Graph",
        "Maximum levels of a categorical X or Y axis",
        "integer",
        "Takes effect from the next plot",
        minimum=1,
    ),
    PreferenceItem(
        "plot.image_copy.dpi",
        "Graph",
        "Resolution of Copy graph image",
        "choice",
        "Takes effect from the next image copy",
        unit="DPI",
        note="96 is the size on the screen, 300 is for printing",
        choices=tuple(sorted(IMAGE_COPY_DPIS)),
    ),
    PreferenceItem(
        "columns.max_listed",
        "Column list",
        "Maximum columns listed",
        "integer",
        "Updates the list on Apply",
        minimum=1,
    ),
    PreferenceItem(
        "columns.max_history",
        "Column list",
        "Search history entries",
        "integer",
        "Takes effect from the next time the history is shown or added to",
        minimum=1,
    ),
    PreferenceItem(
        "table.idle_minutes",
        "Table",
        "Time before the table stops its work",
        "integer",
        "Takes effect from the next read of the table",
        unit="min",
        note="Time without a read of the table. 0 stops it only when the table is hidden",
    ),
    PreferenceItem(
        "workers.idle_minutes",
        "Workers",
        "Time before the standby workers stop",
        "integer",
        "Takes effect after the next operation ends",
        unit="min",
        note="Time without any work. 0 keeps them running",
    ),
    PreferenceItem(
        "cache.max_gb",
        "Cache",
        "Maximum size of the column cache",
        "number",
        "Takes effect from the next cache cleanup",
        unit="GB",
    ),
    PreferenceItem(
        "cache.max_unused_days",
        "Cache",
        "Days to keep an unused cache",
        "number",
        "Takes effect from the next cache cleanup",
        unit="days",
    ),
    PreferenceItem(
        "hover.max_temp_gb",
        "Hover",
        "Maximum size of the hover's temporary files",
        "number",
        "Takes effect from the next plot; files already made are kept",
        unit="GB",
        above_minimum=True,
    ),
    PreferenceItem(
        "recent.max_entries",
        "Recently opened",
        "Maximum recently opened items",
        "integer",
        "Takes effect from the next time the list is shown or added to",
        minimum=1,
    ),
    PreferenceItem(
        "recent.max_days",
        "Recently opened",
        "Days to keep recently opened items",
        "integer",
        "Takes effect from the next time the list is shown or added to",
        unit="days",
        minimum=1,
    ),
)

#: Settings the dialog does not edit, with the reason.
EXCLUDED: dict[str, str] = {
    "workers.max_memory_ratio": (
        "Set by the administrator of a shared server in settings.toml, so that a user"
        " cannot raise it from the screen and squeeze the memory of other sessions"
    ),
    **dict.fromkeys(
        (
            "server.max_users",
            "server.max_heavy_jobs",
            "server.min_free_ratio",
            "server.low_memory_action",
            "server.low_memory_wait_seconds",
        ),
        "Set by the administrator of a shared server in settings.toml, so that a user"
        " cannot change from the screen how other users work",
    ),
    "plot.max_tabs": (
        "Set by the administrator of a shared server in settings.toml, as each tab keeps"
        " hover files and memory"
    ),
}


class Preferences:
    """What the Preferences dialog calls through the window (`ddviz.desktop.window._Api`).

    Parameters
    ----------
    store : SettingsStore
        The settings in effect, which the UI servers read too.
    """

    def __init__(self, store: SettingsStore) -> None:
        self.store = store

    def state(self) -> dict:
        """Return the items of the dialog and the values in effect.

        Returns
        -------
        dict
            ``{"groups", "items", "values"}``: `GROUPS`, `ITEMS` as dicts
            and the value of each item by its key.
        """
        return {
            "groups": list(GROUPS),
            "items": [asdict(item) for item in ITEMS],
            "values": self._values(),
        }

    def save(self, changes: dict) -> dict:
        """Save the changed values (`SettingsStore.save`).

        Parameters
        ----------
        changes : dict
            Value by key, of the items changed only.

        Returns
        -------
        dict
            ``{"values"}``, the values now in effect; or ``{"error"}`` with
            the message of a save that failed, which changed nothing.
        """
        if not isinstance(changes, dict):
            return {"error": f"{SAVE_FAILED}{changes!r}"}
        unknown = sorted(set(changes) - {item.key for item in ITEMS})
        if unknown:
            return {"error": f"{SAVE_FAILED}not editable: {unknown}"}
        try:
            self.store.save(changes)
        except (OSError, ValueError) as error:
            return {"error": f"{SAVE_FAILED}{error}"}
        return {"values": self._values()}

    def _values(self) -> dict:
        """Return the value in effect of each item by its key."""
        values = values_of(self.store.current)
        return {item.key: values[item.key] for item in ITEMS}
