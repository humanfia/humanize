"""The clouds a CLI is switched onto, and the hosts it reaches its model at there.

An account of one has its model and its sign-in at that cloud's hosts, made of a region or a
resource, which no profile can name. A session whose permission cuts the network still thinks
there, as it does at its vendor's own hosts, so each process is started with them among what it
needs beyond that permission (`needs.hosts` of `process.start`). So it is with the host that a
user's configuration of the CLI has a model at, which :func:`place` reads out of its address.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, NamedTuple
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

__all__ = ["FOUNDRY", "Cloud", "hosts", "is_on", "place"]


class Cloud(NamedTuple):
    """One of them.

    Attributes:
      switch: The variable that switches a CLI onto it.
      named: The variable its hosts are named by, and what that is where nothing says it.
      hosts: Its hosts, `{}` standing for that: the model's, and those it signs in at.
      moved: The variable that says its model's API is somewhere else.
    """

    switch: str
    named: tuple[str, str]
    hosts: tuple[str, ...]
    moved: str


#: Azure's, which more than one CLI is switched onto by the same variables.
FOUNDRY = Cloud(
    "CLAUDE_CODE_USE_FOUNDRY",
    ("ANTHROPIC_FOUNDRY_RESOURCE", ""),
    ("{}.services.ai.azure.com",),
    "ANTHROPIC_FOUNDRY_BASE_URL",
)

#: One label of a host's name: a region or a resource that is anything else names no host, as it
#: would name one of its own choosing.
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


def is_on(value: str | None) -> bool:
    """Whether a switch is on, as a CLI reads one: `0` and `false` are off."""
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def hosts(clouds: Iterable[Cloud], environ: Mapping[str, str]) -> list[str]:
    """The hosts of every cloud an account is switched onto, each once.

    Args:
      clouds: Those the CLI can be switched onto.
      environ: The variables the account signs it in by. Never a project's settings, nor
        a flow's variables: neither is to open a host.
    """
    found: list[str] = []
    for cloud in clouds:
        if not is_on(environ.get(cloud.switch)):
            continue
        found.append(place(environ.get(cloud.moved, "")))
        name, otherwise = cloud.named
        named = environ.get(name) or otherwise
        if _LABEL.fullmatch(named):
            found += (one.format(named) for one in cloud.hosts)
    return [one for one in dict.fromkeys(found) if one]


def place(said: str) -> str:
    """The host an address names, with the port where it names one, or "" for none."""
    said = said.strip()
    try:
        split = urlsplit(said if "://" in said else f"//{said}")
        host, port = (split.hostname or "").rstrip("."), split.port
    except ValueError:
        return ""
    if any(one.isspace() or not one.isprintable() for one in host):
        return ""
    if not host or port is None:
        return host
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
