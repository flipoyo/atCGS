"""The OpFrontier: the four selectors, the three transitions and the evidence states.

The system invariants, GitTree operations, memory, integrity and release semantics
remain exclusively in ComplexGitSync. This module only names the layers and the
single approved edges between them.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum
from typing import Mapping

from ComplexGitSync.orchestre.op_levels import LEVELS

LOG = logging.getLogger(__name__)

__all__ = [
    "FRONTIERS",
    "PRIME_CGS",
    "PRIME_G",
    "ROLE_CODES",
    "TRANSITIONS",
    "Evidence",
    "OpFrontier",
    "Transition",
    "Unauthorized",
]

# PRIME G is an ontology, not an alternate implementation of CGS invariants.
PRIME_G: tuple[str, ...] = ("NAME", "NODE", "EDGE", "OP*")

# The four levels are ComplexGitSync's (LinkAtCGS, op_levels), not atCGS's: one definition,
# used by both sides of the OpFrontier. The only executable @cgs selectors.
PRIME_CGS: tuple[str, ...] = tuple(LEVELS)

# (source_artifact, source_layer, destination_layer, destination_artifact).
# Four layers, three edges: PUB is terminal and no fourth edge exists.
TRANSITIONS: tuple[tuple[str, str, str, str], ...] = (
    (".gts", "OPX", "DEV", ".cgs"),
    (".cgs", "DEV", "USR", ".toml"),
    (".toml", "USR", "PUB", ".omniscience"),
)

# CGS-owned frontiers, not @cgitsync GitTree mounts; `*G` is kept literally.
FRONTIERS: tuple[tuple[str, tuple[str, str, str]], ...] = (
    (".poe", (".omniscience", ".cgs", "*G")),
    (".opx", (".cgitsync", ".omniscience", ".gts")),
)

# A level's 4-bit code is its PoE vector over (NAME, NODE, EDGE, OP), from ComplexGitSync:
# OPX 0000, DEV 1000, USR 1100, PUB 1111. OPX is POE.
ROLE_CODES: Mapping[str, str] = {
    level: "".join("1" if bit else "0" for bit in (poe.name, poe.node, poe.edge, poe.op))
    for level, poe in LEVELS.items()
}


class Evidence(str, Enum):
    """Distinct evidence states; only a real verifier may ever yield VERIFIED."""

    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    INVALID = "invalid"
    UNAVAILABLE = "unavailable"
    UNAUTHORIZED = "unauthorized"
    NOT_REGISTERED = "not_registered"


class Unauthorized(PermissionError):
    """A selector or requester lacks the explicit grant for a PRIVATE frontier."""


@dataclass(frozen=True, slots=True)
class Transition:
    """Typed boundary descriptor; it never carries the artifact's contents."""

    source_artifact: str
    source_layer: str
    destination_layer: str
    destination_artifact: str
    evidence: Evidence = Evidence.UNVERIFIED

    def as_tuple(self) -> tuple[str, str, str, str]:
        """The four fields, in the order of TRANSITIONS."""
        return (self.source_artifact, self.source_layer, self.destination_layer, self.destination_artifact)

    def as_dict(self) -> dict[str, object]:
        """The JSON form: the edge and its evidence."""
        return {"transition": list(self.as_tuple()), "evidence": self.evidence.value}


@dataclass(frozen=True, slots=True)
class OpFrontier:
    """Minimal CGS -> CGS-ALPHA routing contract; never a second Op engine."""

    source: str = "CGS"
    target: str = "CGS-ALPHA"

    def serve_poex(self) -> tuple[str, str, str, str]:
        """Serve the exact POEX frontier descriptor; no execution or proof verdict."""
        return ("POEX", "NODE", "DELTA", "OPX")

    def emit(self, from_layer: str, to_layer: str) -> Transition:
        """Return the single approved edge; skips, reversals and new edges fail (ValueError)."""
        for edge in TRANSITIONS:
            if edge[1:3] == (from_layer, to_layer):
                return Transition(*edge)
        raise ValueError(f"no OpFrontier transition {from_layer!r} -> {to_layer!r}")

    def outgoing(self, layer: str) -> Transition | None:
        """The layer's outgoing transition (None for PUB); an unknown layer is a ValueError."""
        if layer not in PRIME_CGS:
            raise ValueError(f"unsupported @cgs selector: {layer!r}")
        return next((Transition(*edge) for edge in TRANSITIONS if edge[1] == layer), None)
