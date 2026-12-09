"""pi's harness driver: its profile, the agent driving it, and what else hmz asks of it.

What pi is (:data:`PROFILE`) was its entry of `coganchor/backends.py`, the agent
(:mod:`.agent`) was `coganchor/agents/pi.py` and the reader of its session logs
(:mod:`.traces`) `runtime/tracing/readers/pi.py`. Each other table that said something of pi
is a capability here, holding what its entry held:

- :class:`~hmz.harnessdrivers.CanListModels`: `pi --list-models`, read as the table it prints.
- :class:`~hmz.harnessdrivers.CanReadTraces`: its session logs, read into a trace.
- :class:`~hmz.harnessdrivers.CanAdopt`: where those logs are, for a chat to carry one on.
- :class:`~hmz.harnessdrivers.CanMirror`: `~/.pi`, which stays on this machine.
- :class:`~hmz.harnessdrivers.CanAccount`: pointed at a local gateway with `/v1` after it.

Oh My Pi is pi's fork, and its driver (:mod:`hmz.harnessdrivers.builtin.omp`) subclasses this
one's agent and reuses this one's ladder, log layout and reader.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.harnessdrivers import (
    Accounting,
    Adoption,
    Launcher,
    Listing,
    Mirroring,
    Profile,
)
from hmz.model.accounts import Asked, Model, Way

from . import traces
from .agent import PiAgent, PiAgentConfig

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from hmz.harnessdrivers.engine import Session

#: What pi calls its thinking levels, hardest first. `off` is the model asked not to think at
#: all, which is an effort like any other here: it is the least of them, not the absence of a
#: setting.
LADDER = ("max", "xhigh", "high", "medium", "low", "minimal", "off")

#: What pi is, as everything outside its driver needs to know it.
PROFILE = Profile(
    name="pi",
    # The extensions and packages a project's settings load into it, the npm it installs
    # them with, its MCP servers, and the extensions it loads out of `.pi` itself.
    launchers=(
        Launcher(".pi/settings.json", ("extensions", "packages", "npmCommand")),
        Launcher(".pi/mcp.json", ("mcpServers.*.command",)),
        Launcher(".pi/extensions/"),
    ),
    # The providers its sign-in reaches are these: Anthropic, ChatGPT, GitHub Copilot
    # (whose token is traded for at `api.github.com`), xAI, Kimi and OpenRouter -- each
    # one's API and where it is refreshed. Signing in itself, at `github.com` and the
    # like, is done before a turn rather than during one. Then the APIs of the vendors a
    # way below takes a key of, which are not all of them the same hosts a sign-in
    # reaches: an OpenAI key goes to `api.openai.com` where a ChatGPT sign-in goes to
    # `chatgpt.com`. A gateway's host is whatever the account says, and `endpoint` below
    # is what lets it through; an Azure resource's is its `AZURE_OPENAI_BASE_URL`, which
    # is let through for the same reason. Bedrock's and Vertex's are spelled out of a
    # region, which no list written here could hold.
    hosts=(
        "api.anthropic.com",
        "platform.claude.com",
        "chatgpt.com",
        "auth.openai.com",
        "api.openai.com",
        "api.github.com",
        "api.individual.githubcopilot.com",
        "api.x.ai",
        "auth.x.ai",
        "api.kimi.com",
        "auth.kimi.com",
        "openrouter.ai",
        "generativelanguage.googleapis.com",
        "api.deepseek.com",
        "api.groq.com",
        "api.mistral.ai",
    ),
    installs="npm i -g @earendil-works/pi-coding-agent",
    # A Node script under a `node` shebang, bundle and all, so `NODE_OPTIONS` is read
    # before it starts.
    preloads="NODE_OPTIONS",
    aliases=("pi",),
    # `--fork`, which takes the session to carry in and opens the new one on top of it.
    forks=True,
    home_var="PI_CODING_AGENT_DIR",
    home_dir=".pi/agent",
    # One file per session, named for the moment it opened and the id it was given, under
    # a directory per workspace. The id is the tail of the name, so a glob on it finds the
    # session whichever workspace it was opened in.
    logs=("sessions/*/*{ident}.jsonl",),
    # A turn, another and a `--fork` write nothing else under this home.
    sessions=("sessions",),
    efforts=LADDER,
    # Two places, and both are yours: the `skills/` of its own home, and the shared one
    # under yours. Nothing under the workspace, though pi reads `.pi/skills` and
    # `.agents/skills` there too -- those are gated on the project having been trusted,
    # which a headless run has nobody to press: `--approve` overrides it for one run, and
    # pi shows no trust prompt at all under `-p`, `--mode json` or `--mode rpc`. So a
    # flow's skills are not mounted for pi: they would be copied into a directory the
    # session is not permitted to read, which is a mount that quietly does nothing. They
    # go where its own home's are instead, which is not gated (`lodges` below); a skill a
    # flow names by path is `--skill`, as `PiAgentConfig(skill_paths=...)`.
    skills=("skills/*/SKILL.md",),
    shared=(".agents/skills/*/SKILL.md",),
    # What it is started with a copy of in a virtual home for each process
    # (:mod:`hmz.coganchor.homes`): `models.json`, into which the provider an account on a
    # gateway is declared as is written, and `settings.json`, where pi saves the thinking
    # level and the model a turn moves to as the defaults for the next. Both go with it.
    rewrites=("models.json", "settings.json"),
    # And a flow's own skills go beside the user's, in that same home.
    lodges="skills",
    #
    # One file holding every provider it has been signed into, and the lock its own
    # processes serialize a refresh under. Worth knowing what these cost: pi checks
    # whether `auth.json` has changed before nearly every credential it resolves --
    # measured at 614 to 823 `statx` of that one path per process, better than half of
    # every path syscall a pi start makes -- so a turn run under a provider takes the
    # supervisor's most expensive path, a rewritten one, some eight hundred times.
    # Every provider pi knows reads its own key out of the environment, and an agent under
    # a provider must not be handed one of somebody else's. The vendors' own names, which
    # is what pi looks for; a provider that wants one sets it itself. All of them rather
    # than the dozen best known: `pi --help` enumerates what it reads, and a name left off
    # this list is a turn that was meant to run as one account and quietly ran as another
    # -- which is not a thing anybody notices until the bill arrives. The cloud ones are
    # in for the same reason: on Bedrock and on Azure the region, the profile, the
    # resource and the deployment map are half the credential, and on Vertex the project
    # and the location are -- pi takes the gcloud sign-in on this machine as a Vertex
    # account only once both are set. So are the four the gateway ways below are made of,
    # which pi itself never reads: they are what the driver writes a provider of pi's
    # `models.json` out of, and one left over from somebody's shell is a turn sent to
    # whatever gateway that shell was last pointed at.
    creds=("auth.json", "auth.json.lock"),
    ambient=(
        "AI_GATEWAY_API_KEY",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_OAUTH_TOKEN",
        "ANT_LING_API_KEY",
        "AWS_ACCESS_KEY_ID",
        "AWS_BEARER_TOKEN_BEDROCK",
        "AWS_PROFILE",
        "AWS_REGION",
        "AWS_SECRET_ACCESS_KEY",
        "AZURE_OPENAI_API_KEY",
        "AZURE_OPENAI_API_VERSION",
        "AZURE_OPENAI_BASE_URL",
        "AZURE_OPENAI_DEPLOYMENT_NAME_MAP",
        "AZURE_OPENAI_RESOURCE_NAME",
        "BASETEN_API_KEY",
        "CEREBRAS_API_KEY",
        "CLOUDFLARE_ACCOUNT_ID",
        "CLOUDFLARE_API_KEY",
        "CLOUDFLARE_GATEWAY_ID",
        "COPILOT_GITHUB_TOKEN",
        "DEEPSEEK_API_KEY",
        "FIREWORKS_API_KEY",
        "GCLOUD_PROJECT",
        "GEMINI_API_KEY",
        "GOOGLE_CLOUD_API_KEY",
        "GOOGLE_CLOUD_LOCATION",
        "GOOGLE_CLOUD_PROJECT",
        "GROQ_API_KEY",
        "HF_TOKEN",
        "KIMI_API_KEY",
        "META_API_KEY",
        "MINIMAX_API_KEY",
        "MINIMAX_CN_API_KEY",
        "MISTRAL_API_KEY",
        "MOONSHOT_API_KEY",
        "NVIDIA_API_KEY",
        "OPENAI_API_KEY",
        "OPENCODE_API_KEY",
        "OPENROUTER_API_KEY",
        "PI_GATEWAY_API",
        "PI_GATEWAY_KEY",
        "PI_GATEWAY_MODEL",
        "PI_GATEWAY_URL",
        "QWEN_TOKEN_PLAN_API_KEY",
        "QWEN_TOKEN_PLAN_CN_API_KEY",
        "RADIUS_API_KEY",
        "TOGETHER_API_KEY",
        "TYPESAFE_API_KEY",
        "XAI_API_KEY",
        "XIAOMI_API_KEY",
        "XIAOMI_TOKEN_PLAN_AMS_API_KEY",
        "XIAOMI_TOKEN_PLAN_CN_API_KEY",
        "XIAOMI_TOKEN_PLAN_SGP_API_KEY",
        "ZAI_API_KEY",
        "ZAI_CODING_CN_API_KEY",
    ),
    # The one URL all three gateway ways ask for. An account on a vendor's own key spells
    # its models `provider/id` out of pi's own catalogue and names no endpoint, which is
    # what `endpoint` is to be for such a backend; an account on a gateway runs every turn
    # against the one provider the driver declares for it, under whatever id the turn
    # names -- so what that gateway serves is what a turn of it may name, bare.
    endpoint="PI_GATEWAY_URL",
    # And the OpenAI one is how the local LiteLLM gateway is spoken to: pi speaks Chat
    # Completions to it, as a provider of its own the driver declares for the turn.
    routes="openai-gateway",
    ways=(
        Way(
            name="login",
            about="pi's own /login, in a session opened for it",
            # pi signs in from inside itself, so the way in is pi, handed the terminal:
            # `/login`, whichever provider, and `/exit` when it has landed. The one thing
            # that looks like a second way in is not one: `pi auth` prints a key or a
            # bearer token and checks whether a provider is ready, and every one of its
            # three subcommands reads what is already there rather than putting anything
            # there -- so `/login` stays the only road into its own store, and every way
            # after this one is variables instead.
            argv=("pi",),
        ),
        # A vendor's key apiece, under the vendor's own name for it, which is the whole of
        # what pi needs: it reads each of them out of the environment, and a turn names the
        # model as `provider/id` -- `anthropic/claude-sonnet-4-5`, `openai/gpt-5` -- so the
        # account is told nothing on its command line. The vendors here are the ones
        # somebody choosing between ways would look for; the other thirty-odd pi reads a
        # key of are each one variable, and the `env` way every backend has sets any of
        # them, under the name `ambient` above already hushes.
        Way(
            name="anthropic-key",
            about="an Anthropic API key, from the console",
            asks=(Asked(env="ANTHROPIC_API_KEY", about="the API key", secret=True),),
        ),
        Way(
            name="anthropic-token",
            about="a long-lived Anthropic token, as `claude setup-token` prints one",
            # What pi calls a subscription's token when it is handed one rather than
            # signing in for it, and the same token Claude Code calls its own
            # `CLAUDE_CODE_OAUTH_TOKEN` -- which is why an account made either way is one
            # the other backend can be run as.
            asks=(
                Asked(
                    env="ANTHROPIC_OAUTH_TOKEN",
                    about="the token `claude setup-token` printed",
                    secret=True,
                ),
            ),
        ),
        Way(
            name="openai-key",
            about="an OpenAI API key, from the platform",
            asks=(Asked(env="OPENAI_API_KEY", about="the API key", secret=True),),
        ),
        Way(
            name="gemini-key",
            about="a Gemini API key, from Google AI Studio",
            asks=(Asked(env="GEMINI_API_KEY", about="the API key", secret=True),),
        ),
        Way(
            name="xai-key",
            about="an xAI API key, from the console",
            asks=(Asked(env="XAI_API_KEY", about="the API key", secret=True),),
        ),
        Way(
            name="openrouter-key",
            about="an OpenRouter API key",
            asks=(Asked(env="OPENROUTER_API_KEY", about="the API key", secret=True),),
        ),
        Way(
            name="deepseek-key",
            about="a DeepSeek API key, from the platform",
            asks=(Asked(env="DEEPSEEK_API_KEY", about="the API key", secret=True),),
        ),
        Way(
            name="groq-key",
            about="a Groq API key, from the console",
            asks=(Asked(env="GROQ_API_KEY", about="the API key", secret=True),),
        ),
        Way(
            name="mistral-key",
            about="a Mistral API key, from La Plateforme",
            asks=(Asked(env="MISTRAL_API_KEY", about="the API key", secret=True),),
        ),
        # pi has no variable for where a vendor is: an endpoint of somebody else's is a
        # provider of its own, declared in `models.json` under its home with the
        # protocol it speaks and at least one model, and chosen with `--provider`. So
        # these are answers kept as variables pi never reads, and the driver writes the
        # provider out of them as a turn starts -- the key as `$PI_GATEWAY_KEY` rather
        # than as itself, which pi reads back out of the environment, so that no secret
        # is written into a file that is the user's own. One way per vendor protocol,
        # each answering for every protocol of that vendor's pi speaks: OpenAI's two are
        # a question, the others' one is set.
        Way(
            name="openai-gateway",
            about=(
                "an endpoint speaking OpenAI's API -- a proxy, a router, another vendor"
            ),
            asks=(
                Asked(env="PI_GATEWAY_URL", about="where it is, as a URL"),
                Asked(env="PI_GATEWAY_KEY", about="the key it takes", secret=True),
                Asked(
                    env="PI_GATEWAY_MODEL",
                    about="the model to run, as the endpoint names it",
                ),
                Asked(
                    env="PI_GATEWAY_API",
                    about=(
                        "the protocol it speaks: openai-completions or openai-responses"
                    ),
                    fixed="openai-completions",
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
                Asked(env="PI_GATEWAY_URL", about="where it is, as a URL"),
                Asked(env="PI_GATEWAY_KEY", about="the key it takes", secret=True),
                Asked(
                    env="PI_GATEWAY_MODEL",
                    about="the model to run, as the endpoint names it",
                ),
            ),
            sets=(("PI_GATEWAY_API", "anthropic-messages"),),
        ),
        Way(
            name="gemini-gateway",
            about=(
                "an endpoint speaking Gemini's API -- a proxy, a router, another vendor"
            ),
            asks=(
                Asked(env="PI_GATEWAY_URL", about="where it is, as a URL"),
                Asked(env="PI_GATEWAY_KEY", about="the key it takes", secret=True),
                Asked(
                    env="PI_GATEWAY_MODEL",
                    about="the model to run, as the endpoint names it",
                ),
            ),
            sets=(("PI_GATEWAY_API", "google-generative-ai"),),
        ),
        # The clouds, each the variables pi's own provider for it reads: a turn names
        # `amazon-bedrock/...`, `google-vertex/...` or `azure-openai-responses/...`. The
        # cloud's own sign-in -- the AWS profile, gcloud's application default
        # credentials -- is wherever that cloud's tools keep it, outside pi's home.
        Way(
            name="bedrock",
            about="models on Amazon Bedrock, under an AWS account of yours",
            asks=(
                Asked(env="AWS_PROFILE", about="the AWS profile to run as"),
                Asked(env="AWS_REGION", about="the region", fixed="us-east-1"),
            ),
        ),
        Way(
            name="vertex",
            about="models on Vertex AI, under a Google Cloud project of yours",
            asks=(
                Asked(env="GOOGLE_CLOUD_PROJECT", about="the project id"),
                Asked(
                    env="GOOGLE_CLOUD_LOCATION",
                    about="the location",
                    fixed="us-central1",
                ),
            ),
        ),
        Way(
            name="azure",
            about="OpenAI's models on an Azure OpenAI resource of yours",
            asks=(
                Asked(
                    env="AZURE_OPENAI_BASE_URL",
                    about="the resource, as a URL: https://<resource>.openai.azure.com",
                ),
                Asked(env="AZURE_OPENAI_API_KEY", about="the API key", secret=True),
            ),
        ),
    ),
)


def _models(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """Pi's models, which it prints as a table of the providers it has credentials for.

    pi is a client of whichever providers you have signed in to rather than a backend with
    models of its own, so what it lists is what this install can actually reach.

    Args:
      profile: pi's own.
      run: What puts the question.

    Returns:
      One per model, as `provider/id`, at pi's own thinking levels -- which it says of itself
      rather than of each model.
    """
    found: list[Model] = []
    for line in run(["--list-models"]).splitlines():
        columns = line.split()
        # The line that names the columns is not a model, and neither is a line with no room
        # for a provider and an id in it.
        if len(columns) < 2 or columns[:2] == ["provider", "model"]:  # noqa: PLR2004
            continue
        found.append(
            Model(f"{columns[0]}/{columns[1]}", profile.efforts, profile.swarms)
        )
    return found


def dated(path: Path) -> str:
    """The id of a log named `<started>_<id>`, as pi and omp name one."""
    return path.stem.partition("_")[2] or path.stem


class PiDriver:
    """The harness driver `hmz.toml` names: pi's profile, its agent and its config."""

    profile = PROFILE
    agent = PiAgent
    config = PiAgentConfig

    def listing(self) -> Listing:
        """Pi is asked with `--list-models`, a table of the providers it can reach."""
        return Listing(read=_models)

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Session]:
        """Pi's sessions, read off its home by :func:`.traces.collect`."""
        return traces.collect(home, workspace, sessions, window)

    def adoption(self) -> Adoption:
        """One log a session under a directory per workspace, named `<started>_<id>`."""
        return Adoption(logs=("sessions/*/*.jsonl",), ident=dated, carried=True)

    def mirroring(self) -> Mirroring:
        """Pi's own state, which stays on this machine."""
        return Mirroring(state_paths=("~/.pi",))

    def accounting(self) -> Accounting:
        """Pointed at a gateway with `/v1` after it, which its OpenAI provider adds the path to."""
        return Accounting(versioned=True)
