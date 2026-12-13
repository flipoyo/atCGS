"""python -m atcgs, and the `cgs` console script: the @cgs entry point."""

from atcgs import run

__all__ = ["main"]


def main() -> int:
    """Run the command line."""
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
