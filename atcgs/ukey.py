"""The UniversalKey, the cover of a user's ssh keys (REFERENCE.md § 6).

    UniversalKey = "CGSG" | version (1) | nonce (12) | ChaCha20-Poly1305(key, plaintext) | tag (16)
          = 4 + 1 + 12 + 8 159 + 16 = 8 192 bytes = 256 x 256 bits           (level 0)

The size grows by a factor 4 when the keys no longer fit: level 1 is 32 KiB (512 x 512 bits), level 2 is
128 KiB (1024 x 1024). The format is the same at every level; the level is read from the file length. A UniversalKey
never shrinks, and its size tells the level, never the number of keys.

The key is HKDF(IDSEED), so only the user's login and password open it. The
plaintext is a length-prefixed JSON list of (repo, role, OpenSSH private key),
zero-padded to a fixed size: the UniversalKey never tells how many keys it holds.
"""

from __future__ import annotations

import json
import logging
import os
import struct
from dataclasses import dataclass
from typing import Iterable, Sequence

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
    load_ssh_private_key,
)

from atcgs.identity import UNIVERSAL_KEY_INFO, Identity

__all__ = [
    "SIDE", "UNIVERSAL_KEY_BYTES", "GROWTH", "MAX_LEVEL", "MAGIC", "VERSION", "NONCE", "TAG", "HEADER",
    "PLAINTEXT", "UNIVERSAL_KEY_INFO", "UniversalKeyError", "SshKey", "UniversalKey",
]

LOG = logging.getLogger(__name__)

SIDE = 256  # level 0
UNIVERSAL_KEY_BYTES = SIDE * SIDE // 8  # 8 192
GROWTH = 4  # each level holds 4 times as many bytes as the one before
MAX_LEVEL = 4  # 2 MiB: about 4 500 keys
MAGIC, VERSION = b"CGSG", 1
NONCE, TAG = 12, 16
HEADER = len(MAGIC) + 1 + NONCE  # 17
PLAINTEXT = UNIVERSAL_KEY_BYTES - HEADER - TAG  # 8 159, level 0
_LENGTH = struct.Struct(">I")


class UniversalKeyError(ValueError):
    """The UniversalKey does not open, or the keys do not fit in it."""


@dataclass(frozen=True, slots=True, repr=False)
class SshKey:
    """One ssh key of the bundle: the private half lives only in memory."""

    repo: str
    role: str
    private: str  # OpenSSH private key, unencrypted, in memory only

    @classmethod
    def generate(cls, repo: str, role: str) -> SshKey:
        """A new Ed25519 key for *repo* at *role*."""
        pem = Ed25519PrivateKey.generate().private_bytes(Encoding.PEM, PrivateFormat.OpenSSH, NoEncryption())
        return cls(repo, role, pem.decode())

    @property
    def public(self) -> str:
        key = load_ssh_private_key(self.private.encode(), password=None)
        return key.public_key().public_bytes(Encoding.OpenSSH, PublicFormat.OpenSSH).decode()

    def __repr__(self) -> str:
        return f"SshKey(repo={self.repo!r}, role={self.role!r})"


class UniversalKey:
    """The bytes of a UniversalKey: seal, open, reseal, its levels and its picture. Never instantiated."""

    @staticmethod
    def universal_bytes(level: int = 0) -> int:
        """The size of a UniversalKey of *level*."""
        return UNIVERSAL_KEY_BYTES * GROWTH**level

    @staticmethod
    def plaintext_bytes(level: int = 0) -> int:
        """The room for keys inside a UniversalKey of *level*."""
        return UniversalKey.universal_bytes(level) - HEADER - TAG

    @staticmethod
    def side(level: int = 0) -> int:
        """The edge, in bits, of the square a UniversalKey of *level* is drawn as."""
        return SIDE * 2**level

    @staticmethod
    def level_of(ukey: bytes) -> int:
        """The level a UniversalKey's length names; UniversalKeyError for any other length."""
        for level in range(MAX_LEVEL + 1):
            if len(ukey) == UniversalKey.universal_bytes(level):
                return level
        raise UniversalKeyError("not a UniversalKey: wrong size, magic or version")

    @staticmethod
    def _payload(keys: Sequence[SshKey]) -> bytes:
        return json.dumps([{"repo": k.repo, "role": k.role, "private": k.private} for k in keys]).encode()

    @staticmethod
    def _fit(used: int) -> int:
        """The smallest level whose plaintext holds *used* bytes."""
        for level in range(MAX_LEVEL + 1):
            if used <= UniversalKey.plaintext_bytes(level):
                return level
        raise UniversalKeyError(f"these ssh keys do not fit in a UniversalKey, even at level {MAX_LEVEL}")

    @staticmethod
    def usage(keys: Sequence[SshKey], level: int = 0) -> tuple[int, int]:
        """(bytes used, bytes available at the level the keys need, at least *level*): how full a UniversalKey is."""
        used = _LENGTH.size + len(UniversalKey._payload(keys))
        level = max(level, UniversalKey._fit(used))
        return used, UniversalKey.plaintext_bytes(level)

    @staticmethod
    def seal(identity: Identity, keys: Sequence[SshKey], min_level: int = 0) -> bytes:
        """Seal the ssh keys into a fresh UniversalKey; a new nonce each time.

        The UniversalKey has the smallest level the keys fit in, and never less than *min_level*: it grows, it does
        not shrink. Raises UniversalKeyError when the keys fit at no level.
        """
        payload = UniversalKey._payload(keys)
        level = max(min_level, UniversalKey._fit(_LENGTH.size + len(payload)))
        size = UniversalKey.plaintext_bytes(level)
        plaintext = _LENGTH.pack(len(payload)) + payload
        plaintext += bytes(size - len(plaintext))
        nonce = os.urandom(NONCE)
        header = MAGIC + bytes([VERSION]) + nonce
        ukey = header + ChaCha20Poly1305(identity.universal_seal_key()).encrypt(nonce, plaintext, header)
        assert len(ukey) == UniversalKey.universal_bytes(level)
        LOG.debug("sealed level=%d keys=%d", level, len(keys))
        return ukey

    @staticmethod
    def open(identity: Identity, ukey: bytes) -> list[SshKey]:
        """Open a UniversalKey; a wrong login/password or a single changed bit is refused.

        Raises UniversalKeyError.
        """
        UniversalKey.level_of(ukey)  # any level is accepted; the length names it
        if ukey[:4] != MAGIC or ukey[4] != VERSION:
            raise UniversalKeyError("not a UniversalKey: wrong size, magic or version")
        header, nonce = ukey[:HEADER], ukey[5:HEADER]
        try:
            plaintext = ChaCha20Poly1305(identity.universal_seal_key()).decrypt(nonce, ukey[HEADER:], header)
        except InvalidTag:
            raise UniversalKeyError(
                "the UniversalKey does not open: wrong login/password, or the UniversalKey was altered") from None
        (length,) = _LENGTH.unpack_from(plaintext)
        keys = [SshKey(e["repo"], e["role"], e["private"]) for e in json.loads(plaintext[4:4 + length])]
        LOG.debug("opened keys=%d", len(keys))
        return keys

    @staticmethod
    def reseal(identity: Identity, ukey: bytes | None, added: Iterable[SshKey]) -> bytes:
        """Add keys to an existing UniversalKey (or start one) and seal it again. Raises UniversalKeyError."""
        keys = UniversalKey.open(identity, ukey) if ukey else []
        return UniversalKey.seal(identity, [*keys, *added], min_level=UniversalKey.level_of(ukey) if ukey else 0)

    @staticmethod
    def to_pbm(ukey: bytes) -> bytes:
        """The UniversalKey as a 256x256 1-bit image (binary PBM), to look at: it is noise."""
        edge = UniversalKey.side(UniversalKey.level_of(ukey))
        return f"P4\n{edge} {edge}\n".encode() + ukey
