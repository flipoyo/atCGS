"""Unit tests touch no network and start no program (AdditionalSpecs 8.6).

An autouse fixture makes `socket.connect` and `subprocess.Popen` raise, so a unit test that
reaches ssh, sshd, git, `gh` or the network fails by name instead of passing by luck. Such a
test belongs in `tests/integration/`, or is split so that its pure part stays here.
"""

from __future__ import annotations

import socket
import subprocess

import pytest


def _refused(what: str):
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError(f"a unit test may not {what}: move it to tests/integration/")

    return refuse


@pytest.fixture(autouse=True)
def no_network_no_subprocess(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket.socket, "connect", _refused("open a network connection"))
    monkeypatch.setattr(socket.socket, "connect_ex", _refused("open a network connection"))
    monkeypatch.setattr(socket, "create_connection", _refused("open a network connection"))
    monkeypatch.setattr(subprocess.Popen, "__init__", _refused("start a subprocess"))
