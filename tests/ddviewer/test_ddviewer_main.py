"""Tests of the Viewer's entry point before the Viewer is implemented."""

from __future__ import annotations

import os
import subprocess
import sys


def test_the_viewer_tells_it_is_not_implemented() -> None:
    """``-m ddviewer`` writes one line to stderr and exits with 1."""
    result = subprocess.run(
        [sys.executable, "-m", "ddviewer"],
        capture_output=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        check=False,
    )
    assert result.returncode == 1
    assert result.stderr == "ddviewer はまだ実装していません。\n"
    assert result.stdout == ""
