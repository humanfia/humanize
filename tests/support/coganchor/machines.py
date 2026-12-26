"""Stand-in `subprocess.run` and `hmz.coganchor.check` doubles for machine unit tests."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from hmz.coganchor import AnchorConfig


@dataclass
class Rule:
    """What one command answers with: each answer once, and the last one from then on."""

    words: tuple[str, ...]
    answers: list[tuple[int, str, str]]
    timeout: bool = False
    then: Callable[[list[str]], None] | None = None


def holds(argv: Sequence[str], words: Sequence[str]) -> bool:
    """Whether `words` are in `argv`, one after another."""
    n = len(words)
    return any(
        list(argv[at : at + n]) == list(words) for at in range(len(argv) - n + 1)
    )


#: The options of what is started here that take no value.
_BARE = frozenset({"--detach", "--privileged", "--quiet", "--rm", "--ssh"})


def operands(argv: Sequence[str], *command: str) -> list[str]:
    """What `docker` or `container` reads as no option of `command`: an image and what follows.

    Read as they read it, an option that takes a value taking the word after it: what starts
    with `-` is an option until the first word that is none, or until `--`.
    """
    at = next(n for n in range(len(argv)) if tuple(argv[n:])[: len(command)] == command)
    words = list(argv[at + len(command) :])
    while words and words[0].startswith("-") and words[0] != "-":
        option = words.pop(0)
        if option == "--":
            break
        if "=" not in option and option not in _BARE:
            words.pop(0)
    return words


@dataclass
class Runs:
    """Stands in for `subprocess.run`: records every argv, answers by rules."""

    calls: list[list[str]] = field(default_factory=list[list[str]])
    #: What each call was given on its stdin, or None, in the order of `calls`.
    given: list[str | None] = field(default_factory=list[str | None])
    rules: list[Rule] = field(default_factory=list[Rule])
    #: Commands that are not on `PATH`.
    absent: set[str] = field(default_factory=set[str])

    def on(
        self,
        *words: str,
        out: str = "",
        err: str = "",
        status: int = 0,
        timeout: bool = False,
        then: Callable[[list[str]], None] | None = None,
    ) -> Rule:
        rule = Rule(words, [(status, out, err)], timeout, then)
        self.rules.append(rule)
        return rule

    def __call__(
        self, argv: Sequence[str], **kwargs: Any
    ) -> subprocess.CompletedProcess[Any]:
        said = [str(one) for one in argv]
        self.calls.append(said)
        self.given.append(kwargs.get("input"))
        for rule in reversed(self.rules):
            if not holds(said, rule.words):
                continue
            if rule.then is not None:
                rule.then(said)
            if rule.timeout:
                raise subprocess.TimeoutExpired(said, kwargs.get("timeout") or 0)
            status, out, err = (
                rule.answers[0] if len(rule.answers) == 1 else rule.answers.pop(0)
            )
            return subprocess.CompletedProcess(said, status, *_as(kwargs, out, err))
        return subprocess.CompletedProcess(said, 0, *_as(kwargs, "", ""))

    def called(self, *words: str) -> list[list[str]]:
        return [one for one in self.calls if holds(one, words)]


def _as(asked: dict[str, Any], *said: str) -> tuple[str | bytes, ...]:
    """What was said, as text where it was asked for as text and as bytes otherwise."""
    if asked.get("text") or asked.get("universal_newlines") or asked.get("encoding"):
        return said
    return tuple(one.encode() for one in said)


@dataclass
class Handshake:
    """Stands in for `hmz.coganchor.check`: what each target says it is."""

    platform: str = "linux"
    asked: list[AnchorConfig] = field(default_factory=list["AnchorConfig"])
    fails: Exception | None = None

    def __call__(self, config: AnchorConfig | None = None) -> dict[str, Any]:
        assert config is not None
        self.asked.append(config)
        if self.fails is not None:
            raise self.fails
        return {"platform": self.platform}
