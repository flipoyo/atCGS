"""AccessDesk: request, enrol, admit, revoke. A fake Prompter asks the passwords; no session, no subprocess."""

import json
import tomllib
import unittest
from pathlib import Path

from fakes import FakePrompter
from verbs_lab import ALICE, AUTH, BOB, OPX, REPO, VerbsLab, request_doc

from atcgs.access import AccessDesk
from atcgs.authorization import Authorization
from atcgs.frontier import Unauthorized
from atcgs.journal import JournalError
from atcgs.register import Register
from atcgs.ukey import UniversalKey
from atcgs.workspace import Workspace

CGS = """project = { name = "P", default_branch = "main", fallback_branch = "main" }
repos = [
    { repository = "github:flipoyo/lib", relative_path = "." },
    { repository = "github:flipoyo/atCGS", relative_path = ".atcgs" },
]
"""


def desk(lab: VerbsLab, login: str, workspace: Workspace | None = None, confirms=(True,)) -> tuple[AccessDesk, FakePrompter]:
    prompter = FakePrompter(login, f"{login} passphrase", confirms)
    return AccessDesk(workspace or lab.ws, prompter), prompter


class RequestTests(VerbsLab):
    def test_request_keys_seals_the_keys_and_writes_a_request_without_secrets(self):
        d, _ = desk(self, "alice")
        out = self.dir / "req.json"
        done = d.request_keys("DEV", out, [(REPO.format("demo"), "DEV")])
        self.assertEqual(sorted(done), ["keys", "request", "uid", "ukey"])
        self.assertEqual(done["uid"], ALICE.uid)
        doc = json.loads(out.read_text())
        self.assertEqual([k["repo"] for k in doc["keys"]], [REPO.format("demo")])
        for secret in ("alice passphrase", "PRIVATE KEY"):
            self.assertNotIn(secret, out.read_text())
        keys = UniversalKey.open(ALICE, Path(done["ukey"]).read_bytes())
        self.assertEqual([k.repo for k in keys], [REPO.format("demo")])
        self.assertEqual(done["keys"][0]["fingerprint"].startswith("SHA256:"), True)

    def test_a_second_request_adds_to_the_same_ukey(self):
        d, _ = desk(self, "alice")
        d.request_keys("DEV", self.dir / "a.json", [(REPO.format("one"), "DEV")])
        done = d.request_keys("DEV", self.dir / "b.json", [(REPO.format("two"), "USR")])
        self.assertEqual(len(UniversalKey.open(ALICE, Path(done["ukey"]).read_bytes())), 2)

    def test_a_bad_role_or_no_pair_is_refused_before_a_password_is_asked(self):
        d, prompter = desk(self, "alice")
        with self.assertRaisesRegex(ValueError, "a role is one of"):
            d.request_keys("DEV", self.dir / "r.json", [(REPO.format("x"), "ROOT")])
        with self.assertRaises(ValueError):
            d.request_keys("DEV", self.dir / "r.json", [])
        self.assertEqual(prompter.asked, [])
        self.assertFalse((self.dir / "r.json").exists())

    def test_the_password_is_asked_twice_through_the_prompter(self):
        d, prompter = desk(self, "alice")
        d.request_keys("USR", self.dir / "r.json", [(REPO.format("x"), "USR")])
        self.assertEqual(prompter.asked, ["USR"])

    def test_request_register_writes_a_toml_for_the_owner(self):
        (self.root / "examples" / "p.cgs").write_text(CGS)
        d, _ = desk(self, "alice")
        out = self.dir / "reg.toml"
        done = d.request_register("DEV", out, {"P": "DEV"}, "Alice")
        self.assertEqual(sorted(done), ["ask", "keys", "next", "registration", "uid", "ukey"])
        data = tomllib.loads(out.read_text())
        self.assertEqual((data["uid"], data["ask"]), (ALICE.uid, {"P": "DEV"}))
        self.assertEqual(sorted((k["repo"], k["role"]) for k in data["request"]["keys"]),
                         [("github:flipoyo/atCGS", "USR"), ("github:flipoyo/lib", "DEV")])
        self.assertNotIn("alice passphrase", out.read_text())

    def test_request_register_refuses_an_unknown_role_and_an_empty_ask(self):
        d, _ = desk(self, "alice")
        with self.assertRaises(ValueError):
            d.request_register("DEV", self.dir / "r.toml", {"P": "BOSS"})
        with self.assertRaises(ValueError):
            d.request_register("DEV", self.dir / "r.toml", {})


class OpxVerbsTests(VerbsLab):
    def test_full_cycle_admit_then_revoke(self):
        d, _ = desk(self, "alice")
        d.request_keys("DEV", self.dir / "req.json", [(REPO.format("demo"), "DEV")])
        opx, _ = desk(self, "opx")
        done = opx.admit(AUTH, self.dir / "req.json")
        self.assertEqual((done["uid"], done["granted"][0]["role"]), (ALICE.uid, "DEV"))
        state = Register(self.root / ".cgitsync" / ".memory" / ".register", OPX.pub).state()
        self.assertEqual(state.roles(ALICE.uid)[REPO.format("demo")].role, "DEV")
        self.assertEqual(opx.admit(AUTH, self.dir / "req.json")["granted"][0]["repo"], REPO.format("demo"))  # again: nothing new
        self.assertEqual(opx.revoke(AUTH, ALICE.uid), {"uid": ALICE.uid, "revoked": "identity"})
        self.assertFalse(self.ws.register().state().is_active(ALICE.uid))

    def test_revoke_of_one_grant_only(self):
        doc, _ = request_doc(ALICE, REPO.format("demo"))
        path = self.write("r.json", doc)
        opx, _ = desk(self, "opx")
        opx.admit(AUTH, path)
        self.assertEqual(opx.revoke(AUTH, ALICE.uid, REPO.format("demo"))["revoked"], REPO.format("demo"))
        self.assertTrue(self.ws.register().state().is_active(ALICE.uid))
        self.assertEqual(self.ws.register().state().roles(ALICE.uid), {})

    def test_admit_needs_the_pinned_opx_and_the_authorization(self):
        doc, _ = request_doc(ALICE, REPO.format("demo"))
        path = self.write("r.json", doc)
        bob, _ = desk(self, "bob")
        with self.assertRaises(Unauthorized):
            bob.admit(AUTH, path)
        opx, _ = desk(self, "opx")
        with self.assertRaises(Unauthorized):
            opx.admit(Authorization(), path)

    def test_a_regenerated_key_is_a_rekey_and_a_new_role_is_refused(self):
        opx, _ = desk(self, "opx")
        doc, _ = request_doc(ALICE, REPO.format("demo"))
        opx.admit(AUTH, self.write("a.json", doc))
        again, _ = request_doc(ALICE, REPO.format("demo"))
        done = opx.admit(AUTH, self.write("b.json", again))
        self.assertEqual(done["granted"][0]["fingerprint"], opx.workspace.register().state().roles(ALICE.uid)[REPO.format("demo")].fingerprint)
        other, _ = request_doc(ALICE, REPO.format("demo"), "USR")
        with self.assertRaisesRegex(JournalError, "already granted as DEV"):
            opx.admit(AUTH, self.write("c.json", other))

    def test_enrol_writes_the_identity_and_no_grant_and_twice_changes_nothing(self):
        doc, _ = request_doc(ALICE, REPO.format("demo"))
        path = self.write("r.json", doc)
        opx, _ = desk(self, "opx")
        self.assertTrue(opx.enrol(AUTH, path)["enrolled"])
        self.assertEqual(self.ws.register().state().roles(ALICE.uid), {})
        self.assertFalse(opx.enrol(AUTH, path)["enrolled"])

    def test_a_given_identity_is_not_asked_again(self):
        doc, _ = request_doc(ALICE, REPO.format("demo"))
        opx, prompter = desk(self, "opx")
        opx.enrol(AUTH, self.write("r.json", doc), who=OPX)
        self.assertEqual(prompter.asked, [])


class ProjectRegisterTests(VerbsLab):
    """A project register copies identities; it never enrols, revokes or publishes."""

    def setUp(self):
        super().setUp()
        project = self.dir / "project"
        (project / ".cgitsync" / ".memory").mkdir(parents=True)
        (project / ".atcgs").mkdir()
        self.published = self.dir / "published.jsonl"
        self.twin = Workspace({**self.env, "ATCGS_IDENTITIES": str(self.published)}, root=project / ".atcgs")

    def test_a_project_register_never_revokes_an_identity_or_publishes(self):
        d, _ = desk(self, "opx", self.twin)
        self.master.enrol(OPX, ALICE.pub, ALICE.sign(__import__("atcgs.journal", fromlist=["Statement"]).Statement.enrol(ALICE.pub)))
        self.published.write_bytes(self.master.identity.path.read_bytes())
        with self.assertRaisesRegex(Unauthorized, "master register"):
            d.revoke(AUTH, ALICE.uid)
        with self.assertRaisesRegex(Unauthorized, "master register"):
            d.publish(AUTH)
        with self.assertRaises(Unauthorized):
            d.enrol(AUTH, self.write("r.json", request_doc(ALICE, REPO.format("demo"))[0]))

    def test_admit_grants_a_known_identity_in_the_project_only(self):
        from atcgs.journal import Statement
        self.master.enrol(OPX, ALICE.pub, ALICE.sign(Statement.enrol(ALICE.pub)))
        self.published.write_bytes(self.master.identity.path.read_bytes())
        d, _ = desk(self, "opx", self.twin)
        doc, _ = request_doc(ALICE, REPO.format("demo"))
        done = d.admit(AUTH, self.write("r.json", doc))
        self.assertEqual(done["granted"][0]["role"], "DEV")
        self.assertEqual(self.twin.register().state().roles(ALICE.uid)[REPO.format("demo")].role, "DEV")
        self.assertFalse(self.master.state().roles(ALICE.uid))

    def test_admit_refuses_an_identity_the_master_does_not_know(self):
        self.published.write_bytes(self.master.identity.path.read_bytes())
        d, _ = desk(self, "opx", self.twin)
        doc, _ = request_doc(BOB, REPO.format("demo"))
        with self.assertRaisesRegex(Unauthorized, "master register"):
            d.admit(AUTH, self.write("r.json", doc))


class NoSecretTests(VerbsLab):
    def test_no_log_record_holds_a_login_a_password_or_a_key(self):
        d, _ = desk(self, "alice")
        with self.assertLogs("atcgs", "DEBUG") as logs:
            done = d.request_keys("DEV", self.dir / "req.json", [(REPO.format("demo"), "DEV")])
        text = "\n".join(logs.output) + json.dumps(done)
        for secret in ("alice passphrase", "PRIVATE KEY", "BEGIN OPENSSH"):
            self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
