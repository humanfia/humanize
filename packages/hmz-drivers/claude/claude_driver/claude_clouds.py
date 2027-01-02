"""The clouds a Claude Code is switched onto, and the hosts it reaches its model at there.

An account of one has its model and its sign-in at that cloud's hosts, made of a region or a
resource, which no profile can name. A session whose permission cuts the network still thinks
there, as it does at Anthropic's own hosts, so each process is started with them among what it
needs beyond that permission (`needs.hosts` of `process.start`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.harnessdrivers._shared import clouds
from hmz.harnessdrivers._shared.clouds import FOUNDRY, Cloud, is_on

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["CLOUDS", "hosts", "is_on"]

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
    FOUNDRY,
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


def hosts(environ: Mapping[str, str]) -> list[str]:
    """The hosts of every cloud an account is switched onto, each once.

    Args:
      environ: The variables the account signs Claude Code in by. Never a project's settings, nor
        a flow's variables: neither is to open a host.
    """
    return clouds.hosts(CLOUDS, environ)
