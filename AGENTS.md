# instructions

- A repository for ddviz: a drag-and-drop graph builder app for very large Parquet data, shipped as a standalone exe that runs offline.
- Always respond in Japanese.
- User-facing text in the app is English (UI, error messages, dialogs, `config/settings.toml` comments). See "画面の言語" in `docs/spec/ui.md`.
- `docs/spec/` holds design decisions (with their reasons) and verified facts, one file per area. Before changing code, read the files for the area: [docs/spec/README.md](docs/spec/README.md) lists them and when to read each.
  - When you are making a change on a branch and a decision is made or a fact is verified (including measurement results), update the file for its area in the same change.
  - Add a file only when no area fits, and add its row to the table in `docs/spec/README.md`.
  - When you replace a decision or remove a feature, move the old decision's sentences to `docs/spec/history.md` in the same change.
  - For investigation, questions, or review requests, leave `docs/spec/` unchanged and report findings in your reply (or an Issue comment).
- This repository is in development (0.x), and nothing outside it depends on its import paths or APIs. When you rename or move something, update every caller and delete the old name instead of leaving a compatibility layer, deprecated alias, or re-export behind.
- Coding rules for every language (keeping the code easy to change): [.agents/docs/common/coding.md](.agents/docs/common/coding.md)

## Working tree

- Do not edit, create, or delete tracked files on the local `main` branch unless the user explicitly asks for that edit on `main`.
  - Investigation-only requests are read-only: no file edits at all, except scratch files under `tmp/<task-name>/`.
  - If a code or doc change seems necessary, propose it and wait for instructions, or create a branch or worktree first.

## Python

- Run Python through `uv run -m` (for example `uv run -m pytest`), not `python -m`: uv runs the project's locked environment, while `python` is whichever interpreter is on PATH.
- Coding rules: [.agents/docs/common/python.md](.agents/docs/common/python.md)
- Choose the subpackage for new code from "パッケージ構成" in `docs/spec/development.md`: the subpackages of `ddviz` and what each may import, and the module tables of `ddviz.server` and `ddviz.compute`. `tests/test_layers.py` checks the import boundaries.
  - When adding a module to `ddviz.server` or `ddviz.compute`, add it to its module table in `docs/spec/development.md`.

## JavaScript

- Coding rules: [.agents/docs/js.md](.agents/docs/js.md)

## Tests

- Adding or changing tests (read both, in this order): [.agents/docs/common/testing.md](.agents/docs/common/testing.md), then [.agents/docs/testing-ddviz.md](.agents/docs/testing-ddviz.md)
- Running pytest (a targeted run, the Codex sandbox): [.agents/docs/common/pytest.md](.agents/docs/common/pytest.md)
- Adding, changing, or running E2E tests: [.agents/docs/e2e.md](.agents/docs/e2e.md)
- Checking a change to the screen by hand in a browser: [.agents/docs/browser.md](.agents/docs/browser.md)

### Verification commands

- Run lint: `uv run -m ruff check .`
- Run type check: `uv run -m ty check`
- Run tests: `uv run -m pytest -n 2 --tb=short -q`
- Run JS unit tests (needs Chrome): `uv run -m pytest -m js --tb=short -q`
- Run E2E tests (needs Chrome): `uv run -m pytest -m e2e --tb=short -q`
  - Which E2E files to run locally, and why: [.agents/docs/e2e.md](.agents/docs/e2e.md)
- CI runs all of them on every pull request to main.

## Docs

- Writing READMEs and docs (read before editing any README.md, a file under docs/, AGENTS.md, or a file under .agents/docs/): [.agents/docs/common/docs.md](.agents/docs/common/docs.md)

## Github

- Commit: [.agents/docs/common/commit.md](.agents/docs/common/commit.md)

## Temporary files

- Create all temporary scripts and investigation files under `tmp/<task-name>/` at the repository root (one subdirectory per task), never directly in `tmp/`.
- When the task is complete, delete only the files you created, then the empty `tmp/<task-name>/` with `rmdir`. Leave `tmp/` itself and other subdirectories in place: other agents may be using them.
