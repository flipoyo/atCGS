"""FakeGitHub: a `GitHub` with the same methods over an in-memory dict (no `gh`, no network)."""

from __future__ import annotations

from atcgs.github import GitHub
from atcgs.session import Session


class FakeGitHub(GitHub):
    """Deploy keys per repository, in memory. The switches reproduce what the real `gh` can answer."""

    def __init__(self, *, logged_in: bool = True, installed: bool = True, admin: bool = True) -> None:
        self.path = "/fake/gh" if installed else None
        self.logged_in, self.admin_of_all = logged_in, admin
        self.fail_add = False  # `add` answers HTTP 422
        self.gone: set[str] = set()  # repositories that answer 404
        self.store: dict[str, list[dict[str, object]]] = {}
        self.calls: list[tuple[str, str]] = []

    def _run(self, *argv: str) -> str:  # never reached: every method is overridden
        raise AssertionError("FakeGitHub runs no program")

    def check(self) -> None:
        if not self.installed():
            raise RuntimeError("gh (GitHub CLI) is not on PATH: run `pixi install` in atCGS, then `pixi run gh auth login`")
        if not self.logged_in:
            raise RuntimeError("gh auth status failed: You are not logged into any GitHub hosts.\n"
                               "  gh is not logged in to GitHub: run `pixi run gh auth login` once")

    def installed(self) -> bool:
        return self.path is not None

    def admin(self, repo: str) -> bool:
        return self.admin_of_all

    def _list(self, repo: str) -> list[dict[str, object]]:
        return self.store.setdefault(Session.repo_path(repo), [])

    def keys(self, repo: str) -> set[str]:
        return {" ".join(str(k["key"]).split()[:2]) for k in self._list(repo)}

    def exists(self, repo: str) -> bool:
        return Session.repo_path(repo) not in self.gone

    def key_ids(self, repo: str) -> dict[str, str]:
        return {" ".join(str(k["key"]).split()[:2]): str(i) for i, k in enumerate(self._list(repo), 1)}

    def remove(self, repo: str, key_id: str) -> None:
        self.calls.append(("remove", Session.repo_path(repo)))
        del self._list(repo)[int(key_id) - 1]

    def add(self, repo: str, title: str, key: str, read_only: bool) -> None:
        if self.fail_add:
            raise RuntimeError("gh api repos failed: HTTP 422: key is already in use")
        self.calls.append(("add", Session.repo_path(repo)))
        self._list(repo).append({"key": key, "title": title, "read_only": read_only})

    def entries(self) -> list[tuple[str, str, bool]]:
        """Every installed key as (repository, title, read_only), sorted."""
        return sorted((repo, str(k["title"]), bool(k["read_only"])) for repo, keys in self.store.items() for k in keys)


__all__ = ["FakeGitHub"]
