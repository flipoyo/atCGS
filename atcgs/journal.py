"""The identity and access journals (REFERENCE.md § 6 and § 3.4).

Two JSON-lines files in one register directory, append-only and hash-chained:

    identity.jsonl  enrol | rotate | revoke       who exists
    access.jsonl    grant | revoke                who may do what, where

Every entry is signed by one key and carries `prev = sha256(previous entry)`.
Reading replays the whole file and refuses it at the first bad link,
signature or rule: there is no partial trust. Writing replays the history
with the new entry first, so an entry that would be refused is never written.

The journals hold UIDs, public keys and signatures only: no login, no name,
no password, no private key.

This module holds one journal file (`Journal`) and the statements that are signed or normalised
(`Statement`); the replay is `atcgs.register.Register`, and what it yields `atcgs.grant`.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Iterable

from atcgs.identity import Identity

__all__ = ["ROLES", "IDENTITY_OPS", "ACCESS_OPS", "JournalError", "Journal", "Statement"]

LOG = logging.getLogger(__name__)
AUDIT = logging.getLogger("atcgs.audit")

ROLES = ("OPX", "DEV", "USR")  # PUB is the absence of a grant
IDENTITY_OPS = ("enrol", "rotate", "revoke")
ACCESS_OPS = ("grant", "revoke")
_ENTRY_KEYS = {"seq", "prev", "op", "uid", "body", "signer", "sig"}


class JournalError(ValueError):
    """A journal is refused as a whole; the message says at which entry and why."""


class Statement:
    """What is signed, and the canonical forms of what is stored. Never instantiated."""

    @staticmethod
    def canonical(obj: object) -> bytes:
        """The one JSON form of *obj* that is hashed, signed and written."""
        return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()

    @staticmethod
    def enrol(pub: bytes) -> bytes:
        """What a new user signs with IDSK to prove possession of IDPUB."""
        return b"atCGS/enrol/v1\n" + pub

    @staticmethod
    def rotate(old_uid: str, new_pub: bytes) -> bytes:
        """What the new key signs to accept the old UID's history."""
        return b"atCGS/rotate/v1\n" + old_uid.encode() + b"\n" + new_pub

    @staticmethod
    def signable(kind: str, entry: dict) -> bytes:
        """The bytes an entry's signature covers: its kind and every field but `sig`."""
        return f"atCGS/journal/v1/{kind}\n".encode() + Statement.canonical(
            {k: v for k, v in entry.items() if k != "sig"})

    @staticmethod
    def b64(data: bytes) -> str:
        return base64.b64encode(data).decode()

    @staticmethod
    def unb64(text: object, what: str) -> bytes:
        """The bytes of base64 *text*; JournalError when it is not base64."""
        try:
            return base64.b64decode(str(text), validate=True)
        except ValueError:
            raise JournalError(f"{what} is not base64") from None

    @staticmethod
    def ssh_public(text: str) -> str:
        """Normalise an OpenSSH Ed25519 public key to `ssh-ed25519 <base64>`, comment dropped."""
        parts = text.split()
        if len(parts) < 2 or parts[0] != "ssh-ed25519":
            raise JournalError("an ssh key must be an ssh-ed25519 public key")
        blob = Statement.unb64(parts[1], "ssh key")
        if not blob.startswith(b"\x00\x00\x00\x0bssh-ed25519"):
            raise JournalError("an ssh key must be an ssh-ed25519 public key")
        return f"ssh-ed25519 {parts[1]}"

    @staticmethod
    def fingerprint(ssh_pub: str) -> str:
        """The SHA256 fingerprint, as `ssh-add -l` and `ssh-keygen -l` print it."""
        blob = base64.b64decode(Statement.ssh_public(ssh_pub).split()[1])
        return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


class Journal:
    """One append-only, hash-chained JSON-lines file."""

    ZERO = "0" * 64  # the `prev` of the first entry

    def __init__(self, path: Path, kind: str) -> None:
        if kind not in ("identity", "access"):
            raise ValueError(f"unknown journal kind: {kind!r}")
        self.path, self.kind = path, kind

    @staticmethod
    def digest(entry: dict) -> str:
        """sha256 of an entry's canonical form: the `prev` of the entry after it."""
        return hashlib.sha256(Statement.canonical(entry)).hexdigest()

    def entries(self) -> list[dict]:
        """Every entry of the file, as written; empty when there is no file. Raises JournalError if a line is no entry."""
        if not self.path.exists():
            return []
        LOG.info("load %s journal %s", self.kind, self.path)
        entries = []
        for number, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                raise JournalError(f"{self.kind} entry {number}: not JSON") from None
            if not isinstance(entry, dict) or set(entry) != _ENTRY_KEYS:
                raise JournalError(f"{self.kind} entry {number}: wrong fields")
            entries.append(entry)
        return entries

    def draft(self, entries: list[dict], op: str, uid: str, body: dict, signer: Identity) -> dict:
        """The next entry after *entries*, signed by *signer*; nothing is written."""
        entry = {
            "seq": len(entries) + 1,
            "prev": Journal.digest(entries[-1]) if entries else Journal.ZERO,
            "op": op, "uid": uid, "body": body, "signer": signer.uid,
        }
        entry["sig"] = Statement.b64(signer.sign(Statement.signable(self.kind, entry)))
        return entry

    def write(self, entries: Iterable[dict]) -> None:
        """Replace the file by *entries*, through a temporary file and an atomic rename."""
        entries = list(entries)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        draft = self.path.with_name(f".{self.path.name}.tmp")
        draft.write_text("".join(Statement.canonical(e).decode() + "\n" for e in entries), encoding="utf-8")
        os.replace(draft, self.path)
        AUDIT.info("write %s journal %s entries=%d", self.kind, self.path, len(entries))
