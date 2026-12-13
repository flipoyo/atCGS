"""The documentation follows the code: a command, a login operation or a module the docs do not name fails here.

REFERENCE.md is the operator's reference (TUTOS/operator). Its § 5 table has one row per action of
`pixi run cgs` (the paths of `Gate.ACTIONS`), its § 9 table names every module of the package;
the parser's own `--help` of each layer lists the commands that layer may run. A new command,
operation or module is documented in the same change, or the suite fails.
"""

import io
import re
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from atcgs import Gate
from atcgs.cli import build_parser
from atcgs.frontier import PRIME_CGS
from atcgs.login import Login

ROOT = Path(__file__).resolve().parents[2]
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


def delegated(path: tuple[str, ...]) -> bool:
    """An action that is cgitsync's own (`Gate.delegate`), documented by its operation names."""
    return Gate.ACTIONS[path] == "delegate"


def layer_help(layer: str) -> str:
    out = io.StringIO()
    with redirect_stdout(out):
        try:
            build_parser().parse_args([layer, "--help"])
        except SystemExit:  # argparse prints the help, then exits 0
            pass
    return out.getvalue()


def in_order(words: tuple[str, ...], cell: str) -> bool:
    """Every word of a command path, in order, inside one code span of the cell."""
    pattern = r"`[^`]*" + r"[^`]*".join(rf"\b{re.escape(word)}\b" for word in words) + r"[^`]*`"
    return re.search(pattern, cell) is not None


class CommandReferenceTests(unittest.TestCase):
    def test_every_action_has_its_row_in_reference_section_5(self):
        cells = first_cells(section(5))
        for path in sorted(Gate.ACTIONS):
            if delegated(path):
                continue
            with self.subTest(command=" ".join(path)):
                self.assertTrue(any(in_order(path, cell) for cell in cells),
                                f"REFERENCE.md § 5 has no row for `{' '.join(path)}`")

    def test_every_action_is_in_the_help_of_each_layer_that_may_run_it(self):
        for layer in PRIME_CGS:
            text = layer_help(layer)
            for path, method in sorted(Gate.ACTIONS.items()):
                if layer not in Gate.ALLOWED[method] or delegated(path):
                    continue
                with self.subTest(layer=layer, command=path[0]):
                    self.assertRegex(text, rf"\b{re.escape(path[0])}\b")

    def test_every_login_operation_is_documented(self):
        text = section(5)
        for op in sorted(set().union(*Login.OPS.values())):
            with self.subTest(op=op):
                self.assertRegex(text, rf"`[^`\n]*\b{re.escape(op)}\b[^`\n]*`")

    def test_every_layer_is_a_command_of_the_parser(self):
        for layer in PRIME_CGS:
            with self.subTest(layer=layer):
                self.assertIn(layer, build_parser().format_help())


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
