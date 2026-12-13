"""Shared test setup (AdditionalSpecs 8.6, S9).

Every test runs with a throwaway UniversalKey folder, register, trees folder, registration and
intake folders, and the `test` KDF profile, so no test reads or writes the real `~/.cgs`, and
none pays the real Argon2id cost. A test that needs other values sets them itself.

The marker `integration` is set here, by folder: on every test under `tests/integration/`, on
none of the others. Nobody writes it by hand.

`tests/` is on the import path (this file sits in it), so a test imports the shared doubles with
`from fakes import FakePrompter` and `from fake_github import FakeGitHub`.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
INTEGRATION = TESTS / "integration"
FIXTURES = TESTS / "fixtures"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """`integration` on what is under tests/integration/, and on nothing else."""
    for item in items:
        under = INTEGRATION in item.path.resolve().parents
        item.own_markers = [mark for mark in item.own_markers if mark.name != "integration"]
        if under:
            item.add_marker(pytest.mark.integration)


@pytest.fixture(autouse=True)
def cgs_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, str]]:
    """The environment a test starts with: temporary folders, KDF profile `test` (S9)."""
    env = {
        "ATCGS_KDF_PROFILE": "test",
        "ATCGS_UKEYS": str(tmp_path / "ukeys"),
        "ATCGS_REGISTER": str(tmp_path / "register"),
        "ATCGS_TREES": str(tmp_path / "trees"),
        "ATCGS_REGISTRATION": str(tmp_path / "registration"),
        "ATCGS_INTAKE": str(tmp_path / "intake"),
    }
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    for name in ("ATCGS_AUTHORIZE", "ATCGS_OPX_PUB", "ATCGS_PROJECT", "ATCGS_MOUNTS", "ATCGS_GLYPHS"):
        monkeypatch.delenv(name, raising=False)
    yield env


@pytest.fixture
def fixtures_dir() -> Path:
    """`tests/fixtures/`, where the genkey UniversalKey copy lives."""
    return FIXTURES


@pytest.fixture
def prompter():
    """A `FakePrompter` with the default login and password (tests/fakes.py, lane L1)."""
    from fakes import FakePrompter

    return FakePrompter()


@pytest.fixture
def github():
    """A `FakeGitHub`: a `GitHub` over an in-memory dict (tests/fake_github.py, lane L4)."""
    from fake_github import FakeGitHub

    return FakeGitHub()
