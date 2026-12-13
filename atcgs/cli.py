"""The `cgs` command line: an argparse parser built from `Gate.ACTIONS` and `Gate.ALLOWED`.

`cgs [--quiet] [--version] <LAYER> <command> [<subcommand>] [<argument>...] [--option ...]`.
This module alone configures logging handlers and prints (the JSON answer, the credential text).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from atcgs import __version__
from atcgs.delegation import DelegatedOps
from atcgs.frontier import PRIME_CGS
from atcgs.gate import Gate
from atcgs.legacy import LegacySpelling
from atcgs.log import Logs
from atcgs.workspace import Workspace

LOG = logging.getLogger(__name__)

__all__ = ["build_parser", "main"]

_QUIET = ("-q", "--quiet")
_LAYER_HELP = {
    "OPX": "the Owner's layer: identity, access, onboarding, sessions, cgitsync",
    "DEV": "a developer's layer: transition, requests, sessions, cgitsync",
    "USR": "a user's layer: transition, requests, sessions",
    "PUB": "the public layer: the read-only answer",
}


class _Parser(argparse.ArgumentParser):
    """An ArgumentParser whose errors are exceptions, so `main` reports them once, through logging."""

    def error(self, message: str) -> None:  # type: ignore[override]
        raise ValueError(f"{self.format_usage().strip()}\n{self.prog}: error: {message}")


@dataclass(frozen=True)
class _Leaf:
    """One action: its help, its arguments, and how a parsed line calls the Gate."""

    help: str
    arguments: Callable[[argparse.ArgumentParser], None]
    call: Callable[[Gate, argparse.Namespace], object]


def _none(parser: argparse.ArgumentParser) -> None:
    return None


def _pairs(words: Sequence[str]) -> list[tuple[str, str]]:
    if len(words) % 2:
        raise ValueError("request keys: REPOSITORY ROLE come in pairs")
    return list(zip(words[0::2], words[1::2]))


def _asked(words: Sequence[str]) -> dict[str, str]:
    asked: dict[str, str] = {}
    for word in words:
        project, sep, role = word.partition("=")
        if not sep or not project or not role:
            raise ValueError(f"request register: {word!r} is not PROJECT=ROLE")
        asked[project] = role
    return asked


def _arg(parser: argparse.ArgumentParser, *specs: tuple[tuple[str, ...], dict[str, object]]) -> None:
    for names, options in specs:
        parser.add_argument(*names, **options)  # type: ignore[arg-type]


_LEAVES: dict[str, _Leaf] = {
    "transition": _Leaf("emit the layer's outgoing OpFrontier transition", _none, lambda g, a: g.transition()),
    "answer": _Leaf("serve the read-only public answer (.poe frontier)", _none, lambda g, a: g.answer()),
    "mount": _Leaf("resolve a mount", _none, lambda g, a: g.mount(a.path[-1])),
    "request_keys": _Leaf(
        "new ssh keys sealed in your UniversalKey; OUT is the request for OPX",
        lambda p: _arg(p, (("out",), {"type": Path, "metavar": "OUT"}),
                       (("pairs",), {"nargs": "+", "metavar": "REPOSITORY ROLE"})),
        lambda g, a: g.request_keys(a.out, _pairs(a.pairs))),
    "request_register": _Leaf(
        "the same for whole projects; OUT.toml is the registration file for the Owner",
        lambda p: _arg(p, (("out",), {"type": Path, "metavar": "OUT.toml"}),
                       (("asked",), {"nargs": "+", "metavar": "PROJECT=ROLE"}),
                       (("--name",), {"default": "", "help": "the name written in the registration file"})),
        lambda g, a: g.request_register(a.out, _asked(a.asked), a.name)),
    "user_credential": _Leaf(
        "your uid, your UniversalKey, every register that knows you, a verdict per repository",
        lambda p: _arg(p, (("--json",), {"action": "store_true", "help": "print the report as JSON"}),
                       (("--probe",), {"action": "store_true", "help": "also ask GitHub"}),
                       (("--tree",), {"action": "append", "type": Path, "default": [], "metavar": "PATH"})),
        lambda g, a: g.user_credential(probe=a.probe, trees=a.tree)),
    "ukey_adopt": _Leaf(
        "take a UniversalKey copy you still have",
        lambda p: _arg(p, (("source",), {"type": Path, "metavar": "PATH"})),
        lambda g, a: g.ukey_adopt(a.source)),
    "ukey_regenerate": _Leaf(
        "keep the keys that match a grant, make new ones for the others",
        lambda p: _arg(p, (("--tree",), {"action": "append", "type": Path, "default": [], "metavar": "PATH"}),
                       (("--out",), {"type": Path, "metavar": "FILE"}),
                       (("--plan",), {"action": "store_true", "help": "show the plan and stop"})),
        lambda g, a: g.ukey_regenerate(trees=a.tree, out=a.out, plan_only=a.plan)),
    "init": _Leaf(
        "enrol OPX itself with the pinned key, install the workspace",
        lambda p: _arg(p, (("project",), {"nargs": "?", "metavar": "PROJECT"}),
                       (("--plan",), {"action": "store_true", "help": "show the plan and stop"})),
        lambda g, a: g.init(a.project, plan_only=a.plan)),
    "intake": _Leaf(
        "build the day's list from the registration files (no password)",
        lambda p: _arg(p, (("folder",), {"nargs": "?", "type": Path, "metavar": "FOLDER"})),
        lambda g, a: g.intake(a.folder)),
    "onboard": _Leaf(
        "enrol, publish, admit, install deploy keys, push the registers: one run",
        lambda p: _arg(p, (("listed",), {"type": Path, "metavar": "LIST"}),
                       (("--plan",), {"action": "store_true", "help": "show the plan and stop"})),
        lambda g, a: g.onboard(a.listed, plan_only=a.plan)),
    "enrol": _Leaf("enrol the requester only (master register); no grant",
                   lambda p: _arg(p, (("request",), {"type": Path, "metavar": "REQUEST"})),
                   lambda g, a: g.enrol(a.request)),
    "admit": _Leaf("enrol the requester and grant what it asks",
                   lambda p: _arg(p, (("request",), {"type": Path, "metavar": "REQUEST"})),
                   lambda g, a: g.admit(a.request)),
    "revoke": _Leaf("revoke a UID, or only its grant on REPO",
                    lambda p: _arg(p, (("uid",), {"metavar": "UID"}),
                                   (("repo",), {"nargs": "?", "metavar": "REPO"})),
                    lambda g, a: g.revoke(a.uid, a.repo)),
    "publish": _Leaf("copy the identity journal to .omniscience", _none, lambda g, a: g.publish()),
    "login": _Leaf(
        "open a session and run cgitsync operations through it: login TWIN [op ...]",
        lambda p: _arg(p, (("twin",), {"metavar": "TWIN"})),
        lambda g, a: g.login(a.twin, a.tail)),
    "delegate": _Leaf("a cgitsync operation", _none, lambda g, a: g.delegate(*a.path, *a.tail)),
}


def _group(parser: argparse.ArgumentParser, cache: dict[tuple[str, ...], argparse._SubParsersAction],
           key: tuple[str, ...], depth: int) -> argparse._SubParsersAction:
    if key not in cache:
        cache[key] = parser.add_subparsers(dest=f"_level{depth}", required=True, metavar="COMMAND")
    return cache[key]


def build_parser() -> argparse.ArgumentParser:
    """The `cgs` parser: one command per layer, each listing only what that layer may run."""
    root = _Parser(prog="cgs", description="atCGS: the gate of an Operating Space synchronised by ComplexGitSync.")
    root.add_argument("--version", action="version", version=f"ComplexGraphSync {__version__}")
    root.add_argument("-q", "--quiet", action="store_true", help="drop INFO log lines; keep warnings and errors")
    layers = root.add_subparsers(dest="layer", required=True, metavar="LAYER")
    delegated = DelegatedOps.table()
    for layer in PRIME_CGS:
        layer_parser = layers.add_parser(layer, help=_LAYER_HELP.get(layer, layer))
        groups: dict[tuple[str, ...], argparse._SubParsersAction] = {}
        nodes: dict[tuple[str, ...], argparse.ArgumentParser] = {(): layer_parser}
        entries: list[tuple[tuple[str, ...], str, str]] = []
        for path, method in Gate.ACTIONS.items():
            if layer not in Gate.ALLOWED[method] or path in Gate.TAIL_ACTIONS:
                continue
            if path == Gate.DELEGATED:
                entries.extend((leaf, "delegate", text) for leaf, text in delegated.items())
            else:
                entries.append((path, method, _LEAVES[method].help))
        for path, method, text in entries:
            for depth in range(len(path) - 1):
                prefix = path[:depth + 1]
                if prefix not in nodes:
                    parent = _group(nodes[path[:depth]], groups, path[:depth], depth)
                    nodes[prefix] = parent.add_parser(path[depth], help=f"{path[depth]} commands")
            parent = _group(nodes[path[:-1]], groups, path[:-1], len(path) - 1)
            leaf = parent.add_parser(path[-1], help=text, description=text)
            _LEAVES[method].arguments(leaf)
            leaf.set_defaults(path=path, method=method)
    return root


def _split(words: list[str]) -> tuple[list[str], list[str]]:
    """Cut the line where cgitsync's own words begin: after a delegated path, or after `login TWIN`."""
    if len(words) >= 2 and words[0] in ("OPX", "DEV"):
        path = DelegatedOps.match(words[1:])
        if path is not None:
            cut = 1 + len(path)
            return words[:cut], words[cut:]
    if len(words) >= 3 and words[1] == "login" and not words[2].startswith("-"):
        return words[:3], words[3:]
    return words, []


def _report(result: object, args: argparse.Namespace) -> int:
    if isinstance(result, int):
        return result
    report = result  # a dict
    if args.method == "user_credential":
        from atcgs.credential import CredentialReport

        print(json.dumps(report, indent=2, ensure_ascii=False) if args.json else CredentialReport.render(report))  # type: ignore[arg-type]
        return 0 if report["ok"] else 1  # type: ignore[index]
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command line; returns 0 done, 1 external failure, 2 bad input, 3 refused."""
    words = list(sys.argv[1:] if argv is None else argv)
    lead = 0
    while lead < len(words) and words[lead] in _QUIET:
        lead += 1
    Logs.configure(quiet=lead > 0)
    try:
        Workspace.require_pixi()
        refusal = LegacySpelling.refusal(words[lead:])
        if refusal is not None:
            LOG.warning("%s", refusal)
            return 2
        line, tail = _split(words[lead:])
        args = build_parser().parse_args([*words[:lead], *line])
        args.tail = tail
        LOG.info("cgs %s", " ".join(args.path))
        result = _LEAVES[args.method].call(Gate(args.layer), args)
        return _report(result, args)
    except SystemExit as stop:  # argparse: --help and --version
        return stop.code if isinstance(stop.code, int) else 0
    except PermissionError as exc:  # Unauthorized, AccessRefused
        LOG.warning("%s", exc)
        return 3
    except RuntimeError as exc:  # gh, git, ssh-agent or cgitsync failed: the request was right, the world was not
        LOG.error("%s", exc)
        return 1
    except (ValueError, OSError, tomllib.TOMLDecodeError) as exc:
        LOG.error("%s", exc)
        return 2
