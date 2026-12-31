"""The clouds a Claude Code is switched onto, and the hosts it reaches its model at there.

An account of one has its model and its sign-in at that cloud's hosts, made of a region or a
resource, which no profile can name. A session whose permission cuts the network still thinks
there, as it does at Anthropic's own hosts, so each process is started with them among what it
needs beyond that permission (`needs.hosts` of `process.start`).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, NamedTuple
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["CLOUDS", "hosts", "is_on"]


class Cloud(NamedTuple):
    """One of them.

    Attributes:
      switch: The variable that switches Claude Code onto it.
      named: The variable its hosts are named by, and what that is where nothing says it.
      hosts: Its hosts, `{}` standing for that: the model's, and those it signs in at.
      moved: The variable that says its model's API is somewhere else.
    """

    switch: str
    named: tuple[str, str]
    hosts: tuple[str, ...]
    moved: str


_AWS = ("AWS_REGION", "us-east-1")

CLOUDS = (
    Cloud(
        "CLAUDE_CODE_USE_BEDROCK",
        _AWS,
        # The second is where the models of an account are listed, the third where a profile
        # that takes on a role is signed in.
        (
            "bedrock-runtime.{}.amazonaws.com",
            "bedrock.{}.amazonaws.com",
            "sts.{}.amazonaws.com",
        ),
        "ANTHROPIC_BEDROCK_BASE_URL",
    ),
    Cloud(
        "CLAUDE_CODE_USE_VERTEX",
        ("CLOUD_ML_REGION", "us-east5"),
        # The second serves the `global` region, the third trades a sign-in for a token.
        (
            "{}-aiplatform.googleapis.com",
            "aiplatform.googleapis.com",
            "oauth2.googleapis.com",
        ),
        "ANTHROPIC_VERTEX_BASE_URL",
    ),
    Cloud(
        "CLAUDE_CODE_USE_FOUNDRY",
        ("ANTHROPIC_FOUNDRY_RESOURCE", ""),
        ("{}.services.ai.azure.com",),
        "ANTHROPIC_FOUNDRY_BASE_URL",
    ),
    Cloud(
        "CLAUDE_CODE_USE_MANTLE",
        _AWS,
        ("bedrock-mantle.{}.api.aws", "sts.{}.amazonaws.com"),
        "ANTHROPIC_BEDROCK_MANTLE_BASE_URL",
    ),
    Cloud(
        "CLAUDE_CODE_USE_ANTHROPIC_AWS",
        _AWS,
        ("aws-external-anthropic.{}.api.aws", "sts.{}.amazonaws.com"),
        "ANTHROPIC_AWS_BASE_URL",
    ),
    Cloud(
        "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD",
        # The one of them whose hosts have no name of the account's in them.
        ("", "global"),
        ("claude.googleapis.com", "oauth2.googleapis.com"),
        "ANTHROPIC_GOOGLE_CLOUD_BASE_URL",
    ),
)

#: One label of a host's name: a region or a resource that is anything else names no host, as it
#: would name one of its own choosing.
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


def is_on(value: str | None) -> bool:
    """Whether a switch is on, as Claude Code reads one: `0` and `false` are off."""
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def hosts(environ: Mapping[str, str]) -> list[str]:
    """The hosts of every cloud an account is switched onto, each once.

    Args:
      environ: The variables the account signs Claude Code in by. Never a project's settings, nor
        a flow's variables: neither is to open a host.
    """
    found: list[str] = []
    for cloud in CLOUDS:
        if not is_on(environ.get(cloud.switch)):
            continue
        found.append(_place(environ.get(cloud.moved, "")))
        name, otherwise = cloud.named
        named = environ.get(name) or otherwise
        if _LABEL.fullmatch(named):
            found += (one.format(named) for one in cloud.hosts)
    return [one for one in dict.fromkeys(found) if one]


def _place(said: str) -> str:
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
