"""The @cgs GitRepo frontiers: a PUBLIC and a PRIVATE mount, and the table that resolves them."""

from __future__ import annotations

import logging
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Mapping

from atcgs.frontier import FRONTIERS, Evidence, Unauthorized

if TYPE_CHECKING:
    from atcgs.authorization import Authorization

LOG = logging.getLogger(__name__)

__all__ = [
    "MOUNTS_ENV",
    "MOUNT_POLICY",
    "PRIVATE",
    "PRIVATE_LAYERS",
    "PUBLIC",
    "CgsMount",
    "MountTable",
]

PUBLIC, PRIVATE = ".omniscience", ".cgitsync"
MOUNT_POLICY: Mapping[str, str] = {PUBLIC: "PUBLIC", PRIVATE: "PRIVATE"}
PRIVATE_LAYERS = frozenset({"OPX", "DEV"})
MOUNTS_ENV = "ATCGS_MOUNTS"

_COMMIT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_SEGMENT = re.compile(r"[A-Za-z0-9_.-]+")
_HOST = re.compile(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_MOUNT_FIELDS = frozenset({"name", "repository", "ref", "commit", "policy", "writable", "provenance"})


@dataclass(frozen=True, slots=True)
class CgsMount:
    """A @cgs GitRepo frontier, unrelated to @cgitsync GitTree/Memory mounts."""

    name: str
    repository: str
    ref: str
    commit: str
    policy: str
    writable: bool = False
    provenance: str = ""

    def __post_init__(self) -> None:
        # Messages name the mount, never the (possibly PRIVATE) repository.
        if MOUNT_POLICY.get(self.name) != self.policy:
            raise ValueError(f"mount {self.name!r} is not bound to its frozen policy")
        if self.policy == "PUBLIC" and self.writable is not False:
            raise ValueError(f"mount {self.name!r} is PUBLIC and must be read-only")
        if not isinstance(self.writable, bool):
            raise ValueError(f"mount {self.name!r}: writable must be a boolean")
        if CgsMount.identity_of(self.repository) is None:
            raise ValueError(f"mount {self.name!r}: invalid repository identity")
        if not self.ref or ".." in self.ref or self.ref.startswith(("-", "/")):
            raise ValueError(f"mount {self.name!r}: invalid ref")
        if not _COMMIT.fullmatch(self.commit):
            raise ValueError(f"mount {self.name!r}: ref must be pinned to a full commit id")

    @staticmethod
    def identity_of(repository: str) -> str | None:
        """Canonical `host/owner/name` identity, or None for local paths and traversal."""
        if repository.startswith("github:"):
            host, path = "github.com", repository[len("github:"):]
        elif repository.startswith("https://"):
            host, _, path = repository[len("https://"):].partition("/")
            if not _HOST.fullmatch(host):
                return None
        else:
            return None
        segments = path.removesuffix(".git").split("/")
        if len(segments) != 2 or any(s in {".", ".."} or not _SEGMENT.fullmatch(s) for s in segments):
            return None
        return "/".join([host.lower(), *(s.lower() for s in segments)])

    @property
    def identity(self) -> str:
        """The canonical identity of the repository."""
        return CgsMount.identity_of(self.repository)  # type: ignore[return-value]

    def public_view(self) -> dict[str, str]:
        """Allowlisted fields only; no evidence is claimed without a verifier."""
        return {"repository": self.repository, "commit": self.commit, "evidence": Evidence.UNVERIFIED.value}

    def private_view(self) -> dict[str, object]:
        """Every field of a PRIVATE mount, for an authorized OPX or DEV."""
        return {
            "name": self.name, "repository": self.repository, "ref": self.ref, "commit": self.commit,
            "policy": self.policy, "writable": self.writable, "evidence": Evidence.UNVERIFIED.value,
        }


@dataclass(frozen=True, slots=True)
class MountTable:
    """The mounts an operator configured; PRIVATE ones resolve only for an authorized OPX or DEV."""

    mounts: tuple[CgsMount, ...] = ()

    def __post_init__(self) -> None:
        names = [mount.name for mount in self.mounts]
        if len(set(names)) != len(names):
            raise ValueError("duplicate @cgs mount name")
        if len({mount.identity for mount in self.mounts}) != len(self.mounts):
            raise ValueError("one GitRepo cannot back both PUBLIC and PRIVATE mounts")

    @classmethod
    def load(cls, path: Path) -> MountTable:
        """Read a mounts TOML file; an unknown or missing field is a ValueError."""
        with path.open("rb") as handle:
            entries = tomllib.load(handle).get("mount", [])
        LOG.info("loaded mounts from %s", path)
        mounts = []
        for entry in entries:
            if not isinstance(entry, dict) or not set(entry) <= _MOUNT_FIELDS:
                raise ValueError("unknown @cgs mount field")
            try:
                mounts.append(CgsMount(**entry))
            except TypeError:
                raise ValueError("incomplete @cgs mount entry") from None
        return cls(tuple(mounts))

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> MountTable:
        """The table named by ATCGS_MOUNTS, or an empty one."""
        path = (os.environ if env is None else env).get(MOUNTS_ENV)
        return cls.load(Path(path)) if path else cls()

    def public(self) -> CgsMount | None:
        """The PUBLIC mount, if configured."""
        return next((mount for mount in self.mounts if mount.policy == "PUBLIC"), None)

    def resolve(self, name: str, layer: str, authorization: Authorization) -> CgsMount | None:
        """Resolve one frontier; PRIVATE needs an authorized OPX/DEV, no fallback."""
        if name not in MOUNT_POLICY:
            raise ValueError(f"unknown @cgs mount: {name!r}")
        if MOUNT_POLICY[name] == "PRIVATE":
            if layer not in PRIVATE_LAYERS:
                raise Unauthorized(f"{layer} cannot access PRIVATE {name}")
            authorization.require(layer)
        return next((mount for mount in self.mounts if mount.name == name), None)

    def public_answer(self) -> dict[str, object]:
        """PUB: read-only PUBLIC view; never touches PRIVATE mounts or the core."""
        mount = self.public()
        return {
            "layer": "PUB",
            "frontier": {".poe": list(dict(FRONTIERS)[".poe"])},
            "requestable": "*G",
            PUBLIC: mount.public_view() if mount else {"evidence": Evidence.UNAVAILABLE.value},
        }
