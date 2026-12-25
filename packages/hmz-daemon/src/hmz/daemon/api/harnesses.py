"""`harnesses.*`: the harnesses of the daemon's machine, as a client needs to know them.

Where each harness finds its user's skills, which is what `hmz skill` writes the hmz skill
into: read off each harness's profile, whose globs are written down nowhere else, under the
homes the harnesses' own variables move. Names and paths and nothing more: no skill is read,
and none is written -- what goes into those folders is the client's to write.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.daemon._internal.rpc import Call, Handler

__all__ = ["METHODS", "skills"]


def skills() -> list[dict[str, Any]]:
    """Every harness there is, and where it finds its user's skills.

    Returns:
      One entry a harness, in the order the harnesses are listed: its name, every name a
      command line may call it by, whether it is installed on this machine, and the skills
      folders it loads its user's skills from, whole, in the order that makes the first its
      own -- its home's before the configuration directory's, and those harnesses share
      under the user's home after both. A harness that can be given no skills has none.
    """
    from hmz.coganchor import backends
    from hmz.coganchor.agents.skills import CARD

    under = f"/*/{CARD}"
    found: list[dict[str, Any]] = []
    for profile in backends.profiles():
        folders = [
            str(root() / pattern.removesuffix(under))
            for root, globs in (
                (profile.directory, profile.skills),
                (profile.configuration, profile.config),
                (Path.home, profile.shared),
            )
            for pattern in globs
            if pattern.endswith(under)
        ]
        found.append(
            {
                "harness": profile.name,
                "aliases": list(profile.aliases),
                "installed": backends.program(profile.name) is not None,
                "folders": folders,
            }
        )
    return found


def _skills(_: Call) -> dict[str, Any]:
    return {"harnesses": skills()}


#: Each method of the family, by name.
METHODS: Mapping[str, Handler] = {"harnesses.skills": _skills}
