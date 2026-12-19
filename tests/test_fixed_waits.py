"""Check that a browser test waits a fixed time only through `tests/waits.py`.

The rule is in `.agents/docs/testing-ddviz.md` ("Time and waits"): a browser
test waits for the state itself, and a fixed time only in three cases, each
through its function in `tests/waits.py`:

- `nothing_happens_within`: before checking that something did not happen.
- `pump`: inside a loop that waits for state held in Python.
- `gap`: between two inputs whose interval is the behavior under test.

Any other call of Playwright's `wait_for_timeout` under `tests/` fails, unless
its line ends with `# fixed-wait: <reason>`: a wait that no state of the page
can replace, listed with its reason in its pull request. The call is found
by a pattern, so that this file does not make the call itself.
"""

from __future__ import annotations

import re
from pathlib import Path

TESTS = Path(__file__).resolve().parent
# The one module that may make the call (its docstring says why).
ALLOWED = "waits.py"
FIXED_WAIT = re.compile(r"\bwait_for_timeout\(")
# The mark of a wait left as it is, with its reason after it.
MARK = re.compile(r"# fixed-wait: \S.*$")
# A call, put together so that this file holds none.
CALL = "page." + "wait_for_timeout" + "(100)"


def unmarked_fixed_waits(tests: Path) -> list[str]:
    """Return `<path>:<line>` of each fixed wait in the `.py` files under `tests` but `waits.py` at its top, with no mark."""
    found = []
    for path in sorted(tests.rglob("*.py")):
        relative = path.relative_to(tests).as_posix()
        if relative == ALLOWED:
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        found += [
            f"{relative}:{number}"
            for number, line in enumerate(lines, start=1)
            if FIXED_WAIT.search(line) and not MARK.search(line)
        ]
    return found


def test_browser_tests_wait_a_fixed_time_only_through_waits() -> None:
    """No file under `tests/` calls the fixed wait outside `tests/waits.py`, except on a marked line."""
    found = unmarked_fixed_waits(TESTS)
    assert not found, (
        "fixed waits outside tests/waits.py (use its functions, or wait for the state):\n"
        + "\n".join(found)
    )


def test_the_check_lists_each_unmarked_call_and_skips_the_marked_and_waits(tmp_path: Path) -> None:
    """A call is listed by its file and line; a line with a reason marked, and `waits.py` at the top, are not; a mark without a reason does not count."""
    (tmp_path / "e2e").mkdir()
    (tmp_path / "e2e" / "test_a.py").write_text(
        "\n".join(
            [
                "def test_a(page):",
                f"    {CALL}",
                f"    {CALL}  # fixed-wait: the page has no state for it",
                f"    {CALL}  # fixed-wait:",
                f"    x = 1; {CALL}",
            ]
        ),
        encoding="utf-8",
    )
    (tmp_path / "e2e" / "waits.py").write_text(f"{CALL}\n", encoding="utf-8")
    (tmp_path / "waits.py").write_text(f"{CALL}\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text(f"{CALL}\n", encoding="utf-8")

    assert unmarked_fixed_waits(tmp_path) == [
        "e2e/test_a.py:2",
        "e2e/test_a.py:4",
        "e2e/test_a.py:5",
        "e2e/waits.py:1",
    ]


def test_the_check_finds_nothing_in_files_without_the_call(tmp_path: Path) -> None:
    """No `.py` file, or files that only name the call without making it, give an empty list."""
    assert unmarked_fixed_waits(tmp_path) == []
    (tmp_path / "test_b.py").write_text('"""Uses wait_for_timeout only in this sentence."""\n', encoding="utf-8")
    assert unmarked_fixed_waits(tmp_path) == []
