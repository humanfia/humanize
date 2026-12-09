"""What MiniMax Code is, as everything outside its driver needs to know it: its profile."""

from __future__ import annotations

from hmz.harnessdrivers import Launcher, Profile, Sign
from hmz.model.accounts import Asked, Way

__all__ = ["EFFORTS", "PROFILE"]

#: What MiniMax Code calls a reasoning effort, hardest first, as 0.5.9's own model table writes
#: them for the one model of its own that takes any: `max`, `xhigh`, `high`, `medium` and
#: `low`, beside a `default` that is the absence of one and so is not a rung here. Its other
#: models take none at all, and are refused a turn given `--effort` rather than run at some
#: other strength -- which is why what a model takes is the catalogue's to say, per model.
EFFORTS = ("max", "xhigh", "high", "medium", "low")

#: The MCP servers a project's `.mcp.json` has a CLI spawn over stdio, and the command one
#: over HTTP asks for its headers. Read by more than one CLI, Claude's spelling being theirs.
_MCP_JSON = Launcher(
    ".mcp.json", ("mcpServers.*.command", "mcpServers.*.headersHelper")
)

#: MiniMax Code's profile: what everything outside its driver needs to know of it.
PROFILE = Profile(
    # Installed from `@minimax-ai/code` as `mcode`, which is the name `-a` takes for the
    # reason `cursor-agent` is what that one takes: the word somebody would type at a
    # shell to run the thing itself.
    name="mcode",
    # The MCP servers of a workspace's `.mcp.json`, connected to with nobody asked.
    launchers=(_MCP_JSON,),
    # Its agent service in each of the three places it is served from, which is where a
    # sign-in is refreshed, where the managed models answer and where its own permission
    # check and web search go; its API in both regions, where a key's turns go; and the
    # account pages a sign-in is made on. Read off 0.5.9's own bundle.
    hosts=(
        "agent.minimax.io",
        "agent.minimaxi.com",
        "agent.minimax.cn",
        "api.minimax.io",
        "api.minimaxi.com",
        "account.minimax.io",
        "account.minimax.cn",
    ),
    installs="npm i -g @minimax-ai/code",
    # `mcode exec` has no flag that takes a tool away, and the one file that could is
    # its `config.yaml` -- the person at this machine's, which a driver does not write.
    searches=False,
    # A conversation is resumed with `--session` under the id it was opened with, and
    # its command line has no way of cutting a second one from it: the forking it does
    # is a thing its interface offers a person, from `/history`.
    forks=False,
    aliases=("mcode", "minimax", "minimax-code"),
    home_var="MINIMAX_DATA_DIR",
    home_dir=".minimax",
    # A directory per session, under the day it was opened, named for the moment it
    # opened and the session's id in URL-safe base64. `messages.jsonl` inside it is the
    # conversation as the model saw it, a record per message, and every answer carries
    # what the request it came back on cost.
    logs=("v2/sessions/*/*/*/*-session_{ident}/messages.jsonl",),
    encodes=True,
    # The database a session is resumed out of, the directory per session the logs are
    # in, and where what a tool call ran is written out in full -- traced through a turn
    # and a second one resuming it. The rest of `v2/` is the runtime's own: its leases,
    # its migrations and its observability logs.
    sessions=("v2/sqlite", "v2/sessions", "background-tasks"),
    efforts=EFFORTS,
    # Its own under its data home, and what it calls external skills: Claude Code's,
    # Codex's and the shared ones under yours, and a project's own, Claude Code's and the
    # shared ones under the workspace -- every one of them on unless its `config.yaml`
    # says otherwise. The ones it ships are in `.builtin-skills`, and are the CLI's
    # rather than a person's to add to or switch off.
    skills=("skills/*/SKILL.md",),
    shared=(
        ".agents/skills/*/SKILL.md",
        ".claude/skills/*/SKILL.md",
        ".codex/skills/*/SKILL.md",
    ),
    works=(
        ".minimax/skills/*/SKILL.md",
        ".claude/skills/*/SKILL.md",
        ".agents/skills/*/SKILL.md",
    ),
    # A flow's own go into its own, in the virtual home each turn is started in, beside
    # links to the user's.
    lodges="skills",
    # What it rewrites: `config.yaml`, where `mcode provider add` puts the provider a
    # LiteLLM gateway is added as (:mod:`.mcode_agent`); and `mcp.json`,
    # where the flow's own callbacks are added as one more MCP server. Copies in that
    # virtual home, which go with the turn.
    rewrites=("config.yaml", "mcp.json"),
    # Everything an account is: `config.yaml` holds a key and every provider added to it,
    # and `auth/` what a sign-in leaves -- a directory per build, and the lock two of its
    # processes refresh a token under.
    creds=("config.yaml", "auth"),
    # The endpoints and the regions that say whose account a turn is taken as, and the
    # vendor's own names for a key. None of them is a way in of its own. `MAVIS_REGION`
    # is the one its runtime reads first, ahead of the region a sign-in left, so one left
    # in a shell would send a signed-in account's turns to the other region's API. And
    # `MCODE_GATEWAY_URL` is not read by the CLI at all -- the URL a gateway way is given
    # is written into `config.yaml` -- but it is kept with the account, and listed here
    # so that a turn fenced off the network is still let through to the endpoint it was
    # pointed at, which a variable ending `_URL` is how `reachable` is told of.
    ambient=(
        "MAVIS_REGION",
        "MCODE_API_BASE_URL",
        "MCODE_AUTH_BASE_URL",
        "MCODE_AUTH_PROVIDER",
        "MCODE_CLIENT_ID",
        "MCODE_GATEWAY_URL",
        "MCODE_REGION",
        "MINIMAX_API_KEY",
        "MINIMAX_CN_API_KEY",
    ),
    # What it says when a turn stops on its sign-in, which none of the shared signs read:
    # `Sign in to MiniMax to use Agent features`, before a turn has started, and a managed
    # model's `OAuth bearer is not synced`, when one has.
    signs=(
        Sign("refused", r"sign in to minimax"),
        Sign("refused", r"oauth bearer is not synced"),
    ),
    # The local LiteLLM gateway is an endpoint speaking OpenAI's chat completions, the one
    # protocol it speaks for every provider behind it. The way's command is not run for
    # it: the driver adds the gateway as a provider of its own, under the gateway's port,
    # once a turn names the model (:mod:`.mcode_agent`).
    routes="openai-gateway",
    ways=(
        Way(
            name="login",
            about="sign in to a MiniMax account, in a browser",
            # In the region asked, which is a different account on a different site:
            # with no `--region` it signs in to the Chinese one. The answer is only its
            # command line's -- the region a turn is then taken in is read back off the
            # sign-in it left.
            argv=("mcode", "login", "--region", "{MCODE_REGION}"),
            asks=(
                Asked(
                    env="MCODE_REGION",
                    about="the account's region: global or cn",
                    fixed="global",
                    keep=False,
                ),
            ),
        ),
        Way(
            name="key",
            about="a MiniMax API key, from the platform",
            # Saved into its `config.yaml` and chosen as where its models run from. It
            # reads the key out of this variable rather than off its command line or
            # its standard input, so the variable is what the answer has to be.
            argv=("mcode", "provider", "set-minimax-key"),
            asks=(
                Asked(env="MCODE_PROVIDER_API_KEY", about="the API key", secret=True),
                # Which of its two APIs the key is for, which nothing on its command
                # line says: with no sign-in to read a region off, a turn goes to
                # `api.minimaxi.com` unless this says `en`, when it goes to
                # `api.minimax.io`. Kept, since it is read at every turn and not when
                # the key is saved; and in its runtime's own spelling, any other word
                # being one it ignores.
                Asked(
                    env="MAVIS_REGION",
                    about=(
                        "where the key is from: en, for platform.minimax.io, "
                        "or cn, for platform.minimaxi.com"
                    ),
                    fixed="en",
                ),
            ),
        ),
        # A provider of its own, added to its `config.yaml` with the one model named here
        # and made the default -- after a request to it, so an endpoint that does not
        # answer is a way in that fails where it is made rather than a provider nothing
        # can use. One way per vendor protocol, `--api-format` being the CLI's word for
        # which: chat completions or responses for OpenAI's, which is one protocol asked
        # for in two spellings, and messages for Anthropic's. It has none for Gemini's.
        # Each is added under the one name `gateway` whichever, so that a model on any of
        # them is `custom_provider:gateway/<id>` -- one account is one provider, and the
        # name is the account's, under the CLI's own data home, rather than the way's.
        Way(
            name="openai-gateway",
            about=(
                "an endpoint speaking OpenAI's API -- a proxy, a router, another vendor"
            ),
            argv=(
                "mcode",
                "provider",
                "add",
                "--name",
                "gateway",
                "--base-url",
                "{MCODE_GATEWAY_URL}",
                "--api-format",
                "{MCODE_GATEWAY_FORMAT}",
                "--model",
                "{MCODE_GATEWAY_MODEL}",
                "--api-key-env",
                "MCODE_PROVIDER_API_KEY",
                "--use",
            ),
            asks=(
                Asked(env="MCODE_GATEWAY_URL", about="where it is, as a URL"),
                Asked(
                    env="MCODE_PROVIDER_API_KEY",
                    about="the key it takes",
                    secret=True,
                ),
                Asked(
                    env="MCODE_GATEWAY_MODEL",
                    about="the model to run, as the endpoint names it",
                    keep=False,
                ),
                Asked(
                    env="MCODE_GATEWAY_FORMAT",
                    about=(
                        "which of its APIs it speaks: openai-completions, for chat "
                        "completions, or openai-responses, for responses"
                    ),
                    fixed="openai-completions",
                    keep=False,
                ),
            ),
        ),
        Way(
            name="anthropic-gateway",
            about=(
                "an endpoint speaking Anthropic's Messages API -- a proxy, a router, "
                "another vendor"
            ),
            argv=(
                "mcode",
                "provider",
                "add",
                "--name",
                "gateway",
                "--base-url",
                "{MCODE_GATEWAY_URL}",
                "--api-format",
                "anthropic-messages",
                "--model",
                "{MCODE_GATEWAY_MODEL}",
                "--api-key-env",
                "MCODE_PROVIDER_API_KEY",
                "--use",
            ),
            asks=(
                Asked(env="MCODE_GATEWAY_URL", about="where it is, as a URL"),
                Asked(
                    env="MCODE_PROVIDER_API_KEY",
                    about="the key it takes",
                    secret=True,
                ),
                Asked(
                    env="MCODE_GATEWAY_MODEL",
                    about="the model to run, as the endpoint names it",
                    keep=False,
                ),
            ),
        ),
    ),
)
