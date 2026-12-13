"""The Gate: the one Python API of atCGS. The command line is built from it and mirrors it.

A login or a password never crosses this API (S1): an injected Prompter asks them, and every
method returns the dict the command prints as JSON (`delegate` returns cgitsync's exit code).
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Mapping, Sequence

from atcgs.access import AccessDesk
from atcgs.authorization import Authorization
from atcgs.credential import CredentialReport
from atcgs.delegation import DelegatedOps
from atcgs.frontier import PRIME_CGS, OpFrontier, Unauthorized
from atcgs.github import GitHub
from atcgs.journal import ROLES
from atcgs.log import AUDIT
from atcgs.login import Login
from atcgs.mounts import MountTable
from atcgs.onboard import Onboarding
from atcgs.ownerinit import OwnerInit
from atcgs.prompter import ConsolePrompter, Prompter
from atcgs.registration import Intake
from atcgs.ukeygen import UkeyRecovery
from atcgs.workspace import Workspace

LOG = logging.getLogger(__name__)

__all__ = ["Gate"]

_ALL = frozenset(PRIME_CGS)
_WORKERS = frozenset({"OPX", "DEV", "USR"})
_OPX = frozenset({"OPX"})


class Gate:
    """What a layer may do through atCGS, one method per command-line action.

    Every method returns the dict its command prints, and can raise: `Unauthorized` (the layer
    may not do this, ATCGS_AUTHORIZE is missing, or the login is not OPX's pinned key),
    `AccessRefused` (a session refuses), `ValueError` and its subclasses (bad input, a refused
    plan), `OSError` (a file cannot be read or written), `RuntimeError` (git, gh, ssh-agent or
    cgitsync failed).
    """

    #: Method name -> the layers that may call it. The command line is built from this table.
    ALLOWED: Mapping[str, frozenset[str]] = {
        "transition": _WORKERS,
        "answer": frozenset({"PUB"}),
        "mount": _ALL,
        "delegate": frozenset({"OPX", "DEV"}),
        "request_keys": _WORKERS,
        "request_register": _WORKERS,
        "user_credential": _WORKERS,
        "ukey_adopt": _WORKERS,
        "ukey_regenerate": _WORKERS,
        "init": _OPX,
        "intake": _OPX,
        "onboard": _OPX,
        "enrol": _OPX,
        "admit": _OPX,
        "revoke": _OPX,
        "publish": _OPX,
        "login": _WORKERS,
        "promote": _OPX,
    }

    #: The path standing for every delegated operation (`DelegatedOps.paths()`), which the
    #: command line generates from ComplexGitSync's own parser.
    DELEGATED: tuple[str, ...] = ("<delegated>",)

    #: Command path (under a layer) -> method name.
    ACTIONS: Mapping[tuple[str, ...], str] = {
        ("transition",): "transition",
        ("answer",): "answer",
        ("mount", "omniscience"): "mount",
        ("mount", "cgitsync"): "mount",
        DELEGATED: "delegate",
        ("request", "keys"): "request_keys",
        ("request", "register"): "request_register",
        ("user-credential",): "user_credential",
        ("ukey", "adopt"): "ukey_adopt",
        ("ukey", "regenerate"): "ukey_regenerate",
        ("init",): "init",
        ("intake",): "intake",
        ("onboard",): "onboard",
        ("enrol",): "enrol",
        ("admit",): "admit",
        ("revoke",): "revoke",
        ("publish",): "publish",
        ("login",): "login",
        ("login", "promote"): "promote",
    }

    #: Actions that are a login tail, not a parser leaf.
    TAIL_ACTIONS = frozenset({("login", "promote")})

    def __init__(self, layer: str, *, env: Mapping[str, str] | None = None,
                 prompter: Prompter | None = None, github: GitHub | None = None) -> None:
        """Build the Gate of one layer. Raises ValueError for an unknown layer or a bad ATCGS_AUTHORIZE."""
        if layer not in PRIME_CGS:
            raise ValueError(f"unsupported @cgs selector: {layer!r} (expected OPX, DEV, USR or PUB)")
        self.layer = layer
        self.env = env
        self.prompter: Prompter = prompter or ConsolePrompter()
        self.workspace = Workspace(env)
        self.authorization = Authorization.from_env(env)
        self._github = github

    @contextmanager
    def _call(self, method: str) -> Iterator[None]:
        if self.layer not in self.ALLOWED[method]:
            raise Unauthorized(f"{self.layer} may not run {method.replace('_', ' ')}")
        LOG.info("start %s layer=%s", method, self.layer)
        yield
        LOG.info("end %s layer=%s", method, self.layer)

    def _gh(self) -> GitHub:
        return self._github or GitHub()

    @staticmethod
    def _roles(pairs: Sequence[str]) -> None:
        for role in pairs:
            if role not in ROLES:
                raise ValueError(f"a role is one of {', '.join(ROLES)}, not {role!r}")

    def transition(self) -> dict[str, object]:
        """The layer's outgoing OpFrontier transition: {"layer", "transition", "evidence"}.

        Raises:
            Unauthorized: the layer is PUB.
        """
        with self._call("transition"):
            edge = OpFrontier().outgoing(self.layer)
            AUDIT.info("transition emitted layer=%s edge=%s", self.layer, edge.as_tuple())  # type: ignore[union-attr]
            return {"layer": self.layer, **edge.as_dict()}  # type: ignore[union-attr]

    def answer(self) -> dict[str, object]:
        """The read-only public answer (the .poe frontier and the .omniscience view).

        Raises:
            Unauthorized: the layer is not PUB.
            ValueError: the mounts file is invalid.
            OSError: the mounts file cannot be read.
        """
        with self._call("answer"):
            return MountTable.from_env(self.env).public_answer()

    def mount(self, name: str) -> dict[str, object]:
        """Resolve one mount, "omniscience" or "cgitsync" (the latter needs OPX or DEV and the authorization).

        Raises:
            Unauthorized: PRIVATE mount for a layer or without authorization.
            ValueError: unknown mount name, or an invalid mounts file.
            OSError: the mounts file cannot be read.
        """
        with self._call("mount"):
            if name not in ("omniscience", "cgitsync"):
                raise ValueError(f"unknown @cgs mount: {name!r} (omniscience or cgitsync)")
            dotted = f".{name}"
            found = MountTable.from_env(self.env).resolve(dotted, self.layer, self.authorization)
            if found is None:
                return {"mount": dotted, "evidence": "unavailable"}
            return {"mount": dotted, **(found.private_view() if found.policy == "PRIVATE" else found.public_view())}

    def delegate(self, *argv: str) -> int:
        """Run a cgitsync operation through ComplexGitSync's own CLI and return its exit code.

        Raises:
            Unauthorized: the layer is not an authorized OPX or DEV.
            ValueError: *argv* does not start with a delegated path (DelegatedOps.paths()).
        """
        with self._call("delegate"):
            self.authorization.require(self.layer)
            if DelegatedOps.match(argv) is None:
                raise ValueError(f"not a delegated cgitsync operation: {' '.join(argv[:2])!r}")
            from ComplexGitSync.cli import main as cgitsync_main

            LOG.info("external cgitsync %s", argv[0])
            return int(cgitsync_main(tuple(argv)))

    def request_keys(self, out: Path, pairs: Sequence[tuple[str, str]]) -> dict[str, object]:
        """New ssh keys sealed into the caller's UniversalKey; *out* is the JSON request for OPX.

        Raises:
            Unauthorized: the layer is PUB.
            ValueError: no pair, or a role outside ROLES, or the two passwords differ.
            OSError: a file cannot be written.
        """
        with self._call("request_keys"):
            if not pairs:
                raise ValueError("request keys needs at least one REPOSITORY ROLE pair")
            self._roles([role for _, role in pairs])
            return AccessDesk(self.workspace, self.prompter).request_keys(self.layer, out, pairs)

    def request_register(self, out: Path, ask: Mapping[str, str], name: str = "") -> dict[str, object]:
        """The same for whole projects ({project: role}); *out* is the registration TOML for the Owner.

        Raises:
            Unauthorized: the layer is PUB.
            ValueError: nothing asked, or a role outside ROLES, or an unknown project.
            OSError: a file cannot be written.
        """
        with self._call("request_register"):
            if not ask:
                raise ValueError("request register needs at least one PROJECT=ROLE")
            self._roles(list(ask.values()))
            return AccessDesk(self.workspace, self.prompter).request_register(self.layer, out, ask, name)

    def user_credential(self, *, probe: bool = False, trees: Sequence[Path] = ()) -> dict[str, object]:
        """The credential report: uid, UniversalKey, registers, a verdict per repository (`ok` gives the exit code).

        Raises:
            Unauthorized: the layer is PUB.
            ValueError: no OPX key is pinned.
            OSError: a file cannot be read.
            RuntimeError: a GitHub probe failed (with probe).
        """
        with self._call("user_credential"):
            me = self.prompter.identity(self.layer)
            path = self.workspace.universal_path(me.uid)
            found = [(Path(p).expanduser().name, Path(p).expanduser()) for p in trees] or CredentialReport.discover()
            report = CredentialReport.collect(me, path.read_bytes() if path.exists() else None, found,
                                              self.workspace.opx_pub(),
                                              CredentialReport.probe_github if probe else None)
            report["ukey"]["path"] = str(path)  # type: ignore[index]
            return report

    def ukey_adopt(self, source: Path) -> dict[str, object]:
        """Take a UniversalKey copy (a file or a folder holding it); it must open with this login.

        Raises:
            Unauthorized: the layer is PUB.
            UniversalKeyError: the copy does not open with this login.
            OSError: a file cannot be read or written.
        """
        with self._call("ukey_adopt"):
            me = self.prompter.identity(self.layer)
            return UkeyRecovery(self.workspace, self.prompter, self._github).adopt(me, source)

    def ukey_regenerate(self, *, trees: Sequence[Path] = (), out: Path | None = None,
                        plan_only: bool = False) -> dict[str, object]:
        """Keep the keys that match a grant, make new ones for the others; plan, then y.

        Raises:
            Unauthorized: the layer is PUB.
            ValueError: the plan has problems, or the UniversalKey is not this login's.
            OSError: a file cannot be read or written.
            RuntimeError: gh or git failed.
        """
        with self._call("ukey_regenerate"):
            me = self.prompter.identity(self.layer)
            found = [(Path(p).expanduser().name, Path(p).expanduser()) for p in trees] or None
            return UkeyRecovery(self.workspace, self.prompter, self._github).regenerate(
                me, trees=found, out=out, plan_only=plan_only)

    def init(self, project: str | None = None, *, plan_only: bool = False) -> dict[str, object]:
        """OPX init (cases 1 to 3 of the owner initialisation).

        Raises:
            Unauthorized: not an authorized OPX, or the login is not OPX's pinned key.
            ValueError: the plan has problems.
            OSError: a file cannot be read or written.
            RuntimeError: gh or git failed.
        """
        with self._call("init"):
            return OwnerInit(self.workspace, self.prompter, self._gh()).run(
                self.authorization, project, plan_only=plan_only)

    def intake(self, folder: Path | None = None) -> dict[str, object]:
        """The day's list from the registration files (asks no password).

        Raises:
            Unauthorized: the layer is not OPX.
            RegistrationError: a registration file is invalid.
            OSError: a file cannot be read or written.
        """
        with self._call("intake"):
            return Intake(self.workspace).run(folder)

    def onboard(self, listed: Path, *, plan_only: bool = False) -> dict[str, object]:
        """Enrol, publish, admit, install deploy keys, push the registers.

        Raises:
            Unauthorized: not an authorized OPX, or the login is not OPX's pinned key.
            ValueError: the plan has problems.
            OSError: a file cannot be read or written.
            RuntimeError: gh or git failed.
        """
        with self._call("onboard"):
            return Onboarding(self.workspace, self.prompter, self._gh()).run(
                self.authorization, listed, plan_only=plan_only)

    def enrol(self, request: Path) -> dict[str, object]:
        """Enrol the requester in the master register, no grant.

        Raises:
            Unauthorized: not an authorized OPX, not the master register, or not OPX's key.
            JournalError: the request does not verify.
            OSError: a file cannot be read.
        """
        with self._call("enrol"):
            return AccessDesk(self.workspace, self.prompter).enrol(self.authorization, request)

    def admit(self, request: Path) -> dict[str, object]:
        """Enrol and grant what the request asks.

        Raises:
            Unauthorized: not an authorized OPX, or the login is not OPX's pinned key.
            JournalError: the request does not verify, or a role conflicts.
            OSError: a file cannot be read.
        """
        with self._call("admit"):
            return AccessDesk(self.workspace, self.prompter).admit(self.authorization, request)

    def revoke(self, uid: str, repo: str | None = None) -> dict[str, object]:
        """Revoke a UID, or only its grant on *repo*.

        Raises:
            Unauthorized: not an authorized OPX, or the login is not OPX's pinned key.
            JournalError: the UID is unknown.
            OSError: a file cannot be written.
        """
        with self._call("revoke"):
            return AccessDesk(self.workspace, self.prompter).revoke(self.authorization, uid, repo)

    def publish(self) -> dict[str, object]:
        """Copy the identity journal to .omniscience.

        Raises:
            Unauthorized: not an authorized OPX, not the master register, or not OPX's key.
            AccessRefused: OPX holds no UniversalKey or no grant on .omniscience.
            RuntimeError: git failed.
        """
        with self._call("publish"):
            return AccessDesk(self.workspace, self.prompter).publish(self.authorization)

    def login(self, twin: str, op: Sequence[str] = ()) -> dict[str, object]:
        """A session: granted keys into a private ssh-agent, then `cgitsync op` through it.

        A bare login writes TWIN.cgs; an op outside `Login.OPS[layer]` is refused.

        Raises:
            AccessRefused: no UniversalKey, no grant, or a CGSHOME mismatch.
            ValueError: the op is not one the layer may run, or the arguments are wrong.
            RuntimeError: git or cgitsync failed.
        """
        with self._call("login"):
            if op and op[0] not in Login.OPS[self.layer]:
                raise ValueError(f"{self.layer} may not run {op[0]!r} through login; {self.layer} runs: "
                                 f"{', '.join(sorted(Login.OPS[self.layer]))}")
            if op and op[0] == "promote":
                if len(op) != 4:
                    raise ValueError("promote takes DIR FROM TO, e.g. promote ComplexGitSync CGS-ALPHA main")
                return self.promote(twin, *op[1:])
            return Login(self.workspace, self.prompter).login(self.layer, twin, tuple(op))

    def promote(self, twin: str, directory: str, source: str, target: str) -> dict[str, object]:
        """Fast-forward branch *target* of one repository of the tree to *source*, with that repository's key only.

        Raises:
            Unauthorized: the layer is not OPX.
            AccessRefused: the session holds no grant for that repository.
            ValueError: not inside the tree, not a repository, or not a fast-forward.
            RuntimeError: git failed.
        """
        with self._call("promote"):
            return Login(self.workspace, self.prompter).promote(self.layer, twin, directory, source, target)
