"""A container of one image, holding the workspace at the path it already has on its host.

The project directory is mounted rather than copied, and the container runs as whoever owns
it, so what a turn writes there is that user's file in that user's directory and survives the
container it was written from. Everything else -- the tools, the interpreters, the libraries a
command reaches for -- is the image's, which is what the isolation is.

The daemon may be this machine's or another's: an :class:`Endpoint`
names it, and every command for the container goes to that daemon and no other. On a daemon
elsewhere the workspace is a path on *its* host, so it is asked for there rather than looked
for here. What the container may take of that host -- CPUs, memory, GPUs -- is said in the
setting and written on the container as labels, so that whoever shares out a daemon can read
back what is already taken with :func:`allocations`.

Driven through the `docker` command rather than a client library, because that is what a turn
reaches the container through: coganchor's `docker://` target runs its own half over
`docker exec`, and one machine is best spoken to in one voice. Reaching it is not done here:
whoever asked for the container does that, and has it taken down where it cannot.
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import posixpath
import re
import secrets
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from hmz.envdrivers._shared import asking
from hmz.envdrivers._shared.daemon import (
    MAKING,
    REMOVING,
    Endpoint,
    bound,
    info,
    only_went,
    whose,
)
from hmz.envdrivers._shared.idling import idling
from hmz.envdrivers.sharing import (
    CPUS,
    GPUS,
    MEMORY,
    OWNER,
    Allocation,
    allocation,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

#: The kind of device an NVIDIA GPU is listed as, where the daemon lists them.
CDI = "nvidia.com/gpu"

#: What docker takes as a container's name.
_NAMED = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]+")


@dataclass(frozen=True, kw_only=True)
class ContainerConfig:
    """What the container is run from, and on which daemon.

    Attributes:
      image: The image to run, which needs `/bin/sh` and `sleep` for coganchor's target
        half, and whatever else the agent is expected to reach for.
      workspace: The project directory to give the container, as its daemon's host names it,
        defaulting to this directory. It is the directory itself that goes there, not a copy
        of it, so the work outlives the container.
      endpoint: The daemon to run it on, as :class:`Endpoint` reads
        one: `local` for docker's default here, `unix:///PATH`, `tcp://HOST:PORT[?tls=DIR]`,
        `ssh://[USER@]HOST[:PORT]` or `context:NAME`.
      name: What to call the container, or None for a name of its own. A config that names
        its container brings up one at a time: a second agent given it while the first still
        holds the name is refused by docker.
      cpus: How many of the host's CPUs it may use, or None for no limit.
      memory: How many bytes of memory it may use, or None for no limit.
      shm_size: How large its `/dev/shm` is, in bytes, or None for docker's default.
      gpus: The ids of the GPUs it is given, as `nvidia-smi` names them, or `all`. None
        reach it otherwise, even on a daemon whose runtime would hand an image asking for
        them every one it has.
      runtime: The OCI runtime to run it under, or None for the daemon's default.
      network: The network to put it on, or None for the daemon's default.
      run_args: What else `docker run` is told, ahead of the image -- a daemon's own mounts,
        devices or options, as whoever runs it says it is to be run. Said before Humanize's
        own resources and GPUs, which a later flag of docker's outranks.
      env: Variables to set in it.
      labels: Labels to put on it beside Humanize's own, which are never taken from here:
        what a container holds is read back off those, and they say only what it was given.
    """

    image: str = "python:3.12"
    workspace: str | None = None
    endpoint: str = "local"
    name: str | None = None
    cpus: float | None = None
    memory: int | None = None
    shm_size: int | None = None
    gpus: tuple[str, ...] | Literal["all"] = ()
    runtime: str | None = None
    network: str | None = None
    run_args: tuple[str, ...] = ()
    # Left out of the hash, which the rest of the setting still answers for: a mapping has
    # none, and a frozen setting that could not be hashed is one no set could hold.
    env: Mapping[str, str] = field(default_factory=dict[str, str], hash=False)
    labels: Mapping[str, str] = field(default_factory=dict[str, str], hash=False)

    def __post_init__(self) -> None:
        """Refuses what docker would refuse, where it is written rather than as it starts.

        Raises:
          ValueError: If the endpoint cannot be read, the name is not one docker takes, a
            limit is not more than nothing, a GPU is not named, or a variable or a label
            has no name.
        """
        Endpoint.parse(self.endpoint)
        if self.name is not None and not _NAMED.fullmatch(self.name):
            raise ValueError(f"unsupported container name {self.name!r}")
        for what, limit in (
            ("cpus", self.cpus),
            ("memory", self.memory),
            ("shm_size", self.shm_size),
        ):
            if limit is not None and limit <= 0:
                raise ValueError(f"{what} must be more than nothing, not {limit!r}")
        # Read as whatever it was handed, so that ids given as numbers are taken and a
        # string that is not `all` is refused rather than read a character at a time.
        gpus = cast("object", self.gpus)
        if gpus != "all":
            if not isinstance(gpus, tuple | list):
                raise ValueError(f"gpus must be ids or 'all', not {gpus!r}")
            ids = tuple(str(one) for one in cast("tuple[object, ...]", gpus))
            if not all(ids) or any("," in one for one in ids):
                raise ValueError(f"unsupported gpus {ids!r}; expected their ids")
            object.__setattr__(self, "gpus", ids)
        for key in (*self.env, *self.labels):
            if not key or "=" in key:
                raise ValueError(f"unsupported name {key!r}; expected one without '='")
        object.__setattr__(self, "run_args", tuple(str(one) for one in self.run_args))
        # Copies, so the caller's own dictionary changing later does not change the setting.
        object.__setattr__(self, "env", dict(self.env))
        object.__setattr__(self, "labels", dict(self.labels))

    def create(self) -> Container:
        """Builds the machine, without starting a container yet."""
        return Container(self)


def allocations(
    endpoint: str = "local",
    labels: Mapping[str, str] | None = None,
    *,
    seconds: float | None = None,
    stopped: bool = False,
) -> list[Allocation]:
    """What Humanize's running containers on one daemon hold of its host.

    Whoever started them: a daemon is shared out between everybody using it, and a container
    is holding its share whichever user's flow brought it up.

    Args:
      endpoint: The daemon to ask, spelled as :attr:`ContainerConfig.endpoint` is.
      labels: Labels a container must also carry to be counted, such as the provider it was
        allocated from.
      seconds: How long each question may take, or None for as long as the daemon does.
      stopped: Whether to list those too that run no more, or never did: they hold nothing,
        and are there until somebody removes them.

    Returns:
      One allocation per container, read off the labels it was started with.

    Raises:
      ValueError: If the endpoint cannot be read.
      OSError: If the daemon cannot be asked, or did not answer in time.
    """
    where = Endpoint.parse(endpoint)
    wanted = [f"label={OWNER}"]
    wanted += [f"label={key}={value}" for key, value in (labels or {}).items()]
    listed = asking.run(
        where.docker(
            "ps",
            *(["--all"] if stopped else []),
            "--quiet",
            "--no-trunc",
            *(word for one in wanted for word in ("--filter", one)),
        ),
        seconds,
    )
    if listed.returncode != 0:
        raise OSError(f"could not ask {where} what it runs: {listed.stderr.strip()}")
    held = listed.stdout.split()
    if not held:
        return []
    inspected = asking.run(where.docker("inspect", *held), seconds)
    try:
        if inspected.returncode != 0 and not only_went(inspected.stderr):
            raise ValueError  # noqa: TRY301 -- answered with the parse failure below
        found = cast("list[dict[str, Any]]", json.loads(inspected.stdout or "[]"))
    except ValueError as why:
        raise OSError(
            f"could not ask {where} what it runs: {inspected.stderr.strip()}"
        ) from why
    return [_allocation(one) for one in found]


def gpus_listed(devices: Sequence[Any], kind: str = "") -> tuple[str, ...]:
    """The GPUs a daemon's CDI devices name, by index where it names them by index.

    A GPU is listed under several names -- its index, its UUID, and again under each vendor
    that registered it -- so the indices are the answer where there are any, and the other
    names, less `all`, where there are not.

    Args:
      devices: `DiscoveredDevices`, as `docker info` says it.
      kind: The one kind of device to read, such as :data:`CDI`, or "" for every GPU.
    """
    names: list[str] = []
    for device in devices:
        said: Mapping[str, Any] = (
            cast("Mapping[str, Any]", device) if isinstance(device, dict) else {}
        )
        listed, _, name = str(said.get("ID") or "").partition("=")
        wanted = listed == kind if kind else listed.endswith("/gpu")
        if wanted and name and name != "all" and name not in names:
            names.append(name)
    indices = sorted((one for one in names if one.isdigit()), key=int)
    return tuple(indices or names)


#: How long what a daemon's host said of its GPUs is taken as still true: a GPU that fails
#: stays failed until its host is seen to, so asking once per bringing-up would only cost
#: every container another one started before it.
USABLE_FOR = 300.0

#: What :func:`gpus_usable` was last told, by daemon: when, and what.
_USABLE: dict[str, tuple[float, tuple[tuple[str, str], ...] | None]] = {}

#: What a container asks of the GPUs it was handed, whatever its image's entrypoint: each one
#: that answers, by the index `nvidia-smi` gives it and its UUID.
_QUERY = ("--entrypoint", "nvidia-smi")
_QUERIED = ("--query-gpu=index,uuid", "--format=csv,noheader")

#: How `nvidia-smi` exits where it finds no GPU it can talk to.
_NO_DEVICES = 6

#: How long a daemon is given to answer what takes it no time -- what it is, removing a
#: container: one that has stopped answering is a daemon not answering, not one still busy.
_ASKING = 60.0


def gpus_usable(
    endpoint: str,
    image: str,
    devices: Sequence[Any],
    *,
    seconds: float | None = None,
    fresh: bool = False,
    labels: Mapping[str, str] | None = None,
) -> tuple[tuple[str, str], ...] | None:
    """The GPUs of a daemon's host that answer, asked of containers given them.

    What a daemon lists is what its CDI specs were written for, which is every GPU the driver
    was bound to when they were written -- a GPU that has failed since is listed still, and a
    container handed it is handed nothing. So the host is asked what answers, from where a
    container would ask it: `nvidia-smi` in a container of `image`, once per daemon for
    :data:`USABLE_FOR` seconds.

    A container per GPU, where the daemon lists them by CDI name: `nvidia-smi` numbers only
    the GPUs that answer, so one failing renumbers every one after it, while the specs keep
    the names they were written with -- and only a container given one name says which GPU
    that name is. One container given every GPU where the daemon lists none, which hands them
    out by `--gpus`, numbered as `nvidia-smi` numbers them now.

    Args:
      endpoint: The daemon, spelled as :attr:`ContainerConfig.endpoint` is.
      image: What the containers are started from: any image will do, `nvidia-smi` being the
        NVIDIA container toolkit's to put in it.
      devices: `DiscoveredDevices`, as `docker info` says it.
      seconds: How long each container may take, or None for as long as it does.
      fresh: Whether to ask even where an answer is kept -- as somebody checking a daemon
        does, who may have just seen to the GPU it said had failed.
      labels: Labels the containers carry besides whose they are, by which one left by a
        process that died is found.

    Returns:
      Each GPU that answers, as `(name, uuid)` -- `name` the CDI name it is handed out by, or
      the index `nvidia-smi` gives it where the daemon lists none -- none for a host whose
      GPUs all failed, or None where there was no asking: no `nvidia-smi` put in a container,
      no GPU runtime, a daemon that would not run one, or no answer in time. A GPU that does
      not answer in time while another does is one that does not answer.

    Raises:
      ValueError: If the endpoint cannot be read.
      GivenUpError: If whoever asked gave it up. The containers are taken down.
    """
    from concurrent.futures import ThreadPoolExecutor

    where = Endpoint.parse(endpoint)
    listed = gpus_listed(devices, CDI)
    key = f"{where} {','.join(listed)}"
    now = time.monotonic()
    kept = None if fresh else _USABLE.get(key)
    if kept is not None and now - kept[0] < USABLE_FOR:
        return kept[1]
    answered: tuple[tuple[str, str], ...] | None
    marks = labels or {}
    if listed:
        giving_up = asking.giving_up()

        def one_of(name: str) -> tuple[tuple[str, str], ...] | None:
            # And no GPU of the runtime's own: a daemon whose default runtime is NVIDIA's
            # hands an image saying `all` every GPU that answers, whichever it was given.
            given = [
                "--device",
                f"{CDI}={name}",
                "--env",
                "NVIDIA_VISIBLE_DEVICES=void",
            ]
            with asking.until(giving_up):  # Which is not of this thread yet.
                said = _gpus_in(where, image, given, seconds, marks)
            # One GPU, or none: anything else is not an answer about the one it was given.
            return said if said is None or len(said) <= 1 else None

        with ThreadPoolExecutor(max_workers=len(listed)) as pool:
            said = list(pool.map(one_of, listed))
        answered = (
            None
            if all(one is None for one in said)
            else tuple(
                (name, one[0][1]) for name, one in zip(listed, said, strict=True) if one
            )
        )
    else:
        answered = _gpus_in(where, image, ["--gpus", "all"], seconds, marks)
    # Only an answer is kept: no answer -- an image still being pulled, a daemon slow to
    # start one -- is asked again by the next container that wants a GPU.
    if answered is not None:
        _USABLE[key] = (now, answered)
    return answered


def _gpus_in(
    where: Endpoint,
    image: str,
    given: Sequence[str],
    seconds: float | None,
    labels: Mapping[str, str],
) -> tuple[tuple[str, str], ...] | None:
    """What `nvidia-smi` says of the GPUs a container is given, as `(index, uuid)`.

    None where it said nothing to read, or did not answer in time -- when its container,
    which may be stuck on a GPU that has stopped answering, is taken down rather than left
    holding it.

    Raises:
      GivenUpError: If it was given up, its container taken down likewise.
    """
    name = f"{OWNER}-gpus-{secrets.token_hex(4)}"
    argv = where.docker(
        "run",
        "--rm",
        "--name",
        name,
        *(
            word
            for key, value in {**labels, OWNER: str(os.getuid())}.items()
            for word in ("--label", f"{key}={value}")
        ),
        "--network",
        "none",
        *given,
        *_QUERY,
        "--",
        image,
        *_QUERIED,
    )
    removing = where.docker("rm", "--force", name)
    try:
        said = asking.run(argv, seconds, undoing=removing)
    except asking.GivenUpError:
        raise
    except OSError:
        asking.removed(removing, REMOVING)
        return None
    return _answered(said.returncode, said.stdout + said.stderr)


def _answered(status: int, said: str) -> tuple[tuple[str, str], ...] | None:
    """What :data:`_QUERIED` answered with: each GPU as `(index, uuid)`, or None for no answer.

    `nvidia-smi` that finds no GPU it can talk to says so and exits 6: an answer, and the
    answer is none.
    """
    if status == _NO_DEVICES and "no devices were found" in said.lower():
        return ()
    if status != 0:
        return None
    found: list[tuple[str, str]] = []
    for line in said.splitlines():
        index, comma, uuid = (part.strip() for part in line.partition(","))
        if comma and index.isdigit() and uuid.startswith("GPU-"):
            found.append((index, uuid))
    # Exit 0 is at least one GPU named; none read is something else said in its place.
    return tuple(found) or None


def _allocation(inspected: Mapping[str, Any]) -> Allocation:
    """What one container holds, as `docker inspect` said it."""
    config = cast("dict[str, Any]", inspected.get("Config") or {})
    said = {
        str(key): str(value)
        for key, value in cast("dict[str, Any]", config.get("Labels") or {}).items()
    }
    return allocation(str(inspected.get("Name", "")).lstrip("/"), said)


class Container:
    """One container, from its `docker run` until its `docker rm`."""

    def __init__(self, config: ContainerConfig) -> None:
        """Initializes a machine holding no container.

        Args:
          config: The image, the workspace and the daemon the container is started with.
        """
        self._config = config
        self._endpoint = Endpoint.parse(config.endpoint)
        #: Where docker writes which container it made, while there may be one.
        self._beside: tempfile.TemporaryDirectory[str] | None = None
        self._told: dict[str, Any] | None = None
        #: The container `stop` could not remove, until it can.
        self._left = ""

    def start(self) -> None:
        """Starts the container, and answers once docker says it runs.

        Raises:
          FileNotFoundError: If there is no workspace directory to give the container, or no
            `docker` to give it to.
          ValueError: If the workspace on a daemon elsewhere is not an absolute path, which is
            the only kind a path on another machine can be.
          RuntimeError: If the container cannot be started -- an image with no shell in it is
            refused here. What docker said is attached.
          TimeoutError: If the daemon did not answer in time: 60 seconds for what it is, and
            600 for making and starting the container, which may pull its image first. A
            container the daemon makes after all, once it was given up on, has no id here
            to be removed by: whoever named it can look for it by that name.
        """
        config = self._config
        endpoint = self._endpoint
        if shutil.which("docker") is None:
            # Asked here, since a `docker` reached through `env` is one whose absence would
            # otherwise read as a container that would not start.
            raise FileNotFoundError(errno.ENOENT, "no docker command here", "docker")
        if endpoint.here:
            # `abspath` rather than `Path.resolve`: what is mounted is the directory named,
            # and a workspace reached through a symlink is not a request to mount what it
            # points at.
            workspace = os.path.abspath(config.workspace or os.getcwd())  # noqa: PTH100, PTH109
            if not Path(workspace).is_dir():
                raise FileNotFoundError(
                    errno.ENOENT, "no directory to give the container", workspace
                )
        else:
            workspace = posixpath.normpath(config.workspace or os.getcwd())  # noqa: PTH109
            if not workspace.startswith("/"):
                raise ValueError(
                    f"a workspace on {endpoint} is a path on that machine, so it has to be "
                    f"an absolute one, not {workspace!r}"
                )
        self._beside = tempfile.TemporaryDirectory(
            prefix="hmz.", ignore_cleanup_errors=True
        )
        name = config.name or Path(self._beside.name).name
        try:
            gpus, by_name = self._gpus()
            started = asking.made(
                endpoint.docker(
                    "run",
                    "--detach",
                    # Where docker writes the id of what it created, which is the one thing
                    # `stop` may remove: a name somebody else's container already had is a
                    # container this never made.
                    "--cidfile",
                    self._made(),
                    "--name",
                    name,
                    *self._labelled(),
                    "--user",
                    self._whose(workspace),
                    "--workdir",
                    workspace,
                    *self._environment(visible=not gpus or by_name),
                    # `--mount` rather than `--volume`, which would make a missing source
                    # into a directory owned by root on a host nobody here can see.
                    "--mount",
                    bound(workspace),
                    *config.run_args,
                    *self._resources(),
                    *gpus,
                    # An image spelled as an option is still the image, for docker to refuse.
                    "--",
                    config.image,
                    *idling(),
                ),
                MAKING,
            )
            if started.returncode != 0:
                # Raised here rather than below: everything in this block may have a
                # container behind it by now, and the handler is what takes it back down.
                raise RuntimeError(  # noqa: TRY301
                    f"could not start a container of {config.image} on {endpoint}: "
                    f"{started.stderr.strip()}"
                )
        except BaseException:
            self.stop()
            raise

    def stop(self) -> str | None:
        """Removes the container, leaving the workspace as the turns left it.

        Returns:
          None, or why the container may still be up: its daemon did not take it down within
          a minute, or would not. It still carries the labels it was started with, which is
          what whoever sweeps up after a flow that was killed goes by.
        """
        if self._beside is None:
            return None
        made = self._left
        with contextlib.suppress(OSError):  # docker never got as far as making one
            made = made or Path(self._made()).read_text().strip()
        self._beside.cleanup()
        if not made:
            return None
        # Kept before it is asked: nothing else holds its id once that is gone.
        self._left = made
        why = asking.removed(self._endpoint.docker("rm", "--force", made), _ASKING)
        if why is None:
            self._left = ""
        return why

    def _made(self) -> str:
        """Where docker says which container it made."""
        assert self._beside is not None  # noqa: S101 -- asked only once there is one
        return str(Path(self._beside.name) / "container")

    def _labelled(self) -> list[str]:
        """The labels: the caller's, then whose it is and what it holds of the host."""
        config = self._config
        # Whose it is, so that sweeping up after a flow that was killed outright cannot
        # reach past this user on a machine several of them share. And none of Humanize's
        # own from the caller, even where the setting says nothing of its own under that
        # name: a limit that is only a label is one `allocations` would count as taken.
        said = {
            key: value
            for key, value in config.labels.items()
            if key not in (OWNER, CPUS, MEMORY, GPUS)
        }
        said[OWNER] = str(os.getuid())
        if config.cpus is not None:
            said[CPUS] = f"{config.cpus:g}"
        if config.memory is not None:
            said[MEMORY] = str(config.memory)
        if config.gpus:
            said[GPUS] = "all" if config.gpus == "all" else ",".join(config.gpus)
        return [
            word
            for key, value in said.items()
            for word in ("--label", f"{key}={value}")
        ]

    def _environment(self, *, visible: bool) -> list[str]:
        """Its variables: a home, the caller's, and no GPU but those handed it by name.

        Args:
          visible: Whether to say that the runtime is to add no GPU of its own -- which is
            every time but when `--gpus` is what hands them out, that being docker saying
            which GPUs in this same variable.
        """
        # No account inside the image answers to the user it runs as, so home is said
        # outright, and away from the workspace: what a command caches is not the project's.
        said = {"HOME": "/tmp", **self._config.env}  # noqa: S108
        if visible:
            # Last, so nothing outranks it. A daemon whose default runtime is NVIDIA's hands
            # an image that sets this to `all` every GPU it has, asked for or not; `void` is
            # the value that runtime reads as none of its own, leaving only the devices the
            # daemon itself was asked for by name.
            said["NVIDIA_VISIBLE_DEVICES"] = "void"
        return [
            word for key, value in said.items() for word in ("--env", f"{key}={value}")
        ]

    def _resources(self) -> list[str]:
        """What it may take of the host, and what it runs under, GPUs aside."""
        config = self._config
        said: list[str] = []
        if config.cpus is not None:
            said += ["--cpus", f"{config.cpus:g}"]
        if config.memory is not None:
            said += ["--memory", str(config.memory)]
        if config.shm_size is not None:
            said += ["--shm-size", str(config.shm_size)]
        if config.runtime:
            said += ["--runtime", config.runtime]
        if config.network:
            said += ["--network", config.network]
        return said

    def _gpus(self) -> tuple[list[str], bool]:
        """The GPUs it is given, and whether they are given by name.

        Returns:
          The flags, none for a container given none, and True where they name each device.
        """
        gpus = self._config.gpus
        if not gpus:
            return [], False
        wanted = ("all",) if gpus == "all" else gpus
        if {f"{CDI}={one}" for one in wanted} <= self._devices():
            # By name, where the daemon lists them: a device is the daemon's own to hand
            # out, needing no runtime of NVIDIA's to be its default.
            return [
                word for one in wanted for word in ("--device", f"{CDI}={one}")
            ], True
        # Quoted, since docker reads the value as a CSV row and two ids are two fields of it
        # otherwise.
        ids = ",".join(wanted)
        return ["--gpus", "all" if gpus == "all" else f'"device={ids}"'], False

    def _devices(self) -> set[str]:
        """The devices the daemon can hand a container by name, or none it would say."""
        listed = self._info().get("DiscoveredDevices")
        if not isinstance(listed, list):
            return set()  # a daemon too old to list any, or one listing none
        return {
            str(one.get("ID"))
            for one in cast("list[dict[str, Any]]", listed)
            if one.get("Source") == "cdi"
        }

    def _info(self) -> dict[str, Any]:
        """What the daemon says of itself, asked once, or nothing where it would not say.

        Raises:
          TimeoutError: If it did not answer within :data:`_ASKING`: a daemon that is not
            answering is not one that would not say, and is asked again next time.
          GivenUpError: If it was given up before it answered.
        """
        if self._told is None:
            try:
                self._told = info(str(self._endpoint), _ASKING)
            except (TimeoutError, asking.GivenUpError):
                raise
            except OSError:
                self._told = {}
        return self._told

    def _whose(self, workspace: str) -> str:
        """Who the container runs as: whoever owns the workspace, as `uid:gid`.

        This user, on a daemon that is this machine's -- which for one running rootless, as
        this user, is the container's own root. On another, the owner of the workspace on
        *its* host, asked of a container of the same image given the same directory -- which
        is also what finds that there is no such directory there, since a bind mount of
        nothing is one docker refuses.

        Raises:
          FileNotFoundError: If the daemon's host has no such directory.
          RuntimeError: If no container of the image could be asked.
        """
        return whose(self._endpoint, self._config.image, workspace, self._info)
