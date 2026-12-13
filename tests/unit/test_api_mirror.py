"""The command line mirrors the Python API one-to-one: the parser and `Gate` name the same actions."""
# ruff: noqa: I001

from __future__ import annotations

import argparse
import inspect

import lane_stubs  # noqa: F401 - stand-ins for classes of other lanes, until merged; keep it first (ruff: I001 off)
from atcgs import Gate
from atcgs.cli import build_parser
from atcgs.delegation import DelegatedOps
from atcgs.frontier import PRIME_CGS


def _subparsers(parser):
    return next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)


def _leaves(parser, path=()):
    group = _subparsers(parser)
    if group is None:
        yield path
        return
    for name, child in group.choices.items():
        yield from _leaves(child, (*path, name))


def _layer_leaves(layer: str) -> set[tuple[str, ...]]:
    layers = _subparsers(build_parser())
    return set(_leaves(layers.choices[layer]))


def test_every_gate_method_is_an_action_and_every_action_a_method():
    public = {name for name, member in inspect.getmembers(Gate, inspect.isfunction) if not name.startswith("_")}
    assert set(Gate.ACTIONS.values()) == public
    assert set(Gate.ALLOWED) == public


def test_the_parser_leaves_are_the_actions_for_each_layer():
    delegated = set(DelegatedOps.paths())
    for layer in PRIME_CGS:
        expected = set()
        for path, method in Gate.ACTIONS.items():
            if layer not in Gate.ALLOWED[method] or path in Gate.TAIL_ACTIONS:
                continue
            expected |= delegated if path == Gate.DELEGATED else {path}
        assert _layer_leaves(layer) == expected, layer


def test_the_union_of_parser_leaves_is_the_action_table_less_the_login_tail():
    seen = set().union(*(_layer_leaves(layer) for layer in PRIME_CGS))
    declared = {path for path in Gate.ACTIONS if path != Gate.DELEGATED and path not in Gate.TAIL_ACTIONS}
    assert seen == declared | set(DelegatedOps.paths())
    assert Gate.TAIL_ACTIONS == {("login", "promote")}


def test_every_public_gate_method_documents_its_exceptions():
    for name, member in inspect.getmembers(Gate, inspect.isfunction):
        if name.startswith("_"):
            continue
        doc = inspect.getdoc(member) or ""
        assert "Raises:" in doc, f"Gate.{name} has no Raises section"


def test_no_gate_signature_takes_a_login_or_a_password():
    for name, member in inspect.getmembers(Gate, inspect.isfunction):
        for parameter in inspect.signature(member).parameters:
            assert parameter not in {"login", "password", "passphrase", "secret", "seed"} or name == "login", (name, parameter)
    assert "password" not in inspect.signature(Gate.login).parameters
    assert "password" not in inspect.signature(Gate.__init__).parameters
