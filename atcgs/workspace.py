"""`Workspace`: where this atCGS runs, and the places its verbs read and write.

One object answers what the old module-level helpers of `commands.py` answered, over an injected
environment instead of `os.environ`: the project this atCGS serves, whether its register is the master
copy, the register itself, the published identities, the UniversalKey path, the private writes.

Nothing here asks a login or a password, and nothing here logs a secret: a log line carries paths,
UIDs and counts (AdditionalSpecs 8.5).
"""

from __future__ import annotations

import base64
import logging
import os
import subprocess
from pathlib import Path
from typing import Mapping, Sequence

from atcgs.identity import Identity
from atcgs.journal import Journal, JournalError
from atcgs.log import AUDIT
from atcgs.mounts import PRIVATE
from atcgs.pin import Pin
from atcgs.register import Register
from atcgs.session import Session

__all__ = [
    "INTAKE_ENV",
    "LEGACY_DIR_ENV",
    "OPX_PUB_ENV",
    "PROJECT_ENV",
    "REGISTER_ENV",
    "REGISTRATION_ENV",
    "ROOT",
    "UNIVERSAL_KEY_DIR_ENV",
    "Workspace",
]

LOG = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]

REGISTER_ENV = "ATCGS_REGISTER"  # overrides the register's directory
OPX_PUB_ENV = "ATCGS_OPX_PUB"  # overrides the pin, for the lab and the tests
UNIVERSAL_KEY_DIR_ENV = "ATCGS_UKEYS"  # where a user's UniversalKeys live; default ~/.cgs/.ukey
LEGACY_DIR_ENV = "ATCGS_GLYPHS"  # the place before 1.14.0 (~/.cgs/.glyph), read once to move the file
PROJECT_ENV = "ATCGS_PROJECT"  # act on this project tree from the workspace (OPX onboard); never a user input
REGISTRATION_ENV = "ATCGS_REGISTRATION"  # the Owner's folder of received registration files
INTAKE_ENV = "ATCGS_INTAKE"  # where `OPX intake` writes the day's list

_PIXI_ENV = "PIXI_PROJECT_ROOT"
_IDENTITIES_ENV = "ATCGS_IDENTITIES"  # overrides the published identities file (tests, other layouts)
# The identities OPX publishes to .omniscience: UIDs and public keys, no names.
_PUBLISHED = Path(".omniscience") / "atcgs" / "identity.jsonl"


class Workspace:
    """The tree this atCGS serves, over one environment mapping (`os.environ` when none is given).

    *root* is atCGS's own checkout; only tests give another.
    """

    def __init__(self, env: Mapping[str, str] | None = None, *, root: Path | None = None) -> None:
        self.env: Mapping[str, str] = os.environ if env is None else env
        self.root: Path = Path(root) if root is not None else ROOT

    # --- the tree and its register ---------------------------------------------------------

    def for_tree(self, tree: Path | None) -> Workspace:
        """The same machine as if typed in project *tree*'s gate; with None, in the workspace itself."""
        env = {name: value for name, value in self.env.items() if name not in (PROJECT_ENV, "CGSHOME")}
        if tree is not None:
            env[PROJECT_ENV] = env["CGSHOME"] = str(tree)
        return Workspace(env, root=self.root)

    def opx_pub(self) -> bytes:
        """OPX's IDPUB: ATCGS_OPX_PUB, else the key in force in spec/opx.toml.

        Raises ValueError when no key is pinned or the pinned key is not 32 bytes.
        """
        text = self.env.get(OPX_PUB_ENV)
        if text is not None:
            pub = base64.b64decode(text, validate=True) if text else None
        else:
            pub = Pin(self.root).read()
        if pub is None:
            raise ValueError("no OPX key is pinned: run `pixi run cgs OPX init`, it pins your key")
        if len(pub) != 32:
            raise ValueError("the pinned OPX key is not a 32-byte Ed25519 key")
        return pub

    def project_root(self) -> Path:
        """The project this atCGS serves: the nearest directory at or above atCGS holding `.cgitsync/`.

        Where atCGS is the project's own root that is atCGS itself; where it is a read-only mount
        inside another project's tree, it is that project's root, and the register is that project's.
        """
        forced = self.env.get(PROJECT_ENV)
        if forced:
            return Path(forced)
        for directory in (self.root, *self.root.parents):
            if (directory / PRIVATE).is_dir():
                return directory
        return self.root

    def is_master(self) -> bool:
        """Whether this register is the master copy, the only one that enrols identities."""
        return bool(self.env.get(REGISTER_ENV)) or self.project_root() == self.root

    def register(self) -> Register:
        """The project's register: <project>/.cgitsync/.memory/.register, unless ATCGS_REGISTER names another.

        Raises ValueError when there is no memory mount to hold it or no OPX key is pinned.
        """
        directory = self.env.get(REGISTER_ENV)
        base = self.project_root()
        if not directory and not (base / PRIVATE / ".memory").is_dir():
            raise ValueError(f"no {PRIVATE}/.memory mount here for the register: mount it (OPX tree) or set {REGISTER_ENV}")
        return Register(Path(directory) if directory else base / PRIVATE / ".memory" / ".register", self.opx_pub())

    def published_identities(self) -> Path:
        """The identity journal OPX publishes to .omniscience, as this project holds it."""
        override = self.env.get(_IDENTITIES_ENV)
        return Path(override) if override else self.project_root() / _PUBLISHED

    def sync_identities(self, reg: Register) -> int:
        """Bring a project register's identity journal level with the published one; return lines added.

        The published copy is verified against the pinned OPX key first. A register that already holds
        a line the published copy does not (or a different one) has gone its own way: refused, never merged.

        Raises JournalError when the copy does not verify or the register has diverged.
        """
        if self.is_master():
            return 0
        source = Journal(self.published_identities(), "identity").entries()
        if not source:
            return 0
        reg.state()  # the local register verifies as it stands
        reg.verify_identities(source)
        local = reg.identity.entries()
        if source[:len(local)] != local:
            LOG.warning("refused: the identity journal of %s differs from the published one", self.project_root())
            raise JournalError("this project's identity journal differs from the published one: refused, not merged")
        if len(source) > len(local):
            reg.identity.write(source)
            AUDIT.info("identity journal of %s brought level with the published one: %d line(s)",
                       self.project_root(), len(source) - len(local))
        return len(source) - len(local)

    # --- files -----------------------------------------------------------------------------

    def universal_path(self, uid: str) -> Path:
        """`~/.cgs/.ukey/<uid>.ukey`, or `$ATCGS_UKEYS/<uid>.ukey`: the file genkey (sshKeyGen) uses too.

        A UniversalKey that atCGS < 1.14.0 left at its old place is moved here once, its bytes unchanged,
        and a notice goes to the log at WARNING. Raises OSError when it cannot be moved.
        """
        base = self.env.get(UNIVERSAL_KEY_DIR_ENV)
        path = (Path(base) if base else Path.home() / ".cgs" / ".ukey") / f"{uid}.ukey"
        # the old place pairs with the new one: $ATCGS_GLYPHS with $ATCGS_UKEYS, ~/.cgs/.glyph with ~/.cgs/.ukey
        old = self.env.get(LEGACY_DIR_ENV) or (None if base else str(Path.home() / ".cgs" / ".glyph"))
        if old:
            self._move_legacy(path, Path(old) / f"{uid}.glyph")
        return path

    def _move_legacy(self, path: Path, old: Path) -> None:
        """Move the file of atCGS < 1.14.0 (`~/.cgs/.glyph/<uid>.glyph`, `$ATCGS_GLYPHS`) to *path*, once."""
        if path.exists() or not old.is_file():
            return
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.replace(old, path)  # same bytes, same mode; the old place is left empty
        LOG.warning("your UniversalKey moved from %s to %s", old, path)
        AUDIT.info("UniversalKey moved from %s to %s", old, path)

    def write_private(self, path: Path, data: bytes) -> None:
        """Write *data* to *path*, mode 0600 in a 0700 folder, through a draft and one `replace`.

        The bytes are never logged. Raises OSError when the file cannot be written.
        """
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        draft = path.with_name(f".{path.name}.tmp")
        draft.touch(mode=0o600)
        draft.write_bytes(data)
        os.replace(draft, path)
        AUDIT.info("wrote %s (%d bytes)", path, len(data))

    def folder(self, variable: str, name: str, given: Sequence[str] = ()) -> Path:
        """A working folder: the first of *given*, else `$variable`, else `~/.cgs/<name>`."""
        if given:
            return Path(given[0]).expanduser()
        return Path(self.env.get(variable) or Path.home() / ".cgs" / name)

    # --- git, through a session (shared by the verbs that push) ----------------------------

    @staticmethod
    def git(session: Session, *argv: str, cwd: Path) -> str:
        """Run `git argv...` in *cwd* with the session's ssh agent and key map; return its stdout.

        Raises RuntimeError when git fails; the message carries git's own words.
        """
        LOG.info("git %s in %s", argv[0], cwd)
        done = subprocess.run(["git", *argv], cwd=cwd, env=session.env(), capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError(f"git {argv[0]} failed: {done.stderr.strip() or done.stdout.strip()}")
        return done.stdout.strip()

    @staticmethod
    def repo_of(url: str) -> str:
        """`owner/name`, lower-case, of a git remote url (git@host:o/n.git, https://host/o/n)."""
        path = url.split("://", 1)[-1].split(":", 1)[-1] if "://" not in url else url.split("://", 1)[1].split("/", 1)[1]
        return path.strip("/").removesuffix(".git").lower()

    def push_register(self, project: str, opx: Identity, ukey: bytes, message: str) -> tuple[str, str]:
        """In this project: commit the register alone and push the memory branch. Never --all.

        *opx* is OPX's derived identity. Returns (status, detail). Raises AccessRefused when the session
        refuses and RuntimeError when git fails.
        """
        memory = self.project_root() / PRIVATE / ".memory"
        with Session(opx, self.register(), ukey, project, "OPX") as session:
            AUDIT.info("session opened: %s as OPX", project)
            self.git(session, "add", ".register", cwd=memory)
            if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=memory).returncode == 0:
                return "skipped", "register already pushed"
            self.git(session, "commit", "-m", message, cwd=memory)
            self.git(session, "push", "origin", "HEAD", cwd=memory)
            AUDIT.info("pushed the register of %s", project)
            return "done", str(memory)

    # --- the environment --------------------------------------------------------------------

    @staticmethod
    def require_pixi(env: Mapping[str, str] | None = None) -> None:
        """Refuse to run outside this repository's Pixi environment (ValueError)."""
        root = (os.environ if env is None else env).get(_PIXI_ENV, "")
        if not root or Path(root).resolve() != ROOT:
            raise ValueError(f"run under Pixi only: pixi run cgs ... from {ROOT.name}")
