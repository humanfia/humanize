"""The runtimes: the machines a flow's environments may be put on, written down under names.

A runtime is one machine something can be put on, named by what somebody called it rather than
by how it is reached, of one env backend: an ssh host, a docker daemon, a docker swarm, this
Mac's Apple containers, the Slurm cluster this machine submits to, or a machine of any backend
found as a package. A flow's environment is put on one when an `-e` names it, and moved down
the runtimes it falls back to where it cannot be held there. One entry per runtime, under
`runtimes: <backend>: <name>:` in Humanize's settings, beside everything else `/settings` sets:
its backend's config, as that backend's `Config` reads it, with Humanize's own `workdir` and
`fallback` beside it -- the same table for every backend.

Nothing here reaches a machine, nor reads a config: what a runtime is is
:mod:`hmz.model.machines`'s, what its config may be is its backend's `Config`'s, and what one
is when it is asked is :mod:`hmz.runtime.doing.runtimes`'s, which asks the backend; this is
only the answer to "which ones are there, and what is in each".
"""

from __future__ import annotations

import re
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
    Runtime,
    docker_endpoint,
    expanded,
    named,
    new,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from hmz.coganchor.transport import Endpoint

__all__ = [
    "SPELLING",
    "add",
    "daemon_of",
    "fallbacks",
    "find",
    "imports",
    "node_of",
    "remove",
    "respelled",
    "runtimes",
    "saved",
    "workdir_of",
    "write",
]

#: Where in Humanize's settings the runtimes are written down, by backend and then by name.
_HELD = "runtimes"

#: The one backend no runtime is for: the machine hmz runs on.
_LOCAL = "local"

#: An ssh_config keyword, as `-o` takes one.
_KEYWORD = re.compile(r"[A-Za-z][A-Za-z0-9]*\Z")

# Every runtime says it is kept in the settings file, wherever that is when it is asked.
machines.keeps(settings.where)


def node_of(via: str) -> str:
    """The daemon endpoint a swarm node is reached by, as a runtime spells one.

    Args:
      via: As a swarm runtime's `nodes` holds it: a saved ssh runtime's name, or an ssh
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
      endpoint: As a docker runtime's `endpoint` spells it.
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
    login, port, options = _ssh(found)
    return Endpoint(host=f"ssh://{login}{f':{port}' if port else ''}", options=options)


def _ssh(runtime: Runtime) -> tuple[str, int, tuple[tuple[str, str], ...]]:
    """How `ssh` reaches a saved ssh runtime, as its config says: the login, port, options.

    Read off the config as the ssh backend keeps it -- `host`, `user`, `port`,
    `identity_file`, `proxy_jump`, `options`, `alias`, `config` -- since a docker daemon's or
    a swarm node's host is reached as that runtime says, and the backend checked it so when it
    was written.

    Returns:
      `[user@]destination`, the port or 0, and `(KEYWORD, VALUE)` pairs as `Target.options`
      in :mod:`hmz.coganchor.transport` holds them: the config file as `F`, then the fields
      that are options, then the options.

    Raises:
      ValueError: For a config file under a home there is no longer any of.
    """
    said = runtime.config

    def text(key: str) -> str:
        value = said.get(key)
        return value if isinstance(value, str) else ""

    host, alias, user = text("host"), text("alias"), text("user")
    destination = alias or host
    port = said.get("port")
    options: list[tuple[str, str]] = []
    if config := text("config"):
        options.append(("F", expanded(config, "the config file")))
    if alias and host:
        options.append(("HostName", host))
    if identity := text("identity_file"):
        options.append(("IdentityFile", identity))
    if jump := text("proxy_jump"):
        options.append(("ProxyJump", jump))
    more = said.get("options")
    if isinstance(more, dict):
        for key, value in cast("dict[Any, Any]", more).items():
            if not _KEYWORD.match(str(key)) or set(str(value)) & set("\n\r\0"):
                raise ValueError(f"ssh host {runtime.name!r}: invalid option {key!r}")
            options.append((str(key), str(value)))
    login = f"{user}@{destination}" if user else destination
    port = port if isinstance(port, int) and not isinstance(port, bool) else 0
    # What `ssh` would read as a flag is no destination: refused as the ssh backend refuses it.
    docker_endpoint(f"ssh://{login}{f':{port}' if port else ''}")
    return login, port, tuple(options)


# ---------------------------------------------------------------------------- the store


def saved(backend: str, name: str) -> bool:
    """Whether a runtime of a backend is written down under a name, whether or not it reads.

    Args:
      backend: An env backend's id.
      name: What the runtime is called.

    Raises:
      ValueError: If the backend is no env backend's id, or the name is not one a runtime
        may have -- which is what asks it of a name before it is made.
    """
    if not ENV_BACKEND_ID.match(backend):
        raise ValueError(f"{backend!r} is not an env backend's id")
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

    Whether or not a backend of that id is found now: a runtime of one taken away is still
    written down, and listed, and an environment put on it is refused saying why.

    Args:
      backend: The one backend whose runtimes are wanted, or "" for every one.

    Returns:
      One apiece, by backend and then by name. An entry that is not a table, or under a name
      no runtime could be made under, is not one and is left out.
    """
    kept = settings.read()
    held = kept.get(_HELD)
    kinds = sorted(
        str(one)
        for one in (cast("dict[Any, Any]", held) if isinstance(held, dict) else {})
        if ENV_BACKEND_ID.match(str(one)) and str(one) != _LOCAL
    )
    found: list[Runtime] = []
    for kind in kinds:
        if backend and kind != backend:
            continue
        found.extend(
            one
            for called, said in sorted(
                ((str(each), said) for each, said in _of(kept, kind).items()),
                key=lambda one: one[0],
            )
            if NAMED.match(called) and (one := _read(kind, called, said)) is not None
        )
    return found


def find(backend: str, name: str) -> Runtime | None:
    """The runtime of a backend called this, or None -- for a name none could have too."""
    if not ENV_BACKEND_ID.match(backend) or backend == _LOCAL or not NAMED.match(name):
        return None
    return _read(backend, name, _of(settings.read(), backend).get(name))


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
    try:
        return new(backend, name, **fields)
    except ValueError:
        return None


def workdir_of(backend: str, name: str) -> str:
    """The workdir a runtime was written down with; "" for none."""
    found = find(backend, name)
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
    found = find(backend, name)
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
    if backend == _LOCAL and not provider and at:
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


def add(runtime: Runtime) -> Runtime:
    """Writes a new runtime down.

    Raises:
      ValueError: If there is one of that backend under that name already.
      OSError: If it cannot be written.
    """
    if find(runtime.backend, runtime.name) is not None:
        raise ValueError(f"{runtime.backend} runtime {runtime.name!r} already exists")
    return write(runtime)


def write(runtime: Runtime) -> Runtime:
    """Writes a runtime down, whole, over whatever was under its name.

    As it is held: its config is its backend's, which its backend's `Config` checked before it
    came here, and is written as it is.

    Returns:
      It, as it is now written down.

    Raises:
      OSError: If it cannot be written.
    """
    saved(runtime.backend, runtime.name)  # which refuses a name no runtime may have
    entry = runtime.entry()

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


# ------------------------------------------------------------------- what a backend found


def imports(
    backend: str,
    found: Iterable[Mapping[str, Any]],
    names: Iterable[str] | None = None,
    *,
    update: bool = False,
) -> list[Runtime]:
    """Writes a runtime down for each one a backend's `discover` found.

    Each is as the backend's `discover` says to save it, under the name it gives -- and,
    where it says one, known as well by an `alias`, as the ssh backend says a host's `Host`.

    Args:
      backend: The backend that found them.
      found: What it found, each its settings: `name` among them, the rest its config --
        Humanize's own `workdir` and `fallback`, were it to say them, left out.
      names: The ones to import, each by its name or its alias, or None for every one.
      update: Whether to write over a runtime of that name an import made -- keeping the
        workdir and the fallback it was given -- rather than leave it be. One its config
        does not say an import made (`made` is `imported`) was typed in, and is never
        written over.

    Returns:
      The runtimes written, in the order they were found.

    Raises:
      ValueError: If `names` names one that was not found, or one that cannot be a runtime:
        under no name, under the name of another one named, or -- to be updated -- over one
        typed in.
      OSError: If one cannot be written.
    """
    offered: dict[str, Mapping[str, Any]] = {}
    for one in found:
        for key in (str(one.get("alias") or ""), str(one.get("name") or "")):
            if key:
                offered.setdefault(key, one)
    wanted = (
        [
            key
            for key in dict.fromkeys(
                str(one.get("alias") or one.get("name") or "") for one in found
            )
            if key
        ]
        if names is None
        else list(names)
    )
    if missing := [one for one in wanted if one not in offered]:
        raise ValueError(f"{backend} found no {', '.join(missing)}")
    # Every one made before any is written, so that one refused writes none of them.
    making: list[Runtime] = []
    seen: dict[str, str] = {}
    for key in wanted:
        said = offered[key]
        name = str(said.get("name") or "")
        already = find(backend, name) if name else None
        # A runtime somebody typed in is theirs, and an import does not write over it; nor
        # does a second one that would be called what the first one already is.
        if not name or name in seen:
            why = f"{seen[name]} is imported as {name}" if name else "it has no name"
        elif update and already is not None and already.made != IMPORTED:
            why = f"{name} was typed in, and an import does not write over it"
        else:
            why = ""
        if why:
            if names is not None:
                raise ValueError(f"{key} cannot be imported: {why}")
            continue
        seen[name] = key
        if already is not None and not update:
            continue
        config = {
            str(field): value
            for field, value in said.items()
            if field not in ("backend", "name", "workdir", "fallback")
        }
        try:
            runtime = new(
                backend,
                name,
                **config,
                workdir=already.workdir if already is not None else "",
                fallback=list(already.fallback) if already is not None else [],
            )
        except ValueError:
            if names is not None:
                raise
            continue  # one the backend found and a runtime cannot hold, left where it is
        making.append(runtime)
    return [write(runtime) for runtime in making]
