"""The runtimes: the machines a flow's environments may be put on, written down under names.

A runtime is one machine something can be put on, named by what somebody called it rather than
by how it is reached: an ssh host with the login, port, key and jump host it takes, a docker
daemon with the resources it may hand out, a docker swarm whose manager schedules a task for
each environment onto whichever of its nodes has room, this Mac's Apple containers with the
share of it they may have, or the Slurm cluster this machine submits to, with the partition and
account a job for each environment is submitted under. A flow's environment is put on one
when an `-e` names it, and moved down the runtimes it falls back to where it cannot be held
there. One entry per runtime, under `runtimes: <backend>: <name>:` in Humanize's settings,
beside everything else `/settings` sets.

Nothing here reaches a machine. What one is, field by field, is :mod:`hmz.model.machines`'s;
what one is when it is asked is :mod:`hmz.runtime.doing.runtimes`'s, and reading the user's ssh
config is :mod:`hmz.coganchor.machines.sshconfig`'s; this is only the answer to "which ones are
there, and what is in each".

The five backends above are each read as a record of their own. A runtime of any other env
backend, one found as a package, is a :class:`~hmz.model.machines.BackendRuntime` under
`runtimes: <backend id>: <name>:` -- its fields as written, which the backend's own Config
checks -- read and written by :func:`find_backend`, :func:`backend_runtimes` and :func:`write`.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from hmz.coganchor import settings
from hmz.model import machines
from hmz.model.kinds import ENV_BACKEND_ID
from hmz.model.machines import (
    BACKENDS,
    IMPORTED,
    NAMED,
    SSH,
    BackendRuntime,
    DockerRuntime,
    Runtime,
    SSHRuntime,
    SwarmRuntime,
    backend_runtime,
    docker_endpoint,
    expanded,
    named,
    new,
)

if TYPE_CHECKING:
    import os
    from collections.abc import Iterable

    from hmz.coganchor.transport import Endpoint

__all__ = [
    "SPELLING",
    "add",
    "backend_runtimes",
    "daemon",
    "daemon_of",
    "fallbacks",
    "find",
    "find_backend",
    "imports",
    "node_of",
    "remove",
    "respelled",
    "runtimes",
    "saved",
    "target",
    "workdir_of",
    "write",
]

#: Where in Humanize's settings the runtimes are written down, by backend and then by name.
_HELD = "runtimes"

# Every runtime says it is kept in the settings file, wherever that is when it is asked.
machines.keeps(settings.where)


def target(runtime: SSHRuntime) -> str:
    """The coganchor target that reaches an ssh runtime: `ssh://[user@]dest[:port][?K=V&...]`.

    Raises:
      ValueError: For a config file under a home there is no longer any of.
    """
    from hmz.coganchor.transport import Target

    return Target(
        "ssh",
        host=runtime.login(),
        port=runtime.port,
        options=runtime.settings(),
    ).describe()


def daemon(runtime: DockerRuntime | SwarmRuntime) -> Endpoint:
    """The daemon a docker runtime is, or a swarm's manager, as every `docker` is pointed at it.

    Raises:
      ValueError: For `ssh:<name>` naming no stored ssh runtime.
    """
    return daemon_of(runtime.endpoint, runtime.tls_dir)


def node_of(via: str) -> str:
    """The daemon endpoint a swarm node is reached by, as a runtime spells one.

    Args:
      via: As :attr:`SwarmRuntime.nodes` holds it: a saved ssh runtime's name, or an ssh
        destination `[user@]host[:port]`.

    Returns:
      `ssh:<name>` for a saved ssh runtime that is there, else `ssh://<destination>` --
      which :func:`daemon_of` reads.

    Raises:
      ValueError: For one that is neither.
    """
    if NAMED.match(via) and find(SSH, via) is not None:
        return f"ssh:{via}"
    if not machines.destination(via):
        raise ValueError(f"{via!r} is neither a saved ssh host nor [user@]host[:port]")
    return f"ssh://{via}"


# ------------------------------------------------------------------------ docker endpoints


def daemon_of(endpoint: str, tls_dir: str = "") -> Endpoint:
    """The daemon an endpoint names, as a runtime spells it, for `docker` to be pointed at.

    What a runtime adds to :class:`~hmz.coganchor.transport.Endpoint`, which is the one place
    an endpoint becomes a command line: its certificates beside it rather than in it, and
    `ssh:<name>` for the stored ssh runtime a daemon's host is reached as -- dialled with
    everything that runtime says.

    Args:
      endpoint: As :attr:`DockerRuntime.endpoint` spells it.
      tls_dir: For `tcp://`, the directory of its certificates, or "" for none.

    Returns:
      The daemon.

    Raises:
      ValueError: For an endpoint that is none of them, `ssh:<name>` naming no stored
        ssh runtime, or certificates under a home there is none of.
    """
    from hmz.coganchor.transport import Endpoint

    docker_endpoint(endpoint)
    if not endpoint.startswith("ssh:") or endpoint.startswith("ssh://"):
        certs = (
            f"?tls={Path(expanded(tls_dir, 'the TLS directory')).absolute()}"
            if tls_dir
            else ""
        )
        return Endpoint.parse(endpoint + certs)
    name = endpoint[len("ssh:") :]
    found = find(SSH, name)
    if found is None:
        raise ValueError(f"{endpoint}: ssh host {name!r} not found")
    found = cast("SSHRuntime", found)
    port = f":{found.port}" if found.port else ""
    return Endpoint(host=f"ssh://{found.login()}{port}", options=found.settings())


# ---------------------------------------------------------------------------- the store


def saved(backend: str, name: str) -> bool:
    """Whether a runtime of a backend is written down under a name, whether or not it reads.

    Args:
      backend: An env backend's id: :data:`SSH`, :data:`DOCKER`, :data:`SWARM`,
        :data:`APPLE_CONTAINER`, :data:`SLURM`, or that of one found as a package.
      name: What the runtime is called.

    Raises:
      ValueError: If the backend is no env backend's id, or the name is not one a runtime
        may have -- which is what asks it of a name before it is made.
    """
    if backend not in BACKENDS and not ENV_BACKEND_ID.match(backend):
        raise ValueError(
            f"{backend!r} is not a runtime backend: {', '.join(BACKENDS)}, or an env "
            "backend's id"
        )
    return named(name) in _of(settings.read(), backend)


def _of(held: dict[str, Any], backend: str) -> dict[str, Any]:
    """The runtimes of one backend in one reading of the settings, by name."""
    kept = held.get(_HELD)
    found = (
        cast("dict[str, Any]", kept).get(backend) if isinstance(kept, dict) else None
    )
    return cast("dict[str, Any]", found) if isinstance(found, dict) else {}


def runtimes(backend: str = "") -> list[Runtime]:
    """Every runtime there is, or every one of a backend.

    Args:
      backend: :data:`SSH`, :data:`DOCKER`, :data:`SWARM`, :data:`APPLE_CONTAINER`,
        :data:`SLURM`, or ""
        for every one.

    Returns:
      One apiece, by backend and then by name. An entry holding nothing readable, or under
      a name no runtime could be made under, is not one and is left out.
    """
    kept = settings.read()
    held: list[Runtime] = []
    for kind in BACKENDS:
        if backend and kind != backend:
            continue
        held.extend(
            one
            for named, said in sorted(
                ((str(each), said) for each, said in _of(kept, kind).items()),
                key=lambda one: one[0],
            )
            if NAMED.match(named) and (one := _read(kind, named, said)) is not None
        )
    return held


def find(backend: str, name: str) -> Runtime | None:
    """The runtime of a backend called this, or None -- for a name none could have too."""
    if backend not in BACKENDS or not NAMED.match(name):
        return None
    return _read(backend, name, _of(settings.read(), backend).get(name))


def find_backend(backend: str, name: str) -> BackendRuntime | None:
    """The runtime called this of an env backend other than the five :func:`find` reads.

    None for one of those five, a name no runtime could have, or none written down -- and
    for one written down that is not a mapping, or whose fallback list is not one.
    """
    if (
        backend in BACKENDS
        or not ENV_BACKEND_ID.match(backend)
        or not NAMED.match(name)
    ):
        return None
    return _generic(backend, name, _of(settings.read(), backend).get(name))


def backend_runtimes(backend: str = "") -> list[BackendRuntime]:
    """Every runtime of every env backend other than the five :func:`runtimes` reads.

    Args:
      backend: The one backend whose runtimes are wanted, or "" for every one.

    Returns:
      One apiece, by backend and then by name, whether or not a backend of that id is found
      now: an entry not readable as one is left out.
    """
    kept = settings.read()
    held = kept.get(_HELD)
    kinds = sorted(
        str(one)
        for one in (cast("dict[Any, Any]", held) if isinstance(held, dict) else {})
        if str(one) not in BACKENDS and ENV_BACKEND_ID.match(str(one))
    )
    found: list[BackendRuntime] = []
    for kind in kinds:
        if backend and kind != backend:
            continue
        found.extend(
            one
            for named_, said in sorted(
                ((str(each), said) for each, said in _of(kept, kind).items()),
                key=lambda one: one[0],
            )
            if NAMED.match(named_) and (one := _generic(kind, named_, said)) is not None
        )
    return found


def _generic(backend: str, name: str, said: object) -> BackendRuntime | None:
    """One runtime of an env backend read back, or None where nothing readable is there."""
    if not isinstance(said, dict):
        return None
    fields = {
        str(key): value
        for key, value in cast("dict[Any, Any]", said).items()
        if key not in ("backend", "name")
    }
    try:
        return backend_runtime(backend, name, **fields)
    except ValueError:
        return None


def workdir_of(backend: str, name: str) -> str:
    """The workdir a runtime was written down with, of whichever backend; "" for none."""
    found = find(backend, name) or find_backend(backend, name)
    return found.workdir if found is not None else ""


def fallbacks(backend: str, name: str) -> tuple[tuple[str, str], ...]:
    """What the runtime of a backend called this falls back to, each as `(backend, name)`.

    Its own list and nothing further: a runtime fallen back to is not walked on down its own,
    which is what keeps a chain from going round in a circle, or on to somewhere nobody who
    wrote the first list ever named.

    Returns:
      The runtimes, in the order they are to be tried; none for a runtime with no list, or
      none under that name.
    """
    found = find(backend, name) or find_backend(backend, name)
    if found is None:
        return ()
    return tuple(
        (kind, called)
        for kind, _, called in (one.partition(":") for one in found.fallback)
    )


#: How what is kept spells an `-e`, written beside it: `2` since an `@` is written before a
#: provider alone. What has no such mark was kept before, and is read through
#: :func:`respelled` -- and only that: `ssh@gpu/x` kept since is the runtime `gpu` whatever
#: becomes of it, where kept before it was the host `ssh` was handed if nothing was saved.
SPELLING = 2


def respelled(spec: str) -> str:
    """An `-e` kept from before an `@` was a provider's alone, as `-e` spells it now.

    Which turns on what is saved here. `ssh@gpu/x` is the runtime `gpu` where one is written
    down under that name -- read or not -- and otherwise the host `ssh` was handed, which `-e`
    takes in brackets now: `ssh@[gpu]/x`. `docker@local/x`, `swarm@local/x`,
    `apple-container@local/x` and `slurm@local/x` are docker's default here, the swarm this
    machine manages, this Mac's Apple containers and the cluster this machine submits to,
    `docker/x`, `swarm/x`, `apple-container/x` and `slurm/x`, unless a runtime of theirs is
    saved as `local`, which was taken first. `local@/x` is `local/x`.
    For what was kept before :data:`SPELLING` was written beside it -- settings, and the record
    of a run -- and for what a machine calls itself; never for a line, which is refused saying
    the same.

    Args:
      spec: What followed `<role>=`.

    Returns:
      The spec as `-e` takes it now: the one given wherever it already was, or is none.
    """
    said = spec.strip()
    cut = min((at for at in (said.find("@"), said.find("/")) if at >= 0), default=-1)
    if cut < 0 or said[cut] != "@":
        return spec  # no provider, which is no `@` to have been read the old way
    backend = said[:cut].strip()
    provider, slash, workdir = said[cut + 1 :].partition("/")
    provider, at = provider.strip(), slash + workdir
    if backend == "local" and not provider and at:
        return f"{backend}{at}"
    if backend not in BACKENDS or not provider or provider.startswith("["):
        return spec
    try:
        if saved(backend, provider):
            return spec
    except ValueError:
        pass  # a name no runtime may have, which a destination like `me@box` is
    if backend == SSH:
        return f"{backend}@[{provider}]{at}"
    return f"{backend}{at}" if provider == "local" else spec


def _read(backend: str, name: str, said: object) -> Runtime | None:
    """One runtime read back, or None where nothing readable is there.

    The backend and the name are where it is kept, whatever the entry says: the place is the
    answer, and the entry only describes it.
    """
    if not isinstance(said, dict):
        return None
    fields = {
        str(key): value
        for key, value in cast("dict[Any, Any]", said).items()
        if key not in ("backend", "name")
    }
    # Where a harness ran was once a runtime's to say, as `harness` or, earlier, `affinity`:
    # now a flow's, so either is read past, and a write leaves it out.
    fields.pop("harness", None)
    fields.pop("affinity", None)
    try:
        return new(backend, name, **fields)
    except ValueError:
        return None


def add[R: Runtime | BackendRuntime](runtime: R) -> R:
    """Writes a new runtime down.

    Raises:
      ValueError: If there is one of that backend under that name already, or it names a
        path under a home there is none of.
      OSError: If it cannot be written.
    """
    if (
        find(runtime.backend, runtime.name)
        or find_backend(runtime.backend, runtime.name)
    ) is not None:
        raise ValueError(f"{runtime.backend} host {runtime.name!r} already exists")
    return write(runtime)


def write[R: Runtime | BackendRuntime](runtime: R) -> R:
    """Writes a runtime down, whole, over whatever was under its name.

    One of an env backend other than the five is written as it is held: its fields are the
    backend's, and its Config is what checks them.

    Returns:
      It, as it is now written down.

    Raises:
      ValueError: If it names a config file or certificates under a home there is none of,
        which would be a runtime nothing could reach. Refused here rather than where it is
        made, so that one written down while its home was there is still listed -- and
        checked, saying why -- once it has gone.
      OSError: If it cannot be written.
    """
    if isinstance(runtime, SSHRuntime):
        expanded(runtime.config, "the config file")
    elif isinstance(runtime, DockerRuntime | SwarmRuntime):
        expanded(runtime.tls_dir, "the TLS directory")
    saved(runtime.backend, runtime.name)  # which refuses a name no runtime may have
    entry = {
        key: value
        for key, value in runtime.held().items()
        if key not in ("backend", "name")
    }

    def change(held: dict[str, Any]) -> None:
        _making(_making(held, _HELD), runtime.backend)[runtime.name] = entry

    settings.changes(change)
    return runtime


def remove(backend: str, name: str) -> bool:
    """Takes a runtime away.

    Returns:
      Whether there was one to take away.

    Raises:
      ValueError: If the backend or the name is not one there could be.
    """
    if not saved(backend, name):
        return False
    found: list[bool] = []

    def change(held: dict[str, Any]) -> None:
        kept = _of(held, backend)
        found.append(name in kept)
        kept.pop(name, None)

    settings.changes(change)
    return any(found)


def _making(held: dict[str, Any], key: str) -> dict[str, Any]:
    """One mapping in another, made where it is not there or is not a mapping."""
    if not isinstance(held.get(key), dict):
        held[key] = {}
    return cast("dict[str, Any]", held[key])


# ------------------------------------------------------------------------ an ssh config


def imports(
    config: str | os.PathLike[str] | None = None,
    names: Iterable[str] | None = None,
    *,
    update: bool = False,
) -> list[SSHRuntime]:
    """Writes an ssh runtime down for each host an ssh config names.

    Each is called after its `Host`, with anything no runtime name may hold made a dash,
    and holds the alias rather than what it resolves to: `ssh` goes on reading the config
    for it, so the config goes on being what it says.

    Args:
      config: The config file, or None for the user's own.
      names: The hosts to import, by their `Host`, or None for every one.
      update: Whether to write over a runtime of that name an import made -- keeping the
        workdir and the fallback it was given -- rather than leave it be. One typed in is
        never written over.

    Returns:
      The runtimes written, in the order the config names them.

    Raises:
      ValueError: If `names` names a host the config does not, or one that cannot be a
        runtime: under no name, under the name of another host named, or -- to be updated --
        over one typed in.
      OSError: If one cannot be written.
    """
    from . import sshconfig

    found = sshconfig.aliases(config)
    wanted = found if names is None else list(names)
    if missing := [one for one in wanted if one not in found]:
        raise ValueError(f"ssh config has no host {', '.join(missing)}")
    own = config is not None and Path(
        expanded(str(config), "the config")
    ).resolve() != (sshconfig.default().resolve())
    # Every one made before any is written, so that one refused writes none of them.
    making: list[SSHRuntime] = []
    seen: dict[str, str] = {}
    for alias in wanted:
        name = machines.imported_as(alias)
        already = find(SSH, name) if name else None
        # A runtime somebody typed in is theirs, and an import does not write over it; nor
        # does a second host that would be called what the first one already is.
        if not name or name in seen:
            why = f"{seen[name]} is imported as {name}" if name else "it has no name"
        elif update and already is not None and already.made != IMPORTED:
            why = f"{name} was typed in, and an import does not write over it"
        else:
            why = ""
        if why:
            if names is not None:
                raise ValueError(f"{alias} cannot be imported: {why}")
            continue
        seen[name] = alias
        if already is not None and not update:
            continue
        try:
            runtime = SSHRuntime(
                name=name,
                alias=alias,
                config=str(Path(expanded(str(config), "the config")).resolve())
                if own and config
                else "",
                workdir=already.workdir if already is not None else "",
                fallback=already.fallback if already is not None else (),
                made=IMPORTED,
            )
        except ValueError:
            if names is not None:
                raise
            continue  # a host ssh reads and a runtime cannot hold, left where it is
        making.append(runtime)
    return [write(runtime) for runtime in making]
