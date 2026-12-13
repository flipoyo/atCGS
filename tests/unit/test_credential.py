"""CredentialReport: what atCGS knows of one identity, and whether it adds up (read only, no subprocess)."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from verbs_lab import BOB, OPX, REPO, VerbsLab, enrolled

from atcgs.credential import CredentialReport
from atcgs.journal import Statement
from atcgs.ukey import SshKey, UniversalKey


class CredentialTests(VerbsLab):
    def setUp(self):
        super().setUp()
        self.tree = self.dir / "TEST-PROJ-1"
        (self.tree / ".atcgs").mkdir(parents=True)
        self.keys = {
            "master-omni": SshKey.generate(REPO.format("omniscience"), "OPX"),
            "memory": SshKey.generate(REPO.format(".memory"), "OPX"),
            "project-omni": SshKey.generate(REPO.format("omniscience"), "USR"),
        }
        self.project_reg = enrolled(self.tree / ".cgitsync" / ".memory" / ".register")
        self.master.grant(OPX, OPX.uid, self.keys["master-omni"].repo, "OPX", self.keys["master-omni"].public)
        self.project_reg.grant(OPX, OPX.uid, self.keys["memory"].repo, "OPX", self.keys["memory"].public)
        self.project_reg.grant(OPX, OPX.uid, self.keys["project-omni"].repo, "USR", self.keys["project-omni"].public)
        self.ukey = UniversalKey.seal(OPX, list(self.keys.values()))

    def collect(self, ukey="owner", **kw):
        data = self.ukey if ukey == "owner" else ukey
        return CredentialReport.collect(OPX, data, [("master", self.root), ("TEST-PROJ", self.tree)], OPX.pub, **kw)

    @staticmethod
    def verdicts(report):
        return {(r["repo"].rsplit("/", 1)[-1], r["role"]): r["verdict"] for r in report["rows"]}

    def test_everything_in_order_is_ok(self):
        report = self.collect()
        self.assertTrue(report["ok"] and report["pinned"])
        self.assertEqual(self.verdicts(report), {("omniscience", "OPX"): "ok", (".memory", "OPX"): "ok",
                                                 ("omniscience", "USR"): "ok"})
        self.assertEqual((report["ukey"]["status"], report["ukey"]["keys"]), ("ok", 3))
        self.assertEqual([r["identity"] for r in report["registers"]], ["enrolled", "enrolled"])
        self.assertEqual(next(r for r in report["rows"] if r["role"] == "USR")["granted_in"], ["TEST-PROJ"])
        self.assertEqual(sorted(report), ["ok", "pinned", "registers", "rows", "uid", "ukey"])

    def test_a_missing_ukey_leaves_every_grant_without_a_key(self):
        report = self.collect(ukey=None)
        self.assertEqual(report["ukey"]["status"], "MISSING")
        self.assertEqual(set(self.verdicts(report).values()), {"no key"})
        self.assertFalse(report["ok"])
        self.assertIn("MISSING", CredentialReport.render(report))

    def test_another_login_does_not_open_the_ukey(self):
        other = UniversalKey.reseal(BOB, None, [SshKey.generate(REPO.format("x"), "DEV")])
        report = self.collect(ukey=other)
        self.assertTrue(report["ukey"]["status"].startswith("unreadable"))
        self.assertEqual(set(self.verdicts(report).values()), {"no key"})

    def test_a_key_that_was_never_admitted_is_an_orphan(self):
        ukey = UniversalKey.reseal(OPX, self.ukey, [SshKey.generate(REPO.format("lib"), "DEV")])
        report = self.collect(ukey=ukey)
        self.assertEqual(self.verdicts(report)[("lib", "DEV")], "not admitted")
        self.assertTrue(report["ok"])  # an orphan is reported, it does not fail the credentials

    def test_a_grant_whose_key_is_not_in_the_ukey_is_no_key(self):
        stranger = SshKey.generate(REPO.format("lib"), "DEV")  # granted, but never sealed in this UniversalKey
        self.project_reg.grant(OPX, OPX.uid, stranger.repo, "DEV", stranger.public)
        report = self.collect()
        self.assertEqual(self.verdicts(report)[("lib", "DEV")], "no key")
        self.assertFalse(report["ok"])

    def test_a_revoked_identity_is_reported_revoked(self):
        key = SshKey.generate(REPO.format("lib"), "DEV")
        self.project_reg.enrol(OPX, BOB.pub, BOB.sign(Statement.enrol(BOB.pub)))
        self.project_reg.grant(OPX, BOB.uid, key.repo, "DEV", key.public)
        ukey = UniversalKey.seal(BOB, [key])
        trees = [("TEST-PROJ", self.tree)]
        self.assertEqual(self.verdicts(CredentialReport.collect(BOB, ukey, trees, OPX.pub)), {("lib", "DEV"): "ok"})
        self.project_reg.revoke_identity(OPX, BOB.uid, "left")
        report = CredentialReport.collect(BOB, ukey, trees, OPX.pub)
        self.assertEqual(report["registers"][0]["identity"], "revoked")
        self.assertEqual(self.verdicts(report), {("lib", "DEV"): "revoked"})

    def test_an_identity_no_register_knows_has_no_grant_anywhere(self):
        report = CredentialReport.collect(BOB, None, [("TEST-PROJ", self.tree)], OPX.pub)
        self.assertEqual((report["registers"][0]["identity"], report["rows"]), ("unknown", []))

    def test_an_unreadable_register_is_an_error_in_its_row_not_a_crash(self):
        self.project_reg.identity.path.write_text("not json\n")
        report = CredentialReport.collect(OPX, self.ukey, [("broken", self.tree)], OPX.pub)
        self.assertEqual(report["registers"][0]["identity"], "unreadable")

    def test_github_refusal_is_a_verdict_of_its_own(self):
        report = self.collect(prober=lambda tree, identity, ukey: {("flipoyo/omniscience", "USR")})
        self.assertEqual(self.verdicts(report)[("omniscience", "USR")], "refused by GitHub")
        self.assertEqual(self.verdicts(report)[(".memory", "OPX")], "ok")

    def test_the_output_holds_no_secret_and_logs_none(self):
        with self.assertLogs("atcgs", "DEBUG") as logs:
            report = self.collect()
        text = json.dumps(report) + CredentialReport.render(report) + "\n".join(logs.output)
        for secret in ("PRIVATE KEY", "opx passphrase", "BEGIN OPENSSH"):
            self.assertNotIn(secret, text)

    def test_render_names_the_registers_and_the_verdicts(self):
        text = CredentialReport.render(self.collect())
        for word in ("pinned key", "3 key(s)", "master", "TEST-PROJ", "omniscience"):
            self.assertIn(word, text)
        empty = CredentialReport.render(CredentialReport.collect(OPX, None, [], OPX.pub))
        self.assertIn("no tree of atCGS", empty)


class DiscoverTests(unittest.TestCase):
    def test_discover_lists_the_master_before_the_projects(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        for name, master in (("cgs-1", True), ("PROJ-2", False)):
            (base / name / ".cgitsync" / ".memory" / ".register").mkdir(parents=True)
            if not master:
                (base / name / ".atcgs").mkdir()  # a project mounts atCGS read-only; the workspace does not
        self.assertEqual([label for label, _ in CredentialReport.discover(base)], ["master cgs-1", "PROJ"])

    def test_discover_follows_the_environment_it_is_given(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        (base / "w" / ".cgitsync" / ".memory" / ".register").mkdir(parents=True)
        self.assertEqual([p for _, p in CredentialReport.discover(env={"ATCGS_TREES": str(base)})], [base / "w"])


if __name__ == "__main__":
    unittest.main()
