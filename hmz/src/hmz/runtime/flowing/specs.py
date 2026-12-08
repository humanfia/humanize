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
from hmz.model.kinds import EnvBackendKind, HarnessKind

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from hmz.runtime.backending.known import Kind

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
      backend: Which kind of machine.
      provider: The runtime saved under this name for that backend; for ssh alone, a host
        nobody saved, in the brackets `-e` writes one in -- `[me@gpu-box:2222]`; or "" for
        this machine: a directory here, docker's default here, the swarm this machine
        manages, this Mac's Apple containers.
      workdir: The directory there: absolute, or `~/...` under the home of whoever ssh
        logs in as. A docker one is a directory of the daemon's host, and a swarm one a
        directory of whichever node its task lands on.
    """

    role: str
    backend: EnvBackendKind
    provider: str
    workdir: PurePosixPath

    def __str__(self) -> str:
        """The spec written back as `-e` takes it."""
        return f"{self.role}={where(self.backend, self.provider, self.workdir)}"


#: `-e` read whole: the role, the backend, the provider after an `@` -- a name, or a host in
#: brackets, which may hold an `@` of its own as `user@host` does --, and the workdir from the
#: first `/` after it.
_ENV = re.compile(
    r"(?P<role>[^=]*)=(?P<backend>[^@/\[\]]*)"
    r"(?:@(?P<provider>\[[^\]/]*\]|[^/]*))?(?P<at>/.*)?"
)

#: What an ssh host nobody saved may be, inside its brackets: `host`, `user@host`, either with
#: `:port`, or an alias of the user's ssh config. Never beginning with `-`, which `ssh` would
#: read as an option.
DESTINATION = re.compile(
    r"(?:[A-Za-z0-9_][A-Za-z0-9._%+-]*@)?[A-Za-z0-9_][A-Za-z0-9._-]*(?::[0-9]{1,5})?"
)

#: What docker, the swarm and Apple's containers called their default here, before an `-e`
#: naming no provider was one on this machine: still how their machines here are known.
_HERE = "local"


def _backend(said: str, written: str, there: Mapping[str, Kind]) -> EnvBackendKind:
    """The backend an `-e` names, which must be one there is.

    Raises:
      EnvSpecError: For one there is none of, listing those there are.
    """
    named = written.strip()
    if named in there:
        return EnvBackendKind(named)
    raise EnvSpecError(
        f"-e {said!r}: {written!r} is not a backend; one of {', '.join(there)}"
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
    backend: `ssh@gpu-box/home/me/repo` is a directory of the ssh host saved as `gpu-box`, and
    `ssh@gpu-box/~/repo` one under the home directory there; `docker@gpubox/srv/repo` one of
    the host of the docker daemon saved as `gpubox`, which hands the role a container of its
    own; `swarm@cluster/srv/repo` one of whichever node of the swarm saved as `cluster` places
    the role's task; `apple-container@mac/Users/me/repo` one of this Mac's that an Apple
    container of its own holds, out of what the runtime saved as `mac` may hand out. Naming
    none is this machine: `local/home/me/repo` is a directory here -- `local` takes no provider
    at all --, `docker/srv/repo` one of docker's default here, `swarm/srv/repo` one of the
    swarm this machine manages, and `apple-container/Users/me/repo` one an Apple container
    holds with nothing saved. ssh always names one, and alone takes a host nobody saved, in
    brackets: `ssh@[me@gpu-box:2222]/srv/repo`. `ssh@gpu-box`, `docker@gpubox`,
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
        host nobody saved for a backend other than ssh, or is spelled the old way; and for a
        role given twice.
    """
    specs: list[EnvSpec] = []
    roles: set[str] = set()
    from hmz.runtime.backending.known import kinds

    there = kinds()
    for item in flag_items(values, "-e", EnvSpecError):
        said = item.strip()
        read = _ENV.fullmatch(said)
        if read is None:
            raise EnvSpecError(f"-e {said!r}: expected {_SPELLING}")
        role = read["role"].strip()
        if not role.isidentifier():
            raise EnvSpecError(f"-e {said!r}: the role {role!r} is not an identifier")
        backend = _backend(said, read["backend"], there)
        # Those whose package says `here-default = true` have a default here as well as
        # runtimes saved under names: `-e <id>/<path>`, naming none, is one on this machine.
        here = there[backend].here_default
        provider = _provider(
            said, role, backend, read["provider"], read["at"], here=here
        )
        at = read["at"] or _workdir_of(backend, provider)
        if at is None:
            raise EnvSpecError(
                f"-e {said!r}: expected {_SPELLING}; /<workdir> may be left off only "
                "for a runtime saved with one"
            )
        workdir = PurePosixPath(at[1:] if at[1:].startswith("~") else at)
        if role in roles:
            raise EnvSpecError(f"-e: the role {role!r} is given twice")
        roles.add(role)
        specs.append(EnvSpec(role, backend, provider, workdir))
    return specs


#: What `-e` takes, as a message says it.
_SPELLING = "<role>=<backend>[@<provider>][/<workdir>]"


def _provider(
    said: str,
    role: str,
    backend: EnvBackendKind,
    written: str | None,
    at: str | None,
    *,
    here: bool,
) -> str:
    """The provider one `-e` names, held to what its backend takes, or "" for this machine.

    Args:
      said: The item, as it was written.
      role: Its role.
      backend: Its backend.
      written: What followed its `@`, or None for no `@`.
      at: Its workdir from the `/`, or None for none written.
      here: Whether the backend has a default on this machine, which naming no provider is.

    Returns:
      A runtime's name, a host in brackets, or "".

    Raises:
      EnvSpecError: For a provider its backend does not take, saying how to write it where
        it is one spelled the old way.
    """
    provider = (written or "").strip()
    rest = at or "/<workdir>"

    def instead(one: str) -> str:
        return f"write {role}={where(backend, one)}{rest}"

    bracketed = len(provider) > 1 and provider[0] == "[" and provider[-1] == "]"
    if not bracketed and ("[" in provider or "]" in provider):
        raise EnvSpecError(f"-e {said!r}: expected {_SPELLING}")
    if backend is EnvBackendKind.LOCAL:
        if written is not None:
            raise EnvSpecError(f"-e {said!r}: local takes no provider; {instead('')}")
        return ""
    if bracketed:
        if backend is not EnvBackendKind.SSH:
            raise EnvSpecError(
                f"-e {said!r}: only ssh takes a host nobody saved; {backend}@<name> "
                f"names a {backend} runtime saved on the runtimes page of /settings"
            )
        host = provider[1:-1].strip()
        if not DESTINATION.fullmatch(host):
            raise EnvSpecError(
                f"-e {said!r}: {host!r} is not an ssh host, as [user@]host[:port]"
            )
        return f"[{host}]"
    if backend is EnvBackendKind.SSH and not provider:
        raise EnvSpecError(
            f"-e {said!r}: ssh needs a host: ssh@<saved host>{rest}, or "
            f"ssh@[user@host:port]{rest} for a host not saved"
        )
    if not provider:
        if written is not None:
            raise EnvSpecError(
                f"-e {said!r}: an @ is written only before a provider; {instead('')}"
            )
        if not here:
            raise EnvSpecError(
                f"-e {said!r}: {backend} has nothing on this machine; name a runtime "
                f"saved for it: {instead('<name>')}"
            )
        return ""
    if _saved(backend, provider):
        return provider
    if backend is EnvBackendKind.SSH:
        raise EnvSpecError(
            f"-e {said!r}: no ssh host is saved as {provider!r}; "
            f"{instead(f'[{provider}]')} for a host not saved"
        )
    if provider == _HERE and here:
        raise EnvSpecError(
            f"-e {said!r}: {backend} on this machine names no provider; {instead('')}"
        )
    from hmz.model.machines import BACKENDS

    otherwise = f", or {instead('')} for {backend} on this machine" if here else ""
    page = (
        "on the runtimes page of /settings"
        if backend in BACKENDS
        else f"under [runtimes.{backend}.{provider}] in settings.toml"
    )
    raise EnvSpecError(
        f"-e {said!r}: no {backend} runtime is saved as {provider!r}; save one "
        f"{page}{otherwise}"
    )


def _saved(backend: str, name: str) -> bool:
    """Whether a runtime of a backend is written down under a name, whether or not it reads.

    One that cannot be read is still one: what opens it says that it cannot be, rather than
    this taking the name for a host nobody saved.
    """
    from hmz.coganchor.machines import store

    try:
        return store.saved(str(backend), name)
    except ValueError:
        return False  # a backend nothing is saved for, or a name no runtime may have


def _workdir_of(backend: str, provider: str) -> str | None:
    """The workdir the saved runtime an `-e` names was written down with, as `/...`.

    None where it names no provider, or one with no workdir of its own.
    """
    from hmz.coganchor.machines import store

    saved = store.workdir_of(str(backend), provider) if provider else ""
    if not saved:
        return None
    return saved if saved.startswith("/") else f"/{saved}"


def where(backend: str, provider: str, workdir: str | PurePosixPath = "") -> str:
    """Where an environment is, as `-e` spells it after `<role>=`.

    Args:
      backend: Which kind of machine.
      provider: Which one: a saved runtime's name, an ssh host in brackets, or "" for this
        machine.
      workdir: The directory there -- absolute, or `~/...` --, or "" for none written.

    Returns:
      `<backend>[@<provider>][/<workdir>]`.
    """
    named = f"@{provider}" if provider else ""
    at = str(workdir).lstrip("/")
    return f"{backend}{named}/{at}" if workdir else f"{backend}{named}"


def spelled(backend: str, provider: str, workdir: str | PurePosixPath = "") -> str:
    """Where a driver works, as `-e` spells it, for a message or a record to say.

    A machine calls itself what `-e` once did: `local` for docker's default here, the swarm
    this machine manages and this Mac's Apple containers, and an ssh host nobody saved by the
    host alone. Those are spelled as `-e` takes them now -- `docker/...`, `ssh@[host]/...` --
    which turns on what is saved here.

    Args:
      backend: Which kind of machine.
      provider: What the machine calls itself.
      workdir: The directory there, or "" for none.

    Returns:
      `<backend>[@<provider>][/<workdir>]`.
    """
    from hmz.coganchor.machines.store import respelled

    return respelled(where(backend, provider, workdir))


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
    from hmz.runtime.backending.known import kinds

    there = kinds()
    heres = {id_ for id_, one in there.items() if one.here_default}
    onward: list[EnvSpec] = []
    for backend, name in store.fallbacks(str(spec.backend), spec.provider):
        if backend not in there:
            continue  # a backend there is none of, which holds nothing
        kind = EnvBackendKind(backend)
        saved = store.workdir_of(backend, name)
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
