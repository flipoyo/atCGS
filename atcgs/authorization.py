"""The owner's grant of the PRIVATE layers, read from the operator environment only."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Mapping

from atcgs.frontier import Unauthorized
from atcgs.mounts import PRIVATE_LAYERS

LOG = logging.getLogger(__name__)

__all__ = ["AUTHORIZE_ENV", "Authorization"]

# Operator configuration; never read from the request arguments (S5).
AUTHORIZE_ENV = "ATCGS_AUTHORIZE"


@dataclass(frozen=True, slots=True)
class Authorization:
    """Explicit owner grant: only OPX and/or DEV can ever be granted."""

    layers: frozenset[str] = frozenset()

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Authorization:
        """Read ATCGS_AUTHORIZE; a grant of anything but OPX or DEV is a ValueError."""
        raw = (os.environ if env is None else env).get(AUTHORIZE_ENV, "")
        granted = frozenset(part.strip() for part in raw.split(",") if part.strip())
        if not granted <= PRIVATE_LAYERS:
            raise ValueError(f"{AUTHORIZE_ENV} may only grant OPX and/or DEV")
        return cls(granted)

    def require(self, layer: str) -> None:
        """Raise Unauthorized unless *layer* is granted."""
        if layer not in PRIVATE_LAYERS or layer not in self.layers:
            raise Unauthorized(f"{layer} requires explicit owner authorization ({AUTHORIZE_ENV}): "
                               f"type {AUTHORIZE_ENV}={layer} in front, as in `{AUTHORIZE_ENV}={layer} pixi run cgs {layer} ...`")
