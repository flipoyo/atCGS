"""`OPX init [PROJECT] [--plan]`: this machine, and optionally a project, become OPX.

One command reads the state and does what is missing; a re-run changes nothing.

    no key pinned (case 1)        key, pin (spec/opx.toml, append only), enrolment, the keys of the workspace's
                                  repositories, grants, deploy keys, the pin and the register pushed, identities published
    pinned, this login (case 2)   "already OPX"; the UniversalKey rebuilt if missing or incomplete (ukey regenerate),
                                  else the user-credential table
    pinned, another login         refused: there is one OPX
    PROJECT (case 3)              the Owner is OPX of the project: grants on its repositories, reusing the keys the
                                  UniversalKey already holds, new ones only for the rest; deploy keys; the register pushed

A workspace or a project that is not installed yet is installed first (`cgitsync bootstrap`, repositories read over
https, which are public: no key is needed to start). One login and password, one `y`. Taking a UniversalKey copy
back is `ukey adopt PATH`, not this command.
"""

from __future__ import annotations

import base64
import datetime
import logging
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from atcgs.access import AccessDesk
from atcgs.authorization import Authorization
from atcgs.credential import CredentialReport
from atcgs.frontier import Unauthorized
from atcgs.github import GitHub
from atcgs.identity import Identity
from atcgs.journal import Statement
from atcgs.log import AUDIT
from atcgs.mounts import PRIVATE
from atcgs.onboard import TREES_ENV, Onboarding
from atcgs.pin import Pin
from atcgs.prompter import Prompter
from atcgs.register import Register
from atcgs.registration import Registration, RegistrationError
from atcgs.session import Session
from atcgs.ukey import SshKey, UniversalKey
from atcgs.ukeygen import UkeyRecovery
from atcgs.workspace import OPX_PUB_ENV, REGISTER_ENV, Workspace

LOG = logging.getLogger(__name__)
WORKSPACE_FILE, WORKSPACE_NAME = Path(".config") / "cgs-dev-beta.cgs", "cgs"
PIN_FILE = Path("spec") / "opx.toml"
BRANCH = "HT-BETA"  # the one branch of atCGS, and of its workspace
_HTTPS = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "url.https://github.com/.insteadOf",
          "GIT_CONFIG_VALUE_0": "git@github.com:"}  # read the public repositories without a key; remotes keep ssh
Steps = list[dict[str, str]]


@dataclass
class Item:
    """One (repository, role) the Owner is to hold a grant for, with the key that serves it."""

    repo: str
    role: str
    key: SshKey
    new: bool  # a key made now, not one the UniversalKey already had


class OwnerInit:
    """`OPX init`: the Owner's machine, and the Owner's project trees, in one idempotent run."""

    def __init__(self, workspace: Workspace, prompter: Prompter, github: GitHub | None = None) -> None:
        self.workspace, self.prompter, self.github = workspace, prompter, github

    # --- where things are ---

    def master_tree(self, base: Path | None = None) -> Path | None:
        """The master tree: this atCGS when it is one, else the newest master under `~/.cgs`.

        Raises:
            ValueError: this atCGS is a workspace installed on a retired level branch.
        """
        root = self.workspace.root
        if (root / PRIVATE / ".memory").is_dir():
            if (branch := CredentialReport.retired_branch(root)) is not None:
                raise ValueError(f"this workspace is on the retired branch {branch}: its register lags behind the "
                                 "master (ComplexGitSync_cgs_HT-BETA). Run `pixi run cgs OPX init` from a plain atCGS "
                                 "clone: it installs a new workspace from .config/cgs-dev-beta.cgs")
            return root
        masters = [path for label, path in CredentialReport.discover(base)
                   if label.startswith("master ") and CredentialReport.retired_branch(path) is None]
        return masters[-1] if masters else None

    def _scope(self, tree: Path, pub: bytes, master: bool = False) -> Workspace:
        """A Workspace acting in *tree*, as the master register when *master*; the OPX key is given."""
        extra = {OPX_PUB_ENV: base64.b64encode(pub).decode()}
        if master:
            extra[REGISTER_ENV] = str(tree / PRIVATE / ".memory" / ".register")
        base = self.workspace.for_tree(tree)
        env = {name: value for name, value in base.env.items() if master or name != REGISTER_ENV}
        return Workspace({**env, **extra}, root=base.root)

    def install(self, cgs: Path, name: str) -> Path:
        """`cgitsync bootstrap` the tree over https, and return the new tree. The one step before the gate exists.

        Raises:
            FileNotFoundError: `cgitsync` is not on PATH.
            RuntimeError: the bootstrap failed.
        """
        base = Path(self.workspace.env.get(TREES_ENV) or Path.home() / ".cgs")
        before = set(base.glob(f"{name}-*"))
        tool = shutil.which("cgitsync")
        if tool is None:
            raise FileNotFoundError("cgitsync is not on PATH: run under Pixi")
        LOG.info("cgitsync bootstrap %s", name)
        done = subprocess.run([tool, "bootstrap", str(cgs), name], env={**os.environ, **_HTTPS})
        new = sorted(set(base.glob(f"{name}-*")) - before)
        if done.returncode or not new:
            raise RuntimeError(f"cgitsync bootstrap {cgs.name} failed (exit {done.returncode})")
        AUDIT.info("tree installed name=%s path=%s", name, new[-1])
        return new[-1]

    # --- keys, grants, the UniversalKey ---

    @staticmethod
    def items_for(ukey_keys: Sequence[SshKey], repos: Sequence[str], role: str = "OPX") -> list[Item]:
        """For each repository, the key the UniversalKey already holds for it and the role (reused), else a new one."""
        have = {(Session.repo_path(k.repo), k.role): k for k in ukey_keys}
        return [Item(repo, role, have[(Session.repo_path(repo), role)], False) if (Session.repo_path(repo), role) in have
                else Item(repo, role, SshKey.generate(repo, role), True) for repo in repos]

    def store_ukey(self, me: Identity, target: Path, old: Sequence[SshKey], items: Sequence[Item]) -> bytes:
        """Seal the old keys plus the new ones; the UniversalKey grows, never shrinks; the old file is kept aside."""
        kept = [k for k in old if not any(Session.repo_path(k.repo) == Session.repo_path(i.repo) and k.role == i.role
                                          for i in items)]
        level = UniversalKey.level_of(target.read_bytes()) if target.exists() else 0
        ukey = UniversalKey.seal(me, [*kept, *(i.key for i in items)], min_level=level)
        if target.exists():
            shutil.copy2(target, target.with_name(f"{target.name}.{datetime.datetime.now():%Y%m%d%H%M%S}.bak"))
        self.workspace.write_private(target, ukey)
        AUDIT.info("universal key written path=%s keys=%d", target, len(kept) + len(items))
        return ukey

    @staticmethod
    def grant_all(reg: Register, me: Identity, items: Sequence[Item]) -> int:
        """Grant each item to the Owner in *reg*; a grant that carries another key is rekeyed. Returns how many changed."""
        changed = 0
        for item in items:
            held = reg.state().roles(me.uid).get(item.repo)
            if held is None:
                reg.grant(me, me.uid, item.repo, item.role, item.key.public)
            elif held.fingerprint != Statement.fingerprint(item.key.public):
                reg.rekey(me, me.uid, item.repo, item.role, item.key.public)
            else:
                continue
            changed += 1
        return changed

    def deploy_keys(self, me: Identity, items: Sequence[Item], steps: Steps) -> None:
        """Install each key on GitHub unless it is already there (a key the UniversalKey already had usually is)."""
        gh = self._gh()
        for item in items:
            if not item.repo.startswith("github:"):
                continue
            ssh = Statement.ssh_public(item.key.public)
            if " ".join(ssh.split()[:2]) in gh.keys(item.repo):
                continue
            gh.add(item.repo, f"atCGS {item.role} {me.uid[:12]}", ssh, read_only=item.role not in ("OPX", "DEV"))
            steps.append({"step": "deploy-key", "detail": f"{item.repo} {item.role}"})

    def push_file(self, scoped: Workspace, me: Identity, ukey: bytes, tree: Path, label: str, path: str, message: str) -> str:
        """Commit one file of the tree's root repository and push it, through the Owner's session."""
        with Session(me, scoped.register(), ukey, label, "OPX") as session:
            Workspace.git(session, "add", path, cwd=tree)
            if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=tree).returncode == 0:
                return "skipped: already committed"
            Workspace.git(session, "commit", "-m", message, cwd=tree)
            Workspace.git(session, "push", "origin", "HEAD", cwd=tree)
            AUDIT.info("file pushed label=%s path=%s", label, path)
            return "done"

    # --- the three cases ---

    def _case_new(self, me: Identity, ws: Path, authorization: Authorization, steps: Steps) -> None:
        """Case 1: no key is pinned. Everything the first OPX machine needs, in order, losing nothing."""
        target = self.workspace.universal_path(me.uid)
        old = UniversalKey.open(me, target.read_bytes()) if target.exists() else []
        repos = Registration.project_repos(WORKSPACE_NAME, self.workspace.root / "examples")  # .config/ included
        items = self.items_for(old, repos)
        ukey = self.store_ukey(me, target, old, items)  # first: nothing below can lose the keys
        steps.append({"step": "ukey", "detail": f"{len(items)} key(s) in {target}"})
        wrote = Pin(ws).append(me.pub, me.uid)
        if wrote:
            AUDIT.info("pin written path=%s uid=%s", ws / PIN_FILE, me.uid)
        steps.append({"step": "pin", "detail": f"{ws / PIN_FILE}: {'written' if wrote else 'already pinned'}"})
        scoped = self._scope(ws, me.pub, master=True)
        reg = scoped.register()
        if not reg.identity.entries():
            reg.init(me)
            steps.append({"step": "enrol", "detail": f"uid {me.uid[:12]}"})
        elif not reg.state().is_active(me.uid):
            raise Unauthorized("this master register belongs to another OPX: nothing was enrolled")
        steps.append({"step": "grant", "detail": f"{self.grant_all(reg, me, items)} grant(s) written"})
        self.deploy_keys(me, items, steps)
        steps.append({"step": "push-pin", "detail": self.push_file(scoped, me, ukey, ws, WORKSPACE_NAME, str(PIN_FILE),
                                                                   "atcgs: pin the OPX key")})
        status, detail = scoped.push_register(WORKSPACE_NAME, me, ukey, f"atcgs init: {me.uid[:12]}")
        steps.append({"step": "push-register", "detail": f"{status}: {detail}"})
        out = AccessDesk(scoped, self.prompter).publish(authorization, who=me)
        steps.append({"step": "publish", "detail": "published" if out["published"] else str(out.get("reason"))})

    @staticmethod
    def _public_pull(path: Path) -> None:
        """Fast-forward a public checkout (the project's .omniscience) over https: it needs no key."""
        LOG.info("git pull")
        done = subprocess.run(["git", "pull", "--ff-only"], cwd=path, env={**os.environ, **_HTTPS},
                              capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError(f"git pull in {path} failed: {(done.stderr or done.stdout).strip()}")

    def _case_project(self, me: Identity, tree: Path, project: str, steps: Steps) -> None:
        """Case 3: the Owner is OPX of the project's tree. Keys the UniversalKey already holds are reused."""
        target = self.workspace.universal_path(me.uid)
        if not target.exists():
            raise ValueError("no UniversalKey for this login on this machine: run `pixi run cgs OPX init` first")
        old = UniversalKey.open(me, target.read_bytes())
        repos = Registration.project_repos(project, self.workspace.root / "examples")
        items = self.items_for(old, repos)
        ukey = self.store_ukey(me, target, old, items)
        steps.append({"step": "ukey", "detail": f"{sum(i.new for i in items)} new key(s), {sum(not i.new for i in items)} reused"})
        scoped = self._scope(tree, me.pub)
        self._public_pull(tree / ".omniscience")
        reg = scoped.register()
        scoped.sync_identities(reg)
        steps.append({"step": "grant", "detail": f"{self.grant_all(reg, me, items)} grant(s) written in {project}"})
        self.deploy_keys(me, items, steps)
        status, detail = scoped.push_register(project, me, ukey, f"atcgs init {project}: {me.uid[:12]}")
        steps.append({"step": "push-register", "detail": f"{status}: {detail}"})

    # --- the command ---

    @staticmethod
    def _plan(case: str, ws: Path | None, project: str | None, me: Identity) -> dict[str, object]:
        install_step = [] if ws else ["install the workspace (cgitsync bootstrap .config/cgs-dev-beta.cgs, over https)"]
        steps = {"new": ["make the keys of the workspace's repositories and seal them in your UniversalKey", "pin your public key in "
                 "spec/opx.toml (appended)", "enrol you in the master register", "grant you OPX on each repository",
                 "install the deploy keys on GitHub", "commit and push the pin and the register", "publish the identities"],
                 "rebuild": [*install_step, "rebuild your UniversalKey for the access you already hold (ukey regenerate)"],
                 "project": [f"grant you OPX on every repository of {project}, reusing the keys your UniversalKey has",
                             "install the deploy keys that are new", "commit and push the project's register"],
                 "ok": ["nothing to do"]}[case]
        if case == "new":
            steps = [*install_step, *steps]
        return {"uid": me.uid, "case": case, "workspace": str(ws) if ws else "to install", "steps": steps}

    def _decide(self, me: Identity, pinned: bytes | None, ws: Path | None, project: str | None) -> str:
        if project:
            return "project"
        if pinned is None:
            return "new"
        if ws is None:
            return "rebuild"
        ukey = self.workspace.universal_path(me.uid)
        report = CredentialReport.collect(me, ukey.read_bytes() if ukey.exists() else None, self._all_trees(ws), pinned)
        return "ok" if report["ukey"]["status"] == "ok" and report["ok"] and report["rows"] else "rebuild"  # type: ignore[index]

    @staticmethod
    def behind(root: Path) -> int | None:
        """How many commits `origin/HT-BETA` has that *root* lacks; None when it cannot be told (offline, no remote)."""
        env = {**os.environ, **_HTTPS}
        LOG.info("git fetch")
        if subprocess.run(["git", "fetch", "--quiet", "origin", BRANCH], cwd=root, env=env, capture_output=True,
                          timeout=60).returncode:
            return None
        done = subprocess.run(["git", "rev-list", "--count", "HEAD..FETCH_HEAD"], cwd=root, capture_output=True, text=True)
        return int(done.stdout.strip()) if done.returncode == 0 else None

    def _gh(self) -> GitHub:
        if self.github is None:
            self.github = GitHub()
        return self.github

    def _problems(self, case: str, me: Identity) -> list[str]:
        """What would stop the run halfway, found before anything is written."""
        problems = []
        try:
            self._gh().check()
        except RuntimeError as exc:
            problems.append(str(exc))
        if case == "project" and not self.workspace.universal_path(me.uid).exists():
            problems.append("no UniversalKey for this login on this machine: run `ATCGS_AUTHORIZE=OPX pixi run cgs OPX init` "
                            "first (TUTO 1 Part A), then this command again")
        return problems

    @staticmethod
    def _try_pin(root: Path) -> bytes | None:
        try:
            return Pin(root).read()
        except (ValueError, OSError):
            return None

    @staticmethod
    def _all_trees(ws: Path | None) -> list[tuple[str, Path]]:
        """Every tree whose register may be rewritten: the retired level trees never are."""
        trees = [(label, path) for label, path in CredentialReport.discover()
                 if CredentialReport.retired_branch(path) is None]
        return trees or ([("master", ws)] if ws else [])

    def _project_tree(self, project: str, steps: Steps) -> Path:
        try:
            return Onboarding.find_tree(project, {}, self.workspace.env)
        except RegistrationError:
            tree = self.install(Registration.project_file(project, self.workspace.root / "examples"), project)
            steps.append({"step": "install", "detail": str(tree)})
            return tree

    def run(self, authorization: Authorization, project: str | None = None, *, plan_only: bool = False) -> dict[str, object]:
        """Make this machine OPX (a new key, another machine), or the Owner OPX of *project*; a re-run changes nothing.

        The plan is shown, with its problems, before the `y`; a plan with a problem stops the run.

        Raises:
            Unauthorized: OPX is not authorized, or this login is not the pinned OPX key.
            ValueError: this atCGS is behind origin, the plan has problems, or the workspace is retired.
            RuntimeError: `git`, `gh` or `cgitsync` failed.
            OSError: a file cannot be read or written.
        """
        authorization.require("OPX")
        LOG.info("start init project=%s plan_only=%s", project, plan_only)
        root = self.workspace.root
        late = self.behind(root)
        if late:
            raise ValueError(f"this atCGS is {late} commit(s) behind origin/{BRANCH}: run `git pull` in {root} "
                             "and `pixi install`, then OPX init again")
        ws = self.master_tree()
        pinned = (Pin(ws).read() if ws else None) or self._try_pin(root)
        me = self.prompter.identity("OPX", confirm=pinned is None)
        if pinned is not None and me.pub != pinned:
            raise Unauthorized("this login/password is not OPX's pinned key: there is one OPX, and it is not this login")
        case = self._decide(me, pinned, ws, project)
        plan = self._plan(case, ws, project, me)
        if case == "ok":
            ukey = self.workspace.universal_path(me.uid)
            report = CredentialReport.collect(me, ukey.read_bytes(), self._all_trees(ws), me.pub)
            return {"__text__": CredentialReport.render(report), "case": case}
        plan["problems"] = self._problems(case, me)
        if plan_only:
            return {**plan, "applied": False, "reason": "plan only"}
        self.prompter.show(plan)
        if plan["problems"]:  # before the `y`: a run that cannot finish does not start
            LOG.warning("init plan has %d problem(s)", len(plan["problems"]))  # type: ignore[arg-type]
            raise ValueError(f"the plan has {len(plan['problems'])} problem(s), nothing was done")  # type: ignore[arg-type]
        if not self.prompter.confirm("Apply this plan? (y/N) "):
            LOG.warning("init plan declined")
            return {**plan, "applied": False, "reason": "declined"}
        steps: Steps = []
        if ws is None:  # no valid workspace on this machine (none, or only retired ones): install one first
            ws = self.install(root / WORKSPACE_FILE, WORKSPACE_NAME)
            steps.append({"step": "install", "detail": str(ws)})
        if case == "rebuild":
            done = UkeyRecovery(self.workspace, self.prompter, self._gh()).regenerate(
                me, trees=self._all_trees(ws), assume_yes=True)
            return {**plan, **done, "steps": [*steps, *done.get("steps", [])], "case": case}  # type: ignore[misc,dict-item]
        if project:
            self._case_project(me, self._project_tree(project, steps), project, steps)
        else:
            self._case_new(me, ws, authorization, steps)
        return {**plan, "applied": True, "steps": steps, "case": case}


__all__ = ["OwnerInit", "Item", "WORKSPACE_FILE", "WORKSPACE_NAME", "BRANCH"]
