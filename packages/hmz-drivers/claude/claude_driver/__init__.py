"""Humanize's own harness driver of Claude Code: the object its `hmz.toml` names.

Claude Code has every capability of :mod:`hmz.harnessdrivers`, each the record of one: which
models it runs (:mod:`.claude_models`), its transcripts read into a trace
(:mod:`.claude_traces`), the sessions a person had of it for a chat to carry one on, a run's
spending read off its log as it is written, the state it keeps on this machine when its work
is on another, and how a flow's session starts it for the hooks hung on it. Its profile is
:mod:`.claude_profile`; its agent and session are :mod:`.claude_agent`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from hmz.harnessdrivers import Adoption, Flowing, Listing, Mirroring, Tallying

from . import claude_models, claude_traces
from .claude_profile import PROFILE
from .claude_records import serving, tier_of

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.harnessdrivers import Profile
    from hmz.harnessdrivers.engine import AgentConfig, Session

    from .claude_agent import ClaudeCodeAgent, ClaudeCodeAgentConfig

__all__ = ["ClaudeDriver"]

#: What Claude's log calls each kind of token, under the names every kind is counted by.
_KINDS = (
    ("input", "input_tokens"),
    ("output", "output_tokens"),
    ("cache_read", "cache_read_input_tokens"),
    ("cache_write", "cache_creation_input_tokens"),
)

#: Past this, a time a log wrote down as a number is in milliseconds rather than seconds:
#: a hundred billion seconds is three thousand years off, and as many milliseconds 1973.
_MILLISECONDS = 1e11

#: The hook a flow hangs that Claude's `bypassPermissions` would never reach: a
#: :class:`hmz.flows.HookKind`, by its value.
_PERMISSION_REQUEST = "permission_request"


def _kinds(usage: dict[str, Any]) -> dict[str, float]:
    """One row's usage, under the names every kind is counted by.

    Returns:
      Tokens by kind, holding only the kinds the row actually reported -- a kind that is not
      here is one it does not report, which is not the same as one it reports as nothing.
    """
    return {
        kind: float(usage.get(named) or 0) for kind, named in _KINDS if usage.get(named)
    }


def _spent(row: dict[str, Any]) -> tuple[str | None, int, dict[str, float], str | None]:
    """What one row of Claude's log says was spent.

    Claude writes an assistant message with the usage of the request that produced it, and
    names the model on it -- which is how a sub-agent's cheaper model is counted as itself. It
    writes a row per block of a message -- its thinking, its words, each tool it calls -- and
    puts the whole of the request's usage on every one of them, under the one request id; so
    the row says which request it is, and a request said again is counted once.

    Returns:
      The model it names or None, the tokens the request cost, those tokens kind by kind, and
      which request it is, or None where the row does not say.
    """
    message: dict[str, Any] = row.get("message") or {}
    usage: dict[str, Any] = message.get("usage") or {}
    broken = _kinds(usage)
    return (
        str(message.get("model") or "") or None,
        int(sum(broken.values())),
        broken,
        # The message, which every row of it carries and every copy of it keeps, and the
        # request where a row names no message.
        str(message.get("id") or row.get("requestId") or "") or None,
    )


def _moment(said: object) -> float | None:
    """A time a log wrote down, in seconds since the epoch, however that log spells it.

    Args:
      said: What the row says: an ISO 8601 string, or a count of milliseconds -- or of
        seconds, for a count too small to be milliseconds of any year a log was written in.

    Returns:
      The moment, or None for a row that says none or says it in a way not read here. A
      time that names no zone is read as UTC, which is what every one of these logs writes.
    """
    try:
        if isinstance(said, bool):
            return None
        if isinstance(said, int | float):
            return said / 1000 if said > _MILLISECONDS else float(said)
        if isinstance(said, str) and said:
            moment = datetime.fromisoformat(said)
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=UTC)
            return moment.timestamp()
    except (ValueError, OverflowError, OSError):
        # A time nobody could have meant: the row is counted as one nobody can place, and
        # the thread reading the logs goes on reading them.
        return None
    return None


def _written(row: dict[str, Any]) -> float | None:
    """When one row of Claude's log says its request came back, or None where it does not.

    What tells a row of this run from a row of the conversation it was picked up from: a fork
    copies every row as it was, its time included, and those are tokens somebody else spent.
    """
    envelope: dict[str, Any] = row.get("envelope") or {}
    return _moment(row.get("timestamp") or envelope.get("timestamp"))


def _hour(row: dict[str, Any]) -> int:
    """How many of one row's cache writes it says went to a one-hour cache, or nought."""
    message: dict[str, Any] = row.get("message") or {}
    usage: dict[str, Any] = message.get("usage") or {}
    written: object = usage.get("cache_creation")
    if not isinstance(written, dict):
        return 0
    return int(cast("dict[str, Any]", written).get("ephemeral_1h_input_tokens") or 0)


def _served(row: dict[str, Any]) -> str:
    """The service tier one row of Claude's log says its request was served at, "" for none.

    As a message read off the stream says it (:func:`.claude_records.tier_of`); a row that
    says nothing of how it was served is counted at the standard tier.
    """
    message: dict[str, Any] = row.get("message") or {}
    return tier_of(serving(message.get("usage") or {}))


def _stemmed(path: Path) -> str:
    """A session's id, which its transcript is named by."""
    return path.stem


def _configured(config: AgentConfig, hung: frozenset[str]) -> Mapping[str, Any]:
    """Whether a session's Claude is started so that it asks, for the hooks hung.

    Claude's `bypassPermissions` asks nothing, so a PERMISSION_REQUEST hook would never be
    reached at it: while one is hung, it runs at `manual` instead, and Humanize answers every
    request yes unless the hook says no. Read off the hooks the flow hung and nothing else:
    the flow's own hooks on every agent it drives are what reach those hooks, not a reason to
    ask.

    Returns:
      `asks` for a config of Claude Code's own class, and nothing for any other: a stand-in
      for it has no such field to set.
    """
    # By its field rather than its class: a config made before the driver was loaded afresh
    # is of the class it was then.
    if not hasattr(config, "asks"):
        return {}
    return {"asks": _PERMISSION_REQUEST in hung}


class ClaudeDriver:
    """Claude Code: its profile, the agent driving it and its config, and what else it can do."""

    #: Whoever started this process starts every `claude`, builds each its home and holds it.
    starts = "owner"

    profile: Profile = PROFILE

    @property
    def agent(self) -> type[ClaudeCodeAgent]:
        """The class driving it, imported with the engine it is written on."""
        from .claude_agent import ClaudeCodeAgent

        return ClaudeCodeAgent

    @property
    def config(self) -> type[ClaudeCodeAgentConfig]:
        """What that is built from."""
        from .claude_agent import ClaudeCodeAgentConfig

        return ClaudeCodeAgentConfig

    def listing(self) -> Listing:
        """Claude Code's own catalogue, asked of it with a control request."""
        return Listing(read=claude_models.read)

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Session]:
        """The transcripts under `projects/` of its home, and the sub-agents' beside them."""
        return claude_traces.collect(home, workspace, sessions, window)

    def adoption(self) -> Adoption:
        """A transcript per session, named by its id, under the workspace as Claude spells it.

        Carried on in a chat: Claude keeps a session as a file of its own, names it by its id,
        and carries one on from a copy of it.
        """
        return Adoption(
            logs=("projects/{plain}/*.jsonl",), ident=_stemmed, carried=True
        )

    def tallying(self) -> Tallying:
        """Its transcript, read as it is written.

        Claude's ids come from the API, and a session it has resumed or forked writes the
        messages it carried over again under the new name -- which a run reads too, the
        backend having called the session both: so a request's name holds across every log.
        And its log is the one that says which cache writes went to a one-hour cache, and
        which service tier served each request.
        """
        return Tallying(
            kinds=_KINDS,
            spent=_spent,
            written=_written,
            everywhere=True,
            hour=_hour,
            tier=_served,
        )

    def mirroring(self) -> Mirroring:
        """Its home, `.claude.json` beside it, the versions it installs and its Node cache.

        The versions are its runtime besides, every one of them: the one running is the file
        its launcher links to, and the next is where it updates itself to.
        """
        return Mirroring(
            state_paths=(
                "~/.claude",
                "~/.claude.json",
                "~/.local/share/claude",
                "~/.cache/claude-cli-nodejs",
            ),
            programs=_versions,
        )

    def flowing(self) -> Flowing:
        """Started so that it asks while a PERMISSION_REQUEST hook is hung."""
        return Flowing(configure=_configured)


def _versions(program: str, shebang: tuple[str, ...]) -> list[str]:
    """Where its installers keep it: every version, and the local install in its home.

    The native installer keeps each version as one file, `versions/<semver>`; the local
    installer, a package and the script that starts it, in `local` under its home.

    Args:
      program: The program started, or "" for a Claude Code not installed here.
      shebang: The command its `#!` line names, which says nothing here.

    Returns:
      The directories, where those installers made them, or, asked with no program, where they
      would: the local install under `~/.claude` and under the home `CLAUDE_CONFIG_DIR` names.
    """
    del shebang
    homes = (Path.home() / PROFILE.home_dir, PROFILE.directory())
    stores = [
        Path.home() / ".local" / "share" / "claude" / "versions",
        *(home / "local" for home in dict.fromkeys(homes)),
    ]
    return [str(one) for one in stores if not program or one.is_dir()]
