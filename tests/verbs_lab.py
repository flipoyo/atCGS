"""Shared scaffolding of the verbs tests (L3): identities, a master register, a Workspace over a temporary tree.

No subprocess, no network: a unit test may use it. S9: the KDF profile is `test`, every place is temporary.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from atcgs.authorization import Authorization
from atcgs.identity import Identity
from atcgs.journal import Statement
from atcgs.register import Register
from atcgs.ukey import SshKey
from atcgs.workspace import Workspace

REPO = "github:flipoyo/{}"
AUTH = Authorization(frozenset({"OPX"}))


def ident(login: str) -> Identity:
    return Identity.derive(login, f"{login} passphrase", profile="test")


OPX, ALICE, BOB = ident("opx"), ident("alice"), ident("bob")


def enrolled(directory: Path, *users: Identity) -> Register:
    reg = Register(directory, OPX.pub)
    reg.init(OPX)
    for user in users:
        reg.enrol(OPX, user.pub, user.sign(Statement.enrol(user.pub)))
    return reg


def request_doc(user: Identity, repo: str, role: str = "DEV") -> tuple[dict[str, object], SshKey]:
    key = SshKey.generate(repo, role)
    return {"uid": user.uid, "pub": base64.b64encode(user.pub).decode(),
            "proof": base64.b64encode(user.sign(Statement.enrol(user.pub))).decode(),
            "keys": [{"repo": repo, "role": role, "ssh": key.public}]}, key


class VerbsLab(unittest.TestCase):
    """`self.ws` is the workspace (atCGS is the root of the tree and holds `.cgitsync`)."""

    def setUp(self) -> None:
        patch = mock.patch.dict(os.environ, {"ATCGS_KDF_PROFILE": "test"})  # S9: the fake Prompter derives with it
        patch.start()
        self.addCleanup(patch.stop)
        self.dir = Path(tempfile.mkdtemp(prefix="cgs-verbs-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.root = self.dir / "ws"
        (self.root / ".cgitsync" / ".memory").mkdir(parents=True)
        (self.root / "examples").mkdir()
        self.env = {"ATCGS_KDF_PROFILE": "test", "ATCGS_OPX_PUB": base64.b64encode(OPX.pub).decode(),
                    "ATCGS_UKEYS": str(self.dir / "ukeys"), "INIT_CWD": str(self.dir)}
        self.ws = Workspace(self.env, root=self.root)
        self.master = enrolled(self.root / ".cgitsync" / ".memory" / ".register")

    def write(self, name: str, doc: object) -> Path:
        path = self.dir / name
        path.write_text(json.dumps(doc), encoding="utf-8")
        return path
