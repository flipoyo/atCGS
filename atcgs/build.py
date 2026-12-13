"""The build name, from pixi.toml [tool.cgs], and the commit subject built on it."""

from __future__ import annotations

import logging
import re
import tomllib
from pathlib import Path

LOG = logging.getLogger(__name__)

__all__ = ["Build"]

_ROOT = Path(__file__).resolve().parents[1]


class Build:
    """The build name and the commit subject."""

    @staticmethod
    def name(manifest: Path | None = None) -> str:
        """Build name from pixi.toml [tool.cgs]: build-name, else lower-case(project); ValueError if none."""
        with (manifest or _ROOT / "pixi.toml").open("rb") as handle:
            meta = tomllib.load(handle).get("tool", {}).get("cgs", {})
        name = meta.get("build-name") or meta.get("project", "").lower()
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", name):
            raise ValueError("pixi.toml [tool.cgs] needs a project or a build-name")
        return name

    @staticmethod
    def commit_subject(summary: str) -> str:
        """Commit subject <build-name>-<version> <summary>, as in cgs-1.14.1."""
        from atcgs import __version__

        return f"{Build.name()}-{__version__} {summary}"
