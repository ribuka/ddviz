# Pytest execution

## Mandatory

- Run pytest only outside the Codex Windows sandbox.
- Request out-of-sandbox execution before the first pytest run; do not try it in the sandbox first.
- If out-of-sandbox execution is unavailable or denied, do not run pytest; report it instead.
- NEVER change pytest temp-directory settings or test code merely to work around sandbox permission errors.

## Command

- Use `uv run -m pytest -n 2` for the full test suite (pytest-xdist, 2 workers).
- Use `uv run -m pytest <test-path>` for a targeted run (one file or `-k`), without `-n`: starting the xdist workers makes a small run slower, and `-s` and `--pdb` do not work under xdist.
  - When you pass several files, keep the files of one directory together (or pass the directory itself).
  - Reason: if a file from another directory sits between two files of one directory, pytest (verified with 9.1.1) does not give the later file the fixtures of that directory's `conftest.py`, and its tests fail with `fixture '<name>' not found`. This is pytest's behavior, not a bug in the test.
  - Example: run `tests/server/test_a.py tests/server/test_b.py tests/test_layers.py`, not `tests/server/test_a.py tests/test_layers.py tests/server/test_b.py`.
