"""`UkeyRecovery`: get a working UniversalKey back, from a copy (`ukey adopt`) or by regenerating the keys.

    adopt        take a UniversalKey you still have (a file, or a folder holding it): it must open with this
                 login and password. Nothing is regenerated.
    regenerate   keep the keys the UniversalKey still has that match a grant, and make new keys for the others.
                 The new keys reach the registers and GitHub (the atCGS OPX), or go into a request file
                 for the Owner's `admit` (anyone else).

The private keys exist nowhere but in the UniversalKey: the registers and GitHub hold public halves only. A lost
UniversalKey is therefore replaced, never recovered. A repository that is no longer on GitHub gets no key.
"""

from __future__ import annotations

import base64
import datetime
import json
import logging
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence, Union

from atcgs.credential import CredentialReport
from atcgs.github import GitHub
from atcgs.identity import Identity
from atcgs.journal import Statement
from atcgs.log import AUDIT
from atcgs.prompter import Prompter
from atcgs.register import Register
from atcgs.session import Session
from atcgs.ukey import SshKey, UniversalKey, UniversalKeyError
from atcgs.workspace import Workspace

__all__ = ["Need", "UkeyRecovery"]

LOG = logging.getLogger(__name__)

TreeSpec = Union[Path, "tuple[str, Path]"]


@dataclass
class Need:
    """One (repository, role) the identity holds a grant for."""

    repo: str
    role: str
    grants: dict[str, str] = field(default_factory=dict)  # tree label -> the ssh key granted there
    key: SshKey | None = None  # the key that will serve: one the UniversalKey has, or a new one
    new: bool = False
    gone: bool = False  # the repository is no longer on GitHub


class UkeyRecovery:
    """Adopt a copy, or regenerate, for one login, over one Workspace and one Prompter."""

    def __init__(self, workspace: Workspace, prompter: Prompter, github: GitHub | None = None) -> None:
        self.workspace = workspace
        self.prompter = prompter
        self.github = github

    # --- adopt -----------------------------------------------------------------------------

    def adopt(self, identity: Identity, source: Path) -> dict[str, object]:
        """Take an existing UniversalKey. It must open with this login and password; the old one is kept aside.

        *source* is a file or a folder holding `*.ukey`. Raises UniversalKeyError when none opens, OSError.
        """
        target = self.workspace.universal_path(identity.uid)
        source = Path(source).expanduser()
        candidates = sorted(source.glob("*.ukey")) if source.is_dir() else [source]
        for candidate in candidates:
            try:
                keys = UniversalKey.open(identity, candidate.read_bytes())
            except (UniversalKeyError, OSError):
                continue
            if target.exists() and target.read_bytes() != candidate.read_bytes():
                target.replace(target.with_name(f"{target.name}.{datetime.datetime.now():%Y%m%d%H%M%S}.bak"))
            self.workspace.write_private(target, candidate.read_bytes())
            AUDIT.info("UniversalKey adopted from %s: %d key(s)", candidate, len(keys))
            return {"adopted": str(candidate), "ukey": str(target), "keys": len(keys)}
        LOG.warning("refused: no UniversalKey at %s opens with this login", source)
        raise UniversalKeyError(f"no UniversalKey at {source} opens with this login and password")

    # --- regenerate ------------------------------------------------------------------------

    def regenerate(self, identity: Identity, *, trees: Sequence[TreeSpec] | None = None, out: Path | None = None,
                   plan_only: bool = False, assume_yes: bool = False) -> dict[str, object]:
        """Get *identity* a working UniversalKey: keep the keys that match a grant, make new ones for the rest.

        *trees* are paths, or (label, path) pairs; none means every tree found on this machine. The plan is
        shown and a `y` asked unless *plan_only* or *assume_yes* (the caller already got one). The pinned OPX
        applies the change (registers, GitHub, pushes); anyone else writes a request file at *out* for the
        Owner's `admit`. Raises UniversalKeyError (the file there is not this login's), RuntimeError (gh or
        git failed), OSError.
        """
        target = self.workspace.universal_path(identity.uid)
        # never overwrite a UniversalKey this login cannot open: it may be someone else's (open raises)
        keys = UniversalKey.open(identity, target.read_bytes()) if target.exists() else []
        listed = self._trees(trees)
        pinned = identity.pub == self.workspace.opx_pub()
        gh = (self.github or GitHub()) if pinned else self.github
        if gh is not None:
            gh.check()
        needs = self._plan(identity, keys, listed, gh)
        table: dict[str, object] = {"uid": identity.uid, "ukey": str(target), "pinned": pinned, "plan": self._rows(needs)}
        work = [n for n in needs if not n.gone and (n.new or self._stale(n))]
        if plan_only or not (work or any(n.gone for n in needs)):
            return {**table, "applied": False, "reason": "plan only" if plan_only else "nothing to regenerate"}
        if not assume_yes:  # the caller (`OPX init`) already showed a plan and got its `y`
            self.prompter.show(table)
            if not self.prompter.confirm("Apply this plan? (y/N) "):
                LOG.warning("declined: the regeneration plan for %s", identity.uid)
                return {**table, "applied": False, "reason": "declined"}
        ukey, count = self._install(identity, target, needs, keys)
        steps: list[dict[str, str]] = [{"step": "ukey", "tree": "-", "detail": f"{count} key(s) in {target}"}]
        if pinned:
            self._apply_opx(identity, ukey, needs, dict(listed), gh, steps)  # type: ignore[arg-type]
        else:
            path = self._request_file(identity, work, out)
            steps.append({"step": "request", "tree": "-", "detail": f"{path}: send it to the Owner, who runs `OPX admit`"})
        return {**table, "applied": True, "steps": steps}

    def _trees(self, trees: Sequence[TreeSpec] | None) -> list[tuple[str, Path]]:
        if not trees:
            return CredentialReport.discover(env=self.workspace.env)
        return [t if isinstance(t, tuple) else (Path(t).name, Path(t)) for t in trees]

    def _needs(self, identity: Identity, keys: Sequence[SshKey], trees: Sequence[tuple[str, Path]]) -> list[Need]:
        repo_path = Session.repo_path  # type: ignore[attr-defined]
        needs: dict[tuple[str, str], Need] = {}
        for label, path in trees:
            try:
                state = Register(path / ".cgitsync" / ".memory" / ".register", self.workspace.opx_pub()).state()
            except (ValueError, OSError):
                continue
            for repo, grant in state.roles(identity.uid).items():
                need = needs.setdefault((repo_path(repo), grant.role), Need(repo, grant.role))
                need.grants[label] = grant.ssh
        for need in needs.values():
            granted = {Statement.fingerprint(ssh) for ssh in need.grants.values()}
            need.key = next((k for k in keys if repo_path(k.repo) == repo_path(need.repo) and k.role == need.role
                             and Statement.fingerprint(k.public) in granted), None)
        return sorted(needs.values(), key=lambda n: (n.repo, n.role))

    @staticmethod
    def _stale(need: Need) -> dict[str, str]:
        """The trees whose grant does not carry the key that will serve."""
        return {label: ssh for label, ssh in need.grants.items()
                if need.key is None or Statement.fingerprint(ssh) != Statement.fingerprint(need.key.public)}

    def _plan(self, identity: Identity, keys: Sequence[SshKey], trees: Sequence[tuple[str, Path]],
              gh: GitHub | None) -> list[Need]:
        needs = self._needs(identity, keys, trees)
        for need in needs:
            if need.key is None:
                if gh is not None and not gh.exists(need.repo):
                    need.gone = True
                    continue
                need.key, need.new = SshKey.generate(need.repo, need.role), True
        return needs

    def _rows(self, needs: Sequence[Need]) -> list[dict[str, object]]:
        return [{"repo": n.repo, "role": n.role,
                 "action": "gone from GitHub: no key, its grants are revoked" if n.gone else
                 ("new key" if n.new else ("re-grant the key you have" if self._stale(n) else "nothing to do")),
                 "trees": sorted(self._stale(n)) if not n.gone else sorted(n.grants)} for n in needs]

    def _apply_opx(self, identity: Identity, ukey: bytes, needs: Sequence[Need], trees: dict[str, Path],
                   gh: GitHub, steps: list[dict[str, str]]) -> None:
        """Registers, then GitHub, then the pushes, then the old deploy keys. Repeatable."""
        todo = [n for n in needs if not n.gone and self._stale(n)]
        gone = [n for n in needs if n.gone]
        for need in gone:  # 0. a repository that left GitHub keeps no grant: a session would look for its key
            for label in need.grants:
                self.workspace.for_tree(trees[label]).register().revoke_access(identity, identity.uid, need.repo)
                AUDIT.info("revoked the grant of %s on %s in %s: gone from GitHub", identity.uid, need.repo, label)
                steps.append({"step": "revoke", "tree": label, "detail": f"{need.repo} {need.role}: gone from GitHub"})
        for need in todo:  # 1. the registers
            for label in self._stale(need):
                reg = self.workspace.for_tree(trees[label]).register()
                reg.rekey(identity, identity.uid, need.repo, need.role, need.key.public)  # type: ignore[union-attr]
                AUDIT.info("re-keyed %s %s of %s in %s", need.repo, need.role, identity.uid, label)
                steps.append({"step": "rekey", "tree": label, "detail": f"{need.repo} {need.role}"})
        for need in todo:  # 2. the new deploy keys
            ssh = Statement.ssh_public(need.key.public)  # type: ignore[union-attr]
            if " ".join(ssh.split()[:2]) in gh.keys(need.repo):
                steps.append({"step": "deploy-key", "tree": "-", "detail": f"{need.repo} {need.role}: already there"})
            else:
                gh.add(need.repo, f"atCGS {need.role} {identity.uid[:12]}", ssh, read_only=need.role not in ("OPX", "DEV"))
                AUDIT.info("deploy key added to %s (%s)", need.repo, need.role)
                steps.append({"step": "deploy-key", "tree": "-", "detail": f"{need.repo} {need.role}: added"})
        for label in sorted({label for n in todo for label in self._stale(n)} | {label for n in gone for label in n.grants}):  # 3.
            try:
                status, detail = self.workspace.for_tree(trees[label]).push_register(
                    label, identity, ukey, f"atcgs ukey regenerate: {identity.uid[:12]}")
            except (PermissionError, RuntimeError, ValueError) as exc:  # e.g. no OPX grant left in that tree
                status, detail = "failed", str(exc)
                LOG.warning("push of the register of %s failed", label)
            steps.append({"step": "push", "tree": label, "detail": f"{status}: {detail}"})
        for need in todo:  # 4. the old deploy keys, last: until now nothing was lost
            ids = gh.key_ids(need.repo)
            for old in {Statement.ssh_public(s) for s in self._stale(need).values()}:
                key_id = ids.get(" ".join(old.split()[:2]))
                if key_id:
                    gh.remove(need.repo, key_id)
                    AUDIT.info("old deploy key %s removed from %s", key_id, need.repo)
                    steps.append({"step": "old-deploy-key", "tree": "-", "detail": f"{need.repo}: removed {key_id}"})

    def _install(self, me: Identity, target: Path, needs: Sequence[Need], old: Sequence[SshKey]) -> tuple[bytes, int]:
        """Seal the serving keys, plus the old keys no grant names, and write it; the old UniversalKey is kept aside."""
        repo_path = Session.repo_path  # type: ignore[attr-defined]
        served = {(repo_path(n.repo), n.role): n.key for n in needs if n.key is not None}
        unique = {id(k): k for k in served.values()}.values()
        gone = {(repo_path(n.repo), n.role) for n in needs if n.gone}
        kept = [k for k in old if (repo_path(k.repo), k.role) not in served and (repo_path(k.repo), k.role) not in gone]
        previous = UniversalKey.level_of(target.read_bytes()) if target.exists() else 0
        ukey = UniversalKey.seal(me, [*unique, *kept], min_level=previous)  # it grows, it never shrinks
        if target.exists():
            shutil.copy2(target, target.with_name(f"{target.name}.{datetime.datetime.now():%Y%m%d%H%M%S}.bak"))
        self.workspace.write_private(target, ukey)
        return ukey, len(served)

    def _request_file(self, me: Identity, work: Sequence[Need], out: Path | None) -> Path:
        """For anyone but the atCGS OPX: the new public keys, for the Owner's `admit`."""
        doc = {"uid": me.uid, "pub": base64.b64encode(me.pub).decode(),
               "proof": base64.b64encode(me.sign(Statement.enrol(me.pub))).decode(),
               "keys": [{"repo": n.key.repo, "role": n.role, "ssh": n.key.public} for n in work if n.key]}  # type: ignore[union-attr]
        out = out or Path.home() / f"ukey-request-{me.uid[:8]}.json"
        out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        AUDIT.info("request file written to %s", out)
        return out
