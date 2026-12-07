"""Entry point of the Viewer (`uv run -m ddviewer`); not implemented yet."""

import sys


def main() -> int:
    """Tell that the Viewer is not implemented yet, and return the exit code."""
    print("ddviewer はまだ実装していません。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
