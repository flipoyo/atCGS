"""What the two journals say, once both are verified: a `Grant` per (UID line, repository) and the `State`."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from atcgs.journal import Statement

__all__ = ["Grant", "State"]

LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Grant:
    repo: str
    role: str
    ssh: str

    @property
    def fingerprint(self) -> str:
        return Statement.fingerprint(self.ssh)


@dataclass
class State:
    """What the two journals say, once both are verified."""

    opx: str
    active: dict[str, bytes] = field(default_factory=dict)  # UID -> IDPUB
    origin: dict[str, str] = field(default_factory=dict)  # UID -> first UID of its rotation line
    retired: set[str] = field(default_factory=set)  # rotated away or revoked
    grants: dict[tuple[str, str], Grant] = field(default_factory=dict)  # (origin UID, repo)

    def known(self, uid: str) -> bool:
        return uid in self.origin

    def is_active(self, uid: str) -> bool:
        return uid in self.active

    def roles(self, uid: str) -> dict[str, Grant]:
        """The grants of an active UID, by repo; an empty map means PUB everywhere."""
        if not self.is_active(uid):
            return {}
        line = self.origin[uid]
        return {repo: grant for (owner, repo), grant in self.grants.items() if owner == line}

    def role(self, uid: str, repo: str) -> str:
        grant = self.roles(uid).get(repo)
        return grant.role if grant else "PUB"
