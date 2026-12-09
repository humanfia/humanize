"""What a command line says a run is given: its agents and environments.

Two flags, each taking any number of occurrences and each occurrence a comma-separated list,
split as :func:`hmz.model.flag_items` splits them::

    -a coder=claude/opus:high,reviewer=codex@work/gpt-5:medium
    -e repo=ssh@gpu-box/home/me/repo -e scratch=local/tmp/scratch
    -e box=docker/srv/x -e far=ssh@[me@far.host:2222]/srv/x

The third, `-p`, the run's params and its budget, needs nothing of the runtime to read, and
is read by :mod:`hmz.model.budget`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from hmz.model import AgentSpecError, EnvSpecError, flag_items
from hmz.model.kinds import EnvDriverKind, HarnessKind

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from hmz.runtime.envdriving.known import Kind

__all__ = [
    "AgentSpec",
    "EnvSpec",
    "fallbacks",
    "parse_agents",
    "parse_envs",
    "spelled",
    "where",
]


@dataclass(frozen=True, slots=True)
class AgentSpec:
    """One agent, as `-a` names it.

    Attributes:
      role: The role it fills.
      harness: Which CLI it is; `ACP` for one added by hand.
      provider: The account its turns run as, or "" for whoever the CLI is logged in as.
      model: The model.
      effort: The effort in the CLI's own words, or "" for the CLI's default.
      cli: The name the CLI is known by: the harness's own, or the name one added by hand
        was added under.
      nous: The virtual nous it was named by, or "" for one named by its concrete nous. The
        rest is then the concrete nous that virtual one starts at.
    """

    role: str
    harness: HarnessKind
    provider: str
    model: str
    effort: str
    cli: str
    nous: str = ""

    def __str__(self) -> str:
        """The spec written back as `-a` takes it."""
        from hmz.model.accounts import AUTO

        if self.nous:
            return f"{self.role}={self.nous}"
        account = f"@{self.provider}" if self.provider else ""
        return f"{self.role}={self.cli}{account}/{self.model}:{self.effort or AUTO}"


@dataclass(frozen=True, slots=True)
class EnvSpec:
    """One environment, as `-e` names it.

    Attributes:
      role: The role it fills.
      driver: Which kind of machine.
      provider: The runtime saved under this name for that driver; for ssh alone, a host
        nobody saved, in the brackets `-e` writes one in -- `[me@gpu-box:2222]`; or "" for
        this machine: a directory here, docker's default here, the swarm this machine
        manages, this Mac's Apple containers.
      workdir: The directory there: absolute, or `~/...` under the home of whoever ssh
        logs in as. A docker one is a directory of the daemon's host, and a swarm one a
        directory of whichever node its task lands on.
    """

    role: str
    driver: EnvDriverKind
    provider: str
    workdir: PurePosixPath

    def __str__(self) -> str:
        """The spec written back as `-e` takes it."""
        return f"{self.role}={where(self.driver, self.provider, self.workdir)}"


#: `-e` read whole: the role, the driver, the provider after an `@` -- a name, or a host in
#: brackets, which may hold an `@` of its own as `user@host` does --, and the workdir from the
#: first `/` after it.
_ENV = re.compile(
    r"(?P<role>[^=]*)=(?P<driver>[^@/\[\]]*)"
    r"(?:@(?P<provider>\[[^\]/]*\]|[^/]*))?(?P<at>/.*)?"
)

#: What docker, the swarm and Apple's containers called their default here, before an `-e`
#: naming no provider was one on this machine: still how their machines here are known.
_HERE = "local"


def _driver(said: str, written: str, there: Mapping[str, Kind]) -> EnvDriverKind:
    """The driver an `-e` names, which must be one there is.

    Raises:
      EnvSpecError: For one there is none of, listing those there are.
    """
    named = written.strip()
    if named in there:
        return EnvDriverKind(named)
    raise EnvSpecError(
        f"-e {said!r}: {written!r} is not a driver; one of {', '.join(there)}"
    )


def parse_agents(values: Sequence[str]) -> list[AgentSpec]:
    """Reads every `-a`.

    Args:
      values: What each `-a` was given.

    Returns:
      One spec per agent, in the order they were written.

    Raises:
      AgentSpecError: For an item that is not an agent, names no harness, or has no role,
        and for a role given twice.
    """
    from hmz.coganchor import backends, nous

    harnesses = {kind.value for kind in HarnessKind} - {HarnessKind.ACP.value}
    specs: list[AgentSpec] = []
    roles: set[str] = set()
    for item in flag_items(values, "-a", AgentSpecError):
        said = item.strip()
        role, written, _ = said.partition("=")
        if not written or not role.strip():
            raise AgentSpecError(
                f"-a {said!r}: expected <role>=<harness>[@<provider>]/<model>[:<effort>] "
                "or <role>=<nous>"
            )
        named = said.partition("=")[2].strip()
        virtual = "/" not in named and nous.virtual(named)
        try:
            role, profile, model, effort, provider = backends.read(
                f"{role.strip()}={nous.entry(named)}" if virtual else said
            )
        except ValueError as error:
            raise AgentSpecError(f"-a {said!r}: {error}") from error
        if role in roles:
            raise AgentSpecError(f"-a: the role {role!r} is given twice")
        roles.add(role)
        harness = (
            HarnessKind(profile.name) if profile.name in harnesses else HarnessKind.ACP
        )
        specs.append(
            AgentSpec(
                role,
                harness,
                provider,
                model,
                effort,
                profile.name,
                named if virtual else "",
            )
        )
    return specs


def parse_envs(values: Sequence[str]) -> list[EnvSpec]:
    """Reads every `-e`.

    An `@` is written only before a provider, and a provider is a runtime saved for that
    driver: `ssh@gpu-box/home/me/repo` is a directory of the ssh host saved as `gpu-box`, and
    `ssh@gpu-box/~/repo` one under the home directory there; `docker@gpubox/srv/repo` one of
    the host of the docker daemon saved as `gpubox`, which hands the role a container of its
    own; `swarm@cluster/srv/repo` one of whichever node of the swarm saved as `cluster` places
    the role's task; `apple-container@mac/Users/me/repo` one of this Mac's that an Apple
    container of its own holds, out of what the runtime saved as `mac` may hand out. Naming
    none is this machine: `local/home/me/repo` is a directory here -- `local` takes no provider
    at all --, `docker/srv/repo` one of docker's default here, `swarm/srv/repo` one of the
    swarm this machine manages, and `apple-container/Users/me/repo` one an Apple container
    holds with nothing saved. ssh always names one, and takes a host nobody saved in
    brackets: `ssh@[me@gpu-box:2222]/srv/repo` -- as does any driver whose package says what
    it takes there (`[driver] address`). `ssh@gpu-box`, `docker@gpubox`,
    `swarm@cluster` or `apple-container@mac` alone is the workdir that runtime was saved with.

    What `-e` took before an `@` was a provider's alone -- `local@/...`, `docker@local/...`,
    `swarm@local/...`, `apple-container@local/...`, an ssh host nobody saved out of brackets --
    is refused, saying how it is spelled now: :func:`hmz.coganchor.machines.store.respelled`
    is what reads it where it was written down.

    Args:
      values: What each `-e` was given.

    Returns:
      One spec per environment, in the order they were written.

    Raises:
      EnvSpecError: For an item that is not an environment, names a runtime nobody saved or a
        machine nobody saved for a driver that takes none, or is spelled the old way; and for a
        role given twice.
    """
    specs: list[EnvSpec] = []
    roles: set[str] = set()
    from hmz.runtime.envdriving.known import kinds

    there = kinds()
    for item in flag_items(values, "-e", EnvSpecError):
        said = item.strip()
        read = _ENV.fullmatch(said)
        if read is None:
            raise EnvSpecError(f"-e {said!r}: expected {_SPELLING}")
        role = read["role"].strip()
        if not role.isidentifier():
            raise EnvSpecError(f"-e {said!r}: the role {role!r} is not an identifier")
        driver = _driver(said, read["driver"], there)
        # Those whose package says `here-default = true` have a default here as well as
        # runtimes saved under names: `-e <id>/<path>`, naming none, is one on this machine.
        here = there[driver].here_default
        provider = _provider(
            said,
            role,
            driver,
            read["provider"],
            read["at"],
            here=here,
            address=there[driver].address,
        )
        at = read["at"] or _workdir_of(driver, provider)
        if at is None:
            raise EnvSpecError(
                f"-e {said!r}: expected {_SPELLING}; /<workdir> may be left off only "
                "for a runtime saved with one"
            )
        workdir = PurePosixPath(at[1:] if at[1:].startswith("~") else at)
        if role in roles:
            raise EnvSpecError(f"-e: the role {role!r} is given twice")
        roles.add(role)
        specs.append(EnvSpec(role, driver, provider, workdir))
    return specs


#: What `-e` takes, as a message says it.
_SPELLING = "<role>=<driver>[@<provider>][/<workdir>]"


def _provider(
    said: str,
    role: str,
    driver: EnvDriverKind,
    written: str | None,
    at: str | None,
    *,
    here: bool,
    address: re.Pattern[str] | None = None,
) -> str:
    """The provider one `-e` names, held to what its driver takes, or "" for this machine.

    Args:
      said: The item, as it was written.
      role: Its role.
      driver: Its driver.
      written: What followed its `@`, or None for no `@`.
      at: Its workdir from the `/`, or None for none written.
      here: Whether the driver has a default on this machine, which naming no provider is.
      address: What the driver takes in brackets for a machine nobody saved -- as its
        package's `[driver] address` says --, or None for nothing.

    Returns:
      A runtime's name, an address in brackets, or "".

    Raises:
      EnvSpecError: For a provider its driver does not take, saying how to write it where
        it is one spelled the old way.
    """
    provider = (written or "").strip()
    rest = at or "/<workdir>"

    def instead(one: str) -> str:
        return f"write {role}={where(driver, one)}{rest}"

    bracketed = len(provider) > 1 and provider[0] == "[" and provider[-1] == "]"
    if not bracketed and ("[" in provider or "]" in provider):
        raise EnvSpecError(f"-e {said!r}: expected {_SPELLING}")
    if driver is EnvDriverKind.LOCAL:
        if written is not None:
            raise EnvSpecError(f"-e {said!r}: local takes no provider; {instead('')}")
        return ""
    if bracketed:
        if address is None:
            raise EnvSpecError(
                f"-e {said!r}: {driver} takes no machine nobody saved; {driver}@<name> "
                f"names a {driver} runtime saved on the runtimes page of /settings"
            )
        host = provider[1:-1].strip()
        if not address.fullmatch(host):
            raise EnvSpecError(
                f"-e {said!r}: {host!r} is not an address {driver} takes in brackets"
            )
        return f"[{host}]"
    unsaved = f", or {driver}@[<address>]{rest} for one not saved" if address else ""
    if not provider:
        if written is not None:
            raise EnvSpecError(
                f"-e {said!r}: an @ is written only before a provider; {instead('')}"
            )
        if not here:
            raise EnvSpecError(
                f"-e {said!r}: {driver} has nothing on this machine; name a runtime "
                f"saved for it: {instead('<name>')}{unsaved}"
            )
        return ""
    if _saved(driver, provider):
        return provider
    if address is not None and address.fullmatch(provider):
        raise EnvSpecError(
            f"-e {said!r}: no {driver} runtime is saved as {provider!r}; "
            f"{instead(f'[{provider}]')} for one not saved"
        )
    if provider == _HERE and here:
        raise EnvSpecError(
            f"-e {said!r}: {driver} on this machine names no provider; {instead('')}"
        )
    otherwise = f", or {instead('')} for {driver} on this machine" if here else ""
    raise EnvSpecError(
        f"-e {said!r}: no {driver} runtime is saved as {provider!r}; save one "
        f"on the runtimes page of /settings{otherwise}{unsaved}"
    )


def _saved(driver: str, name: str) -> bool:
    """Whether a runtime of a driver is written down under a name, whether or not it reads.

    One that cannot be read is still one: what opens it says that it cannot be, rather than
    this taking the name for a host nobody saved.
    """
    from hmz.coganchor.machines import store

    try:
        return store.saved(str(driver), name)
    except ValueError:
        return False  # a driver nothing is saved for, or a name no runtime may have


def _workdir_of(driver: str, provider: str) -> str | None:
    """The workdir the saved runtime an `-e` names was written down with, as `/...`.

    None where it names no provider, or one with no workdir of its own.
    """
    from hmz.coganchor.machines import store

    saved = store.workdir_of(str(driver), provider) if provider else ""
    if not saved:
        return None
    return saved if saved.startswith("/") else f"/{saved}"


def where(driver: str, provider: str, workdir: str | PurePosixPath = "") -> str:
    """Where an environment is, as `-e` spells it after `<role>=`.

    Args:
      driver: Which kind of machine.
      provider: Which one: a saved runtime's name, an ssh host in brackets, or "" for this
        machine.
      workdir: The directory there -- absolute, or `~/...` --, or "" for none written.

    Returns:
      `<driver>[@<provider>][/<workdir>]`.
    """
    named = f"@{provider}" if provider else ""
    at = str(workdir).lstrip("/")
    return f"{driver}{named}/{at}" if workdir else f"{driver}{named}"


def spelled(driver: str, provider: str, workdir: str | PurePosixPath = "") -> str:
    """Where a driver works, as `-e` spells it, for a message or a record to say.

    A machine calls itself what `-e` once did: `local` for docker's default here, the swarm
    this machine manages and this Mac's Apple containers, and an ssh host nobody saved by the
    host alone. Those are spelled as `-e` takes them now -- `docker/...`, `ssh@[host]/...` --
    which turns on what is saved here.

    Args:
      driver: Which kind of machine.
      provider: What the machine calls itself.
      workdir: The directory there, or "" for none.

    Returns:
      `<driver>[@<provider>][/<workdir>]`.
    """
    from hmz.coganchor.machines.store import respelled

    return respelled(where(driver, provider, workdir))


def fallbacks(spec: EnvSpec) -> list[EnvSpec]:
    """What an environment moves to, in order, where the runtime its `-e` names cannot hold it.

    The fallback list of the saved runtime it names, each entry a spec of its own for the same
    role: in that runtime's saved workdir where it has one, and otherwise in the workdir given.
    Only the runtime the `-e` names is read: one fallen back to is never walked on down its
    own list. A spec naming no saved runtime -- this machine, docker's default here, an ssh
    host in brackets -- falls back to nothing. An entry `docker:local`, `swarm:local` or
    `apple-container:local` is docker's default here, the swarm this machine manages or this
    Mac's Apple containers, where nothing of theirs is saved as `local`: the one name a list
    has for them.

    Args:
      spec: The environment, as `-e` gave it.

    Returns:
      The specs to try after it, which are none where its runtime has no list.
    """
    from hmz.coganchor.machines import store
    from hmz.runtime.envdriving.known import kinds

    there = kinds()
    heres = {id_ for id_, one in there.items() if one.here_default}
    onward: list[EnvSpec] = []
    for driver, name in store.fallbacks(str(spec.driver), spec.provider):
        if driver not in there:
            continue  # a driver there is none of, which holds nothing
        kind = EnvDriverKind(driver)
        saved = store.workdir_of(driver, name)
        here = kind in heres and name == _HERE and not _saved(kind, name)
        onward.append(
            EnvSpec(
                spec.role,
                kind,
                "" if here else name,
                PurePosixPath(saved) if saved else spec.workdir,
            )
        )
    return onward
