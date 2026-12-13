"""`OPX onboard LIST [--plan]`: enrol, publish, admit, install deploy keys, push the registers.

The Owner's whole routine for newcomers, in one run, from the workspace (the master register):

    plan      read the list, verify every registration, look at every project tree and at GitHub; write nothing
    confirm   the OPX login and password, once; then one `y`
    master    enrol each new person, publish the identities
    project   per project tree: pull .omniscience, admit each person (their grants, in that register only)
    github    install each new key as a deploy key (write for OPX and DEV, read-only for USR)
    push      commit the register alone (.cgitsync/.memory/.register) and push the memory branch
    report    one line per step, and a message per newcomer

Every step is idempotent: a run that stopped halfway is run again as it is. No trust is added: every register
line is signed by the one pinned OPX key, and a project OPX cannot run this.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping

from atcgs.access import AccessDesk
from atcgs.authorization import Authorization
from atcgs.credential import CredentialReport
from atcgs.github import GitHub
from atcgs.identity import Identity
from atcgs.journal import Statement
from atcgs.log import AUDIT
from atcgs.mounts import PRIVATE
from atcgs.pin import Pin
from atcgs.prompter import Prompter
from atcgs.registration import Intake, Registration, RegistrationError
from atcgs.session import AccessRefused, Session
from atcgs.workspace import Workspace

LOG = logging.getLogger(__name__)
TREES_ENV = "ATCGS_TREES"  # where the project trees are; default ~/.cgs
Results = list[dict[str, str]]
_RECOVERABLE = (ValueError, OSError, RuntimeError, PermissionError)


@dataclass
class Entry:
    """One confirmed person of the list, checked against their registration file."""

    name: str
    uid: str
    reg: Registration
    grant: dict[str, str]
    pairs: dict[str, list[tuple[str, str]]]  # project -> (repository, role)


@dataclass
class Plan:
    """What `OPX onboard` would do, read from the list, the trees and GitHub; nothing is written to make it."""

    date: datetime.date
    list_path: Path
    entries: list[Entry] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    trees: dict[str, Path] = field(default_factory=dict)
    rows: list[dict[str, str]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def projects(self) -> list[str]:
        """The projects any entry is granted in, sorted."""
        return sorted({p for e in self.entries for p in e.grant})

    def table(self) -> dict[str, object]:
        """The plan as the table the Owner reads before the `y`."""
        return {"date": self.date.isoformat(), "plan": self.rows, "not_confirmed": self.skipped,
                "problems": self.problems}


class Onboarding:
    """`OPX onboard`: the Owner's routine for the newcomers of one list."""

    def __init__(self, workspace: Workspace, prompter: Prompter, github: GitHub | None = None) -> None:
        self.workspace, self.prompter, self.github = workspace, prompter, github

    # --- places ---

    @staticmethod
    def find_tree(project: str, given: Mapping[str, str], env: Mapping[str, str] | None = None) -> Path:
        """The installed tree of *project*: the one *given* names, else the newest under `ATCGS_TREES` (`~/.cgs`).

        Raises:
            RegistrationError: no installed tree, or the one named is not a project tree.
        """
        environ = os.environ if env is None else env
        if given.get("tree"):
            tree = Path(given["tree"]).expanduser()
        else:
            base = Path(environ.get(TREES_ENV) or Path.home() / ".cgs")
            found = sorted(p for p in base.glob(f"{project}-*") if (p / ".atcgs").is_dir()
                           and (p / PRIVATE / ".memory").is_dir())
            if not found:
                raise RegistrationError(f"{project}: no installed tree in {base}; install it first: "
                                        f"pixi run cgitsync bootstrap examples/<file>.cgs {project}")
            tree = found[-1]
        if not ((tree / ".atcgs").is_dir() and (tree / PRIVATE / ".memory").is_dir()):
            raise RegistrationError(f"{project}: {tree} is not an installed project tree")
        return tree

    # --- the plan ---

    def _gh(self) -> GitHub:
        if self.github is None:
            self.github = GitHub()
        return self.github

    @staticmethod
    def _repo_named(project: str, name: str, examples: Path) -> str:
        return next(r for r in Registration.project_repos(project, examples)
                    if Session.repo_path(r).rsplit("/", 1)[-1] == name)

    def _check_tree(self, project: str, tree: Path, examples: Path) -> list[str]:
        """Problems with one project tree; none means the Owner can act on it."""
        problems = []
        scoped = self.workspace.for_tree(tree)
        try:
            theirs = Pin(tree / ".atcgs").read()  # spec/opx.toml, else the legacy line of contracts.toml
            if theirs != self.workspace.opx_pub():
                problems.append(f"{project}: its gate pins another OPX key than this workspace: update {tree}/.atcgs")
        except (OSError, ValueError):
            problems.append(f"{project}: cannot read the OPX key pinned by {tree}/.atcgs")
        try:
            state = scoped.register().state()
        except (ValueError, OSError) as exc:
            return problems + [f"{project}: its register cannot be read here ({exc}); update {tree}/.atcgs"]
        owner = state.roles(Identity.uid_of(self.workspace.opx_pub()))
        memory, omniscience = (self._repo_named(project, n, examples) for n in (".memory", "omniscience"))
        if owner.get(memory) is None or owner[memory].role != "OPX":
            problems.append(f"{project}: you hold no OPX grant on {memory} (TUTO 1, B2)")
        if owner.get(omniscience) is None:
            problems.append(f"{project}: you hold no grant on {omniscience} (TUTO 1, B2)")
        mem = tree / PRIVATE / ".memory"
        LOG.info("git status")
        status = subprocess.run(["git", "status", "--porcelain"], cwd=mem, capture_output=True, text=True)
        if status.returncode:
            problems.append(f"{project}: {mem} is not a git repository")
        else:
            stray = [line[3:] for line in status.stdout.splitlines() if not line[3:].startswith(".register")]
            if stray:
                problems.append(f"{project}: changes in {mem} outside .register would be committed: {', '.join(stray[:5])}")
        return problems

    @staticmethod
    def _entry(person: Mapping[str, object], examples: Path) -> Entry:
        """One confirmed person of the list, checked against their registration file."""
        name = str(person["name"])
        reg = Registration.read(Path(str(person["registration"])))
        if reg.sha256 != person["sha256"]:
            raise RegistrationError(f"{name}: the registration file changed since intake: run OPX intake again")
        if reg.uid != person["uid"]:
            raise RegistrationError(f"{name}: the uid of the list is not the uid of the file")
        grant = {str(p): str(r) for p, r in dict(person["grant"]).items()}  # type: ignore[call-overload]
        return Entry(name, reg.uid, reg, grant, {project: reg.check({project: role}, examples) for project, role in grant.items()})

    @staticmethod
    def _keys_of(entry: Entry, project: str) -> list[dict[str, str]]:
        return [entry.reg.key_for(repo, role) for repo, role in entry.pairs[project]]  # type: ignore[misc]

    def _granted(self, entry: Entry, project: str, tree: Path) -> bool:
        """Whether the project's register already holds every grant of this person."""
        try:
            held = self.workspace.for_tree(tree).register().state().roles(entry.uid)
        except (ValueError, OSError):
            return False
        return all((g := held.get(k["repo"])) is not None and (g.role, g.ssh) == (k["role"], Statement.ssh_public(k["ssh"]))
                   for k in self._keys_of(entry, project))

    def _github_problems(self, plan: Plan) -> list[str]:
        """Reads only: can `gh` act, and for each key still to install, is the Owner an admin of its repository."""
        gh = self._gh()
        wanted: dict[str, set[str]] = {}
        for entry in plan.entries:
            for project in entry.pairs:
                for key in self._keys_of(entry, project):
                    if key["repo"].startswith("github:"):
                        wanted.setdefault(key["repo"], set()).add(Statement.ssh_public(key["ssh"]))
        problems = []
        try:
            gh.check()
            for repo, keys in sorted(wanted.items()):
                if keys - gh.keys(repo) and not gh.admin(repo):
                    problems.append(f"{repo}: you are not an admin of it: deploy keys cannot be installed")
            for row in plan.rows:
                row["github"] = "keys to add" if any(keys - gh.keys(repo) for repo, keys in wanted.items()) else "done"
        except RuntimeError as exc:
            problems.append(f"GitHub: {exc}")
        return problems

    def _rows(self, plan: Plan, known: object) -> None:
        for entry in plan.entries:
            for project in entry.pairs:
                if project in plan.trees:
                    plan.rows.append({"person": entry.name, "project": project, "role": entry.grant[project],
                                      "enrol": "done" if known.known(entry.uid) else "to do",  # type: ignore[attr-defined]
                                      "grant": "done" if self._granted(entry, project, plan.trees[project]) else "to do"})

    def build_plan(self, list_path: Path) -> Plan:
        """Read everything, change nothing."""
        ws, examples = self.workspace, self.workspace.root / "examples"
        data = Intake.read_list(list_path)
        date = data["date"] if isinstance(data["date"], datetime.date) else datetime.date.today()
        plan = Plan(date, Path(list_path).expanduser())
        if not ws.is_master():
            plan.problems.append("onboard runs in the workspace (the master register), not in a project's gate")
            return plan
        if (branch := CredentialReport.retired_branch(ws.project_root())) is not None:
            plan.problems.append(f"this workspace is on the retired branch {branch}: its register lags behind the "
                                 "master; install a new one with `pixi run cgs OPX init`")
            return plan
        try:
            known = ws.register().state()
        except (ValueError, OSError) as exc:
            plan.problems.append(f"the master register cannot be read: {exc}")
            return plan
        for person in data["person"]:  # type: ignore[union-attr]
            if person.get("confirmed") is not True:
                plan.skipped.append(str(person["name"]))
                continue
            try:
                plan.entries.append(self._entry(person, examples))
            except RegistrationError as exc:
                plan.problems.append(str(exc))
        if not plan.entries and not plan.problems:
            plan.problems.append("nothing to do: no person is confirmed")
        for project in plan.projects():
            try:
                plan.trees[project] = self.find_tree(project, data["project"].get(project, {}), ws.env)  # type: ignore[union-attr]
                plan.problems += self._check_tree(project, plan.trees[project], examples)
            except RegistrationError as exc:
                plan.problems.append(str(exc))
        self._rows(plan, known)
        if plan.entries:
            plan.problems += self._github_problems(plan)
        return plan

    # --- the run ---

    @staticmethod
    def _step(results: Results, person: str, project: str, step: str, status: str, detail: str = "") -> None:
        results.append({"person": person, "project": project, "step": step, "status": status, "detail": detail})

    @staticmethod
    def _message(entry: Entry, examples: Path) -> str:
        lines = [f"Hello {entry.name},", "", "You are registered. On your machine (the repositories are public, no key needed):", ""]
        for project, role in entry.grant.items():
            cgs = Registration.project_file(project, examples).name
            lines += [f"  # {project}, as {role}",
                      "  cd ~/atCGS && git pull",
                      "  GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=url.https://github.com/.insteadOf \\",
                      "  GIT_CONFIG_VALUE_0=git@github.com: \\",
                      f"    pixi run cgitsync bootstrap examples/{cgs} {project}      # answer n if asked 'Run it now?'",
                      f"  cd ~/.cgs/{project}-<timestamp>/.atcgs && pixi install",
                      f"  pixi run cgs {role} login {project} fetch      # asks your login and password", ""]
        return "\n".join(lines)

    def _master_phase(self, plan: Plan, authorization: Authorization, opx: Identity, results: Results) -> None:
        """Enrol each new person in the master register, then publish."""
        master = self.workspace.for_tree(None)
        reg = master.register()
        for entry in plan.entries:
            if reg.state().known(entry.uid):
                self._step(results, entry.name, "-", "enrol", "skipped", "already known")
            else:
                reg.enrol(opx, entry.reg.pub, entry.reg.proof)
                self._step(results, entry.name, "-", "enrol", "done")
        out = AccessDesk(master, self.prompter).publish(authorization, who=opx)
        self._step(results, "-", "-", "publish", "done" if out["published"] else "skipped",
                   str(out.get("reason", f"{out.get('lines')} line(s)")))

    def _admit_phase(self, plan: Plan, project: str, opx: Identity, ukey: bytes, results: Results) -> None:
        """Pull the published identities into the project tree, then grant each person there."""
        scoped = self.workspace.for_tree(plan.trees[project])
        reg = scoped.register()
        desk = AccessDesk(scoped, self.prompter)
        with Session(opx, reg, ukey, project, "OPX") as session:
            Workspace.git(session, "pull", "--ff-only", cwd=scoped.project_root() / ".omniscience")
            for entry in (e for e in plan.entries if project in e.grant):
                desk.admit_doc(reg, opx, entry.reg.request_doc(), keys=self._keys_of(entry, project))  # type: ignore[arg-type]
                self._step(results, entry.name, project, "admit", "done", entry.grant[project])

    def _install_key(self, entry: Entry, project: str, key: dict[str, str], results: Results) -> bool:
        gh = self._gh()
        repo, role, ssh = key["repo"], key["role"], Statement.ssh_public(key["ssh"])
        try:
            if " ".join(ssh.split()[:2]) in gh.keys(repo):
                self._step(results, entry.name, project, "deploy-key", "skipped", f"{repo} {role}: already there")
            else:
                gh.add(repo, f"atCGS {role} {entry.uid[:12]}", ssh, read_only=role not in ("OPX", "DEV"))
                self._step(results, entry.name, project, "deploy-key", "done", f"{repo} {role}")
        except RuntimeError as exc:
            self._step(results, entry.name, project, "deploy-key", "failed", f"{repo} {role}: {exc}")
            return False
        return True

    def _push_phase(self, plan: Plan, project: str, opx: Identity, ukey: bytes, results: Results) -> None:
        """Commit the register alone and push the memory branch. Never --all."""
        people = sum(project in e.grant for e in plan.entries)
        scoped = self.workspace.for_tree(plan.trees[project])
        status, detail = scoped.push_register(project, opx, ukey,
                                            f"atcgs onboard {plan.date.isoformat()}: {people} person(s)")
        self._step(results, "-", project, "push", status, detail)

    def _guarded(self, results: Results, who: str, project: str, step: str, call: Callable[[], object]) -> bool:
        try:
            call()
        except _RECOVERABLE as exc:
            self._step(results, who, project, step, "failed", str(exc))
            LOG.warning("onboard step failed project=%s step=%s", project, step)
            return False
        return True

    def _finish(self, plan: Plan, failed: set[str], results: Results, examples: Path) -> dict[str, object]:
        """A message each, the report, and the registration files out of the way once all went well."""
        out_dir = plan.list_path.parent
        for entry in plan.entries:
            text = re.sub(r"[^A-Za-z0-9._-]+", "_", entry.name) or entry.uid[:12]
            message = out_dir / f"{plan.date.isoformat()}-{text}.txt"
            message.write_text(self._message(entry, examples), encoding="utf-8")
            AUDIT.info("onboard message written path=%s", message)
            if entry.uid not in failed:
                done = entry.reg.path.parent / "done" / plan.date.isoformat()
                done.mkdir(parents=True, exist_ok=True)
                entry.reg.path.replace(done / entry.reg.path.name)
                AUDIT.info("registration filed path=%s", done / entry.reg.path.name)
        report = out_dir / f"{plan.date.isoformat()}-report.json"
        report.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        AUDIT.info("onboard report written path=%s failed=%d", report, len(failed))
        return {"applied": True, "failed": sorted(failed), "report": str(report), "steps": results}

    def check_owner(self, plan: Plan, opx: Identity) -> bytes:
        """Before creating anyone, verify the Owner's own credentials on the trees this run uses.

        The UniversalKey must exist and, for the memory and omniscience of the master and of each project tree,
        every grant must have its key in it. Returns the UniversalKey bytes.

        Raises:
            AccessRefused: no UniversalKey, or a needed grant has no key.
        """
        path = self.workspace.universal_path(opx.uid)
        if not path.exists():
            raise AccessRefused(f"no UniversalKey for this OPX login/password on this machine ({path}): "
                                "run `pixi run cgs OPX user-credential`")
        ukey = path.read_bytes()
        trees = [("master", self.workspace.for_tree(None).project_root()), *plan.trees.items()]
        report = CredentialReport.collect(opx, ukey, trees, self.workspace.opx_pub())
        needed = [r for r in report["rows"] if r["granted_in"] and r["repo"].rsplit("/", 1)[-1] in (".memory", "omniscience")]  # type: ignore[attr-defined]
        bad = [f"{r['repo']} {r['role']}: {r['verdict']}" for r in needed if r["verdict"] != "ok"]
        if bad:
            raise AccessRefused("your own credentials are not in order, nothing was done: " + "; ".join(bad)
                                + " (run `pixi run cgs OPX user-credential`)")
        return ukey

    def run(self, authorization: Authorization, list_path: Path, *, plan_only: bool = False) -> dict[str, object]:
        """Enrol, publish, admit, install the deploy keys and push the registers for the confirmed people of *list_path*.

        The plan is shown (with its problems) before the `y`; a plan with a problem stops the run, and
        `plan_only` returns the table and writes nothing.

        Raises:
            Unauthorized: OPX is not authorized, or the login is not OPX's pinned key.
            ValueError: the plan has problems (the message lists them).
            AccessRefused: the Owner's own credentials are not in order.
            RuntimeError: `gh` or git failed outside a guarded step.
            OSError: a file cannot be read or written.
        """
        authorization.require("OPX")
        LOG.info("start onboard list=%s plan_only=%s", list_path, plan_only)
        examples = self.workspace.root / "examples"
        plan = self.build_plan(list_path)
        if plan.problems or plan_only:
            if plan.problems:
                self.prompter.show(plan.table())
                LOG.warning("onboard plan has %d problem(s)", len(plan.problems))
                raise ValueError(f"the plan has {len(plan.problems)} problem(s), nothing was done:\n- "
                                 + "\n- ".join(plan.problems))
            return plan.table()
        self.prompter.show(plan.table())
        opx = AccessDesk(self.workspace, self.prompter).opx_identity(self.workspace.register())
        ukey = self.check_owner(plan, opx)
        if not self.prompter.confirm("Apply this plan? (y/N) "):
            LOG.warning("onboard plan declined")
            return {"applied": False, **plan.table()}
        results: Results = []
        failed: set[str] = set()
        self._master_phase(plan, authorization, opx, results)
        ready = [p for p in plan.projects()
                 if self._guarded(results, "-", p, "admit", lambda p=p: self._admit_phase(plan, p, opx, ukey, results))]
        failed |= {e.uid for p in plan.projects() if p not in ready for e in plan.entries if p in e.grant}
        for entry in plan.entries:
            for project in (p for p in entry.pairs if p in ready):
                for key in self._keys_of(entry, project):
                    if key["repo"].startswith("github:") and not self._install_key(entry, project, key, results):
                        failed.add(entry.uid)
        for project in ready:
            if not self._guarded(results, "-", project, "push", lambda p=project: self._push_phase(plan, p, opx, ukey, results)):
                failed |= {e.uid for e in plan.entries if project in e.grant}
        return self._finish(plan, failed, results, examples)


__all__ = ["TREES_ENV", "Entry", "Plan", "Onboarding"]
