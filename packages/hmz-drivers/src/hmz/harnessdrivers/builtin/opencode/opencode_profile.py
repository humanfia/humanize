"""What opencode is, as everything outside its driver needs to know it: its profile.

Facts rather than code, as every harness's profile is: what it is called, where it keeps its
home and its sessions, the effort ladder its variants are, what a project of it starts, the
hosts a turn reaches and the ways an account of it is made. mimocode is a fork of it, and its
driver (:mod:`hmz.harnessdrivers.builtin.mimo`) takes the ladder and what a project starts from
here, each under its own name.
"""

from __future__ import annotations

from hmz.drivers._internal.model.accounts import Asked, Way
from hmz.harnessdrivers import Bundled, Launcher, Profile

__all__ = ["DATABASE", "KEYS", "PROFILE", "VARIANTS", "opencoded"]

#: What the database is called under opencode's share directory: the one name every turn is
#: told to keep its session in (`OpencodeSession.database`), whatever channel the build is of.
DATABASE = "opencode.db"

#: What opencode and mimocode call a reasoning effort: a variant of the model, given as
#: `--variant`, and model-specific -- each model's own are in its catalogue entry, from
#: models.dev or the config, and `models --verbose` lists them (`read_models` in
#: :mod:`.opencode_driver`, which narrows a model to these). This is every one the models
#: they front take, hardest first: `max` on the Anthropic-shaped ones, `none` on the OpenAI-
#: shaped ones that can be told not to think (opencode 1.19.6, mimocode 0.1.18). A model with
#: no variant of that name takes the flag and ignores it.
VARIANTS = ("max", "xhigh", "high", "medium", "low", "minimal", "none")

#: What an opencode project starts, under either of its names for its config: the MCP
#: servers it spawns, the npm plugins it installs and loads, its formatters and its language
#: servers. Its own plugin directories are loaded too, in process. mimocode is a fork of it,
#: and reads the same under its own name.
KEYS = ("mcp.*.command", "plugin", "formatter.*.command", "lsp.*.command")


def opencoded(name: str) -> tuple[Launcher, ...]:
    """What an opencode, or a fork of it calling itself `name`, reads that starts a program."""
    return (
        *(
            Launcher(f"{where}{name}.{kind}", KEYS)
            for where in ("", f".{name}/")
            for kind in ("json", "jsonc")
        ),
        Launcher(f".{name}/plugins/"),
        Launcher(f".{name}/plugin/"),
    )


#: opencode, as it reported itself.
PROFILE = Profile(
    name="opencode",
    launchers=opencoded("opencode"),
    # Zen, and the two subscriptions it signs in to itself: ChatGPT's and Copilot's. The
    # model catalogue it fetches falls back to a snapshot it ships, so it is not needed.
    # And the APIs of the vendors whose keys it is signed in with below, each where that
    # vendor's SDK -- or, for OpenRouter and DeepSeek, its catalogue -- sends a turn. The
    # clouds are not among them: their hosts are made of a region or a resource.
    hosts=(
        "opencode.ai",
        "chatgpt.com",
        "auth.openai.com",
        "api.githubcopilot.com",
        "api.anthropic.com",
        "api.openai.com",
        "generativelanguage.googleapis.com",
        "api.x.ai",
        "openrouter.ai",
        "api.deepseek.com",
        "api.mistral.ai",
    ),
    installs="npm i -g opencode-ai",
    # Two reaching-out tools it names -- the one that fetches a page and the one that
    # searches for pages -- and its permission table is where each is allowed or denied.
    searches=True,
    # `run --fork`, which forks the session it was given before carrying on in it.
    forks=True,
    # opencode is a Bun standalone executable too, and reached the same way -- the
    # `opencode.exe` the launcher resolves to is the bundle. Fingerprinted by the shape of
    # the version it inlines, which sits in one module of its own here rather than the
    # entry, so the pattern picks that module out on its own. The digits are left open for
    # the reason Claude Code's are; the bundler's other `var n=""` carry no version and so
    # match nothing, which is what keeps the one module one. Its modules carry no
    # precompiled bytecode, so a source edit is what runs without anything more.
    bundles=(Bundled(path="opencode.exe", says=r'var n="\d+\.\d+\.\d+"'),),
    aliases=("opencode",),
    # No home variable of its own: it keeps its data where every other program does, in a
    # directory of its own under the one `XDG_DATA_HOME` names.
    home_var="XDG_DATA_HOME",
    home_in="opencode",
    home_dir=".local/share/opencode",
    # None: a session here is rows of a database rather than a file, so there is no log to
    # read a run's cost out of as it is spent, and none to gather afterwards.
    logs=(),
    # That database and its write-ahead files, and the per-session JSON a release before
    # it kept -- traced through a turn, another and a `--fork`. The snapshots it takes of
    # a workspace are a cache of the workspace rather than of the session.
    sessions=("opencode.db*", "storage"),
    counts=("cache_read", "cache_write", "input", "output", "reasoning"),
    efforts=VARIANTS,
    # Its own are under the configuration home rather than the data home this backend is
    # otherwise kept under -- `~/.config/opencode`, where its `opencode.json` is, not
    # `~/.local/share/opencode`, where its sessions and its logins are. Singular and
    # plural both: it reads `skill/` and `skills/` wherever it reads either.
    config=("opencode/skills/*/SKILL.md", "opencode/skill/*/SKILL.md"),
    # And the two it auto-loads from outside its own directories, which it calls external
    # skills: another harness's, and the shared one.
    shared=(".agents/skills/*/SKILL.md", ".claude/skills/*/SKILL.md"),
    works=(
        ".opencode/skills/*/SKILL.md",
        ".opencode/skill/*/SKILL.md",
        ".agents/skills/*/SKILL.md",
        ".claude/skills/*/SKILL.md",
    ),
    # None mounted: a flow's own are named to it in its config variable instead, under
    # `skills.paths`, which it reads after every directory above -- so nothing is written
    # anywhere for them (:mod:`.opencode_agent`).
    # One file per kind of thing signed into: the providers in one, the servers a session
    # reaches out to in the other.
    creds=("auth.json", "mcp-auth.json"),
    # The one that would bypass the file outright, and the vendors' own names it reads a
    # key under. Its catalogue knows a hundred and eighty of those; these are the ones a
    # machine is likely to be carrying already. And the clouds' names that outrank the
    # ones their ways below ask for: a Bedrock token is taken over a profile, and Vertex's
    # own project and region over Google Cloud's -- either left exported would be the
    # turn running on somebody else's cloud account.
    ambient=(
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_BASE_URL",
        "AWS_BEARER_TOKEN_BEDROCK",
        "DEEPSEEK_API_KEY",
        "GEMINI_API_KEY",
        "GITHUB_TOKEN",
        "GOOGLE_VERTEX_LOCATION",
        "GOOGLE_VERTEX_PROJECT",
        "OPENAI_API_KEY",
        "OPENCODE_AUTH_CONTENT",
        "OPENCODE_CONFIG_CONTENT",
        "OPENROUTER_API_KEY",
    ),
    # The gateway ways' one URL. What is behind it is one provider of opencode's config,
    # whose ids a turn names bare and the driver spells `gateway/<id>` -- so what that
    # endpoint lists is what a turn of the account may name.
    endpoint="OPENCODE_GATEWAY_URL",
    ways=(
        Way(
            name="login",
            about="opencode's own provider list, and whichever way that one takes",
            argv=("opencode", "auth", "login"),
        ),
        Way(
            name="wellknown",
            about="a provider that hands out its own credential, by URL",
            argv=("opencode", "auth", "login", "{OPENCODE_WELLKNOWN}"),
            asks=(
                Asked(
                    env="OPENCODE_WELLKNOWN",
                    about="the URL to ask, which answers at /.well-known/opencode",
                    keep=False,
                ),
            ),
        ),
        Way(
            name="zen",
            about="an OpenCode Zen key, which its own models run on",
            asks=(Asked(env="OPENCODE_API_KEY", about="the key", secret=True),),
        ),
        # A vendor's own key, under the name its catalogue (models.dev) says that vendor's
        # provider reads. Where it lists several, the one the vendor's SDK reads itself:
        # opencode hands the SDK no key of its own for a provider it knows by more than
        # one name, so Gemini's is `GOOGLE_GENERATIVE_AI_API_KEY` and not the shorter two.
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
        Way(
            name="gemini-key",
            about="a Gemini API key, from AI Studio",
            asks=(
                Asked(
                    env="GOOGLE_GENERATIVE_AI_API_KEY",
                    about="the key",
                    secret=True,
                ),
            ),
        ),
        Way(
            name="xai-key",
            about="an xAI API key, from its console",
            asks=(Asked(env="XAI_API_KEY", about="the key", secret=True),),
        ),
        Way(
            name="openrouter-key",
            about="an OpenRouter key, for every model it routes to",
            asks=(Asked(env="OPENROUTER_API_KEY", about="the key", secret=True),),
        ),
        Way(
            name="deepseek-key",
            about="a DeepSeek API key, from its platform",
            asks=(Asked(env="DEEPSEEK_API_KEY", about="the key", secret=True),),
        ),
        Way(
            name="mistral-key",
            about="a Mistral API key, from its console",
            asks=(Asked(env="MISTRAL_API_KEY", about="the key", secret=True),),
        ),
        # Somebody's endpoint, as a provider of opencode's own config: one called
        # `gateway`, handed in `OPENCODE_CONFIG_CONTENT`, which is merged over whatever
        # config files there are rather than in place of them. That config goes through
        # the same `{env:VAR}` substitution a file does -- on its text, before it is
        # parsed, so in a key and in `npm` as well as in a value -- which is what lets one
        # string written down here carry whatever each account was answered with. The
        # model is a key of its `models` because opencode refuses a turn at any id its
        # config does not list: the one asked for here is what `opencode models` offers,
        # and the driver says whichever the turn names in its place. The SDK package is
        # the protocol, and every one of these is one opencode bundles rather than
        # installs at the turn.
        Way(
            name="openai-gateway",
            about="an endpoint speaking OpenAI's API -- a proxy, a router, another vendor",
            sets=(
                (
                    "OPENCODE_CONFIG_CONTENT",
                    (
                        '{"provider":{"gateway":{"npm":"{env:OPENCODE_GATEWAY_NPM}",'
                        '"options":{"baseURL":"{env:OPENCODE_GATEWAY_URL}",'
                        '"apiKey":"{env:OPENCODE_GATEWAY_KEY}"},'
                        '"models":{"{env:OPENCODE_GATEWAY_MODEL}":{}}}}}'
                    ),
                ),
            ),
            asks=(
                Asked(env="OPENCODE_GATEWAY_URL", about="where it is, as a URL"),
                Asked(
                    env="OPENCODE_GATEWAY_KEY",
                    about="the key it takes",
                    secret=True,
                ),
                Asked(
                    env="OPENCODE_GATEWAY_MODEL",
                    about="the model to run, as it names it",
                ),
                # Which of OpenAI's two APIs, by the package opencode speaks each in.
                Asked(
                    env="OPENCODE_GATEWAY_NPM",
                    about="`@ai-sdk/openai-compatible` for Chat Completions, "
                    "`@ai-sdk/openai` for Responses",
                    fixed="@ai-sdk/openai-compatible",
                ),
            ),
        ),
        Way(
            name="anthropic-gateway",
            about="an endpoint speaking Anthropic's Messages API -- a proxy, a router, "
            "another vendor",
            sets=(
                (
                    "OPENCODE_CONFIG_CONTENT",
                    (
                        '{"provider":{"gateway":{"npm":"@ai-sdk/anthropic",'
                        '"options":{"baseURL":"{env:OPENCODE_GATEWAY_URL}",'
                        '"apiKey":"{env:OPENCODE_GATEWAY_KEY}"},'
                        '"models":{"{env:OPENCODE_GATEWAY_MODEL}":{}}}}}'
                    ),
                ),
            ),
            asks=(
                Asked(env="OPENCODE_GATEWAY_URL", about="where it is, as a URL"),
                Asked(
                    env="OPENCODE_GATEWAY_KEY",
                    about="the key it takes",
                    secret=True,
                ),
                Asked(
                    env="OPENCODE_GATEWAY_MODEL",
                    about="the model to run, as it names it",
                ),
            ),
        ),
        Way(
            name="gemini-gateway",
            about="an endpoint speaking Gemini's API -- a proxy, a router, another vendor",
            sets=(
                (
                    "OPENCODE_CONFIG_CONTENT",
                    (
                        '{"provider":{"gateway":{"npm":"@ai-sdk/google",'
                        '"options":{"baseURL":"{env:OPENCODE_GATEWAY_URL}",'
                        '"apiKey":"{env:OPENCODE_GATEWAY_KEY}"},'
                        '"models":{"{env:OPENCODE_GATEWAY_MODEL}":{}}}}}'
                    ),
                ),
            ),
            asks=(
                Asked(env="OPENCODE_GATEWAY_URL", about="where it is, as a URL"),
                Asked(
                    env="OPENCODE_GATEWAY_KEY",
                    about="the key it takes",
                    secret=True,
                ),
                Asked(
                    env="OPENCODE_GATEWAY_MODEL",
                    about="the model to run, as it names it",
                ),
            ),
        ),
        # The clouds, each switched on by its loader finding an account of its own in the
        # environment and signed in to as the cloud's own tools are: a profile's
        # credentials on AWS, the application default ones on Google Cloud. Vertex's
        # project and region under the names both of its providers read -- Gemini's and
        # Anthropic's models on Vertex -- and Azure's resource as the host of its
        # deployments, which a turn names as models.
        Way(
            name="bedrock",
            about="the models on an AWS account of yours",
            asks=(
                Asked(env="AWS_PROFILE", about="the AWS profile to run as"),
                Asked(env="AWS_REGION", about="the region", fixed="us-east-1"),
            ),
        ),
        Way(
            name="vertex",
            about="the models on a Google Cloud project of yours",
            asks=(
                Asked(env="GOOGLE_CLOUD_PROJECT", about="the project id"),
                Asked(env="GOOGLE_CLOUD_LOCATION", about="the region", fixed="global"),
            ),
        ),
        Way(
            name="azure",
            about="the models deployed on an Azure OpenAI resource of yours",
            asks=(
                Asked(env="AZURE_RESOURCE_NAME", about="the resource's name"),
                Asked(env="AZURE_API_KEY", about="its key", secret=True),
            ),
        ),
    ),
)
