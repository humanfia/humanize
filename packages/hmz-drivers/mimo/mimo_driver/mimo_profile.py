"""What mimocode is, as everything outside its driver needs to know it: its profile.

opencode's under another name, mostly: the same effort ladder and the same files a project of
it starts (:mod:`hmz.harnessdrivers._shared.opencode`), its own home, hosts and
ways an account of it is made.
"""

from __future__ import annotations

from hmz.harnessdrivers import Launcher, Profile, Sign
from hmz.harnessdrivers._shared.opencode import VARIANTS, opencoded
from hmz.harnessdrivers._shared.ways import Asked, Way

__all__ = ["DATABASE", "PROFILE"]

#: What the database is called under mimocode's share directory: the one every turn is told
#: to keep its session in (`MimoCodeSession.database`).
DATABASE = "mimocode.db"

#: mimocode, as it reported itself.
PROFILE = Profile(
    name="mimo",
    # And two of its own: the hooks it imports as it does plugins, and the MCP servers of a
    # project's `.claude.json`, which it reads as Claude Code's (0.1.18).
    launchers=(
        *opencoded("mimocode"),
        Launcher(".mimocode/hooks/"),
        Launcher(".mimocode/hook/"),
        Launcher(".claude.json", ("mcpServers.*.command",)),
    ),
    # MiMo's API, which serves both the free default and a key, and its token plan's
    # three regions -- and the APIs of the vendors whose keys are ways in of their own
    # below, each the one host that vendor's provider in its catalogue is at, since an
    # account of one of those is a turn with nowhere else to think. The clouds are not
    # among them: their hosts are a region's, which no account here switches on by name.
    hosts=(
        "api.xiaomimimo.com",
        "token-plan-cn.xiaomimimo.com",
        "token-plan-sgp.xiaomimimo.com",
        "token-plan-ams.xiaomimimo.com",
        "api.anthropic.com",
        "api.openai.com",
        "generativelanguage.googleapis.com",
        "api.x.ai",
        "openrouter.ai",
        "api.deepseek.com",
        # Where its native binary is fetched from. Since 0.1.16 the npm package is a Node
        # launcher and nothing more: its install fetches the binary for this platform into
        # the package's own `vendor/`, and a launch that finds none there fetches it then.
        # Not a turn's launch, though: the package is an install, which no turn may write
        # to, so the fetch fails there (`EACCES` on `vendor/`) -- see `signs`.
        "mimocode.cnbj1.mi-fds.com",
    ),
    # The install's own fetch of the binary is best-effort and gives up quietly, after
    # fifteen minutes of a slow mirror (seen from Linux on 0.1.18); a first `mimo` outside
    # any turn finishes it.
    installs="npm i -g @mimo-ai/cli && mimo --version",
    # A launcher whose install never fetched the binary, started inside a turn: it is not
    # installed yet, whatever `which mimo` says, rather than a failure to wait out.
    signs=(Sign("missing", r"Failed to install MiMoCode binary"),),
    # No preload: what `mimo` is installed as is that launcher, and what it starts is a Bun
    # executable with its runtime compiled in, as opencode's is, which reads neither
    # `NODE_OPTIONS` nor `BUN_OPTIONS` (traced on 0.1.18). A preload would watch the launcher
    # spawning the binary and nothing the turn did, so none is offered.
    # mimocode is opencode's, permission table and all, and a third reaching-out tool
    # besides the two: the one it looks an API or a library up with. Since 0.1.17 the two
    # searching ones are there only where `MIMOCODE_ENABLE_EXA` is set, which its driver sets
    # for an agent allowed the web (:class:`~.mimo_agent.MimoCodeSession`).
    searches=True,
    # And its `--fork` too: the same program under another name.
    forks=True,
    aliases=("mimo", "mimocode", "mimo-code"),
    home_var="XDG_DATA_HOME",
    home_in="mimocode",
    home_dir=".local/share/mimocode",
    logs=(),
    # opencode's, under its own name: the database, and the per-session diffs.
    sessions=("mimocode.db*", "storage"),
    efforts=VARIANTS,
    # Its own and the open standard's, and nobody else's: 0.1.15 reads Claude Code's,
    # Codex's and opencode's only where `MIMOCODE_ENABLE_CLAUDE_CODE_SKILLS` and its two
    # siblings are set, which nothing here sets. The ones it ships under its own data
    # home -- its builtins, and the bundle its compose flows work by -- are not listed:
    # those came with the CLI rather than from whoever is running it.
    config=("mimocode/skills/*/SKILL.md", "mimocode/skill/*/SKILL.md"),
    shared=(".agents/skills/*/SKILL.md",),
    works=(
        ".mimocode/skills/*/SKILL.md",
        ".mimocode/skill/*/SKILL.md",
        ".agents/skills/*/SKILL.md",
    ),
    # None mounted, as for opencode: a flow's own are named under `skills.paths` in its
    # config variable.
    creds=("auth.json", "mcp-auth.json"),
    # The ones no way below names: a Bedrock key that stands in for the profile, the
    # addresses that would lead a key elsewhere, and the ones that would bypass the file
    # outright. Every vendor's key it reads -- a hundred and eighty providers' worth,
    # opencode's catalogue being its own -- is read whatever `MIMOCODE_MIMO_ONLY` might
    # have said: that one is off unless set, which nothing here does, so a key in the
    # environment is a provider it lists (0.1.15).
    ambient=(
        "ANTHROPIC_BASE_URL",
        "AWS_BEARER_TOKEN_BEDROCK",
        "MIMOCODE_AUTH_CONTENT",
        "MIMO_API_KEY",
        "OPENAI_BASE_URL",
    ),
    # Where a gateway account's every request goes. A model of it is spelled
    # `humanize/<id>` where mimocode is asked for it, being a provider of the
    # configuration a gateway way sets -- which is the driver's to spell, so what this
    # endpoint lists is what a turn may name.
    endpoint="MIMO_GATEWAY_URL",
    ways=(
        Way(
            name="login",
            about="mimocode's own provider list, and whichever way that one takes",
            argv=("mimo", "auth", "login"),
        ),
        Way(
            name="key",
            about="a MiMo key, which its own models run on",
            asks=(Asked(env="XIAOMI_API_KEY", about="the key", secret=True),),
        ),
        # The vendors' own keys, each under the name mimocode's catalogue reads it by:
        # one in the environment is a provider it lists, with that vendor's models under
        # it, and nothing else to say. Traced on 0.1.15 with `mimo models` under each.
        # The rest of its catalogue is `login`'s, which lists every one of them, or
        # `env`'s, for a variable nobody has written down here.
        Way(
            name="anthropic-key",
            about="an Anthropic API key, from the console",
            asks=(Asked(env="ANTHROPIC_API_KEY", about="the key", secret=True),),
        ),
        Way(
            name="openai-key",
            about="an OpenAI API key, from the platform",
            asks=(Asked(env="OPENAI_API_KEY", about="the key", secret=True),),
        ),
        # Under the SDK's own name rather than `GEMINI_API_KEY`, which its catalogue
        # lists Google's models under and nothing then sends: a turn under that one alone
        # stops on `Google Generative AI API key is missing`.
        Way(
            name="gemini-key",
            about="a Gemini API key, from Google AI Studio",
            asks=(
                Asked(env="GOOGLE_GENERATIVE_AI_API_KEY", about="the key", secret=True),
            ),
        ),
        Way(
            name="xai-key",
            about="an xAI API key, from its console",
            asks=(Asked(env="XAI_API_KEY", about="the key", secret=True),),
        ),
        Way(
            name="openrouter-key",
            about="an OpenRouter key, which every model it routes to runs on",
            asks=(Asked(env="OPENROUTER_API_KEY", about="the key", secret=True),),
        ),
        Way(
            name="deepseek-key",
            about="a DeepSeek API key, from its platform",
            asks=(Asked(env="DEEPSEEK_API_KEY", about="the key", secret=True),),
        ),
        # Somebody's endpoint, as a provider of mimocode's own configuration: the one
        # `MIMOCODE_CONFIG_CONTENT` holds, which is merged over whatever the person at this
        # machine has configured and written nowhere. It names the answers rather than
        # holding them -- mimocode fills `{env:NAME}` in anywhere in that text, keys and
        # adapter included -- so the key is in one variable rather than in a second copy,
        # and the model under it is whichever one the driver says a turn is of. The
        # adapter is what says the protocol, and mimocode ships one per vendor: the
        # three ways differ in nothing else.
        Way(
            name="openai-gateway",
            about="an endpoint speaking OpenAI's API -- a proxy, a router, another vendor",
            asks=(
                Asked(env="MIMO_GATEWAY_URL", about="where it is, as a URL"),
                Asked(env="MIMO_GATEWAY_KEY", about="the key it takes", secret=True),
                Asked(
                    env="MIMO_GATEWAY_MODEL",
                    about="the model to run, as the endpoint names it",
                ),
                Asked(
                    env="MIMO_GATEWAY_API",
                    about=(
                        "which of its APIs, as mimocode's adapter for it: "
                        "@ai-sdk/openai-compatible for Chat Completions or "
                        "@ai-sdk/openai for Responses"
                    ),
                    fixed="@ai-sdk/openai-compatible",
                ),
            ),
            sets=(
                (
                    "MIMOCODE_CONFIG_CONTENT",
                    (
                        '{"provider":{"humanize":{"npm":"{env:MIMO_GATEWAY_API}",'
                        '"options":{"baseURL":"{env:MIMO_GATEWAY_URL}",'
                        '"apiKey":"{env:MIMO_GATEWAY_KEY}"},'
                        '"models":{"{env:MIMO_GATEWAY_MODEL}":{}}}}}'
                    ),
                ),
            ),
        ),
        Way(
            name="anthropic-gateway",
            about=(
                "an endpoint speaking Anthropic's Messages API -- a proxy, a router, "
                "another vendor"
            ),
            asks=(
                Asked(env="MIMO_GATEWAY_URL", about="where it is, as a URL"),
                Asked(env="MIMO_GATEWAY_KEY", about="the key it takes", secret=True),
                Asked(
                    env="MIMO_GATEWAY_MODEL",
                    about="the model to run, as the endpoint names it",
                ),
            ),
            sets=(
                ("MIMO_GATEWAY_API", "@ai-sdk/anthropic"),
                (
                    "MIMOCODE_CONFIG_CONTENT",
                    (
                        '{"provider":{"humanize":{"npm":"{env:MIMO_GATEWAY_API}",'
                        '"options":{"baseURL":"{env:MIMO_GATEWAY_URL}",'
                        '"apiKey":"{env:MIMO_GATEWAY_KEY}"},'
                        '"models":{"{env:MIMO_GATEWAY_MODEL}":{}}}}}'
                    ),
                ),
            ),
        ),
        Way(
            name="gemini-gateway",
            about="an endpoint speaking Gemini's API -- a proxy, a router, another vendor",
            asks=(
                Asked(env="MIMO_GATEWAY_URL", about="where it is, as a URL"),
                Asked(env="MIMO_GATEWAY_KEY", about="the key it takes", secret=True),
                Asked(
                    env="MIMO_GATEWAY_MODEL",
                    about="the model to run, as the endpoint names it",
                ),
            ),
            sets=(
                ("MIMO_GATEWAY_API", "@ai-sdk/google"),
                (
                    "MIMOCODE_CONFIG_CONTENT",
                    (
                        '{"provider":{"humanize":{"npm":"{env:MIMO_GATEWAY_API}",'
                        '"options":{"baseURL":"{env:MIMO_GATEWAY_URL}",'
                        '"apiKey":"{env:MIMO_GATEWAY_KEY}"},'
                        '"models":{"{env:MIMO_GATEWAY_MODEL}":{}}}}}'
                    ),
                ),
            ),
        ),
        # The clouds, each a provider its catalogue lists once the variable it is
        # switched on by is set, and signed into by the cloud's own credential chain
        # rather than by anything asked here: Vertex by application default credentials,
        # Bedrock by the AWS profile. Azure is its key and the resource it belongs to.
        Way(
            name="vertex",
            about="Gemini and Anthropic's models on a Google Cloud project of yours",
            asks=(
                Asked(env="GOOGLE_CLOUD_PROJECT", about="the project id"),
                Asked(
                    env="GOOGLE_VERTEX_LOCATION",
                    about="the region",
                    fixed="us-central1",
                ),
            ),
        ),
        Way(
            name="bedrock",
            about="the models on Amazon Bedrock, on an AWS account of yours",
            asks=(
                Asked(env="AWS_PROFILE", about="the AWS profile to run as"),
                Asked(env="AWS_REGION", about="the region", fixed="us-east-1"),
            ),
        ),
        Way(
            name="azure",
            about="the models on an Azure OpenAI resource of yours",
            asks=(
                Asked(env="AZURE_RESOURCE_NAME", about="the resource's name"),
                Asked(env="AZURE_API_KEY", about="its key", secret=True),
            ),
        ),
    ),
)
