"""atCGS: the gate of an Operating Space synchronised by ComplexGitSync.

`Gate` is the Python API; `run` is the command line (`cgs`), built from it. The system
invariants, GitTree operations, memory, integrity and release semantics remain exclusively in
ComplexGitSync.
"""

from __future__ import annotations

from typing import Sequence

# Inner SemVer 2.0.0 of ComplexGraphSync/@cgs: the single source of truth that
# pyproject.toml, pixi.toml, spec/contracts.toml and the docs must match.
__version__ = "1.14.1"

__all__ = ["Gate", "__version__", "run"]


def __getattr__(name: str) -> object:
    """`atcgs.Gate`, imported on first use so that importing atcgs stays light and cycle-free."""
    if name == "Gate":
        from atcgs.gate import Gate

        return Gate
    raise AttributeError(f"module 'atcgs' has no attribute {name!r}")


def run(argv: Sequence[str] | None = None) -> int:
    """Run the `cgs` command line and return its exit code (0 done, 1 external failure, 2 bad input, 3 refused)."""
    from atcgs.cli import main

    return main(argv)
