"""IdentityJournals M1-M4: identity key, journals, UniversalKey, session and @cgs verbs (REFERENCE.md § 6)."""

import base64
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from atcgs import OpFrontier, run
from atcgs import commands as cmd
from atcgs.identity import Identity, derive
from atcgs.journal import JournalError, Register, enrol_statement, fingerprint
from atcgs.session import AccessRefused, Session
from atcgs.ukey import (
    UNIVERSAL_KEY_BYTES,
    SshKey,
    UniversalKeyError,
    open_universal,
    reseal,
    seal,
    to_pbm,
)

REPO, OTHER = "github:flipoyo/demo", "github:flipoyo/other"
HAS_AGENT = bool(shutil.which("ssh-agent") and shutil.which("ssh-add"))


def ident(login: str, password: str | None = None) -> Identity:
    return derive(login, password or f"{login} passphrase", profile="test")


OPX, ALICE, BOB = ident("opx"), ident("alice"), ident("bob")


class Lab(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cgs-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.reg = Register(self.dir / "register", OPX.pub)
        self.reg.init(OPX)

    def enrol(self, who: Identity) -> None:
        self.reg.enrol(OPX, who.pub, who.sign(enrol_statement(who.pub)))

    def grant(self, who: Identity, repo: str = REPO, role: str = "DEV") -> SshKey:
        key = SshKey.generate(repo, role)
        self.reg.grant(OPX, who.uid, repo, role, key.public)
        return key


class IdentityTests(unittest.TestCase):
    def test_deterministic(self):
        self.assertEqual(ident("alice").pub, ALICE.pub)

    def test_one_character_changes_the_uid(self):
        uids = {ALICE.uid, ident("alicf", "alice passphrase").uid, ident("alice", "alice passphrasf").uid}
        self.assertEqual(len(uids), 3)

    def test_profile_is_in_the_salt(self):
        self.assertNotEqual(derive("a", "b", profile="test").uid, derive("a", "b", profile="real").uid)

    def test_no_secret_in_repr(self):
        secret = derive("carol", "s3cret-passphrase", profile="test")
        self.assertNotIn("s3cret", repr(secret))
        self.assertNotIn(secret._seed.hex(), repr(secret))

    def test_empty_inputs_refused(self):
        for login, password in (("", "x"), ("x", "")):
            with self.subTest(login=login), self.assertRaises(ValueError):
                derive(login, password, profile="test")


class JournalTests(Lab):
    def test_enrol_grant_role(self):
        self.enrol(ALICE)
        key = self.grant(ALICE)
        state = self.reg.state()
        self.assertEqual(state.role(ALICE.uid, REPO), "DEV")
        self.assertEqual(state.role(ALICE.uid, OTHER), "PUB")
        self.assertEqual(state.roles(ALICE.uid)[REPO].fingerprint, fingerprint(key.public))

    def test_journal_opens_with_the_pinned_opx(self):
        other = Register(self.dir / "other", OPX.pub)
        with self.assertRaises(JournalError):
            other.enrol(OPX, ALICE.pub, ALICE.sign(enrol_statement(ALICE.pub)))
        with self.assertRaises(JournalError):
            Register(self.dir / "third", OPX.pub).init(ALICE)

    def test_enrol_needs_proof_of_possession(self):
        with self.assertRaises(JournalError):
            self.reg.enrol(OPX, ALICE.pub, BOB.sign(enrol_statement(ALICE.pub)))

    def test_enrol_needs_opx(self):
        self.enrol(BOB)
        with self.assertRaises(JournalError):
            self.reg.enrol(BOB, ALICE.pub, ALICE.sign(enrol_statement(ALICE.pub)))

    def tampered(self, path: Path, edit) -> None:
        lines = path.read_text().splitlines()
        path.write_text("\n".join(edit(lines)) + "\n")
        with self.assertRaises(JournalError):
            self.reg.state()

    def test_tamper_reorder_delete_replay(self):
        self.enrol(ALICE)
        self.enrol(BOB)
        path = self.reg.identity.path
        original = path.read_text()
        cases = {
            "tamper": lambda ls: [ls[0], ls[1].replace('"enrol"', '"rotate"'), ls[2]],
            "reorder": lambda ls: [ls[0], ls[2], ls[1]],
            "delete": lambda ls: [ls[0], ls[2]],
            "replay": lambda ls: [*ls, ls[1]],
            "garbage": lambda ls: [*ls, "not json"],
        }
        for name, edit in cases.items():
            with self.subTest(case=name):
                self.tampered(path, edit)
                path.write_text(original)
        self.reg.state()

    def test_grant_signed_by_someone_else_refuses_the_file(self):
        self.enrol(ALICE)
        entries = self.reg.access.entries()
        body = {"repo": REPO, "role": "OPX", "ssh": SshKey.generate(REPO, "OPX").public}
        entries.append(self.reg.access.draft(entries, "grant", ALICE.uid, body, ALICE))
        self.reg.access.write(entries)
        with self.assertRaises(JournalError):
            self.reg.state()

    def test_revoked_uid_loses_its_grants_and_cannot_be_granted(self):
        self.enrol(ALICE)
        self.grant(ALICE)
        self.reg.revoke_identity(OPX, ALICE.uid)
        self.assertEqual(self.reg.state().roles(ALICE.uid), {})
        with self.assertRaises(JournalError):
            self.grant(ALICE, OTHER)

    def test_self_revoke(self):
        self.enrol(ALICE)
        self.reg.revoke_identity(ALICE, ALICE.uid, "lost laptop")
        self.assertFalse(self.reg.state().is_active(ALICE.uid))
        with self.assertRaises(JournalError):
            self.reg.revoke_identity(BOB, ALICE.uid)

    def test_rotate_keeps_the_grants(self):
        self.enrol(ALICE)
        self.grant(ALICE)
        new = ident("alice", "a new passphrase")
        self.reg.rotate(ALICE, new)
        state = self.reg.state()
        self.assertFalse(state.is_active(ALICE.uid))
        self.assertEqual(state.role(new.uid, REPO), "DEV")
        self.reg.revoke_access(OPX, new.uid, REPO)
        self.assertEqual(self.reg.state().role(new.uid, REPO), "PUB")

    def test_opx_cannot_be_rotated_or_revoked(self):
        with self.assertRaises(JournalError):
            self.reg.rotate(OPX, ident("opx", "other"))
        with self.assertRaises(JournalError):
            self.reg.revoke_identity(OPX, OPX.uid)

    def test_one_role_per_repo_and_one_repo_per_key(self):
        self.enrol(ALICE)
        key = self.grant(ALICE)
        with self.assertRaises(JournalError):
            self.grant(ALICE, REPO, "USR")
        with self.assertRaises(JournalError):
            self.reg.grant(OPX, ALICE.uid, OTHER, "DEV", key.public)

    def test_no_secret_in_the_journals(self):
        self.enrol(ALICE)
        self.grant(ALICE)
        text = self.reg.identity.path.read_text() + self.reg.access.path.read_text()
        for secret in ("alice", "passphrase", "PRIVATE KEY"):
            self.assertNotIn(secret, text)


class UniversalKeyTests(unittest.TestCase):
    def setUp(self):
        self.keys = [SshKey.generate(REPO, "DEV"), SshKey.generate(OTHER, "USR")]

    def test_round_trip_and_size(self):
        ukey = seal(ALICE, self.keys)
        self.assertEqual(len(ukey), UNIVERSAL_KEY_BYTES)
        self.assertEqual([k.private for k in open_universal(ALICE, ukey)], [k.private for k in self.keys])

    def test_every_single_bit_flip_is_refused(self):
        ukey = seal(ALICE, self.keys)
        for position in (0, 4, 5, 16, 17, 4000, UNIVERSAL_KEY_BYTES - 1):
            bad = bytearray(ukey)
            bad[position] ^= 1
            with self.subTest(position=position), self.assertRaises(UniversalKeyError):
                open_universal(ALICE, bytes(bad))

    def test_wrong_password_refused(self):
        with self.assertRaises(UniversalKeyError):
            open_universal(ident("alice", "wrong"), seal(ALICE, self.keys))

    def test_fresh_nonce(self):
        self.assertNotEqual(seal(ALICE, self.keys), seal(ALICE, self.keys))

    def test_the_ukey_grows_by_four_when_the_keys_no_longer_fit(self):
        from atcgs import ukey as g

        small = [SshKey.generate(f"github:o/r{i}", "DEV") for i in range(15)]
        self.assertEqual(len(seal(ALICE, small)), g.universal_bytes(0))  # 8 KiB, as before
        more = [*small, *(SshKey.generate(f"github:o/x{i}", "DEV") for i in range(10))]
        sealed = seal(ALICE, more)
        self.assertEqual(len(sealed), g.universal_bytes(1))  # 32 KiB
        self.assertEqual(len(open_universal(ALICE, sealed)), 25)
        many = [*more, *(SshKey.generate(f"github:o/y{i}", "DEV") for i in range(60))]
        self.assertEqual(len(seal(ALICE, many)), g.universal_bytes(2))  # 128 KiB
        self.assertEqual(g.universal_bytes(1), 4 * g.UNIVERSAL_KEY_BYTES)
        self.assertEqual((g.side(0), g.side(1), g.side(2)), (256, 512, 1024))

    def test_a_ukey_never_shrinks_and_an_old_one_opens_unchanged(self):
        from atcgs import ukey as g

        many = [SshKey.generate(f"github:o/r{i}", "DEV") for i in range(25)]
        big = seal(ALICE, many)
        again = seal(ALICE, many[:2], min_level=g.level_of(big))  # fewer keys, same level: the size hides the count
        self.assertEqual(len(again), len(big))
        self.assertEqual(len(reseal(ALICE, big, [SshKey.generate("github:o/z", "USR")])), len(big))
        old = seal(ALICE, self.keys)  # the format of 2026-11-05
        self.assertEqual((len(old), len(open_universal(ALICE, reseal(ALICE, old, [])))), (g.UNIVERSAL_KEY_BYTES, 2))

    def test_a_file_of_no_level_is_refused_and_a_grown_one_resists_a_bit_flip(self):
        from atcgs import ukey as g

        ukey = seal(ALICE, [SshKey.generate(f"github:o/r{i}", "DEV") for i in range(25)])
        with self.assertRaises(UniversalKeyError):
            open_universal(ALICE, ukey[:-1])  # truncated
        with self.assertRaises(UniversalKeyError):
            open_universal(ALICE, ukey + b"\0")
        bad = bytearray(ukey)
        bad[g.universal_bytes(1) - 1] ^= 1
        with self.assertRaises(UniversalKeyError):
            open_universal(ALICE, bytes(bad))
        self.assertTrue(to_pbm(ukey).startswith(b"P4\n512 512\n"))

    def test_reseal_adds(self):
        ukey = reseal(ALICE, seal(ALICE, self.keys[:1]), self.keys[1:])
        self.assertEqual(len(open_universal(ALICE, ukey)), 2)

    def test_no_secret_in_repr_and_pbm(self):
        self.assertNotIn("PRIVATE", repr(self.keys[0]))
        pbm = to_pbm(seal(ALICE, self.keys))
        self.assertEqual((pbm[:11], len(pbm)), (b"P4\n256 256\n", 11 + UNIVERSAL_KEY_BYTES))


@unittest.skipUnless(HAS_AGENT, "ssh-agent and ssh-add are needed")
class SessionTests(Lab):
    def setUp(self):
        super().setUp()
        self.enrol(ALICE)
        self.dev = self.grant(ALICE, REPO, "DEV")
        self.usr = self.grant(ALICE, OTHER, "USR")
        self.ukey = seal(ALICE, [self.dev, self.usr])

    def test_loads_its_role_and_the_read_only_usr_grants(self):
        # A DEV also reads what it may read (USR, read-only deploy keys); a USR never gets a DEV key.
        with Session(ALICE, self.reg, self.ukey, "demo", "USR") as s:
            self.assertEqual(s.loaded(), [fingerprint(self.usr.public)])
            self.assertNotIn(REPO, s.cgs())
        with Session(ALICE, self.reg, self.ukey, "demo", "DEV") as s:
            self.assertEqual(sorted(s.loaded()), sorted([fingerprint(self.dev.public), fingerprint(self.usr.public)]))
            self.assertIn(REPO, s.cgs())
            self.assertIn(OTHER, s.cgs())
            socket = Path(s.env()["SSH_AUTH_SOCK"])
            self.assertTrue(socket.exists())
        self.assertFalse(socket.parent.exists())

    def test_agent_is_gone_after_an_exception(self):
        with self.assertRaises(RuntimeError):
            with Session(ALICE, self.reg, self.ukey, "demo", "USR") as s:
                socket = Path(s.env()["SSH_AUTH_SOCK"])
                raise RuntimeError("boom")
        self.assertFalse(socket.parent.exists())
        self.assertIsNone(s._agent)

    def test_refusals(self):
        cases = {
            "unknown": (ident("alice", "wrong"), self.ukey, "DEV", AccessRefused),
            "no grant": (ALICE, self.ukey, "OPX", AccessRefused),
            "ukey without the key": (ALICE, seal(ALICE, [self.usr]), "DEV", UniversalKeyError),
            "altered ukey": (ALICE, bytes([self.ukey[0] ^ 1]) + self.ukey[1:], "DEV", UniversalKeyError),
        }
        for name, (who, ukey, layer, error) in cases.items():
            with self.subTest(case=name), self.assertRaises(error):
                with Session(who, self.reg, ukey, "demo", layer):
                    pass

    def test_cgs_is_valid_for_cgitsync(self):
        from ComplexGitSync.tree.cgs_format import CgsDocument

        with Session(ALICE, self.reg, self.ukey, "demo", "DEV") as s:
            path = s.write_cgs(self.dir)
        CgsDocument.from_toml(path).validate()
        self.assertNotIn(ALICE.uid, path.read_text())

    def test_subprocess_gets_the_agent_and_no_identity(self):
        with Session(ALICE, self.reg, self.ukey, "demo", "DEV") as s:
            env = s.env({"PATH": os.environ["PATH"], "SSH_AGENT_PID": "1", "GIT_SSH": "x"})
        self.assertEqual(set(env), {"PATH", "SSH_AUTH_SOCK", "GIT_SSH_COMMAND"})

    def test_the_session_ssh_maps_each_repo_to_its_public_key_only(self):
        with Session(ALICE, self.reg, self.ukey, "demo", "USR") as s:
            wrapper = Path(s.env()["GIT_SSH_COMMAND"])
            self.assertTrue(os.access(wrapper, os.X_OK))
            self.assertIn("-F /dev/null", wrapper.read_text())
            mapping = dict(line.split() for line in (wrapper.parent / "keys.map").read_text().splitlines())
            self.assertEqual(list(mapping), ["flipoyo/other"])
            self.assertEqual(Path(mapping["flipoyo/other"]).read_text().strip(), self.usr.public)
            written = "".join(p.read_text() for p in wrapper.parent.rglob("*") if p.is_file())
            self.assertNotIn("PRIVATE KEY", written)
        self.assertFalse(wrapper.exists())

    def test_repo_path(self):
        from atcgs.session import repo_path

        for repo in ("github:flipoyo/atCGS", "https://github.com/flipoyo/atCGS.git", "github:FLIPOYO/atcgs/"):
            with self.subTest(repo=repo):
                self.assertEqual(repo_path(repo), "flipoyo/atcgs")


class DeployKeysTests(Lab):
    def test_one_gh_command_per_active_github_grant(self):
        import sys as _sys

        _sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        from deploy_keys import commands

        self.enrol(ALICE)
        self.enrol(BOB)
        dev = self.grant(ALICE, REPO, "DEV")
        self.grant(BOB, REPO, "USR")
        self.grant(BOB, OTHER, "USR")
        self.reg.revoke_access(OPX, BOB.uid, OTHER)
        lines = commands(self.reg.state())
        self.assertEqual(len(lines), 2)
        mine = next(line for line in lines if dev.public in line)
        self.assertIn("repos/flipoyo/demo/keys", mine)
        self.assertIn("read_only=false", mine)
        self.assertNotIn("PRIVATE", "".join(lines))

    def test_only_the_named_repos(self):
        import sys as _sys

        _sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        from deploy_keys import commands

        self.enrol(ALICE)
        self.grant(ALICE, REPO, "DEV")
        self.grant(ALICE, OTHER, "DEV")
        self.assertEqual(len(commands(self.reg.state())), 2)
        only = commands(self.reg.state(), frozenset({OTHER}))
        self.assertEqual(len(only), 1)
        self.assertIn("repos/flipoyo/other/keys", only[0])
        self.assertEqual(commands(self.reg.state(), frozenset({"github:flipoyo/absent"})), [])


class SelectorTests(unittest.TestCase):
    def test_identity_verbs(self):
        accept = OpFrontier().accept
        for argv in (["OPX", "init"], ["USR", "request", "out.json", REPO, "USR"],
                     ["OPX", "admit", "r.json"], ["OPX", "revoke", "u"], ["OPX", "revoke", "u", REPO],
                     ["DEV", "login", "demo"], ["DEV", "login", "demo", "status"],
                     ["USR", "login", "demo", "fetch"], ["DEV", "login", "demo", "commit", "-m", "x"],
                     ["DEV", "login", "demo", "push"], ["OPX", "login", "demo", "tag", "v1"],
                     ["OPX", "login", "demo", "bootstrap", "demo.cgs", "demo"]):
            with self.subTest(argv=argv):
                self.assertEqual(accept(argv).args, tuple(argv[1:]))
        for argv in (["DEV", "init"], ["DEV", "admit", "r.json"], ["PUB", "login", "demo"],
                     ["USR", "request", "out.json", REPO], ["DEV", "login", "demo", "bash"],
                     ["USR", "login", "demo", "push"], ["USR", "login", "demo", "commit"],
                     ["DEV", "login", "demo", "tag", "v1"], ["DEV", "login", "demo", "bootstrap", "x.cgs"],
                     ["USR", "revoke", "u"], ["OPX", "prove", "X", "a", "b"]):
            with self.subTest(argv=argv), self.assertRaises(ValueError):
                accept(argv)


@unittest.skipUnless(HAS_AGENT, "ssh-agent and ssh-add are needed")
class CommandTests(unittest.TestCase):
    """The verbs end to end through `run`, with scripted getpass answers."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cgs-cli-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.env = {
            "ATCGS_KDF_PROFILE": "test", "ATCGS_REGISTER": str(self.dir / "register"),
            "ATCGS_OPX_PUB": base64.b64encode(OPX.pub).decode(), "ATCGS_UKEYS": str(self.dir / "ukeys"),
            "ATCGS_AUTHORIZE": "OPX", "INIT_CWD": str(self.dir),
        }
        cwd = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, cwd)

    def cgs(self, answers, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(cmd, "ask", side_effect=answers), \
                redirect_stdout(out), redirect_stderr(err):
            code = run(list(argv))
        return code, (json.loads(out.getvalue()) if out.getvalue() else None), err.getvalue()

    def test_full_cycle(self):
        opx = ["opx", "opx passphrase"]
        alice = ["alice", "alice passphrase"]
        Register(self.dir / "register", OPX.pub).init(OPX)
        code, out, _ = self.cgs(alice + alice[1:], "DEV", "request", "req.json", REPO, "DEV")
        self.assertEqual((code, out["uid"]), (0, ALICE.uid))
        request = (self.dir / "req.json").read_text()
        for secret in ("alice passphrase", "PRIVATE KEY"):
            self.assertNotIn(secret, request)
        code, out, _ = self.cgs(opx, "OPX", "admit", "req.json")
        self.assertEqual((code, out["granted"][0]["role"]), (0, "DEV"))
        code, out, _ = self.cgs(alice, "DEV", "login", "demo")
        self.assertEqual((code, out["code"], out["agent_keys"], out["closed"]), (0, "1000", 1, True))
        self.assertTrue((self.dir / "demo.cgs").exists())
        (self.dir / "demo.cgs").unlink()
        code, out, _ = self.cgs(alice, "DEV", "login", "demo", "status")
        self.assertEqual((code, out["cgs"]), (0, None))  # inside a tree: no stray TWIN.cgs
        self.assertFalse((self.dir / "demo.cgs").exists())
        self.assertIn("cgitsync", out)
        code, _, err = self.cgs(alice, "USR", "login", "demo")
        self.assertEqual(code, 3)
        self.assertIn("no USR grant", err)
        self.assertEqual(self.cgs(opx, "OPX", "revoke", ALICE.uid)[0], 0)
        code, _, err = self.cgs(alice, "DEV", "login", "demo")
        self.assertEqual(code, 3)
        self.assertNotIn("alice passphrase", err)

    def test_admit_needs_the_pinned_opx(self):
        Register(self.dir / "register", OPX.pub).init(OPX)
        self.cgs(["bob", "bob passphrase", "bob passphrase"], "USR", "request", "req.json", REPO, "USR")
        code, _, err = self.cgs(["bob", "bob passphrase"], "OPX", "admit", "req.json")
        self.assertEqual(code, 3)
        del self.env["ATCGS_AUTHORIZE"]
        self.assertEqual(self.cgs(["opx", "opx passphrase"], "OPX", "admit", "req.json")[0], 3)

    def test_mismatched_passwords(self):
        code, _, err = self.cgs(["alice", "one", "two"], "DEV", "request", "req.json", REPO, "DEV")
        self.assertEqual(code, 2)
        self.assertNotIn("one", err.replace("one of", ""))


class UniversalKeyPlaceTests(unittest.TestCase):
    """~/.cgs/.ukey/<uid>.ukey and ATCGS_UKEYS, as genkey (sshKeyGen 1.0.0); the old place is moved once."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def test_the_place_is_the_one_genkey_uses(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.dir)}, clear=False):
            os.environ.pop("ATCGS_UKEYS", None)
            os.environ.pop("ATCGS_GLYPHS", None)
            self.assertEqual(cmd.universal_path("u1"), self.dir / ".cgs" / ".ukey" / "u1.ukey")
        self.assertEqual(cmd.universal_path("u1", {"ATCGS_UKEYS": str(self.dir / "k")}), self.dir / "k" / "u1.ukey")

    def test_a_file_at_the_old_place_is_moved_once_with_its_bytes(self):
        old = self.dir / "glyphs" / "u1.glyph"
        old.parent.mkdir()
        old.write_bytes(b"sealed bytes")
        env = {"ATCGS_UKEYS": str(self.dir / "ukeys"), "ATCGS_GLYPHS": str(old.parent)}
        with redirect_stderr(io.StringIO()) as err:
            path = cmd.universal_path("u1", env)
        self.assertEqual((path.read_bytes(), old.exists()), (b"sealed bytes", False))
        self.assertIn("moved", err.getvalue())
        old.write_bytes(b"another file")  # the new place wins: never overwritten
        self.assertEqual(cmd.universal_path("u1", env).read_bytes(), b"sealed bytes")
        self.assertTrue(old.exists())

    def test_a_set_ukey_folder_never_reaches_the_home_one(self):
        home = self.dir / "home"
        (home / ".cgs" / ".glyph").mkdir(parents=True)
        (home / ".cgs" / ".glyph" / "u1.glyph").write_bytes(b"real")
        with mock.patch.object(Path, "home", return_value=home):
            path = cmd.universal_path("u1", {"ATCGS_UKEYS": str(self.dir / "ukeys")})
        self.assertFalse(path.exists())
        self.assertTrue((home / ".cgs" / ".glyph" / "u1.glyph").exists())

    def test_a_file_sealed_by_genkey_opens(self):
        me = derive("me@x.org", "correct horse battery staple 42", profile="test")
        data = (Path(__file__).parent / "fixtures" / "genkey-0.4.3.ukey").read_bytes()
        self.assertEqual(len(data), UNIVERSAL_KEY_BYTES)
        keys = open_universal(me, data)
        self.assertEqual(len(keys), 2)
        self.assertIn("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBw+IKxwX4zPlmUI7QccTY3Mq8KFJwHDEhC2kyuUysVM",
                      {key.public for key in keys})


if __name__ == "__main__":
    unittest.main()
