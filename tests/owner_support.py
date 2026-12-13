"""Shared by the owner tests: identities, a git helper, local bare remotes standing for GitHub, an enrolled register."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from atcgs.authorization import Authorization
from atcgs.identity import Identity
from atcgs.journal import Statement
from atcgs.register import Register

OPX = Identity.derive("opx", "opx passphrase", profile="test")
ALICE = Identity.derive("alice", "alice passphrase", profile="test")
BOB = Identity.derive("bob", "bob passphrase", profile="test")
CHLOE = Identity.derive("chloe", "chloe passphrase", profile="test")
AUTH = Authorization(frozenset({"OPX"}))
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def git(cwd: Path, *argv: str) -> str:
    done = subprocess.run(["git", *argv], cwd=cwd, capture_output=True, text=True, check=True, env={**os.environ, **GIT_ENV})
    return done.stdout.strip()


def enrolled(directory: Path, *users: Identity) -> Register:
    reg = Register(directory, OPX.pub)
    reg.init(OPX)
    for user in users:
        reg.enrol(OPX, user.pub, user.sign(Statement.enrol(user.pub)))
    return reg


__all__ = ["OPX", "ALICE", "BOB", "CHLOE", "AUTH", "GIT_ENV", "git", "enrolled"]
