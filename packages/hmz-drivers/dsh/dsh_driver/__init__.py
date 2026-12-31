"""DeepSeek Harness's harness driver: its profile, its agent, and what else hmz asks of it.

DeepSeek Harness is the one harness driven in-process through an SDK, `deepseek_harness`,
rather than as a command line: what says it is installed is that package and the `dotenv` it
reads a project's `.env` with, both the `dsh` extra of hmz, and no program on any PATH
(:class:`~hmz.harnessdrivers.CanInstall`). Its models are the two its official adapter ships,
its SDK having no request that lists them (:class:`~hmz.harnessdrivers.CanListModels`). Its
sessions are JSONL logs under the home it is handed, which a trace reads
(:class:`~hmz.harnessdrivers.CanReadTraces`), a chat lists (:class:`~hmz.harnessdrivers.CanAdopt`)
and a run's spending is tallied off (:class:`~hmz.harnessdrivers.CanTally`). Its home stays on
this machine whatever machine its work is on, and so does the runtime its SDK starts
(:class:`~hmz.harnessdrivers.CanMirror`). And an account of it is made by its own ways, never
by variables of somebody's own (:class:`~hmz.harnessdrivers.CanAccount`).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from hmz.harnessdrivers import (
    Accounting,
    Adoption,
    Installing,
    Listing,
    Mirroring,
    Profile,
    Tallying,
)
from hmz.harnessdrivers.engine import Model

from . import traces
from .profile import PROFILE, SDK

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from hmz.harnessdrivers.engine import Session, Skill

    from .agent import DshAgent, DshAgentConfig

__all__ = ["MODELS", "DshDriver"]

#: The advisory catalogue shipped by the official DeepSeek adapter. Its preview SDK has no
#: model-list request, so where the account names no endpoint this is both what asking it
#: answers and what a first prompt offers before there is a cache to read.
MODELS = ("deepseek-v4-flash", "deepseek-v4-pro")

#: What its log calls each kind of token, under the names every kind is counted by.
_KINDS = (
    ("input", "inputTokens"),
    ("output", "outputTokens"),
    ("cache_read", "cacheReadTokens"),
    ("cache_write", "cacheWriteTokens"),
)

#: Past this, a time a log wrote down as a number is in milliseconds rather than seconds:
#: a hundred billion seconds is three thousand years off, and as many milliseconds 1973.
_MILLISECONDS = 1e11

#: The prefix of the bundled executable the SDK starts rather than the `dsh` CLI: its
#: JSON-RPC runtime, which owns the same durable session state.
_RUNTIME = "dsh-jsonrpc-agent-"


def _models(profile: Profile, _run: Callable[..., str]) -> list[Model]:
    """The advisory catalogue shipped by the official DeepSeek Harness adapter.

    The rc6 Python SDK has no model-list request. These are the two defaults its bundled
    `@deepseek-ai/dsh-llm-deepseek` composition publishes; that adapter also accepts an
    uncatalogued DeepSeek model id when one is named explicitly. An account that sets
    `DEEPSEEK_BASE_URL` is answered by that endpoint instead and never reaches this.

    Args:
      profile: DeepSeek Harness's own.
      _run: Unused because its SDK protocol exposes no catalogue method.

    Returns:
      The official adapter's advisory models, in its own order.
    """
    return [Model(name, profile.efforts, profile.swarms) for name in MODELS]


def _within(path: Path) -> str:
    """A session's id, which the directory its log is in is named by."""
    return path.parent.name


def _kinds(usage: dict[str, Any]) -> dict[str, float]:
    """One row's usage, by kind, holding only the kinds it reported."""
    return {
        kind: float(usage.get(named) or 0) for kind, named in _KINDS if usage.get(named)
    }


def _spent(row: dict[str, Any]) -> tuple[str | None, int, dict[str, float], str | None]:
    """What one row of its log says was spent: an assistant message's usage, and no other's.

    Args:
      row: The row, as read.

    Returns:
      The model that answered, or None where the row does not say; the tokens the request
      cost, nought for a row that is no answer; those tokens by kind; and None, each answer
      being a request of its own.
    """
    if row.get("type") != "assistant/message":
        return None, 0, {}, None
    data: dict[str, Any] = row.get("data") or {}
    message: dict[str, Any] = data.get("message") or {}
    source: dict[str, Any] = message.get("source") or {}
    usage: dict[str, Any] = data.get("usage") or {}
    broken = _kinds(usage)
    return (
        str(source.get("model") or "") or None,
        int(sum(broken.values())),
        broken,
        None,
    )


def _written(row: dict[str, Any]) -> float | None:
    """When one row of its log says it was written, in epoch seconds, or None.

    Its `time`: an ISO 8601 string, or a count of milliseconds -- or of seconds, for a count
    too small to be milliseconds of any year a log was written in. A time that names no
    zone is read as UTC.
    """
    said = row.get("time")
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
        # A time nobody could have meant: the row is counted as one nobody can place.
        return None
    return None


def _ready(where: Path) -> bool:
    """Whether it may be chosen without anybody choosing it: once its account is configured.

    A CLI on PATH is there because somebody installed it, which is a choice about what to
    run agents on. What says DeepSeek Harness is here is a package, which somebody may have
    added for one agent rather than for all of them, and which says nothing about whether
    its local account has been configured: it stays installed and selectable without a key,
    but does not make a new prompt look ready to run.
    """
    from .agent import native_ready

    return native_ready(where)


def _usable(account: Any) -> bool:
    """Whether a turn of it runs under an account: one made by a way of its own, with a key.

    Every one of its ways asks for `DEEPSEEK_API_KEY` -- the key on its own, or a gateway's
    URL and the key that endpoint takes -- and its turns refuse an account made any other way,
    so these are the accounts of it worth offering at all. Read off its profile rather than
    listed, so that a way added there is one offered without this being touched.
    """
    return account.way in {way.name for way in PROFILE.ways} and bool(
        account.env.get("DEEPSEEK_API_KEY", "").strip()
    )


_ACCOUNTING = Accounting(
    ways="own",
    local="uses the credentials and base URL dsh saved, or environment variables",
    unaccounted="the DeepSeek harness needs an API key: add an account to save one, or "
    "set DEEPSEEK_API_KEY and open hmz again",
    usable=_usable,
)


class DshDriver:
    """DeepSeek Harness: the harness driver its `hmz.toml` names."""

    #: The runtime of its SDK is started by whoever started this process, held and placed there.
    starts = "owner"

    profile = PROFILE

    @property
    def agent(self) -> type[DshAgent]:
        """The class driving it, imported with the engine it is written on."""
        from .agent import DshAgent

        return DshAgent

    @property
    def config(self) -> type[DshAgentConfig]:
        """What that is built from."""
        from .agent import DshAgentConfig

        return DshAgentConfig

    def listing(self) -> Listing:
        """Its models: the official adapter's, its SDK listing none."""
        return Listing(read=_models, advisory=MODELS)

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Session]:
        """Its session logs, read into a trace."""
        return traces.collect(home, workspace, sessions, window)

    def adoption(self) -> Adoption:
        """Its own sessions: a log per format generation, and only uncompressed ones.

        Listed, not carried on: its SDK resumes a conversation only in the dsh home it was
        kept under, and a chat's runtime is started in a home of the chat's own.
        """
        return Adoption(
            logs=("sessions/*/*/session.v*.jsonl",),
            ident=_within,
            package="deepseek_harness",
        )

    def tallying(self) -> Tallying:
        """A run's spending, read off its log's assistant messages."""
        return Tallying(kinds=_KINDS, spent=_spent, written=_written)

    def mirroring(self) -> Mirroring:
        """Its home, and the runtime its SDK starts in place of the CLI."""
        return Mirroring(state_paths=("~/.dsh",), launched=(_RUNTIME,))

    def installing(self) -> Installing:
        """Its SDK and `dotenv`, the `dsh` extra, and no program."""
        return Installing(
            modules=("deepseek_harness", "dotenv"),
            missing="DeepSeek Harness is not installed",
            requirement=f"'{SDK}' 'python-dotenv>=1.2.3'",
            programless=True,
            ready=_ready,
        )

    def accounting(self) -> Accounting:
        """Its own ways and the gateway's: no `env` way, its turns refusing any other."""
        return _ACCOUNTING

    def skills(self, where: Path) -> list[Skill]:
        """The skills it would load working in `where`, found as its runtime finds them."""
        from . import skilling

        return skilling.listed(where)
