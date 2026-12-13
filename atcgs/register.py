"""The register: the identity and access journals of one directory, replayed under the pinned OPX key.

`Register.state()` replays both journals and refuses them as a whole at the first bad link, signature or rule;
a write replays the history with the new entry first, so an entry that would be refused is never written
(REFERENCE.md § 6 and § 3.4).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from atcgs.grant import Grant, State
from atcgs.identity import Identity
from atcgs.journal import ROLES, Journal, JournalError, Statement

__all__ = ["Register"]

LOG = logging.getLogger(__name__)
AUDIT = logging.getLogger("atcgs.audit")

_HEX64 = re.compile(r"[0-9a-f]{64}")
_REPO = re.compile(r"(github:|https://)[A-Za-z0-9_.\-/]+")


class Register:
    """The register directory holding both journals; OPX's public key is the root of trust."""

    def __init__(self, directory: Path, opx_pub: bytes) -> None:
        self.directory, self.opx_pub = Path(directory), opx_pub
        self.identity = Journal(self.directory / "identity.jsonl", "identity")
        self.access = Journal(self.directory / "access.jsonl", "access")

    # replay
    @staticmethod
    def _check_link(kind: str, entries: list[dict], index: int) -> dict:
        entry = entries[index]
        if entry["seq"] != index + 1:
            raise JournalError(f"{kind} entry {index + 1}: out of sequence")
        prev = Journal.digest(entries[index - 1]) if index else Journal.ZERO
        if entry["prev"] != prev:
            raise JournalError(f"{kind} entry {index + 1}: broken chain")
        if not isinstance(entry["body"], dict) or not _HEX64.fullmatch(str(entry["uid"])):
            raise JournalError(f"{kind} entry {index + 1}: malformed")
        return entry

    @staticmethod
    def _check_sig(kind: str, entry: dict, pub: bytes | None) -> None:
        if pub is None or Identity.uid_of(pub) != entry["signer"]:
            raise JournalError(f"{kind} entry {entry['seq']}: signer not allowed")
        signature = Statement.unb64(entry["sig"], "signature")
        if not Identity.verify(pub, signature, Statement.signable(kind, entry)):
            raise JournalError(f"{kind} entry {entry['seq']}: bad signature")

    @staticmethod
    def _pub(body: dict, key: str, where: str) -> bytes:
        raw = Statement.unb64(body.get(key), where)
        if len(raw) != 32:
            raise JournalError(f"{where}: an IDPUB is 32 bytes")
        return raw

    @staticmethod
    def _replay_identity(entries: list[dict], opx_pub: bytes) -> State:
        state = State(opx=Identity.uid_of(opx_pub))
        for index in range(len(entries)):
            entry = Register._check_link("identity", entries, index)
            op, uid, body, where = entry["op"], entry["uid"], entry["body"], f"identity entry {index + 1}"
            if index == 0 and not (op == "enrol" and uid == state.opx):
                raise JournalError(f"{where}: the journal must open with OPX's own enrol")
            if op == "enrol":
                pub = Register._pub(body, "pub", where)
                if Identity.uid_of(pub) != uid or state.known(uid):
                    raise JournalError(f"{where}: UID mismatch or already known")
                if not Identity.verify(pub, Statement.unb64(body.get("proof"), where), Statement.enrol(pub)):
                    raise JournalError(f"{where}: no proof of possession")
                Register._check_sig("identity", entry, opx_pub)
                state.active[uid], state.origin[uid] = pub, uid
            elif op == "rotate":
                new_pub = Register._pub(body, "pub", where)
                new_uid = Identity.uid_of(new_pub)
                if uid == state.opx or not state.is_active(uid) or state.known(new_uid):
                    raise JournalError(f"{where}: cannot rotate this UID")
                if not Identity.verify(new_pub, Statement.unb64(body.get("proof"), where),
                                       Statement.rotate(uid, new_pub)):
                    raise JournalError(f"{where}: the new key did not sign the rotation")
                Register._check_sig("identity", entry, state.active[uid])
                state.active[new_uid], state.origin[new_uid] = new_pub, state.origin[uid]
                del state.active[uid]
                state.retired.add(uid)
            elif op == "revoke":
                if uid == state.opx or not state.is_active(uid):
                    raise JournalError(f"{where}: cannot revoke this UID")
                signer = opx_pub if entry["signer"] == state.opx else state.active[uid]
                Register._check_sig("identity", entry, signer)
                del state.active[uid]
                state.retired.add(uid)
            else:
                raise JournalError(f"{where}: unknown op {op!r}")
        return state

    @staticmethod
    def _replay_access(entries: list[dict], opx_pub: bytes, state: State) -> None:
        for index in range(len(entries)):
            entry = Register._check_link("access", entries, index)
            op, uid, body, where = entry["op"], entry["uid"], entry["body"], f"access entry {index + 1}"
            Register._check_sig("access", entry, opx_pub)
            if not state.known(uid):
                raise JournalError(f"{where}: unknown UID")
            repo = body.get("repo")
            if not isinstance(repo, str) or not _REPO.fullmatch(repo):
                raise JournalError(f"{where}: invalid repo")
            key = (state.origin[uid], repo)
            if op == "grant":
                if body.get("role") not in ROLES or key in state.grants:
                    raise JournalError(f"{where}: invalid role, or the repo is already granted")
                ssh = Statement.ssh_public(str(body.get("ssh", "")))
                if any(grant.ssh == ssh for grant in state.grants.values()):
                    raise JournalError(f"{where}: this ssh key is already granted")
                state.grants[key] = Grant(repo, body["role"], ssh)
            elif op == "revoke":
                if key not in state.grants:
                    raise JournalError(f"{where}: nothing to revoke")
                del state.grants[key]
            else:
                raise JournalError(f"{where}: unknown op {op!r}")

    def state(self) -> State:
        """Replay both journals under the pinned OPX key. Raises JournalError at the first bad entry."""
        state = Register._replay_identity(self.identity.entries(), self.opx_pub)
        Register._replay_access(self.access.entries(), self.opx_pub, state)
        return state

    def verify_identities(self, entries: list[dict]) -> State:
        """Replay *entries* as an identity journal against the pinned OPX key; JournalError if it fails."""
        return Register._replay_identity(entries, self.opx_pub)

    def _append(self, journal: Journal, op: str, uid: str, body: dict, signer: Identity) -> dict:
        entries = journal.entries()
        entries.append(journal.draft(entries, op, uid, body, signer))
        identity = entries if journal is self.identity else self.identity.entries()
        access = entries if journal is self.access else self.access.entries()
        Register._replay_access(access, self.opx_pub, Register._replay_identity(identity, self.opx_pub))
        journal.write(entries)
        AUDIT.info("register %s %s uid=%s signer=%s", journal.kind, op, uid, signer.uid)
        return entries[-1]

    # identity journal
    def init(self, opx: Identity) -> dict:
        """OPX enrols itself: the first entry, and only with the pinned key. Raises JournalError otherwise."""
        if opx.pub != self.opx_pub:
            raise JournalError("this OPX key is not the pinned one")
        return self.enrol(opx, opx.pub, opx.sign(Statement.enrol(opx.pub)))

    def enrol(self, opx: Identity, pub: bytes, proof: bytes) -> dict:
        """Enrol *pub*, with its proof of possession, signed by OPX. Raises JournalError if refused."""
        body = {"pub": Statement.b64(pub), "proof": Statement.b64(proof)}
        return self._append(self.identity, "enrol", Identity.uid_of(pub), body, opx)

    def rotate(self, old: Identity, new: Identity) -> dict:
        """Move *old*'s history to *new*, signed by both. Raises JournalError if refused."""
        proof = new.sign(Statement.rotate(old.uid, new.pub))
        body = {"pub": Statement.b64(new.pub), "proof": Statement.b64(proof)}
        return self._append(self.identity, "rotate", old.uid, body, old)

    def revoke_identity(self, signer: Identity, uid: str, reason: str = "") -> dict:
        """Revoke *uid*, signed by OPX or by *uid* itself. Raises JournalError if refused."""
        return self._append(self.identity, "revoke", uid, {"reason": reason}, signer)

    # access journal
    def grant(self, opx: Identity, uid: str, repo: str, role: str, ssh: str) -> dict:
        """Grant *role* on *repo* to *uid*, with its ssh public key. Raises JournalError if refused."""
        state = self.state()
        if not state.is_active(uid):
            raise JournalError("only an active UID can be granted")
        body = {"repo": repo, "role": role, "ssh": Statement.ssh_public(ssh)}
        return self._append(self.access, "grant", uid, body, opx)

    def rekey(self, opx: Identity, uid: str, repo: str, role: str, ssh: str) -> None:
        """Replace the key of an existing grant: a revoke and a grant, written together or not at all."""
        entries = self.access.entries()
        for op, body in (("revoke", {"repo": repo}),
                         ("grant", {"repo": repo, "role": role, "ssh": Statement.ssh_public(ssh)})):
            entries.append(self.access.draft(entries, op, uid, body, opx))
        Register._replay_access(entries, self.opx_pub,
                                Register._replay_identity(self.identity.entries(), self.opx_pub))
        self.access.write(entries)
        AUDIT.info("register access rekey uid=%s repo=%s role=%s", uid, repo, role)

    def revoke_access(self, opx: Identity, uid: str, repo: str) -> dict:
        """Revoke *uid*'s grant on *repo*. Raises JournalError if there is none."""
        return self._append(self.access, "revoke", uid, {"repo": repo}, opx)
