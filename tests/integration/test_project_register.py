"""MolonariCgsMolo, the parts that start git or an ssh-agent: a bare login, publishing, promoting, read grants."""

import base64
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fakes import FakePrompter
from owner_support import ALICE, AUTH, BOB, OPX, enrolled, git

import atcgs.workspace as workspace_module
from atcgs.access import AccessDesk
from atcgs.journal import Statement
from atcgs.login import Login
from atcgs.session import AccessRefused, Session
from atcgs.ukey import SshKey, UniversalKey
from atcgs.workspace import Workspace

OPX_LOGIN = ("opx", "opx passphrase")
NEEDS_SSH = unittest.skipUnless(shutil.which("ssh-agent") and shutil.which("ssh-add"), "needs ssh-agent")
NEEDS_GIT = unittest.skipUnless(shutil.which("git") and shutil.which("ssh-agent") and shutil.which("ssh-add"),
                                "needs git and ssh-agent")


@NEEDS_SSH
class BareLoginTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cgs-login-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.project = self.dir / "project"
        self.atcgs = self.project / ".atcgs"
        (self.project / ".cgitsync" / ".memory").mkdir(parents=True)
        self.atcgs.mkdir()
        self.published = self.dir / "published.jsonl"
        env = {"ATCGS_KDF_PROFILE": "test", "ATCGS_OPX_PUB": base64.b64encode(OPX.pub).decode(),
               "ATCGS_UKEYS": str(self.dir / "ukeys"), "ATCGS_IDENTITIES": str(self.published)}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        for name in ("ATCGS_REGISTER", "CGSHOME"):
            os.environ.pop(name, None)
        root = mock.patch.object(workspace_module, "ROOT", self.atcgs)
        root.start()
        self.addCleanup(root.stop)

    def test_a_bare_login_writes_where_it_was_typed_never_into_atcgs(self):
        master = enrolled(self.dir / "master", ALICE)
        shutil.copy(master.identity.path, self.published)
        workspace = Workspace()
        key = SshKey.generate("github:flipoyo/MOLONARI1D", "DEV")
        ukey = workspace.universal_path(ALICE.uid)
        ukey.parent.mkdir(parents=True)
        ukey.write_bytes(UniversalKey.reseal(ALICE, None, [key]))
        reg = workspace.register()
        workspace.sync_identities(reg)
        reg.grant(OPX, ALICE.uid, key.repo, "DEV", key.public)
        login = lambda: Login(Workspace(), FakePrompter("alice", "alice passphrase"))  # noqa: E731
        with mock.patch.dict(os.environ, {"INIT_CWD": str(self.atcgs)}), self.assertRaises(ValueError):
            login().login("DEV", "MOLONARI")
        self.assertFalse((self.atcgs / "MOLONARI.cgs").exists())
        typed = self.dir / "typed"
        typed.mkdir()
        with mock.patch.dict(os.environ, {"INIT_CWD": str(typed)}):
            out = login().login("DEV", "MOLONARI")
        self.assertEqual(out["cgs"], str(typed / "MOLONARI.cgs"))
        self.assertNotIn("repos", out)


@NEEDS_GIT
class PublishTests(unittest.TestCase):
    """OPX publishes the identities to branch CGS-MOLO of .omniscience from a throwaway worktree."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cgs-pub-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.remote = self.dir / "omniscience.git"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(self.remote))
        seed = self.dir / "seed"
        git(self.dir, "clone", "-q", str(self.remote), str(seed))
        (seed / "README.md").write_text("omniscience\n")
        git(seed, "add", "README.md")
        git(seed, "commit", "-qm", "init")
        git(seed, "push", "-q", "origin", "HEAD:main")
        self.root = self.dir / "cgs"
        (self.root / ".cgitsync" / ".memory").mkdir(parents=True)
        git(self.root, "clone", "-q", str(self.remote), ".omniscience")
        self.url = "https://example.test/flipoyo/omniscience.git"  # what the register may name
        git(self.root / ".omniscience", "config", f"url.file://{self.remote}.insteadOf", self.url)
        git(self.root / ".omniscience", "remote", "set-url", "origin", self.url)
        env = {"ATCGS_KDF_PROFILE": "test", "ATCGS_OPX_PUB": base64.b64encode(OPX.pub).decode(),
               "ATCGS_UKEYS": str(self.dir / "ukeys"), "ATCGS_REGISTER": str(self.dir / "register")}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        root = mock.patch.object(workspace_module, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)
        self.reg = enrolled(self.dir / "register")
        self.desk = AccessDesk(Workspace(), FakePrompter(*OPX_LOGIN))
        self.desk.request_keys("OPX", self.dir / "req.json", [(self.url, "OPX")])
        self.desk.admit(AUTH, self.dir / "req.json")

    def publish(self):
        return self.desk.publish(AUTH)

    def test_publish_writes_branch_cgs_molo_and_leaves_the_checkout_alone(self):
        before = git(self.root / ".omniscience", "rev-parse", "--abbrev-ref", "HEAD")
        out = self.publish()
        self.assertEqual((out["published"], out["branch"]), (True, "CGS-MOLO"))
        shown = git(self.remote, "show", "CGS-MOLO:atcgs/identity.jsonl")
        self.assertEqual(shown + "\n", self.reg.identity.path.read_text())
        self.assertEqual(git(self.remote, "show", "CGS-MOLO:atcgs/identity.head"), out["head"])
        self.assertEqual(git(self.remote, "show", "CGS-MOLO:README.md"), "omniscience")  # from main
        self.assertEqual(git(self.root / ".omniscience", "rev-parse", "--abbrev-ref", "HEAD"), before)
        self.assertEqual(git(self.root / ".omniscience", "status", "--short"), "")
        self.assertEqual(git(self.root / ".omniscience", "worktree", "list").count("\n"), 0)

    def test_publishing_twice_changes_nothing(self):
        self.publish()
        tip = git(self.remote, "rev-parse", "CGS-MOLO")
        self.assertEqual(self.publish()["published"], False)
        self.assertEqual(git(self.remote, "rev-parse", "CGS-MOLO"), tip)

    def test_a_new_identity_is_a_new_commit(self):
        self.publish()
        tip = git(self.remote, "rev-parse", "CGS-MOLO")
        self.reg.enrol(OPX, ALICE.pub, ALICE.sign(Statement.enrol(ALICE.pub)))
        self.assertEqual(self.publish()["lines"], 2)
        self.assertEqual(git(self.remote, "rev-parse", "CGS-MOLO~1"), tip)

    def test_nothing_but_identities_is_published(self):
        self.publish()
        files = git(self.remote, "ls-tree", "-r", "--name-only", "CGS-MOLO").split()
        self.assertEqual(sorted(files), ["README.md", "atcgs/identity.head", "atcgs/identity.jsonl"])

    def test_an_opx_without_a_grant_on_omniscience_is_refused(self):
        other = self.dir / "other.git"
        git(self.dir, "clone", "-q", "--bare", str(self.remote), str(other))
        git(self.root / ".omniscience", "remote", "set-url", "origin", "https://example.test/flipoyo/other.git")
        git(self.root / ".omniscience", "config", f"url.file://{other}.insteadOf", "https://example.test/flipoyo/other.git")
        with self.assertRaises(AccessRefused):
            self.publish()


@NEEDS_GIT
class PromoteTests(unittest.TestCase):
    """`OPX login TWIN promote DIR FROM TO`: one repository, fast-forward only, through the session."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cgs-promote-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.root = self.dir / "tree"
        (self.root / ".cgitsync" / ".memory").mkdir(parents=True)
        self.remote = self.dir / "lib.git"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.url = "https://example.test/flipoyo/lib.git"
        self.repo = self.root / "lib"
        git(self.dir, "clone", "-q", str(self.remote), str(self.repo))
        git(self.repo, "config", f"url.file://{self.remote}.insteadOf", self.url)
        git(self.repo, "remote", "set-url", "origin", self.url)
        (self.repo / "a").write_text("a\n")
        git(self.repo, "add", "a")
        git(self.repo, "commit", "-qm", "a")
        git(self.repo, "push", "-q", "origin", "HEAD:main")
        git(self.repo, "checkout", "-qb", "dev")
        (self.repo / "b").write_text("b\n")
        git(self.repo, "add", "b")
        git(self.repo, "commit", "-qm", "b")
        git(self.repo, "push", "-q", "origin", "dev")
        env = {"ATCGS_KDF_PROFILE": "test", "ATCGS_OPX_PUB": base64.b64encode(OPX.pub).decode(),
               "ATCGS_UKEYS": str(self.dir / "ukeys"), "ATCGS_REGISTER": str(self.dir / "register")}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("CGSHOME", None)
        root = mock.patch.object(workspace_module, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)
        enrolled(self.dir / "register")
        desk = AccessDesk(Workspace(), FakePrompter(*OPX_LOGIN))
        desk.request_keys("OPX", self.dir / "req.json", [(self.url, "OPX")])
        desk.admit(AUTH, self.dir / "req.json")

    def promote(self, *args):
        return Login(Workspace(), FakePrompter(*OPX_LOGIN)).promote("OPX", "t", *args)["promote"]

    def test_a_fast_forward_is_pushed(self):
        dev = git(self.remote, "rev-parse", "dev")
        out = self.promote("lib", "dev", "main")
        self.assertEqual((out["pushed"], out["commits"], out["to"]), (True, 1, "main"))
        self.assertEqual(git(self.remote, "rev-parse", "main"), dev)
        self.assertEqual(git(self.repo, "branch", "--show-current"), "dev")  # the checkout did not move

    def test_the_local_target_branch_follows(self):
        self.promote("lib", "dev", "main")
        self.assertEqual(git(self.repo, "rev-parse", "main"), git(self.remote, "rev-parse", "dev"))

    def test_twice_is_already_up_to_date(self):
        self.promote("lib", "dev", "main")
        self.assertFalse(self.promote("lib", "dev", "main")["pushed"])

    def test_anything_but_a_fast_forward_is_refused_and_nothing_pushed(self):
        git(self.repo, "checkout", "-q", "main")
        (self.repo / "c").write_text("c\n")
        git(self.repo, "add", "c")
        git(self.repo, "commit", "-qm", "c")
        git(self.repo, "push", "-q", "origin", "main")
        before = git(self.remote, "rev-parse", "main")
        with self.assertRaises(ValueError):
            self.promote("lib", "dev", "main")
        self.assertEqual(git(self.remote, "rev-parse", "main"), before)

    def test_a_repository_outside_the_tree_or_ungranted_is_refused(self):
        with self.assertRaises(ValueError):
            self.promote("..", "dev", "main")
        git(self.repo, "remote", "set-url", "origin", "https://example.test/flipoyo/other.git")
        with self.assertRaises(AccessRefused):
            self.promote("lib", "dev", "main")


@NEEDS_SSH
class ReadGrantTests(unittest.TestCase):
    """A DEV session also loads the UID's USR grants: it reads a twin's gate, it never writes it."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cgs-reads-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.reg = enrolled(self.dir / "register", ALICE)
        self.keys = [SshKey.generate("github:flipoyo/MOLONARI-hardware", "DEV"), SshKey.generate("github:flipoyo/atCGS", "USR")]
        for key in self.keys:
            self.reg.grant(OPX, ALICE.uid, key.repo, key.role, key.public)
        self.ukey = UniversalKey.reseal(ALICE, None, self.keys)

    def session(self, layer):
        return Session(ALICE, self.reg, self.ukey, "MOLO-HRDW", layer)

    def test_a_dev_session_holds_its_dev_and_usr_keys(self):
        with self.session("DEV") as s:
            self.assertEqual({r: g.role for r, g in s.grants.items()},
                             {"github:flipoyo/MOLONARI-hardware": "DEV", "github:flipoyo/atCGS": "USR"})
            self.assertEqual(len(s.loaded()), 2)

    def test_a_usr_session_holds_only_usr_keys(self):
        with self.session("USR") as s:
            self.assertEqual(set(s.grants), {"github:flipoyo/atCGS"})

    def test_usr_grants_alone_do_not_open_a_dev_session(self):
        reg = enrolled(self.dir / "r2", BOB)
        key = SshKey.generate("github:flipoyo/atCGS", "USR")
        reg.grant(OPX, BOB.uid, key.repo, "USR", key.public)
        with self.assertRaises(AccessRefused), Session(BOB, reg, UniversalKey.reseal(BOB, None, [key]), "t", "DEV"):
            pass


if __name__ == "__main__":
    unittest.main()
