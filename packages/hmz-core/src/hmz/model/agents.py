"""What an agent is, written down, and what a person may type at its own prompt.

An agent is a CLI, an account, and a model at an effort, or the name of a virtual nous, which
stands for whichever of those its graph comes to. What it may do, the capabilities it
is granted and the skills it carries are not its own to hold: they are the flow's, declared
where the flow declares the agent's role. Where its work lands is not its own either: that is
the environment the flow opens its session in. So this is a shape and the two directions it
goes in, and nothing else -- the same word `-a` takes after the role.

Here, at the bottom, because every end reads it: the interface writes an agent down per
workspace per flow, a command line reads the same file back, the daemon says it over the wire,
and none of them should load every fact about every CLI to split one word.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

__all__ = [
    "Found",
    "How",
    "NativeCommand",
    "Runs",
    "Sigil",
    "parted",
    "read_back",
    "written",
]

#: What an effort is spelled as, in every CLI's own words: words of letters joined by `-` or a
#: space -- `xhigh`, `extra-high`, `swarmmax`, `as configured`. Read wider than any ladder --
#: any case, `_` as a joint -- so that `High` or `x_high` is still an effort, and refused as
#: one off the ladder rather than run as part of a model nobody has. What follows a model's
#: own `:` is something else -- `gateway/mock/first-model`, `8b` -- and stays the model's.
_EFFORT = re.compile(r"[A-Za-z]+(?:[-_ ][A-Za-z]+)*")

#: How a virtual nous may be called.
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")


def parted(said: str) -> tuple[str, str]:
    """What follows an agent's CLI, split into its model and its effort.

    Read from both ends: a model may hold slashes and colons of its own, while an effort never
    does. So the last `:` sets an effort off only where what follows it is spelled as one --
    nothing, or a word -- and is the model's own otherwise: MiniMax Code's
    `custom_provider:gateway/m` is one model, at no effort of its own. A model whose own name
    ends in `:` and a word is written with its effort after it, as `qwen3:latest:auto`.

    Args:
      said: `model[:effort]`.

    Returns:
      The model, and the effort as written: "" where none was, or the `:` had nothing after
      it.
    """
    model, colon, effort = said.rpartition(":")
    if colon and (not effort.strip() or _EFFORT.fullmatch(effort.strip())):
        return model, effort
    return said, ""


class Runs(NamedTuple):
    """What one agent of a flow was set up to run.

    Attributes:
      spec: The agent itself, as `cli/model:effort`, or the name of a virtual nous.
      provider: The account its turns run as, by the name a provider of its CLI was made
        under, or "" to run as this machine is already signed in.
    """

    spec: str
    provider: str = ""


def written(runs: Runs) -> str:
    """One agent as it goes into a file: the word `-a` takes after `<role>=`.

    Args:
      runs: What the agent is.

    Returns:
      `cli@provider/model:effort`, or `cli/model:effort` for one that runs as this machine
      is signed in; a virtual nous is its name alone.
    """
    cli, slash, rest = runs.spec.partition("/")
    if not slash:
        return runs.spec
    account = f"@{runs.provider}" if runs.provider else ""
    return f"{cli}{account}/{rest}"


def read_back(
    said: object, *, harness: Callable[[str], object] | None = None
) -> Runs | None:
    """One agent as it comes back off a file, or None where what is there is not one.

    Read from both ends, as a command line reads one: see :func:`parted`.

    Args:
      said: What the file holds for it.
      harness: What says whether a word is a harness's name, which no virtual nous may be;
        without it, any word a virtual nous could be called is one.

    Returns:
      The agent, or None for an entry written by hand and not the way these are written.
    """
    if not isinstance(said, str) or said.splitlines() != [said]:
        # One line: the settings file's schema has an agent on one.
        return None
    if "/" not in said:
        # A word with no `/` is a virtual nous by name.
        named = bool(_WORD.fullmatch(said)) and not (harness and harness(said))
        return Runs(said) if named else None
    head, slash, rest = said.partition("/")
    cli, at, provider = head.partition("@")
    model, effort = parted(rest)
    if not (slash and cli and model.strip()) or (at and not provider):
        return None
    if any(one.isspace() for one in head):
        # `<harness>[@<account>]` is one word each, as the settings file's schema has it.
        return None
    # No effort is written `auto`, as a line writes it: see `hmz.model.accounts.AUTO`.
    return Runs(f"{cli}/{model}:{effort.strip() or 'auto'}", provider)


#: The characters a native entry is typed after.
Sigil = Literal["/", "$", "!", "@"]

#: How a native entry is served: ``pass`` hands the line to the harness as typed, ``call``
#: has the driver call the harness's own operation for it, ``emulate`` has hmz do what the
#: harness's interface would have, and ``refuse`` turns it away, since only the harness's own
#: interactive interface serves it.
How = Literal["pass", "call", "emulate", "refuse"]


class Found(NamedTuple):
    """One session a harness had of its own, which a chat may list and carry on.

    Here, at the bottom, because what lists one is the harness's driver -- the one that knows
    where its CLI keeps them -- and what holds the list is the runtime: neither is the other's.

    Attributes:
      harness: The CLI that had it.
      ident: What that CLI calls it.
      title: The first line it was told, or "" where its head says none.
      began: When it began, as its log first says, else when its log was last written.
      updated: When its log was last written.
      cwd: Where it worked.
      model: The model it last ran on, or "" where its log says none.
      log: Its log.
    """

    harness: str
    ident: str
    title: str
    began: str
    updated: str
    cwd: str
    model: str
    log: Path


@dataclass(frozen=True, slots=True)
class NativeCommand:
    """One entry of a harness's native catalog: what a chat may type at the agent's prompt.

    Attributes:
      sigil: What it is typed after.
      name: What follows the sigil, `compact` for `/compact`; "" for `!` and `@`, whose
        argument is a command or a path rather than a name.
      about: One line on what it does, for an offer list.
      how: How it is served.
    """

    sigil: Sigil
    name: str
    about: str
    how: How
