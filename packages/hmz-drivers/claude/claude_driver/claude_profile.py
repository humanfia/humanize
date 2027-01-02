"""What Claude Code is, as everything outside its driver needs to know it: its profile.

Facts rather than code: what it is called, where its home is and what under it a session is
logged to, how hard it thinks, the accounts it runs as and the ways each
is made, what a turn of it cannot run without reaching. Every field is documented on
:class:`hmz.harnessdrivers.Profile`.
"""

from __future__ import annotations

from hmz.harnessdrivers import Bundled, Hooked, Launcher, Profile
from hmz.harnessdrivers._shared.apart import beside
from hmz.harnessdrivers._shared.hooks import CLAUDE_HOOK_HANDLER
from hmz.harnessdrivers._shared.ways import Asked, Way

__all__ = ["PROFILE"]

#: What Claude Code documents on its own command line, for every model it runs, and above them
#: the one it does not document but takes: `ultracode` is `xhigh` with the turn opted into
#: orchestrating a fleet of its own, which is more work than any single-agent effort and so is
#: the top of this list. Hardest first, as every effort here is: the one to reach for is the
#: one at the top.
_CLAUDE = ("ultracode", "max", "xhigh", "high", "medium", "low")

#: Both project settings files can supply hooks, status lines, file suggestions, helpers
#: for credentials and telemetry headers, and plugins with hooks and MCP servers of their
#: own. Claude Code also applies the whole of a project's `env` to its own process.
_CLAUDE_KEYS = (
    CLAUDE_HOOK_HANDLER,
    "statusLine",
    "subagentStatusLine",
    "fileSuggestion",
    "apiKeyHelper",
    "awsAuthRefresh",
    "awsCredentialExport",
    "gcpAuthRefresh",
    "otelHeadersHelper",
    "enabledPlugins.*",
    "extraKnownMarketplaces",
    "env",
)

#: The MCP servers a project's `.mcp.json` has a CLI spawn over stdio, the command one over
#: HTTP asks for its headers, and the address of one over HTTP. Claude's spelling, which other
#: CLIs read too, each of them writing it down again in its own profile.
_MCP_JSON = Launcher(
    ".mcp.json",
    ("mcpServers.*.command", "mcpServers.*.headersHelper", "mcpServers.*.url"),
)

#: What of a project's a CLI run apart from its work is refused on. The rest of what it
#: reads counts for trust alone.
_APART = (
    Launcher(".claude/settings.json", _CLAUDE_KEYS),
    Launcher(".claude/settings.local.json", _CLAUDE_KEYS),
    Launcher(".mcp.json", ("mcpServers.*.command", "mcpServers.*.headersHelper")),
)

#: Project files that can act on Claude Code's machine: its settings and servers, and the
#: directories of skills, subagents and commands, whose own hooks, servers and lines of shell
#: it runs, and of the scripts hooks are kept in. Nothing it writes of its own is among them.
_CLAUDE_LAUNCHERS = beside(
    _APART,
    (
        Launcher(".claude/settings.json", _CLAUDE_KEYS),
        Launcher(".claude/settings.local.json", _CLAUDE_KEYS),
        _MCP_JSON,
        Launcher(".claude/skills/"),
        Launcher(".claude/agents/"),
        Launcher(".claude/commands/"),
        Launcher(".claude/hooks/"),
    ),
)


#: Claude Code, as Humanize drives it.
PROFILE = Profile(
    name="claude",
    # The API, where a subscription's sign-in is refreshed -- `TOKEN_URL` in the binary's
    # own OAuth block is `platform.claude.com/v1/oauth/token` -- and the subscription's
    # origin, which the same block names. Bedrock, Mantle, Vertex, Foundry and the Claude
    # Platform on AWS and on Google Cloud are a cloud's hosts rather than Anthropic's, and
    # :mod:`.claude_clouds` names them from the region or resource an account of one was made
    # with.
    hosts=("api.anthropic.com", "platform.claude.com", "claude.ai"),
    installs="npm i -g @anthropic-ai/claude-code",
    # `WebSearch` and `WebFetch` are tools like any other to Claude, and
    # `--disallowedTools` is the flag that takes a tool away.
    searches=True,
    # `--fork-session`, which is `--resume` told to mint an id rather than reuse the
    # one it was handed: the earlier turns come with it and the next one is its own.
    forks=True,
    # Claude Code ships as one Bun standalone executable -- the whole CLI, minified and
    # packed behind a `---- Bun! ----` trailer -- so the file the launcher resolves to is
    # itself the bundle a patch reaches. Fingerprinted by the shape of the version it
    # inlines rather than by one release's digits, because this is the CLI that updates
    # itself while it runs: a literal here would be right for about a day and wrong in
    # silence after that. The constant is copied into dozens of modules, the entry among
    # them, and the entry is the one a patch of the program itself goes into. `*`, because
    # the file is named for its version -- `versions/<semver>` -- and the one that is the
    # resolved program is the one taken.
    bundles=(Bundled(path="*", says=r'VERSION:"\d+\.\d+\.\d+"'),),
    # `--settings` takes the whole of a settings file as a JSON literal on the command
    # line, hooks and all, for the length of one run -- which is the table this flow's
    # own moments are put in without a line of anybody's `settings.json` being written.
    hooks=Hooked(seam="flag", name="--settings"),
    aliases=("claude", "claude-code"),
    home_var="CLAUDE_CONFIG_DIR",
    home_dir=".claude",
    logs=("projects/*/{ident}.jsonl", "projects/*/{ident}/subagents/**/*.jsonl"),
    # Claude 2.1.283, traced through a turn, a `--resume` and a `--fork-session`: the
    # transcripts and the sub-agents' beside them under `projects/`, the running sessions
    # it registers under `sessions/`, and what it keeps per session id -- the files it
    # checkpointed, the environment its hooks set, its task lists old and new, the plans
    # a session in plan mode wrote. `projects/` holds the auto-memory of each project too,
    # which is kept with the run for being inside it: a session's memory is the run's.
    sessions=(
        "projects",
        "sessions",
        "file-history",
        "session-env",
        "tasks",
        "todos",
        "plans",
    ),
    efforts=_CLAUDE,
    # `ultracode` is real and undocumented, so the catalogue Claude Code answers with
    # will never name it: a model asked about keeps it whatever that list says.
    beyond=("ultracode",),
    # The skills a person installs, which is what there is to choose between: the ones
    # Claude ships with and the ones a plugin brought are the plugin's to say. Its own
    # two directories and no more -- it does not read the shared one, which is why a
    # skill kept there is symlinked into this. A turn is told which of these it may not
    # reach for, as `Skill(<name>)`.
    skills=("skills/*/SKILL.md",),
    works=(".claude/skills/*/SKILL.md",),
    # What Claude rewrites as it runs: `.claude.json`, with every project it was opened in
    # and what it was told there, the backups it keeps of that, and `settings.json` where
    # a turn changes a setting. Copied into a virtual home for each process, so that none
    # of it is written into the user's.
    rewrites=(".claude.json", "backups", "settings.json"),
    outside=((".claude.json", ".claude.json"),),
    # And a flow's own skills go where the user's are, in that same home: beside them,
    # without a line of either the user's or the project's being written.
    lodges="skills",
    # Claude names its keychain item, and finds `.credentials.json`, by its home; this
    # keeps both where the user's own would be.
    secures="CLAUDE_SECURESTORAGE_CONFIG_DIR",
    launchers=_CLAUDE_LAUNCHERS,
    # Three places, and the last of them is the one people forget: the session lives in
    # `.credentials.json`, the account it belongs to -- with the API key a run was
    # approved for beside it -- lives in `.claude.json`, which sits outside the home
    # directory until `CLAUDE_CONFIG_DIR` moves it inside, and the account Claude shares
    # with the vendor's other programs lives under `XDG_CONFIG_HOME`, which neither of
    # those moves. Both spellings of the second, so that a provider works whether or not
    # the home has been moved; and the third because a machine signed in there and
    # nowhere else would answer every provider's turns with its own account.
    creds=(
        ".credentials.json",
        ".claude.json",
        "~/.claude.json",
        "config/anthropic",
    ),
    # Everything else Claude Code would read an account out of: what the ways already name
    # is there too, through `accounts()`. `ANTHROPIC_CONFIG_DIR` is an account for the
    # reason the others are -- it moves the shared configuration directory whole, and a
    # turn that read one this table had never heard of would be the wrong account.
    #
    # The rest are what 2.1.288's docs and binary say an account is beside the answers its
    # ways ask for. Every `CLAUDE_CODE_USE_*` switch, because a switch left in somebody's
    # shell moves every turn onto that cloud. Every base URL a cloud's requests can be moved
    # to, which is a gateway like any other to the fence. The `SKIP_*_AUTH` beside each, which
    # is what a gateway in front of that cloud is told to sign nothing with. Foundry's bearer
    # token, which outranks its key. And an Anthropic profile -- `ANTHROPIC_PROFILE`, or
    # the federation variables the `wif` way does not ask for -- which the binary trades
    # for a token of its own, and which outranks a subscription signed in to. And every other
    # choice of model beside `ANTHROPIC_MODEL` -- the default, the families, the small
    # requests' model, the subagents' and a workflow's -- since a shell's own would otherwise
    # move an account's turn or its subagents onto models of the shell's choosing.
    ambient=(
        "ANTHROPIC_AWS_BASE_URL",
        "ANTHROPIC_BEDROCK_MANTLE_BASE_URL",
        "ANTHROPIC_CONFIG_DIR",
        "ANTHROPIC_CUSTOM_HEADERS",
        "ANTHROPIC_DEFAULT_FABLE_MODEL",
        "ANTHROPIC_DEFAULT_HAIKU_MODEL",
        "ANTHROPIC_DEFAULT_MODEL",
        "ANTHROPIC_DEFAULT_OPUS_MODEL",
        "ANTHROPIC_DEFAULT_SONNET_MODEL",
        "ANTHROPIC_FOUNDRY_AUTH_TOKEN",
        "ANTHROPIC_FOUNDRY_BASE_URL",
        "ANTHROPIC_GOOGLE_CLOUD_BASE_URL",
        "ANTHROPIC_IDENTITY_TOKEN",
        "ANTHROPIC_MODEL",
        "ANTHROPIC_PROFILE",
        "ANTHROPIC_SCOPE",
        "ANTHROPIC_SMALL_FAST_MODEL",
        "ANTHROPIC_VERTEX_BASE_URL",
        "ANTHROPIC_WORKSPACE_ID",
        "CLAUDE_CODE_API_KEY_FILE_DESCRIPTOR",
        "CLAUDE_CODE_OAUTH_REFRESH_TOKEN",
        "CLAUDE_CODE_OAUTH_TOKEN_FILE_DESCRIPTOR",
        "CLAUDE_CODE_SKIP_ANTHROPIC_AWS_AUTH",
        "CLAUDE_CODE_SKIP_ANTHROPIC_GOOGLE_CLOUD_AUTH",
        "CLAUDE_CODE_SKIP_BEDROCK_AUTH",
        "CLAUDE_CODE_SKIP_FOUNDRY_AUTH",
        "CLAUDE_CODE_SKIP_MANTLE_AUTH",
        "CLAUDE_CODE_SKIP_VERTEX_AUTH",
        "CLAUDE_CODE_SUBAGENT_MODEL",
        "CLAUDE_CODE_SUBAGENT_MODEL_FORCE",
        "CLAUDE_CODE_USE_ANTHROPIC_AWS",
        "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_FOUNDRY",
        "CLAUDE_CODE_USE_GATEWAY",
        "CLAUDE_CODE_USE_MANTLE",
        "CLAUDE_CODE_USE_VERTEX",
        "CLAUDE_CODE_WORKFLOW_SUBAGENT_MODEL",
    ),
    # Where a turn actually goes when it is not going to Anthropic: the
    # `anthropic-gateway` way sets it, and Claude Code sends every request of that turn
    # there under the id it was given. Both protocols list what is behind it the same way,
    # so what it serves is what a turn may name. The cloud gateways have base URLs of
    # their own, and none of them answers `/v1/models` in a shape this reads.
    endpoint="ANTHROPIC_BASE_URL",
    # Sign-ins first, then a credential of Anthropic's own, then an endpoint of somebody
    # else's, then a cloud's -- each set up the way Claude Code's own docs set it up, and
    # each checked against what 2.1.288 reads: `strings` of the binary names every
    # variable here.
    ways=(
        Way(
            name="login",
            about="sign in to a Claude subscription, as `claude auth login` does",
            argv=("claude", "auth", "login"),
        ),
        # The same sign-in, onto the other kind of Anthropic account: the Console's, billed
        # per token. What it leaves behind is either an Anthropic profile under
        # `config/anthropic` or a key Claude Code minted for itself -- it asks which -- and
        # both are among the places `creds` keeps.
        Way(
            name="console",
            about="sign in to an Anthropic Console account, billed per token, as "
            "`claude auth login --console` does",
            argv=("claude", "auth", "login", "--console"),
        ),
        Way(
            name="token",
            about="a long-lived token, as `claude setup-token` prints one",
            asks=(
                Asked(
                    env="CLAUDE_CODE_OAUTH_TOKEN",
                    about="the token `claude setup-token` printed",
                    secret=True,
                ),
            ),
        ),
        Way(
            name="key",
            about="an Anthropic API key, from the console",
            asks=(
                Asked(
                    env="ANTHROPIC_API_KEY",
                    about="the API key",
                    secret=True,
                ),
            ),
        ),
        # Workload Identity Federation: no secret of Anthropic's at all, but a token some
        # other identity provider writes to a file and keeps fresh, which Claude Code
        # trades at `api.anthropic.com` for one of Anthropic's. The binary takes this path
        # once the rule and the organization are both set; the service account is who the
        # exchange asks to act as, and the file is re-read on every exchange, which is why
        # it is a path rather than the token. `ANTHROPIC_WORKSPACE_ID` is only for a rule
        # that spans several workspaces, and is an `env` answer for the account that has
        # one of those.
        Way(
            name="wif",
            about="Workload Identity Federation: a token another identity provider "
            "issues, traded for Anthropic's",
            asks=(
                Asked(
                    env="ANTHROPIC_FEDERATION_RULE_ID",
                    about="the federation rule, as `fdrl_...`",
                ),
                Asked(
                    env="ANTHROPIC_ORGANIZATION_ID",
                    about="the Anthropic organization's id",
                ),
                Asked(
                    env="ANTHROPIC_SERVICE_ACCOUNT_ID",
                    about="the service account to act as, as `svac_...`",
                ),
                Asked(
                    env="ANTHROPIC_IDENTITY_TOKEN_FILE",
                    about="the file the identity provider writes its token to",
                ),
            ),
        ),
        Way(
            name="anthropic-gateway",
            about="an endpoint speaking Anthropic's Messages API -- a proxy, a router, "
            "another vendor",
            asks=(
                Asked(
                    env="ANTHROPIC_BASE_URL",
                    about="where it is, as a URL",
                ),
                # A bearer rather than a key: it is sent as `Authorization` and outranks
                # the key, and it is the one an endpoint of somebody else's takes.
                Asked(
                    env="ANTHROPIC_AUTH_TOKEN",
                    about="the key it takes",
                    secret=True,
                ),
            ),
        ),
        # A gateway in front of Bedrock, speaking Bedrock's own InvokeModel rather than
        # Anthropic's protocol: the requests are Bedrock's, at `/model/<id>/invoke...`, and
        # the gateway is what holds AWS's credentials -- which is what skipping the signing
        # says. Its own key goes as a bearer, and only while no Bedrock API key is set: one
        # would be sent in its place, which is why that is among what a turn is hushed of.
        Way(
            name="bedrock-gateway",
            about="an endpoint speaking Amazon Bedrock's API, which holds the AWS "
            "credentials itself",
            sets=(
                ("CLAUDE_CODE_USE_BEDROCK", "1"),
                ("CLAUDE_CODE_SKIP_BEDROCK_AUTH", "1"),
            ),
            asks=(
                Asked(
                    env="ANTHROPIC_BEDROCK_BASE_URL",
                    about="where it is, as a URL",
                ),
                Asked(
                    env="ANTHROPIC_AUTH_TOKEN",
                    about="the key it takes",
                    secret=True,
                ),
            ),
        ),
        # The same in front of Vertex, whose paths name a project and a region -- so those
        # are asked as Vertex itself would ask them, and reach the gateway in the path of
        # every request.
        Way(
            name="vertex-gateway",
            about="an endpoint speaking Vertex AI's API, which holds the Google Cloud "
            "credentials itself",
            sets=(
                ("CLAUDE_CODE_USE_VERTEX", "1"),
                ("CLAUDE_CODE_SKIP_VERTEX_AUTH", "1"),
            ),
            asks=(
                Asked(
                    env="ANTHROPIC_VERTEX_BASE_URL",
                    about="where it is, as a URL",
                ),
                Asked(
                    env="ANTHROPIC_AUTH_TOKEN",
                    about="the key it takes",
                    secret=True,
                ),
                Asked(env="ANTHROPIC_VERTEX_PROJECT_ID", about="the project id"),
                Asked(env="CLOUD_ML_REGION", about="the region", fixed="us-east5"),
            ),
        ),
        Way(
            name="bedrock",
            about="Anthropic's models on an AWS account of yours",
            sets=(("CLAUDE_CODE_USE_BEDROCK", "1"),),
            asks=(
                Asked(env="AWS_PROFILE", about="the AWS profile to run as"),
                Asked(env="AWS_REGION", about="the region", fixed="us-east-1"),
            ),
        ),
        # Bedrock's own API keys, which are a bearer rather than a signature and so need
        # no AWS profile at all.
        Way(
            name="bedrock-key",
            about="Anthropic's models on Amazon Bedrock, by a Bedrock API key",
            sets=(("CLAUDE_CODE_USE_BEDROCK", "1"),),
            asks=(
                Asked(
                    env="AWS_BEARER_TOKEN_BEDROCK",
                    about="the Bedrock API key",
                    secret=True,
                ),
                Asked(env="AWS_REGION", about="the region", fixed="us-east-1"),
            ),
        ),
        # Bedrock's other endpoint, `bedrock-mantle.<region>.api.aws`, which serves
        # Anthropic's own Messages API rather than InvokeModel and has a lineup of its own:
        # its ids are `anthropic.claude-...`, with no version after them. The credentials
        # are the AWS ones Bedrock takes.
        Way(
            name="mantle",
            about="Anthropic's models on Amazon Bedrock's Mantle endpoint, on an AWS "
            "account of yours",
            sets=(("CLAUDE_CODE_USE_MANTLE", "1"),),
            asks=(
                Asked(env="AWS_PROFILE", about="the AWS profile to run as"),
                Asked(env="AWS_REGION", about="the region", fixed="us-east-1"),
            ),
        ),
        Way(
            name="vertex",
            about="Anthropic's models on a Google Cloud project of yours",
            sets=(("CLAUDE_CODE_USE_VERTEX", "1"),),
            asks=(
                Asked(env="ANTHROPIC_VERTEX_PROJECT_ID", about="the project id"),
                Asked(env="CLOUD_ML_REGION", about="the region", fixed="us-east5"),
            ),
        ),
        # Microsoft Foundry, by the resource's key. A resource rather than a URL: Claude
        # Code builds `<resource>.services.ai.azure.com` itself and refuses a host here.
        # With no key it falls back to Azure's own credential chain, which is an `env`
        # account.
        Way(
            name="foundry",
            about="Anthropic's models on a Microsoft Foundry resource of yours",
            sets=(("CLAUDE_CODE_USE_FOUNDRY", "1"),),
            asks=(
                Asked(env="ANTHROPIC_FOUNDRY_RESOURCE", about="the resource's name"),
                Asked(
                    env="ANTHROPIC_FOUNDRY_API_KEY",
                    about="the resource's API key",
                    secret=True,
                ),
            ),
        ),
        # Claude Platform on AWS: Anthropic's own API, billed through AWS Marketplace, at
        # `aws-external-anthropic.<region>.api.aws`. Every request names the workspace; the
        # workspace's key outranks any AWS credentials, and an account that signs with
        # those instead is `ANTHROPIC_AWS_WORKSPACE_ID` and `AWS_PROFILE` written as `env`.
        Way(
            name="aws",
            about="Claude Platform on AWS: Anthropic's API, billed through AWS",
            sets=(("CLAUDE_CODE_USE_ANTHROPIC_AWS", "1"),),
            asks=(
                Asked(
                    env="ANTHROPIC_AWS_WORKSPACE_ID",
                    about="the workspace, as `wrkspc_...`",
                ),
                Asked(env="AWS_REGION", about="the region", fixed="us-east-1"),
                Asked(
                    env="ANTHROPIC_AWS_API_KEY",
                    about="the workspace's API key",
                    secret=True,
                ),
            ),
        ),
        # Claude Platform on Google Cloud, the same arrangement at `claude.googleapis.com`,
        # signed with Google's Application Default Credentials the way Vertex is. Not in
        # Claude Code's docs as of 2.1.288: the variables are the ones its bundled SDK
        # reads, and `global` is the location that SDK takes when it is told none.
        Way(
            name="google-cloud",
            about="Claude Platform on Google Cloud: Anthropic's API, billed through "
            "Google Cloud",
            sets=(("CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD", "1"),),
            asks=(
                Asked(env="ANTHROPIC_GOOGLE_CLOUD_PROJECT", about="the project id"),
                Asked(
                    env="ANTHROPIC_GOOGLE_CLOUD_LOCATION",
                    about="the location",
                    fixed="global",
                ),
                Asked(
                    env="ANTHROPIC_GOOGLE_CLOUD_WORKSPACE_ID",
                    about="the workspace, as `wrkspc_...`",
                ),
            ),
        ),
    ),
)
