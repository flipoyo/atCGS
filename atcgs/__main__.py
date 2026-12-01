"""python -m atcgs, and the `cgs` console script: the @cgs entry point."""

from atcgs import run


def main() -> int:
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
