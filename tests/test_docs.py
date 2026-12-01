"""The documentation follows the code: a verb, a login operation or a module the docs do not name fails here.

REFERENCE.md is the operator's reference (TUTOS/operator). Its § 5 table has one row per verb of
`pixi run cgs`, its § 9 table names every module of the package; `--help` (USAGE) lists every
verb too. A new verb, operation or module is documented in the same change, or the suite fails.
"""

import re
import unittest
from pathlib import Path

from atcgs import IDENTITY_VERBS, LOGIN_OPS, PRIME_CGS, USAGE

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "TUTOS" / "operator" / "REFERENCE.md"


def section(number: int) -> str:
    """The text of `## <number>. ...` in REFERENCE.md, up to the next `## `."""
    text = REFERENCE.read_text(encoding="utf-8")
    start = re.search(rf"^## {number}\. .*$", text, re.MULTILINE)
    assert start is not None, f"REFERENCE.md has no section {number}"
    end = re.search(r"^## ", text[start.end():], re.MULTILINE)
    return text[start.end(): start.end() + end.start() if end else len(text)]


def first_cells(table_text: str) -> list[str]:
    return [line.split("|")[1] for line in table_text.splitlines() if line.startswith("| `")]


class CommandReferenceTests(unittest.TestCase):
    def test_every_identity_verb_has_its_row_in_reference_section_5(self):
        cells = first_cells(section(5))
        for verb in sorted(IDENTITY_VERBS):
            with self.subTest(verb=verb):
                self.assertTrue(any(re.search(rf"`[^`]*\b{re.escape(verb)}\b", cell) for cell in cells),
                                f"REFERENCE.md § 5 has no row for `{verb}`")

    def test_every_identity_verb_is_in_the_help(self):
        for verb in sorted(IDENTITY_VERBS):
            with self.subTest(verb=verb):
                self.assertRegex(USAGE, rf"\b{re.escape(verb)}\b")

    def test_every_login_operation_is_documented(self):
        text = section(5)
        for op in sorted(set().union(*LOGIN_OPS.values())):
            with self.subTest(op=op):
                self.assertRegex(text, rf"`[^`\n]*\b{re.escape(op)}\b[^`\n]*`")

    def test_every_selector_is_in_the_help(self):
        for layer in PRIME_CGS:
            with self.subTest(layer=layer):
                self.assertIn(layer, USAGE)


class LayoutReferenceTests(unittest.TestCase):
    def test_every_module_is_named_in_reference_section_9(self):
        text = section(9)
        for module in sorted((ROOT / "atcgs").glob("*.py")):
            if module.stem.startswith("__"):
                continue
            with self.subTest(module=module.stem):
                self.assertIn(f"`{module.stem}`", text)

    def test_every_script_is_named_in_reference_section_9(self):
        text = section(9)
        for script in sorted((ROOT / "scripts").glob("*.py")):
            with self.subTest(script=script.name):
                self.assertIn(f"`{script.name}`", text)

    def test_every_tracked_cgs_file_is_named_in_reference_section_9(self):
        text = section(9)
        for path in [*sorted((ROOT / ".config").glob("*.cgs")), *sorted((ROOT / "examples").glob("*.cgs"))]:
            with self.subTest(cgs=path.name):
                self.assertIn(path.name, text)


if __name__ == "__main__":
    unittest.main()
