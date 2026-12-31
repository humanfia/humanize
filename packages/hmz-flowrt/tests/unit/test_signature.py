"""What a flow takes, read off its function's annotations and what `flow` was given."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, NotRequired, cast

import pytest

from hmz.flows import (
    Agent,
    AgentCollection,
    CPUEnvMixin,
    Env,
    EnvCollection,
    EnvPool,
    EnvPoolCollection,
    FlowContext,
    FlowDefinitionError,
    FlowParams,
    GPUEnvPoolMixin,
    Permission,
    ShellEnvMixin,
    flow,
)

if TYPE_CHECKING:
    from hmz.flows._internal.flows import FlowImpl


class Coder(Agent):
    pass


class Box(Env, ShellEnvMixin):
    pass


class Boxes(EnvPool[Box], GPUEnvPoolMixin):
    max_gpu_count = 1


class Team(AgentCollection):
    coder: Coder


class Places(EnvCollection):
    box: Box
    spare: Env | None = None


class Pools(EnvPoolCollection):
    boxes: Boxes


class Params(FlowParams):
    rounds: int = 2


def _described(made: object) -> Any:
    return cast("FlowImpl", made).roles()


async def _run(made: object) -> Any:
    """Calls a flow's function with a stand-in for each role that must be filled."""
    flow_ = cast("FlowImpl", made)
    roles = flow_.roles()

    def handed(role: str) -> Any:
        return SimpleNamespace(role=role, workdir=f"/{role}")

    given = flow_.signature().call(
        {one.name: handed(one.name) for one in roles.agents if one.required},
        {one.name: handed(one.name) for one in roles.envs if one.required},
        flow_.params_of({}),
        {one.name: handed(one.name) for one in roles.pools if one.required},
        cast("Any", SimpleNamespace(resumed=False)),
    )
    return await flow_.fn("task", **given)


async def test_roles_taken_one_by_one_are_named_by_their_parameters() -> None:
    @flow
    async def direct(
        task: str,
        coder: Coder,
        box: Box,
        boxes: Boxes,
        params: Params,
        spare: Env | None = None,
        helper: Agent | None = None,
    ) -> list[Any]:
        return [
            coder.role,
            str(box.workdir),
            spare,
            helper,
            params.rounds,
            cast("Any", boxes).role,
        ]

    said = _described(direct)
    assert [(one.name, one.required) for one in said.agents] == [
        ("coder", True),
        ("helper", False),
    ]
    assert [(one.name, one.required) for one in said.envs] == [
        ("box", True),
        ("spare", False),
    ]
    assert [one.name for one in said.pools] == ["boxes"]
    assert cast("FlowImpl", direct).expected_params is Params
    assert await _run(direct) == ["coder", "/box", None, None, 2, "boxes"]


async def test_collections_are_read_off_annotations_and_read_by_attribute_or_key() -> (
    None
):
    @flow
    async def grouped(
        task: str, agents: Team, envs: Places, pools: Pools, ctx: FlowContext
    ) -> list[Any]:
        return [
            agents.coder.role,
            agents["coder"].role,
            str(envs.box.workdir),
            envs.spare,
            dict(envs).keys() == {"box"},
            "boxes" in pools,
            ctx.resumed,
        ]

    assert await _run(grouped) == [
        "coder",
        "coder",
        "/box",
        None,
        True,
        True,
        False,
    ]


async def test_a_flow_written_with_flows_keywords_is_called_as_it_was() -> None:
    # Typed as flows written before annotations were read often are: with what declares
    # nothing, so the names say what each is.
    @flow(agents=Team, envs=Places, params=Params)
    async def old(
        task: Any, *, agents: Any, envs: Any, params: Any, ctx: Any
    ) -> list[Any]:
        del task, ctx
        return [type(agents).__name__, envs["box"].role, params.rounds]

    @flow(agents=Team, envs=Places, params=Params)
    async def loose(task: str, **said: Any) -> list[str]:
        return sorted(said)

    assert await _run(old) == ["Team", "box", 2]
    assert await _run(loose) == ["agents", "ctx", "envs", "params"]


async def test_each_may_be_given_to_flow_or_annotated_or_both() -> None:
    @flow(params=Params)
    async def mixed(task: str, envs: Places, params: Params) -> int:
        return params.rounds

    @flow(envs=Places)
    async def given(task: str, envs: Any) -> str:
        return str(envs.box.workdir)

    assert cast("FlowImpl", mixed).expected_params is Params
    assert await _run(mixed) == 2
    assert await _run(given) == "/box"


class Other(EnvCollection):
    box: Box


@pytest.mark.parametrize(
    ("given", "fn", "says"),
    [
        (
            {"envs": Other},
            "async def f(task: str, envs: Places): ...",
            "are not one class",
        ),
        (
            {"envs": Places},
            "async def f(task: str, box: Box): ...",
            "taken as roles of their own",
        ),
        (
            {},
            "async def f(task: str, envs: Places, box: Box): ...",
            "both as `envs` and as roles",
        ),
        ({"envs": Places}, "async def f(task: str): ...", "takes `envs` as a keyword"),
        ({}, "async def f(task: str, more: int): ...", "`more` has no default"),
        ({}, "async def f(task: str, a: Places, b: Places): ...", "envs twice"),
        ({}, "async def f(task: str, ctx: FlowContext, c: FlowContext): ...", "twice"),
        ({}, "async def f(task: str, /, x: Box = None, *, y: int): ...", "no default"),
    ],
)
def test_what_does_not_make_a_flow_is_refused(
    given: dict[str, Any], fn: str, says: str
) -> None:
    namespace: dict[str, Any] = dict(globals())
    exec(fn, namespace)  # noqa: S102 -- a function written for the test
    with pytest.raises(FlowDefinitionError, match=says):
        flow(**given)(namespace["f"])


# Declared at the top of the module: a flow written above the class its annotation names, which
# exists only once the module has run on -- in the module's own namespace, read when it is.
@flow
async def later(task: str, box: Later) -> str:
    return str(box.workdir)


class Later(Env, ShellEnvMixin):
    pass


def test_an_annotation_naming_what_is_defined_later_is_read_later() -> None:
    assert cast("FlowImpl", later).name == "later"
    assert [one.type.declared for one in _described(later).envs] == [Later]


def test_an_optional_role_defaults_to_none_and_none_is_one_of_one_type() -> None:
    class Bad(EnvCollection):
        spare: Env | None = cast("Any", 1)

    @flow(envs=Bad)
    async def bad(task: str, envs: Bad) -> None:
        return None

    with pytest.raises(FlowDefinitionError, match="optional role"):
        _described(bad)


def test_a_role_may_not_be_named_as_the_mapping_reads() -> None:
    reserved = type("Reserved", (EnvCollection,), {"__annotations__": {"items": Box}})

    @flow(envs=reserved)
    async def bad(task: str, envs: Any) -> None:
        return None

    with pytest.raises(FlowDefinitionError, match="may not be named 'items'"):
        _described(bad)


def test_old_notrequired_roles_are_still_optional() -> None:
    class Old(EnvCollection):
        box: Box
        spare: NotRequired[Env]  # pyright: ignore[reportInvalidTypeForm] -- read as before

    @flow(envs=Old)
    async def old(task: str, envs: Old) -> None:
        return None

    assert [(one.name, one.required) for one in _described(old).envs] == [
        ("box", True),
        ("spare", False),
    ]


def test_a_collection_is_read_only() -> None:
    places = Places(box=cast("Any", 1))
    with pytest.raises(AttributeError):
        places.box = cast("Any", 2)  # type: ignore[misc]
    assert places == {"box": 1}
    assert repr(places) == "Places({'box': 1})"


def test_fields_of_a_machine_are_read_under_either_name_and_refused_where_they_differ() -> (
    None
):
    class New(Coder):
        permission = Permission(network=False)
        skills = ("plot",)

    class Big(Box, CPUEnvMixin):
        cpu_count = 4

    class Old(Box, CPUEnvMixin):
        _cpu_count = 4

    class Both(Box, CPUEnvMixin):
        cpu_count = 4
        _cpu_count = 2

    @flow
    async def made(task: str, new: New, both: Both) -> None:
        return None

    @flow
    async def fine(task: str, new: New, big: Big, old: Old) -> None:
        return None

    agents = {one.name: one for one in _described(fine).agents}
    assert agents["new"].type.permission == Permission(network=False)
    assert agents["new"].type.skills == ("plot",)
    assert [one.type.amounts for one in _described(fine).envs] == [{"cpu_count": 4}] * 2
    with pytest.raises(FlowDefinitionError, match="different things"):
        _described(made)


def test_req_flow_040_a_flow_that_sets_an_earlier_name_is_refused_as_it_is_loaded() -> (
    None
):
    """REQ-FLOW-040, A flow written for 0.3: of roles that are the function's parameters too."""

    class Old(Coder):
        _permission = Permission()

    @flow
    async def made(task: str, coder: Old) -> None:
        return None

    with pytest.raises(
        FlowDefinitionError, match=r"coder.*\._permission .*name it permission$"
    ):
        _described(made)


def test_a_misspelt_field_is_refused() -> None:
    class Typo(Box, CPUEnvMixin):
        cpu_counts = 4

    @flow
    async def typo(task: str, box: Typo) -> None:
        return None

    with pytest.raises(FlowDefinitionError, match="cpu_counts is no field"):
        _described(typo)
