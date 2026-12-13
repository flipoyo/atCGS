"""Scaffolding of the integration tests of the verbs (L3): local bare remotes for GitHub, a fake `gh`, trees.

A workspace (master register in a git memory), one project tree (register in its .memory, .omniscience), bare
remotes standing for GitHub and a fake `gh` that keeps deploy keys in a folder. S9: everything is temporary.
"""

from __future__ import annotations

import base64
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from verbs_lab import OPX, REPO, enrolled

from atcgs.register import Register
from atcgs.ukey import SshKey, UniversalKey
from atcgs.workspace import Workspace

URL = "https://example.test/flipoyo/{}.git"  # the git remotes, mapped to local bare repositories
NAMES = {"lib": "lib", "atcgs": "atCGS", "memory": ".memory", "omniscience": "omniscience"}

FAKE_GH = r"""#!/usr/bin/env python3
import os, pathlib, sys
state, args = pathlib.Path(os.environ["FAKE_GH"]), sys.argv[1:]
if args[:2] == ["auth", "status"]:
    if (state / "noauth").exists():
        print("You are not logged into any GitHub hosts.", file=sys.stderr); sys.exit(1)
    sys.exit(0)
if args[0] == "api":
    path = next(a for a in args if a.startswith("repos/"))
    repo = path.split("repos/")[1].split("/keys")[0]
    keys = state / (repo.replace("/", "__") + ".keys")
    lines = keys.read_text().splitlines() if keys.exists() else []
    if "-X" in args and "DELETE" in args:
        number = int(path.rsplit("/", 1)[1])
        keys.write_text("".join(line + "\n" for i, line in enumerate(lines, 1) if i != number))
        sys.exit(0)
    if path.endswith("/keys") and "-f" in args:
        fields = dict(a.split("=", 1) for a in args if "=" in a and not a.startswith("repos/"))
        with keys.open("a") as handle:
            handle.write(fields["key"] + "\t" + fields["title"] + "\t" + fields["read_only"] + "\n")
        sys.exit(0)
    if path.endswith("/keys"):
        withid = any("(.id)" in a for a in args)
        for i, line in enumerate(lines, 1):
            material = " ".join(line.split("\t")[0].split()[:2])
            print(f"{i} {material}" if withid else material)
        sys.exit(0)
    if (state / ("gone-" + repo.replace("/", "__"))).exists():
        print("gh: Not Found (HTTP 404)", file=sys.stderr); sys.exit(1)
    print("true" if ".permissions" in " ".join(args) else "1"); sys.exit(0)
sys.exit(2)
"""


def git(cwd: Path, *argv: str) -> str:
    done = subprocess.run(["git", *argv], cwd=cwd, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"git {' '.join(argv)}: {done.stderr}")
    return done.stdout.strip()


class TreesLab(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="cgs-trees-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.ws_root, self.trees, self.gh_state = self.dir / "ws", self.dir / "trees", self.dir / "gh"
        for path in (self.ws_root / "examples", self.trees / "TEST-PROJ-1", self.gh_state, self.dir / "bin"):
            path.mkdir(parents=True)
        gh = self.dir / "bin" / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        self.remotes = {name: self.bare(name) for name in ("omniscience", "memory")}
        env = {"ATCGS_KDF_PROFILE": "test", "ATCGS_OPX_PUB": base64.b64encode(OPX.pub).decode(),
               "ATCGS_UKEYS": str(self.dir / "ukeys"), "ATCGS_TREES": str(self.trees),
               "FAKE_GH": str(self.gh_state), "PATH": f"{self.dir / 'bin'}:{os.environ['PATH']}",
               "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        for name in ("ATCGS_REGISTER", "ATCGS_PROJECT", "ATCGS_IDENTITIES", "CGSHOME"):
            os.environ.pop(name, None)
        self.ws = Workspace(dict(os.environ), root=self.ws_root)
        self.master_tree()
        self.project_tree()

    def bare(self, name: str) -> Path:
        remote = self.dir / f"{name}.git"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(remote))
        seed = self.dir / f"seed-{name}"
        git(self.dir, "clone", "-q", str(remote), str(seed))
        (seed / "README.md").write_text(name + "\n")
        git(seed, "add", "README.md")
        git(seed, "commit", "-qm", "init")
        git(seed, "push", "-q", "origin", "HEAD:main")
        if name == "omniscience":
            git(seed, "push", "-q", "origin", "HEAD:CGS-MOLO")
        return remote

    def clone(self, name: str, where: Path, branch: str = "main") -> None:
        git(self.dir, "clone", "-q", "-b", branch, str(self.remotes[name]), str(where))
        url = URL.format(NAMES[name])
        git(where, "config", f"url.file://{self.remotes[name]}.insteadOf", url)
        git(where, "remote", "set-url", "origin", url)

    def master_tree(self) -> None:
        (self.ws_root / ".cgitsync" / ".memory").mkdir(parents=True)
        self.clone("omniscience", self.ws_root / ".omniscience")
        self.master = enrolled(self.ws_root / ".cgitsync" / ".memory" / ".register")
        self.keys = {
            "master-omni": SshKey.generate(REPO.format("omniscience"), "OPX"),
            "memory": SshKey.generate(REPO.format(".memory"), "OPX"),
            "project-omni": SshKey.generate(REPO.format("omniscience"), "USR"),
        }
        self.ukey = self.ws.universal_path(OPX.uid)
        self.ukey.parent.mkdir(parents=True)
        self.ukey.write_bytes(UniversalKey.reseal(OPX, None, list(self.keys.values())))
        key = self.keys["master-omni"]
        self.master.grant(OPX, OPX.uid, key.repo, "OPX", key.public)

    def project_tree(self) -> None:
        tree = self.tree = self.trees / "TEST-PROJ-1"
        (tree / ".atcgs").mkdir(parents=True)
        (tree / ".cgitsync").mkdir()
        self.clone("memory", tree / ".cgitsync" / ".memory")
        self.clone("omniscience", tree / ".omniscience", branch="CGS-MOLO")
        reg = Register(tree / ".cgitsync" / ".memory" / ".register", OPX.pub)
        reg.directory.mkdir(parents=True, exist_ok=True)
        shutil.copy(self.master.identity.path, reg.identity.path)
        for key in (self.keys["memory"], self.keys["project-omni"]):
            reg.grant(OPX, OPX.uid, key.repo, key.role, key.public)
        memory = tree / ".cgitsync" / ".memory"
        git(memory, "add", ".register")
        git(memory, "commit", "-qm", "owner grants")
        git(memory, "push", "-q", "origin", "HEAD:main")
