"""The title bar's colors from the OS's app mode in the registry (`ddviewer.desktop.theme`)."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

import pytest

from ddviewer.desktop.theme import (
    APP_MODE_VALUE,
    DARK,
    LIGHT,
    PERSONALIZE_KEY,
    caption_colors,
)

HKCU = object()


class _FakeWinreg:
    """The part of ``winreg`` that `caption_colors` uses, over the values of `PERSONALIZE_KEY`; None stands for a key that is not there."""

    HKEY_CURRENT_USER = HKCU

    def __init__(self, values: dict[str, object] | None) -> None:
        self.values = values

    @contextmanager
    def OpenKey(self, root: object, key: str) -> Generator[str]:
        if root is not HKCU or key != PERSONALIZE_KEY or self.values is None:
            raise FileNotFoundError(2, "The system cannot find the file specified")
        yield key

    def QueryValueEx(self, handle: str, name: str) -> tuple[object, int]:
        if name not in self.values:
            raise FileNotFoundError(2, "The system cannot find the file specified")
        return self.values[name], 4


@pytest.mark.parametrize(
    ("values", "colors"),
    [
        ({APP_MODE_VALUE: 1}, LIGHT),
        ({APP_MODE_VALUE: 0}, DARK),
        ({}, LIGHT),
        (None, LIGHT),
        ({APP_MODE_VALUE: "0"}, LIGHT),
    ],
    ids=["light", "dark", "no-value", "no-key", "not-a-number"],
)
def test_the_app_mode_chooses_the_colors(values: dict[str, object] | None, colors: object) -> None:
    """0 is dark; 1 is light, and so is a mode that cannot be read."""
    assert caption_colors(_FakeWinreg(values)) == colors


def test_the_dark_row_has_dark_buttons() -> None:
    """The dark colors draw the buttons' symbols for a dark row; the light ones for a light row."""
    assert (DARK.dark, LIGHT.dark) == (True, False)
    assert (DARK.row, LIGHT.row) == (0x0028211C, 0x00F3F3F3)
