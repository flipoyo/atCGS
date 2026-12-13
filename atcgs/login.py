"""`Login`: a session, from login to `cgitsync`, and the promotion of one branch through it.

A login opens the caller's granted ssh keys in a private ssh-agent (S3), runs `cgitsync op ...` through it
and closes. The login and the password are asked through the injected Prompter, never taken as arguments.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Mapping, Sequence

from atcgs.frontier import ROLE_CODES
from atcgs.log import AUDIT
from atcgs.prompter import Prompter
from atcgs.session import AccessRefused, Session
from atcgs.workspace import Workspace

__all__ = ["Login"]

LOG = logging.getLogger(__name__)

# The cgitsync commands `<LAYER> login TWIN <op ...>` may run, by level: the everyday loop, so atCGS is
# developed through @cgs (Dogfooding). The keys a level gets decide what the remote accepts; this list
# only keeps a level to the commands it needs.
_USR_OPS = frozenset({"status", "view-tree", "fetch", "pull", "validate"})
_DEV_OPS = _USR_OPS | {"add", "rm", "commit", "push", "branch", "checkout", "merge", "autofix"}
_OPX_OPS = _DEV_OPS | {"tag", "release", "bootstrap", "initialise", "omniscience", "memory", "promote",
                       "env", "verify", "unlock", "self-history"}


class Login:
    """Sessions over one Workspace and one Prompter."""

    OPS: Mapping[str, frozenset[str]] = {"USR": _USR_OPS, "DEV": _DEV_OPS, "OPX": _OPX_OPS}

    def __init__(self, workspace: Workspace, prompter: Prompter) -> None:
        self.workspace = workspace
        self.prompter = prompter

    def login(self, layer: str, twin: str, op: Sequence[str] = ()) -> dict[str, object]:
        """Open a session as *layer* and run `cgitsync op` through it; a bare login writes `TWIN.cgs`.

        `op[0] == "promote"` calls `promote`. Raises ValueError (an op outside `OPS[layer]`, a bare
        bootstrap, a bare login typed in atCGS's root), AccessRefused (no UniversalKey, no grant, a
        CGSHOME that is not this project), FileNotFoundError (no cgitsync), RuntimeError.
        """
        op = tuple(op)
        if layer not in self.OPS:
            raise ValueError(f"{layer} has no session: its logins are {', '.join(self.OPS)}")
        if op and op[0] not in self.OPS[layer]:
            LOG.warning("refused: %s may not run %s through login", layer, op[0])
            raise ValueError(f"{layer} may not run {op[0]!r} through login; {layer} runs: "
                             f"{', '.join(sorted(self.OPS[layer]))}")
        if op and op[0] == "promote":
            return self.promote(layer, twin, *self._promote_args(op[1:]))
        return self._session(layer, twin, op, None)

    def promote(self, layer: str, twin: str, directory: str, source: str, target: str) -> dict[str, object]:
        """Fast-forward branch *target* of the repository at *directory* to *source*, pushed with its own key only.

        cgitsync moves a whole tree, and moves ComplexGitSync behind a gate only on `<project>_<branch>`;
        promoting a branch (HT-BETA -> main) is one repository's affair. Only a fast-forward is pushed:
        anything else is refused, never forced. Raises ValueError (outside the tree, not a repository, not a
        fast-forward), AccessRefused (no grant for that remote), RuntimeError (git failed).
        """
        return self._session(layer, twin, (), (directory, source, target))

    @staticmethod
    def _promote_args(args: Sequence[str]) -> tuple[str, str, str]:
        if len(args) != 3:
            raise ValueError("promote takes DIR FROM TO, e.g. promote atCGS HT-BETA main")
        return args[0], args[1], args[2]

    def _session(self, layer: str, twin: str, op: tuple[str, ...],
                 promoting: tuple[str, str, str] | None) -> dict[str, object]:
        ws = self.workspace
        home = ws.env.get("CGSHOME")
        if home and Path(home).resolve() != ws.project_root().resolve():
            # cgitsync obeys CGSHOME: it would act on another tree than the one this register rules.
            LOG.warning("refused: CGSHOME is not the project this register belongs to")
            raise AccessRefused(f"CGSHOME ({home}) is not the project this register belongs to ({ws.project_root()})")
        me = self.prompter.identity(layer)
        path = ws.universal_path(me.uid)
        if not path.exists():
            raise AccessRefused("no UniversalKey for this login/password on this machine")
        reg = ws.register()
        ws.sync_identities(reg)
        with Session(me, reg, path.read_bytes(), twin, layer) as session:
            AUDIT.info("session opened: %s as %s uid %s", twin, layer, me.uid)
            try:
                # TWIN.cgs only for a bare login, in the directory the command was typed in; never in
                # atCGS's own checkout, which is a tracked repository.
                cgs = None
                if not op and promoting is None:
                    where = Path(ws.env.get("INIT_CWD") or Path.cwd()).resolve()
                    if where == ws.root:
                        raise ValueError("a bare login writes TWIN.cgs: run it from another directory than atCGS's root")
                    cgs = session.write_cgs(where)
                    AUDIT.info("wrote %s", cgs)
                result: dict[str, object] = {
                    "layer": layer, "code": ROLE_CODES[layer], "uid": me.uid, "twin": twin,
                    "cgs": str(cgs) if cgs else None,
                    # The login only: which repos and keys a session holds is the register's business.
                    "agent_keys": len(session.loaded()),
                }
                if op and op[0] == "push":
                    self.tests_before_push(ws.project_root())
                if promoting is not None:
                    result["promote"] = self._promote(session, *promoting)
                if op == ("bootstrap",):
                    # There is no level file any more: the workspace is .config/cgs-dev-beta.cgs, installed by `OPX init`.
                    raise ValueError("a bare bootstrap needs a file: "
                                     "pixi run cgs OPX login TWIN bootstrap .config/cgs-dev-beta.cgs TWIN")
                if op:
                    cgitsync = shutil.which("cgitsync")
                    if cgitsync is None:
                        raise FileNotFoundError("cgitsync is not on PATH: run under Pixi")
                    LOG.info("cgitsync %s through the session", op[0])
                    result["cgitsync"] = session.run([cgitsync, *op]).returncode
            finally:
                AUDIT.info("session closed: %s as %s", twin, layer)
        result["closed"] = True
        return result

    def _promote(self, session: Session, where: str, source: str, target: str) -> dict[str, object]:
        git = self.workspace.git
        base = self.workspace.project_root().resolve()
        repo = (base / where).resolve()
        if repo != base and base not in repo.parents:
            raise ValueError(f"{where} is not inside this tree ({base})")
        if not (repo / ".git").exists():
            raise ValueError(f"{repo} is not a git repository")
        origin = git(session, "config", "--get", "remote.origin.url", cwd=repo)
        name = self.workspace.repo_of(origin)
        if name not in {Session.repo_path(r) for r in session.grants}:  # type: ignore[attr-defined]
            raise AccessRefused(f"this session holds no grant for {origin}")
        git(session, "fetch", "origin", source, target, cwd=repo)
        new = git(session, "rev-parse", f"refs/remotes/origin/{source}", cwd=repo)
        old = git(session, "rev-parse", f"refs/remotes/origin/{target}", cwd=repo)
        done: dict[str, object] = {"repo": name, "from": source, "to": target, "old": old[:12], "new": new[:12]}
        if old == new:
            return {**done, "pushed": False, "reason": "already up to date"}
        ancestor = subprocess.run(["git", "merge-base", "--is-ancestor", old, new], cwd=repo, env=session.env())
        if ancestor.returncode:
            raise ValueError(f"{target} is not an ancestor of {source}: not a fast-forward, nothing pushed")
        git(session, "push", "origin", f"{new}:refs/heads/{target}", cwd=repo)
        AUDIT.info("pushed %s: %s to %s (%s..%s)", name, source, target, old[:12], new[:12])
        current = git(session, "branch", "--show-current", cwd=repo)
        local = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{target}"], cwd=repo,
                               env=session.env(), capture_output=True, text=True)
        if current != target and local.returncode == 0:
            git(session, "fetch", "origin", f"{target}:{target}", cwd=repo)  # the local branch follows, fast-forward only
        return {**done, "pushed": True, "commits": int(git(session, "rev-list", "--count", f"{old}..{new}", cwd=repo))}

    def tests_before_push(self, root: Path) -> None:
        """The alpha series has one branch: a push of atCGS itself is refused while its tests fail.

        Only where atCGS is the root of the tree (the workspace) and has a tests/ folder;
        `ATCGS_SKIP_TESTS=1` skips it. Raises ValueError when the tests fail.
        """
        if self.workspace.env.get("ATCGS_SKIP_TESTS") or not (root / "tests").is_dir() \
                or root.resolve() != self.workspace.root.resolve():
            return
        LOG.info("pytest before push, in %s", root)
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "tests"], cwd=root, capture_output=True, text=True)
        if done.returncode:
            tail = "\n".join((done.stdout + done.stderr).strip().splitlines()[-6:])
            LOG.warning("refused: the tests of atCGS fail")
            raise ValueError(f"push refused: the tests of atCGS fail on HT-BETA (ATCGS_SKIP_TESTS=1 skips this)\n{tail}")

