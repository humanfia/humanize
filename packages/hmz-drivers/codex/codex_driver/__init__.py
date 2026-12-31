"""Codex's harness driver: its profile, its agent, and what else Humanize asks of it.

The agent is :class:`~.agent.CodexAgent`, every turn on
`codex app-server`. Beside it, each capability says one more thing Humanize does with it:

- which models it runs, read off `codex debug models` (:class:`~hmz.harnessdrivers.CanListModels`);
- its rollouts read into a trace (:class:`~hmz.harnessdrivers.CanReadTraces`);
- the sessions a person had of it, listed and carried on in a chat
  (:class:`~hmz.harnessdrivers.CanAdopt`);
- what a run spent, read off its rollout's per-response records as it is written
  (:class:`~hmz.harnessdrivers.CanTally`);
- its home and the programs of its runtime, kept on this machine when its work is on another
  (:class:`~hmz.harnessdrivers.CanMirror`);
- the approval policy and the feature a flow's hooks start it with
  (:class:`~hmz.harnessdrivers.CanHarnessFlows`).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final, cast

from hmz.harnessdrivers import (
    Adoption,
    Flowing,
    Listing,
    Mirroring,
    Profile,
    Tallying,
)
from hmz.harnessdrivers.engine import Model, loaded, rungs

from . import runtime, traces
from .profile import PROFILE

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from hmz.harnessdrivers.engine import AgentConfig, Session

    from .agent import CodexAgent
    from .config import CodexAgentConfig

__all__ = ["ASKING_FEATURE", "UNTRUSTED", "CodexDriver"]


# ------------------------------------------------------------------------------ its models

#: What codex marks the models it offers with. It has others it does not offer, and a list of
#: what can be chosen is the ones it lists.
_LISTED = "list"


def _models(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """Codex's own catalogue, which it renders as JSON and says the efforts in.

    Args:
      profile: Codex's own.
      run: What puts the question.

    Returns:
      One per model it offers, at the reasoning levels it said that model takes.

    Raises:
      ValueError: If what it rendered cannot be read.
    """
    said = loaded(run(["debug", "models"]))
    found: list[Model] = []
    for one in cast("list[Any]", said.get("models") or []):
        model = cast("dict[str, Any]", one)
        # It has models it does not offer -- a review model of its own, the open ones -- and
        # a list of what can be chosen is the ones it says can be.
        if model.get("visibility") != _LISTED:
            continue
        levels = [
            cast("dict[str, Any]", rung).get("effort")
            for rung in cast("list[Any]", model.get("supported_reasoning_levels") or [])
        ]
        found.append(
            Model(str(model.get("slug") or ""), rungs(profile, levels), profile.swarms)
        )
    return found


# ------------------------------------------------------------------------- its sessions

#: A rollout's name, past the moment its thread was started: the thread's id.
_ROLLOUT = re.compile(r"rollout-\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d-(.+)")


def _rolled(path: Path) -> str:
    """The id of a Codex rollout, named for the moment it opened and then the id."""
    named = _ROLLOUT.fullmatch(path.stem)
    return named[1] if named else ""


# ---------------------------------------------------------------------- what it spends

#: What its rollout calls each kind of token. Its `input_tokens` has the cached reads and the
#: cache writes inside it, so each is taken back out rather than paid for twice.
_KINDS = (
    ("input", "input_tokens"),
    ("output", "output_tokens"),
    ("cache_read", "cached_input_tokens"),
    ("cache_write", "cache_write_input_tokens"),
)

#: Past this, a time a log wrote down as a number is in milliseconds rather than seconds:
#: a hundred billion seconds is three thousand years off, and as many milliseconds 1973.
_MILLISECONDS = 1e11


def _kinds(usage: dict[str, Any]) -> dict[str, float]:
    """One row's usage, under the names every kind is counted by.

    Args:
      usage: The usage as Codex wrote it.

    Returns:
      Tokens by kind, holding only the kinds it actually reported.
    """
    broken = {
        kind: float(usage.get(named) or 0) for kind, named in _KINDS if usage.get(named)
    }
    for cached in ("cache_read", "cache_write"):
        if cached in broken:
            # Codex counts its cached reads and its cache writes inside the input rather than
            # beside it, and a token priced as an input and again as either is a token billed
            # twice. A prompt that was wholly cached leaves no plain input at all, and is
            # written down as having none rather than as having nought of it.
            rest = broken.get("input", 0.0) - broken[cached]
            if rest > 0:
                broken["input"] = rest
            else:
                broken.pop("input", None)
    return broken


def _payload(row: dict[str, Any]) -> dict[str, Any]:
    """What one rollout row carries, written bare or inside an envelope."""
    envelope: dict[str, Any] = row.get("envelope") or {}
    return row.get("payload") or envelope.get("payload") or {}


#: The row Codex writes into a rollout for each response a thread's turns got back with its
#: usage: its id, its turn, the model it was asked of, and what it cost -- a remote compaction
#: the turn waited for included, which no `token_count` running total ever counts.
_RECORD = "token_usage_record"

#: The event a rollout keeps for each response a Guardian review got back on the thread's
#: behalf, the reviewer's model and what it cost beside the response's id: the one place the
#: thread that asked for a review says what the review spent, the reviewer's own thread being
#: one nothing here may read.
_REVIEWED = "raw_response_completed"


def _spent(row: dict[str, Any]) -> tuple[str | None, int, dict[str, float], str | None]:
    """What one row of a rollout says was spent.

    Codex writes a `token_usage_record` for each response a turn got back with its usage, a
    compaction the turn waited for included, naming the model it asked for and the response;
    and keeps, beside them, one `raw_response_completed` event for each response a Guardian
    review got back, naming the reviewer's model. Those are the only rows read: a response id
    holds across every rollout, a review's in the reviewer's own one among them, so a
    response written down twice is counted once. Its `token_count` running totals are not
    read at all: they leave out remote compactions and reviews, and a fork copies them.

    Returns:
      The model it names, or None for a row that names none, which is left to whoever
      asked; how many tokens the response cost (0 for any other row); those tokens kind by
      kind; and the response's id, or None where the row names none.
    """
    payload = _payload(row)
    if str(row.get("type") or "") == _RECORD:
        model: object = payload.get("model")
        counted: dict[str, Any] = payload.get("usage") or {}
    elif payload.get("type") == _REVIEWED and isinstance(
        reviewed := payload.get("guardian"), dict
    ):
        model = cast("dict[str, Any]", reviewed).get("model")
        counted = payload.get("token_usage") or {}
    else:
        return None, 0, {}, None
    # The total is Codex's own rather than what the kinds add up to: a row naming only the
    # total still says what that response cost, and that is what is counted.
    return (
        str(model or "") or None,
        int(counted.get("total_tokens") or 0),
        _kinds(counted),
        str(payload.get("response_id") or "") or None,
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
    """When one row of a rollout says the request in it came back, or None where it does not."""
    envelope: dict[str, Any] = row.get("envelope") or {}
    return _moment(row.get("timestamp") or envelope.get("timestamp"))


# ------------------------------------------------------------------ a flow's session

#: Codex's approval policy while a PERMISSION_REQUEST hook is hung: everything but a
#: known-safe read is asked about, over whatever sandbox the fence puts it in.
UNTRUSTED: Final = "untrusted"

#: The feature Codex's agent needs to ask its user anything outside plan mode.
ASKING_FEATURE: Final = "default_mode_request_user_input"

#: The hooks, by their `hmz.flows.HookKind` values, that start Codex otherwise.
_PERMISSION_REQUEST: Final = "permission_request"
_ASK_USER: Final = "ask_user"


def _configure(config: AgentConfig, hung: frozenset[str]) -> Mapping[str, Any]:
    """What a flow's session changes of a Codex agent's config for the hooks hung on it.

    A PERMISSION_REQUEST hook starts it at :data:`UNTRUSTED` over its fence's sandbox, so
    every command but a known-safe read is asked about; an ASK_USER hook switches on
    :data:`ASKING_FEATURE`, without which its agent cannot ask its user anything outside plan
    mode. Neither hung, it is started at the fence's own policy and without the feature.
    """
    # Read by its fields rather than its class: a config made before the driver was loaded
    # afresh is of the class it was then, and is Codex's all the same.
    features = cast(
        "tuple[tuple[str, bool], ...] | None", getattr(config, "features", None)
    )
    if features is None or not hasattr(config, "approvals"):
        return {}
    rest = tuple(one for one in features if one[0] != ASKING_FEATURE)
    asks = ((ASKING_FEATURE, True),) if _ASK_USER in hung else ()
    return {
        "features": rest + asks,
        "approvals": UNTRUSTED if _PERMISSION_REQUEST in hung else "",
    }


# ----------------------------------------------------------------------------- the driver

#: Each record the driver answers, one apiece: the same every time it is asked.
_LISTING: Final = Listing(read=_models)
_ADOPTION: Final = Adoption(
    logs=("sessions/**/rollout-*.jsonl", "archived_sessions/**/rollout-*.jsonl"),
    ident=_rolled,
    carried=True,
)
_TALLYING: Final = Tallying(
    kinds=_KINDS, spent=_spent, written=_written, everywhere=True
)
_MIRRORING: Final = Mirroring(state_paths=("~/.codex",), programs=runtime.programs)
#: Its answer to a permission request is a decision and nothing else, so a refusal's reason
#: is steered into the turn instead.
_FLOWING: Final = Flowing(configure=_configure, reasonless=True)


class CodexDriver:
    """The harness driver its `hmz.toml` names: Codex, and everything else said of it."""

    #: Whoever started this process starts every `codex`, builds each its home and holds it.
    starts = "owner"

    profile = PROFILE

    @property
    def agent(self) -> type[CodexAgent]:
        """The class driving it, imported with the engine it is written on."""
        from .agent import CodexAgent

        return CodexAgent

    @property
    def config(self) -> type[CodexAgentConfig]:
        """What that is built from."""
        from .config import CodexAgentConfig

        return CodexAgentConfig

    def listing(self) -> Listing:
        """How Codex is asked which models it runs: `codex debug models`."""
        return _LISTING

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Session]:
        """Its rollouts, and the sub-agent threads they started, read into a trace."""
        return traces.collect(home, workspace, sessions, window)

    def adoption(self) -> Adoption:
        """Its rollouts, archived or not, each named for its thread: carried on in a chat."""
        return _ADOPTION

    def tallying(self) -> Tallying:
        """What a run spent, off its rollout's per-response records and Guardian reviews."""
        return _TALLYING

    def mirroring(self) -> Mirroring:
        """Its home, and the Node, native CLI and code-mode host its program hands over to."""
        return _MIRRORING

    def flowing(self) -> Flowing:
        """Its approvals and its asking feature, and a refusal that carries no reason."""
        return _FLOWING
