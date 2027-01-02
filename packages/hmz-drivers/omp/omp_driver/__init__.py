"""Oh My Pi's harness driver: pi's, where omp is pi, and its own where the two part company.

What omp is is :data:`PROFILE`, and the agent driving it (:mod:`.agent`) a subclass of
pi's. omp keeps pi's ladder and pi's
log line for line, so its thinking levels are pi's
(:data:`hmz.harnessdrivers._shared.pi.LADDER`) and its sessions are read by pi's
reader under its own name. Its capabilities:

- :class:`~hmz.harnessdrivers.CanListModels`: `omp models --json`, with the efforts each takes.
- :class:`~hmz.harnessdrivers.CanReadTraces`: its session logs, read as pi's are.
- :class:`~hmz.harnessdrivers.CanAdopt`: where those logs are, laid out as pi lays them out.
- :class:`~hmz.harnessdrivers.CanMirror`: `~/.omp`, which stays on this machine.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any, cast

from hmz.harnessdrivers import Adoption, Launcher, Listing, Mirroring, Profile
from hmz.harnessdrivers._shared.apart import beside
from hmz.harnessdrivers._shared.pi import LADDER, dated, traces
from hmz.harnessdrivers._shared.ways import Asked, Way
from hmz.harnessdrivers.engine import Model, loaded, rungs

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from hmz.harnessdrivers.engine import Session

    from .agent import OhMyPiAgent, OhMyPiAgentConfig

#: What of a project's a CLI run apart from its work is refused on. The rest of what it
#: reads counts for trust alone.
_APART = (
    Launcher(".omp/settings.json", ("extensions",)),
    Launcher(".omp/config.yml", ("extensions",)),
    Launcher(".omp/mcp.json", ("mcpServers.*.command",)),
    Launcher(".omp/.mcp.json", ("mcpServers.*.command",)),
    Launcher("mcp.json", ("mcpServers.*.command",)),
    # A project's own `.mcp.json`, as Claude Code reads it.
    Launcher(".mcp.json", ("mcpServers.*.command", "mcpServers.*.headersHelper")),
    *(
        Launcher(f".{under}/{kind}/")
        for under in ("omp", "claude", "codex", "gemini")
        for kind in ("hooks", "tools")
    ),
    Launcher(".omp/extensions/"),
)

#: What omp is, as everything outside its driver needs to know it.
PROFILE = Profile(
    name="omp",
    # The extensions its settings name, the ones it loads -- with hooks and tools -- out of
    # `.omp` and the other CLIs' directories it reads, and the MCP servers it spawns.
    launchers=beside(
        _APART,
        (
            Launcher(".omp/settings.json", ("extensions",)),
            Launcher(".omp/config.yml", ("extensions",)),
            Launcher(".omp/mcp.json", ("mcpServers.*.command",)),
            Launcher(".omp/.mcp.json", ("mcpServers.*.command",)),
            Launcher("mcp.json", ("mcpServers.*.command",)),
            # A project's own `.mcp.json`, as Claude Code reads it, and the MCP servers it
            # reads of Claude's, Codex's and OpenCode's.
            Launcher(
                ".mcp.json", ("mcpServers.*.command", "mcpServers.*.headersHelper")
            ),
            Launcher(".claude/.mcp.json", ("mcpServers.*.command",)),
            Launcher(".claude/mcp.json", ("mcpServers.*.command",)),
            Launcher(".codex/config.toml", ("mcp_servers.*.command",)),
            Launcher("opencode.json", ("mcp.*.command",)),
            Launcher("opencode.jsonc", ("mcp.*.command",)),
            # Read into its environment from the directory it starts in, which is its work.
            Launcher(".env"),
            *(
                Launcher(f".{under}/{kind}/")
                for under in ("omp", "claude", "codex", "gemini")
                for kind in ("hooks", "tools")
            ),
            Launcher(".omp/extensions/"),
        ),
    ),
    # pi's hosts, being pi's providers: omp signs in to the same ones and takes the same
    # vendors' keys, and a provider of its own declared in `models.yml` is let through by
    # its driver, as pi's `models.json` is by pi's.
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
    installs="curl -fsSL https://omp.sh/install | sh",
    # No preload: what that line installs is one executable Bun compiled with its runtime
    # inside, which reads no `NODE_OPTIONS`, and one installed through Bun runs on Bun.
    aliases=("omp", "oh-my-pi"),
    # `--fork`, which takes a saved session by id and opens a new one carrying it.
    forks=True,
    home_var="PI_CODING_AGENT_DIR",
    home_dir=".omp/agent",
    # pi's layout: `sessions/<workspace>/<started>_<id>.jsonl`, and beside each the
    # directory of what its tools left, named the same. `--resume` finds a session by
    # reading these, wherever it was opened, so they are the whole of what one needs.
    logs=("sessions/*/*{ident}.jsonl",),
    sessions=("sessions",),
    # pi's ladder, and `off` again among the rungs it takes and does not list: `omp models`
    # names a model's efforts, and every one that thinks can be asked not to.
    efforts=LADDER,
    beyond=("off",),
    # Its own under its home and the shared one under yours, and both of a project's own,
    # which -- unlike pi's -- are read in RPC mode with no trust to be granted first. A
    # flow's skills go beside the ones of its own home, in a virtual home for each process
    # that links to everything else of the user's.
    skills=("skills/*/SKILL.md",),
    shared=(".agents/skills/*/SKILL.md",),
    works=(".omp/skills/*/SKILL.md", ".agents/skills/*/SKILL.md"),
    lodges="skills",
    # No `creds`, and so no `login` way below: omp keeps its sign-ins in `agent.db`, the
    # SQLite database it keeps its settings and its usage in too, which no copy answering
    # reads could stand in for. An agent given no provider runs as whatever this machine's
    # omp is signed in to; one given a provider runs on that provider's key. Every
    # variable omp reads a key or a cloud's account out of is hushed for the second, so
    # that a key left in a shell is not the account a turn quietly runs as -- these are
    # the ones its provider table and `--help` name -- and every address it would send one of
    # those keys to instead of the vendor, with the location read before a Google account's
    # own and the headers sent to an Anthropic gateway in place of the key. `OPENAI_BASE_URL`
    # is none of them: it reads that one only for a model with no address of its own, and
    # each of its models has one.
    ambient=(
        "ABLITERATION_API_KEY",
        "AIAND_API_KEY",
        "AIAND_BASE_URL",
        "AIMLAPI_API_KEY",
        "AI_GATEWAY_API_KEY",
        "ALIBABA_CODING_PLAN_API_KEY",
        "ALIBABA_TOKEN_PLAN_API_KEY",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_CUSTOM_HEADERS",
        "ANTHROPIC_FOUNDRY_API_KEY",
        "ANTHROPIC_OAUTH_TOKEN",
        "AWS_ACCESS_KEY_ID",
        "AWS_BEARER_TOKEN_BEDROCK",
        "AWS_PROFILE",
        "AWS_REGION",
        "AWS_SECRET_ACCESS_KEY",
        "AZURE_OPENAI_API_KEY",
        "AZURE_OPENAI_BASE_URL",
        "AZURE_OPENAI_RESOURCE_NAME",
        "BAILIAN_TOKEN_PLAN_API_KEY",
        "BASETEN_API_KEY",
        "BIFROST_API_KEY",
        "BIFROST_BASE_URL",
        "BIGMODEL_API_KEY",
        "CEREBRAS_API_KEY",
        "CHARM_HYPER_API_KEY",
        "CLAUDE_CODE_USE_FOUNDRY",
        "CLINE_API_KEY",
        "CLOUDFLARE_AI_GATEWAY_API_KEY",
        "CLOUDSDK_AUTH_ACCESS_TOKEN",
        "COMMAND_CODE_API_KEY",
        "COPILOT_GITHUB_TOKEN",
        "COREWEAVE_API_KEY",
        "COREWEAVE_PROJECT",
        "CURSOR_ACCESS_TOKEN",
        "DEEPINFRA_API_KEY",
        "DEEPSEEK_API_KEY",
        "DEVIN_API_KEY",
        "FIREPASS_API_KEY",
        "FIREWORKS_API_KEY",
        "FOUNDRY_BASE_URL",
        "FUGU_API_KEY",
        "FUGU_BASE_URL",
        "GEMINI_API_KEY",
        "GITLAB_TOKEN",
        "GMI_API_KEY",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "GOOGLE_CLOUD_ACCESS_TOKEN",
        "GOOGLE_CLOUD_API_KEY",
        "GOOGLE_CLOUD_LOCATION",
        "GOOGLE_CLOUD_PROJECT",
        "GOOGLE_VERTEX_LOCATION",
        "GROQ_API_KEY",
        "HF_TOKEN",
        "HUGGINGFACE_HUB_TOKEN",
        "HYPER_API_KEY",
        "KILO_API_KEY",
        "KIMI_API_KEY",
        "KIMI_CODE_BASE_URL",
        "KIMI_CODE_GLOBAL_API_KEY",
        "KIMI_SEARCH_API_KEY",
        "KIMI_SEARCH_BASE_URL",
        "LITELLM_API_KEY",
        "LITELLM_BASE_URL",
        "LLAMA_CPP_API_KEY",
        "LLAMA_CPP_BASE_URL",
        "LM_STUDIO_API_KEY",
        "LM_STUDIO_BASE_URL",
        "META_API_KEY",
        "MINIMAX_API_KEY",
        "MINIMAX_CODE_API_KEY",
        "MINIMAX_CODE_CN_API_KEY",
        "MISTRAL_API_KEY",
        "MODAL_BASE_URL",
        "MODAL_PROXY_TOKEN",
        "MODEL_API_KEY",
        "MOONSHOT_API_KEY",
        "MOONSHOT_BASE_URL",
        "MOONSHOT_SEARCH_API_KEY",
        "MOONSHOT_SEARCH_BASE_URL",
        "NANO_GPT_API_KEY",
        "NOVITA_API_KEY",
        "NVIDIA_API_KEY",
        "OLLAMA_API_KEY",
        "OLLAMA_BASE_URL",
        "OLLAMA_CLOUD_API_KEY",
        "OLLAMA_HOST",
        "OMP_AUTH_BROKER_TOKEN",
        "OMP_AUTH_BROKER_URL",
        "OPENAI_API_KEY",
        "OPENAI_CODEX_OAUTH_TOKEN",
        "OPENCODE_API_KEY",
        "OPENROUTER_API_KEY",
        "OTARI_API_KEY",
        "OTARI_BASE_URL",
        "QIANFAN_API_KEY",
        "QWEN_OAUTH_TOKEN",
        "QWEN_PORTAL_API_KEY",
        "SAKANA_API_KEY",
        "SAKANA_BASE_URL",
        "SILICONFLOW_API_KEY",
        "SILICONFLOW_CN_API_KEY",
        "STENCIL_API_KEY",
        "STENCIL_CLOUD_URL",
        "STENCIL_SEARCH_URL",
        "STENCIL_SPOTLIGHT_URL",
        "SYNTHETIC_API_KEY",
        "TOGETHER_API_KEY",
        "TYPESAFE_API_KEY",
        "TYPESAFE_BASE_URL",
        "UMANS_AI_CODING_PLAN_API_KEY",
        "VENICE_API_KEY",
        "VERCEL_AI_GATEWAY_API_KEY",
        "VLLM_API_KEY",
        "WAFER_SERVERLESS_API_KEY",
        "WANDB_API_KEY",
        "XAI_API_KEY",
        "XAI_BASE_URL",
        "XAI_OAUTH_TOKEN",
        "XIAOMI_API_KEY",
        "XIAOMI_TOKEN_PLAN_AMS_API_KEY",
        "XIAOMI_TOKEN_PLAN_CN_API_KEY",
        "XIAOMI_TOKEN_PLAN_SGP_API_KEY",
        "YOLO_AUTO_API_KEY",
        "ZAI_API_KEY",
        "ZENMUX_API_KEY",
        "ZHIPU_API_KEY",
    ),
    # A vendor's key apiece under the vendor's own name, which omp reads out of the
    # environment as pi does, and a turn names the model `provider/id`. The rest of what it
    # reads a key of is the `env` way every backend has.
    ways=(
        Way(
            name="anthropic-key",
            about="an Anthropic API key, from the console",
            asks=(Asked(env="ANTHROPIC_API_KEY", about="the API key", secret=True),),
        ),
        Way(
            name="anthropic-token",
            about="a long-lived Anthropic token, as `claude setup-token` prints one",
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
    ),
)


def _models(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """What omp runs, which it lists as JSON with the efforts each model takes.

    A client of whichever providers it is signed in to or holds a key of, as pi is, so what it
    lists is what this install can reach -- its `models.yml` providers among them.

    Args:
      profile: omp's own.
      run: What puts the question.

    Returns:
      One per model, as `provider/id`, at the efforts omp says it takes and `off` beside them,
      which every model that thinks takes and none lists. A model that does not think is
      offered at no rung.

    Raises:
      ValueError: If what it printed cannot be read.
    """
    found: list[Model] = []
    for one in cast("list[Any]", loaded(run(["models", "--json"])).get("models") or []):
        model = cast("dict[str, Any]", one)
        if not model.get("selector"):
            continue
        efforts = (
            rungs(profile, model.get("thinking")) if model.get("reasoning") else ()
        )
        found.append(Model(str(model["selector"]), efforts, profile.swarms))
    return found


class OmpDriver:
    """The harness driver `hmz.toml` names: omp's profile, its agent and its config."""

    profile = PROFILE

    @property
    def agent(self) -> type[OhMyPiAgent]:
        """The class driving it, imported with the engine it is written on."""
        from .agent import OhMyPiAgent

        return OhMyPiAgent

    @property
    def config(self) -> type[OhMyPiAgentConfig]:
        """What that is built from."""
        from .agent import OhMyPiAgentConfig

        return OhMyPiAgentConfig

    def listing(self) -> Listing:
        """Omp is asked with `models --json`, which says the efforts each model takes."""
        return Listing(read=_models)

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Session]:
        """Omp's sessions, which are pi's sessions under omp's own home.

        Read by pi's reader: omp keeps pi's log line for line in every record it reads.
        Checked against `omp 19.4.10` (`"version": 3`).
        """
        return traces.collect(home, workspace, sessions, window, backend="omp")

    def adoption(self) -> Adoption:
        """Pi's layout: one log a session, under a directory per workspace."""
        return Adoption(logs=("sessions/*/*.jsonl",), ident=dated, carried=True)

    def mirroring(self) -> Mirroring:
        """`~/.omp`: its home, caches, logs and the native addons it unpacks, all of it.

        The addons are part of its program besides (:func:`natives`).
        """
        return Mirroring(state_paths=("~/.omp",), programs=natives)


def natives(program: str, shebang: tuple[str, ...]) -> list[str]:
    """Where omp unpacks the native addons it loads: where `PI_NATIVES_DIR` says, else its home.

    Args:
      program: The program started, which says nothing here.
      shebang: The command its `#!` line names, which says nothing here either.

    Returns:
      The directory, as omp reads that variable, and `~/.omp/natives`: named whether or not
      it is there yet, since omp fills it on its first run.
    """
    del program, shebang
    from .agent import NATIVES

    said = os.environ.get(NATIVES, "").strip()
    return list(
        dict.fromkeys(
            (
                *([os.path.expanduser(said)] if said else []),  # noqa: PTH111
                os.path.expanduser("~/.omp/natives"),  # noqa: PTH111
            )
        )
    )
