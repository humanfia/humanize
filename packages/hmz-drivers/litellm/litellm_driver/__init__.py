"""Humanize's own harness driver for `litellm`: a model called from this process, no CLI.

A turn is a chat completion over the conversation so far, sent through the `litellm` SDK
(:mod:`.litellm_agent`), with no program to start, no shell and no filesystem: its `hmz.toml`
says `environment = false`, and that it takes the flow's tools as functions alone
(`reflective = ["mcp"]`). Its facts are :data:`PROFILE`, and what Humanize can do with it
besides driving it is one capability each:

- which models it runs, read off the catalogue litellm ships (:mod:`.litellm_models`);
- its conversations read into a trace (:mod:`.litellm_traces`), and a run's spending read off
  them as they are written (:mod:`.litellm_tally`);
- the conversations kept on this machine when a run works elsewhere;
- installed as a module of this Python, the `[litellm]` extra, and never what a prompt falls
  back to;
- its accounts made by its own ways alone.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.harnessdrivers import (
    Accounting,
    Installing,
    Listing,
    Mirroring,
    Profile,
    Tallying,
)
from hmz.harnessdrivers._shared.litellm_params import LITELLM_WAYS

from .litellm_models import LITELLM_SDK, catalogue
from .litellm_tally import TALLYING
from .litellm_traces import collect

if TYPE_CHECKING:
    from pathlib import Path

    from hmz.harnessdrivers.engine import Session

    from .litellm_agent import LiteLLMAgent, LiteLLMAgentConfig

__all__ = ["EFFORTS", "PROFILE", "LiteLLMDriver"]

#: What litellm passes on as a reasoning effort, hardest first: its `reasoning_effort`, which it
#: translates into each provider's own wording and leaves off for a model that takes none.
EFFORTS = ("high", "medium", "low", "minimal", "none")

#: What litellm is, as everything outside its driver needs to know it.
PROFILE = Profile(
    name="litellm",
    # Not a CLI: a model called from this process through litellm, chat completions over
    # the conversation so far, with no tool but the flow's, no filesystem and no hook of
    # the model's own. So nothing here is about a program -- there is none to find, start,
    # put down or fence -- and everything is about the account and the conversation.
    aliases=("litellm",),
    installs=f"pip install '{LITELLM_SDK}'",
    # The vendors' own APIs its key ways reach. A gateway's or a cloud's is wherever the
    # account says, and a turn is never fenced anyway: it runs nothing to put one around.
    hosts=(
        "api.openai.com",
        "api.anthropic.com",
        "generativelanguage.googleapis.com",
        "api.x.ai",
        "openrouter.ai",
        "api.deepseek.com",
        "api.groq.com",
        "api.mistral.ai",
    ),
    # A home of Humanize's own rather than a CLI's, for the conversations of an agent no
    # run drives: under the state Humanize keeps beside every agent's own, since a run
    # keeps its own under the run. State rather than cache: a conversation deleted is one
    # that can no longer be resumed.
    home_var="XDG_STATE_HOME",
    home_in="hmz/litellm",
    home_dir=".local/state/hmz/litellm",
    # One file a conversation, a JSON line a message, with what each answer spent on its
    # line -- which is where the tally and the trace read it.
    logs=("sessions/{ident}.jsonl",),
    sessions=("sessions",),
    told=True,
    efforts=EFFORTS,
    # A fork is the conversation's file copied under a new id, which any conversation
    # can be.
    forks=True,
    # The one variable a gateway account is pointed by, which is what its catalogue is
    # asked of.
    endpoint="LITELLM_GATEWAY_URL",
    # Each of litellm's ways in.
    # Each is passed on the call rather than set in the environment: a turn is a call in this
    # process, whose environment is every turn's. With no account at all, litellm reads
    # the variables it always reads -- `OPENAI_API_KEY` and the rest.
    ways=LITELLM_WAYS,
)


def _never(_where: Path) -> bool:
    """Never chosen without somebody choosing it.

    A model with no tools is something a flow asks for by name, and never what a prompt
    falls back to doing work with.
    """
    return False


class LiteLLMDriver:
    """The harness driver its `hmz.toml` names: the profile, the agent and its config."""

    #: What there is to start is its owner's, and here is nothing: a turn is a call of this
    #: process's own.
    starts = "owner"
    profile = PROFILE

    @property
    def agent(self) -> type[LiteLLMAgent]:
        """The class driving it, imported with the engine it is written on."""
        from .litellm_agent import LiteLLMAgent

        return LiteLLMAgent

    @property
    def config(self) -> type[LiteLLMAgentConfig]:
        """What that is built from."""
        from .litellm_agent import LiteLLMAgentConfig

        return LiteLLMAgentConfig

    def listing(self) -> Listing:
        """What litellm can call: the catalogue it ships."""
        return Listing(read=catalogue)

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Session]:
        """The conversations asked for, and the forks cut from them, read off its home."""
        return collect(home, workspace, sessions, window)

    def tallying(self) -> Tallying:
        """How a run's spending is read off a conversation's file."""
        return TALLYING

    def mirroring(self) -> Mirroring:
        """What stays here: nothing but the conversations Humanize writes for it."""
        return Mirroring(state_paths=("~/.local/state/hmz/litellm",))

    def installing(self) -> Installing:
        """A module of this Python, the `[litellm]` extra, and no program on PATH."""
        return Installing(
            modules=("litellm",),
            missing="litellm is not installed",
            requirement=f"'{LITELLM_SDK}'",
            programless=True,
            ready=_never,
        )

    def accounting(self) -> Accounting:
        """Its own ways alone: a turn is handed the account rather than an environment."""
        return Accounting(
            ways="own",
            local="uses the API keys litellm reads from this machine's environment",
        )
