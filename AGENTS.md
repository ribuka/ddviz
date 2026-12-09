# instructions

- A repository for ddviz: a drag-and-drop graph builder app for very large Parquet data, shipped as a standalone exe that runs offline.
- Always respond in Japanese.
- `docs/spec.md` holds design decisions (with their reasons) and verified facts. Read the relevant sections before changing code.
  - When you are making a change on a branch and a decision is made or a fact is verified (including measurement results), update `docs/spec.md` in the same change.
  - For investigation, questions, or review requests, do NOT edit `docs/spec.md`. Report findings in your reply (or an Issue comment) instead.
- `docs/viewer-spec.md` holds the decisions and verified facts of the Parquet Viewer (`ddviewer`), a separate app in this repository. Read the relevant sections before changing the Viewer, and write its decisions there, not in `docs/spec.md`. The rules for `docs/spec.md` above apply to it too.
- This repository is in development (0.x); backward compatibility is NOT required.
  - NEVER add or keep compatibility layers, deprecated aliases, or re-exports for old import paths.
- Coding rules for every language (keeping the code easy to change): [.agents/docs/common/coding.md](.agents/docs/common/coding.md)

## Working tree

- NEVER edit, create, or delete tracked files on the local `main` branch unless the user explicitly asks for that edit on `main`.
  - Investigation-only requests are read-only: no file edits at all, except scratch files under `tmp/<task-name>/`.
  - If a code or doc change seems necessary, propose it and wait for instructions, or create a branch or worktree first.

## Python

- Always use `uv run -m`.
- NEVER use `python -m`.
- Coding rules: [.agents/docs/common/python.md](.agents/docs/common/python.md)
- ty checks types with the rules not turned off in `[tool.ty.rules]` of `pyproject.toml` (why those: "型検査" in `docs/spec.md`). NEVER turn a rule off to pass new code; when a line must pass, add `# ty: ignore[<rule>]` with a comment above saying why. A stale one fails (`unused-ignore-comment`).
- Choose the package for new code from "パッケージ構成" in `docs/spec.md`: the three packages (`ddcommon` shared by both apps, `ddviz`, `ddviewer`), their subpackages and what each may import, and the module tables of `ddcommon`, `ddviz.server` and `ddviz.compute`. `tests/test_layers.py` checks the import boundaries.
  - When adding a module to `ddcommon`, `ddviz.server` or `ddviz.compute`, add it to its module table in `docs/spec.md`.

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
- When the task is complete, delete only the files you created, then the empty `tmp/<task-name>/` with `rmdir`. NEVER delete `tmp/` itself or other subdirectories: other agents may be using them.
