"""What a flow declares, read off its collections: `declaring`."""

from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003 -- resolved at runtime by declaring
from types import SimpleNamespace
from typing import TYPE_CHECKING, Annotated, Any, NotRequired, Required

import pydantic
import pytest

from hmz.flows import (
    Agent,
    AgentCollection,
    AntigravityAgent,
    AppleContainerEnv,
    ClaudeCodeAgent,
    CodexAgent,
    CPUEnvMixin,
    DeepSeekHarnessAgent,
    DevinAgent,
    DockerEnv,
    DriverEnv,
    DriverEnvPool,
    Env,
    EnvCollection,
    EnvDriverKind,
    EnvPool,
    EnvPoolCollection,
    FilesEnvMixin,
    FlowDefinitionError,
    FlowParams,
    GitEnvMixin,
    GoalCommandAgentMixin,
    GPUEnvMixin,
    GPUEnvPoolMixin,
    GrokBuildAgent,
    HarnessKind,
    ImageEnvMixin,
    KimiCodeAgent,
    LiteLLMAgent,
    LocalEnv,
    MemoryEnvMixin,
    MiMoCodeAgent,
    OhMyPiAgent,
    OpenCodeAgent,
    Outworlder,
    Permission,
    PiAgent,
    QwenCodeAgent,
    ReflectiveCommand,
    ReflectiveTool,
    RepoEnvMixin,
    ScratchDirEnvMixin,
    ShellEnvMixin,
    SlurmEnv,
    SlurmEnvPool,
    SshEnv,
)
from hmz.runtime.envdriving import Found, known
from hmz.runtime.flowing.declaring import (
    AgentRole,
    Declaration,
    EnvRole,
    Grant,
    agent_roles,
    checked_definition,
    env_roles,
    pool_roles,
    serves,
)

if TYPE_CHECKING:
    from collections.abc import Callable

HERE: dict[str, Any] = globals()


def roles_of(collection: type) -> tuple[AgentRole, ...]:
    return agent_roles(collection, HERE, {})


def envs_of(collection: type) -> tuple[EnvRole, ...]:
    return env_roles(collection, HERE, {})


# ---------------------------------------------------------------------------- grants


def test_equal_grants_are_one_grant() -> None:
    caps = frozenset({GoalCommandAgentMixin})
    assert Grant.of(caps) is Grant.of(frozenset({GoalCommandAgentMixin}))
    assert Grant.of(caps, Permission(), ("s",)) is Grant.of(caps, Permission(), ("s",))
    assert Grant.of(caps) is not Grant.of(caps, skills=("s",))
    assert Grant.of(frozenset()).capabilities == frozenset()


# ---------------------------------------------------------------------- agent roles


class Goal(Agent, GoalCommandAgentMixin): ...


class Offline(Agent):
    _permission = Permission(network=False)
    _skills = ("https://example.com/s#one",)


class Team(AgentCollection):
    coder: Goal
    reviewer: NotRequired[Offline]  # pyright: ignore[reportInvalidTypeForm] -- read as before
    claude: ClaudeCodeAgent
    person: Outworlder
    plain: Annotated[Agent, "metadata"]
    sure: Required[Agent]  # pyright: ignore[reportInvalidTypeForm] -- read as before


def test_agent_roles_read_each_key() -> None:
    coder, reviewer, claude, person, plain, sure = roles_of(Team)
    assert [one.name for one in (coder, reviewer, claude, person, plain, sure)] == [
        "coder",
        "reviewer",
        "claude",
        "person",
        "plain",
        "sure",
    ]
    assert coder.declared is Goal
    assert coder.capabilities == frozenset({GoalCommandAgentMixin})
    assert (coder.required, coder.auto, coder.harness) == (True, False, None)
    assert coder.grant is Grant.of(frozenset({GoalCommandAgentMixin}))
    assert reviewer.required is False
    assert reviewer.permission == Permission(network=False)
    assert reviewer.skills == ("https://example.com/s#one",)
    assert reviewer.grant.skills == reviewer.skills
    assert claude.harness is HarnessKind.CLAUDE
    assert (person.auto, person.harness, person.capabilities) == (
        True,
        None,
        frozenset(),
    )
    assert plain.declared is Agent
    assert sure.required is True


def test_roles_declared_inside_a_function_resolve_against_its_locals() -> None:
    class Local(Agent): ...

    class Inside(AgentCollection):
        one: Local

    (role,) = agent_roles(Inside, HERE, {"Local": Local})
    assert role.declared is Local


class Wrong(AgentCollection):
    nothing: Missing  # noqa: F821  # pyright: ignore[reportUndefinedVariable]


class NotAnAgent(AgentCollection):
    one: int


class NotAClass(AgentCollection):
    one: dict[str, Agent]


class Both(ClaudeCodeAgent, CodexAgent): ...


class TwoHarnesses(AgentCollection):
    one: Both


class EnvMixed(Agent, FilesEnvMixin): ...


class AgentWithEnvMixin(AgentCollection):
    one: EnvMixed


class Away(Outworlder, GoalCommandAgentMixin): ...


class OutworlderWithMixin(AgentCollection):
    one: Away


class BadPermission(Agent):
    _permission = "all"  # pyright: ignore[reportAssignmentType]


class WithBadPermission(AgentCollection):
    one: BadPermission


class BadSkills(Agent):
    _skills = ("ok", "")


class WithBadSkills(AgentCollection):
    one: BadSkills


class SkillsNotATuple(Agent):
    _skills = "one"  # pyright: ignore[reportAssignmentType]


class WithSkillsNotATuple(AgentCollection):
    one: SkillsNotATuple


class EnvAsAgent(AgentCollection):
    one: Env


def _nothing() -> None:
    return None


TOOL = ReflectiveTool("nothing", "Does nothing.", _nothing)
CLI = ReflectiveTool(
    "tix",
    "Files tickets.",
    mode="cli",
    commands=(ReflectiveCommand("file", "Files one.", _nothing),),
)


class ToolsNotReflectiveTools(Agent):
    tools = ("nothing",)  # pyright: ignore[reportAssignmentType]


class WithToolsNotReflectiveTools(AgentCollection):
    one: ToolsNotReflectiveTools


class ToolNamedTwice(Agent):
    tools = (TOOL, ReflectiveTool("nothing", "Does nothing again.", _nothing))


class WithToolNamedTwice(AgentCollection):
    one: ToolNamedTwice


class ToolNamedTwiceAcrossModes(Agent):
    tools = (CLI, ReflectiveTool("tix", "Files tickets too.", _nothing))


class WithToolNamedTwiceAcrossModes(AgentCollection):
    one: ToolNamedTwiceAcrossModes


class Tooled(Agent):
    tools = (TOOL, CLI)


class WithTools(AgentCollection):
    one: Tooled


def test_an_agent_roles_tools_are_split_by_mode_into_its_grant() -> None:
    (role,) = roles_of(WithTools)

    assert (role.tools, role.clis) == ((TOOL,), (CLI,))
    assert role.grant is Grant.of(role.capabilities, tools=(TOOL,), clis=(CLI,))
    # Served as functions its completions call, by the one harness with no shell too.
    assert serves("litellm", role) is False  # it also holds a cli-mode tool


@pytest.mark.parametrize(
    "protocol",
    [
        ClaudeCodeAgent,
        CodexAgent,
        QwenCodeAgent,
        AntigravityAgent,
        OpenCodeAgent,
        MiMoCodeAgent,
        PiAgent,
        OhMyPiAgent,
        DeepSeekHarnessAgent,
        DevinAgent,
        GrokBuildAgent,
        KimiCodeAgent,
        LiteLLMAgent,
    ],
)
def test_a_role_typed_as_a_harness_that_takes_mcp_may_declare_mcp_tools(
    protocol: type,
) -> None:
    class Tooled(protocol):  # pyright: ignore[reportUntypedBaseClass]
        tools = (TOOL,)

    class Agents(AgentCollection):
        one: Tooled

    (role,) = agent_roles(Agents, HERE, {"Tooled": Tooled})

    assert role.tools == (TOOL,)


class LiteLLMTooled(LiteLLMAgent):
    tools = (TOOL,)


class WithLiteLLMTools(AgentCollection):
    one: LiteLLMTooled


class KimiShelving(KimiCodeAgent):
    tools = (CLI,)


class WithKimiClis(AgentCollection):
    one: KimiShelving


def test_a_role_typed_as_a_harness_without_mcp_may_declare_cli_tools() -> None:
    (role,) = roles_of(WithKimiClis)

    assert role.clis == (CLI,)


class Shelving(Agent):
    tools = (CLI,)


class WithClis(AgentCollection):
    one: Shelving


class LiteLLMShelving(LiteLLMAgent):
    tools = (CLI,)


class WithLiteLLMClis(AgentCollection):
    one: LiteLLMShelving


class OutworlderShelving(Outworlder):
    tools = (CLI,)


class WithOutworlderClis(AgentCollection):
    one: OutworlderShelving


def test_a_role_with_cli_tools_is_served_by_any_harness_but_litellm() -> None:
    (role,) = roles_of(WithClis)

    assert serves("claude", role)
    assert serves("kimi", role)
    assert not serves("litellm", role)


def test_a_role_with_mcp_tools_is_served_by_every_harness() -> None:
    class Offering(Agent):
        tools = (TOOL,)

    class Agents(AgentCollection):
        one: Offering

    (role,) = agent_roles(Agents, HERE, {"Offering": Offering})

    assert all(serves(kind.value, role) for kind in HarnessKind)
    assert role.unserved(HarnessKind.LITELLM) is None


class OldTools(Agent):
    _tools = (TOOL,)


class WithOldTools(AgentCollection):
    one: OldTools


class OldClis(Agent):
    clis = (CLI,)


class WithOldClis(AgentCollection):
    one: OldClis


class OlderClis(Agent):
    _clis = (CLI,)


class WithOlderClis(AgentCollection):
    one: OlderClis


@pytest.mark.parametrize(
    ("collection", "says"),
    [
        (Wrong, "cannot be resolved"),
        (NotAnAgent, "is not an Agent"),
        (NotAClass, "is not a class"),
        (TwoHarnesses, "no agent is both"),
        (AgentWithEnvMixin, "environment's mixins"),
        (OutworlderWithMixin, "has no harness or mixins"),
        (WithBadPermission, "_permission is not a Permission"),
        (WithBadSkills, "_skills is not a tuple"),
        (WithSkillsNotATuple, "_skills is not a tuple"),
        (EnvAsAgent, "is not an Agent"),
        (WithToolsNotReflectiveTools, "tools is not a tuple of ReflectiveTool"),
        (WithToolNamedTwice, "tools names one tool twice"),
        (WithToolNamedTwiceAcrossModes, "tools names one tool twice"),
        (
            WithLiteLLMClis,
            "cli-mode tools, which need an agent with a shell, and litellm is a model",
        ),
        (WithOutworlderClis, "an Outworlder is handed no tools"),
        (WithOldTools, r"_tools is no longer read: name it tools"),
        (WithOldClis, r"clis is no longer read: .*ReflectiveTool\(mode='cli'\)"),
        (WithOlderClis, r"_clis is no longer read: .*ReflectiveTool\(mode='cli'\)"),
    ],
)
def test_agent_roles_refuse(collection: type, says: str) -> None:
    with pytest.raises(FlowDefinitionError, match=says):
        roles_of(collection)


# ------------------------------------------------------------------------ env roles


class Big(Env, CPUEnvMixin, MemoryEnvMixin, GPUEnvMixin, ImageEnvMixin, ShellEnvMixin):
    _cpu_count = 16
    _memory = 1 << 30
    _gpu_count = 2
    _gpu_memory = 80 << 30
    _image = "python:3.13"


class Files(Env, FilesEnvMixin): ...


class OneCPU(Env, CPUEnvMixin):
    _cpu_count = 1


class Here(LocalEnv): ...


class Places(EnvCollection):
    big: Big
    files: NotRequired[Files]  # pyright: ignore[reportInvalidTypeForm] -- read as before
    one: OneCPU
    here: Here
    plain: Env


def test_env_roles_read_each_key() -> None:
    big, files, one, here, plain = envs_of(Places)
    assert (big.cpu_count, big.memory, big.gpu_count, big.gpu_memory, big.image) == (
        16,
        1 << 30,
        2,
        80 << 30,
        "python:3.13",
    )
    assert big.resources is True
    assert ShellEnvMixin in big.capabilities
    assert big.grant is Grant.of(big.capabilities)
    assert (files.required, files.capabilities) == (False, frozenset({FilesEnvMixin}))
    assert files.resources is False
    assert (one.cpu_count, one.resources) == (1, False)
    assert here.auto is True
    assert (plain.auto, plain.image, plain.cpu_count) == (False, "", 0)


class NegativeCPU(Env, CPUEnvMixin):
    _cpu_count = -1


class BoolGPU(Env, GPUEnvMixin):
    _gpu_count = True


class SpacedImage(Env, ImageEnvMixin):
    _image = "two words"


class AgentMixed(Env, GoalCommandAgentMixin): ...


class WithNegativeCPU(EnvCollection):
    one: NegativeCPU


class WithBoolGPU(EnvCollection):
    one: BoolGPU


class WithSpacedImage(EnvCollection):
    one: SpacedImage


class WithAgentMixin(EnvCollection):
    one: AgentMixed


class AgentAsEnv(EnvCollection):
    one: Agent


@pytest.mark.parametrize(
    ("collection", "says"),
    [
        (WithNegativeCPU, "_cpu_count is not a whole number"),
        (WithBoolGPU, "_gpu_count is not a whole number"),
        (WithSpacedImage, "_image is not an image"),
        (WithAgentMixin, "agent's mixins"),
        (AgentAsEnv, "is not an Env"),
    ],
)
def test_env_roles_refuse(collection: type, says: str) -> None:
    with pytest.raises(FlowDefinitionError, match=says):
        envs_of(collection)


# ------------------------------------------------------------------- driver-typed roles


class Box(DockerEnv, GPUEnvMixin):
    image = "python:3.13"


class Mac(AppleContainerEnv, GPUEnvMixin): ...


class SshAndSlurm(SshEnv, SlurmEnv): ...


class Repoed(Env, RepoEnvMixin): ...


class Machines(EnvCollection):
    box: Box
    host: SshEnv
    here: LocalEnv
    common: Repoed


def test_a_role_typed_as_a_drivers_own_is_bound_to_it() -> None:
    box, host, here, common = envs_of(Machines)
    assert (box.driver, box.image, box.gpu_count) == (
        EnvDriverKind.DOCKER,
        "python:3.13",
        1,
    )
    assert host.driver is EnvDriverKind.SSH
    assert {ShellEnvMixin, FilesEnvMixin, ScratchDirEnvMixin} <= host.capabilities
    assert (here.driver, here.auto) == (EnvDriverKind.LOCAL, True)
    assert common.driver is None
    assert common.capabilities == {ShellEnvMixin, FilesEnvMixin, GitEnvMixin}


class OnMac(EnvCollection):
    one: Mac


class OnBoth(EnvCollection):
    one: SshAndSlurm


@pytest.mark.parametrize(
    ("collection", "says"),
    [(OnMac, "apple-container environment has no GPU"), (OnBoth, "both ssh's and")],
)
def test_a_driver_typed_role_is_checked(collection: type, says: str) -> None:
    with pytest.raises(FlowDefinitionError, match=says):
        envs_of(collection)


class Imaged(SlurmEnv, ImageEnvMixin):
    image = "python:3.13"


class OnSlurm(EnvCollection):
    one: Imaged


def test_a_slurm_role_declaring_an_image_is_taken_and_its_image_read_past() -> None:
    (one,) = envs_of(OnSlurm)

    assert one.driver == EnvDriverKind.SLURM


# --------------------------------------------------------- roles typed as a found driver


def package(id_: str, mixins: tuple[str, ...], pool: str) -> SimpleNamespace:
    """An env driver found as a package, as far as what it serves."""
    return SimpleNamespace(
        id=id_,
        manifest=SimpleNamespace(
            driver=SimpleNamespace(
                env_mixins=mixins, pool=pool, here_default=False, address=None
            )
        ),
    )


@pytest.fixture
def toys(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two env drivers found as packages, `toy` and `cpu`.

    `toy` serves GPUs and fills no pool; `cpu` serves CPUs alone, and fills compute pools.
    """
    found = Found(
        (package("toy", ("cpu", "gpu"), "none"), package("cpu", ("cpu",), "compute"))  # pyright: ignore[reportArgumentType]
    )
    monkeypatch.setattr(known, "drivers", lambda: found)


def test_a_role_typed_as_a_found_drivers_own_is_bound_to_it(toys: None) -> None:
    del toys

    class Toy(DriverEnv, GPUEnvMixin):
        driver = "toy"

    class Toys(EnvCollection):
        one: Toy

    (one,) = env_roles(Toys, {**HERE, "Toy": Toy}, {})
    assert (one.driver, one.gpu_count, one.auto) == ("toy", 1, False)
    assert {ShellEnvMixin, FilesEnvMixin, ScratchDirEnvMixin} <= one.capabilities


def test_a_found_drivers_own_takes_only_the_mixins_it_serves(toys: None) -> None:
    del toys

    class Imaged(DriverEnv, ImageEnvMixin):
        driver = "toy"

    class Roles(EnvCollection):
        one: Imaged

    with pytest.raises(
        FlowDefinitionError,
        match=r"a toy environment has no image to start from \(toy serves cpu, gpu\)",
    ):
        env_roles(Roles, {**HERE, "Imaged": Imaged}, {})


@pytest.mark.parametrize(
    ("driver", "says"),
    [
        (
            "nope",
            (
                "no env driver nope is installed; install it with hmz driver env "
                "install, or name one of cpu, "
            ),
        ),
        ("No_Id", "which is no env driver's id"),
    ],
)
def test_a_driver_there_is_none_of_is_refused(
    toys: None, driver: str, says: str
) -> None:
    del toys
    named = driver

    class Unknown(DriverEnv):
        driver = named

    class Roles(EnvCollection):
        one: Unknown

    with pytest.raises(FlowDefinitionError, match=says):
        env_roles(Roles, {**HERE, "Unknown": Unknown}, {})


def test_a_pool_is_held_to_what_pools_its_driver_fills(toys: None) -> None:
    del toys

    class Toy(DriverEnv):
        driver = "toy"

    class Cpu(DriverEnv):
        driver = "cpu"

    class Toys(DriverEnvPool[Toy]): ...

    class Gpus(DriverEnvPool[Cpu], GPUEnvPoolMixin): ...

    class Cpus(DriverEnvPool[Anything]):  # pyright: ignore[reportInvalidTypeArguments]
        driver = "cpu"

    found = {**HERE, "Toy": Toy, "Cpu": Cpu, "Toys": Toys, "Gpus": Gpus, "Cpus": Cpus}

    class Fills(EnvPoolCollection):
        one: Cpus

    (one,) = pool_roles(Fills, found, {})
    assert (one.env.declared, one.env.driver) == (Anything, "cpu")
    for pool, says in (
        (Toys, "toy fills no pool"),
        (Gpus, "a cpu pool has no GPUs to cap"),
    ):
        refused = type(
            "Refused", (EnvPoolCollection,), {"__annotations__": {"one": pool}}
        )
        with pytest.raises(FlowDefinitionError, match=says):
            pool_roles(refused, found, {})


# ---------------------------------------------------------------------- declaration


def test_a_declaration_finds_its_roles_by_name() -> None:
    roles, eroles = roles_of(Team), envs_of(Places)
    said = Declaration("f", "m:f", None, False, False, roles, eroles, FlowParams)
    assert said.agent("coder") is roles[0]
    assert said.env("files") is eroles[1]
    assert said.agent("nobody") is None
    assert said.env("nowhere") is None


# ---------------------------------------------------------------------- definition


class Nothing(FlowParams):
    pass


async def a_flow(task: str, *, agents: Any, envs: Any, params: Any, ctx: Any) -> None:
    """Does a thing.

    And more besides.
    """
    del task, agents, envs, params, ctx


async def loose(task: str, **rest: Any) -> None:
    del task, rest


async def undocumented(
    task: str, *, agents: Any, envs: Any, params: Any, ctx: Any
) -> None:
    del task, agents, envs, params, ctx


def check(fn: Callable[..., Any], **said: Any) -> tuple[str, str | None]:
    given: dict[str, Any] = {
        "agents": AgentCollection,
        "envs": EnvCollection,
        "params": Nothing,
        "name": None,
        "description": None,
    }
    given.update(said)
    return checked_definition(fn, **given)[:2]


def test_a_flow_need_not_take_its_context() -> None:
    assert check(no_ctx) == ("no_ctx", None)


def test_checked_definition_fills_in_the_name_and_description() -> None:
    assert check(a_flow) == ("a_flow", "Does a thing.")
    assert check(a_flow, name="x.y-z", description="") == ("x.y-z", None)
    assert check(a_flow, agents=Team, envs=Places) == ("a_flow", "Does a thing.")
    assert check(loose) == ("loose", None)
    assert check(undocumented, description="Said.") == ("undocumented", "Said.")


def sync(task: str, *, agents: Any, envs: Any, params: Any, ctx: Any) -> None:
    del task, agents, envs, params, ctx


async def no_task(*, agents: Any, envs: Any, params: Any, ctx: Any) -> None:
    del agents, envs, params, ctx


async def no_ctx(task: str, *, agents: Any, envs: Any, params: Any) -> None:
    del task, agents, envs, params


async def extra(
    task: str, *, agents: Any, envs: Any, params: Any, ctx: Any, more: int
) -> None:
    del task, agents, envs, params, ctx, more


class WithBudget(FlowParams):
    budget: int = 0


class WithBudgetAlias(FlowParams):
    spend: int = pydantic.Field(default=0, alias="budget")


class Unrelated(dict[str, Any]): ...


@pytest.mark.parametrize(
    ("fn", "said", "says"),
    [
        (sync, {}, "is an `async def`"),
        (no_task, {}, "takes the task"),
        (extra, {}, "`more` has no default"),
        (a_flow, {"agents": Unrelated}, "is not an AgentCollection"),
        (a_flow, {"agents": Places}, "is not an AgentCollection"),
        (a_flow, {"envs": Team}, "is not an EnvCollection"),
        (a_flow, {"params": dict}, "is not a FlowParams"),
        (a_flow, {"params": WithBudget}, "run's budget"),
        (a_flow, {"params": WithBudgetAlias}, "run's budget"),
        (a_flow, {"name": "a:b"}, "is not a flow name"),
        (a_flow, {"name": ""}, "is not a flow name"),
        (a_flow, {"name": 3}, "is not a flow name"),
    ],
)
def test_checked_definition_refuses(
    fn: Callable[..., Any], said: dict[str, Any], says: str
) -> None:
    with pytest.raises(FlowDefinitionError, match=says):
        check(fn, **said)


class Job(SlurmEnv, GPUEnvMixin): ...


class Jobs(SlurmEnvPool[Job]): ...


class Anything(Env, ShellEnvMixin): ...


class Jobbed(SlurmEnvPool[Anything]): ...  # pyright: ignore[reportInvalidTypeArguments]


class Pools(EnvPoolCollection):
    jobs: Jobs
    jobbed: Jobbed
    plain: EnvPool[Anything]


def test_a_pool_typed_as_a_drivers_own_is_bound_to_it() -> None:
    jobs, jobbed, plain = pool_roles(Pools, HERE, {})
    assert (jobs.env.declared, jobs.env.driver) == (Job, EnvDriverKind.SLURM)
    assert (jobbed.env.declared, jobbed.env.driver) == (
        Anything,
        EnvDriverKind.SLURM,
    )
    assert jobs.max_gpu_count is None
    assert plain.env.driver is None


class Boxed(DockerEnv): ...


class Mismatched(SlurmEnvPool[Boxed]): ...


class BadPools(EnvPoolCollection):
    one: Mismatched


def test_a_pool_for_one_driver_cannot_hold_anothers_environments() -> None:
    with pytest.raises(FlowDefinitionError, match="pool for slurm cannot hand out"):
        pool_roles(BadPools, HERE, {})


class SeqCoder(Agent, GoalCommandAgentMixin): ...


class SequenceTeam(AgentCollection):
    lead: Agent
    chasers: list[SeqCoder]
    reviewers: tuple[Agent, ...]
    watchers: Sequence[Agent]
    extras: list[Agent] | None = None
    backups: tuple[SeqCoder, ...] = ()
    opt_list: NotRequired[list[Agent]]  # pyright: ignore[reportInvalidTypeForm]


def test_agent_roles_unwraps_sequence_annotations_and_preserves_container() -> None:
    roles = {role.name: role for role in agent_roles(SequenceTeam, HERE, {})}
    assert roles["lead"].multiple is False
    assert roles["lead"].container is None

    assert roles["chasers"].multiple is True
    assert roles["chasers"].container is list
    assert roles["chasers"].declared is SeqCoder
    assert roles["chasers"].required is True

    assert roles["reviewers"].multiple is True
    assert roles["reviewers"].container is tuple
    assert roles["reviewers"].declared is Agent
    assert roles["reviewers"].required is True

    assert roles["watchers"].multiple is True
    assert roles["watchers"].container is tuple
    assert roles["watchers"].declared is Agent
    assert roles["watchers"].required is True

    assert roles["extras"].multiple is True
    assert roles["extras"].container is list
    assert roles["extras"].required is False

    assert roles["backups"].multiple is True
    assert roles["backups"].container is tuple
    assert roles["backups"].required is False

    assert roles["opt_list"].multiple is True
    assert roles["opt_list"].container is list
    assert roles["opt_list"].required is False


class OutworlderList(AgentCollection):
    people: list[Outworlder]


class BareList(AgentCollection):
    chasers: list  # pyright: ignore[reportMissingTypeArgument]


class BareTuple(AgentCollection):
    chasers: tuple  # pyright: ignore[reportMissingTypeArgument]


class FixedTuple(AgentCollection):
    pair: tuple[Agent, Agent]


class HeteroTuple(AgentCollection):
    pair: tuple[Agent, SeqCoder]


class NonAgentList(AgentCollection):
    things: list[str]


@pytest.mark.parametrize(
    ("cls", "says"),
    [
        (OutworlderList, "Outworlder"),
        (BareList, "parameterized"),
        (BareTuple, "parameterized"),
        (FixedTuple, "variable-length"),
        (HeteroTuple, "variable-length"),
        (NonAgentList, "not an Agent"),
    ],
)
def test_agent_roles_refuses_invalid_sequence_annotations(cls: type, says: str) -> None:
    with pytest.raises(FlowDefinitionError, match=says):
        agent_roles(cls, HERE, {})
