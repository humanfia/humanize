"""This machine, as an env backend: what `-e local/<path>` and a run's own workspace are on.

The smallest backend there is, and the one every run opens -- its workspace, what fills a
`LocalEnv` role nobody passed, is a machine of it -- so it is written as any other is, and goes
through the same path: found as a package, run in a host process of its own, its machine a
`BackendMachine` of Humanize's.

There is nothing to bring up. :meth:`LocalBackend.open` answers this machine, as the target
`local`: Humanize then does everything there itself, directly -- commands as its own
subprocesses inheriting its environment, files read and written by its own process, holds on
temporary copies by `flock`, its state directory its own -- and puts an agent working there on
this machine too, through no coganchor anchor. What it says the machine was given is the
whole of it, read as Humanize reads this machine: the CPUs this process may run on and the
memory there is, from the kernel, and the GPUs `nvidia-smi` lists, narrowed by
`CUDA_VISIBLE_DEVICES` as CUDA narrows them -- once per host, which is once per process of
Humanize's that opens it.

A runtime of it is nothing: this machine has no settings, `-e local/<path>` names none, and
`here-default` makes naming none mean this machine.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import threading

from hmz.envbackends import Check, Config, OpenRequest, Resources, Sandbox

__all__ = ["GPU_QUERY", "LocalBackend", "LocalConfig", "gpus_of"]

#: What `nvidia-smi` is asked, one line per GPU: its index, its uuid and its memory in MiB.
GPU_QUERY = (
    "nvidia-smi",
    "--query-gpu=index,uuid,memory.total",
    "--format=csv,noheader,nounits",
)

#: How long `nvidia-smi` is given to say what GPUs there are.
_GPU_WITHIN = 30.0

#: How many fields each line :data:`GPU_QUERY` prints has.
_GPU_FIELDS = 3

#: What this machine has, read once per process.
_had: Resources | None = None
_READING = threading.Lock()


def gpus_of(said: list[str], visible: str | None) -> tuple[int, int]:
    """The GPUs a process sees, from what :data:`GPU_QUERY` printed.

    Args:
      said: Its lines.
      visible: `CUDA_VISIBLE_DEVICES` where it is set, which narrows them the way CUDA does:
        indices and `GPU-` uuid prefixes, comma-separated, read up to the first one that is
        neither; empty for none. None for every GPU there is.

    Returns:
      How many, and the memory of the smallest in bytes (0 with none).
    """
    gpus: list[tuple[int, str, int]] = []
    for line in said:
        fields = [field.strip() for field in line.split(",")]
        if len(fields) < _GPU_FIELDS or not fields[0].isdigit():
            continue
        mib = int(fields[2]) if fields[2].isdigit() else 0
        gpus.append((int(fields[0]), fields[1], mib * 1024 * 1024))
    if visible is not None:
        chosen: list[tuple[int, str, int]] = []
        for token in (one.strip() for one in visible.split(",")):
            if token.isdigit():
                found = [gpu for gpu in gpus if gpu[0] == int(token)]
            elif token.startswith("GPU-"):
                found = [gpu for gpu in gpus if gpu[1].startswith(token)]
            else:
                break
            if not found:
                break
            if found[0] not in chosen:
                chosen.append(found[0])
        gpus = chosen
    return len(gpus), min((gpu[2] for gpu in gpus), default=0)


def _gpus() -> tuple[int, int]:
    """What `nvidia-smi` says, narrowed by `CUDA_VISIBLE_DEVICES`; none where it is not."""
    if shutil.which(GPU_QUERY[0]) is None:
        return 0, 0
    try:
        said = subprocess.run(
            GPU_QUERY,
            capture_output=True,
            text=True,
            timeout=_GPU_WITHIN,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return 0, 0
    if said.returncode:
        return 0, 0
    return gpus_of(said.stdout.splitlines(), os.environ.get("CUDA_VISIBLE_DEVICES"))


def _this_machine() -> Resources:
    """What this machine has, read the first time it is asked; blocks as `nvidia-smi` does."""
    global _had  # noqa: PLW0603 -- one machine, read once per process
    with _READING:
        if _had is None:
            import psutil

            try:
                cpus = len(os.sched_getaffinity(0))
            except (AttributeError, OSError):
                cpus = os.cpu_count() or 1
            count, least = _gpus()
            _had = Resources(
                cpu_count=max(cpus, 1),
                memory=int(psutil.virtual_memory().total),
                gpu_count=count,
                gpu_memory=least,
            )
        return _had


class LocalConfig(Config):
    """This machine's settings, of which there are none."""


class LocalBackend:
    """This machine, opened as itself."""

    config = LocalConfig

    async def open(self, config: LocalConfig, req: OpenRequest) -> Sandbox:
        """This machine, working in the directory the role was given, as it was given.

        Given the whole machine, whatever the role asked; left running on close, since
        nothing was brought up.
        """
        del config
        return Sandbox(
            handle=req.name,
            target="local",
            workdir=req.workdir,
            resources=await asyncio.to_thread(_this_machine),
            managed=False,
        )

    async def close(self, sandbox: Sandbox) -> None:
        """Nothing: this machine was not brought up, and is not taken down."""
        del sandbox

    async def check(self, config: LocalConfig) -> Check:
        """Usable, always: this machine is the one asking."""
        del config
        return Check(ok=True, message="this machine")
