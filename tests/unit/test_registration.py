"""Registration files and `OPX intake`: pure Python, no subprocess (the newcomers never type a password here)."""

import base64
import datetime
import os
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from fakes import FakePrompter

import atcgs.workspace as workspace_module
from atcgs.access import AccessDesk
from atcgs.identity import Identity
from atcgs.journal import Statement
from atcgs.registration import Intake, Registration, RegistrationError
from atcgs.session import Session
from atcgs.ukey import SshKey
from atcgs.workspace import Workspace

BOB = Identity.derive("bob", "bob passphrase", profile="test")
CHLOE = Identity.derive("chloe", "chloe passphrase", profile="test")
TODAY = datetime.date(2026, 11, 6)
REPO = "github:flipoyo/{}"
NAMES = ("lib", "atCGS", ".memory", "omniscience")
CGS = """project = { name = "TEST-PROJ", default_branch = "CGS-MOLO", fallback_branch = "main" }
repos = [
    { repository = "%s", relative_path = "." },
    { repository = "%s", relative_path = ".atcgs", private = true },
    { repository = "%s", relative_path = ".cgitsync/.memory", private = true, writable = true },
    { repository = "%s", relative_path = ".omniscience", private = true },
]
""" % tuple(REPO.format(n) for n in NAMES)


class Setup(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cgs-reg-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.ws, self.inbox, self.intake = self.dir / "ws", self.dir / "registration", self.dir / "intake"
        for path in (self.ws / "examples", self.inbox, self.intake):
            path.mkdir(parents=True)
        (self.ws / "examples" / "test.cgs").write_text(CGS)
        env = {"ATCGS_KDF_PROFILE": "test", "ATCGS_UKEYS": str(self.dir / "ukeys")}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        root = mock.patch.object(workspace_module, "ROOT", self.ws)
        root.start()
        self.addCleanup(root.stop)
        self.workspace = Workspace()
        self.examples = self.ws / "examples"

    def make_registration(self, user, name, ask, keep=None, filename=None):
        pairs = Registration.asked_pairs(ask, self.examples)
        keys = [{"repo": repo, "role": role, "ssh": SshKey.generate(repo, role).public} for repo, role in pairs]
        if keep is not None:
            keys = keys[:keep]
        path = self.inbox / (filename or f"{name.lower()}.toml")
        path.write_text(Registration.render(name, user.uid, user.pub, user.sign(Statement.enrol(user.pub)), ask, keys))
        return path

    def build_list(self, confirm=True):
        out = Intake(self.workspace).build(self.inbox, self.intake, self.examples, TODAY)
        path = Path(out["list"])
        if confirm:
            path.write_text(path.read_text().replace("confirmed    = false", "confirmed    = true"))
        return path


class RegistrationFileTests(Setup):
    def test_the_template_gives_the_role_to_every_repository_but_the_gate_and_the_identities(self):
        got = Registration.template("TEST-PROJ", "DEV", self.examples)
        self.assertEqual({(Session.repo_path(r), ro) for r, ro in got},
                         {("flipoyo/lib", "DEV"), ("flipoyo/atcgs", "USR"), ("flipoyo/.memory", "DEV"),
                          ("flipoyo/omniscience", "USR")})

    def test_an_unknown_role_or_project_is_refused(self):
        with self.assertRaises(RegistrationError):
            Registration.template("TEST-PROJ", "ROOT", self.examples)
        with self.assertRaises(RegistrationError):
            Registration.project_file("NOPE", self.examples)

    def test_request_register_writes_a_file_the_reader_accepts(self):
        out = self.dir / "bob.toml"
        prompter = FakePrompter("bob", "bob passphrase")
        done = AccessDesk(self.workspace, prompter).request_register("DEV", out, {"TEST-PROJ": "DEV"}, "Bob")
        reg = Registration.read(out)
        self.assertEqual((reg.uid, reg.name, reg.ask), (BOB.uid, "Bob", {"TEST-PROJ": "DEV"}))
        self.assertEqual(len(reg.keys), 4)
        self.assertEqual(done["uid"], BOB.uid)
        reg.check_asked(self.examples)
        self.assertTrue(self.workspace.universal_path(BOB.uid).exists())

    def test_a_tampered_registration_is_refused(self):
        path = self.make_registration(BOB, "Bob", {"TEST-PROJ": "DEV"})
        other = base64.b64encode(Identity.derive("x", "x passphrase", profile="test").pub).decode()
        pub = base64.b64encode(BOB.pub).decode()
        path.write_text(path.read_text().replace(pub, other))
        with self.assertRaises(RegistrationError):
            Registration.read(path)
        path.write_text("format = 'atcgs-registration/1'\n")
        with self.assertRaises(RegistrationError):
            Registration.read(path)

    def test_a_missing_or_extra_key_is_refused(self):
        path = self.make_registration(BOB, "Bob", {"TEST-PROJ": "DEV"}, keep=2)
        with self.assertRaisesRegex(RegistrationError, "no key for"):
            Registration.read(path).check_asked(self.examples)
        wide = Registration.read(self.make_registration(CHLOE, "Chloe", {"TEST-PROJ": "USR"}))
        with self.assertRaisesRegex(RegistrationError, "no key for"):
            wide.check({"TEST-PROJ": "DEV"}, self.examples)

    def test_the_example_and_the_tutorial_show_the_same_format_as_request_writes(self):
        written = tomllib.loads(Registration.render(
            "Bob", BOB.uid, BOB.pub, BOB.sign(Statement.enrol(BOB.pub)), {"TEST-PROJ": "DEV"},
            [{"repo": REPO.format("lib"), "role": "DEV", "ssh": SshKey.generate(REPO.format("lib"), "DEV").public}]))
        root = Path(__file__).resolve().parents[2]
        example = tomllib.loads((root / "examples" / "registration.toml").read_text())

        def shape(data):
            return {k: ("any" if k == "ask" else shape(v)) if isinstance(v, dict) else type(v).__name__
                    for k, v in data.items()}

        self.assertEqual(shape(example), shape(written))
        self.assertEqual(set(example["request"]["keys"][0]), {"repo", "role", "ssh"})


class IntakeTests(Setup):
    def test_good_files_make_the_list_and_the_bad_ones_are_reported(self):
        self.make_registration(BOB, "Bob", {"TEST-PROJ": "DEV"})
        self.make_registration(CHLOE, "Short", {"TEST-PROJ": "USR"}, keep=2, filename="short.toml")
        (self.inbox / "junk.toml").write_text("not = [toml")
        out = Intake(self.workspace).build(self.inbox, self.intake, self.examples, TODAY)
        self.assertEqual((out["persons"], out["confirmed"], len(out["problems"])), (1, 0, 2))
        listed = Intake.read_list(Path(out["list"]))
        person = listed["person"][0]
        self.assertEqual((person["uid"], person["confirmed"], person["grant"]), (BOB.uid, False, {"TEST-PROJ": "DEV"}))
        self.assertEqual(listed["date"], TODAY)

    def test_intake_again_keeps_a_confirmation_only_for_an_unchanged_file(self):
        self.make_registration(BOB, "Bob", {"TEST-PROJ": "DEV"})
        path = self.build_list()
        intake = Intake(self.workspace)
        again = intake.build(self.inbox, self.intake, self.examples, TODAY)
        self.assertEqual((again["confirmed"], Path(again["list"])), (1, path))
        self.make_registration(BOB, "Bob", {"TEST-PROJ": "DEV"})  # a new file, new keys
        self.assertEqual(intake.build(self.inbox, self.intake, self.examples, TODAY)["confirmed"], 0)

    def test_run_takes_its_places_from_the_environment_and_the_argument(self):
        self.make_registration(BOB, "Bob", {"TEST-PROJ": "DEV"})
        with mock.patch.dict(os.environ, {"ATCGS_REGISTRATION": str(self.inbox), "ATCGS_INTAKE": str(self.intake)}):
            out = Intake(self.workspace).run()
        self.assertEqual(Path(out["list"]).parent, self.intake)
        self.assertEqual(out["persons"], 1)
        other = self.dir / "other"
        other.mkdir()
        with mock.patch.dict(os.environ, {"ATCGS_INTAKE": str(self.intake)}):
            self.assertEqual(Intake(self.workspace).run(other)["persons"], 0)

    def test_a_list_with_a_person_missing_a_field_is_refused(self):
        path = self.intake / "bad.toml"
        path.write_text('[[person]]\nname = "x"\n')
        with self.assertRaisesRegex(RegistrationError, "has no"):
            Intake.read_list(path)


if __name__ == "__main__":
    unittest.main()
