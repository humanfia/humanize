"""An agent of the owner's as this process drives it: its class, its config and its account."""

from __future__ import annotations

import dataclasses
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from hmz.coganchor import harnessed
from hmz.coganchor.types import Strictness

from . import accounts, fencing
from .faults import invalid, told, unrecoverable, unsupported
from .waiting import waited

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.coganchor.agents import AgentBase, AgentConfig
    from hmz.coganchor.harnessed import Flowing, HarnessDriver
    from hmz.coganchor.machines import MachineConfig
    from hmz.coganchor.owned import Owned
    from hmz.coganchor.prices import Listing
    from hmz.coganchor.profile import Profile
    from hmz.drivers._internal.peer import Cancelled

    from . import params
    from .placing import Placement
    from .served import Served

__all__ = ["AUTO", "GATES", "Agent", "configured"]

#: The hooks whose answer decides whether a tool runs.
GATES: Final = frozenset({"pre_tool_use", "permission_request"})

#: What an effort left to the harness is written as where one is asked of a turn.
AUTO: Final = "auto"


@dataclasses.dataclass(frozen=True, slots=True)
class Agent:
    """One route of the owner's: what every session of it is built from.

    Attributes:
      said: The agent, as it was sent.
      served: The package driving it.
      kind: The class driving the CLI.
      config: What each session's agent is configured with before its own settings.
      profile: What is known of the CLI, or None for one nothing is known of.
    """

    said: params.Agent
    served: Served
    kind: type[AgentBase]
    config: AgentConfig
    profile: Profile | None

    @property
    def harness(self) -> str:
        """The harness, by its driver's id."""
        return self.served.id

    @property
    def named(self) -> str:
        """What the CLI is called."""
        return self.profile.name if self.profile is not None else self.said.harness

    @property
    def spelled(self) -> str:
        """The agent as `-a` spells it, for a refusal to say."""
        return _spelled(self.said)

    @property
    def signed(self) -> tuple[str, str]:
        """The harness and the account its conversations are kept under."""
        return self.said.harness, self.said.account.name if self.said.account else ""

    @property
    def flowing(self) -> Flowing | None:
        """How its driver sets a session up for the hooks hung on it."""
        driver = self.served.driver()
        if isinstance(driver, harnessed.CanHarnessFlows):
            return driver.flowing()
        return None

    @property
    def program(self) -> str:
        """The program the CLI is run as."""
        from hmz.coganchor import backends

        command = self.named
        # An added CLI runs the command it was added with, which may be a path PATH does not
        # name.
        added = tuple(getattr(self.config, "command", ()) or ()) or (
            backends.unclaimed().get(command) or ()
        )
        return added[0] if added else command

    def missing(self, *, here: bool = True) -> str:
        """Why no session of it can be opened here, its CLI not being installed, or "".

        Args:
          here: Whether its CLI runs here, rather than on another machine alone.
        """
        import importlib.util

        from hmz.coganchor import backends

        driver = self.served.driver()
        if isinstance(driver, harnessed.CanInstall):
            needs = driver.installing()
            if needs.programless and needs.modules:
                if importlib.util.find_spec(needs.modules[0]) is not None:
                    return ""
                return self._uninstalled()
        if not here or backends.program(self.program) is not None:
            return ""
        return self._uninstalled()

    def _uninstalled(self) -> str:
        from hmz.coganchor import backends

        how = backends.installing(self.said.harness)
        return f"{self.named} is not installed here: {how}"

    def settled(
        self,
        permission: params.Permission,
        placement: Placement,
        hung: frozenset[str],
        machine: MachineConfig | None,
        *,
        base: AgentConfig | None = None,
        owned: bool = False,
    ) -> AgentConfig:
        """What a session's own agent is configured with.

        Args:
          permission: What the session may touch.
          placement: Where it works.
          hung: The hooks that decide how its CLI is started, as they are hung now.
          machine: The machine its turns land on: the placement's own until its harness is
            put somewhere, then the one it was put on.
          base: What it was configured with so far, or None for the agent's own.
          owned: Whether the owner starts its CLI, and so holds it wherever it runs: it is
            configured with neither a machine nor a fence.

        Raises:
          Fault: HarnessUnrecoverable, where the CLI cannot be configured so; HarnessSandboxed,
            where a CLI the owner starts will not be held so.
        """
        from hmz.coganchor.machines import AnchoredConfig

        config = base or self.config
        here = os.path.expanduser(str(placement.workdir))  # noqa: PTH111
        if (
            isinstance(machine, AnchoredConfig)
            and not machine.anchor.native
            and machine.anchor.shadow is not None
        ):
            # A CLI run here in its mirror of the work: the work here is the mirror, and
            # whatever this machine has at the path the work has there is none of it.
            here = os.path.abspath(machine.anchor.shadow)  # noqa: PTH100
        try:
            fence = fencing.fenced(
                permission,
                workdir=here,
                home=os.path.expanduser("~"),  # noqa: PTH111
                profile=self.profile,
                environ=self._environ(placement.harness.env_vars),
            )
        except ValueError as refused:
            raise unrecoverable(str(refused)) from refused
        tellable = self.profile is not None and self.profile.searches
        changes: dict[str, Any] = {
            "web_search": permission.network if tellable else None,
            "machine": machine,
            "fence": fence,
        }
        said = self.flowing
        if said is not None and said.configure is not None:
            changes.update(said.configure(config, hung))
        if owned:
            changes |= {"machine": None, "fence": None}
        try:
            made = dataclasses.replace(config, **changes)
            if owned and (why := self.asked(made).refuses(fence)):
                raise told("HarnessSandboxed", f"{self.spelled}: {why}")
        except ValueError as refused:
            raise unrecoverable(str(refused)) from refused
        return made

    def _environ(self, env_vars: Mapping[str, str | None]) -> Mapping[str, str]:
        """The environment its turns run under, its account's variables included."""
        from hmz.coganchor import providers

        base: Mapping[str, str] = (
            os.environ
            if self.profile is None or not self.config.provider
            else providers.composed(
                providers.find(self.profile.name, self.config.provider), self.profile
            )
        )
        merged = dict(base)
        for name, value in env_vars.items():
            if value is None:
                merged.pop(name, None)
            else:
                merged[name] = value
        return merged

    def builds(
        self,
        config: AgentConfig,
        *,
        prices: Listing | None,
        env_vars: Mapping[str, str | None] | None = None,
        owned: Owned | None = None,
    ) -> AgentBase:
        """The agent of one session, refused as a session is.

        Args:
          config: What it is configured with.
          prices: The list what it spends is marked by.
          env_vars: What its CLI is run with besides, None for a variable it is run without.
          owned: The owner's session that it drives, or None where it starts its CLI itself.

        Raises:
          Fault: HarnessSandboxed, where nothing holds it to its fence; HarnessUnrecoverable
            where it cannot be built so.
        """
        from hmz.coganchor.agents import Unfenced

        try:
            made = self.kind(config, name=self.said.name or None)
            if owned is not None:
                made.owned = owned
                # Checked again, now that it knows where it runs and what it is held to.
                made.reconfigure(config)
        except Unfenced as refused:
            raise told("HarnessSandboxed", f"{self.spelled}: {refused}") from refused
        except ValueError as refused:
            raise unrecoverable(f"{self.spelled}: {refused}") from refused
        if not config.goals:
            made.disable_goals()
        made.prices = prices
        made.strictness = Strictness(self.said.strictness)
        made.env_vars = dict(env_vars or {})
        return made

    def asked(self, config: AgentConfig) -> AgentBase:
        """An agent to be asked about rather than driven, built with no fence.

        Raises:
          ValueError: If it cannot be built.
        """
        made = self.kind(dataclasses.replace(config, fence=None))
        made.strictness = Strictness(self.said.strictness)
        return made

    def stays(self, config: AgentConfig) -> bool:
        """Whether a session configured so has its harness here, wherever it works.

        One that keeps its CLI's own memory out of a turn, of a CLI that keeps it out, or in a
        directory of the run, only where this machine starts it.
        """
        return (not config.memory and not self.kind.forgets_afar) or (
            config.memory and config.memory_dir is not None
        )


def configured(served: Served, said: params.Agent, cancelled: Cancelled) -> Agent:
    """An agent, made as its harness makes one, its account and catalogue lent to this process.

    Raises:
      Fault: InvalidParams, for another package's harness; HarnessUnrecoverable, for a model,
        effort or account the harness cannot be configured at; UnsupportedOperation, for a
        memory of its own that the harness has no way of keeping; Cancelled, where the call
        was given up first.
    """
    if not served.answers(said.harness):
        raise invalid(f"agent.harness: {said.harness} is not driven by {served.id}")
    if said.memory_dir is not None and "memory" not in served.mixins:
        raise unsupported(f"{served.id} does not support scoped memory")
    driver = served.readies(cancelled)
    # Apart from the loading, so that a call given up while it loads lends nothing after.
    return waited(lambda: _configured(served, driver, said), cancelled)


def _spelled(said: params.Agent) -> str:
    """The agent as `-a` spells it, its account by name."""
    account = f"@{said.account.name}" if said.account else ""
    return f"{said.name}={said.harness}{account}/{said.model}:{said.effort or AUTO}"


def _configured(served: Served, driver: HarnessDriver, said: params.Agent) -> Agent:
    """The same, of the driver loaded."""
    from hmz.coganchor import backends
    from hmz.coganchor.agents.base import identifying

    profile = backends.named(said.harness)
    known = profile.name if profile is not None else said.harness
    if said.account is not None:
        names = (known, said.harness, *(profile.aliases if profile is not None else ()))
        accounts.lend(said.account, names, known)
    provider = said.account.name if said.account is not None else ""
    accounts.offers(known, provider, said.offered)
    told_apart = identifying(driver.config, said.harness)
    if said.command is not None and "cli" in told_apart:
        told_apart["command"] = tuple(said.command)
    scoped = said.memory_dir
    try:
        config = driver.config(
            model=said.model,
            effort=said.effort,
            service_tier=said.service_tier,
            provider=provider,
            goals=said.goals,
            memory=said.memory or scoped is not None,
            memory_dir=None if scoped is None else Path(scoped),
            fence_backend=said.fence_backend,
            **told_apart,
        )
        agent = Agent(said, served, driver.agent, config, profile)
        # Built once and let go, which is where an effort or a tier the CLI has no word for is
        # refused, and one the owner's list does not hold for the model.
        made = agent.asked(config)
        if config.effort and config.effort != AUTO:
            made._check_model(config.model, config.effort)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    except (OSError, ValueError) as refused:
        raise unrecoverable(f"{_spelled(said)}: {refused}") from refused
    return agent
