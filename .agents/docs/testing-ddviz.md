# Writing tests for ddviz

Follow [common/testing.md](common/testing.md) first; this file adds what is specific to ddviz.

## Which layer

- Test the Python logic in the tests of its package:
  - `ddviz`: `tests/<subpackage>` (`tests/server`, `tests/compute`, `tests/shared`, `tests/workers`, `tests/desktop`).
  - `ddcommon`: `tests/ddcommon/<subpackage>`. `ddviewer`: `tests/ddviewer` (`tests/ddviewer/<subpackage>` once it has subpackages).
  - Add no `__init__.py` under `tests/` (but `tests/js/`), and give each test file outside `tests/js/` a name no other such file has: `tests/ddcommon/__init__.py` would hide the real `ddcommon`.
- Test the JS logic (axis dialog validation, tick and format attributes, time strings, legend and toast logic) in `tests/js/test_<module>.py` (marker `js`), not in E2E.
  - The JS tests call the static modules in a blank browser page without the app. Run them with the JS command in [AGENTS.md](../../AGENTS.md) ("Verification commands"); the default `uv run -m pytest` deselects them.
  - `js_page` (`tests/js/conftest.py`) is the blank page the tests of a session share. A test that installs `page.clock` uses `clock_page`, a page of its own, instead.
  - An E2E test checks validation with one value only: the error shows beside the field and the plot does not change.
  - CI runs them in the `JS` job, beside the E2E jobs.
- Keep E2E to the end-to-end flow through the whole page (load, draw, hover; "E2E テスト" in `docs/spec.md`). How to run and write them: [e2e.md](e2e.md).

## Edge cases of this app

Add these to the checklist of common/testing.md when the code handles them:

- Data read in parts: write the test's Parquet file with a small `row_group_size`, so a few rows make several row groups, and place the case on and across a boundary.
- Numeric columns with null, NaN, and inf.
- Missing values in the color and group columns.
- The number of levels exactly at the limit (`ScatterSpec.max_levels`), and one above it.
- A log axis with values at or below 0.
- Datetime columns.
- Columns added by a join, and flag columns.
- A filter that leaves no row.

## Expected values

- Compare with a plain numpy or polars computation over all the rows, not with a copy of the aggregation.
- Example: in `tests/compute/test_hist.py`, `drawn` selects the rows a panel draws with polars filters, and `expected` computes numpy's histogram of them for each panel and color; the tests compare the aggregation with that.

## Time and waits

- In JS tests, advance time with `page.clock` on `clock_page`, not with real waits.
- In E2E tests, NEVER wait for a state with `page.wait_for_timeout`. Wait for the state itself: `expect(...)`, `page.wait_for_function(...)`, or `wait_idle` (`tests/e2e/test_scatter.py`), which waits until the page stops aggregating.
- In server tests, NEVER assume how many times a wait polls or how long it takes in real time; wait for the result itself, or for a signal the code gives when it has waited.

## Cleanup

- Server tests start the UI server with the `serve` fixture (`tests/server/conftest.py`) and do their work inside its `with` block. Leaving the block ends the app's lifespan: it kills every worker process of the pools, closes the worker job, the results, and the worker log, and removes the task output folder.
  - The lifespan does not cancel or wait for the background task in which `Source` measures the column shares (`_shares_task`); it can still run after the block ends.
- The `app_url` fixture serves the E2E tests' app with `served` (`tests/e2e/conftest.py`): after the test it tells uvicorn to exit (open connections are cut after 5 seconds), joins its thread for up to 30 seconds, and the app's lifespan does the cleanup above.
- An E2E test that routes requests before it opens the page uses `bare_page` (`tests/e2e/conftest.py`): it does not open the page, and closes it before the server stops, so that the page's event stream does not hold the shutdown.
- `clock_page` closes its page after the test. On the shared `js_page`, a test that makes elements removes them itself, and an autouse fixture puts back `window.fetch` after each test that uses it.
