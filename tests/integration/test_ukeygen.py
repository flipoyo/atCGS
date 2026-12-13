"""UkeyRecovery: a lost UniversalKey is replaced (never recovered), the registers and GitHub follow; or a copy is taken back."""

import json
import shutil
import unittest
from pathlib import Path

from fakes import FakePrompter
from verbs_git_lab import URL, TreesLab, git
from verbs_lab import BOB, OPX, REPO

from atcgs.access import AccessDesk
from atcgs.credential import CredentialReport
from atcgs.github import GitHub
from atcgs.journal import Statement
from atcgs.register import Register
from atcgs.ukey import SshKey, UniversalKey, UniversalKeyError
from atcgs.ukeygen import UkeyRecovery


class UkeyRecoveryTests(TreesLab):
    def setUp(self):
        super().setUp()
        # the master workspace's memory is a git repository too, as in a real workspace
        memory = self.ws_root / ".cgitsync" / ".memory"
        remote = self.dir / "mastermem.git"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(remote))
        git(memory, "init", "-q", "-b", "main")
        git(memory, "config", f"url.file://{remote}.insteadOf", URL.format(".memory"))
        git(memory, "remote", "add", "origin", URL.format(".memory"))
        git(memory, "add", ".register")
        git(memory, "commit", "-qm", "owner")
        git(memory, "push", "-q", "origin", "HEAD:main")
        self.master_remote = remote
        self.trees_args = [self.ws_root, self.tree]
        self.old = self.install_old_deploy_keys()

    def install_old_deploy_keys(self):
        """GitHub holds the public halves of the keys the Owner is about to lose."""
        old = {}
        for path in (self.ws_root, self.tree):
            for repo, grant in Register(path / ".cgitsync" / ".memory" / ".register", OPX.pub).state().roles(OPX.uid).items():
                old[(repo, grant.role)] = grant.ssh
        for (repo, role), ssh in old.items():
            name = repo.split(":", 1)[1].replace("/", "__")
            with (self.gh_state / f"{name}.keys").open("a") as handle:
                handle.write(f"{ssh}\tatCGS {role} old\ttrue\n")
        return old

    def recovery(self, login="opx", answer=True):
        self.prompter = FakePrompter(login, f"{login} passphrase", (answer,))
        return UkeyRecovery(self.ws, self.prompter, GitHub()), self.prompter

    def generate(self, *, answer=True, login="opx", **kw):
        rec, _ = self.recovery(login, answer)
        me = self.prompter.identity("OPX")
        return rec.regenerate(me, trees=self.trees_args, **kw)

    def credentials(self):
        trees = [("master", self.ws_root), ("TEST-PROJ", self.tree)]
        return CredentialReport.collect(OPX, self.ukey.read_bytes() if self.ukey.exists() else None, trees, OPX.pub)

    def deploy_keys(self, repo):
        file = self.gh_state / (repo.split(":", 1)[1].replace("/", "__") + ".keys")
        return [line.split("\t")[0].split()[1] for line in file.read_text().splitlines()] if file.exists() else []

    def test_a_lost_ukey_is_regenerated_everywhere_with_one_password(self):
        self.ukey.unlink()
        self.assertFalse(self.credentials()["ok"])
        out = self.generate()
        self.assertTrue(out["applied"])
        report = self.credentials()
        self.assertTrue(report["ok"])
        self.assertEqual({r["verdict"] for r in report["rows"]}, {"ok"})
        self.assertEqual(len(UniversalKey.open(OPX, self.ukey.read_bytes())), 3)
        for (repo, role), ssh in self.old.items():
            self.assertNotIn(ssh.split()[1], self.deploy_keys(repo))
        self.assertIn("ukey regenerate", git(self.remotes["memory"], "log", "-1", "--format=%s", "main"))
        self.assertIn("ukey regenerate", git(self.master_remote, "log", "-1", "--format=%s", "main"))
        self.assertEqual([s["step"] for s in out["steps"]].count("old-deploy-key"), len(self.old))
        self.assertEqual(sorted(out), ["applied", "pinned", "plan", "steps", "uid", "ukey"])

    def test_a_second_run_has_nothing_to_do(self):
        self.ukey.unlink()
        self.generate()
        before = self.ukey.read_bytes()
        out = self.generate()
        self.assertEqual((out["applied"], out["reason"]), (False, "nothing to regenerate"))
        self.assertEqual(self.ukey.read_bytes(), before)

    def test_keys_the_ukey_still_has_are_kept_and_only_the_missing_one_is_made(self):
        keys = UniversalKey.open(OPX, self.ukey.read_bytes())
        kept = [k for k in keys if not k.repo.endswith(".memory")]
        self.ukey.write_bytes(UniversalKey.seal(OPX, kept))
        out = self.generate()
        self.assertEqual([s["detail"] for s in out["steps"] if s["step"] == "rekey"], [f"{REPO.format('.memory')} OPX"])
        now = {Statement.fingerprint(k.public) for k in UniversalKey.open(OPX, self.ukey.read_bytes())}
        self.assertTrue({Statement.fingerprint(k.public) for k in kept} <= now)
        self.assertTrue(self.credentials()["ok"])
        self.assertTrue(list(self.ukey.parent.glob("*.bak")))  # the previous UniversalKey is kept aside

    def test_a_repository_gone_from_github_gets_no_key(self):
        self.ukey.unlink()
        (self.gh_state / "gone-flipoyo__.memory").write_text("")
        out = self.generate()
        rows = {r["repo"]: r["action"] for r in out["plan"]}
        self.assertTrue(rows[REPO.format(".memory")].startswith("gone from GitHub"))
        self.assertEqual(len(UniversalKey.open(OPX, self.ukey.read_bytes())), 2)
        report = self.credentials()
        verdicts = {(r["repo"].rsplit("/", 1)[-1], r["role"]): r["verdict"] for r in report["rows"]}
        self.assertNotIn((".memory", "OPX"), verdicts)
        self.assertEqual(verdicts[("omniscience", "OPX")], "ok")
        self.assertTrue(report["ok"])
        self.assertEqual([s["step"] for s in out["steps"]].count("revoke"), 1)
        pushes = {s["tree"]: s["detail"] for s in out["steps"] if s["step"] == "push"}
        self.assertTrue(pushes[self.tree.name].startswith("failed"))  # no OPX grant is left there to push with

    def test_plan_declined_and_up_to_date_change_nothing(self):
        self.ukey.unlink()
        self.assertEqual(self.generate(plan_only=True)["reason"], "plan only")
        with self.assertLogs("atcgs", "WARNING"):
            self.assertEqual(self.generate(answer=False)["reason"], "declined")
        self.assertFalse(self.ukey.exists())
        self.assertEqual(sorted(len(self.deploy_keys(r)) for r in {r for r, _ in self.old}), [1, 2])  # untouched
        self.assertEqual(git(self.tree / ".cgitsync" / ".memory", "status", "--short"), "")

    def test_the_plan_is_shown_through_the_prompter_and_a_question_asked(self):
        self.ukey.unlink()
        self.generate()
        self.assertEqual(len(self.prompter.shown), 1)
        self.assertEqual(self.prompter.shown[0]["uid"], OPX.uid)
        self.assertEqual(len(self.prompter.questions), 1)

    def test_assume_yes_shows_and_asks_nothing(self):
        self.ukey.unlink()
        self.generate(assume_yes=True)
        self.assertEqual((self.prompter.shown, self.prompter.questions), ([], []))

    def test_a_ukey_this_login_cannot_open_is_never_overwritten(self):
        other = UniversalKey.seal(BOB, [SshKey.generate(REPO.format("x"), "DEV")])
        self.ukey.write_bytes(other)
        with self.assertRaises(UniversalKeyError):
            self.generate()
        self.assertEqual(self.ukey.read_bytes(), other)

    def test_adopt_takes_back_a_copy_you_still_have(self):
        safe = self.dir / "usb"
        safe.mkdir()
        shutil.copy(self.ukey, safe / "whatever.ukey")
        want = self.ukey.read_bytes()
        self.ukey.unlink()
        rec, _ = self.recovery()
        out = rec.adopt(OPX, safe)
        self.assertEqual((out["keys"], self.ukey.read_bytes()), (3, want))
        self.assertTrue(self.credentials()["ok"])

    def test_adopt_refuses_a_copy_that_does_not_open_and_changes_nothing(self):
        (self.dir / "usb").mkdir()
        (self.dir / "usb" / "b.ukey").write_bytes(UniversalKey.seal(BOB, []))
        before = self.ukey.read_bytes()
        rec, _ = self.recovery()
        with self.assertLogs("atcgs", "WARNING"), self.assertRaises(UniversalKeyError):
            rec.adopt(OPX, self.dir / "usb")
        self.assertEqual(self.ukey.read_bytes(), before)

    def test_anyone_else_gets_a_request_for_the_owner_who_re_grants_the_new_key(self):
        reg = Register(self.tree / ".cgitsync" / ".memory" / ".register", OPX.pub)
        reg.enrol(OPX, BOB.pub, BOB.sign(Statement.enrol(BOB.pub)))
        lost = SshKey.generate(REPO.format("lib"), "DEV")  # Bob's key was in the UniversalKey he lost
        reg.grant(OPX, BOB.uid, lost.repo, "DEV", lost.public)
        out_file = self.dir / "bob.json"
        rec, prompter = self.recovery("bob")
        out = rec.regenerate(prompter.identity("DEV"), trees=[self.tree], out=out_file)
        self.assertEqual([s["step"] for s in out["steps"]], ["ukey", "request"])
        self.assertEqual(reg.state().roles(BOB.uid)[lost.repo].ssh.split()[1], lost.public.split()[1])  # not changed yet
        doc = json.loads(out_file.read_text())
        self.assertEqual([k["repo"] for k in doc["keys"]], [REPO.format("lib")])
        project = self.ws.for_tree(self.tree)
        owner = AccessDesk(project, FakePrompter("opx", "opx passphrase"))
        owner.admit_doc(reg, OPX, doc, keys=doc["keys"])  # the Owner's `admit`
        now = reg.state().roles(BOB.uid)[lost.repo]
        self.assertEqual(now.ssh.split()[1], doc["keys"][0]["ssh"].split()[1])
        mine = UniversalKey.open(BOB, self.ws.universal_path(BOB.uid).read_bytes())
        self.assertEqual(Statement.fingerprint(mine[0].public), now.fingerprint)

    def test_the_output_and_the_log_hold_no_secret(self):
        self.ukey.unlink()
        with self.assertLogs("atcgs", "DEBUG") as logs:
            text = json.dumps(self.generate()) + "\n".join(logs.output)
        for secret in ("PRIVATE KEY", "opx passphrase", "BEGIN OPENSSH"):
            self.assertNotIn(secret, text)


class RekeyTests(unittest.TestCase):
    def test_a_rekey_is_one_revoke_and_one_grant_or_nothing(self):
        import tempfile

        from verbs_lab import enrolled
        directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, directory, True)
        reg = enrolled(directory, BOB)
        old, new = SshKey.generate(REPO.format("x"), "DEV"), SshKey.generate(REPO.format("x"), "DEV")
        reg.grant(OPX, BOB.uid, old.repo, "DEV", old.public)
        reg.rekey(OPX, BOB.uid, old.repo, "DEV", new.public)
        self.assertEqual(reg.state().roles(BOB.uid)[old.repo].fingerprint, Statement.fingerprint(new.public))
        self.assertEqual([e["op"] for e in reg.access.entries()], ["grant", "revoke", "grant"])
        before = reg.access.path.read_bytes()
        other = SshKey.generate(REPO.format("y"), "DEV")
        reg.grant(OPX, BOB.uid, other.repo, "DEV", other.public)
        before = reg.access.path.read_bytes()
        with self.assertRaises(ValueError):  # the key of another grant cannot be reused: nothing is written
            reg.rekey(OPX, BOB.uid, old.repo, "DEV", other.public)
        self.assertEqual(reg.access.path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
