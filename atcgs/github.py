"""GitHub, through `gh`: the few calls the Owner's routines need (deploy keys, admin rights, a repository's presence).

Reads are free; `add` and `remove` are the only writes. No token is read or kept here: `gh` holds its own login.
"""

from __future__ import annotations

import logging
import shutil
import subprocess

from atcgs.log import AUDIT
from atcgs.session import Session

LOG = logging.getLogger(__name__)


class GitHub:
    """The GitHub calls onboarding, `OPX init` and `ukey regenerate` need; a double replaces it in the tests."""

    def __init__(self) -> None:
        self.path = shutil.which("gh")
        self._keys: dict[str, set[str]] = {}

    def _run(self, *argv: str) -> str:
        if self.path is None:
            raise RuntimeError("gh (GitHub CLI) is not on PATH: run `pixi install` in atCGS, then `pixi run gh auth login`")
        LOG.info("gh %s", " ".join(argv[:2]))  # the program and its subcommand, never a field or a key
        done = subprocess.run([self.path, *argv], capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError(f"gh {' '.join(argv[:2])} failed: {(done.stderr or done.stdout).strip()}")
        return done.stdout

    def check(self) -> None:
        """Whether `gh` is on PATH and logged in.

        Raises:
            RuntimeError: `gh` is missing or not logged in to GitHub.
        """
        try:
            self._run("auth", "status")
        except RuntimeError as exc:
            if self.path is None:
                raise
            raise RuntimeError(f"{exc}\n  gh is not logged in to GitHub: run `pixi run gh auth login` once") from None

    def admin(self, repo: str) -> bool:
        """Whether the logged-in user administers *repo* (a `github:owner/name` or `owner/name`)."""
        return self._run("api", f"repos/{Session.repo_path(repo)}", "--jq", ".permissions.admin").strip() == "true"

    def keys(self, repo: str) -> set[str]:
        """The deploy keys of *repo*, as `type material` (the comment is dropped); read once, then remembered."""
        if repo not in self._keys:
            out = self._run("api", f"repos/{Session.repo_path(repo)}/keys", "--paginate", "--jq", ".[].key")
            self._keys[repo] = {" ".join(line.split()[:2]) for line in out.splitlines() if line.strip()}
        return self._keys[repo]

    def exists(self, repo: str) -> bool:
        """Whether the repository is still on GitHub (a 404 is False; any other failure is raised)."""
        try:
            self._run("api", f"repos/{Session.repo_path(repo)}", "--jq", ".id")
        except RuntimeError as exc:
            if "404" in str(exc) or "Not Found" in str(exc):
                return False
            raise
        return True

    def key_ids(self, repo: str) -> dict[str, str]:
        """key material -> deploy key id, for the repositories you administer."""
        out = self._run("api", f"repos/{Session.repo_path(repo)}/keys", "--paginate", "--jq", r'.[] | "\(.id) \(.key)"')
        return {" ".join(line.split()[1:3]): line.split()[0] for line in out.splitlines() if line.strip()}

    def remove(self, repo: str, key_id: str) -> None:
        """Delete one deploy key of *repo* by its id."""
        self._run("api", "-X", "DELETE", f"repos/{Session.repo_path(repo)}/keys/{key_id}")
        self._keys.pop(repo, None)
        AUDIT.info("deploy key removed repo=%s id=%s", Session.repo_path(repo), key_id)

    def add(self, repo: str, title: str, key: str, read_only: bool) -> None:
        """Install a public key as a deploy key of *repo*, read-only or with write access."""
        self._run("api", f"repos/{Session.repo_path(repo)}/keys", "-f", f"title={title}", "-f", f"key={key}",
                  "-F", f"read_only={'true' if read_only else 'false'}")
        self._keys.setdefault(repo, set()).add(" ".join(key.split()[:2]))
        AUDIT.info("deploy key added repo=%s read_only=%s", Session.repo_path(repo), read_only)


__all__ = ["GitHub"]
