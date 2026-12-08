"""This machine, as an env backend: what `-e local/<path>` and a run's own workspace are on.

The smallest backend there is, and the one every run opens -- its workspace, what fills a
`LocalEnv` role nobody passed, is a machine of it -- so it is written as any other is, and goes
through the same path: found as a package, run in a host process of its own, its machine a
`BackendMachine` of Humanize's.

There is nothing to bring up. :meth:`LocalBackend.open` answers this machine, as the target
`local`: Humanize then does everything there itself, directly -- commands as its own
subprocesses inheriting its environment, files read and written by its own process, holds on
temporary copies by `flock`, its state directory its own -- and puts an agent working there on
this machine too, through no coganchor anchor. Nor does it say what the machine has: left
unsaid, that is found where it is asked, as Humanize finds it of this machine -- CPUs and
memory from the kernel, and GPUs from `nvidia-smi` narrowed by `CUDA_VISIBLE_DEVICES`, once
per process and only once somebody asks about GPUs.

A runtime of it is nothing: this machine has no settings, `-e local/<path>` names none, and
`here-default` makes naming none mean this machine.
"""

from __future__ import annotations

from hmz.envbackends import Check, Config, OpenRequest, Sandbox

__all__ = ["LocalBackend", "LocalConfig"]


class LocalConfig(Config):
    """This machine's settings, of which there are none."""


class LocalBackend:
    """This machine, opened as itself."""

    config = LocalConfig

    async def open(self, config: LocalConfig, req: OpenRequest) -> Sandbox:
        """This machine, working in the directory the role was given, as it was given.

        Left running on close, since nothing was brought up; what it has is left unsaid, to
        be found as it is asked for.
        """
        del config
        return Sandbox(
            handle=req.name, target="local", workdir=req.workdir, managed=False
        )

    async def close(self, sandbox: Sandbox) -> None:
        """Nothing: this machine was not brought up, and is not taken down."""
        del sandbox

    async def check(self, config: LocalConfig) -> Check:
        """Usable, always: this machine is the one asking."""
        del config
        return Check(ok=True, message="this machine")
