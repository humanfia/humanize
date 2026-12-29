"""A container of its own per environment, reached through `docker exec -i`: an `exec://` driver.

The first worked example of `docs/builder/env-drivers.md`, written the way a driver reached
through any command-line prefix is -- `podman exec -i`, `kubectl exec -i`, `incus exec`: what
it brings up is a machine some command line enters, so its sandbox's target is an `exec://`
target whose `argv` words are that command line, and coganchor puts them in front of every
command it runs there. Nothing of hmz is in the container but what coganchor ships through the
prefix itself.

`open` pulls the role's image (else the runtime's) where the daemon has not got it, then holds
the runtime against every other run on this machine while it works out what is left of the
daemon's CPUs and memory, and starts a container sized to what the role asks, labelled by
:func:`hmz.envdrivers.sharing.labels` with what it took and whose it is; asked again under one
name, it answers the container already running under it. `close` removes it, by its handle
alone; `sweep` removes those a run that died left; `check` asks the daemon its version.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
from typing import cast
from urllib.parse import quote

from pydantic import Field

from hmz.envdrivers import (
    Check,
    Config,
    EnvConnectionError,
    EnvUnavailable,
    OpenRequest,
    Resources,
    ResourceUnmet,
    Sandbox,
    hints,
    sharing,
)

#: The driver, as `-e` names it and its lock is kept under.
ID = "dexec"

#: What every container of this driver is called first: what `sweep` looks for.
PREFIX = "dexec-"

#: How long one `docker` command is given, but a pull, which takes as long as it takes.
PATIENCE = 120.0


class DexecConfig(Config):
    """One runtime: the image a container starts from, and the `docker` that starts it."""

    image: str = Field(
        default="python:3.12-slim",
        json_schema_extra=hints(label="Image", order=0),
    )
    docker: str = Field(
        default="docker",
        json_schema_extra=hints(label="docker program", order=1, file=True),
    )


async def _docker(
    docker: str, *argv: str, patience: float | None = PATIENCE
) -> tuple[int, str, str]:
    """Runs `docker` once: its status, output and error. Cancelled, it kills it.

    Raises:
      EnvConnectionError: If `docker` cannot be run, or does not answer in time.
    """
    try:
        process = await asyncio.create_subprocess_exec(
            docker,
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as error:
        raise EnvConnectionError(f"cannot run {docker}: {error}") from error
    try:
        out, err = await asyncio.wait_for(process.communicate(), patience)
    except TimeoutError:
        raise EnvConnectionError(f"{docker} {argv[0]} did not answer") from None
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    return process.returncode or 0, out.decode().strip(), err.decode().strip()


def _named(name: str) -> str:
    """The container of the machine `open` is asked for under `name`: one name, one container."""
    return PREFIX + hashlib.blake2b(name.encode(), digest_size=6).hexdigest()


def _provider(config: DexecConfig) -> str:
    """The runtime, as its containers' labels and its lock name it."""
    return config.name or "default"


async def _ours(config: DexecConfig) -> list[sharing.Allocation]:
    """What each container of this driver on the runtime holds, read off its labels."""
    status, out, _ = await _docker(
        config.docker,
        "ps",
        "--all",
        "--quiet",
        f"--filter=name={PREFIX}",
        f"--filter=label={sharing.PROVIDER}={_provider(config)}",
    )
    if status or not out:
        return []
    status, out, _ = await _docker(
        config.docker,
        "inspect",
        "--format={{.Name}}\t{{json .Config.Labels}}",
        *out.split(),
    )
    held: list[sharing.Allocation] = []
    for line in out.splitlines() if not status else []:
        name, _, labels = line.partition("\t")
        marks = cast("dict[str, str]", json.loads(labels) or {})
        held.append(sharing.allocation(name.lstrip("/"), marks))
    return held


class DexecDriver:
    """Containers on a docker daemon, each entered through `docker exec -i`."""

    config = DexecConfig

    async def open(self, config: DexecConfig, req: OpenRequest) -> Sandbox:
        """Starts the role's container, or answers the one already running under its name."""
        if not req.workdir.startswith(("/", "~")):
            raise EnvUnavailable(f"dexec: {req.workdir!r} is neither absolute nor ~/…")
        name = _named(req.name)
        status, running, _ = await _docker(
            config.docker, "container", "inspect", "--format={{.State.Running}}", name
        )
        if status or running != "true":
            await _docker(config.docker, "rm", "--force", name)
            await self._started(config, req, name)
        try:
            await self._made(config, req, name)
        except BaseException:
            # Never left running for nobody: no sandbox is answered, so no close comes.
            with contextlib.suppress(EnvConnectionError):
                await asyncio.shield(_docker(config.docker, "rm", "--force", name))
            raise
        prefix = (config.docker, "exec", "-i", name)
        # What the container was limited to is said; what it was not -- its CPUs, with no
        # `--cpus` -- is left unset, and read off the machine once it is reached.
        given = {
            key: value
            for key, value in (("cpu_count", req.cpu_count), ("memory", req.memory))
            if value
        }
        return Sandbox.model_validate(
            {
                "handle": f"{name}@{config.docker}",
                "target": f"exec://{name}?"
                + "&".join(f"argv={quote(word, safe='')}" for word in prefix),
                "workdir": req.workdir,
                **({"resources": given} if given else {}),
            }
        )

    async def _started(self, config: DexecConfig, req: OpenRequest, name: str) -> None:
        """Starts the container with its share of the runtime, holding the runtime meanwhile."""
        role = req.role or "the environment"
        if req.gpu_count:
            raise ResourceUnmet(
                f"dexec hands out no GPU, and {role!r} asks for {req.gpu_count}"
            )
        image = req.image or config.image
        status, _, _ = await _docker(config.docker, "image", "inspect", "--", image)
        if status:
            # Pulled before the runtime is held, for as long as it takes: nobody waits on it.
            if req.progress is not None:
                req.progress(f"pulling {image}")
            status, _, err = await _docker(
                config.docker, "pull", "--quiet", "--", image, patience=None
            )
            if status:
                raise EnvUnavailable(f"dexec cannot pull {image}: {err}")
        async with sharing.held_async(ID, _provider(config)):
            has = await self.check(config)
            if not has.ok or has.resources is None:
                raise EnvConnectionError(f"dexec@{_provider(config)}: {has.message}")
            live: list[sharing.Allocation] = []
            for one in await _ours(config):
                if sharing.stale(one):
                    await _docker(config.docker, "rm", "--force", one.name)
                else:
                    live.append(one)
            share = sharing.shared(
                sharing.Asked(req.cpu_count, req.memory),
                sharing.Has(has.resources.cpu_count, has.resources.memory),
                live,
                where=f"{ID}@{_provider(config)}",
                role=role,
            )
            labels = sharing.labels(_provider(config), req.role, share, req.labels)
            argv = ["run", "--detach", "--init", "--name", name]
            argv += [f"--label={key}={value}" for key, value in labels.items()]
            if share.cpus:
                argv += ["--cpus", f"{share.cpus:g}"]
            if share.memory:
                argv += ["--memory", str(share.memory)]
            if "ptrace" in req.needs:
                argv += ["--cap-add", "SYS_PTRACE"]
            if req.progress is not None:
                req.progress(f"starting {name} from {image}")
            try:
                status, _, err = await _docker(
                    config.docker, *argv, "--", image, "sleep", "infinity"
                )
            except BaseException:
                # Given up on, or no answer, while it starts: whatever the daemon made of
                # it is taken down, never left running for nobody.
                with contextlib.suppress(EnvConnectionError):
                    await asyncio.shield(_docker(config.docker, "rm", "--force", name))
                raise
        if status:
            raise EnvUnavailable(f"dexec cannot start {image}: {err}")

    async def _made(self, config: DexecConfig, req: OpenRequest, name: str) -> None:
        """Makes the workdir in the container: it is there once `open` answers.

        `~` there is the home of whoever `docker exec` runs commands as, which is how hmz
        reads it too.
        """
        home = not req.workdir.startswith("/")
        status, _, err = await _docker(
            config.docker,
            "exec",
            name,
            "sh",
            "-c",
            'mkdir -p -- "$HOME/$1"' if home else 'mkdir -p -- "$1"',
            "sh",
            req.workdir[1:].lstrip("/") if home else req.workdir,
        )
        if status:
            raise EnvUnavailable(f"dexec: cannot make {req.workdir} in {name}: {err}")

    async def close(self, sandbox: Sandbox) -> None:
        """Removes the container; one already gone is closed."""
        name, _, docker = sandbox.handle.partition("@")
        await _docker(docker or "docker", "rm", "--force", name)

    async def sweep(self, config: DexecConfig) -> None:
        """Removes every container of this driver a run that died left on the runtime."""
        async with sharing.held_async(ID, _provider(config)):
            for one in await _ours(config):
                if sharing.stale(one):
                    await _docker(config.docker, "rm", "--force", one.name)

    async def check(self, config: DexecConfig) -> Check:
        """Asks the docker daemon its version, and the CPUs and memory it has."""
        try:
            status, out, err = await _docker(
                config.docker,
                "info",
                "--format={{.ServerVersion}}\t{{.NCPU}}\t{{.MemTotal}}",
            )
        except EnvConnectionError as error:
            return Check(ok=False, message=str(error))
        version, _, rest = out.partition("\t")
        cpus, _, memory = rest.partition("\t")
        if status or not (cpus.isdecimal() and memory.isdecimal()):
            return Check(ok=False, message=err or "docker did not answer")
        return Check(
            ok=True,
            message=f"Docker {version}",
            resources=Resources(cpu_count=int(cpus), memory=int(memory)),
            details={"version": version},
        )
