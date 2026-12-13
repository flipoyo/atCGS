"""The cgitsync operations atCGS delegates, read from ComplexGitSync's own parser (D3)."""

from __future__ import annotations

import argparse
import logging

LOG = logging.getLogger(__name__)

__all__ = ["DelegatedOps"]


class DelegatedOps:
    """The table of delegated paths and help texts, walked from `ComplexGitSync.cli.build_parser()`."""

    ALLOWED = ("bootstrap", "initialise", "status", "view-tree", "env", "release")

    @staticmethod
    def _group(parser: argparse.ArgumentParser) -> argparse._SubParsersAction | None:
        return next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)

    @staticmethod
    def table() -> dict[tuple[str, ...], str]:
        """Leaf path -> cgitsync's help text, for every delegated operation."""
        from ComplexGitSync.cli import build_parser

        top = DelegatedOps._group(build_parser())
        helps = {action.dest: action.help or "" for action in top._choices_actions}
        found: dict[tuple[str, ...], str] = {}
        for name in DelegatedOps.ALLOWED:
            child = top.choices.get(name)
            if child is None:
                continue
            group = DelegatedOps._group(child)
            if group is None:
                found[(name,)] = helps.get(name, "")
                continue
            sub_helps = {action.dest: action.help or "" for action in group._choices_actions}
            for leaf in group.choices:
                found[(name, leaf)] = sub_helps.get(leaf) or helps.get(name, "")
        return found

    @staticmethod
    def paths() -> tuple[tuple[str, ...], ...]:
        """The leaf paths: ("status",), ("env", "show"), ("release", "list"), ..."""
        return tuple(DelegatedOps.table())

    @staticmethod
    def match(words: list[str] | tuple[str, ...]) -> tuple[str, ...] | None:
        """The delegated path the words start with, or None."""
        for path in sorted(DelegatedOps.paths(), key=len, reverse=True):
            if tuple(words[:len(path)]) == path:
                return path
        return None
