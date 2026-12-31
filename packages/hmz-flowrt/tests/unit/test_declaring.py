"""What a flow declares, read off its collections."""

from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003 -- resolved as the roles are read
from typing import TYPE_CHECKING, Annotated, Any, NotRequired, Required

import pydantic
import pytest

from hmz.flows import (
    Agent,
    AgentCollection,
    AntigravityAgent,
    AppleContainerEnv,
    AskUserHookAgentMixin,
    BashEnvMixin,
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
    ForkAgentMixin,
    ForkInPlaceAgentMixin,
    GitEnvMixin,
    GoalCommandAgentMixin,
    GPUEnvMixin,
    GPUEnvPoolMixin,
    GrokBuildAgent,
    HarnessKind,
    ImageEnvMixin,
    InteractiveAgentMixin,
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
    SteeringAgentMixin,
)
from hmz.flows._internal.roles import (
    AgentRole,
    EnvRole,
    agent_roles,
    env_roles,
    pool_roles,
)
from hmz.flows._internal.signatures import checked_definition
from tests.support.core.doubles_drivers import Stated, stated

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

HERE: dict[str, Any] = globals()


@pytest.fixture(autouse=True)
def drivers() -> Iterator[Stated]:
    """The drivers installed, as far as a declaration is held to them."""
    yield from stated()


def roles_of(collection: type) -> tuple[AgentRole, ...]:
    return agent_roles(collection, HERE, {})


def envs_of(collection: type) -> tuple[EnvRole, ...]:
    return env_roles(collection, HERE, {})


# ---------------------------------------------------------------------- agent roles


class Goal(Agent, GoalCommandAgentMixin): ...


class Offline(Agent):
    permission = Permission(network=False)
    skills = ("https://example.com/s#one",)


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
    assert coder.type.declared is Goal
    assert coder.type.capabilities == frozenset({GoalCommandAgentMixin})
    assert (coder.required, coder.type.outworlder, coder.type.harness) == (
        True,
        False,
        None,
    )
    assert reviewer.required is False
    assert reviewer.type.permission == Permission(network=False)
    assert reviewer.type.skills == ("https://example.com/s#one",)
    assert claude.type.harness is HarnessKind.CLAUDE
    assert (person.type.outworlder, person.type.harness, person.type.capabilities) == (
        True,
        None,
        frozenset(),
    )
    assert plain.type.declared is Agent
    assert sure.required is True


class Talker(Agent, InteractiveAgentMixin, ForkAgentMixin): ...


class Talking(AgentCollection):
    one: Talker
    plain: Agent


class Shelled(Env, BashEnvMixin): ...


class Shells(EnvCollection):
    one: Shelled


def test_a_role_has_what_its_mixins_are_made_of() -> None:
    one, plain = roles_of(Talking)
    assert one.type.capabilities == {
        SteeringAgentMixin,
        AskUserHookAgentMixin,
        ForkAgentMixin,
        ForkInPlaceAgentMixin,
    }
    assert plain.type.capabilities == frozenset()
    (shelled,) = envs_of(Shells)
    assert shelled.type.capabilities == {BashEnvMixin, ShellEnvMixin}


def test_roles_declared_inside_a_function_resolve_against_its_locals() -> None:
    class Local(Agent): ...

    class Inside(AgentCollection):
        one: Local

    (role,) = agent_roles(Inside, HERE, {"Local": Local})
    assert role.type.declared is Local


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
    permission = "all"  # pyright: ignore[reportAssignmentType]


class WithBadPermission(AgentCollection):
    one: BadPermission


class BadSkills(Agent):
    skills = ("ok", "")


class WithBadSkills(AgentCollection):
    one: BadSkills


class SkillsNotATuple(Agent):
    skills = "one"  # pyright: ignore[reportAssignmentType]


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


def test_an_agent_roles_tools_are_all_read_whatever_their_mode() -> None:
    (role,) = roles_of(WithTools)

    assert role.type.tools == (TOOL, CLI)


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

    assert role.type.tools == (TOOL,)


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

    assert role.type.tools == (CLI,)


class Shelving(Agent):
    tools = (CLI,)


class WithClis(AgentCollection):
    one: Shelving


class LiteLLMShelving(LiteLLMAgent):
    tools = (CLI,)


class WithLiteLLMClis(AgentCollection):
    one: LiteLLMShelving


class LiteLLMOfBoth(LiteLLMAgent):
    tools = (TOOL, CLI)


class WithLiteLLMOfBoth(AgentCollection):
    one: LiteLLMOfBoth


class OutworlderShelving(Outworlder):
    tools = (CLI,)


class WithOutworlderClis(AgentCollection):
    one: OutworlderShelving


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
        (WithBadPermission, r"\.permission is not a Permission"),
        (WithBadSkills, r"\.skills is not a tuple"),
        (WithSkillsNotATuple, r"\.skills is not a tuple"),
        (EnvAsAgent, "is not an Agent"),
        (WithToolsNotReflectiveTools, "tools is not a tuple of ReflectiveTool"),
        (WithToolNamedTwice, "tools names one tool twice"),
        (WithToolNamedTwiceAcrossModes, "tools names one tool twice"),
        (
            WithLiteLLMClis,
            "cli-mode tools, which need an agent with a shell, and litellm is a model",
        ),
        (
            WithLiteLLMOfBoth,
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


class OldPermission(Agent):
    _permission = Permission()


class OldSkills(Agent):
    _skills = ("plot",)


class Grants:
    _skills = ("plot",)


class OfOldBase(Grants, Agent): ...


class BothNames(Agent):
    skills = ("plot",)
    _skills = ("plot",)


class OldOutworlder(Outworlder):
    _permission = Permission()


class OldAndOfTwoHarnesses(CodexAgent, ClaudeCodeAgent):
    _permission = Permission()


@pytest.mark.parametrize(
    ("declared", "old", "new"),
    [
        (OldPermission, "_permission", "permission"),
        (OldSkills, "_skills", "skills"),
        (OfOldBase, "_skills", "skills"),
        (BothNames, "_skills", "skills"),
        (OldOutworlder, "_permission", "permission"),
        (OldAndOfTwoHarnesses, "_permission", "permission"),
        (tuple[OldSkills, ...], "_skills", "skills"),
    ],
)
def test_req_flow_040_a_role_that_sets_an_earlier_name_is_refused(
    declared: Any, old: str, new: str
) -> None:
    """REQ-FLOW-040: the role, what it sets and what to write are named.

    So it is on a base, and beside another fault.
    """
    team = type("Team", (AgentCollection,), {"__annotations__": {"coder": declared}})
    with pytest.raises(FlowDefinitionError) as why:
        roles_of(team)
    said = str(why.value)
    assert "coder" in said
    assert f".{old} is no longer read: name it {new}" in said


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
    assert big.type.amounts == {
        "cpu_count": 16,
        "memory": 1 << 30,
        "gpu_count": 2,
        "gpu_memory": 80 << 30,
    }
    assert big.type.image == "python:3.13"
    assert ShellEnvMixin in big.type.capabilities
    assert files.required is False
    assert files.type.capabilities == frozenset({FilesEnvMixin})
    assert files.type.amounts == {}
    assert one.type.amounts == {"cpu_count": 1}
    assert here.type.local is True
    assert (plain.type.local, plain.type.image, plain.type.amounts) == (False, "", {})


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
    assert (box.type.driver, box.type.image, box.type.amounts["gpu_count"]) == (
        EnvDriverKind.DOCKER,
        "python:3.13",
        1,
    )
    assert host.type.driver is EnvDriverKind.SSH
    assert {ShellEnvMixin, FilesEnvMixin, ScratchDirEnvMixin} <= host.type.capabilities
    assert (here.type.driver, here.type.local) == (None, True)
    assert common.type.driver is None
    assert common.type.capabilities == {ShellEnvMixin, FilesEnvMixin, GitEnvMixin}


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

    assert one.type.driver == EnvDriverKind.SLURM


# --------------------------------------------------------- roles typed as a found driver


@pytest.fixture
def toys(drivers: Stated) -> None:
    """Two env drivers installed besides, `toy` and `cpu`.

    `toy` serves GPUs and fills no pool; `cpu` serves CPUs alone, and fills compute pools.
    """
    drivers.envs["toy"] = ("cpu", "gpu"), "none"
    drivers.envs["cpu"] = ("cpu",), "compute"


def test_a_role_typed_as_a_found_drivers_own_is_bound_to_it(toys: None) -> None:
    del toys

    class Toy(DriverEnv, GPUEnvMixin):
        driver = "toy"

    class Toys(EnvCollection):
        one: Toy

    (one,) = env_roles(Toys, {**HERE, "Toy": Toy}, {})
    assert (one.type.driver, one.type.amounts, one.type.local) == (
        "toy",
        {"gpu_count": 1},
        False,
    )
    assert {ShellEnvMixin, FilesEnvMixin, ScratchDirEnvMixin} <= one.type.capabilities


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
                "install, or name one of local, ssh, "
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
    assert (one.env.type.declared, one.env.type.driver) == (Anything, "cpu")
    for pool, says in (
        (Toys, "toy fills no pool"),
        (Gpus, "a cpu pool has no GPUs to cap"),
    ):
        refused = type(
            "Refused", (EnvPoolCollection,), {"__annotations__": {"one": pool}}
        )
        with pytest.raises(FlowDefinitionError, match=says):
            pool_roles(refused, found, {})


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
    assert (jobs.env.type.declared, jobs.env.type.driver) == (Job, EnvDriverKind.SLURM)
    assert (jobbed.env.type.declared, jobbed.env.type.driver) == (
        Anything,
        EnvDriverKind.SLURM,
    )
    assert "gpu_count" not in jobs.most
    assert plain.env.type.driver is None


class Boxed(DockerEnv): ...


class Mismatched(SlurmEnvPool[Boxed]): ...


class BadPools(EnvPoolCollection):
    one: Mismatched


def test_a_pool_for_one_driver_cannot_hold_anothers_environments() -> None:
    with pytest.raises(FlowDefinitionError, match="pool for slurm cannot hand out"):
        pool_roles(BadPools, HERE, {})


class Unpooled(EnvPoolCollection):
    one: Boxed


def test_a_pool_role_that_is_an_environment_is_no_pool() -> None:
    """REQ-FLOW-013."""
    with pytest.raises(
        FlowDefinitionError, match=r"Unpooled\.one: .*Boxed.* is not an EnvPool"
    ):
        pool_roles(Unpooled, HERE, {})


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
    assert roles["lead"].container is None

    assert roles["chasers"].container is list
    assert roles["chasers"].type.declared is SeqCoder
    assert roles["chasers"].required is True

    assert roles["reviewers"].container is tuple
    assert roles["reviewers"].type.declared is Agent
    assert roles["reviewers"].required is True

    assert roles["watchers"].container is tuple
    assert roles["watchers"].type.declared is Agent
    assert roles["watchers"].required is True

    assert roles["extras"].container is list
    assert roles["extras"].required is False

    assert roles["backups"].container is tuple
    assert roles["backups"].required is False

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
