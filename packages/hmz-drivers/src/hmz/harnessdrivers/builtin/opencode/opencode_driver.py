"""Humanize's own opencode driver: the object its `hmz.toml` names.

opencode is driven one ``opencode run`` a turn (:mod:`.opencode_agent`), and is what its
profile says (:mod:`.opencode_profile`). Beyond those, it can be asked which models it runs
(``opencode models``, a model a line), its sessions are read into a trace and listed for a chat
out of the SQLite database it keeps them in (:mod:`.opencode_rows`, :mod:`.opencode_listed`),
and it keeps state of its own in five directories a mirror leaves on this machine. mimocode's
driver is this one under another name (:mod:`hmz.harnessdrivers.builtin.mimo.mimo_driver`),
and takes the model listing from here.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

from hmz.drivers._internal.model.accounts import Model
from hmz.harnessdrivers import Adoption, Listing, Mirroring
from hmz.harnessdrivers.builtin.opencode import opencode_rows
from hmz.harnessdrivers.builtin.opencode.opencode_listed import listed
from hmz.harnessdrivers.builtin.opencode.opencode_profile import DATABASE, PROFILE

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from hmz.harnessdrivers import Profile
    from hmz.harnessdrivers.builtin.opencode.opencode_agent import (
        OpencodeAgent,
        OpencodeAgentConfig,
    )
    from hmz.harnessdrivers.engine import Session

__all__ = ["DATABASE", "OpencodeDriver", "read_models"]

#: What opencode and mimocode write after a model to say how much it holds.
_ABOUT = " — "


def read_models(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """What opencode and mimocode list, verbosely: a model a line, its catalogue entry after it.

    Asked for the entries because a model's variants are in them, and are its own rather than
    its provider's: opencode reads them off models.dev or the config per model, and mimocode
    does since 0.1.17. So a model is said at the rungs of the backend's ladder it has a variant
    of, and at none where it has none -- a turn at a variant it lacks would be a turn told to
    think harder that thinks exactly as hard. A model whose entry says nothing of variants, or
    a CLI that printed no entries at all, is said at the whole ladder, as it was before either
    had any.

    Args:
      profile: The backend's own.
      run: What puts the question.

    Returns:
      One per model, as `provider/id`, at the variants it takes.

    Raises:
      ValueError: If the CLI refuses the plain question too.
    """
    try:
        said = run(["models", "--verbose"])
    except ValueError:
        # A build with no `--verbose` refuses it; asked plainly, it lists names alone.
        from hmz.harnessdrivers.builtin.opencode.opencode_agent import standalone

        args = ["models"]
        if profile.name == "opencode" and standalone(run(["--version"])):
            args.append("--standalone")
        said = run(args)
    found: dict[str, Model] = {}
    named = ""
    decoder = json.JSONDecoder()
    at = 0
    while at < len(said):
        if said[at] == "{":
            try:
                entry, at = decoder.raw_decode(said, at)
            except ValueError:
                at = said.find("\n", at) + 1 or len(said)
                continue
            variants: object = (
                cast("dict[str, object]", entry).get("variants")
                if isinstance(entry, dict)
                else None
            )
            if named and isinstance(variants, dict):
                takes = tuple(one for one in profile.efforts if one in variants)
                found[named] = Model(named, takes, profile.swarms)
            # One entry is the model on the line before it, and nothing after it is.
            named = ""
            continue
        end = said.find("\n", at)
        end = len(said) if end < 0 else end
        line, at = said[at:end], end + 1
        name = line.split(_ABOUT)[0].strip()
        # Every model of these is a provider's, so a line with no provider in it is a line
        # about something else -- a banner, a warning, a blank.
        if "/" in name and not name.startswith(("{", "}", '"')):
            named = name
            found.setdefault(name, Model(name, profile.efforts, profile.swarms))
        elif line.strip():
            named = ""
    return list(found.values())


#: How opencode is asked which models it runs.
_LISTING = Listing(read=read_models)

#: Where its sessions are: rows of its database, none of them carried on in a chat.
_ADOPTION = Adoption(stored=(DATABASE, listed))

#: opencode and mimocode are one program under two names, and each keeps its install, its
#: settings, its cached model catalogue and the database its sessions are rows of in four
#: directories of its own -- and the locks it takes around refreshing that catalogue in a
#: fifth.
_MIRRORING = Mirroring(
    state_paths=(
        "~/.opencode",
        "~/.config/opencode",
        "~/.local/share/opencode",
        "~/.cache/opencode",
        "~/.local/state/opencode",
    )
)


class OpencodeDriver:
    """opencode: its profile, the agent driving it and its config, and what else it can do."""

    profile = PROFILE

    @property
    def agent(self) -> type[OpencodeAgent]:
        """The class driving it, imported with the engine it is written on."""
        from hmz.harnessdrivers.builtin.opencode.opencode_agent import OpencodeAgent

        return OpencodeAgent

    @property
    def config(self) -> type[OpencodeAgentConfig]:
        """What that is built from."""
        from hmz.harnessdrivers.builtin.opencode.opencode_agent import (
            OpencodeAgentConfig,
        )

        return OpencodeAgentConfig

    def listing(self) -> Listing:
        """How it is asked which models it runs: ``opencode models``."""
        return _LISTING

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Session]:
        """Collects the opencode sessions asked for, as :func:`opencode_rows.collect` does."""
        return opencode_rows.collect(
            home, workspace, sessions, window, backend="opencode", database=DATABASE
        )

    def adoption(self) -> Adoption:
        """Where its sessions are: rows of its database."""
        return _ADOPTION

    def mirroring(self) -> Mirroring:
        """What of it stays on this machine: its five directories."""
        return _MIRRORING
