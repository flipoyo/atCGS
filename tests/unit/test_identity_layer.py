"""Identity key, journals, register, UniversalKey, pin: pure unit tests (REFERENCE.md § 6)."""

import shutil
import tempfile
import unittest
from pathlib import Path

from atcgs.identity import Identity
from atcgs.journal import JournalError, Statement
from atcgs.register import Register
from atcgs.ukey import UNIVERSAL_KEY_BYTES, SshKey, UniversalKey, UniversalKeyError

REPO, OTHER = "github:flipoyo/demo", "github:flipoyo/other"
HAS_AGENT = bool(shutil.which("ssh-agent") and shutil.which("ssh-add"))


def ident(login: str, password: str | None = None) -> Identity:
    return Identity.derive(login, password or f"{login} passphrase", profile="test")


OPX, ALICE, BOB = ident("opx"), ident("alice"), ident("bob")


class Lab(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cgs-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.reg = Register(self.dir / "register", OPX.pub)
        self.reg.init(OPX)

    def enrol(self, who: Identity) -> None:
        self.reg.enrol(OPX, who.pub, who.sign(Statement.enrol(who.pub)))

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
        self.assertNotEqual(Identity.derive("a", "b", profile="test").uid, Identity.derive("a", "b", profile="real").uid)

    def test_no_secret_in_repr(self):
        secret = Identity.derive("carol", "s3cret-passphrase", profile="test")
        self.assertNotIn("s3cret", repr(secret))
        self.assertNotIn(secret._seed.hex(), repr(secret))

    def test_empty_inputs_refused(self):
        for login, password in (("", "x"), ("x", "")):
            with self.subTest(login=login), self.assertRaises(ValueError):
                Identity.derive(login, password, profile="test")


class JournalTests(Lab):
    def test_enrol_grant_role(self):
        self.enrol(ALICE)
        key = self.grant(ALICE)
        state = self.reg.state()
        self.assertEqual(state.role(ALICE.uid, REPO), "DEV")
        self.assertEqual(state.role(ALICE.uid, OTHER), "PUB")
        self.assertEqual(state.roles(ALICE.uid)[REPO].fingerprint, Statement.fingerprint(key.public))

    def test_journal_opens_with_the_pinned_opx(self):
        other = Register(self.dir / "other", OPX.pub)
        with self.assertRaises(JournalError):
            other.enrol(OPX, ALICE.pub, ALICE.sign(Statement.enrol(ALICE.pub)))
        with self.assertRaises(JournalError):
            Register(self.dir / "third", OPX.pub).init(ALICE)

    def test_enrol_needs_proof_of_possession(self):
        with self.assertRaises(JournalError):
            self.reg.enrol(OPX, ALICE.pub, BOB.sign(Statement.enrol(ALICE.pub)))

    def test_enrol_needs_opx(self):
        self.enrol(BOB)
        with self.assertRaises(JournalError):
            self.reg.enrol(BOB, ALICE.pub, ALICE.sign(Statement.enrol(ALICE.pub)))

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
        ukey = UniversalKey.seal(ALICE, self.keys)
        self.assertEqual(len(ukey), UNIVERSAL_KEY_BYTES)
        self.assertEqual([k.private for k in UniversalKey.open(ALICE, ukey)], [k.private for k in self.keys])

    def test_every_single_bit_flip_is_refused(self):
        ukey = UniversalKey.seal(ALICE, self.keys)
        for position in (0, 4, 5, 16, 17, 4000, UNIVERSAL_KEY_BYTES - 1):
            bad = bytearray(ukey)
            bad[position] ^= 1
            with self.subTest(position=position), self.assertRaises(UniversalKeyError):
                UniversalKey.open(ALICE, bytes(bad))

    def test_wrong_password_refused(self):
        with self.assertRaises(UniversalKeyError):
            UniversalKey.open(ident("alice", "wrong"), UniversalKey.seal(ALICE, self.keys))

    def test_fresh_nonce(self):
        self.assertNotEqual(UniversalKey.seal(ALICE, self.keys), UniversalKey.seal(ALICE, self.keys))

    def test_the_ukey_grows_by_four_when_the_keys_no_longer_fit(self):
        small = [SshKey.generate(f"github:o/r{i}", "DEV") for i in range(15)]
        self.assertEqual(len(UniversalKey.seal(ALICE, small)), UniversalKey.universal_bytes(0))  # 8 KiB, as before
        more = [*small, *(SshKey.generate(f"github:o/x{i}", "DEV") for i in range(10))]
        sealed = UniversalKey.seal(ALICE, more)
        self.assertEqual(len(sealed), UniversalKey.universal_bytes(1))  # 32 KiB
        self.assertEqual(len(UniversalKey.open(ALICE, sealed)), 25)
        many = [*more, *(SshKey.generate(f"github:o/y{i}", "DEV") for i in range(60))]
        self.assertEqual(len(UniversalKey.seal(ALICE, many)), UniversalKey.universal_bytes(2))  # 128 KiB
        self.assertEqual(UniversalKey.universal_bytes(1), 4 * UNIVERSAL_KEY_BYTES)
        self.assertEqual((UniversalKey.side(0), UniversalKey.side(1), UniversalKey.side(2)), (256, 512, 1024))

    def test_a_ukey_never_shrinks_and_an_old_one_opens_unchanged(self):
        many = [SshKey.generate(f"github:o/r{i}", "DEV") for i in range(25)]
        big = UniversalKey.seal(ALICE, many)
        again = UniversalKey.seal(ALICE, many[:2], min_level=UniversalKey.level_of(big))  # fewer keys, same level: the size hides the count
        self.assertEqual(len(again), len(big))
        self.assertEqual(len(UniversalKey.reseal(ALICE, big, [SshKey.generate("github:o/z", "USR")])), len(big))
        old = UniversalKey.seal(ALICE, self.keys)  # the format of 2026-11-05
        self.assertEqual((len(old), len(UniversalKey.open(ALICE, UniversalKey.reseal(ALICE, old, [])))), (UNIVERSAL_KEY_BYTES, 2))

    def test_a_file_of_no_level_is_refused_and_a_grown_one_resists_a_bit_flip(self):
        ukey = UniversalKey.seal(ALICE, [SshKey.generate(f"github:o/r{i}", "DEV") for i in range(25)])
        with self.assertRaises(UniversalKeyError):
            UniversalKey.open(ALICE, ukey[:-1])  # truncated
        with self.assertRaises(UniversalKeyError):
            UniversalKey.open(ALICE, ukey + b"\0")
        bad = bytearray(ukey)
        bad[UniversalKey.universal_bytes(1) - 1] ^= 1
        with self.assertRaises(UniversalKeyError):
            UniversalKey.open(ALICE, bytes(bad))
        self.assertTrue(UniversalKey.to_pbm(ukey).startswith(b"P4\n512 512\n"))

    def test_reseal_adds(self):
        ukey = UniversalKey.reseal(ALICE, UniversalKey.seal(ALICE, self.keys[:1]), self.keys[1:])
        self.assertEqual(len(UniversalKey.open(ALICE, ukey)), 2)

    def test_no_secret_in_repr_and_pbm(self):
        self.assertNotIn("PRIVATE", repr(self.keys[0]))
        pbm = UniversalKey.to_pbm(UniversalKey.seal(ALICE, self.keys))
        self.assertEqual((pbm[:11], len(pbm)), (b"P4\n256 256\n", 11 + UNIVERSAL_KEY_BYTES))


class DeployKeysTests(Lab):
    def test_one_gh_command_per_active_github_grant(self):
        import sys as _sys

        _sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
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

        _sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
        from deploy_keys import commands

        self.enrol(ALICE)
        self.grant(ALICE, REPO, "DEV")
        self.grant(ALICE, OTHER, "DEV")
        self.assertEqual(len(commands(self.reg.state())), 2)
        only = commands(self.reg.state(), frozenset({OTHER}))
        self.assertEqual(len(only), 1)
        self.assertIn("repos/flipoyo/other/keys", only[0])
        self.assertEqual(commands(self.reg.state(), frozenset({"github:flipoyo/absent"})), [])



class SessionStaticTests(unittest.TestCase):
    def test_repo_path(self):
        from atcgs.session import Session

        for repo in ("github:flipoyo/atCGS", "https://github.com/flipoyo/atCGS.git", "github:FLIPOYO/atcgs/"):
            with self.subTest(repo=repo):
                self.assertEqual(Session.repo_path(repo), "flipoyo/atcgs")


class GenkeyFixtureTests(unittest.TestCase):
    def test_a_file_sealed_by_genkey_opens(self):
        me = Identity.derive("me@x.org", "correct horse battery staple 42", profile="test")
        data = (Path(__file__).parents[1] / "fixtures" / "genkey-0.4.3.ukey").read_bytes()
        self.assertEqual(len(data), UNIVERSAL_KEY_BYTES)
        keys = UniversalKey.open(me, data)
        self.assertEqual(len(keys), 2)
        self.assertIn("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBw+IKxwX4zPlmUI7QccTY3Mq8KFJwHDEhC2kyuUysVM",
                      {key.public for key in keys})


if __name__ == "__main__":
    unittest.main()
