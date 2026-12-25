"""`flows.*`: the flows to run in a workspace, what each declares, and the agents to fill them.

What a client needs to start an epic: the flows on offer and where each came from, one flow's
roles, params and budget as it declares them and as the workspace last set them up, the CLIs
installed here with the accounts each runs as and the models each says it runs as which --
and, before anything starts, whether an epic set up so would be refused.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict
from typing import TYPE_CHECKING, Any, cast

from pydantic.json_schema import GenerateJsonSchema

from hmz.daemon._internal.rpc import Code, RpcError

from .settings import remembered
from .workspaces import place

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from hmz.daemon._internal.rpc import Call, Handler
    from hmz.runtime.flowing.harnesses import Prediction
    from hmz.runtime.runner import StrictCostCaps

__all__ = [
    "METHODS",
    "backends",
    "checked",
    "declared",
    "forked",
    "listed",
    "offered",
    "parsed",
    "remembers",
]


class _Authored(GenerateJsonSchema):
    """A params schema whose fields carry a title only where the flow wrote one.

    Pydantic titles every field after its name otherwise, and a client shows a field by its
    title before its name: one it made up would hide the name the flow is set up by.
    """

    def field_title_should_be_set(self, schema: Any) -> bool:  # noqa: ARG002
        return False


def listed(hmz: Any, *, own: bool = True) -> dict[str, Any]:
    """The flows on offer in a workspace, the one last set up there, and the flows running.

    Args:
      hmz: Humanize, for the workspace, or for the user's home where a call names none.
      own: Whether the workspace's own flows are among them: not where no workspace was
        named, the home's own being the user's, which are listed as theirs already.
    """
    from hmz.daemon._internal.model.verses import LOCAL

    going = hmz.flows.running()
    # Each call by where it is listed: an id is its own epic's, and an epic keeping no journal
    # numbers none, so the call that made one is named by its place in the list instead.
    at = {id(one): n for n, one in enumerate(going)}
    return {
        "flows": [
            {"whose": one.whose, "name": one.name, "about": one.about}
            for one in _on_offer(hmz, own=own)
        ],
        "flow": hmz.settings.flow,
        "skipped": [
            {"whose": whose, "at": str(one.at), "why": one.why}
            for whose, one in hmz.flows.skipped()
            if own or whose != LOCAL
        ],
        "running": [
            {
                "ref": one.ref,
                "name": one.name,
                "depth": one.depth,
                "since": one.since,
                "id": one.id,
                "parent": None if one.parent is None else at.get(id(one.parent)),
                "task": one.task,
                "resumable": one.resumable,
            }
            for one in going
        ],
    }


def offered(hmz: Any, name: str, *, own: bool = True) -> dict[str, Any]:
    """One flow on offer in a workspace, as :func:`declared` answers it.

    Setting a flow up loads it, which runs it: only a flow already on offer, never a path or a
    repository a client names.

    Args:
      hmz: Humanize, for the workspace, or for the user's home where a call names none.
      name: The flow, as :func:`listed` names it.
      own: Whether the workspace's own flows are on offer, as :func:`listed` takes it.

    Raises:
      RpcError: 404, if it is not on offer there or will not load.
    """
    _offers(hmz, name, own=own)
    return declared(hmz, name)


def _offers(hmz: Any, name: str, *, own: bool) -> None:
    """Refuses a flow not on offer in a workspace, as :func:`offered` names one.

    Raises:
      RpcError: 404, if it is not on offer there.
    """
    names = {one.name for one in _on_offer(hmz, own=own)}
    meant = _nearest(hmz, name, names)
    # A flow of one entry point is offered bare, and named by its key as well: its ref.
    if meant not in names and meant.rpartition(":")[0] not in names:
        # A flow of several entry points is offered as each of them, and named by one.
        keys = sorted(
            key
            for flow, colon, key in (one.rpartition(":") for one in names)
            if colon and flow == meant
        )
        if keys:
            raise RpcError(
                Code.NOT_FOUND,
                f"{name} has {len(keys)} entry points, {', '.join(keys)}; "
                f"name one as {name}:<key>.",
            )
        raise _not_offered(hmz, name, own=own)


def _not_offered(hmz: Any, name: str, *, own: bool) -> RpcError:
    reason = hmz.flows.missing(name, own=own)
    why = f"{name} is not a flow on offer here"
    return RpcError(Code.NOT_FOUND, why + (f" -- {reason}" if reason else "."))


def _nearest(hmz: Any, name: str, names: set[str]) -> str:
    """The offered name of the user or installed flow a bare name selects.

    A name said outright, or that nothing offered answers to, is as it was.
    """
    from hmz.daemon._internal.model.verses import AT, called

    if name in names or name.startswith((AT, ".", "/", "~", "git+")) or "#" in name:
        return name
    flow = name.partition(":")[0]
    for verse in hmz.flows.verses.nearest():
        whole = called(verse.name, flow)
        if whole in names or any(one.startswith(f"{whole}:") for one in names):
            return called(verse.name, name)
    return name


def declared(hmz: Any, name: str) -> dict[str, Any]:
    """One flow, as a client sets an epic of it up: what it declares, and what was set last.

    Args:
      hmz: Humanize, for the workspace.
      name: The flow, as it is offered.

    Returns:
      Its agent and environment roles, its params as a JSON schema (a field titled only where
      the flow titled it), whether an epic of it can be picked up, and what this workspace
      last ran it with.

    Raises:
      RpcError: 404, if there is no such flow, or it will not load.
    """
    from hmz.daemon._internal.places import working_in

    with working_in(hmz.workspace):
        return _declared(hmz, name)


def _declared(hmz: Any, name: str) -> dict[str, Any]:
    """:func:`declared`, under the workspace it is asked of."""
    try:
        flow = hmz.flows.declared(name)
    except Exception as why:
        raise RpcError(Code.NOT_FOUND, f"{name} cannot be set up: {why}") from why
    settings = _settings(hmz)
    installed = sorted(hmz.installed())
    # Chosen as a run of it with `resume=True` chooses one: by its canonical ref.
    resumed = _resumed(hmz, flow)
    return {
        "name": name,
        "ref": flow.ref,
        "description": flow.description or "",
        "resumable": flow.resumable,
        # Whether that one can be picked up now: nothing stands in its way.
        "resumes": resumed is not None and hmz.epics.picks_up(resumed),
        "resumed": resumed.name if resumed is not None else "",
        "agents": [
            {
                "name": role.name,
                "required": role.required,
                "auto": role.auto,
                "harness": str(role.harness or ""),
                "permission": asdict(role.permission),
                "skills": list(role.skills),
                # The CLIs installed here that could fill it, in the order offered.
                "clis": [cli for cli in installed if hmz.serves(cli, role)],
                "multiple": bool(getattr(role, "multiple", False)),
            }
            for role in flow.agents
        ],
        "envs": [
            *(
                {
                    "name": role.name,
                    "required": role.required,
                    "auto": role.auto,
                    "cpu": role.cpu_count,
                    "memory": role.memory,
                    "gpu": role.gpu_count,
                    "gpu_memory": role.gpu_memory,
                    # The environment mixins it asks for, by class name, sorted.
                    "capabilities": sorted(one.__name__ for one in role.capabilities),
                    "image": role.image,
                    "driver": str(role.driver or ""),
                    "pool": False,
                }
                for role in flow.envs
            ),
            # A pool is given where its environments are brought up, as an environment
            # role is, and so is drawn among them; what each acquire may ask for besides.
            *(
                {
                    "name": pool.name,
                    "required": pool.required,
                    "auto": False,
                    "cpu": pool.env.cpu_count,
                    "memory": pool.env.memory,
                    "gpu": pool.env.gpu_count,
                    "gpu_memory": pool.env.gpu_memory,
                    "capabilities": sorted(
                        one.__name__ for one in pool.env.capabilities
                    ),
                    "image": pool.env.image,
                    "driver": str(pool.env.driver or ""),
                    "pool": True,
                    "max_cpu": pool.max_cpu_count,
                    "total_cpu": pool.total_cpu_count,
                    "max_memory": pool.max_memory,
                    "total_memory": pool.total_memory,
                    "max_gpu": pool.max_gpu_count,
                    "total_gpu": pool.total_gpu_count,
                    "max_gpu_memory": pool.max_gpu_memory,
                }
                for pool in flow.pools
            ),
        ],
        "params": flow.params.model_json_schema(schema_generator=_Authored),
        "remembered": remembered(settings, name),
    }


def remembers(hmz: Any, said: Mapping[str, Any]) -> Callable[[], None]:
    """Checks what a workspace is to be set up to run a flow with, as `/flow` saves it.

    What a new epic there opens on from then on: its agents, environments, params, budget,
    what of it is profiled and the backup targets it goes to. Refused, as the terminal
    interface refuses to save it, where a role names no agent or nothing says what it may
    spend. Written down only once what is answered is called:
    `epic.start` writes it once the host has taken the start, so that a start refused
    leaves the set-up there was.

    Args:
      hmz: Humanize, for the workspace.
      said: The flow and what it is set up with, as `epic.start` takes them.

    Returns:
      What writes it down.

    Raises:
      RpcError: 404 for a flow not on offer there or that will not load; 400 for an agent
        that is not one, a role left without one, no budget, or an unknown backup target.
    """
    from hmz.runtime.kept import read_back

    flow = said.get("flow")
    names = {one.name for one in hmz.flows.all()}
    if not isinstance(flow, str) or flow not in names:
        raise _not_offered(hmz, str(flow), own=True)
    given: object = said.get("agents") or {}
    if not isinstance(given, dict):
        raise _refused("agents is an object of agents as -a spells them.")
    try:
        roles = hmz.flows.declared(flow).agents
    except Exception as why:
        raise RpcError(Code.NOT_FOUND, f"{flow} cannot be set up: {why}") from why
    by_name = {one.name: one for one in roles}

    def _one_agent(role_name: str, raw: object) -> Any:
        runs = read_back(raw) if isinstance(raw, str) else None
        if runs is not None and "/" not in runs.spec:
            # A name is an agent only where a virtual nous is written under it.
            try:
                hmz.nous.entry(runs.spec)
            except ValueError:
                runs = None
        if runs is None:
            raise _refused(
                f"{role_name} is not given an agent as -a spells one: {raw}."
            )
        return runs

    agents: dict[str, Any] = {}
    for role, spec in cast("dict[str, object]", given).items():
        role_name = str(role)
        declared_role = by_name.get(role_name)
        if isinstance(spec, list):
            if declared_role is not None and not getattr(
                declared_role, "multiple", False
            ):
                raise _refused(f"{role_name} accepts a single agent, not a list.")
            agents[role_name] = [
                _one_agent(role_name, one) for one in cast("list[object]", spec)
            ]
        else:
            agents[role_name] = _one_agent(role_name, spec)
    if missing := [
        one.name
        for one in roles
        if one.required
        and not one.auto
        and (
            one.name not in agents
            or (isinstance(agents[one.name], list) and not agents[one.name])
        )
    ]:
        raise _refused(f"{flow} needs an agent for {', '.join(missing)}.")
    budget: object = said.get("budget")
    if not budget:
        raise _refused(f"{flow} needs at least one limit on what it may spend.")
    envs: object = said.get("envs")
    params: object = said.get("params")
    backup = _targets(said.get("backup"))
    known = {one.name for one in hmz.backups.targets()}
    if missing := [one for one in backup or [] if one not in known]:
        raise _refused(f"There is no backup target named {', '.join(missing)}.")
    saved = _saved(budget)

    def writes() -> None:
        _settings(hmz).remember(
            flow,
            agents,
            cast("dict[str, str]", envs) if isinstance(envs, dict) else None,
            cast("dict[str, Any]", params) if isinstance(params, dict) else None,
            saved,
            profile_flow=said.get("profile_flow") is True,
            profile_environment=said.get("profile_environment") is True,
            backup=backup,
        )

    return writes


def backends(hmz: Any, here: Any = None) -> dict[str, Any]:
    """The CLIs installed here, each account they run as and its models, and those to install.

    Each CLI installed says whether it may be picked as the agent to fall back on with nobody
    picking it, and every CLI Humanize drives what it is missing and the line that adds it.

    Args:
      hmz: Humanize, for the user's home.
      here: Humanize for the workspace a CLI would be opened in, for whether each may be
        fallen back on there; None for the home.
    """
    from hmz.daemon._internal.places import working_in

    here = hmz if here is None else here
    with working_in(here.workspace):
        return _backends_of(hmz, here)


def _backends_of(hmz: Any, here: Any) -> dict[str, Any]:
    """:func:`backends`, under the workspace a CLI would be opened in."""
    accounts = hmz.accounts

    def models(cli: str, name: str) -> list[dict[str, Any]]:
        return [
            {"name": one.name, "efforts": list(one.efforts)}
            for one in accounts.models(cli, name)
        ]

    def held(cli: str) -> dict[str, Any]:
        # This machine's own sign-in first, as `as local`, then every account made for it.
        names = ["", *(one.name for one in accounts.all(cli))]
        return {
            "accounts": [
                {
                    "name": name,
                    "models": models(cli, name),
                    "asked": accounts.asked(cli, name),
                }
                for name in names
            ],
            "ready": here.ready_to_open(cli),
        }

    installable = hmz.installable()
    clis = {cli: held(cli) for cli in hmz.installed()}
    profiles = hmz.backends()
    return {
        "clis": clis,
        "installable": {
            cli: [{"name": one.name, "efforts": list(one.efforts)} for one in found]
            for cli, found in installable.items()
        },
        "adding": {profile.name: hmz.adding(profile.name) for profile in profiles},
        "envs": hmz.runtimes.kinds(),
        # Whose turns run wide: of every model and account alike, so said once per CLI.
        "swarms": [
            one.name
            for one in profiles
            if one.swarms and (one.name in clis or one.name in installable)
        ],
    }


def forked(hmz: Any, flow: str) -> dict[str, Any]:
    """Copies a flow into the workspace, as `Flows.fork` does.

    Raises:
      RpcError: 400, with what refused it.
    """
    try:
        at, name = hmz.flows.fork(flow)
    except (ValueError, OSError) as why:
        raise _refused(str(why)) from why
    return {"said": f"copied {flow} to {at}", "at": at, "name": name}


def checked(hmz: Any, said: Mapping[str, Any]) -> dict[str, Any]:
    """Checks the epic a flow and its set-up make, as `hmz run` does, without starting it.

    Every check `hmz run` makes before an epic starts is made: the flow is found and loaded,
    every role and what fills it, the params, the budget, the epic to pick up and the backup
    targets -- the checks :class:`hmz.runtime.runner.Runner` makes as it is made --, whether
    the CLI filling each agent role refuses the grant it declares wherever it works
    (:meth:`~hmz.runtime.runner.Runner.unheld`), and the price list as it is kept, held to
    strictly under strict cost caps. Whether an env can be reached, and so where each harness
    goes on it, is not: that is asked of the env's machine. Nor is what this machine can
    fence, which asking would start its controller: the start asks that.

    Args:
      hmz: Humanize, for the workspace.
      said: The flow and what it is set up with, as `epic.start` takes them.

    Returns:
      The flow as named, its ref, what it declares as :func:`declared` answers it, the name
      of the agent filling each agent role, the budget, the backup targets, every limit of
      the budget nothing it drives can enforce, in words, and whether strict cost caps hold
      it and which layer of the settings said so.

    Raises:
      RpcError: 400 with the sentence `hmz run` prints after `hmz run: error: `.
    """
    from hmz.daemon._internal.model import Refused
    from hmz.daemon._internal.places import working_in

    flow: str = said["flow"]
    if flow.startswith("git+"):
        # Loaded only once fetched, and a check reaches no other machine.
        raise _refused(
            f"{flow} is fetched from another machine; check it once fetched."
        )
    agents, envs = _specs(said, "agents"), _specs(said, "envs")
    flow_env = said.get("flow_env")
    if flow_env is not None and not isinstance(flow_env, str):
        raise _refused("flow_env must be a string.")
    resume: bool | str = said.get("resume") or False
    backup = _targets(said.get("backup"))
    try:
        with working_in(hmz.workspace):
            runner = hmz.runner(
                flow,
                agents=agents,
                envs=envs,
                flow_env=flow_env,
                params=said.get("params"),
                budget=said.get("budget"),
                profile_flow=said.get("profile_flow", False),
                profile_environment=said.get("profile_environment", False),
                resume=resume,
                backup=backup,
            )
            try:
                holders = _holders(runner.holders())
                try:
                    runner.unheld(probing=False)
                except Refused as why:
                    # With every role's prediction, so that a client sees them all.
                    raise Refused(str(why), data={"holders": holders}) from why
                unreadable = runner.unreadable(fetch=False)
            finally:
                # A driver starts nothing as it is made; what it holds goes all the same.
                asyncio.run(runner.aclose())
    except Refused as why:
        if why.code == Code.UNAVAILABLE and why.data.get("unreadable") is True:
            raise RpcError(Code.UNAVAILABLE, str(why), {"unreadable": True}) from why
        # With what it was refused with: an epic that saved no progress said apart.
        raise RpcError(Code.REFUSED, str(why), why.data or None) from why
    return {
        "flow": flow,
        "ref": runner.impl.ref,
        "declared": declared(hmz, flow),
        "names": _names(runner.agents),
        "budget": json.loads(runner.budget.model_dump_json()),
        "backup": list(runner.backup),
        "unreadable": unreadable,
        "strict_cost_caps": _strict(runner.strict_cost_caps),
        "holders": holders,
    }


def _strict(caps: StrictCostCaps) -> dict[str, Any]:
    """How strictly a run holds its finite cost limits, as `flows.check` answers it."""
    from hmz.daemon._internal.model.budget import Strictness

    return {
        "on": caps.on,
        "by": caps.by,
        "accounted": caps.level is Strictness.ACCOUNTED,
    }


def _holders(
    said: Mapping[str, Sequence[tuple[str, Prediction, str]]],
) -> dict[str, Any]:
    """Each role's predicted holders, as `flows.check` answers them: `{route, holder, why?}`."""
    return {
        role: [
            {"route": route, "holder": str(holder), **({"why": why} if why else {})}
            for route, holder, why in routes
        ]
        for role, routes in said.items()
    }


def parsed(said: Mapping[str, Any]) -> dict[str, Any]:
    """Reads `-a` and `-e` as a run in a workspace reads them on this machine, starting nothing.

    This takes no flow and imports none. Each is resolved as `hmz run` resolves it
    there: a virtual nous to the agent it starts at, a CLI by its profile, a runtime's
    saved directory where the spec writes none. Only active drivers are used. A
    project-only env or harness driver is refused with an install command for its source
    in the named workspace.

    Args:
      said: `agents` and `envs`, each a list of what one `-a` or `-e` was given; and
        `workspace`, the project they are read for, which need not be there, or none for the
        home directory.

    Returns:
      Every agent and every environment, in the order written, field by field.

    Raises:
      RpcError: 400 with the sentence `hmz run` prints after `hmz run: error: `.
    """
    from pathlib import Path

    from hmz.daemon._internal.model import SpecError
    from hmz.daemon._internal.places import working_in
    from hmz.runtime.flowing.specs import parse_agents, parse_envs

    agents, envs = _texts(said, "agents"), _texts(said, "envs")
    workspace = said.get("workspace")
    try:
        with working_in(
            Path.home() if workspace is None else place(workspace, made=True)
        ):
            read = parse_agents(agents), parse_envs(envs)
    except SpecError as why:
        raise _refused(str(why)) from why
    return {
        "agents": [
            {
                "role": one.role,
                "harness": str(one.harness),
                "provider": one.provider,
                "model": one.model,
                "effort": one.effort,
                "cli": one.cli,
                "nous": one.nous,
            }
            for one in read[0]
        ],
        "envs": [
            {
                "role": one.role,
                "driver": str(one.driver),
                "provider": one.provider,
                "workdir": str(one.workdir),
            }
            for one in read[1]
        ],
    }


def params_read(
    hmz: Any, name: str, params: Mapping[str, Any] | None, *, own: bool = True
) -> dict[str, Any]:
    """What a flow is set up with, read through the flow's own params class.

    The class is the flow's, validators and all, so a combination it refuses is refused here
    in its own words -- which a client holding only its JSON schema cannot say.

    Args:
      hmz: Humanize, for the workspace.
      name: The flow, as it is offered.
      params: Its params, field by field, or None for none given.
      own: Whether the workspace's own flows are on offer, as :func:`offered` takes it.

    Returns:
      The params as the class writes them back, under `params`.

    Raises:
      RpcError: 404, as :func:`declared`, for a flow not on offer or that will not load;
        400 with the first error the class raised, as `<field>: <message>`.
    """
    from pydantic import ValidationError

    # Only a flow on offer, never a path or a repository a client names: loading one runs it.
    _offers(hmz, name, own=own)
    try:
        flow = hmz.flows.declared(name)
    except Exception as why:
        raise RpcError(Code.NOT_FOUND, f"{name} cannot be set up: {why}") from why
    try:
        taken = flow.params.model_validate(dict(params or {}))
    except ValidationError as why:
        first = why.errors(include_url=False)[0]
        where = ".".join(str(part) for part in first.get("loc") or ())
        raise _refused(
            f"{where}: {first['msg']}" if where else str(first["msg"])
        ) from why
    return {"params": json.loads(taken.model_dump_json())}


def _resumed(hmz: Any, flow: Any) -> Path | None:
    """The epic a run of a flow picks up with `resume=True`, or None for none."""
    return hmz.epics.resumed(flow.ref) if flow.resumable else None


def _refused(why: str) -> RpcError:
    return RpcError(Code.REFUSED, why)


def _names(agents: Mapping[str, Any]) -> dict[str, str]:
    """Each agent role (or indexed slot `role[i]` for sequence roles) to its agent's name."""
    said: dict[str, str] = {}
    for role, one in agents.items():
        if isinstance(one, (list, tuple)):
            for idx, item in enumerate(cast("Sequence[Any]", one)):
                said[f"{role}[{idx}]"] = str(item.name)
        else:
            said[role] = str(one.name)
    return said


def _specs(said: Mapping[str, Any], name: str) -> dict[str, Any]:
    """What each role is given, as `-a` or `-e` spells it after `<role>=`.

    Raises:
      RpcError: 400, for one that is not text (or a list of text for `agents`).
    """
    given = cast("dict[str, object]", said.get(name) or {})
    if name == "agents":
        for one in given.values():
            if isinstance(one, str):
                continue
            if isinstance(one, list) and all(
                isinstance(item, str) for item in cast("list[object]", one)
            ):
                continue
            raise _refused(f"{name} is each role's spec, as text.")
        return dict(given)
    if not all(isinstance(one, str) for one in given.values()):
        raise _refused(f"{name} is each role's spec, as text.")
    return dict(given)


def _texts(said: Mapping[str, Any], name: str) -> list[str]:
    """What each `-a` or `-e` was given, in order.

    Raises:
      RpcError: 400, for one that is not text.
    """
    given = cast("list[object]", said.get(name) or [])
    if not all(isinstance(one, str) for one in given):
        raise _refused(f"{name} is what each -{name[0]} was given, as text.")
    return cast("list[str]", given)


def _targets(backup: object) -> list[str] | None:
    """The backup targets named, or None for the defaults.

    Raises:
      RpcError: 400, for anything but a list of names.
    """
    if backup is not None and not (
        isinstance(backup, list)
        and all(isinstance(one, str) for one in cast("list[object]", backup))
    ):
        raise _refused("backup is a list of backup target names.")
    return cast("list[str] | None", backup)


def _saved(budget: object) -> dict[str, Any]:
    """A budget a client sent, as settings writes one: every limit, the duration in ISO 8601.

    Args:
      budget: The budget, its duration in seconds as a client says one.

    Returns:
      The budget, and nothing at all for none, which erases the one kept. One whose duration
      is not one is left as it was said, for a start with it to be refused by its host.
    """
    if not isinstance(budget, dict) or not budget:
        return {}
    import datetime

    import pydantic

    said = cast("dict[str, Any]", budget)
    durations: pydantic.TypeAdapter[datetime.timedelta | None] = pydantic.TypeAdapter(
        datetime.timedelta | None
    )
    try:
        duration = durations.validate_python(said.get("duration"))
    except pydantic.ValidationError:
        return said
    unset: dict[str, Any] = {"cost": None, "output_tokens": None, "graceful": True}
    return unset | said | {"duration": durations.dump_python(duration, mode="json")}


def _settings(hmz: Any) -> Any:
    """A workspace's settings read afresh: its epics write them as well as this does."""
    from hmz.runtime import Hmz

    return Hmz(hmz.workspace).settings


def _on_offer(hmz: Any, *, own: bool) -> list[Any]:
    """Every flow on offer, the workspace's own left out where they are not asked for."""
    from hmz.daemon._internal.model.verses import LOCAL

    return [one for one in hmz.flows.all() if own or one.whose != LOCAL]


def _hmz(call: Call) -> Any:
    """Humanize, for the workspace a call names."""
    from hmz.runtime import Hmz

    return Hmz(place(call.params["workspace"]))


def _read(call: Call) -> tuple[Any, bool]:
    """Humanize for a call that only reads the flows on offer, and whether a workspace was named.

    One that names no workspace reads the user's home, and one naming a directory since
    removed reads a workspace holding no flows of its own.
    """
    from pathlib import Path

    from hmz.runtime import Hmz

    said = call.params.get("workspace")
    if said is None:
        return Hmz(Path.home()), False
    return Hmz(place(said, made=True)), True


def _holding(call: Call) -> Any:
    """Humanize, for the workspace a call names, checking an epic in this process."""
    from hmz.runtime import Holding

    return Holding(place(call.params["workspace"]))


def _setup(call: Call) -> dict[str, Any]:
    hmz = _hmz(call)
    remembers(hmz, call.params)()
    return declared(hmz, call.params["flow"])


def _list(call: Call) -> dict[str, Any]:
    hmz, own = _read(call)
    return listed(hmz, own=own)


def _get(call: Call) -> dict[str, Any]:
    hmz, own = _read(call)
    return offered(hmz, call.params["name"], own=own)


def _params(call: Call) -> dict[str, Any]:
    hmz, own = _read(call)
    return params_read(hmz, call.params["flow"], call.params.get("params"), own=own)


def _backends(call: Call) -> dict[str, Any]:
    from pathlib import Path

    from hmz.runtime import Hmz

    said = call.params.get("workspace")
    home = Hmz(Path.home())
    return backends(home, None if said is None else Hmz(place(said, made=True)))


#: Each method of the family, by name.
METHODS: Mapping[str, Handler] = {
    "flows.list": _list,
    "flows.get": _get,
    "flows.backends": _backends,
    "flows.setup": _setup,
    "flows.fork": lambda call: forked(_hmz(call), call.params["flow"]),
    "flows.check": lambda call: checked(_holding(call), call.params),
    "flows.parse": lambda call: parsed(call.params),
    "flows.params": _params,
}
