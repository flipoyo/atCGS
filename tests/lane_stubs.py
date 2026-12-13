"""Stand-ins for the classes other lanes of DevSpecConformity own, until they are merged.

Import this first in a test of L1. For each frozen class (AdditionalSpecs 8.2) it tries the real
module; when the module or the class is missing, it installs a stub with the frozen signature.
After the merge nothing is missing and this file does nothing: delete it then.
"""

from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path
from typing import Mapping


class _Stub:
    """Base of every stub: records its constructor arguments and the calls made on it."""

    calls: list[tuple[str, tuple, dict]] = []

    def __init__(self, *args: object, **kwargs: object) -> None:
        self.args, self.kwargs = args, kwargs

    def _record(self, name: str, *args: object, **kwargs: object) -> dict:
        _Stub.calls.append((f"{type(self).__name__}.{name}", args, kwargs))
        return {"stub": f"{type(self).__name__}.{name}"}


class Workspace(_Stub):
    """Stub of workspace.Workspace."""

    def __init__(self, env: Mapping[str, str] | None = None) -> None:
        self.env = env
        self.root = Path(__file__).resolve().parents[1]

    def opx_pub(self) -> bytes:
        return b"\0" * 32

    def universal_path(self, uid: str) -> Path:
        return Path("/nonexistent-ukeys") / f"{uid}.ukey"

    @staticmethod
    def require_pixi(env: Mapping[str, str] | None = None) -> None:
        import os

        root = (os.environ if env is None else env).get("PIXI_PROJECT_ROOT", "")
        if not root or Path(root).resolve() != Path(__file__).resolve().parents[1]:
            raise ValueError("run under Pixi only: pixi run cgs ...")


class AccessDesk(_Stub):
    """Stub of access.AccessDesk."""

    def request_keys(self, layer, out, pairs):
        return self._record("request_keys", layer, out, pairs)

    def request_register(self, layer, out, ask, name=""):
        return self._record("request_register", layer, out, ask, name)

    def admit(self, authorization, request):
        return self._record("admit", request)

    def enrol(self, authorization, request):
        return self._record("enrol", request)

    def revoke(self, authorization, uid, repo=None):
        return self._record("revoke", uid, repo)

    def publish(self, authorization):
        return self._record("publish")


class Login(_Stub):
    """Stub of login.Login."""

    OPS = {"USR": frozenset({"status", "fetch", "pull"}),
           "DEV": frozenset({"status", "fetch", "pull", "commit", "push"}),
           "OPX": frozenset({"status", "fetch", "pull", "commit", "push", "promote", "tag"})}

    def login(self, layer, twin, op=()):
        return self._record("login", layer, twin, tuple(op))

    def promote(self, layer, twin, directory, source, target):
        return self._record("promote", layer, twin, directory, source, target)


class GitHub(_Stub):
    """Stub of github.GitHub."""


class CredentialReport(_Stub):
    """Stub of credential.CredentialReport."""

    @staticmethod
    def discover(base=None):
        return []

    @staticmethod
    def collect(identity, ukey, trees, opx_pub, prober=None):
        return {"uid": identity.uid, "ok": True, "ukey": {}}

    @staticmethod
    def probe_github(*args, **kwargs):
        return None

    @staticmethod
    def render(report):
        return f"uid {report['uid']}"


class UkeyRecovery(_Stub):
    """Stub of ukeygen.UkeyRecovery."""

    def adopt(self, identity, source):
        return self._record("adopt", source)

    def regenerate(self, identity, *, trees=None, out=None, plan_only=False, assume_yes=False):
        return self._record("regenerate", trees=trees, out=out, plan_only=plan_only)


class OwnerInit(_Stub):
    """Stub of ownerinit.OwnerInit."""

    def run(self, authorization, project=None, *, plan_only=False):
        authorization.require("OPX")
        return self._record("run", project, plan_only=plan_only)


class Onboarding(_Stub):
    """Stub of onboard.Onboarding."""

    def run(self, authorization, list_path, *, plan_only=False):
        authorization.require("OPX")
        return self._record("run", list_path, plan_only=plan_only)


class Intake(_Stub):
    """Stub of registration.Intake."""

    def run(self, folder=None):
        return self._record("run", folder)


_FROZEN = {
    "atcgs.workspace": Workspace, "atcgs.access": AccessDesk, "atcgs.login": Login, "atcgs.github": GitHub,
    "atcgs.credential": CredentialReport, "atcgs.ukeygen": UkeyRecovery, "atcgs.ownerinit": OwnerInit,
    "atcgs.onboard": Onboarding, "atcgs.registration": Intake,
}


def install() -> list[str]:
    """Install a stub for every frozen class that is not importable; return the stubbed module names."""
    stubbed = []
    for module_name, cls in _FROZEN.items():
        try:
            real = importlib.import_module(module_name)
            if hasattr(real, cls.__name__):
                continue
        except Exception:  # noqa: BLE001 - an old module of 1.14.1 that no longer imports
            sys.modules.pop(module_name, None)
        stub = types.ModuleType(module_name)
        setattr(stub, cls.__name__, cls)
        sys.modules[module_name] = stub
        stubbed.append(module_name)
    from atcgs.identity import Identity

    if not hasattr(Identity, "derive"):
        from atcgs import identity as old

        Identity.derive = classmethod(lambda cls, login, password, profile=None: old.derive(login, password, profile))  # type: ignore[attr-defined]
        stubbed.append("atcgs.identity.Identity.derive")
    return stubbed


STUBBED = install()
