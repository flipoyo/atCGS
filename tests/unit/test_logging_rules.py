"""Logging rules of AdditionalSpecs 8.5: no secret in any record, print only in cli.py and prompter.py."""
# ruff: noqa: I001

from __future__ import annotations

import base64
import io
import logging
import re
from pathlib import Path

import lane_stubs  # noqa: F401 - stand-ins for classes of other lanes, until merged; keep it first (ruff: I001 off)
import pytest
from atcgs import Gate
from atcgs.log import Logs
from atcgs.workspace import Workspace
from fakes import FakePrompter

PACKAGE = Path(__file__).resolve().parents[2] / "atcgs"
LOGIN, PASSWORD = "needle-login-7391", "needle-password-5528"


def test_print_only_in_cli_and_prompter():
    offenders = []
    for path in sorted(PACKAGE.glob("*.py")):
        if path.name in ("cli.py", "prompter.py"):
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.match(r"[^#\"']*\bprint\(", line):
                offenders.append(f"{path.name}:{number}")
    assert offenders == []


def test_every_module_has_a_named_logger_and_all():
    for path in sorted(PACKAGE.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if path.name == "__main__.py":
            continue
        assert "__all__" in text, path.name
        if path.name != "__init__.py":
            assert "getLogger(__name__)" in text or "getLogger(" in text, path.name


@pytest.fixture
def captured():
    stream = io.StringIO()
    Logs.configure(quiet=False, stream=stream)
    logging.getLogger("atcgs").setLevel(logging.DEBUG)
    yield stream
    Logs.configure(quiet=False, stream=io.StringIO())


def test_a_whole_gate_logs_no_secret(captured, tmp_path, capsys):
    from atcgs.identity import Identity

    prompter = FakePrompter(LOGIN, PASSWORD)
    me = Identity.derive(LOGIN, PASSWORD)
    forbidden = {LOGIN, PASSWORD}
    for attr in ("seed", "idseed", "_seed"):
        raw = getattr(me, attr, None)
        if isinstance(raw, bytes):
            forbidden |= {raw.hex(), base64.b64encode(raw).decode()}
    env = {"ATCGS_AUTHORIZE": "OPX", "PIXI_PROJECT_ROOT": str(Workspace(None).root)}
    for layer in ("OPX", "USR", "PUB"):
        gate = Gate(layer, env=env, prompter=prompter)
        for call in (gate.transition, gate.answer, lambda: gate.mount("omniscience"), lambda: gate.mount("cgitsync"),
                     lambda: gate.request_keys(tmp_path / "r.json", [("github:a/b", "DEV")]),
                     lambda: gate.user_credential(), lambda: gate.ukey_adopt(tmp_path),
                     lambda: gate.ukey_regenerate(plan_only=True), lambda: gate.init(plan_only=True),
                     lambda: gate.login("twin", ("status",))):
            try:
                call()
            except Exception:  # noqa: BLE001 - refusals are part of what must not leak
                pass
    text = captured.getvalue() + capsys.readouterr().out + capsys.readouterr().err
    assert text, "nothing was logged"
    for secret in forbidden:
        assert secret not in text
    assert "PRIVATE KEY" not in text
