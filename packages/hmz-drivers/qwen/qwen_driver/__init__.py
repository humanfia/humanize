"""Qwen Code's harness driver: its profile, its agent, and everything else it can do.

What Humanize knows of the CLI is :data:`PROFILE`; the agent holding one `qwen` open across
a conversation's turns is :class:`~.qwen_agent.QwenCodeAgent`, built from
:class:`~.qwen_agent.QwenCodeAgentConfig`. Beside those, four of the optional capabilities:

- which models it runs (:meth:`QwenDriver.listing`), which no command of its says: it is a
  client of whichever endpoint its account names, so an account naming one has that endpoint
  asked, and any other is offered the two ids Qwen Code ships pointed at;
- its chat logs read into a trace (:meth:`QwenDriver.collect`, :mod:`.qwen_traces`);
- the sessions a person had of it, listed in a workspace and carried on in a chat
  (:meth:`QwenDriver.adoption`), one `chats/<id>.jsonl` each under a directory per workspace;
- its state, served from this machine when its work is on another
  (:meth:`QwenDriver.mirroring`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.harnessdrivers import (
    Adoption,
    Hooked,
    Launcher,
    Listing,
    Mirroring,
    Profile,
)
from hmz.harnessdrivers._shared.apart import beside
from hmz.harnessdrivers._shared.ways import Asked, Way
from hmz.harnessdrivers.engine import Model

from . import qwen_traces

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from hmz.harnessdrivers.engine import Session

    from .qwen_agent import QwenCodeAgent, QwenCodeAgentConfig

#: What Qwen Code calls its reasoning levels, hardest first. It has no flag for them -- they
#: are a setting of its own `settings.json`, which is why a turn is pointed at one of ours.
#: `none` is the model asked not to reason at all, which is a rung like any other here: it is
#: the least of them, not the absence of a setting, and it is the one a model that takes no
#: reasoning parameter at all is reachable at.
_QWEN = ("max", "xhigh", "high", "medium", "low", "none")

#: Qwen Code has no command that lists what it runs: it is a client of an OpenAI-compatible
#: endpoint, so the catalogue belongs to the account rather than to the CLI. These are what it
#: ships pointed at, for an account that names no endpoint of its own; one that does is
#: answered by that endpoint, which is where its catalogue was all along.
_QWEN_MODELS = ("qwen3-coder-plus", "qwen3-coder-flash")

#: What of a project's a CLI run apart from its work is refused on. The rest of what it
#: reads counts for trust alone.
_APART = (
    Launcher(
        ".qwen/settings.json",
        (
            "hooks.*.*.hooks.*.command",
            "mcpServers.*.command",
            "tools.discoveryCommand",
            "tools.callCommand",
            "ui.statusLine.command",
        ),
    ),
)

#: What Qwen Code is, as everything outside its driver needs to know it.
PROFILE = Profile(
    name="qwen",
    # Its hooks, MCP servers, model providers and environment, the commands that discover
    # and call a project's own tools, and its status line: read unless the folder is
    # untrusted, which by default none is. And the MCP servers of a `.mcp.json`; and, for
    # trust alone, its commands, whose prompts run the shell they quote where the work is.
    launchers=beside(
        _APART,
        (
            Launcher(
                ".qwen/settings.json",
                (
                    "hooks",
                    "mcpServers",
                    "modelProviders",
                    "fastModel",
                    "env",
                    "tools.discoveryCommand",
                    "tools.callCommand",
                    "ui.statusLine.command",
                ),
            ),
            Launcher(".mcp.json", ("mcpServers.*.command",)),
            Launcher(".qwen/commands/"),
        ),
    ),
    # Where a turn goes when no variable says where: the DashScope API in either region,
    # and the Coding Plan's and Token Plan's own hosts in either, which is where the
    # machine's own account, configured through `/auth`, sends its turns from a settings
    # file rather than from a variable the fence could follow. Then Google's two -- the
    # Gemini API a key way talks to, and Vertex's global endpoint and the token exchange
    # its credentials are refreshed at; a project run in a region of its own goes to
    # `{region}-aiplatform`, which only `GOOGLE_VERTEX_BASE_URL` would let through. Last,
    # Qwen's own subscription (0.29.8): signed in at `auth.qwen.ai` and spoken to at
    # `api.qwen.ai/compatible-mode/v1`, for the machine's own account signed into it with
    # `/auth` -- whose turns a fence would otherwise cut off from the only place they go.
    # Qwen OAuth's hosts are not among them: 0.29.8 takes `--auth-type qwen-oauth` again,
    # but its free tier was discontinued on 2026-04-15 and a turn on it is refused saying
    # so, so no turn reaches them.
    hosts=(
        "dashscope.aliyuncs.com",
        "dashscope-intl.aliyuncs.com",
        "coding.dashscope.aliyuncs.com",
        "coding-intl.dashscope.aliyuncs.com",
        "token-plan.cn-beijing.maas.aliyuncs.com",
        "token-plan.ap-southeast-1.maas.aliyuncs.com",
        "generativelanguage.googleapis.com",
        "aiplatform.googleapis.com",
        "oauth2.googleapis.com",
        "auth.qwen.ai",
        "api.qwen.ai",
    ),
    installs="npm i -g @qwen-code/qwen-code",
    # A Node script rather than a binary with a runtime inside it. Its entry point starts a
    # second `node` on its own bundle -- whichever copy of itself its updater has newest --
    # and the turn is taken in that one, which is the same program either way.
    preloads="NODE_OPTIONS",
    # `web_search` and `web_fetch` are what Qwen Code calls the two, and
    # `--exclude-tools` is what it takes a tool away with.
    searches=True,
    # `--fork-session`, which it takes alongside `--resume` and nowhere else.
    forks=True,
    # The same file its effort is already said in: the `settings.json` of the virtual
    # home each process is started in, a copy of the user's with the run's own merged in.
    # Its `hooks` block is the one Claude Code wrote, spelled the same way.
    hooks=Hooked(seam="config", name="hooks"),
    aliases=("qwen", "qwen-code"),
    home_var="QWEN_HOME",
    home_dir=".qwen",
    # One file per session, named for the session and nothing else, under a directory per
    # directory the work was done in.
    logs=("projects/*/chats/{ident}.jsonl",),
    # A turn, another and a fork write the chats and each project's memory beside them
    # under `projects/`, the per-project scratch under `tmp/`, and what is checkpointed
    # per session. The usage ledgers are the account's and stay where they are.
    sessions=("projects", "tmp", "file-history"),
    efforts=_QWEN,
    # Four places: its own home and the shared one under yours, and both of the
    # directories a project may keep them in -- `.qwen` and `.agents`, which is the pair
    # its own loader is written in terms of. The ones it ships with itself are not among
    # them: those are the CLI's, not a person's to add to or switch off.
    skills=("skills/*/SKILL.md",),
    shared=(".agents/skills/*/SKILL.md",),
    works=(".qwen/skills/*/SKILL.md", ".agents/skills/*/SKILL.md"),
    # What it rewrites as it starts: `settings.json`, which it migrates to the schema it
    # is at -- and into which the run's own effort, hook table and the flow's callbacks are
    # merged. A copy in a virtual home for each process.
    rewrites=("settings.json",),
    # And a flow's own skills go beside the user's, in that same home.
    lodges="skills",
    #
    # No `creds`: what Qwen OAuth's sign-in left behind, `oauth_creds.json` and the lock it
    # was rotated under, is a token for a free tier that is gone. The subscription 0.29.8
    # signs into does leave one, `subscription_credentials.json` -- but naming it here would
    # put every account of this CLI behind a supervisor answering that path, the key ones
    # too, and on a Mac that is no account at all. So the subscription is the machine's own
    # sign-in only, read where `/auth` wrote it: everything a named account of it is runs as
    # variables, so a turn under one needs nothing answered for it.
    # Every name its `AUTH_ENV_MAPPINGS` reads a key, an endpoint or a model under, for
    # each of the seven `--auth-type`s 0.29.8 takes; the switch and the project the Google
    # SDK beneath its Gemini and Vertex ones reads on its own; and the two plan keys and
    # the auth type its `/auth` and its `settings.json` may name, any of which left in a
    # shell would be taken over the account a turn was asked to run as.
    ambient=(
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_MODEL",
        "BAILIAN_CODING_PLAN_API_KEY",
        "BAILIAN_TOKEN_PLAN_API_KEY",
        "GEMINI_API_KEY",
        "GEMINI_MODEL",
        "GOOGLE_API_KEY",
        "GOOGLE_CLOUD_LOCATION",
        "GOOGLE_CLOUD_PROJECT",
        "GOOGLE_GEMINI_BASE_URL",
        "GOOGLE_GENAI_USE_VERTEXAI",
        "GOOGLE_MODEL",
        "GOOGLE_VERTEX_BASE_URL",
        "OPENAI_API_BASE",
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "OPENAI_MODEL",
        "QWEN_API_KEY",
        "QWEN_BASE_URL",
        "QWEN_CODE_MODEL",
        "QWEN_DEFAULT_AUTH_TYPE",
        "QWEN_MODEL",
        "QWEN_OAUTH_MODELS",
    ),
    # Qwen Code has no command that lists what it runs, being a client of whichever API
    # it is pointed at: its catalogue was never the CLI's to know, and this is the only
    # place it is written -- which is why the two names it ships pointed at are advisory.
    # The OpenAI one of its several, since that is the one that answers `/v1/models` in
    # the shape the catalogue reads; an account on any of the others -- Anthropic's
    # endpoint, Gemini's, Vertex -- falls back to those two names, and a turn there is
    # given whichever model it names regardless.
    endpoint="OPENAI_BASE_URL",
    ways=(
        # No sign-in of its own. Qwen OAuth's free tier was discontinued on 2026-04-15:
        # 0.29.8 takes `--auth-type qwen-oauth` as a word again, and answers a turn on it
        # with that sentence, so there is nothing for it to sign anybody into. The paid
        # subscription it added beside it, `qwen-subscription`, is a sign-in of its own
        # whose token is a file under this CLI's home (see `creds` above), which is why it
        # is the machine's own account and not one offered here. What `/auth` offers
        # besides is everything below -- written into the machine's own `settings.json`,
        # which no account of this one's holds -- so each is asked here instead, and said
        # on the command line of every turn.
        Way(
            name="coding-plan",
            about="an Alibaba Cloud Model Studio Coding Plan",
            # The plan is an OpenAI-compatible endpoint of its own, a region apiece:
            # `coding-intl.dashscope.aliyuncs.com/v1` outside China. Its key goes in as
            # the OpenAI key, which is the name `--auth-type openai` reads it under:
            # `BAILIAN_CODING_PLAN_API_KEY`, the name `/auth` keeps it under, is read
            # only through a `modelProviders` entry naming it, and headless there is none.
            asks=(
                Asked(
                    env="OPENAI_BASE_URL",
                    about="where it is, as a URL",
                    fixed="https://coding.dashscope.aliyuncs.com/v1",
                ),
                Asked(env="OPENAI_API_KEY", about="the plan's key", secret=True),
            ),
            args=("--auth-type", "openai"),
        ),
        Way(
            name="token-plan",
            about="an Alibaba Cloud Model Studio Token Plan",
            # The same arrangement as the Coding Plan's, at the Token Plan's own hosts:
            # `token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1` outside
            # China, and `BAILIAN_TOKEN_PLAN_API_KEY` read as little as the other.
            asks=(
                Asked(
                    env="OPENAI_BASE_URL",
                    about="where it is, as a URL",
                    fixed=(
                        "https://token-plan.cn-beijing.maas.aliyuncs.com"
                        "/compatible-mode/v1"
                    ),
                ),
                Asked(env="OPENAI_API_KEY", about="the plan's key", secret=True),
            ),
            args=("--auth-type", "openai"),
        ),
        Way(
            name="gemini-key",
            about="a Gemini API key, from AI Studio",
            asks=(Asked(env="GEMINI_API_KEY", about="the API key", secret=True),),
            args=("--auth-type", "gemini"),
        ),
        Way(
            name="openai-gateway",
            about="an endpoint speaking OpenAI's API -- a proxy, a router, another vendor",
            asks=(
                Asked(
                    env="OPENAI_BASE_URL",
                    about="where it is, as a URL",
                    fixed="https://dashscope.aliyuncs.com/compatible-mode/v1",
                ),
                Asked(env="OPENAI_API_KEY", about="the key it takes", secret=True),
                # Which of OpenAI's two APIs it speaks, spelled as `--auth-type` spells
                # them. Kept as the variable Qwen Code's own `/auth` reads its default
                # from, rather than only filled into the command line, because that line
                # is worked out again from what is kept whenever the account is edited --
                # and the variable is one the CLI only ever checks is one of its seven.
                # Both read `OPENAI_BASE_URL` and `OPENAI_API_KEY` alike (0.29.8).
                Asked(
                    env="QWEN_DEFAULT_AUTH_TYPE",
                    about=(
                        "which API: openai for Chat Completions, openai-responses for"
                        " Responses"
                    ),
                    fixed="openai",
                ),
            ),
            # Said rather than left to be inferred: qwen-code 0.24 given only the two
            # variables answers "No auth type is selected" and takes no turn at all --
            # which is why every way here says its own.
            #
            # The `@qwen-code/qwen-code-next` CLI Qwen has announced renames the flags this
            # driver says (`--approval-mode` to `--permission-mode`, `--exclude-tools` to
            # `--disallowed-tools`, its tools to PascalCase) and its home's variable to
            # `QWEN_CONFIG_DIR`. Not published as of 2026-12-10; this is the `qwen` of
            # `@qwen-code/qwen-code`, checked against 0.29.8.
            args=("--auth-type", "{QWEN_DEFAULT_AUTH_TYPE}"),
        ),
        Way(
            name="anthropic-gateway",
            about=(
                "an endpoint speaking Anthropic's Messages API -- a proxy, a router,"
                " another vendor"
            ),
            # No default for where: 0.24.7 refuses `anthropic` without
            # `ANTHROPIC_BASE_URL`, and sends the key as a bearer token to it.
            asks=(
                Asked(env="ANTHROPIC_BASE_URL", about="where it is, as a URL"),
                Asked(env="ANTHROPIC_API_KEY", about="the key it takes", secret=True),
            ),
            args=("--auth-type", "anthropic"),
        ),
        Way(
            name="gemini-gateway",
            about="an endpoint speaking Gemini's API -- a proxy, a router, another vendor",
            # Qwen Code itself reads no base URL for `gemini` from the environment, but
            # the Google SDK it hands the turn to does, wherever the CLI named none --
            # which, with no `modelProviders` entry, it does not.
            asks=(
                Asked(env="GOOGLE_GEMINI_BASE_URL", about="where it is, as a URL"),
                Asked(env="GEMINI_API_KEY", about="the key it takes", secret=True),
            ),
            args=("--auth-type", "gemini"),
        ),
        Way(
            name="vertex",
            about="Google's models on a Google Cloud project of yours",
            # Application Default Credentials, which is what a project with no key asks
            # the Google SDK for: whatever `gcloud auth application-default login` or
            # `GOOGLE_APPLICATION_CREDENTIALS` left on this machine.
            asks=(
                Asked(env="GOOGLE_CLOUD_PROJECT", about="the project id"),
                Asked(env="GOOGLE_CLOUD_LOCATION", about="the region", fixed="global"),
            ),
            args=("--auth-type", "vertex-ai"),
        ),
        Way(
            name="vertex-key",
            about="a Vertex AI API key, for its express mode",
            asks=(Asked(env="GOOGLE_API_KEY", about="the API key", secret=True),),
            args=("--auth-type", "vertex-ai"),
        ),
    ),
)


def _qwen(profile: Profile, _run: Callable[..., str]) -> list[Model]:
    """What Qwen Code runs where its account names no endpoint to ask instead.

    It has no command that lists them: it is an OpenAI-compatible client, so its catalogue is
    the account's rather than the CLI's, and there is nothing here to ask. An account that
    sets `OPENAI_BASE_URL` never reaches this -- the endpoint is asked and answers -- so these
    are the ids Qwen Code ships pointed at, for the account that named nowhere else.

    Args:
      profile: Qwen Code's own.
      _run: Unused, there being no question to put.

    Returns:
      The advisory models, in the order Qwen Code offers them.
    """
    return [Model(name, profile.efforts, profile.swarms) for name in _QWEN_MODELS]


def _stemmed(path: Path) -> str:
    """The id of a session, which its chat log is named by and nothing else."""
    return path.stem


class QwenDriver:
    """The harness driver its `hmz.toml` names: Qwen Code's profile, agent and config."""

    profile = PROFILE

    @property
    def agent(self) -> type[QwenCodeAgent]:
        """The class driving it, imported with the engine it is written on."""
        from .qwen_agent import QwenCodeAgent

        return QwenCodeAgent

    @property
    def config(self) -> type[QwenCodeAgentConfig]:
        """What that is built from."""
        from .qwen_agent import QwenCodeAgentConfig

        return QwenCodeAgentConfig

    def listing(self) -> Listing:
        """How Qwen Code is asked which models it runs: it is not, and offers its two."""
        return Listing(read=_qwen, advisory=_QWEN_MODELS)

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Session]:
        """Its chat logs under `home`, read into a trace: :func:`.qwen_traces.collect`."""
        return qwen_traces.collect(home, workspace, sessions, window)

    def adoption(self) -> Adoption:
        """Where Qwen Code keeps the sessions a person had of it, which a chat carries on.

        One log per session, `projects/<workspace>/chats/<id>.jsonl` under its home, the
        workspace spelled as Claude Code spells a directory; and a session of it carried on
        from a copy of that log, which `--resume` reads.
        """
        return Adoption(
            logs=("projects/{plain}/chats/*.jsonl",),
            ident=_stemmed,
            carried=True,
        )

    def mirroring(self) -> Mirroring:
        """What of Qwen Code stays on this machine when its work is on another: `~/.qwen`."""
        return Mirroring(state_paths=("~/.qwen",))
