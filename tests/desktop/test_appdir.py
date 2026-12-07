"""Tests of the app's name in its directory and its message box."""

from __future__ import annotations

from pathlib import Path

import pytest

from ddcommon.desktop import messages
from ddviz.desktop import appdir


def test_the_directory_and_the_box_carry_the_apps_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    r"""The directory is ``%LOCALAPPDATA%\ddviz``, and the message box is titled ddviz."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert appdir.app_dir() == tmp_path / "ddviz"
    shown: list[tuple[str, str]] = []
    monkeypatch.setattr(messages, "show_warning", lambda text, title: shown.append((text, title)))
    appdir.show_warning("text")
    assert shown == [("text", "ddviz")]
