"""Where the harness of a session is put, for where its work is and where it was asked to run."""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

from .configuring import GATES
from .faults import raised, told, unrecoverable, unsupported
from .placing import native, runs_at, spelled
from .waiting import waited

if TYPE_CHECKING:
    from hmz.coganchor.agents import AgentConfig
    from hmz.coganchor.fence import Fence
    from hmz.coganchor.machines import AnchoredConfig, MachineConfig
    from hmz.drivers._internal.peer import Cancelled
    from hmz.drivers._internal.wire import Fault

    from .asking import Machines
    from .configuring import Agent
    from .placing import Placement

__all__ = ["carries", "crossed", "landed", "refused", "remembering", "ungated"]


def landed(
    agent: Agent,
    placement: Placement,
    config: AgentConfig,
    machines: Machines,
    cancelled: Cancelled,
    *,
    hung: frozenset[str],
    was: MachineConfig | None = None,
    follows: bool = False,
    carrying: bool = False,
) -> MachineConfig | None:
    """The machine a session's turns land on, told where its harness runs.

    Args:
      agent: The agent.
      placement: Where the session works, and where its harness was asked to run.
      config: What its agent is configured with, for the fence it is held to.
      machines: What each machine has said of itself.
      cancelled: Whether the call this is done for was given up.
      hung: The hooks that decide how its CLI is started, as they are hung.
      was: The machine the session it carries on landed on.
      follows: Whether it carries on a session of this process, whose harness stays where it
        first ran.
      carrying: Whether it carries on a kept conversation, which a CLI here holds.

    Returns:
      The machine, None for this one with the harness here as well.

    Raises:
      Fault: That the harness cannot run where it was asked, or cannot be held there.
    """
    machine, asked = placement.machine, placement.harness
    if not agent.served.works:
        if asked.kind != "auto":
            raise unsupported(
                f"{agent.harness} starts no program of its own, so it runs here "
                "whatever harness_env says; pass none"
            )
        return None
    on = asked.on
    there = None if on is None else on.machine
    if machine is None:
        if asked.kind == "env" and on is not None and there is not None:
            if on.same(placement):
                return None
            raise refused(
                agent,
                placement,
                unsupported("the work is on this machine, whose harness runs here"),
            )
        return None
    if why := _fenceless(agent, placement, config.fence):
        raise told("HarnessSandboxed", why)
    stays = agent.stays(config)
    if (
        stays
        and asked.kind == "env"
        and (on is None or on.same(placement) or there is not None)
    ):
        # Refused before anything is asked of that machine or built for it.
        raise remembering(agent, placement, config)
    try:
        put = _put(
            agent,
            placement,
            machine,
            config,
            machines,
            cancelled,
            hung=hung,
            was=was if follows else None,
            here=bool(hung & GATES) or carrying or stays,
        )
    except Exception as why:
        said = raised(why, agent.harness)
        if said.kind == "Cancelled":
            raise said from why
        raise refused(agent, placement, said) from why
    if follows and runs_at(was) != runs_at(put):
        raise unsupported(
            f"{agent.harness} carries a session on only where its harness first ran"
        )
    if carrying:
        carries(agent, put)
    return put


def _put(
    agent: Agent,
    placement: Placement,
    machine: AnchoredConfig,
    config: AgentConfig,
    machines: Machines,
    cancelled: Cancelled,
    *,
    hung: frozenset[str],
    was: MachineConfig | None,
    here: bool,
) -> AnchoredConfig:
    """The machine a session's turns land on, with its harness where the placement asks.

    `auto` runs the CLI on the work's machine where it is installed there, can be fenced there
    and no hook needs it here, and here otherwise. `env` runs it on the machine named, or on
    the work's.
    """

    def refuses() -> Fault | None:
        return machines.refuses(
            machine.anchor,
            config.fence,
            program=agent.program,
            named=agent.named,
            harness=agent.said.harness,
            where=placement.where,
            cancelled=cancelled,
        )

    asked = placement.harness
    if asked.kind == "auto":
        if was is not None:
            if runs_at(was)[0]:
                ungated(agent, hung)
                return native(machine)
            return machine
        return machine if here or refuses() is not None else native(machine)
    on = asked.on
    if on is None or on.same(placement):
        ungated(agent, hung)
        if (why := refuses()) is not None:
            raise why
        return native(machine)
    if on.machine is None:
        return machine
    try:
        # No mirror of this machine's named for it: a harness elsewhere keeps its own, under
        # that machine's cache and never in the directory it was named by.
        anchor = dataclasses.replace(
            machine.anchor, harness=on.machine.anchor.target, shadow=None
        )
    except ValueError as why:
        raise unrecoverable(f"{agent.spelled}: {why}") from why
    put = dataclasses.replace(machine, anchor=anchor)
    # Built and let go: a fence is drawn around this machine's paths, and one held to it cannot
    # have its harness on a machine of its own.
    held = dataclasses.replace(config, machine=put)
    waited(lambda: agent.builds(held, prices=None), cancelled)
    return put


def _fenceless(agent: Agent, placement: Placement, fence: Fence | None) -> str:
    """The refusal of a session held to a fence where the machine is said to have none, or ""."""
    if placement.unfenced is not True or fence is None or fence.open:
        return ""
    return (
        f"{placement.where}: {agent.named} cannot be held to its permission there: that "
        "runtime says its machines cannot fence"
    )


def ungated(agent: Agent, hung: frozenset[str]) -> None:
    """Refuses the hooks that gate a CLI's tools to a CLI driven natively on another machine.

    Its hook table names a program on this machine, which a CLI there cannot run.

    Raises:
      Fault: UnsupportedOperation, where any of them is hung.
    """
    gating = hung & GATES
    if not gating:
        return
    blocking = (
        "pre_tool_use" in gating and "blocking-pre-tool-use-hook" in agent.served.mixins
    )
    instead = (
        "run the role in a LocalEnv or a local/PATH environment"
        if blocking
        else "pass harness_env=<a LocalEnv>"
    )
    raise unsupported(
        f"a {' and a '.join(sorted(gating))} hook cannot gate the tools of a CLI on "
        f"another machine; {instead}"
    )


def refused(agent: Agent, placement: Placement, why: Fault) -> Fault:
    """A refusal, in the words a harness that cannot run where it was asked is refused in."""
    said = (
        f"{placement.where}: {agent.named}'s harness cannot run where harness_env "
        f"({_choice(placement)}) says: {why}"
    )
    return told(why.kind, said, **{k: v for k, v in why.data.items() if k != "kind"})


def remembering(agent: Agent, placement: Placement, config: AgentConfig) -> Fault:
    """The refusal of a harness asked to run where it cannot keep its memory as it is asked to."""
    scoped = config.memory and config.memory_dir is not None
    keeps = (
        "scopes its own memory to this machine's run directory"
        if scoped
        else "keeps its own memory out of a turn"
    )
    return refused(
        agent,
        placement,
        unsupported(
            f"{agent.harness} {keeps} only where this machine starts it; "
            "pass no harness_env, or a LocalEnv"
        ),
    )


def _choice(placement: Placement) -> str:
    """Where a session's harness was asked to run, in a refusal's words."""
    asked = placement.harness
    if asked.kind == "auto":
        return asked.kind
    on = asked.on
    if on is None or on.same(placement):
        return "env"
    return "local" if on.machine is None else spelled(on.driver, on.provider)


def carries(agent: Agent, machine: MachineConfig | None) -> None:
    """Refuses a kept conversation, which is here, to a CLI that runs on another machine.

    Raises:
      Fault: UnsupportedOperation, where it does.
    """
    from hmz.coganchor.agents.base import afar

    if afar(machine):
        raise unsupported(
            f"{agent.harness} cannot carry a kept conversation onto another machine its CLI "
            "runs on"
        )


def crossed(agent: Agent, machine: MachineConfig | None, cwd: str | None) -> None:
    """Refuses project settings that would act on the CLI's machine rather than the work's.

    A project's hooks and the MCP servers it has spawned run where the CLI does, which in a
    mirror of the work is not where the project is.

    Raises:
      Fault: UnsupportedOperation, where such settings are found; HarnessDropped, where the
        work's machine cannot be reached to read them.
    """
    from hmz.coganchor import crossing
    from hmz.coganchor.machines import AnchoredConfig

    if not isinstance(machine, AnchoredConfig) or agent.profile is None:
        return
    try:
        crossing.refuse(machine.anchor, agent.profile.launchers, cwd, agent.named)
    except (NotImplementedError, OSError, ValueError) as why:
        raise raised(why, agent.harness) from why
