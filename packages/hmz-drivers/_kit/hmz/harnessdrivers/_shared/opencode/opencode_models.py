"""Which models an opencode runs, or a fork of it: what its `models` command lists, read."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

from hmz.drivers._internal.model.accounts import Model

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.harnessdrivers import Profile

__all__ = ["read_models"]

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
        from .opencode_agent import standalone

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
