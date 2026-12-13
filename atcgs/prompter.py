"""Who asks the human: the only code that calls getpass or input (S1)."""

from __future__ import annotations

import getpass
import json
import logging
from typing import Mapping, Protocol

from atcgs.identity import Identity

LOG = logging.getLogger(__name__)

__all__ = ["ConsolePrompter", "Prompter"]


class Prompter(Protocol):
    """What the Gate needs from a person: an identity, a plan shown, a yes or no."""

    def identity(self, who: str, confirm: bool = False) -> Identity:
        """Ask a login and a password (twice when *confirm*) and derive the Identity."""
        ...

    def show(self, plan: Mapping[str, object]) -> None:
        """Write a plan or a table to stdout."""
        ...

    def confirm(self, question: str) -> bool:
        """Ask a yes or no question."""
        ...


class ConsolePrompter:
    """The terminal prompter: getpass for secrets, stdout for plans, input for answers."""

    def identity(self, who: str, confirm: bool = False) -> Identity:
        """Ask the login and password; a mismatch of the two passwords is a ValueError."""
        login = getpass.getpass(f"{who} login: ")
        password = getpass.getpass(f"{who} password: ")
        if confirm and getpass.getpass(f"{who} password again: ") != password:
            raise ValueError("the two passwords differ")
        return Identity.derive(login, password)

    def show(self, plan: Mapping[str, object]) -> None:
        """Print the plan as JSON, indent 2."""
        print(json.dumps(plan, indent=2, ensure_ascii=False))

    def confirm(self, question: str) -> bool:
        """True when the answer is y or yes."""
        return input(question).strip().lower() in ("y", "yes")
