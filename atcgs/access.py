"""`AccessDesk`: the identity verbs that ask for, record and withdraw access.

    request_keys / request_register   new ssh keys sealed in the caller's UniversalKey, and the request for OPX or the Owner
    enrol / admit / revoke            OPX writes the register (signed under the pinned OPX key)
    publish                           OPX copies the identity journal to .omniscience

Logins and passwords are asked through the injected Prompter, never taken as arguments (S1).
Outputs and log lines carry UIDs, public keys, fingerprints and paths only.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Mapping, Sequence

from atcgs.authorization import Authorization
from atcgs.frontier import Unauthorized
from atcgs.identity import Identity
from atcgs.journal import ROLES, JournalError, Statement
from atcgs.log import AUDIT
from atcgs.prompter import Prompter
from atcgs.register import Register
from atcgs.registration import Registration
from atcgs.session import AccessRefused, Session
from atcgs.ukey import SshKey, UniversalKey
from atcgs.workspace import Workspace

__all__ = ["AccessDesk"]

LOG = logging.getLogger(__name__)

PUBLISH_BRANCH = "CGS-MOLO"  # until the development is validated; then main


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


class AccessDesk:
    """Request, enrol, admit, revoke and publish, over one Workspace and one Prompter."""

    def __init__(self, workspace: Workspace, prompter: Prompter) -> None:
        self.workspace = workspace
        self.prompter = prompter

    # --- asking for keys -------------------------------------------------------------------

    def _seal_new(self, me: Identity, keys: Sequence[SshKey]) -> Path:
        path = self.workspace.universal_path(me.uid)
        self.workspace.write_private(path, UniversalKey.reseal(me, path.read_bytes() if path.exists() else None, keys))
        return path

    @staticmethod
    def _listed(keys: Sequence[SshKey]) -> list[dict[str, str]]:
        return [{"repo": k.repo, "role": k.role, "ssh": k.public} for k in keys]

    @staticmethod
    def _fingerprints(listed: Sequence[Mapping[str, str]]) -> list[dict[str, str]]:
        return [{"repo": k["repo"], "role": k["role"], "fingerprint": Statement.fingerprint(k["ssh"])} for k in listed]

    def request_keys(self, layer: str, out: Path, pairs: Sequence[tuple[str, str]]) -> dict[str, object]:
        """New ssh keys for each (repository, role), sealed in the caller's UniversalKey; *out* is the JSON request.

        Raises ValueError for no pair or a role outside ROLES or two different passwords; OSError when a
        file cannot be written.
        """
        if not pairs:
            raise ValueError("a request needs at least one REPOSITORY ROLE pair")
        for _, role in pairs:
            if role not in ROLES:
                raise ValueError(f"a role is one of {', '.join(ROLES)}, not {role!r}")
        me = self.prompter.identity(layer, confirm=True)
        keys = [SshKey.generate(repo, role) for repo, role in pairs]
        path = self._seal_new(me, keys)
        listed = self._listed(keys)
        doc = {"uid": me.uid, "pub": _b64(me.pub), "proof": _b64(me.sign(Statement.enrol(me.pub))), "keys": listed}
        Path(out).write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        AUDIT.info("request written to %s: uid %s, %d key(s)", out, me.uid, len(keys))
        return {"uid": me.uid, "ukey": str(path), "request": str(out), "keys": self._fingerprints(listed)}

    def request_register(self, layer: str, out: Path, ask: Mapping[str, str], name: str = "") -> dict[str, object]:
        """The same for whole projects (`{project: role}`); *out* is the registration TOML for the Owner.

        Raises ValueError for no project, an unknown role or project, or two different passwords; OSError.
        """
        if not ask:
            raise ValueError("a registration asks for at least one PROJECT=ROLE")
        for project, role in ask.items():
            if not project or role not in ROLES:
                raise ValueError(f"PROJECT=ROLE, with a role of {', '.join(ROLES)}")
        wanted = Registration.asked_pairs(ask, self.workspace.root / "examples")  # type: ignore[attr-defined]
        me = self.prompter.identity(layer, confirm=True)
        keys = [SshKey.generate(repo, role) for repo, role in wanted]
        path = self._seal_new(me, keys)
        proof = me.sign(Statement.enrol(me.pub))
        listed = self._listed(keys)
        Path(out).write_text(Registration.render(name, me.uid, me.pub, proof, dict(ask), listed),  # type: ignore[attr-defined]
                             encoding="utf-8")
        AUDIT.info("registration written to %s: uid %s, %d key(s)", out, me.uid, len(keys))
        return {"uid": me.uid, "ukey": str(path), "registration": str(out), "ask": dict(ask),
                "keys": self._fingerprints(listed),
                "next": f"send {out} to the Owner, unchanged, and tell them your uid by another channel"}

    # --- OPX writes the register -----------------------------------------------------------

    def opx_identity(self, reg: Register, given: Identity | None = None) -> Identity:
        """OPX's identity: *given* (already derived in this run), else asked. Raises Unauthorized if not the pinned key."""
        opx = given or self.prompter.identity("OPX")
        if opx.pub != reg.opx_pub:
            LOG.warning("refused: this login is not OPX's pinned key")
            raise Unauthorized("this login/password is not OPX's pinned key")
        return opx

    def _master_only(self, what: str) -> None:
        """Identities are enrolled in the master register only; a project register copies them."""
        if not self.workspace.is_master():
            LOG.warning("refused: %s outside the master register", what)
            raise Unauthorized(f"{what} is done in the master register (the cgs workspace), then "
                               "`@cgs OPX publish`; this project's register only copies identities")

    def admit_doc(self, reg: Register, opx: Identity, doc: Mapping[str, object],
                  keys: Sequence[Mapping[str, str]] | None = None) -> list[dict[str, str]]:
        """Enrol (master only) if new, then grant *keys* (default: all of the request) in this register.

        A grant already in the register, same role and same key, is skipped: running it again changes
        nothing. Raises Unauthorized, JournalError.
        """
        self.workspace.sync_identities(reg)
        uid = str(doc["uid"])
        if not reg.state().known(uid):
            self._master_only("enrolling a new identity")
            reg.enrol(opx, base64.b64decode(str(doc["pub"]), validate=True), base64.b64decode(str(doc["proof"]), validate=True))
            AUDIT.info("enrolled %s", uid)
        granted = []
        for key in (doc["keys"] if keys is None else keys):  # type: ignore[union-attr]
            held = reg.state().roles(uid).get(key["repo"])
            if held is None:
                reg.grant(opx, uid, key["repo"], key["role"], key["ssh"])
                AUDIT.info("granted %s %s to %s", key["repo"], key["role"], uid)
            elif (held.role, held.ssh) != (key["role"], Statement.ssh_public(key["ssh"])):
                if held.role != key["role"]:
                    raise JournalError(f"{key['repo']}: already granted as {held.role}; revoke it first to change the role")
                reg.rekey(opx, uid, key["repo"], key["role"], key["ssh"])  # same role, a new key: a regenerated UniversalKey
                AUDIT.info("re-keyed %s %s of %s", key["repo"], key["role"], uid)
            granted.append({"repo": key["repo"], "role": key["role"], "fingerprint": Statement.fingerprint(key["ssh"])})
        return granted

    def admit(self, authorization: Authorization, request: Path, who: Identity | None = None) -> dict[str, object]:
        """Enrol the requester (master only) and grant what the request asks.

        Raises Unauthorized (no ATCGS_AUTHORIZE, not the pinned key), JournalError, ValueError, OSError.
        """
        authorization.require("OPX")
        doc = json.loads(Path(request).read_text(encoding="utf-8"))
        reg = self.workspace.register()
        opx = self.opx_identity(reg, who)
        return {"uid": doc["uid"], "granted": self.admit_doc(reg, opx, doc)}

    def enrol(self, authorization: Authorization, request: Path, who: Identity | None = None) -> dict[str, object]:
        """Enrol the identity of a request in the master register, and grant nothing.

        A user's access belongs to each twin's own register: `OPX publish`, then `OPX admit REQUEST`
        from that twin's gate, which copies the identity and writes the grants there. Raises Unauthorized.
        """
        authorization.require("OPX")
        self._master_only("enrolling an identity")
        doc = json.loads(Path(request).read_text(encoding="utf-8"))
        reg = self.workspace.register()
        opx = self.opx_identity(reg, who)
        if reg.state().known(doc["uid"]):
            return {"uid": doc["uid"], "enrolled": False, "reason": "already known"}
        reg.enrol(opx, base64.b64decode(doc["pub"], validate=True), base64.b64decode(doc["proof"], validate=True))
        AUDIT.info("enrolled %s", doc["uid"])
        return {"uid": doc["uid"], "enrolled": True, "next": "OPX publish, then OPX admit REQUEST from the twin's gate"}

    def revoke(self, authorization: Authorization, uid: str, repo: str | None = None,
               who: Identity | None = None) -> dict[str, object]:
        """Revoke a UID (master only), or only its grant on *repo*. Raises Unauthorized, JournalError."""
        authorization.require("OPX")
        reg = self.workspace.register()
        opx = self.opx_identity(reg, who)
        if repo is None:
            self._master_only("revoking an identity")
            reg.revoke_identity(opx, uid, "revoked by OPX")
            AUDIT.info("revoked identity %s", uid)
            return {"uid": uid, "revoked": "identity"}
        reg.revoke_access(opx, uid, repo)
        AUDIT.info("revoked the grant of %s on %s", uid, repo)
        return {"uid": uid, "revoked": repo}

    # --- publishing ------------------------------------------------------------------------

    def publish(self, authorization: Authorization, who: Identity | None = None) -> dict[str, object]:
        """Copy the master identity journal to .omniscience, branch CGS-MOLO, from a throwaway worktree.

        The tree's own .omniscience checkout never moves: the branch is written in a worktree that lives
        in a private directory for the length of an OPX session and is removed after it.
        Raises Unauthorized, AccessRefused (no UniversalKey, no grant), ValueError (no checkout),
        RuntimeError (git failed).
        """
        authorization.require("OPX")
        self._master_only("publishing the identities")
        reg = self.workspace.register()
        opx = self.opx_identity(reg, who)
        entries = reg.identity.entries()
        reg.verify_identities(entries)
        head = hashlib.sha256(Statement.canonical(entries[-1])).hexdigest()
        path = self.workspace.universal_path(opx.uid)
        if not path.exists():
            raise AccessRefused("no UniversalKey for this login/password on this machine")
        omniscience = self.workspace.project_root() / ".omniscience"
        if not (omniscience / ".git").exists():
            raise ValueError(f"no {omniscience} checkout to publish through")
        git = self.workspace.git
        with Session(opx, reg, path.read_bytes(), "publish", "OPX") as session:
            AUDIT.info("session opened: publish as OPX")
            origin = git(session, "config", "--get", "remote.origin.url", cwd=omniscience)  # raw, not rewritten
            if self.workspace.repo_of(origin) not in {Session.repo_path(repo) for repo in session.grants}:  # type: ignore[attr-defined]
                raise AccessRefused(f"OPX holds no grant for {origin}")
            work = Path(tempfile.mkdtemp(prefix="atcgs-publish-"))
            tree = work / "omniscience"
            try:
                git(session, "worktree", "prune", cwd=omniscience)
                git(session, "fetch", "origin", cwd=omniscience)
                known = bool(git(session, "branch", "-r", "--list", f"origin/{PUBLISH_BRANCH}", cwd=omniscience))
                git(session, "worktree", "add", "--detach", str(tree), f"origin/{PUBLISH_BRANCH if known else 'main'}",
                    cwd=omniscience)
                target = tree / "atcgs"
                if (target / "identity.head").exists() and (target / "identity.head").read_text().strip() == head:
                    return {"published": False, "branch": PUBLISH_BRANCH, "head": head, "reason": "already up to date"}
                target.mkdir(exist_ok=True)
                (target / "identity.jsonl").write_bytes(reg.identity.path.read_bytes())
                (target / "identity.head").write_text(head + "\n", encoding="utf-8")
                git(session, "add", "atcgs", cwd=tree)
                git(session, "commit", "-m", f"atcgs identities: {len(entries)} line(s), head {head[:12]}", cwd=tree)
                git(session, "push", "origin", f"HEAD:refs/heads/{PUBLISH_BRANCH}", cwd=tree)
                AUDIT.info("pushed the identities to %s: %d line(s), head %s", PUBLISH_BRANCH, len(entries), head[:12])
            finally:
                subprocess.run(["git", "worktree", "remove", "--force", str(tree)], cwd=omniscience, capture_output=True)
                shutil.rmtree(work, ignore_errors=True)
        return {"published": True, "branch": PUBLISH_BRANCH, "lines": len(entries), "head": head}
