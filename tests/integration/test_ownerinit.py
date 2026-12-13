"""FluidOPX: `OPX init` (a new machine, another machine, a project) and the append-only pin (git, ssh-agent: integration)."""

import base64
import datetime
import json
import logging
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_github import FakeGitHub
from fakes import FakePrompter
from owner_support import AUTH, GIT_ENV, OPX, git

import atcgs.workspace as workspace_module
from atcgs.authorization import Authorization
from atcgs.credential import CredentialReport
from atcgs.frontier import Unauthorized
from atcgs.identity import Identity
from atcgs.ownerinit import OwnerInit
from atcgs.pin import Pin
from atcgs.register import Register
from atcgs.ukey import UniversalKey
from atcgs.workspace import Workspace

OWNER = ("opx", "opx passphrase")
BOB_LOGIN = ("bob", "bob passphrase")
URL = "https://example.test/flipoyo/{}.git"
CGS = """project = { name = "cgs", default_branch = "HT-BETA" }
repos = [
    { repository = "github:flipoyo/atCGS", relative_path = "." },
    { repository = "github:flipoyo/omniscience", relative_path = ".omniscience" },
    { repository = "github:flipoyo/.memory", relative_path = ".cgitsync/.memory" },
]
"""
PROJ = """project = { name = "PROJ", default_branch = "CGS-MOLO" }
repos = [
    { repository = "github:flipoyo/lib", relative_path = "." },
    { repository = "github:flipoyo/atCGS", relative_path = ".atcgs" },
    { repository = "github:flipoyo/.memory", relative_path = ".cgitsync/.memory" },
    { repository = "github:flipoyo/omniscience", relative_path = ".omniscience" },
]
"""


class CountingPrompter(FakePrompter):
    """A FakePrompter that records each login asked and whether the password was typed twice."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.typed: list[bool] = []

    def identity(self, who, confirm=False):
        self.typed.append(confirm)
        return super().identity(who, confirm)


class PinTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_the_pin_is_appended_never_rewritten(self):
        pin = Pin(self.root)
        self.assertIsNone(pin.read())
        self.assertTrue(pin.append(OPX.pub, OPX.uid, datetime.date(2026, 11, 5)))
        first = (self.root / "spec" / "opx.toml").read_text()
        self.assertFalse(pin.append(OPX.pub, OPX.uid))  # the same key: nothing is written
        self.assertEqual((self.root / "spec" / "opx.toml").read_text(), first)
        other = bytes(range(32))
        self.assertTrue(pin.append(other, "f" * 64, datetime.date(2027, 1, 1)))
        text = (self.root / "spec" / "opx.toml").read_text()
        self.assertTrue(text.startswith(first))  # the older pin stays, byte for byte
        self.assertEqual((pin.read(), len(pin.history())), (other, 2))

    def test_the_legacy_pin_in_contracts_is_still_read_when_there_is_none(self):
        (self.root / "spec").mkdir()
        (self.root / "spec" / "contracts.toml").write_text(f'[identity]\nopx_pub = "{base64.b64encode(OPX.pub).decode()}"\n')
        pin = Pin(self.root)
        self.assertEqual(pin.read(), OPX.pub)
        pin.append(bytes(range(32)), "f" * 64)
        self.assertEqual(pin.read(), bytes(range(32)))  # spec/opx.toml wins

    def test_a_bad_key_is_refused(self):
        (self.root / "spec").mkdir()
        (self.root / "spec" / "opx.toml").write_text('[[pin]]\nopx_pub = "c2hvcnQ="\n')
        with self.assertRaises(ValueError):
            Pin(self.root).read()

    def test_the_real_pin_is_the_one_of_the_owner(self):
        pin = Pin(Path(__file__).resolve().parents[2])
        self.assertEqual(len(pin.history()), 1)
        self.assertEqual(len(pin.read()), 32)


class InitSetup(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cgs-init-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.remotes = {name: self.bare(name) for name in ("atCGS", ".memory", "omniscience", "lib-memory")}
        self.ws = self.dir / "trees" / "cgs-20261106"
        self.make_workspace()
        env = {"ATCGS_KDF_PROFILE": "test", "ATCGS_UKEYS": str(self.dir / "ukeys"), "ATCGS_TREES": str(self.dir / "trees"), **GIT_ENV}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        for name in ("ATCGS_OPX_PUB", "ATCGS_REGISTER", "ATCGS_PROJECT", "CGSHOME", "ATCGS_IDENTITIES"):
            os.environ.pop(name, None)
        root = mock.patch.object(workspace_module, "ROOT", self.ws)
        root.start()
        self.addCleanup(root.stop)
        self.workspace = Workspace()
        self.gh = FakeGitHub()
        self.ukey = self.workspace.universal_path(OPX.uid)

    def bare(self, name):
        remote = self.dir / f"{name}.git"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(remote))
        seed = self.dir / f"seed-{name}"
        git(self.dir, "clone", "-q", str(remote), str(seed))
        (seed / "README.md").write_text(name + "\n")
        if name == "atCGS":
            (seed / "spec").mkdir()
            (seed / "spec" / ".keep").write_text("")
            (seed / "examples").mkdir()
            (seed / ".config").mkdir()
            (seed / ".config" / "cgs-dev-beta.cgs").write_text(CGS)
            (seed / "examples" / "proj.cgs").write_text(PROJ)
        git(seed, "add", "-A")
        git(seed, "commit", "-qm", "init")
        git(seed, "push", "-q", "origin", "HEAD:main")
        git(seed, "push", "-q", "origin", "HEAD:CGS-MOLO")
        return remote

    def clone(self, name, where, branch="main", remote=None):
        remote = remote or self.remotes[name]
        git(self.dir, "clone", "-q", "-b", branch, str(remote), str(where))
        url = URL.format(name)
        git(where, "config", f"url.file://{remote}.insteadOf", url)
        git(where, "remote", "set-url", "origin", url)

    def make_workspace(self):
        self.ws.parent.mkdir(parents=True)
        self.clone("atCGS", self.ws)
        (self.ws / ".cgitsync").mkdir()
        self.clone(".memory", self.ws / ".cgitsync" / ".memory")
        self.clone("omniscience", self.ws / ".omniscience", branch="CGS-MOLO")

    def init(self, *, login=OWNER, confirms=(True,), gh=None, workspace=None):
        self.prompter = CountingPrompter(*login, confirms=confirms)
        return OwnerInit(workspace or self.workspace, self.prompter, gh or self.gh)

    def run_init(self, project=None, *, plan_only=False, **kwargs):
        return self.init(**kwargs).run(AUTH, project, plan_only=plan_only)

    def owner_register(self):
        return Register(self.ws / ".cgitsync" / ".memory" / ".register", OPX.pub)


class CaseNewTests(InitSetup):
    def test_a_new_machine_becomes_opx_in_one_run(self):
        out = self.run_init()
        self.assertEqual(out["case"], "new")
        self.assertEqual(Pin(self.ws).read(), OPX.pub)
        self.assertIn("pin the OPX key", git(self.remotes["atCGS"], "log", "-1", "--format=%s", "main"))
        self.assertIn("[[pin]]", git(self.remotes["atCGS"], "show", "main:spec/opx.toml"))
        state = self.owner_register().state()
        self.assertTrue(state.is_active(OPX.uid))
        self.assertEqual({r.rsplit("/", 1)[-1]: g.role for r, g in state.roles(OPX.uid).items()},
                         {"atCGS": "OPX", "omniscience": "OPX", ".memory": "OPX"})
        self.assertEqual(len(self.owner_register().identity.entries()), 1)
        self.assertEqual(len(UniversalKey.open(OPX, self.ukey.read_bytes())), 3)
        self.assertEqual(len(self.gh.entries()), 3)
        self.assertIn("atcgs init", git(self.remotes[".memory"], "log", "-1", "--format=%s", "main"))
        self.assertIn(OPX.uid, git(self.remotes["omniscience"], "show", "CGS-MOLO:atcgs/identity.jsonl"))
        self.assertTrue(CredentialReport.collect(OPX, self.ukey.read_bytes(), [("master", self.ws)], OPX.pub)["ok"])

    def test_the_plan_is_shown_before_the_y_and_the_password_is_asked_once(self):
        self.run_init()
        self.assertEqual(self.prompter.typed, [True])  # one login and password, typed twice because the key is new
        self.assertEqual(len(self.prompter.shown), 1)
        self.assertEqual(self.prompter.shown[0]["case"], "new")
        self.assertEqual(len(self.prompter.questions), 1)

    def test_a_second_run_changes_nothing_and_shows_the_credentials(self):
        self.run_init()

        def snapshot():
            return (self.ukey.read_bytes(), (self.ws / "spec" / "opx.toml").read_text(), self.gh.entries(),
                    self.owner_register().access.path.read_bytes())

        before = snapshot()
        out = self.run_init()
        self.assertEqual(out["case"], "ok")
        self.assertIn("ok", out["__text__"])
        self.assertEqual(before, snapshot())

    def test_another_login_is_refused_once_a_key_is_pinned(self):
        self.run_init()
        with self.assertRaisesRegex(Unauthorized, "there is one OPX"):
            self.run_init(login=BOB_LOGIN)

    def test_plan_and_a_declined_run_write_nothing(self):
        self.assertEqual(self.run_init(plan_only=True)["reason"], "plan only")
        self.assertEqual(self.run_init(confirms=(False,))["reason"], "declined")
        self.assertIsNone(Pin(self.ws).read())
        self.assertFalse(self.ukey.exists())
        self.assertEqual(self.gh.entries(), [])
        self.assertEqual(self.owner_register().identity.entries(), [])

    def test_the_authorization_is_needed(self):
        with self.assertRaisesRegex(Unauthorized, "ATCGS_AUTHORIZE=OPX pixi run cgs OPX"):
            OwnerInit(self.workspace, FakePrompter(), self.gh).run(Authorization(frozenset()))

    def test_a_register_of_another_owner_is_never_taken_over(self):
        other = Identity.derive("x", "x passphrase", profile="test")
        Register(self.ws / ".cgitsync" / ".memory" / ".register", other.pub).init(other)
        with self.assertRaises(Exception):
            self.run_init()
        self.assertEqual(self.gh.entries(), [])


class CaseAnotherMachineTests(InitSetup):
    def test_a_pinned_machine_with_no_ukey_rebuilds_it_instead_of_enrolling_again(self):
        self.run_init()
        self.ukey.unlink()
        out = self.run_init()
        self.assertEqual((out["case"], out["applied"]), ("rebuild", True))
        self.assertEqual(len(self.owner_register().identity.entries()), 1)  # the error of 2026-11-06 cannot happen
        self.assertTrue(CredentialReport.collect(OPX, self.ukey.read_bytes(), [("master", self.ws)], OPX.pub)["ok"])


class CaseProjectTests(InitSetup):
    def make_project(self):
        tree = self.dir / "trees" / "PROJ-20261106"
        (tree / ".cgitsync").mkdir(parents=True)
        (tree / ".atcgs").mkdir()
        self.clone(".memory", tree / ".cgitsync" / ".memory", remote=self.remotes["lib-memory"])
        self.clone("omniscience", tree / ".omniscience", branch="CGS-MOLO")
        return tree

    def test_a_project_costs_one_new_key_the_others_are_reused(self):
        self.run_init()
        tree = self.make_project()
        before = {(k.repo, k.role) for k in UniversalKey.open(OPX, self.ukey.read_bytes())}
        out = self.run_init("PROJ")
        self.assertEqual(out["case"], "project")
        ukey = {(k.repo, k.role) for k in UniversalKey.open(OPX, self.ukey.read_bytes())}
        self.assertEqual(ukey - before, {("github:flipoyo/lib", "OPX")})  # one new key
        self.assertTrue(before <= ukey)  # the others are the very same keys
        self.assertEqual(len(self.gh.entries()), 4)  # only lib was added to GitHub
        reg = Register(tree / ".cgitsync" / ".memory" / ".register", OPX.pub)
        self.assertEqual({r.rsplit("/", 1)[-1] for r in reg.state().roles(OPX.uid)}, {"lib", "atCGS", ".memory", "omniscience"})
        self.assertIn("atcgs init PROJ", git(self.remotes["lib-memory"], "log", "-1", "--format=%s", "main"))

    def test_a_project_needs_the_ukey_of_a_first_init(self):
        self.run_init()
        self.make_project()
        self.ukey.unlink()
        self.assertIn("no UniversalKey", " ".join(self.run_init("PROJ", plan_only=True)["problems"]))
        init = self.init()
        with self.assertRaisesRegex(ValueError, "1 problem"):
            init.run(AUTH, "PROJ")
        self.assertEqual(self.prompter.questions, [])  # refused before the `y` (TUTO 1 B3 run before A, 2026-11-08)
        self.assertEqual(len(self.prompter.shown), 1)  # the plan was shown, with its problem
        self.assertFalse(self.ukey.exists())


class GuardTests(InitSetup):
    def test_a_missing_or_logged_out_gh_is_a_problem_of_the_plan_not_a_traceback_after_the_y(self):
        # 2026-11-08: `OPX init` asked `y`, then raised `RuntimeError: gh is not on PATH`
        for gh, needle in ((FakeGitHub(installed=False), "not on PATH"), (FakeGitHub(logged_in=False), "gh auth login")):
            plan = self.run_init(plan_only=True, gh=gh)
            self.assertIn(needle, " ".join(plan["problems"]))
            with self.assertRaisesRegex(ValueError, "nothing was done"):
                self.run_init(gh=gh)
            self.assertEqual(self.prompter.questions, [])
            self.assertIsNone(Pin(self.ws).read())
            self.assertFalse(self.ukey.exists())

    def test_init_refuses_an_atcgs_behind_ht_beta(self):
        self.assertIsNone(OwnerInit.behind(self.ws))  # no HT-BETA on that remote: it cannot be told, so no refusal
        seed = self.dir / "seed-atCGS"
        git(seed, "checkout", "-q", "-b", "HT-BETA")
        (seed / "new.txt").write_text("a newer atCGS\n")
        git(seed, "add", "-A")
        git(seed, "commit", "-qm", "newer")
        git(seed, "push", "-q", "origin", "HT-BETA")
        self.assertEqual(OwnerInit.behind(self.ws), 1)
        with self.assertRaisesRegex(ValueError, "1 commit.*behind origin/HT-BETA.*git pull"):
            self.run_init()
        self.assertEqual(self.prompter.typed, [])  # refused before anything was asked or made
        self.assertFalse(self.ukey.exists())


class RetiredBranchTests(InitSetup):
    def test_a_workspace_on_a_retired_branch_is_never_the_master(self):
        memory = self.ws / ".cgitsync" / ".memory"
        self.assertIsNone(CredentialReport.retired_branch(self.ws))
        git(memory, "checkout", "-q", "-b", "ComplexGitSync_cgs_opx")
        self.assertEqual(CredentialReport.retired_branch(self.ws), "ComplexGitSync_cgs_opx")
        with self.assertRaisesRegex(ValueError, "retired branch.*installs a new workspace"):
            self.init().master_tree()  # this very workspace is the running atCGS
        with mock.patch.object(workspace_module, "ROOT", self.dir / "elsewhere"):
            self.assertIsNone(self.init(workspace=Workspace()).master_tree())  # found under ATCGS_TREES, but retired
        git(memory, "checkout", "-q", "main")
        git(memory, "checkout", "-q", "-b", "ComplexGitSync_cgs_CGS-ALPHA")  # the line before 1.14.0
        self.assertEqual(CredentialReport.retired_branch(self.ws), "ComplexGitSync_cgs_CGS-ALPHA")
        git(memory, "checkout", "-q", "main")
        git(memory, "checkout", "-q", "-b", "ComplexGitSync_cgs_HT-BETA")
        self.assertIsNone(CredentialReport.retired_branch(self.ws))

    def test_a_pinned_machine_with_only_a_retired_workspace_installs_a_new_one_and_leaves_the_old_alone(self):
        self.run_init()  # a first, valid workspace
        fresh = self.ws.parent / "cgs-20261107"
        template = self.dir / "template"
        shutil.copytree(self.ws, template, symlinks=True)  # what `cgitsync bootstrap` would clone
        memory = self.ws / ".cgitsync" / ".memory"
        git(memory, "checkout", "-q", "-b", "ComplexGitSync_cgs_opx")  # the old one is now a retired level tree
        old_register = (memory / ".register" / "access.jsonl").read_bytes()
        elsewhere = self.dir / "dev-checkout"
        (elsewhere / "spec").mkdir(parents=True)
        shutil.copy(self.ws / "spec" / "opx.toml", elsewhere / "spec" / "opx.toml")
        shutil.copytree(self.ws / "examples", elsewhere / "examples")
        shutil.copytree(self.ws / ".config", elsewhere / ".config")
        self.ukey.unlink()
        installed = []

        def fake_install(owner, cgs, name):
            installed.append((cgs.name, name))
            shutil.copytree(template, fresh, symlinks=True)
            return fresh

        with mock.patch.object(workspace_module, "ROOT", elsewhere), mock.patch.object(OwnerInit, "install", fake_install):
            out = self.run_init(workspace=Workspace())
        self.assertEqual((out["case"], installed), ("rebuild", [("cgs-dev-beta.cgs", "cgs")]))
        self.assertEqual(out["steps"][0]["step"], "install")
        self.assertEqual((memory / ".register" / "access.jsonl").read_bytes(), old_register)  # never rewritten
        self.assertEqual(len(UniversalKey.open(OPX, self.ukey.read_bytes())), 3)
        self.assertTrue(CredentialReport.collect(OPX, self.ukey.read_bytes(), [("master", fresh)], OPX.pub)["ok"])


class NoSecretTests(InitSetup):
    def test_the_output_the_plan_and_the_logs_hold_no_secret(self):
        with self.assertLogs("atcgs", level=logging.DEBUG) as logs:
            logging.getLogger("atcgs").info("start")
            out = json.dumps(self.run_init())
        seed_b64 = base64.b64encode(OPX._seed).decode()
        text = out + json.dumps(self.prompter.shown, default=str) + "\n".join(logs.output)
        for secret in ("PRIVATE KEY", "opx passphrase", "BEGIN OPENSSH", seed_b64):
            self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
