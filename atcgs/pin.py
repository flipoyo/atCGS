"""The OPX pin: the one public key every register is checked against (spec/opx.toml).

    # atCGS OPX: the key every register trusts. Written by `@cgs OPX init`; never edited by hand.
    [[pin]]
    opx_pub = "qL1FhYN4yQrRd6/cOa92zPG6rsu2t8JXirlntzsYDMo="
    uid     = "35c65c668cb895b0fff2e5ca094bbc465ee27f5cf43159a6ca72f33ed161d104"
    since   = 2026-11-05

The file is written by appending only: the last `[[pin]]` is the key in force, the earlier ones stay as history.
A pin made before this file existed, `spec/contracts.toml [identity] opx_pub`, is still read when there is none.
The pin cannot be a line of the register: the register is verified against it.
"""

from __future__ import annotations

import base64
import datetime
import logging
import tomllib
from pathlib import Path

__all__ = ["PIN_FILE", "LEGACY_FILE", "HEADER", "Pin"]

LOG = logging.getLogger(__name__)
AUDIT = logging.getLogger("atcgs.audit")

PIN_FILE = Path("spec") / "opx.toml"
LEGACY_FILE = Path("spec") / "contracts.toml"
HEADER = """\
# atCGS OPX: the key every register trusts. Written by `@cgs OPX init`; never edited by hand.
# Append-only: the last [[pin]] is in force, the earlier ones are history.
"""


class Pin:
    """The pin of one tree: *root*/spec/opx.toml, appended to and never rewritten."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    @property
    def path(self) -> Path:
        return self.root / PIN_FILE

    @staticmethod
    def _decode(text: str) -> bytes:
        pub = base64.b64decode(text, validate=True)
        if len(pub) != 32:
            raise ValueError("the pinned OPX key is not a 32-byte Ed25519 key")
        return pub

    def history(self) -> list[dict[str, object]]:
        """Every [[pin]] of the file, oldest first; empty when there is no such file."""
        if not self.path.is_file():
            return []
        LOG.info("load pin %s", self.path)
        return list(tomllib.loads(self.path.read_text(encoding="utf-8")).get("pin", []))

    def read(self) -> bytes | None:
        """The key in force: the last [[pin]], else the legacy `contracts.toml` line, else None.

        Raises ValueError when the pinned text is not a 32-byte base64 key.
        """
        pins = self.history()
        if pins:
            return self._decode(str(pins[-1]["opx_pub"]))
        legacy = self.root / LEGACY_FILE
        if legacy.is_file():
            LOG.info("load legacy pin %s", legacy)
            text = tomllib.loads(legacy.read_text(encoding="utf-8")).get("identity", {}).get("opx_pub", "")
            return self._decode(text) if text else None
        return None

    def append(self, pub: bytes, uid: str, when: datetime.date | None = None) -> bool:
        """Pin *pub*: append a [[pin]] unless it is already the key in force. Returns whether it wrote.

        Nothing is ever rewritten. A different key is appended after the older one(s), which stay as history.
        """
        if self.read() == pub:
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        block = (f'\n[[pin]]\nopx_pub = "{base64.b64encode(pub).decode()}"\nuid     = "{uid}"\n'
                 f"since   = {(when or datetime.date.today()).isoformat()}\n")
        with self.path.open("a", encoding="utf-8") as handle:
            if self.path.stat().st_size == 0:
                handle.write(HEADER)
            handle.write(block)
        AUDIT.info("pin written %s uid=%s", self.path, uid)
        return True
