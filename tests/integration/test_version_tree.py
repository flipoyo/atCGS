"""No stale 0.0.0 literal in atCGS's tracked files (needs git, so an integration test)."""

import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STALE = re.compile(r"\b0\.0\.0\b")
SELF = {Path(__file__).name, "test_version.py"}  # both name the literal on purpose


class StaleVersionTests(unittest.TestCase):
    def test_no_stale_version_literal(self):
        # atCGS's own tracked files only: the nested repositories (ComplexGitSync, the
        # .agent mounts) carry their own versions, and some links point into absent mounts.
        tracked = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True)
        for path in sorted(ROOT / name for name in tracked.stdout.decode().split("\0") if name):
            if path.suffix not in {".py", ".md", ".toml", ".json", ".c", ".cgs"} or path.name in SELF \
                    or not path.is_file():
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                with self.subTest(path=str(path.relative_to(ROOT)), line=number):
                    self.assertIsNone(STALE.search(line), line)


if __name__ == "__main__":
    unittest.main()
