"""A job of a Slurm cluster held for the agent, on whichever node the cluster gave it.

What :mod:`.swarm` is for a docker swarm, this is for Slurm: the machine is not named but asked
of the scheduler, as a job of one task submitted with `sbatch` from this machine, and the
cluster puts it on whichever node has the CPUs, memory and GPUs it asks for. Where it landed is
only known once it runs, and from then on it is the target `slurm://<job>`.

The job itself does nothing but hold the allocation. The coganchor controller of this machine
reaches it the way the cluster itself reaches a running job -- `srun --jobid=<job> --overlap`,
a step of that job on its node, sharing what the job was given rather than asking for more --
and opens an anchor there, over whichever edge to the node it could make; every command still
runs inside the job, its CPUs, its memory, its end.

Nothing is a container here. The workspace is the directory as the node names it, which is
whatever the node's filesystems say: a cluster's shared filesystem, in practice, at the same
path on every node a job may land on and on this one. What a turn runs runs as the user who
submitted the job, with the node's own tools; the anchor is `coganchor`, which needs no Python
there, so a Python the runtime names is kept for its spelling and not used.

What a job asks for is what it is limited to: the cluster confines a job to its allocation.
The labels a container of :mod:`.docker` carries go in the job's comment, so that what a
cluster's jobs hold is read back the same way.
"""

from __future__ import annotations

import errno
import logging
import math
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, quote, urlencode

from hmz.coganchor import AnchorConfig
from hmz.coganchor.places import MANAGED, REMOTE
from hmz.coganchor.transport import SLURM, Target

from . import asking
from .base import MachineBase, MachineConfig
from .docker import CPUS, GPUS, MEMORY, Allocation

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "POLL",
    "POLL_MOST",
    "SRUN",
    "TCP",
    "VIA",
    "Slurm",
    "SlurmConfig",
    "Unplaced",
    "jobs",
]

log = logging.getLogger(__name__)

#: The ways a job's node was once said to be reached, which a runtime may still say and nothing
#: reads: the controller picks the edge to the node itself.
SRUN = "srun"
TCP = "tcp"
VIA = (SRUN, TCP)

#: Marks a job as one of ours, and whose: the label :mod:`.docker` marks a container with.
_LABEL = "humanize"

#: What the job does while the turns come and go: nothing, for as long as it is let.
_IDLE = "exec sleep 2147483647"

#: The states a job has left for good, as Slurm names them -- or will have once it is out.
_OVER = frozenset(
    {
        "BOOT_FAIL",
        "CANCELLED",
        "COMPLETED",
        "COMPLETING",
        "DEADLINE",
        "FAILED",
        "NODE_FAIL",
        "OUT_OF_MEMORY",
        "PREEMPTED",
        "REVOKED",
        "SPECIAL_EXIT",
        "TIMEOUT",
    }
)

#: How often a job that has not yet started is asked after.
POLL = 1.0

#: And how long it may go between two questions at the most, once it has been waiting a while.
POLL_MOST = 10.0

#: What `squeue` says of a job it no longer has, which is a job that has gone.
_GONE = "Invalid job id"

#: How long each question asked of the cluster may take.
_ASKING = 60.0

#: What `squeue` is asked to say of each job, one field apiece, and what separates them --
#: which neither a job id, a state, a reason, a comment written here nor a node can hold.
_FIELDS = "%i|%T|%r|%k|%N"


class Unplaced(RuntimeError):  # noqa: N818 -- named for what happened, as the rest are
    """No node of the cluster took the job in time: its message is the scheduler's reason."""


@dataclass(frozen=True, kw_only=True)
class SlurmConfig(MachineConfig):
    """What the job is submitted with, and how its node is reached once it runs.

    Attributes:
      workspace: The project directory, absolute, as every node the job may land on names
        it.
      name: What to call the job, or None for a name of its own.
      partition: The partition to submit to, or "" for the cluster's default.
      account: The account to charge, or "" for the user's default.
      qos: The quality of service, or "" for the default.
      time: How long the job may run, as `--time` takes it, or "" for the partition's
        default.
      cpus: How many CPUs it asks for, or None for the partition's default.
      memory: How many bytes of memory, or None for the default; asked in whole MiB.
      gpus: How many GPUs.
      constraint: The node features it needs, as `--constraint` takes them, or "".
      python: Accepted and not used: `coganchor` needs no Python on a node. If set, absolute,
        or under `~/`.
      via: Accepted and not used, one of :data:`VIA`: the controller picks how the job's
        node is reached.
      sbatch_args: What else `sbatch` is told, ahead of what the job asks for.
      labels: Labels to write in the job's comment beside Humanize's own.
      placing: How long, in seconds, the job may wait for a node before it is given up on,
        or None for as long as it waits.
    """

    workspace: str
    name: str | None = None
    partition: str = ""
    account: str = ""
    qos: str = ""
    time: str = ""
    cpus: int | None = None
    memory: int | None = None
    gpus: int = 0
    constraint: str = ""
    python: str = ""
    via: str = SRUN
    sbatch_args: tuple[str, ...] = ()
    labels: Mapping[str, str] = field(default_factory=dict[str, str], hash=False)
    placing: float | None = None

    def __post_init__(self) -> None:
        """Refuses what `sbatch` would refuse, where it is written rather than as it starts.

        Raises:
          ValueError: If the workspace or the Python is not absolute, an amount is not more
            than nothing, the node is reached some way there is not, or a label has no name.
        """
        if not self.workspace.startswith("/"):
            raise ValueError(
                f"a workspace on a Slurm cluster is a path on its nodes, so it has to be an "
                f"absolute one, not {self.workspace!r}"
            )
        if self.python and not self.python.startswith(("/", "~/")):
            raise ValueError(
                f"the Python on a node has to be absolute or under ~/, not {self.python!r}"
            )
        for what, amount in (("cpus", self.cpus), ("memory", self.memory)):
            if amount is not None and amount <= 0:
                raise ValueError(f"{what} must be more than nothing, not {amount!r}")
        if self.gpus < 0:
            raise ValueError(f"gpus cannot be negative, not {self.gpus!r}")
        if self.via not in VIA:
            raise ValueError(f"via must be one of {', '.join(VIA)}, not {self.via!r}")
        for key in self.labels:
            if not key or "=" in key:
                raise ValueError(f"unsupported name {key!r}; expected one without '='")
        object.__setattr__(self, "labels", dict(self.labels))

    @property
    def capabilities(self) -> frozenset[str]:
        """`remote`, `managed` and `linux`: a node somebody else's tools are on, held for us."""
        return frozenset({"linux", MANAGED, REMOTE}) | AnchorConfig().capabilities

    def create(self) -> Slurm:
        """Builds the machine, without submitting the job yet."""
        return Slurm(self)


def jobs(
    labels: Mapping[str, str] | None = None, *, seconds: float | None = None
) -> list[Allocation]:
    """What this user's jobs of Humanize's on the cluster hold of it, waiting or running.

    Args:
      labels: Labels a job must also carry to be counted, such as its runtime's.
      seconds: How long asking may take, or None for as long as it does.

    Returns:
      One allocation per job, read off the labels it was submitted with, under its job id.

    Raises:
      OSError: If there is no `squeue` here, or it could not answer in time.
    """
    said = asking.run(["squeue", "--me", "--noheader", "--format", _FIELDS], seconds)
    if said.returncode != 0:
        raise OSError(f"could not ask Slurm for its jobs: {said.stderr.strip()}")
    wanted = {_LABEL: "", **(labels or {})}
    held: list[Allocation] = []
    for line in said.stdout.splitlines():
        ident, state, _, comment, _ = (line.strip().split("|") + [""] * 5)[:5]
        found = _labels(comment)
        if not ident or state in _OVER or _LABEL not in found:
            continue
        if any(value and found.get(key) != value for key, value in wanted.items()):
            continue
        held.append(_allocation(ident, found))
    return held


def _labels(comment: str) -> dict[str, str]:
    """The labels a job's comment carries, or none where it is not one of ours."""
    try:
        return dict(parse_qsl(comment.strip(), strict_parsing=True))
    except ValueError:
        return {}


def _allocation(ident: str, said: Mapping[str, str]) -> Allocation:
    """What one job holds, as the labels it was submitted with say."""

    def number[N: (int, float)](label: str | None, kind: type[N]) -> N | None:
        try:
            return kind(label) if label is not None else None
        except ValueError:
            return None  # a comment is anybody's to write, and one written wrong counts nothing

    gpus = said.get(GPUS, "")
    return Allocation(
        name=ident,
        cpus=number(said.get(CPUS), float),
        memory=number(said.get(MEMORY), int),
        gpus=tuple(one for one in gpus.split(",") if one),
        labels=dict(said),
    )


def cancelled(job: str, **more: Any) -> str | None:
    """Cancels a job.

    Args:
      job: Its id.
      more: What else :func:`subprocess.run` takes.

    Returns:
      None where it is over, or why it may still be there.
    """
    over = (_GONE.lower(), "already completing or completed")
    return asking.removed(["scancel", job], _ASKING, over, **more)


def _asked(
    argv: list[str], seconds: float | None, given: str | None = None
) -> subprocess.CompletedProcess[str]:
    """Runs one question for the cluster, with `given` or nothing on its stdin, for so long at most.

    Raises:
      OSError: If it could not be run, or did not answer in time.
    """
    try:
        return subprocess.run(
            argv,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL if given is None else None,
            input=given,
            timeout=seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise OSError(
            errno.ETIMEDOUT, f"{argv[0]} did not answer within {seconds:g}s"
        ) from error


class Slurm(MachineBase):
    """One job held on a cluster, and the mirror the agent works in while its turns land there.

    Attributes:
      job: The job's id once it is submitted, or "" before.
    """

    _config: SlurmConfig

    def __init__(self, config: SlurmConfig) -> None:
        """Initializes a machine holding no job.

        Args:
          config: The job's request, and the workspace on its node.
        """
        super().__init__(config)
        self._mirror: tempfile.TemporaryDirectory[str] | None = None
        self.job = ""

    def submit(self) -> str:
        """Submits the job, where it is not submitted yet, without waiting for it to run.

        Returns:
          The job's id.

        Raises:
          FileNotFoundError: If there is no `sbatch` here.
          RuntimeError: If it could not be submitted.
          OSError: If `sbatch` did not answer in time.
        """
        if self.job:
            return self.job
        config = self._config
        if shutil.which("sbatch") is None:
            raise FileNotFoundError(errno.ENOENT, "no sbatch command here", "sbatch")
        if self._mirror is None:
            self._mirror = tempfile.TemporaryDirectory(
                prefix="hmz.", ignore_cleanup_errors=True
            )
        name = config.name or Path(self._mirror.name).name
        made = _asked(
            [
                "sbatch",
                "--parsable",
                "--job-name",
                name,
                "--output",
                os.devnull,
                "--export",
                "HOME,USER",
                "--chdir",
                config.workspace,
                "--comment",
                self._labelled(),
                *config.sbatch_args,
                *self._asks(),
                "--wrap",
                _IDLE,
            ],
            _ASKING,
        )
        job = (
            made.stdout.strip().splitlines()[-1].partition(";")[0]
            if made.stdout
            else ""
        )
        if made.returncode != 0 or not job.isdigit():
            raise RuntimeError(
                f"could not submit a job to Slurm: {made.stderr.strip() or made.stdout}"
            )
        self.job = job
        return job

    def start(self) -> AnchorConfig:
        """Submits the job where it is not yet, waits for it to run, and asks its node.

        Returns:
          The anchor that reaches it: the workspace by its path on the node, and the job by
          the `slurm://` target the controller opens an anchor on.

        Raises:
          FileNotFoundError: If there is no `sbatch` here.
          Unplaced: If no node took the job in time.
          RuntimeError: If it could not be submitted, or ended before it ran, or what came up
            is not the machine these settings promised.
          OSError: If the cluster could not be asked, or the node cannot serve the workspace.
        """
        config = self._config
        try:
            self.submit()
            self._running()
            target = Target.parse(
                f"{SLURM}://{self.job}"
                + (
                    f"?python={quote(config.python, safe='/~')}"
                    if config.python
                    else ""
                )
            )
            assert self._mirror is not None  # noqa: S101 -- made as the job was submitted
            anchor = AnchorConfig(
                target=target.describe(),
                workspace=config.workspace,
                shadow=str(Path(self._mirror.name) / "shadow"),
            )
            self.observe(anchor)
        except BaseException:
            self.stop()
            raise
        return anchor

    def stop(self) -> str | None:
        """Cancels the job, and only the one it submitted, leaving the workspace as it was.

        Returns:
          None, or why the job may still be there: the cluster did not cancel it within a
          minute, or would not.
        """
        if self._mirror is not None:
            self._mirror.cleanup()
            self._mirror = None
        if not self.job:
            return None
        why = cancelled(self.job)
        if why is None:
            self.job = ""
        return why

    def poll(self) -> tuple[str, str, str] | None:
        """Asks the cluster once how the submitted job is: its state, why, and its node.

        Returns:
          `(state, reason, node)` as `squeue` names them -- `PENDING` and the scheduler's
          reason while it waits, `RUNNING` and its node once it runs -- or None where the
          cluster did not answer, or answered with an error of its own: a question to ask
          again rather than the job's end.

        Raises:
          RuntimeError: If the job ended, or went, before it ran.
          GivenUpError: If the question was given up.
        """
        try:
            said = asking.run(
                ["squeue", "--noheader", "--jobs", self.job, "--format", _FIELDS],
                _ASKING,
            )
        except asking.GivenUpError:
            raise
        except OSError:
            return None
        if said.returncode != 0 and _GONE not in said.stderr:
            return None
        _, state, reason, _, node = [*said.stdout.strip().split("|"), *[""] * 5][:5]
        if state != "RUNNING" and (state in _OVER or not state):
            raise RuntimeError(
                f"job {self.job} is {state.lower() or 'gone'} before it ran"
                + (f": {reason}" if reason and reason != "None" else "")
            )
        return state, reason, node.strip()

    def _running(self) -> str:
        """Waits for the job to be running, and says on which node.

        Asked less and less often while it waits, up to :data:`POLL_MOST` apart: a cluster's
        controller answers every run's every job, and a few dozen jobs asking each second is
        a load it may stop answering under.

        Raises:
          Unplaced: If it was still waiting once :attr:`SlurmConfig.placing` was over.
          RuntimeError: If it ended, or went, before it ran.
        """
        placing = self._config.placing
        began = time.monotonic()
        state, reason, pause = "", "", POLL
        while True:
            seen = self.poll()
            if seen is not None:
                state, reason, node = seen
                if state == "RUNNING":
                    return node
            if placing is not None and time.monotonic() - began > placing:
                raise Unplaced(
                    f"job {self.job} was not given a node within {placing:g}s: it is "
                    f"{state.lower() or 'waiting'} for {reason or 'no reason Slurm gave'}"
                )
            time.sleep(pause)
            pause = min(pause * 2, POLL_MOST)

    def _labelled(self) -> str:
        """The job's comment: the caller's labels, then whose it is and what it holds."""
        config = self._config
        said = {
            key: value
            for key, value in config.labels.items()
            if key not in (_LABEL, CPUS, MEMORY, GPUS)
        }
        said[_LABEL] = str(os.getuid())
        if config.cpus is not None:
            said[CPUS] = str(config.cpus)
        if config.memory is not None:
            said[MEMORY] = str(config.memory)
        if config.gpus:
            said[GPUS] = f"gpu={config.gpus}"
        return urlencode(said, quote_via=quote)

    def _asks(self) -> list[str]:
        """What the job asks of the cluster: where it goes, and what it holds there."""
        config = self._config
        said = ["--nodes", "1", "--ntasks", "1"]
        for flag, value in (
            ("--partition", config.partition),
            ("--account", config.account),
            ("--qos", config.qos),
            ("--time", config.time),
            ("--constraint", config.constraint),
        ):
            if value:
                said += [flag, value]
        if config.cpus is not None:
            said += ["--cpus-per-task", str(config.cpus)]
        if config.memory is not None:
            said += ["--mem", f"{math.ceil(config.memory / (1 << 20))}M"]
        if config.gpus:
            said += ["--gpus", str(config.gpus)]
        return said
