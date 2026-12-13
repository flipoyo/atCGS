"""Login, AccessDesk.publish and Login.promote: sessions (ssh-agent) and git over local bare remotes."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fakes import FakePrompter
from verbs_git_lab import git
from verbs_lab import ALICE, AUTH, OPX, REPO, VerbsLab, enrolled

from atcgs.access import AccessDesk
from atcgs.login import Login
from atcgs.session import AccessRefused
from atcgs.workspace import Workspace

HAS_AGENT = bool(shutil.which("git") and shutil.which("ssh-agent") and shutil.which("ssh-add"))


def opx_desk(ws):
    return AccessDesk(ws, FakePrompter("opx", "opx passphrase"))


@unittest.skipUnless(HAS_AGENT, "ssh-agent and ssh-add are needed")
class LoginTests(VerbsLab):
    def setUp(self):
        super().setUp()
        self.env["ATCGS_REGISTER"] = str(self.dir / "register")
        self.ws = Workspace(self.env, root=self.root)
        self.cwd = Path.cwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, self.cwd)
        enrolled(self.dir / "register")

    def request(self, login, layer, repo, role):
        desk = AccessDesk(self.ws, FakePrompter(login, f"{login} passphrase"))
        desk.request_keys(layer, self.dir / "req.json", [(repo, role)])

    def login(self, who, layer, *op):
        return Login(self.ws, FakePrompter(who, f"{who} passphrase")).login(layer, "demo", op)

    def test_full_cycle(self):
        self.request("alice", "DEV", REPO.format("demo"), "DEV")
        opx_desk(self.ws).admit(AUTH, self.dir / "req.json")
        out = self.login("alice", "DEV")
        self.assertEqual((out["code"], out["agent_keys"], out["closed"]), ("1000", 1, True))
        self.assertTrue((self.dir / "demo.cgs").exists())
        (self.dir / "demo.cgs").unlink()
        out = self.login("alice", "DEV", "status")
        self.assertIsNone(out["cgs"])
        self.assertFalse((self.dir / "demo.cgs").exists())
        self.assertIn("cgitsync", out)
        with self.assertRaisesRegex(AccessRefused, "no USR grant"):
            self.login("alice", "USR")
        opx_desk(self.ws).revoke(AUTH, ALICE.uid)
        with self.assertRaises(AccessRefused) as caught:
            self.login("alice", "DEV")
        self.assertNotIn("alice passphrase", str(caught.exception))

    def test_a_login_operation_outside_the_level_is_refused_before_a_password(self):
        prompter = FakePrompter("alice", "alice passphrase")
        with self.assertRaisesRegex(ValueError, "DEV may not run 'tag'"):
            Login(self.ws, prompter).login("DEV", "demo", ("tag",))
        self.assertEqual(prompter.asked, [])
        with self.assertRaises(ValueError):
            Login(self.ws, prompter).login("PUB", "demo")

    def test_a_bare_bootstrap_needs_a_file(self):
        self.request("opx", "OPX", REPO.format("demo"), "OPX")
        opx_desk(self.ws).admit(AUTH, self.dir / "req.json")
        with self.assertRaisesRegex(ValueError, "bare bootstrap"):
            self.login("opx", "OPX", "bootstrap")

    def test_no_ukey_is_refused(self):
        with self.assertRaisesRegex(AccessRefused, "no UniversalKey"):
            self.login("alice", "DEV")

    def test_cgshome_of_another_project_is_refused(self):
        ws = Workspace({**self.env, "CGSHOME": str(self.dir / "elsewhere")}, root=self.root)
        with self.assertRaisesRegex(AccessRefused, "CGSHOME"):
            Login(ws, FakePrompter("alice", "alice passphrase")).login("DEV", "demo")

    def test_a_bare_login_never_writes_into_atcgs_itself(self):
        self.request("alice", "DEV", REPO.format("demo"), "DEV")
        opx_desk(self.ws).admit(AUTH, self.dir / "req.json")
        ws = Workspace({**self.env, "INIT_CWD": str(self.root)}, root=self.root)
        with self.assertRaisesRegex(ValueError, "another directory"):
            Login(ws, FakePrompter("alice", "alice passphrase")).login("DEV", "demo")

    def test_tests_before_push_is_skipped_unless_atcgs_is_the_root(self):
        login = Login(self.ws, FakePrompter())
        with mock.patch("subprocess.run") as run:
            login.tests_before_push(self.root)  # no tests/ folder
            login.tests_before_push(self.dir)  # not the root
            self.assertFalse(run.called)
            (self.root / "tests").mkdir()
            run.return_value = mock.Mock(returncode=1, stdout="boom", stderr="")
            with self.assertRaisesRegex(ValueError, "push refused"):
                login.tests_before_push(self.root)
            skip = Login(Workspace({**self.env, "ATCGS_SKIP_TESTS": "1"}, root=self.root), FakePrompter())
            skip.tests_before_push(self.root)
            self.assertEqual(run.call_count, 1)


@unittest.skipUnless(HAS_AGENT, "needs git and ssh-agent")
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
        patch = mock.patch.dict(os.environ, {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                                             "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
                                             "ATCGS_KDF_PROFILE": "test"})
        patch.start()
        self.addCleanup(patch.stop)
        import base64
        self.ws = Workspace({**os.environ, "ATCGS_OPX_PUB": base64.b64encode(OPX.pub).decode(),
                             "ATCGS_UKEYS": str(self.dir / "ukeys"), "ATCGS_REGISTER": str(self.dir / "register")},
                            root=self.root)
        self.reg = enrolled(self.dir / "register")
        AccessDesk(self.ws, FakePrompter("opx", "opx passphrase")).request_keys("OPX", self.dir / "req.json", [(self.url, "OPX")])
        opx_desk(self.ws).admit(AUTH, self.dir / "req.json")

    def publish(self):
        return opx_desk(self.ws).publish(AUTH)

    def test_publish_writes_branch_cgs_molo_and_leaves_the_checkout_alone(self):
        before = git(self.root / ".omniscience", "rev-parse", "--abbrev-ref", "HEAD")
        out = self.publish()
        self.assertEqual((out["published"], out["branch"]), (True, "CGS-MOLO"))
        shown = git(self.remote, "show", "CGS-MOLO:atcgs/identity.jsonl")
        self.assertEqual(shown + "\n", self.reg.identity.path.read_text())
        self.assertEqual(git(self.remote, "show", "CGS-MOLO:atcgs/identity.head"), out["head"])
        self.assertEqual(git(self.root / ".omniscience", "rev-parse", "--abbrev-ref", "HEAD"), before)
        self.assertEqual(git(self.root / ".omniscience", "status", "--short"), "")
        self.assertEqual(git(self.root / ".omniscience", "worktree", "list").count("\n"), 0)

    def test_publishing_twice_changes_nothing_and_a_new_identity_is_a_new_commit(self):
        self.publish()
        tip = git(self.remote, "rev-parse", "CGS-MOLO")
        self.assertFalse(self.publish()["published"])
        self.assertEqual(git(self.remote, "rev-parse", "CGS-MOLO"), tip)
        from atcgs.journal import Statement
        self.reg.enrol(OPX, ALICE.pub, ALICE.sign(Statement.enrol(ALICE.pub)))
        self.assertEqual(self.publish()["lines"], 2)
        self.assertEqual(git(self.remote, "rev-parse", "CGS-MOLO~1"), tip)
        files = git(self.remote, "ls-tree", "-r", "--name-only", "CGS-MOLO").split()
        self.assertEqual(sorted(files), ["README.md", "atcgs/identity.head", "atcgs/identity.jsonl"])

    def test_an_opx_without_a_grant_on_omniscience_is_refused(self):
        other = self.dir / "other.git"
        git(self.dir, "clone", "-q", "--bare", str(self.remote), str(other))
        git(self.root / ".omniscience", "remote", "set-url", "origin", "https://example.test/flipoyo/other.git")
        git(self.root / ".omniscience", "config", f"url.file://{other}.insteadOf", "https://example.test/flipoyo/other.git")
        with self.assertRaises(AccessRefused):
            self.publish()


@unittest.skipUnless(HAS_AGENT, "needs git and ssh-agent")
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
        import base64
        patch = mock.patch.dict(os.environ, {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                                             "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
                                             "ATCGS_KDF_PROFILE": "test"})
        patch.start()
        self.addCleanup(patch.stop)
        env = {k: v for k, v in os.environ.items() if k != "CGSHOME"}
        self.ws = Workspace({**env, "ATCGS_OPX_PUB": base64.b64encode(OPX.pub).decode(),
                             "ATCGS_UKEYS": str(self.dir / "ukeys"), "ATCGS_REGISTER": str(self.dir / "register")},
                            root=self.root)
        enrolled(self.dir / "register")
        AccessDesk(self.ws, FakePrompter("opx", "opx passphrase")).request_keys("OPX", self.dir / "req.json", [(self.url, "OPX")])
        opx_desk(self.ws).admit(AUTH, self.dir / "req.json")

    def promote(self, *args):
        return Login(self.ws, FakePrompter("opx", "opx passphrase")).login("OPX", "t", ("promote", *args))

    def test_a_fast_forward_is_pushed(self):
        dev = git(self.remote, "rev-parse", "dev")
        out = self.promote("lib", "dev", "main")["promote"]
        self.assertEqual((out["pushed"], out["commits"], out["to"]), (True, 1, "main"))
        self.assertEqual(git(self.remote, "rev-parse", "main"), dev)
        self.assertEqual(git(self.repo, "branch", "--show-current"), "dev")  # the checkout did not move
        self.assertEqual(git(self.repo, "rev-parse", "main"), dev)  # the local target branch follows

    def test_twice_is_already_up_to_date_and_promote_has_the_login_keys(self):
        self.promote("lib", "dev", "main")
        out = Login(self.ws, FakePrompter("opx", "opx passphrase")).promote("OPX", "t", "lib", "dev", "main")
        self.assertFalse(out["promote"]["pushed"])
        self.assertEqual((out["layer"], out["closed"], out["cgs"]), ("OPX", True, None))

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

    def test_a_repository_outside_the_tree_or_ungranted_is_refused_and_arity_is_checked(self):
        with self.assertRaises(ValueError):
            self.promote("..", "dev", "main")
        with self.assertRaisesRegex(ValueError, "DIR FROM TO"):
            self.promote("lib", "dev")
        git(self.repo, "remote", "set-url", "origin", "https://example.test/flipoyo/other.git")
        with self.assertRaises(AccessRefused):
            self.promote("lib", "dev", "main")

    def test_only_opx_may_promote(self):
        for layer in ("DEV", "USR"):
            with self.assertRaises(ValueError):
                Login(self.ws, FakePrompter()).login(layer, "t", ("promote", "lib", "dev", "main"))



if __name__ == "__main__":
    unittest.main()
