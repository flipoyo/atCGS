"""`OPX onboard`: enrol, publish, admit, deploy keys, push the registers (git and ssh-agent: integration).

A workspace (master register, .omniscience), one project tree (register in its .memory, .omniscience) and local
bare remotes standing for GitHub; GitHub itself is a FakeGitHub. The newcomers never type a password here: their
registration files are built from real keys and proofs.
"""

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
from owner_support import AUTH, BOB, CHLOE, GIT_ENV, OPX, enrolled, git

import atcgs.workspace as workspace_module
from atcgs.authorization import Authorization
from atcgs.frontier import Unauthorized
from atcgs.identity import Identity
from atcgs.journal import Statement
from atcgs.onboard import Onboarding
from atcgs.register import Register
from atcgs.registration import Intake, Registration
from atcgs.ukey import SshKey, UniversalKey
from atcgs.workspace import Workspace

TODAY = datetime.date(2026, 11, 6)
URL = "https://example.test/flipoyo/{}.git"  # the git remotes, mapped to local bare repositories
REPO = "github:flipoyo/{}"  # what the registers and the .cgs name
NAMES = {"lib": "lib", "atcgs": "atCGS", "memory": ".memory", "omniscience": "omniscience"}
OPX_LOGIN = ("opx", "opx passphrase")

CGS = """project = { name = "TEST-PROJ", default_branch = "CGS-MOLO", fallback_branch = "main" }
repos = [
    { repository = "%s", relative_path = "." },
    { repository = "%s", relative_path = ".atcgs", private = true },
    { repository = "%s", relative_path = ".cgitsync/.memory", private = true, writable = true },
    { repository = "%s", relative_path = ".omniscience", private = true },
]
""" % tuple(REPO.format(n) for n in NAMES.values())


class CountingPrompter(FakePrompter):
    """A FakePrompter that counts how many times a login and a password were asked."""

    asked = 0

    def identity(self, who, confirm=False):
        self.asked += 1
        return super().identity(who, confirm)


class Setup(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cgs-onboard-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.ws, self.inbox, self.intake = self.dir / "ws", self.dir / "registration", self.dir / "intake"
        self.trees = self.dir / "trees"
        for path in (self.ws / "examples", self.inbox, self.intake, self.trees / "TEST-PROJ-1"):
            path.mkdir(parents=True)
        (self.ws / "examples" / "test.cgs").write_text(CGS)
        self.remotes = {name: self.bare(name) for name in ("omniscience", "memory")}
        env = {"ATCGS_KDF_PROFILE": "test", "ATCGS_OPX_PUB": base64.b64encode(OPX.pub).decode(),
               "ATCGS_UKEYS": str(self.dir / "ukeys"), "ATCGS_TREES": str(self.trees), **GIT_ENV}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        for name in ("ATCGS_REGISTER", "ATCGS_PROJECT", "ATCGS_IDENTITIES", "CGSHOME"):
            os.environ.pop(name, None)
        root = mock.patch.object(workspace_module, "ROOT", self.ws)
        root.start()
        self.addCleanup(root.stop)
        self.workspace = Workspace()
        self.gh = FakeGitHub()
        self.master_tree()
        self.project_tree()

    def bare(self, name):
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

    def clone(self, name, where, branch="main"):
        git(self.dir, "clone", "-q", "-b", branch, str(self.remotes[name]), str(where))
        url = URL.format(NAMES[name])
        git(where, "config", f"url.file://{self.remotes[name]}.insteadOf", url)
        git(where, "remote", "set-url", "origin", url)

    def master_tree(self):
        (self.ws / ".cgitsync" / ".memory").mkdir(parents=True)
        self.clone("omniscience", self.ws / ".omniscience")
        self.master = enrolled(self.ws / ".cgitsync" / ".memory" / ".register")
        self.keys = {
            "master-omni": SshKey.generate(REPO.format("omniscience"), "OPX"),
            "memory": SshKey.generate(REPO.format(".memory"), "OPX"),
            "project-omni": SshKey.generate(REPO.format("omniscience"), "USR"),
        }
        ukey = self.workspace.universal_path(OPX.uid)
        ukey.parent.mkdir(parents=True)
        ukey.write_bytes(UniversalKey.reseal(OPX, None, list(self.keys.values())))
        key = self.keys["master-omni"]
        self.master.grant(OPX, OPX.uid, key.repo, "OPX", key.public)

    def project_tree(self):
        tree = self.tree = self.trees / "TEST-PROJ-1"
        (tree / ".atcgs" / "spec").mkdir(parents=True)
        (tree / ".atcgs" / "spec" / "contracts.toml").write_text(
            f'[identity]\nopx_pub = "{base64.b64encode(OPX.pub).decode()}"\n')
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

    def make_registration(self, user, name, ask, filename=None):
        pairs = Registration.asked_pairs(ask, self.ws / "examples")
        keys = [{"repo": repo, "role": role, "ssh": SshKey.generate(repo, role).public} for repo, role in pairs]
        path = self.inbox / (filename or f"{name.lower()}.toml")
        path.write_text(Registration.render(name, user.uid, user.pub, user.sign(Statement.enrol(user.pub)), ask, keys))
        return path

    def build_list(self, confirm=True):
        out = Intake(self.workspace).build(self.inbox, self.intake, self.ws / "examples", TODAY)
        path = Path(out["list"])
        if confirm:
            path.write_text(path.read_text().replace("confirmed    = false", "confirmed    = true"))
        return path

    def two_people(self):
        self.make_registration(BOB, "Bob", {"TEST-PROJ": "DEV"})
        self.make_registration(CHLOE, "Chloe", {"TEST-PROJ": "USR"})
        return self.build_list()

    def onboarding(self, prompter=None, gh=None):
        self.prompter = prompter or CountingPrompter(*OPX_LOGIN, confirms=(True,))
        return Onboarding(self.workspace, self.prompter, gh or self.gh)

    def run_onboard(self, list_path, plan_only=False, yes=True):
        return self.onboarding(CountingPrompter(*OPX_LOGIN, confirms=(yes,))).run(AUTH, list_path, plan_only=plan_only)


class OnboardTests(Setup):
    def test_plan_prints_everything_and_writes_nothing(self):
        path = self.two_people()
        before = (self.master.identity.path.read_bytes(), git(self.tree / ".cgitsync" / ".memory", "status", "--short"))
        onboarding = self.onboarding(CountingPrompter("nobody", "x"))
        plan = onboarding.run(AUTH, path, plan_only=True)
        self.assertEqual(self.prompter.asked, 0)  # a plan asks no password
        self.assertEqual({(r["person"], r["enrol"], r["grant"], r["github"]) for r in plan["plan"]},
                         {("Bob", "to do", "to do", "keys to add"), ("Chloe", "to do", "to do", "keys to add")})
        self.assertEqual(before, (self.master.identity.path.read_bytes(),
                                  git(self.tree / ".cgitsync" / ".memory", "status", "--short")))
        self.assertEqual(self.gh.entries(), [])

    def test_unconfirmed_changed_or_dirty_is_refused_and_nothing_is_done(self):
        self.make_registration(BOB, "Bob", {"TEST-PROJ": "DEV"})
        with self.assertRaisesRegex(ValueError, "no person is confirmed"):
            self.onboarding().run(AUTH, self.build_list(confirm=False), plan_only=True)
        path = self.two_people()
        self.make_registration(BOB, "Bob", {"TEST-PROJ": "DEV"})  # replaced after intake
        with self.assertRaisesRegex(ValueError, "changed since intake"):
            self.onboarding().run(AUTH, path, plan_only=True)
        path = self.two_people()
        (self.tree / ".cgitsync" / ".memory" / "stray.txt").write_text("mine")
        with self.assertRaisesRegex(ValueError, "outside .register"):
            self.onboarding().run(AUTH, path, plan_only=True)

    def test_a_plan_with_a_problem_is_shown_before_it_is_refused(self):
        path = self.two_people()
        onboarding = self.onboarding(gh=FakeGitHub(admin=False))
        with self.assertRaisesRegex(ValueError, "not an admin"):
            onboarding.run(AUTH, path)
        self.assertEqual(len(self.prompter.shown), 1)  # the plan, problems included
        self.assertTrue(self.prompter.shown[0]["problems"])
        self.assertEqual(self.prompter.questions, [])  # refused before the `y`

    def test_a_missing_tree_or_a_non_admin_is_refused(self):
        path = self.two_people()
        with self.assertRaisesRegex(ValueError, "not an admin"):
            self.onboarding(gh=FakeGitHub(admin=False)).run(AUTH, path, plan_only=True)
        shutil.rmtree(self.tree)
        with self.assertRaisesRegex(ValueError, "no installed tree"):
            self.onboarding().run(AUTH, path, plan_only=True)

    def test_a_logged_out_gh_is_a_problem_of_the_plan(self):
        path = self.two_people()
        with self.assertRaisesRegex(ValueError, "gh auth login"):
            self.onboarding(gh=FakeGitHub(logged_in=False)).run(AUTH, path, plan_only=True)

    def test_one_run_does_the_whole_routine_with_one_password(self):
        path = self.two_people()
        out = self.run_onboard(path)
        self.assertEqual(out["failed"], [])
        self.assertEqual(self.prompter.asked, 1)  # the OPX login and password, once
        self.assertEqual(len(self.prompter.shown), 1)  # the plan, before the `y`
        state = Register(self.ws / ".cgitsync" / ".memory" / ".register", OPX.pub).state()
        self.assertTrue(state.is_active(BOB.uid) and state.is_active(CHLOE.uid))
        self.assertIn(BOB.uid, git(self.remotes["omniscience"], "show", "CGS-MOLO:atcgs/identity.jsonl"))
        project = Register(self.tree / ".cgitsync" / ".memory" / ".register", OPX.pub).state()
        self.assertEqual({r.rsplit("/", 1)[-1]: g.role for r, g in project.roles(BOB.uid).items()},
                         {"lib": "DEV", "atCGS": "USR", ".memory": "DEV", "omniscience": "USR"})
        self.assertEqual({g.role for g in project.roles(CHLOE.uid).values()}, {"USR"})
        self.assertEqual(self.master.access.entries()[-1]["uid"], OPX.uid)  # the master learned no grant of theirs
        keys = self.gh.entries()
        self.assertEqual(len(keys), 8)
        self.assertEqual(sorted(t for _, t, _ in keys if t.startswith("atCGS USR")),
                         sorted(t for _, t, ro in keys if ro))  # read-only exactly for USR
        log = git(self.remotes["memory"], "log", "--format=%s", "main").splitlines()
        self.assertEqual(log[0], "atcgs onboard 2026-11-06: 2 person(s)")
        self.assertEqual(git(self.remotes["memory"], "show", "--stat", "--format=", "main").count("stray"), 0)
        self.assertEqual(sorted(p.name for p in (self.inbox / "done" / "2026-11-06").iterdir()), ["bob.toml", "chloe.toml"])
        self.assertEqual(list(self.inbox.glob("*.toml")), [])
        text = (self.intake / "2026-11-06-Bob.txt").read_text()
        self.assertIn("pixi run cgs DEV login TEST-PROJ fetch", text)
        self.assertIn("pixi run cgitsync bootstrap examples/test.cgs TEST-PROJ", text)
        self.assertTrue((self.intake / "2026-11-06-report.json").exists())

    def test_a_second_run_changes_nothing(self):
        path = self.two_people()
        self.run_onboard(path)
        for toml in (self.inbox / "done" / "2026-11-06").iterdir():
            shutil.copy(toml, self.inbox / toml.name)
        tip = git(self.remotes["memory"], "rev-parse", "main")
        keys = self.gh.entries()
        out = self.run_onboard(path)
        self.assertEqual({s["status"] for s in out["steps"] if s["step"] in ("enrol", "deploy-key", "push")}, {"skipped"})
        self.assertEqual(git(self.remotes["memory"], "rev-parse", "main"), tip)
        self.assertEqual(self.gh.entries(), keys)

    def test_a_failure_leaves_the_file_and_a_new_run_finishes(self):
        path = self.two_people()
        self.gh.fail_add = True
        out = self.run_onboard(path)
        self.assertEqual(len(out["failed"]), 2)
        self.assertEqual(sorted(p.name for p in self.inbox.glob("*.toml")), ["bob.toml", "chloe.toml"])
        self.gh.fail_add = False
        out = self.run_onboard(path)
        self.assertEqual(out["failed"], [])
        self.assertEqual(len(self.gh.entries()), 8)
        self.assertEqual(list(self.inbox.glob("*.toml")), [])

    def test_no_without_y_does_nothing(self):
        path = self.two_people()
        out = self.run_onboard(path, yes=False)
        self.assertFalse(out["applied"])
        self.assertFalse(Register(self.ws / ".cgitsync" / ".memory" / ".register", OPX.pub).state().known(BOB.uid))
        self.assertEqual(self.gh.entries(), [])

    def test_only_the_pinned_opx_runs_it(self):
        path = self.two_people()
        with self.assertRaises(Unauthorized):
            self.onboarding(CountingPrompter("bob", "bob passphrase")).run(AUTH, path)
        with self.assertRaises(Unauthorized):
            self.onboarding().run(Authorization(frozenset()), path)

    def test_the_run_leaves_the_environment_as_it_was(self):
        path = self.two_people()
        before = dict(os.environ)
        self.run_onboard(path)
        self.assertEqual(dict(os.environ), before)

    def test_the_output_the_report_and_the_logs_never_hold_a_secret(self):
        path = self.two_people()
        with self.assertLogs("atcgs", level=logging.DEBUG) as logs:
            logging.getLogger("atcgs").info("start")
            out = json.dumps(self.run_onboard(path))
        report = (self.intake / "2026-11-06-report.json").read_text()
        shown = json.dumps(self.prompter.shown, default=str)
        seed_b64 = base64.b64encode(Identity.derive(*OPX_LOGIN, profile="test")._seed).decode()
        for secret in ("opx passphrase", "bob passphrase", "PRIVATE KEY", seed_b64, "BEGIN OPENSSH"):
            self.assertNotIn(secret, out + report + shown + "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()
