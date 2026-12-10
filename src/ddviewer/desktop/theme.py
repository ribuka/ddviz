"""The colors of the Viewer's title bar, from the OS's app mode, read once as the window opens.

Windows keeps the app mode (Settings → Personalization → Colors, "Choose
your app mode") as ``AppsUseLightTheme`` under `PERSONALIZE_KEY` of
``HKEY_CURRENT_USER``: 0 for dark, 1 for light. The page's colors follow the
OS through CSS (``static/theme.css``) while the window is open; the caption
buttons' colors are given once (`ddcommon.desktop.titlebar.TitleBar`) and do
not follow a change made later (docs/viewer-spec.md, "タイトルバー").
"""

from __future__ import annotations

from types import ModuleType

from ddcommon.desktop.titlebar import CaptionColors

PERSONALIZE_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
APP_MODE_VALUE = "AppsUseLightTheme"
#: The row of the light theme: ``--viewer-titlebar-bg`` of ``static/theme.css`` (#f3f3f3).
LIGHT = CaptionColors(row=0x00F3F3F3, dark=False)
#: The row of the dark theme: ``--viewer-titlebar-bg`` in dark (#1c2128, as 0x00BBGGRR).
DARK = CaptionColors(row=0x0028211C, dark=True)


def caption_colors(winreg: ModuleType | None = None) -> CaptionColors:
    """Return the title bar's colors for the OS's app mode: `DARK` when it is dark, else `LIGHT`.

    Parameters
    ----------
    winreg : module or None
        The ``winreg`` module, or one standing for it in the tests; None
        imports ``winreg`` (Windows only).

    Returns
    -------
    CaptionColors
        `DARK` when ``AppsUseLightTheme`` is 0; `LIGHT` otherwise, and when
        it cannot be read (no value, not a number, off Windows).
    """
    try:
        if winreg is None:
            import winreg  # Windows only: off Windows the light colors
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PERSONALIZE_KEY) as handle:
            value, _ = winreg.QueryValueEx(handle, APP_MODE_VALUE)
    except (ImportError, OSError):
        return LIGHT
    return DARK if value == 0 and isinstance(value, int) else LIGHT
