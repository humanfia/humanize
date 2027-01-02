"""What Antigravity CLI is, as everything outside its driver needs to know it.

The facts rather than the code, read by whoever drives it, reads its logs, counts what it
spent or offers what it runs.
"""

from __future__ import annotations

from hmz.harnessdrivers import Launcher, Profile, Sign
from hmz.harnessdrivers._shared.apart import beside
from hmz.harnessdrivers._shared.ways import Asked, Way

__all__ = ["PROFILE", "ROOTS"]

#: What Antigravity CLI calls its reasoning levels, hardest first: the six `--effort` takes,
#: `none|low|medium|high|xhigh|max` in agy 1.5.27's `--help`. `xhigh`, `max` and `none` came
#: in 1.5.20, and its own catalogue names models by the top two -- `gemini-4-neon-xhigh`,
#: `claude-opus-5-5-max` -- which a ladder of three read as models carrying no rung at all.
_AGY = ("max", "xhigh", "high", "medium", "low", "none")

#: The directories of a workspace's that agy reads its settings out of.
ROOTS = (".agents", ".agent", "_agents", "_agent")

#: What of a project's a CLI run apart from its work is refused on. The rest of what it
#: reads counts for trust alone.
_APART = (
    Launcher(".agents/mcp_config.json", ("mcpServers.*.command",)),
    Launcher(".agents/hooks.json", ("*.*.*.hooks.*.command",)),
    Launcher(".agents/plugins/"),
)

#: Antigravity CLI.
PROFILE = Profile(
    name="agy",
    # Its MCP servers, by command or by address, its hooks, and the plugins it loads, each
    # of which may bring both: out of each directory of the workspace's it reads them from.
    launchers=beside(
        _APART,
        tuple(
            one
            for root in ROOTS
            for one in (
                Launcher(
                    f"{root}/mcp_config.json",
                    ("mcpServers.*.command", "mcpServers.*.serverUrl"),
                ),
                Launcher(f"{root}/hooks.json"),
                Launcher(f"{root}/plugins/"),
                Launcher(f"{root}/plugins.json"),
            )
        ),
    ),
    # Its log is every request going to `daily-cloudcode-pa`, the binary names the plain
    # one beside it, the sign-in is refreshed at `oauth2` and read back at `www`'s
    # userinfo, and the key way talks to the Gemini API. Its eligibility check fetches the
    # account's profile picture from `lh3` and refuses to start a turn when it cannot
    # (agy 1.2.12). The feature-flag host it also names is left out: nothing it does fails
    # without it.
    hosts=(
        "cloudcode-pa.googleapis.com",
        "daily-cloudcode-pa.googleapis.com",
        "oauth2.googleapis.com",
        "www.googleapis.com",
        "generativelanguage.googleapis.com",
        "lh3.googleusercontent.com",
    ),
    # Told by the agent a turn is started as, which is one of Humanize's without the web's
    # two tools where it may not search: agy has no flag or setting that takes one away.
    searches=True,
    aliases=("agy", "antigravity"),
    # `--conversation` picks one back up and that is the whole of what it offers: there
    # is no flag that says carry this one into another. Still true of agy 1.2.2, checked
    # on 2026-09-15 against its own `--help` and its subcommands. It does know how to
    # fork -- `/fork` is one of the commands it answers at a prompt -- but print mode
    # answers only the read-only ones of those, so there is nothing a turn taken here
    # could say to reach it and nothing that would hand back the second id a clone is.
    forks=False,
    # Nothing moves it: no variable of its own, and neither `XDG_CONFIG_HOME` nor the
    # names its siblings use are read. Only the home directory it is under, and a hidden
    # flag. So there is no variable to name here, and `directory()` reads the one place.
    home_var="",
    home_dir=".gemini/antigravity-cli",
    # That flag, which is what names a virtual home to it. Relative to `~/.gemini` and
    # never absolute -- `must not be absolute`, agy 1.3.4 says -- so a home elsewhere is
    # named by climbing out of there.
    home_flag="--app_data_dir",
    # One database per conversation, whose `steps` hold their payload as protobuf --
    # so a file per session after all, which is what makes it a directory that can be
    # staged and a conversation that can be read back. Not lines appended to, though:
    # a row is rewritten in place, so what has been spent is asked of the reader afresh
    # rather than counted off the bytes that arrived since the last look.
    logs=("conversations/{ident}.db",),
    # agy 1.2.3, traced through a turn and one more in the same conversation: its
    # database, the `brain/` it writes the transcript and a session's scratch into, the
    # annotations, implicit summaries and presence lock it keeps per conversation id, and
    # the three indexes of them -- the summaries database, the summaries protobuf, and the
    # recent list it caches. Its own log is not among them: `journal` below is read where
    # the CLI keeps it, being the process's rather than any conversation's.
    sessions=(
        "conversations",
        "brain",
        "annotations",
        "implicit",
        "presence",
        "conversation_summaries.db*",
        "jetbox_summaries_proto.pb",
        "cache/last_conversations.json",
    ),
    # The one backend here that fails without saying why. It exits with `Agent execution
    # terminated due to error` on both streams and puts the HTTP status in its own log --
    # which is how six rate-limited turns of the 2026-09-09 evaluation read as six turns
    # that simply failed. `cli.log` is the symlink to the newest; the dated ones are what
    # a run that has since restarted left behind, and the newest of those is this turn's.
    #
    # All of it re-checked against agy 1.2.2 on 2026-09-15: the generic line is still what
    # it exits with, and its home still holds `cli.log` pointing at `log/cli-<stamp>.log`.
    # It does take `--log-file`, which would name this turn's log rather than leaving it
    # to be found -- and is not used, because `journalled` is what reads it and looks under
    # this backend's home for the newest rather than being handed a path per turn. Naming
    # one would move the log away from the only thing that looks at it.
    journal=("cli.log", "log/cli-*.log"),
    # What it says in the result when its request did not reach the model -- a gateway
    # timeout among them -- which none of the shared signs read.
    signs=(Sign("dropped", r"network issue connecting to the server"),),
    efforts=_AGY,
    # Two places: the `skills/` of its own home, which is the global customization root it
    # loads whatever else it is doing, and `.agents/skills` under the workspace, which it
    # opens by name once it has been given that workspace -- traced, on a turn of its own
    # stream transport, opening `<workspace>/.agents/skills/<name>/SKILL.md`. Not under
    # the user's own home: it never looks there. A flow's own go into the first, in the
    # virtual home each process is started in, beside links to the user's -- with the
    # agents Humanize starts a turn as (:mod:`.agy_agent`), in `agents/`.
    skills=("skills/*/SKILL.md",),
    works=(".agents/skills/*/SKILL.md",),
    lodges="skills",
    # What a sign-in leaves behind where there is no keyring to put it in -- a session on
    # a machine with no desktop, which is where a flow runs. The keyring is the first
    # choice and is not a path.
    creds=("antigravity-oauth-token",),
    ambient=(
        "AGY_ADC_AUTH",
        "CLOUD_CODE_URL",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GOOGLE_APPLICATION_CREDENTIALS",
        # Where the key way's requests actually go. Exported once in a shell profile it
        # sends every turn under an account of ours somewhere that account never named,
        # with its key -- and the answers come back looking exactly as they should.
        "GOOGLE_GEMINI_BASE_URL",
        # The enterprise gateway the two gateway ways below are, every variable of it the
        # binary names (agy 1.2.16). Any one of them left exported is a turn under some
        # other account reaching that gateway instead -- the URL alone switches agy into
        # the mode, ahead of whatever sign-in it was otherwise going to use.
        "AGY_LLM_GATEWAY_API_KEY",
        "AGY_LLM_GATEWAY_CA_CERT",
        "AGY_LLM_GATEWAY_HEADERS",
        "AGY_LLM_GATEWAY_MODELS",
        "AGY_LLM_GATEWAY_PROXY_URL",
        "AGY_LLM_GATEWAY_URL",
        "AGY_LLM_GATEWAY_WIRE_PROTOCOL",
        # Not the GenAI SDK's `GOOGLE_GENAI_USE_VERTEXAI`, `GOOGLE_CLOUD_PROJECT` and
        # `GOOGLE_CLOUD_LOCATION`, which the binary also carries. A turn run with all
        # three under the key way still went to the Gemini API, so there is no Vertex way
        # agy could be shown to take -- and the project is the one a Google sign-in or a
        # service account may be billed to, which no way here could set back for an
        # account that a shell exporting it had been supplying.
    ),
    # The Gemini endpoint a turn's requests go to. Google's own lists its models
    # somewhere else and in another shape, so this ordinarily falls back to asking agy;
    # a gateway put behind it that answers `/v1/models` is answered from there.
    endpoint="GOOGLE_GEMINI_BASE_URL",
    ways=(
        Way(
            name="login",
            about="sign in to a Google account, in a session opened for it",
            # It signs in from inside itself, so the way in is agy with the terminal
            # handed over: a headless turn then runs on what that left behind.
            argv=("agy",),
        ),
        Way(
            name="key",
            about="a Gemini API key, from AI Studio",
            asks=(Asked(env="GEMINI_API_KEY", about="the API key", secret=True),),
        ),
        # The two gateways are agy's enterprise LLM gateway, which is variables and only
        # variables: `AGY_LLM_GATEWAY_URL` puts it in that mode whatever it is signed into,
        # `AGY_LLM_GATEWAY_API_KEY` goes as `Authorization: Bearer`, and the wire protocol
        # is one of exactly two -- `gateway wireProtocol "bogus" is unsupported; must be
        # "genai" or "openai"`, agy 1.2.16 says of any other. Traced against a mock on
        # 2026-10-05: `genai` streams `{url}/v1beta/models/<model>:streamGenerateContent`,
        # `openai` streams `{url}/v1/chat/completions` (a URL already ending in `/v1` is not
        # given a second one), and the log of neither names a Google host it went to.
        #
        # The Gemini one is this rather than `GOOGLE_GEMINI_BASE_URL` beside the key, which
        # also reaches an endpoint -- but only once `"modelProvider": "gemini"` is in agy's
        # own `settings.json`, the one file every other account of it reads too, and which
        # refuses to start without `GEMINI_API_KEY` while it is there. A setting no account
        # can carry for itself is not a way in.
        #
        # Its catalogue is agy's own Gemini models, which is what an endpoint speaking
        # Gemini serves. `AGY_LLM_GATEWAY_MODELS` replaces that catalogue outright -- `agy
        # models` lists exactly it, and `--model` refuses anything else -- so the OpenAI one
        # asks for it: none of Gemini's names is one such an endpoint is likely to answer to.
        # Chat Completions is the only OpenAI protocol it speaks, so there is nothing to
        # choose between.
        Way(
            name="gemini-gateway",
            about="an endpoint speaking Gemini's API -- a proxy, a router, another vendor",
            sets=(("AGY_LLM_GATEWAY_WIRE_PROTOCOL", "genai"),),
            asks=(
                Asked(env="AGY_LLM_GATEWAY_URL", about="where it is, as a URL"),
                Asked(
                    env="AGY_LLM_GATEWAY_API_KEY",
                    about="the key it takes",
                    secret=True,
                ),
            ),
        ),
        Way(
            name="openai-gateway",
            about="an endpoint speaking OpenAI's API -- a proxy, a router, another vendor",
            sets=(("AGY_LLM_GATEWAY_WIRE_PROTOCOL", "openai"),),
            asks=(
                Asked(env="AGY_LLM_GATEWAY_URL", about="where it is, as a URL"),
                Asked(
                    env="AGY_LLM_GATEWAY_API_KEY",
                    about="the key it takes",
                    secret=True,
                ),
                Asked(
                    env="AGY_LLM_GATEWAY_MODELS",
                    about="the models it serves, comma-separated",
                ),
            ),
        ),
        Way(
            name="adc",
            about="Google Application Default Credentials, for a service account",
            sets=(("AGY_ADC_AUTH", "1"),),
            asks=(
                Asked(
                    env="GOOGLE_APPLICATION_CREDENTIALS",
                    about="the service account file, as a path",
                ),
            ),
        ),
    ),
)
