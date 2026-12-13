"""Logging set-up: the one place that installs a handler (called by cli.main and by tests)."""

from __future__ import annotations

import logging
import sys
from typing import IO

LOG = logging.getLogger(__name__)
AUDIT = logging.getLogger("atcgs.audit")

__all__ = ["AUDIT", "Logs"]

_FORMAT = "%(levelname)s %(name)s: %(message)s"


class Logs:
    """The handler of the `atcgs` logger: stderr, one format, no log file."""

    _handler: logging.Handler | None = None

    @classmethod
    def configure(cls, quiet: bool = False, stream: IO[str] | None = None) -> None:
        """Install (or replace) the handler; quiet drops INFO but keeps audit events at INFO."""
        root = logging.getLogger("atcgs")
        if cls._handler is not None:
            root.removeHandler(cls._handler)
        handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
        handler.setFormatter(logging.Formatter(_FORMAT))
        root.addHandler(handler)
        cls._handler = handler
        root.setLevel(logging.WARNING if quiet else logging.INFO)
        AUDIT.setLevel(logging.INFO)
