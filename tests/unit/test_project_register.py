"""MolonariCgsMolo: a read-only atCGS serves the register of the project that mounts it (pure Python, no subprocess).

Identity is global (the master register publishes it to .omniscience, projects copy it); access is
local (each project's own grants). The master register is the one of the tree where atCGS is the root.
"""

import base64
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fakes import FakePrompter
from owner_support import ALICE, AUTH, BOB, OPX, enrolled

import atcgs.workspace as workspace_module
from atcgs.access import AccessDesk
from atcgs.frontier import Unauthorized
from atcgs.identity import Identity
from atcgs.journal import JournalError, Statement
from atcgs.login import Login
from atcgs.register import Register
from atcgs.session import AccessRefused
from atcgs.ukey import SshKey, UniversalKey
from atcgs.workspace import Workspace

OPX_LOGIN = ("opx", "opx passphrase")


class Project(unittest.TestCase):
    """<dir>/project is a MOLONARI-like tree holding a read-only atCGS at <dir>/project/.atcgs."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cgs-proj-"))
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
        self.workspace = Workspace()

    def desk(self, login=OPX_LOGIN, workspace=None):
        return AccessDesk(workspace or self.workspace, FakePrompter(*login))

    def master(self, *users) -> Register:
        reg = enrolled(self.dir / "master", *users)
        shutil.copy(reg.identity.path, self.published)
        return reg

    def project_register(self) -> Register:
        return self.workspace.register()


class ProjectRootTests(Project):
    def test_a_mounted_atcgs_serves_the_enclosing_project(self):
        self.assertEqual(self.workspace.project_root(), self.project)
        self.assertFalse(self.workspace.is_master())
        self.assertEqual(self.workspace.register().directory, self.project / ".cgitsync" / ".memory" / ".register")

    def test_an_atcgs_that_holds_the_tree_is_the_master(self):
        (self.atcgs / ".cgitsync").mkdir()
        self.assertEqual(self.workspace.project_root(), self.atcgs)
        self.assertTrue(self.workspace.is_master())

    def test_the_explicit_register_is_a_master(self):
        with mock.patch.dict(os.environ, {"ATCGS_REGISTER": str(self.dir / "r")}):
            self.assertTrue(Workspace().is_master())


class SyncTests(Project):
    def test_identities_are_copied_verbatim_and_once(self):
        self.master(ALICE)
        reg = self.project_register()
        self.assertEqual(self.workspace.sync_identities(reg), 2)
        self.assertEqual(reg.identity.path.read_bytes(), self.published.read_bytes())
        self.assertEqual(self.workspace.sync_identities(reg), 0)
        self.assertTrue(reg.state().is_active(ALICE.uid))

    def test_a_later_line_is_appended(self):
        master = self.master()
        reg = self.project_register()
        self.assertEqual(self.workspace.sync_identities(reg), 1)
        master.enrol(OPX, BOB.pub, BOB.sign(Statement.enrol(BOB.pub)))
        shutil.copy(master.identity.path, self.published)
        self.assertEqual(self.workspace.sync_identities(reg), 1)
        self.assertTrue(reg.state().is_active(BOB.uid))

    def test_a_revocation_reaches_the_project(self):
        master = self.master(ALICE)
        reg = self.project_register()
        self.workspace.sync_identities(reg)
        master.revoke_identity(OPX, ALICE.uid, "left")
        shutil.copy(master.identity.path, self.published)
        self.workspace.sync_identities(reg)
        self.assertFalse(reg.state().is_active(ALICE.uid))

    def test_a_tampered_published_copy_is_refused(self):
        self.master(ALICE)
        self.published.write_text(self.published.read_text().replace('"seq":2', '"seq":3'))
        with self.assertRaises(JournalError):
            self.workspace.sync_identities(self.project_register())

    def test_a_published_copy_signed_by_another_root_is_refused(self):
        enrolled_by_other = enrolled(self.dir / "other", ALICE)
        other = Identity.derive("other", "other passphrase", profile="test")
        self.assertNotEqual(other.pub, OPX.pub)
        Register(self.dir / "fake", other.pub).init(other)
        shutil.copy(self.dir / "fake" / "identity.jsonl", self.published)
        with self.assertRaises(JournalError):
            self.workspace.sync_identities(self.project_register())
        self.assertTrue(enrolled_by_other.state().is_active(ALICE.uid))

    def test_a_project_that_went_its_own_way_is_refused_not_merged(self):
        self.master()
        reg = self.project_register()
        enrolled(reg.directory, ALICE)  # a project-local enrol the published history never had
        enrolled(self.dir / "m2", BOB)
        shutil.copy(self.dir / "m2" / "identity.jsonl", self.published)
        with self.assertRaises(JournalError):
            self.workspace.sync_identities(reg)

    def test_the_master_has_nothing_to_copy(self):
        with mock.patch.dict(os.environ, {"ATCGS_REGISTER": str(self.dir / "r")}):
            self.assertEqual(Workspace().sync_identities(Register(self.dir / "r", OPX.pub)), 0)


class GateTests(Project):
    def request_doc(self, user, proof=True):
        key = SshKey.generate("github:flipoyo/MOLONARI1D", "DEV")
        path = self.dir / "req.json"
        path.write_text(json.dumps({
            "uid": user.uid, "pub": base64.b64encode(user.pub).decode(),
            "proof": base64.b64encode(user.sign(Statement.enrol(user.pub))).decode() if proof else "",
            "keys": [{"repo": key.repo, "role": "DEV", "ssh": key.public}]}))
        return path

    def test_a_project_register_never_revokes_an_identity_or_publishes(self):
        self.master(ALICE)
        with self.assertRaises(Unauthorized):
            self.desk().revoke(AUTH, ALICE.uid)
        with self.assertRaises(Unauthorized):
            self.desk().publish(AUTH)

    def test_admit_grants_a_known_identity_in_the_project_only(self):
        master = self.master(ALICE)
        out = self.desk().admit(AUTH, self.request_doc(ALICE, proof=False))
        self.assertEqual(out["granted"][0]["repo"], "github:flipoyo/MOLONARI1D")
        self.assertEqual(self.project_register().state().roles(ALICE.uid)["github:flipoyo/MOLONARI1D"].role, "DEV")
        self.assertEqual(master.access.entries(), [])  # the master register learned nothing

    def test_admit_refuses_an_identity_the_master_does_not_know(self):
        self.master()
        with self.assertRaises(Unauthorized):
            self.desk().admit(AUTH, self.request_doc(BOB))
        self.assertFalse(self.project_register().state().known(BOB.uid))

    def test_the_login_of_someone_else_is_refused_as_opx(self):
        self.master(ALICE)
        with self.assertRaises(Unauthorized):
            self.desk(("alice", "alice passphrase")).admit(AUTH, self.request_doc(ALICE))

    def test_login_refuses_another_tree_than_the_register_ruling(self):
        self.master(ALICE)
        elsewhere = self.dir / "elsewhere"
        elsewhere.mkdir()
        with mock.patch.dict(os.environ, {"CGSHOME": str(elsewhere)}), self.assertRaises(AccessRefused):
            Login(Workspace(), FakePrompter("alice", "alice passphrase")).login("DEV", "MOLONARI", ("status",))

    def test_login_accepts_cgshome_of_its_own_project(self):
        self.master(ALICE)
        with mock.patch.dict(os.environ, {"CGSHOME": str(self.project)}), self.assertRaises(AccessRefused) as caught:
            Login(Workspace(), FakePrompter("alice", "alice passphrase")).login("DEV", "MOLONARI", ("status",))
        self.assertIn("no UniversalKey", str(caught.exception))  # past the CGSHOME check


class EnrolTests(Project):
    """`OPX enrol REQUEST`: the identity only, in the master; the twin's register gets the grants."""

    def request(self, user, repo="github:flipoyo/MOLONARI-hardware"):
        key = SshKey.generate(repo, "DEV")
        path = self.dir / f"{user.uid[:8]}.json"
        path.write_text(json.dumps({
            "uid": user.uid, "pub": base64.b64encode(user.pub).decode(),
            "proof": base64.b64encode(user.sign(Statement.enrol(user.pub))).decode(),
            "keys": [{"repo": key.repo, "role": "DEV", "ssh": key.public}]}))
        return path

    def as_master(self, master):
        return mock.patch.dict(os.environ, {"ATCGS_REGISTER": str(master.directory)})

    def desk(self):
        return AccessDesk(Workspace(), FakePrompter(*OPX_LOGIN))

    def test_enrol_writes_the_identity_and_no_grant(self):
        master = enrolled(self.dir / "master")
        path = self.request(ALICE)
        with self.as_master(master):
            out = self.desk().enrol(AUTH, path)
        self.assertTrue(out["enrolled"])
        self.assertTrue(master.state().is_active(ALICE.uid))
        self.assertEqual(master.access.entries(), [])

    def test_then_the_twin_admits_the_grants_only(self):
        master = enrolled(self.dir / "master")
        path = self.request(ALICE)
        with self.as_master(master):
            self.desk().enrol(AUTH, path)
        shutil.copy(master.identity.path, self.published)  # what OPX publish does
        self.desk().admit(AUTH, path)
        twin = self.project_register().state()
        self.assertEqual(twin.roles(ALICE.uid)["github:flipoyo/MOLONARI-hardware"].role, "DEV")
        self.assertEqual(master.access.entries(), [])

    def test_enrol_twice_changes_nothing_and_a_twin_never_enrols(self):
        master = enrolled(self.dir / "master", ALICE)
        with self.as_master(master):
            self.assertFalse(self.desk().enrol(AUTH, self.request(ALICE))["enrolled"])
        with self.assertRaises(Unauthorized):
            self.desk().enrol(AUTH, self.request(BOB))


class RequestTests(Project):
    def test_request_keys_seals_new_keys_and_writes_the_request(self):
        out = self.dir / "r.json"
        done = AccessDesk(self.workspace, FakePrompter("bob", "bob passphrase")).request_keys(
            "DEV", out, [("github:flipoyo/lib", "DEV")])
        doc = json.loads(out.read_text())
        self.assertEqual((doc["uid"], len(doc["keys"]), done["uid"]), (BOB.uid, 1, BOB.uid))
        self.assertEqual(len(UniversalKey.open(BOB, self.workspace.universal_path(BOB.uid).read_bytes())), 1)
        self.assertNotIn("PRIVATE", out.read_text())

    def test_a_role_outside_the_vocabulary_is_refused(self):
        with self.assertRaises(ValueError):
            AccessDesk(self.workspace, FakePrompter("bob", "bob passphrase")).request_keys(
                "DEV", self.dir / "r.json", [("github:flipoyo/lib", "ROOT")])


if __name__ == "__main__":
    unittest.main()
