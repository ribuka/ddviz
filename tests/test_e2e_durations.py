"""Tests of `scripts/e2e_durations.py`: writing the E2E tests' recorded seconds from pytest's `--durations` output."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "e2e_durations.py"

OUTPUT = """\
........                                                                 [100%]
============================= slowest durations ==============================
12.50s call     tests/e2e/test_b.py::test_slow[chromium]
1.20s setup    tests/e2e/test_b.py::test_slow[chromium]
0.30s teardown tests/e2e/test_b.py::test_slow[chromium]
0.10s call     tests/e2e/test_a.py::test_日本語[chromium-a b]
0.00s setup    tests/e2e/test_a.py::test_日本語[chromium-a b]
0.00s teardown tests/e2e/test_a.py::test_日本語[chromium-a b]
0.004s call     tests/e2e/test_a.py::test_fast[chromium]
2 passed in 14.10s
"""


@pytest.fixture
def script() -> ModuleType:
    """Load `scripts/e2e_durations.py`, which is not in a package.

    Returns
    -------
    ModuleType
        The module.
    """
    spec = importlib.util.spec_from_file_location("e2e_durations", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_tests_seconds_add_up_setup_call_and_teardown_to_2_decimals(script: ModuleType) -> None:
    """12.50 + 1.20 + 0.30 = 14.00; names with spaces and non-ASCII text are kept whole; 0.004 rounds to 0.0."""
    assert script.durations(OUTPUT) == {
        "tests/e2e/test_b.py::test_slow[chromium]": 14.0,
        "tests/e2e/test_a.py::test_日本語[chromium-a b]": 0.1,
        "tests/e2e/test_a.py::test_fast[chromium]": 0.0,
    }


def test_the_file_lists_the_node_ids_in_order_and_ends_with_a_newline(script: ModuleType, tmp_path: Path) -> None:
    """The keys are sorted, so a rewrite shows only the changed tests in a diff."""
    output = tmp_path / "pytest.txt"
    output.write_text(OUTPUT, encoding="utf-8")
    path = tmp_path / "durations.json"
    assert script.main([str(output)], path) == 0
    assert path.read_bytes().decode("utf-8") == (
        "{\n"
        '  "tests/e2e/test_a.py::test_fast[chromium]": 0.0,\n'
        '  "tests/e2e/test_a.py::test_日本語[chromium-a b]": 0.1,\n'
        '  "tests/e2e/test_b.py::test_slow[chromium]": 14.0\n'
        "}\n"
    )


def test_output_without_durations_writes_nothing(script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Output of pytest run without `--durations=0`: exit 1 with the reason, and the file is not written."""
    output = tmp_path / "pytest.txt"
    output.write_text("2 passed in 14.10s\n", encoding="utf-8")
    path = tmp_path / "durations.json"
    assert script.main([str(output)], path) == 1
    assert "--durations=0" in capsys.readouterr().err
    assert not path.exists()


def test_a_missing_output_file_writes_nothing(script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A file that does not exist: exit 1 with an error, and the file is not written."""
    path = tmp_path / "durations.json"
    assert script.main([str(tmp_path / "missing.txt")], path) == 1
    assert capsys.readouterr().err.startswith("error:")
    assert not path.exists()


@pytest.mark.parametrize("argv", [[], ["a.txt", "b.txt"]])
def test_not_one_argument_prints_the_usage(script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str], argv: list[str]) -> None:
    """No file or two files: exit 1 with the usage."""
    assert script.main(argv, tmp_path / "durations.json") == 1
    assert capsys.readouterr().err.startswith("usage:")
