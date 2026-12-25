"""This machine's daemon as :func:`hmz.reach.local.start` starts it, or one flow runner.

Run as `python -Pm hmz.daemon.detached <telling> daemon`, `telling` the descriptor to say it is
listening on; or, as the daemon starts one, as `... runner <workspace> <slot> <telling>`, which
takes the record of that workspace and slot, says on `telling` that it runs, and dials the
daemon's socket (:mod:`hmz.daemon.carrying`). Either forks once more first, so that it leads no
session and is nobody's child. Never imported: it is a process's first frame.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import sys
import threading
import time

#: How long a host process that is done is given to finish backing its epics up before it
#: goes: within what a stop waits for it, so that a stop is never taken for one that failed.
BACKING = 15.0


def _hosts_in(workspace: str, slot: str) -> None:
    """The runs of a workspace, or of one slot of it, hosted in the process that holds them.

    Args:
      workspace: The workspace.
      slot: Which of the workspace's hosts.
    """
    from hmz.daemon.carrying import Printed, keeps, serves
    from hmz.runtime import Holding, Host

    os.chdir(workspace)
    with contextlib.suppress(OSError, ValueError):
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    # Named, not wherever the process stands: a workspace removed under its host is still
    # the one it holds, and a directory that has gone has no name to ask for.
    hmz = Holding(workspace)
    # If it has been answered yes, and never otherwise: nobody is here to ask.
    hmz.reports()
    held = Host(hmz, slot)
    # What a CLI a run starts writes straight to a descriptor goes into that run's epic, and
    # what is printed in Python is said to every frontend. Only now, with something reading
    # the pipe: a failure before this goes into the daemon's log as it is.
    reading, writing = os.pipe()
    threading.Thread(
        target=keeps, args=(reading, held), daemon=True, name="humanize-kept"
    ).start()
    for fd in (1, 2):
        os.dup2(writing, fd)
    os.close(writing)
    sys.stdout = sys.stderr = Printed(held)

    # Closed off the signal's frame -- closing waits on threads that frame may be holding up --
    # by a thread started here: one started from the frame could fail into what it interrupted.
    told = threading.Event()
    terminated: list[bool] = []

    def closes(_signal: int, _frame: object) -> None:
        # Written down before the event is set: a terminate handled while it is being set,
        # inside its lock and on this thread, finds it said rather than setting it again.
        if not terminated:
            terminated.append(True)
            told.set()

    def closing() -> None:
        told.wait()
        held.close()

    threading.Thread(target=closing, daemon=True, name="humanize-closing").start()
    with contextlib.suppress(OSError, ValueError):
        signal.signal(signal.SIGTERM, closes)
    serves(held, workspace, slot=slot)
    # A backup of the last epic still going is let finish, for so long: nothing waits on it.
    hmz.backups.wait(BACKING)


def _reaches_coganchor_as(kind: str) -> None:
    """Says what this process is to this machine's `coganchor controller`.

    The controller is started as this process first needs it, and is left running as this
    process goes: the runners it serves outlive the daemon. A runner says it is a `worker`,
    which is what the controller calls one.
    """
    from hmz.coganchor import controller

    controller.acting_as("worker" if kind == "runner" else "daemon")


def _records(record: str, said: dict[str, object], *, must: bool = False) -> None:
    """Writes a runner's record whole, as `protocol/daemon/schemas/runner-record.schema.json` says.

    Args:
      record: Where.
      said: What.
      must: Whether one that cannot be written raises: as a runner starts, which takes no
        work its record cannot say it holds.
    """
    from pathlib import Path

    from hmz.daemon._internal.atomic import writes

    try:
        writes(Path(record), json.dumps(said) + "\n", mode=0o600)
    except OSError:
        if must:
            raise


def _runs(workspace: str, slot: str, telling: int) -> None:
    """A flow runner, from the line it was started with, until it goes.

    It holds the lock of its record for as long as it runs, which is what says it runs; one
    that finds another holding it says so and goes, that one being the runner. Its record says
    `ended`, and its status, as it goes; one that dies says nothing, which the daemon reads as
    its having died.
    """
    from hmz.daemon._internal import where

    status = 0
    record = ""
    said: dict[str, object] = {}
    try:
        with contextlib.suppress(OSError, ValueError):
            signal.signal(signal.SIGHUP, signal.SIG_IGN)
        where.hosts(where.at())
        record = str(where.hosted(where.at(), workspace, slot))
        # Never handed down: a CLI it starts that outlived it must not hold its record.
        if where.holding(where.hosted(where.at(), workspace, slot)) is None:
            pid = where.recorded(where.hosted(where.at(), workspace, slot)).get("pid")
            os.write(telling, f"{record} is held by pid {pid or '?'}\n".encode())
            record = ""
            return
        from hmz.daemon._internal.places import data

        said = {
            "pid": os.getpid(),
            "started": time.time(),
            "workspace": workspace,
            "slot": slot,
            "data": str(data()),
            "state": "running",
            "status": None,
        }
        _records(record, said, must=True)
        os.write(telling, f"running {os.getpid()}\n".encode())
        os.close(telling)
        telling = -1
        _reaches_coganchor_as("runner")
        _hosts_in(workspace, slot)
    except BaseException as why:  # noqa: BLE001 -- the last frame of a process nobody reads
        status = 1
        if telling >= 0:
            with contextlib.suppress(OSError):
                os.write(telling, f"the runner could not start: {why}\n".encode())
        from hmz.daemon.carrying import logged

        logged("these runs could not be held apart from the daemon")
    finally:
        if record and said:
            _records(record, {**said, "state": "ended", "status": status})
        with contextlib.suppress(Exception):
            sys.stdout.flush()
            sys.stderr.flush()
        os._exit(status)  # nothing of this process is anybody's to unwind


def _main(argv: list[str]) -> None:
    """The process, from the line it was started with, until it goes."""
    from hmz.daemon.detaching import path_kept_absolute

    # Before anything is looked up by name: a runner goes on to stand in its workspace.
    path_kept_absolute()
    # Started leading a session of its own; a fork of it -- while it has no thread but this
    # one -- leads none, and so can never take a controlling terminal again.
    if os.fork() != 0:
        os._exit(0)
    if argv[0] == "runner":
        # The leader of a process group of its own, which every CLI it starts is in: what
        # the daemon signals to end it by force.
        with contextlib.suppress(OSError):
            os.setpgid(0, 0)
        _runs(argv[1], argv[2], int(argv[3]))
    telling = int(argv[0])
    # The daemon's log, kept to put back where a host's failure is written down.
    log = os.dup(2)
    status = 0
    terminated: list[int] = []

    def terminates(signum: int, _frame: object) -> None:
        # Written down, for the daemon to stop at its next tick and let go of what it holds;
        # never raised, which would land wherever this thread stood.
        if not terminated:
            terminated.append(signum)

    try:
        # A hangup cannot reach a process with no controlling terminal, and this one has
        # none; refusing it as well costs nothing and says what is meant.
        with contextlib.suppress(OSError, ValueError):
            signal.signal(signal.SIGHUP, signal.SIG_IGN)
            # A terminate is this process's own to take, whatever the one that started it
            # made of one -- ignored, or its own way out.
            signal.signal(signal.SIGTERM, terminates)
        from hmz.daemon import routing

        _reaches_coganchor_as("daemon")

        # The daemon is this machine's, not of the directory whoever started it stood in: it
        # outlives that one, and a CLI it asks cannot start in one that has gone.
        for there in (os.path.expanduser("~"), os.sep):  # noqa: PTH111 -- never raises
            with contextlib.suppress(OSError):
                os.chdir(there)
                break
        if not terminated:
            routing.serves(telling, stopped=terminated)
    except BaseException as why:  # noqa: BLE001 -- the last frame of a process nobody reads
        status = 1
        # Said back down the pipe as well as written down: whoever asked is still waiting,
        # and `could not be held` on its own is a line nobody can act on.
        with contextlib.suppress(OSError):
            os.write(telling, f"the run could not be held: {why}\n".encode())
            os.close(telling)
        from hmz.daemon.carrying import logged

        with contextlib.suppress(OSError):
            os.dup2(log, 1)
            os.dup2(log, 2)
        logged("these runs could not be held apart from the terminal")
    finally:
        with contextlib.suppress(Exception):
            sys.stdout.flush()
            sys.stderr.flush()
        os._exit(status)  # nothing of this process is anybody's to unwind


if __name__ == "__main__":
    from hmz.daemon._internal import memory

    memory.withheld()
    _main(sys.argv[1:])
