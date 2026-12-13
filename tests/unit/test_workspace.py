"""Workspace: the project, the register, the published identities, the UniversalKey place, private writes."""

import base64
import os
import stat
import unittest
from pathlib import Path
from unittest import mock

from verbs_lab import ALICE, BOB, OPX, VerbsLab, enrolled

from atcgs.journal import JournalError, Statement
from atcgs.pin import Pin
from atcgs.workspace import ROOT, Workspace


class ProjectTests(VerbsLab):
    def mounted(self) -> Workspace:
        """atCGS read-only inside another project's tree: <dir>/project/.atcgs."""
        project = self.dir / "project"
        (project / ".cgitsync" / ".memory").mkdir(parents=True)
        (project / ".atcgs").mkdir()
        self.published = self.dir / "published.jsonl"
        return Workspace({**self.env, "ATCGS_IDENTITIES": str(self.published)}, root=project / ".atcgs")

    def test_a_mounted_atcgs_serves_the_enclosing_project(self):
        ws = self.mounted()
        self.assertEqual(ws.project_root(), self.dir / "project")
        self.assertFalse(ws.is_master())
        self.assertEqual(ws.register().directory, self.dir / "project" / ".cgitsync" / ".memory" / ".register")

    def test_an_atcgs_that_holds_the_tree_is_the_master(self):
        self.assertEqual(self.ws.project_root(), self.root)
        self.assertTrue(self.ws.is_master())

    def test_the_explicit_register_is_a_master(self):
        ws = self.mounted()
        forced = Workspace({**ws.env, "ATCGS_REGISTER": str(self.dir / "r")}, root=ws.root)
        self.assertTrue(forced.is_master())

    def test_no_memory_mount_and_no_register_is_refused(self):
        with self.assertRaisesRegex(ValueError, "no .cgitsync/.memory mount"):
            Workspace(self.env, root=self.dir / "empty").register()

    def test_for_tree_acts_as_that_tree_and_none_as_the_workspace(self):
        other = self.ws.for_tree(self.dir / "project")
        self.assertEqual(other.project_root(), self.dir / "project")
        self.assertEqual(other.env["CGSHOME"], str(self.dir / "project"))
        self.assertEqual(other.for_tree(None).project_root(), self.root)
        self.assertNotIn("CGSHOME", other.for_tree(None).env)
        self.assertEqual(self.ws.root, other.root)


class PinTests(VerbsLab):
    def test_the_environment_overrides_the_pin(self):
        self.assertEqual(self.ws.opx_pub(), OPX.pub)

    def test_the_pin_file_is_used_without_the_environment(self):
        env = {k: v for k, v in self.env.items() if k != "ATCGS_OPX_PUB"}
        Pin(self.root).append(BOB.pub, BOB.uid)
        self.assertEqual(Workspace(env, root=self.root).opx_pub(), BOB.pub)

    def test_no_pin_is_refused(self):
        env = {k: v for k, v in self.env.items() if k != "ATCGS_OPX_PUB"}
        with self.assertRaisesRegex(ValueError, "no OPX key is pinned"):
            Workspace(env, root=self.root).opx_pub()

    def test_a_short_key_is_refused(self):
        env = {**self.env, "ATCGS_OPX_PUB": base64.b64encode(b"short").decode()}
        with self.assertRaisesRegex(ValueError, "32-byte"):
            Workspace(env, root=self.root).opx_pub()


class SyncTests(VerbsLab):
    def setUp(self):
        super().setUp()
        project = self.dir / "project"
        (project / ".cgitsync" / ".memory").mkdir(parents=True)
        (project / ".atcgs").mkdir()
        self.published = self.dir / "published.jsonl"
        self.ws = Workspace({**self.env, "ATCGS_IDENTITIES": str(self.published)}, root=project / ".atcgs")
        self.mreg = enrolled(self.dir / "master", ALICE)

    def publish(self):
        self.published.write_bytes(self.mreg.identity.path.read_bytes())

    def test_identities_are_copied_verbatim_and_once(self):
        self.publish()
        reg = self.ws.register()
        self.assertEqual(self.ws.sync_identities(reg), 2)
        self.assertEqual(reg.identity.path.read_bytes(), self.published.read_bytes())
        self.assertEqual(self.ws.sync_identities(reg), 0)

    def test_a_later_line_is_appended(self):
        self.publish()
        reg = self.ws.register()
        self.ws.sync_identities(reg)
        self.mreg.enrol(OPX, BOB.pub, BOB.sign(Statement.enrol(BOB.pub)))
        self.publish()
        self.assertEqual(self.ws.sync_identities(reg), 1)

    def test_a_tampered_published_copy_is_refused(self):
        self.publish()
        self.published.write_text(self.published.read_text().replace('"seq":2', '"seq":3', 1))
        with self.assertRaises(JournalError):
            self.ws.sync_identities(self.ws.register())

    def test_a_project_that_went_its_own_way_is_refused_not_merged(self):
        self.publish()
        reg = self.ws.register()
        reg.init(OPX)
        reg.enrol(OPX, BOB.pub, BOB.sign(Statement.enrol(BOB.pub)))
        with self.assertRaisesRegex(JournalError, "differs from the published"):
            self.ws.sync_identities(reg)

    def test_the_master_has_nothing_to_copy(self):
        self.assertEqual(Workspace(self.env, root=self.root).sync_identities(self.master), 0)


class UniversalKeyPlaceTests(VerbsLab):
    def test_the_place_is_the_one_genkey_uses(self):
        home = self.dir / "home"
        with mock.patch.object(Path, "home", return_value=home):
            ws = Workspace({}, root=self.root)
            self.assertEqual(ws.universal_path("u1"), home / ".cgs" / ".ukey" / "u1.ukey")
        self.assertEqual(self.ws.universal_path("u1"), self.dir / "ukeys" / "u1.ukey")

    def test_a_file_at_the_old_place_is_moved_once_with_its_bytes(self):
        old = self.dir / "glyphs" / "u1.glyph"
        old.parent.mkdir()
        old.write_bytes(b"sealed bytes")
        ws = Workspace({**self.env, "ATCGS_GLYPHS": str(old.parent)}, root=self.root)
        with self.assertLogs("atcgs.workspace", "WARNING") as logs:
            path = ws.universal_path("u1")
        self.assertEqual((path.read_bytes(), old.exists()), (b"sealed bytes", False))
        self.assertIn("moved", logs.output[0])
        old.write_bytes(b"another file")  # the new place wins: never overwritten
        self.assertEqual(ws.universal_path("u1").read_bytes(), b"sealed bytes")
        self.assertTrue(old.exists())

    def test_a_set_ukey_folder_never_reaches_the_home_one(self):
        home = self.dir / "home"
        (home / ".cgs" / ".glyph").mkdir(parents=True)
        (home / ".cgs" / ".glyph" / "u1.glyph").write_bytes(b"real")
        with mock.patch.object(Path, "home", return_value=home):
            path = self.ws.universal_path("u1")
        self.assertFalse(path.exists())
        self.assertTrue((home / ".cgs" / ".glyph" / "u1.glyph").exists())


class FilesTests(VerbsLab):
    def test_a_private_write_is_0600_in_a_0700_folder_and_replaces(self):
        path = self.dir / "k" / "x.ukey"
        self.ws.write_private(path, b"one")
        self.ws.write_private(path, b"two")
        self.assertEqual(path.read_bytes(), b"two")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        self.assertEqual([p.name for p in path.parent.iterdir()], ["x.ukey"])

    def test_the_bytes_of_a_private_write_are_not_logged(self):
        with self.assertLogs("atcgs", "INFO") as logs:
            self.ws.write_private(self.dir / "k" / "y.ukey", b"SECRET-BYTES")
        self.assertNotIn("SECRET-BYTES", "\n".join(logs.output))

    def test_folder_prefers_the_argument_then_the_variable_then_home(self):
        ws = Workspace({"X_ENV": str(self.dir / "v")}, root=self.root)
        self.assertEqual(ws.folder("X_ENV", "n", ("~/given",)), Path("~/given").expanduser())
        self.assertEqual(ws.folder("X_ENV", "n"), self.dir / "v")
        self.assertEqual(Workspace({}, root=self.root).folder("X_ENV", "n"), Path.home() / ".cgs" / "n")

    def test_repo_of_reads_every_remote_form(self):
        for url in ("git@github.com:Flipoyo/atCGS.git", "https://github.com/flipoyo/atcgs", "https://github.com/flipoyo/atcgs.git"):
            self.assertEqual(Workspace.repo_of(url), "flipoyo/atcgs")


class PixiTests(unittest.TestCase):
    def test_outside_pixi_is_refused_and_inside_accepted(self):
        with self.assertRaisesRegex(ValueError, "run under Pixi only"):
            Workspace.require_pixi({})
        Workspace.require_pixi({"PIXI_PROJECT_ROOT": str(ROOT)})
        self.assertIsNone(os.environ.get("ATCGS_SENTINEL"))


if __name__ == "__main__":
    unittest.main()
