"""Old spellings of 1.x, refused with a one-line pointer to the new form (D7)."""

from __future__ import annotations

import logging
from typing import Sequence

LOG = logging.getLogger(__name__)

__all__ = ["LegacySpelling"]

_LAYERS = ("OPX", "DEV", "USR")


class LegacySpelling:
    """Recognise a 1.x spelling before argparse sees it; nothing is executed."""

    @staticmethod
    def _line(old: str, new: str) -> str:
        return f'cgs: "{old}" is now "{new}"'

    @staticmethod
    def refusal(argv: Sequence[str]) -> str | None:
        """The refusal line for an old spelling (argv is what follows `cgs`), else None."""
        words = list(argv)
        if not words:
            return None
        layer, rest = words[0], words[1:]
        line = LegacySpelling._line
        if layer in _LAYERS and not rest:
            return line(layer, f"{layer} transition")
        if layer == "PUB" and not rest:
            return line("PUB", "PUB answer")
        if layer not in (*_LAYERS, "PUB") or not rest:
            return None
        verb, tail = rest[0], rest[1:]
        if verb in (".omniscience", ".cgitsync"):
            return line(f"{layer} {verb}", f"{layer} mount {verb.lstrip('.')}")
        if verb == "request" and tail and tail[0] not in ("keys", "register") and tail[0] not in ("-h", "--help"):
            if tail[0] in ("--register", "--name"):
                return line(f"{layer} request --register P=R ... [--name N] OUT.toml",
                            f"{layer} request register OUT.toml P=R ... [--name N]")
            return line(f"{layer} request OUT REPO ROLE ...", f"{layer} request keys OUT REPO ROLE ...")
        if verb == "generate-ukey":
            if "--from" in tail:
                return line(f"{layer} generate-ukey --from PATH", f"{layer} ukey adopt PATH")
            return line(f"{layer} generate-ukey", f"{layer} ukey regenerate")
        if layer == "OPX" and verb == "init" and "--from" in tail:
            return line("OPX init --from PATH", "OPX ukey adopt PATH")
        return None
