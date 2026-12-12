# Checking the UI in a browser

## When

- After changing anything the screen shows or does (`src/ddviz/static`, or a server API the screen calls), check it in a browser before committing.
- Changes that only touch computation or tests need no browser check.

## Start the UI server for a browser

- Make the test data with a script under `tmp/` (synthetic Parquet; delete it when done).
- Start the server without a window; it prints the URL with the token of this run:
  - `uv run -m ddviz <file-or-folder> --port 8765`
- Open the printed `http://127.0.0.1:8765/?token=...` once. The server moves the token into a cookie and redirects to `/`; reloads then work with the cookie.
  - Without the token, every page, file and API answers 403 (`docs/spec/architecture.md`, "認証").
- In Claude Code's desktop app, run the server in the background and open the URL in the built-in browser.
- Stop the server when done; it kills its worker processes.

## What to check

- The console has no errors (`Error: <path> attribute d` from plotly is a known open issue in `docs/spec/overview.md`, "未確認事項").
- The changed operation works on screen: drop columns on the builder, draw, hover, zoom, select, filter, as relevant.
- When a step was measured (times, sizes), write the result into `docs/spec/` with the browser used.
  - The built-in browser is not WebView2. Timing that matters for the app is measured in the exe (`docs/spec/release.md`, "最小構成の exe").
