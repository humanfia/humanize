"""What Codex is, as everything outside its driver needs to know it: its profile.

Where its home is and what it keeps there, its effort ladder, what it says when a turn
fails, what it reaches, and the ways an account of it is made.
"""

from __future__ import annotations

from hmz.harnessdrivers import Launcher, Profile, Sign
from hmz.harnessdrivers._shared.apart import beside
from hmz.harnessdrivers._shared.ways import Asked, Way

__all__ = ["PROFILE"]

#: What codex calls its reasoning levels. Which of them a model takes differs across its
#: models, and codex says which where it says what it runs.
_LADDER = ("ultra", "max", "xhigh", "high", "medium", "low")

#: What of a project's a CLI run apart from its work is refused on. The rest of what it
#: reads counts for trust alone.
_APART = (
    Launcher(
        ".codex/config.toml",
        ("mcp_servers.*.command", "mcp_servers.*.http_headers_helper", "hooks"),
    ),
    Launcher(".codex/hooks.json", ("hooks.*.*.hooks.*.command",)),
)

#: Codex's profile.
PROFILE = Profile(
    name="codex",
    # What a trusted project's `.codex` has it start: its MCP servers, the command one
    # over HTTP asks for its headers and the variables it sends them from, and its hooks,
    # in its config or a file of their own.
    # The rest that would -- `notify`, a provider's auth command -- it ignores there, as it
    # does its provider settings: codex 0.175.0 warns "Ignored unsupported project-local
    # config keys" for `model_provider`, `model_providers`, `openai_base_url`,
    # `chatgpt_base_url` and the realtime base URLs, and keeps its own provider.
    launchers=beside(
        _APART,
        (
            Launcher(
                ".codex/config.toml",
                (
                    "mcp_servers.*.command",
                    "mcp_servers.*.http_headers_helper",
                    "mcp_servers.*.bearer_token_env_var",
                    "mcp_servers.*.env_http_headers",
                    "hooks",
                ),
            ),
            Launcher(".codex/hooks.json", ("hooks.*.*.hooks.*.command",)),
        ),
    ),
    # A ChatGPT sign-in's turns go to `chatgpt.com/backend-api/codex` and are refreshed
    # at `auth.openai.com/oauth/token`; a key's go to the API.
    hosts=("chatgpt.com", "auth.openai.com", "api.openai.com"),
    installs="npm i -g @openai/codex",
    # `web_search` is a setting of the app server, `disabled` or `live`, and is sent in
    # both directions: a bare codex-cli 0.153.4 searches its cached index, and the older
    # `tools.web_search=false` it still takes does not stop it.
    searches=True,
    # And that app server is one per agent, not one per conversation: every thread of it
    # goes down together, which is what a watchdog has to say before it puts one down.
    shares=True,
    # `thread/fork` on that same app server: a thread id in, a thread of its own back,
    # holding what the first one had got to.
    forks=True,
    aliases=("codex",),
    home_var="CODEX_HOME",
    home_dir=".codex",
    logs=("sessions/**/rollout-*{ident}.jsonl",),
    # codex 0.153.4, traced through a turn, another on the same app server and a
    # `thread/fork` on a second one: the rollouts, archived or not, and the index of them,
    # and the databases a thread is a row of -- its state, its history, its goals, what is
    # queued for it, and the memories drawn out of it -- each named for its schema version,
    # which moves, and each with the write-ahead files beside it. And the locks and shell
    # snapshots it keeps per thread id. Its logs database is the process's, not a thread's.
    sessions=(
        "sessions",
        "archived_sessions",
        "session_index.jsonl",
        "state_*.sqlite*",
        "thread_history_*.sqlite*",
        "goals_*.sqlite*",
        "queue_*.sqlite*",
        "memories_*.sqlite*",
        "thread-writer-locks",
        "shell_snapshots",
    ),
    efforts=_LADDER,
    # Four places, which is what `skills/list` answers with: its own home, the shared
    # one under yours, and both of the directories a project may keep them in. A turn is
    # given the ones left on, as `skills.config` says which are off.
    skills=("skills/*/SKILL.md",),
    shared=(".agents/skills/*/SKILL.md",),
    works=(".agents/skills/*/SKILL.md", ".codex/skills/*/SKILL.md"),
    # What its app server rewrites: `config.toml`, where it writes the trust of every
    # workspace it opened a thread that may write in. A copy in a virtual home for each
    # server, which goes with it.
    rewrites=("config.toml",),
    # And a flow's own skills go beside the user's, in that same home.
    lodges="skills",
    # codex 0.160.0 finds a thread's rollout by the path its state database has for it,
    # written under the home it was started in: `thread/resume` and `thread/fork` read
    # nothing else, and a thread of a virtual home is one neither finds once it is gone.
    records=(("state_*.sqlite", "threads", "rollout_path"),),
    # Every app server of a run that keeps its sessions shares one state database, and
    # codex creates it as a server starts: of servers started together on a new run, those
    # that lose the race to create it exit before answering anything, and codex-cli 0.166
    # says only this. A store busy for the moment another process holds it, which a
    # server started a second later finds made.
    signs=(Sign("contended", r"failed to initialize (sqlite )?state runtime"),),
    # One file, whichever way it was signed into: the subscription's tokens and an API
    # key land in the same place, under the mode that says which of them is in force.
    creds=("auth.json",),
    # `CODEX_AUTHAPI_BASE_URL` is an account for the reason a key is: codex sends the
    # credential it was signed in with to whatever it names, so a turn run under a
    # provider with somebody's copy of it still exported would hand that provider's token
    # to somebody's endpoint. The Azure and the local ways' URLs are here although their
    # ways ask for them, because this is where a fence reads where a turn goes from: an
    # account of either sends every request there and nowhere else.
    ambient=(
        "AZURE_OPENAI_BASE_URL",
        "CODEX_API_KEY",
        "CODEX_AUTHAPI_BASE_URL",
        "CODEX_OSS_BASE_URL",
        "OPENAI_BASE_URL",
    ),
    # The OpenAI gateway way's own, rather than any of the ambient ones: codex takes a
    # provider as settings, and `model_providers.humanize.base_url` -- which is where
    # every request of such a turn goes -- is filled from this and from nothing else.
    # Azure's is a variable of its own rather than this one: what a resource lists at
    # `/models` is the models Azure has, and what a turn names is a deployment of one.
    endpoint="CODEX_PROVIDER_URL",
    ways=(
        Way(
            name="login",
            about="sign in to a ChatGPT account, in a browser",
            argv=("codex", "login"),
        ),
        Way(
            name="device",
            about="the same, from a machine with no browser on it",
            argv=("codex", "login", "--device-auth"),
        ),
        Way(
            name="key",
            about="an OpenAI API key, which codex keeps in its own store",
            argv=("codex", "login", "--with-api-key"),
            # Read off stdin by the command, which writes it where it keeps its own: an
            # environment holding a second copy would be a second place to leak it.
            asks=(
                Asked(
                    env="OPENAI_API_KEY",
                    about="the API key",
                    secret=True,
                    keep=False,
                ),
            ),
            stdin="OPENAI_API_KEY",
        ),
        Way(
            name="token",
            about="an access token, which is how an organisation hands one out",
            argv=("codex", "login", "--with-access-token"),
            asks=(
                Asked(
                    env="CODEX_ACCESS_TOKEN",
                    about="the access token",
                    secret=True,
                    keep=False,
                ),
            ),
            stdin="CODEX_ACCESS_TOKEN",
        ),
        # A ChatGPT workspace's account with no person signing in: codex trades the
        # identity token a platform mounts -- a cloud's, a CI runner's -- for the
        # workspace's own tokens at `auth.openai.com`, under the federation rule the
        # workspace's admin made for it. Read out of the environment each time it starts
        # rather than written to its store, so there is no command to run; and the file
        # is a path rather than a secret, what is in it being the platform's to rotate.
        Way(
            name="workload",
            about="a ChatGPT workspace's workload identity, where nobody signs in",
            asks=(
                Asked(
                    env="OPENAI_FEDERATION_RULE_ID",
                    about="the federation rule's id",
                ),
                Asked(
                    env="OPENAI_IDENTITY_TOKEN_FILE",
                    about="the identity token's file, as a path",
                ),
            ),
        ),
        Way(
            name="openai-gateway",
            about=(
                "an endpoint speaking OpenAI's API -- a proxy, a router, another vendor"
            ),
            asks=(
                Asked(env="CODEX_PROVIDER_URL", about="where it is, as a URL"),
                Asked(env="CODEX_PROVIDER_KEY", about="the key it takes", secret=True),
            ),
            # Codex takes a provider as settings rather than as variables, and `-c` is
            # how a setting is given for one run without writing anybody's config file.
            # These go to `codex app-server` alone, which codex-cli 0.175.0 still lets set
            # any key: elsewhere it deprecates `-c` and refuses a key it does not call
            # legacy -- though `model_provider` and `model_providers.*`, every one these
            # ways say, are among the ones it still takes there too.
            # The wire is written out rather than asked: codex takes one protocol now --
            # 0.160.0 refuses `wire_api = "chat"` as no longer supported, and will not
            # start at all on it -- so a question about it would be a question with one
            # answer and a way to get a provider that cannot run.
            args=(
                "-c",
                "model_provider=humanize",
                "-c",
                "model_providers.humanize.name=humanize",
                "-c",
                "model_providers.humanize.base_url={CODEX_PROVIDER_URL}",
                "-c",
                "model_providers.humanize.env_key=CODEX_PROVIDER_KEY",
                "-c",
                "model_providers.humanize.wire_api=responses",
            ),
        ),
        # Azure OpenAI is a provider codex has no built-in for and knows all the same: one
        # named `azure` is spoken to the way Azure's Responses API takes it, which is the
        # name this gives it. The version is a query parameter on every request, quoted
        # so that it is read as the string it is; the default is the one codex's own
        # example of an Azure provider names, and a resource on a newer one says so. The
        # key goes as a variable codex is told the name of, never on the command line.
        Way(
            name="azure",
            about="OpenAI's models on an Azure OpenAI resource of yours",
            asks=(
                Asked(
                    env="AZURE_OPENAI_BASE_URL",
                    about="where it is, as https://<resource>.openai.azure.com/openai",
                ),
                Asked(env="AZURE_OPENAI_API_KEY", about="its key", secret=True),
                Asked(
                    env="AZURE_OPENAI_API_VERSION",
                    about="the API version",
                    fixed="2025-04-01-preview",
                ),
            ),
            args=(
                "-c",
                "model_provider=humanize",
                "-c",
                "model_providers.humanize.name=azure",
                "-c",
                "model_providers.humanize.base_url={AZURE_OPENAI_BASE_URL}",
                "-c",
                "model_providers.humanize.env_key=AZURE_OPENAI_API_KEY",
                "-c",
                (
                    "model_providers.humanize.query_params.api-version"
                    '="{AZURE_OPENAI_API_VERSION}"'
                ),
                "-c",
                "model_providers.humanize.wire_api=responses",
            ),
        ),
        # Bedrock is one of codex's own providers, `amazon-bedrock`, and the one built-in
        # it lets a setting move: its endpoint, its auth, its headers and its `aws` table
        # and nothing else, the table being where the region and the profile go. Its
        # endpoint is made of the region -- `bedrock-mantle.<region>.api.aws` -- so the
        # region is asked for here rather than left to whatever this machine's AWS
        # configuration would say. A profile in that table outranks every other
        # credential codex would find, so a turn of this account is that profile's
        # whatever else is lying about.
        Way(
            name="bedrock",
            about="OpenAI's models on an AWS account of yours",
            asks=(
                Asked(env="AWS_PROFILE", about="the AWS profile to run as"),
                Asked(env="AWS_REGION", about="the region", fixed="us-east-1"),
            ),
            args=(
                "-c",
                "model_provider=amazon-bedrock",
                "-c",
                "model_providers.amazon-bedrock.aws.profile={AWS_PROFILE}",
                "-c",
                "model_providers.amazon-bedrock.aws.region={AWS_REGION}",
            ),
        ),
        # The same as a Bedrock API key rather than a profile: codex takes one from
        # `AWS_BEARER_TOKEN_BEDROCK` before any AWS credential it would otherwise find,
        # and refuses one it is given no region for.
        Way(
            name="bedrock-key",
            about="the same, with a Bedrock API key",
            asks=(
                Asked(
                    env="AWS_BEARER_TOKEN_BEDROCK",
                    about="the Bedrock API key",
                    secret=True,
                ),
                Asked(env="AWS_REGION", about="the region", fixed="us-east-1"),
            ),
            args=(
                "-c",
                "model_provider=amazon-bedrock",
                "-c",
                "model_providers.amazon-bedrock.aws.region={AWS_REGION}",
            ),
        ),
        # Open models served by Ollama or by LM Studio, each a provider codex has built in
        # under its own name. `--oss` is how `codex exec` says the same and `codex
        # app-server` does not take it, so the provider is named as a setting instead.
        # Where the server is, is the one variable codex reads it from, which a server
        # on its usual port on this machine need not be asked about. Nothing to sign in
        # to and no key to keep.
        Way(
            name="ollama",
            about="open models served by Ollama",
            asks=(
                Asked(
                    env="CODEX_OSS_BASE_URL",
                    about="where it is, as a URL",
                    fixed="http://localhost:11434/v1",
                ),
            ),
            args=("-c", "model_provider=ollama"),
        ),
        Way(
            name="lmstudio",
            about="open models served by LM Studio",
            asks=(
                Asked(
                    env="CODEX_OSS_BASE_URL",
                    about="where it is, as a URL",
                    fixed="http://localhost:1234/v1",
                ),
            ),
            args=("-c", "model_provider=lmstudio"),
        ),
    ),
)
