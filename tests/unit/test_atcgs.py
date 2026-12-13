"""Offline PRIME CGS frontier regressions (no Git/network/write operations)."""
# ruff: noqa: I001

import argparse
import io
import json
import os
import tomllib
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import lane_stubs  # noqa: F401 - stand-ins for classes of other lanes, until merged; keep it first (ruff: I001 off)
from atcgs import __version__, run
from atcgs.authorization import AUTHORIZE_ENV, Authorization
from atcgs.cli import build_parser
from atcgs.delegation import DelegatedOps
from atcgs.frontier import FRONTIERS, PRIME_CGS, PRIME_G, TRANSITIONS, Evidence, OpFrontier, Unauthorized
from atcgs.legacy import LegacySpelling
from atcgs.mounts import MOUNTS_ENV, CgsMount, MountTable
from atcgs.workspace import Workspace
from ComplexGitSync.cli import _PLANNED_COMMANDS

PIXI_ENV = "PIXI_PROJECT_ROOT"
ROOT = Path(__file__).resolve().parents[2]
PUBLIC_REPO = "github:example/omniscience-public"
PRIVATE_REPO = "github:example/secret-computo-repo"
PUBLIC_COMMIT = "1" * 40
PRIVATE_COMMIT = "abcdef0123456789abcdef0123456789abcdef01"
MOUNTS = f"""
[[mount]]
name = ".omniscience"
repository = "{PUBLIC_REPO}"
ref = "main"
commit = "{PUBLIC_COMMIT}"
policy = "PUBLIC"

[[mount]]
name = ".cgitsync"
repository = "{PRIVATE_REPO}"
ref = "private-branch"
commit = "{PRIVATE_COMMIT}"
policy = "PRIVATE"
writable = true
provenance = "/home/operator/private/ledger"
"""
PRIVATE_MARKERS = (PRIVATE_REPO, "secret-computo-repo", PRIVATE_COMMIT, "private-branch", "/home/operator", ".cgitsync")


def public_mount(**overrides):
    fields = dict(name=".omniscience", repository=PUBLIC_REPO, ref="main", commit=PUBLIC_COMMIT, policy="PUBLIC")
    return CgsMount(**{**fields, **overrides})


def private_mount(**overrides):
    fields = dict(name=".cgitsync", repository=PRIVATE_REPO, ref="main", commit=PRIVATE_COMMIT, policy="PRIVATE")
    return CgsMount(**{**fields, **overrides})


def fake_core(result=42):
    """Patch cgitsync's `main` so a delegated run reaches a Mock, and nothing real runs."""
    core = Mock(return_value=result)
    return core, patch("ComplexGitSync.cli.main", core)


class Cli:
    """Run the entry point with an explicit operator environment."""

    def __init__(self, test, authorize=None, mounts=MOUNTS):
        self.dir = TemporaryDirectory()
        test.addCleanup(self.dir.cleanup)
        self.env = {AUTHORIZE_ENV: authorize or "", PIXI_ENV: str(ROOT)}
        if mounts is not None:
            path = Path(self.dir.name) / "mounts.toml"
            path.write_text(mounts, encoding="utf-8")
            self.env[MOUNTS_ENV] = str(path)
        else:
            self.env[MOUNTS_ENV] = ""

    def __call__(self, *argv, patcher=None):
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, self.env), (patcher or nullcontext()), \
                redirect_stdout(out), redirect_stderr(err):
            code = run(list(argv))
        return code, out.getvalue(), err.getvalue()


class ContractTests(unittest.TestCase):
    def test_prime_g_without_duplicating_engine_protocol(self):
        self.assertEqual(PRIME_G, ("NAME", "NODE", "EDGE", "OP*"))

    def test_constants_match_frozen_spec(self):
        with (ROOT / "spec/contracts.toml").open("rb") as handle:
            spec = tomllib.load(handle)
        self.assertEqual(list(PRIME_CGS), spec["contract"]["prime_cgs"])
        self.assertEqual([list(edge) for edge in TRANSITIONS], spec["opfrontier"]["sequence"])
        self.assertEqual({k: list(v) for k, v in FRONTIERS}, spec["frontiers"])

    def test_exact_frontier_tuples(self):
        self.assertEqual(FRONTIERS, (
            (".poe", (".omniscience", ".cgs", "*G")),
            (".opx", (".cgitsync", ".omniscience", ".gts")),
        ))


class TransitionTests(unittest.TestCase):
    def test_emits_exactly_three_edges(self):
        frontier = OpFrontier()
        self.assertEqual(frontier.emit("OPX", "DEV").as_tuple(), (".gts", "OPX", "DEV", ".cgs"))
        self.assertEqual(frontier.emit("DEV", "USR").as_tuple(), (".cgs", "DEV", "USR", ".toml"))
        self.assertEqual(frontier.emit("USR", "PUB").as_tuple(), (".toml", "USR", "PUB", ".omniscience"))
        self.assertEqual(len(TRANSITIONS), 3)

    def test_emission_is_never_verified(self):
        for src, dst in (("OPX", "DEV"), ("DEV", "USR"), ("USR", "PUB")):
            with self.subTest(edge=(src, dst)):
                self.assertEqual(OpFrontier().emit(src, dst).evidence, Evidence.UNVERIFIED)

    def test_denies_skip_reverse_terminal_and_invented_edges(self):
        for src, dst in (("OPX", "USR"), ("OPX", "PUB"), ("DEV", "OPX"), ("PUB", "USR"),
                         ("PUB", "OPX"), ("OPX", "OPX"), ("opx", "DEV"), ("DEV", "usr")):
            with self.subTest(edge=(src, dst)), self.assertRaises(ValueError):
                OpFrontier().emit(src, dst)

    def test_pub_is_terminal(self):
        self.assertIsNone(OpFrontier().outgoing("PUB"))
        self.assertEqual(OpFrontier().outgoing("USR").as_tuple(), TRANSITIONS[2])


class ParserTests(unittest.TestCase):
    """The command line is argparse: what the old `accept` allowed, the parser allows; the rest it refuses."""

    @staticmethod
    def parse(*argv):
        return build_parser().parse_args(list(argv))

    def test_exactly_four_case_sensitive_layers(self):
        for layer in PRIME_CGS:
            with self.subTest(layer=layer):
                self.assertEqual(self.parse(layer, "mount", "omniscience").layer, layer)
        for layer in ("opx", "Dev", "usr", "pub", "OPX ", "CGS", "*G", ".poe"):
            with self.subTest(layer=layer), self.assertRaises(ValueError):
                self.parse(layer, "mount", "omniscience")

    def test_raw_cgitsync_commands_rejected_at_top_level(self):
        for args in ([], ["bootstrap", "x.cgs"], ["status"], ["view-tree"], ["release", "list"],
                     ["release", "freeze", "msg"], ["push"]):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.parse(*args)

    def test_core_operations_only_behind_opx_dev(self):
        for layer in ("OPX", "DEV"):
            for args in (["bootstrap"], ["initialise"], ["status"], ["view-tree"], ["release", "freeze"],
                         ["release", "list"], ["release", "load"], ["env", "show"], ["env", "check"]):
                with self.subTest(layer=layer, args=args):
                    self.assertEqual(self.parse(layer, *args).path, tuple(args))
        for layer in ("USR", "PUB"):
            for args in (["status"], ["release", "list"], ["bootstrap"], ["env", "show"]):
                with self.subTest(layer=layer, args=args), self.assertRaises(ValueError):
                    self.parse(layer, *args)

    def test_no_invented_operation(self):
        for args in (["DEV", "push"], ["OPX", "release"], ["OPX", "release", "publish"],
                     ["DEV", "gx4g"], ["OPX", ".poe"], ["USR", "*G"], ["OPX", "env"]):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.parse(*args)

    def test_level_public_override_rejected(self):
        for layer in PRIME_CGS:
            for args in (["level=PUBLIC"], ["--level", "PUBLIC"], ["mount", "level=PUBLIC"], ["mount", ".cgitsync"]):
                with self.subTest(layer=layer, args=args), self.assertRaises(ValueError):
                    self.parse(layer, *args)

    def test_each_layer_lists_only_what_it_may_run(self):
        for layer in PRIME_CGS:
            parser = build_parser()
            group = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
            sub = next(a for a in group.choices[layer]._actions if isinstance(a, argparse._SubParsersAction))
            names = set(sub.choices)
            self.assertEqual("answer" in names, layer == "PUB")
            self.assertEqual("init" in names, layer == "OPX")
            self.assertEqual("status" in names, layer in ("OPX", "DEV"))
            self.assertEqual("transition" in names, layer != "PUB")


class OldSpellingTests(unittest.TestCase):
    def test_each_old_spelling_is_refused_with_its_new_form(self):
        for argv, new in ((["OPX"], "OPX transition"), (["DEV"], "DEV transition"), (["USR"], "USR transition"),
                          (["PUB"], "PUB answer"), (["USR", ".omniscience"], "USR mount omniscience"),
                          (["OPX", ".cgitsync"], "OPX mount cgitsync"),
                          (["DEV", "request", "out.json", "github:a/b", "DEV"], "DEV request keys OUT"),
                          (["DEV", "request", "--register", "p=DEV", "o.toml"], "DEV request register OUT.toml"),
                          (["USR", "generate-ukey"], "USR ukey regenerate"),
                          (["USR", "generate-ukey", "--from", "x"], "USR ukey adopt PATH"),
                          (["OPX", "init", "--from", "x"], "OPX ukey adopt PATH")):
            with self.subTest(argv=argv):
                line = LegacySpelling.refusal(argv)
                self.assertTrue(line.startswith("cgs: "), line)
                self.assertIn(f'is now "{new}', line)

    def test_current_spellings_pass(self):
        for argv in (["OPX", "transition"], ["OPX", "request", "keys", "o", "r", "DEV"], ["OPX", "init", "--plan"],
                     ["OPX", "request", "register", "o.toml", "p=DEV"], ["USR", "ukey", "adopt", "x"], ["--version"], []):
            with self.subTest(argv=argv):
                self.assertIsNone(LegacySpelling.refusal(argv))

    def test_run_refuses_with_exit_2_and_asks_nothing(self):
        code, out, err = Cli(self)("OPX")
        self.assertEqual((code, out), (2, ""))
        self.assertIn('"OPX" is now "OPX transition"', err)


class DelegationTests(unittest.TestCase):
    def test_the_allowed_names_are_still_cgitsync_commands(self):
        for name in DelegatedOps.ALLOWED:
            self.assertIn(name, _PLANNED_COMMANDS)

    def test_paths_are_the_leaves_of_the_core_parser(self):
        paths = set(DelegatedOps.paths())
        self.assertTrue({("status",), ("view-tree",), ("bootstrap",), ("initialise",), ("env", "show"),
                         ("env", "check"), ("release", "freeze"), ("release", "list"),
                         ("release", "load")} <= paths)
        self.assertNotIn(("env",), paths)


class AuthorizationTests(unittest.TestCase):
    def test_only_private_layers_can_be_granted(self):
        self.assertEqual(Authorization.from_env({AUTHORIZE_ENV: "OPX, DEV"}).layers, {"OPX", "DEV"})
        for raw in ("USR", "PUB", "OPX,PUB", "opx", "*"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                Authorization.from_env({AUTHORIZE_ENV: raw})

    def test_require(self):
        Authorization(frozenset({"DEV"})).require("DEV")
        for layer in ("OPX", "USR", "PUB"):
            with self.subTest(layer=layer), self.assertRaises(Unauthorized):
                Authorization(frozenset({"DEV"})).require(layer)


class MountTests(unittest.TestCase):
    def test_frozen_policy_binding(self):
        for kwargs in (dict(policy="PRIVATE"), dict(name=".computo"), dict(name=".cgitsync"),
                       dict(name=".gts"), dict(writable=True), dict(writable="false")):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                public_mount(**kwargs)
        self.assertTrue(private_mount(writable=True).writable)

    def test_rejects_mutable_or_unpinned_pointers(self):
        for commit in ("", "main", "HEAD", "1" * 39, "1" * 41, "A" * 40):
            with self.subTest(commit=commit), self.assertRaises(ValueError):
                public_mount(commit=commit)
        for ref in ("", "../main", "-delete", "/etc"):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                public_mount(ref=ref)
        self.assertEqual(public_mount(commit="f" * 64).commit, "f" * 64)

    def test_rejects_local_paths_and_traversal(self):
        for repository in ("github:a/..", "github:../b", "github:a/b/c", "/srv/repo", "../repo",
                           "file:///srv/repo", "ssh://git@github.com/a/b", "https://github.com/a/../b",
                           "https://../a/b", "github:a", "github:a/ b"):
            with self.subTest(repository=repository), self.assertRaises(ValueError):
                public_mount(repository=repository)

    def test_errors_never_echo_private_repository(self):
        for kwargs in (dict(commit="main"), dict(policy="PUBLIC"), dict(ref="../x")):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError) as caught:
                    private_mount(**kwargs)
                self.assertNotIn("secret-computo-repo", str(caught.exception))

    def test_duplicate_and_conflicting_identities(self):
        with self.assertRaises(ValueError):
            MountTable((public_mount(), public_mount(commit="2" * 40)))
        for repository in (PUBLIC_REPO, "https://github.com/Example/omniscience-public.git"):
            with self.subTest(repository=repository), self.assertRaises(ValueError):
                MountTable((public_mount(), private_mount(repository=repository)))

    def test_load_rejects_unknown_or_incomplete_fields(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "mounts.toml"
            for body in ('[[mount]]\nname=".omniscience"\n',
                         MOUNTS + 'level = "PUBLIC"\n',
                         MOUNTS.replace('policy = "PRIVATE"', 'policy = "PRIVATE"\ncredentials = "x"')):
                with self.subTest(body=body[-30:]):
                    path.write_text(body, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        MountTable.load(path)

    def test_private_resolution_requires_authorized_opx_or_dev(self):
        table = MountTable((public_mount(), private_mount()))
        granted = Authorization(frozenset({"OPX", "DEV"}))
        self.assertEqual(table.resolve(".cgitsync", "OPX", granted), private_mount())
        with self.assertRaises(Unauthorized):
            table.resolve(".cgitsync", "DEV", Authorization())
        for layer in ("USR", "PUB"):
            with self.subTest(layer=layer), self.assertRaises(Unauthorized):
                table.resolve(".cgitsync", layer, granted)

    def test_public_resolution_never_falls_back_to_private(self):
        table = MountTable((private_mount(),))
        for layer in PRIME_CGS:
            with self.subTest(layer=layer):
                self.assertIsNone(table.resolve(".omniscience", layer, Authorization()))
        self.assertEqual(table.public_answer()[".omniscience"], {"evidence": "unavailable"})


class EntryPointTests(unittest.TestCase):
    def test_help_is_local(self):
        code, out, _ = Cli(self)("--help")
        self.assertEqual(code, 0)
        self.assertIn("OPX", out)
        self.assertIn("PUB", out)

    def test_version(self):
        code, out, _ = Cli(self)("--version")
        self.assertEqual((code, out.strip()), (0, f"ComplexGraphSync {__version__}"))

    def test_layer_transition_emits_the_edge(self):
        cli = Cli(self)
        for layer, edge in zip(("OPX", "DEV", "USR"), TRANSITIONS):
            with self.subTest(layer=layer):
                code, out, _ = cli(layer, "transition")
                self.assertEqual(code, 0)
                self.assertEqual(json.loads(out), {"layer": layer, "transition": list(edge), "evidence": "unverified"})

    def test_pub_serves_public_answer(self):
        core, patcher = fake_core()
        code, out, _ = Cli(self)("PUB", "answer", patcher=patcher)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {
            "layer": "PUB",
            "frontier": {".poe": [".omniscience", ".cgs", "*G"]},
            "requestable": "*G",
            ".omniscience": {"repository": PUBLIC_REPO, "commit": PUBLIC_COMMIT, "evidence": "unverified"},
        })
        core.assert_not_called()

    def test_pub_without_public_mount_is_unavailable(self):
        code, out, _ = Cli(self, mounts=None)("PUB", "answer")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)[".omniscience"], {"evidence": "unavailable"})

    def test_no_public_output_leaks_private_material(self):
        cli = Cli(self, authorize="OPX,DEV")
        for argv in (["PUB", "answer"], ["USR", "transition"], ["PUB", "mount", "omniscience"],
                     ["USR", "mount", "omniscience"], ["PUB", "mount", "cgitsync"], ["USR", "mount", "cgitsync"]):
            with self.subTest(argv=argv):
                _, out, err = cli(*argv)
                for marker in PRIVATE_MARKERS:
                    self.assertNotIn(marker, out)
                self.assertNotIn(PRIVATE_REPO, err)
                self.assertNotIn('"verified"', out)

    def test_usr_and_pub_denied_private_even_when_owner_authorized(self):
        cli = Cli(self, authorize="OPX,DEV")
        for layer in ("USR", "PUB"):
            with self.subTest(layer=layer):
                code, out, _ = cli(layer, "mount", "cgitsync")
                self.assertEqual((code, out), (3, ""))

    def test_private_mount_for_authorized_operator(self):
        code, out, _ = Cli(self, authorize="DEV")("DEV", "mount", "cgitsync")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["repository"], PRIVATE_REPO)
        self.assertEqual(json.loads(out)["evidence"], "unverified")
        self.assertEqual(Cli(self, authorize="DEV")("OPX", "mount", "cgitsync")[0], 3)

    def test_core_delegation_requires_authorization(self):
        core, patcher = fake_core()
        for layer in ("OPX", "DEV"):
            with self.subTest(layer=layer):
                code, _, err = Cli(self)(layer, "release", "list", patcher=patcher)
                self.assertEqual(code, 3)
                self.assertIn(AUTHORIZE_ENV, err)
        core.assert_not_called()

    def test_authorized_delegation_reaches_existing_cli_unchanged(self):
        core, patcher = fake_core()
        code, _, _ = Cli(self, authorize="OPX")("OPX", "release", "list", "--json", patcher=patcher)
        self.assertEqual(code, 42)
        core.assert_called_once_with(("release", "list", "--json"))

    def test_delegated_tail_never_goes_through_argparse(self):
        core, patcher = fake_core(0)
        cli = Cli(self, authorize="OPX")
        self.assertEqual(cli("OPX", "status", "--json", patcher=patcher)[0], 0)
        core.assert_called_with(("status", "--json"))
        self.assertEqual(cli("OPX", "release", "freeze", "--help", patcher=patcher)[0], 0)
        core.assert_called_with(("release", "freeze", "--help"))

    def test_login_tail_goes_to_the_gate_unchanged(self):
        with patch("atcgs.gate.Login") as login:
            login.OPS = {"OPX": frozenset({"commit"})}
            login.return_value.login.return_value = {"closed": True}
            code, out, _ = Cli(self, authorize="OPX")("OPX", "login", "twin", "commit", "-m", "x")
        self.assertEqual((code, json.loads(out)), (0, {"closed": True}))
        login.return_value.login.assert_called_once_with("OPX", "twin", ("commit", "-m", "x"))

    def test_rejections_exit_with_usage_error(self):
        core, patcher = fake_core()
        cli = Cli(self, authorize="OPX,DEV")
        for argv in (["status"], ["opx"], ["USR", "status"], ["DEV", "push"], []):
            with self.subTest(argv=argv):
                self.assertEqual(cli(*argv, patcher=patcher)[0], 2)
        core.assert_not_called()

    def test_runs_under_pixi_only(self):
        Workspace.require_pixi({PIXI_ENV: str(ROOT)})
        for env in ({}, {PIXI_ENV: ""}, {PIXI_ENV: str(ROOT.parent)}, {PIXI_ENV: str(ROOT / "tests")}):
            with self.subTest(env=env), self.assertRaises(ValueError):
                Workspace.require_pixi(env)
        core, patcher = fake_core()
        cli = Cli(self, authorize="OPX")
        cli.env[PIXI_ENV] = str(ROOT.parent)
        code, out, err = cli("OPX", "env", "show", patcher=patcher)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("Pixi", err)
        core.assert_not_called()

    def test_env_feature_reaches_cgitsync_unchanged(self):
        core, patcher = fake_core(0)
        cli = Cli(self, authorize="DEV")
        self.assertEqual(cli("DEV", "env", "check", "--cgs", ".config/cgs-dev-beta.cgs", patcher=patcher)[0], 0)
        core.assert_called_once_with(("env", "check", "--cgs", ".config/cgs-dev-beta.cgs"))

    def test_invalid_authorization_grant_fails_closed(self):
        core, patcher = fake_core()
        self.assertEqual(Cli(self, authorize="USR")("OPX", "status", patcher=patcher)[0], 2)
        core.assert_not_called()

    def test_quiet_drops_info_and_keeps_warnings(self):
        _, _, err = Cli(self)("OPX", "transition")
        self.assertIn("INFO atcgs.gate: start transition", err)
        code, _, err = Cli(self, authorize="DEV")("--quiet", "USR", "mount", "cgitsync")
        self.assertEqual(code, 3)
        self.assertNotIn("INFO", err)
        self.assertIn("WARNING", err)
        _, _, err = Cli(self)("--quiet", "OPX", "transition")
        self.assertIn("INFO atcgs.audit: transition emitted", err)
        self.assertNotIn("INFO atcgs.gate", err)


if __name__ == "__main__":
    unittest.main()
