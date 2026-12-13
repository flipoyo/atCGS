"""A session: private ssh-agent, granted keys, closed afterwards (needs ssh-agent and ssh-add)."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from atcgs.identity import Identity
from atcgs.journal import Statement
from atcgs.register import Register
from atcgs.session import AccessRefused, Session
from atcgs.ukey import SshKey, UniversalKey, UniversalKeyError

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


@unittest.skipUnless(HAS_AGENT, "ssh-agent and ssh-add are needed")
class SessionTests(Lab):
    def setUp(self):
        super().setUp()
        self.enrol(ALICE)
        self.dev = self.grant(ALICE, REPO, "DEV")
        self.usr = self.grant(ALICE, OTHER, "USR")
        self.ukey = UniversalKey.seal(ALICE, [self.dev, self.usr])

    def test_loads_its_role_and_the_read_only_usr_grants(self):
        # A DEV also reads what it may read (USR, read-only deploy keys); a USR never gets a DEV key.
        with Session(ALICE, self.reg, self.ukey, "demo", "USR") as s:
            self.assertEqual(s.loaded(), [Statement.fingerprint(self.usr.public)])
            self.assertNotIn(REPO, s.cgs())
        with Session(ALICE, self.reg, self.ukey, "demo", "DEV") as s:
            self.assertEqual(sorted(s.loaded()), sorted([Statement.fingerprint(self.dev.public), Statement.fingerprint(self.usr.public)]))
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
            "ukey without the key": (ALICE, UniversalKey.seal(ALICE, [self.usr]), "DEV", UniversalKeyError),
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



if __name__ == "__main__":
    unittest.main()
