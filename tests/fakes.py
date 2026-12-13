"""Shared doubles for the tests: a Prompter that never touches a terminal."""

from __future__ import annotations

from typing import Mapping, Sequence

from atcgs.identity import Identity


class FakePrompter:
    """A `Prompter` with a known login and password; records what it was asked and shown."""

    def __init__(self, login: str = "alice", password: str = "correct horse",
                 confirms: Sequence[bool] = (True,)) -> None:
        self.login = login
        self.password = password
        self.confirms = list(confirms)
        self.shown: list[Mapping[str, object]] = []
        self.questions: list[str] = []
        self.asked: list[str] = []

    def identity(self, who: str, confirm: bool = False) -> Identity:
        """Derive the identity of the known login and password."""
        self.asked.append(who)
        return Identity.derive(self.login, self.password)

    def show(self, plan: Mapping[str, object]) -> None:
        """Record the plan."""
        self.shown.append(plan)

    def confirm(self, question: str) -> bool:
        """Answer from `confirms`, the last answer repeating."""
        self.questions.append(question)
        index = min(len(self.questions) - 1, len(self.confirms) - 1)
        return self.confirms[index]
