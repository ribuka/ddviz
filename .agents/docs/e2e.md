# E2E tests

How to run, write, and debug the browser tests in `tests/e2e`, and the traps they fell into.

- Run them with the E2E command in [AGENTS.md](../../AGENTS.md) ("Verification commands"); they use the installed Chrome (`--browser-channel chrome` in `pyproject.toml`).
  - The default `uv run -m pytest` deselects them.
  - Without Chrome: `uv run -m playwright install chrome`.
- Locally, run only the E2E files related to the change (`uv run -m pytest -m e2e tests/e2e/<file>.py --tb=short -q`; without `-m e2e` the default `addopts` deselects them), not the whole suite. Skip local E2E when the change does not touch a path the E2E tests go through.
  - Why: the whole suite takes over 20 minutes in one local process (about 1,300 seconds for 299 tests on Windows 11, 2026-12-01), while CI runs it on every pull request in 6 parallel jobs (about 5 minutes) and must pass before merging.
- Which tests belong in E2E and which in the Python or JS unit tests: [testing-ddviz.md](testing-ddviz.md) ("Which layer").
- To debug a failure, add `--tracing retain-on-failure --headed` and open the trace with `uv run -m playwright show-trace test-results/<test>/trace.zip`.
- CI runs the E2E job on ubuntu-latest and uploads `test-results/` as an artifact when it fails.

## The recorded durations of the E2E tests

`tests/e2e/durations.json` holds each E2E test's seconds (setup, call and teardown) from a local run. Nothing reads it now: CI's 6 E2E jobs deal the tests in turn, in the order collected (`tests/shards.py`).

- Dealing the shards by these seconds was tried and not adopted: the longest shard did not get shorter on CI (`docs/spec/development.md`, "E2E テスト", Issue #598).
- A PR that adds E2E tests need not update the file: nothing reads it.
- To try the deal again, take the implementation of commit b334119 (`longest_first` and `by_durations` in `tests/shards.py`, called from `tests/e2e/conftest.py`), then rewrite the file from a local run of the whole suite on a clean `main`-based branch:

```bash
# Run every E2E test with every duration (over 30 minutes; 1,856 seconds for 400 tests on Windows 11, 2026-12-10)
uv run -m pytest -m e2e --durations=0 --durations-min=0 -q > tmp/<task-name>/e2e-durations.txt
# Write tests/e2e/durations.json from that output
uv run scripts/e2e_durations.py tmp/<task-name>/e2e-durations.txt
```

- Local and CI speeds differ, but the deal uses only the ratios: local values are fine.
- Compare the E2E jobs' pytest times of 3 CI runs of the PR (a push and 2 reruns) with 3 of `main`, as Issue #598 did.

## How long an `expect` waits

- An `expect` without its own `timeout=` waits 20 seconds in the E2E tests, not Playwright's 5 (`EXPECT_TIMEOUT_MS` and the autouse fixture `expect_timeout` in `tests/e2e/conftest.py`).
  - Why: what a page shows often waits on several worker tasks in a row, each in a new process; in a local `-n` run they took over 5 seconds (`docs/spec/development.md`, the E2E section, Issue #645).
- NEVER lower it, or pass a shorter `timeout=`, for a wait on a worker task (a plot, a summary, a dry run, the column list).

## Wait for the layout to settle before the next drag

- Before the first drag, wait until the column list shows its non-null counts: `app_page` does (`wait_columns_counted` in `tests/e2e/conftest.py`). When a new test drags right after a reload, or from `loaded_page`, call it there too.
  - Why: until the counts come, the count above the list ends in "(counting non-null rows)", which wraps to two lines on Windows. When the counts come, the list moves up 16px, and Chrome starts the drag of the column below the one pressed (Issue #749).
- After a drop, wait until what it starts has finished (drawing, a filter card's summary) before the next drag: `place` waits with `wait_idle`, and `drop_on_filters` waits for the card and its summary.
- When a drag's press lands on another element that moved there (`... intercepts pointer events` in the trace, then `retrying move and down action`), Playwright presses again without releasing the button, and Chrome starts no drag from that press: the drop is lost and the test fails later on a count.
  - Past failure: PR #160 (`docs/spec/development.md`, the E2E section, `drop_on_filters`): a filter card's summary made the pane taller while the next column was being grabbed, and the press hit the pane's resize handle.

## Do not depend on font metrics

CI runs on Linux, where the fonts differ from Windows (no Segoe UI; Japanese text and line heights differ). A size measured locally does not hold there.

- Never make a test's premise a value that text width or height decides: whether something overflows or fits, how many lines text wraps to, or whether a margin grows.
- To test overflow or wrapping, use a condition that makes it certain with any font: shrink the window well past the limit, or use a string far longer (or a number with far more digits) than needed.
- When comparing heights or widths, allow a margin for the font difference instead of an exact value; compare positions measured on the page with each other rather than with numbers measured on Windows.
- Past failures on CI:
  - 786d511: the left-margin E2E assumed that tick labels like `1.06e+5` overflow the 50px margin; the narrower Linux font fit them. Rewritten with ticks of more digits (`1.00020e+5`) that exceed 50px with any font.
  - 3b7dbbf (PR #112; `docs/spec/ui.md`, "フッターのエラーと警告"): with the low line height of the Linux font, the warning icon made the footer taller, the plot area shrank and re-aggregated, and the E2E drag was taken as a zoom.
  - `docs/spec/ui.md`, "最悪のデータでの表示" (確かめたこと): the status-bar height check allows an increase under 10px, because Japanese text makes it 2px taller on Linux.
  - 6b48d0c (PR #137): the E2E assumed the filter cards overflow a 520px-high window; locally (Segoe UI) they overflowed by only 32px, and on CI they did not overflow. Rewritten to shrink the window to 360px.

## Do not depend on the GPU's canvas raster

Chrome draws 2D canvases on the GPU where there is one, and goes on in software once a canvas is read back (`getImageData`): on a PC with a GPU the first drawing's pixels differ from the later ones' and from CI's, whose runners have no GPU.

- The tests' browser draws 2D canvases in software: `tests/conftest.py` adds `--disable-accelerated-2d-canvas` to pytest-playwright's launch arguments, for the E2E and JS tests alike.
- `tests/e2e/test_canvas_raster.py` checks that a canvas draws the same pixels before and after a readback. If it fails, the argument no longer takes effect; fix that before loosening a pixel comparison.
- Past failures on Windows with a GPU (Issue #392; both passed on CI):
  - `test_plot_image_copy.py::test_the_copy_holds_points_lines_smoothing_labels_and_the_legend`: the share of the series canvas's pixels found in the PNG was 0.887 (needs > 0.9); 0.927 in software.
  - `test_preferences.py::test_the_opacity_of_inactive_series_redraws_at_once[chromium-boxes]`: the first drawing (on the GPU) painted 5,295,713 of alpha, the redraws after readbacks 5,327,719 (software's value for both).
