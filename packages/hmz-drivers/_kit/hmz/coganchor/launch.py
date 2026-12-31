"""A process of a turn: a program, and what coganchor holds it under while it runs.

What a turn is spawned as used to be one command line with `coganchor` in front of it. It is
now the program and, beside it, what the controller (:mod:`hmz.coganchor.controller`) is asked
to hold it under -- a cog that anchors it, the paths a provider answers, the fence around it.
:class:`Launch` carries both, and is still the program's own argv wherever it is read as a
list, so that a failure names the program the turn was, not the machinery around it.

Started with :func:`popen`, :func:`run` or :func:`carried`: a launch that asks coganchor for
nothing is the plain process it always was, and one that asks for something is a turn of the
controller's, read and written as a `Popen` (:class:`Carried`).
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import queue
import select
import signal
import subprocess
import sys
import threading
from concurrent.futures import Future
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
    from typing import IO

    from hmz.coganchor.controller import Turn
    from hmz.coganchor.fence import Fence
    from hmz.coganchor.holding import Holding
    from hmz.coganchor.owned import Start

__all__ = [
    "Carried",
    "Launch",
    "carried",
    "popen",
    "run",
    "signalled",
    "spawnable",
]


class Launch(list[str]):
    """A program and its arguments, with what coganchor holds it under.

    A list of the program's own argv, so that everything reading a command as one -- a failure
    naming what failed, a check of which CLI it is -- reads the program.

    Attributes:
      cog: The cog that anchors it, keyed as `coganchor cog`'s options without the leading
        `--`; None for a program run on this machine with no cog.
      cred: The paths answered for it, as `{"map": [[FROM, TO], ...], "keep": [...]}`;
        None for none.
      fence: The fence it is held to, as `{"policy": <fence>, "sandbox": <backend>}`, the
        backend there only where this machine's settings, or the launch itself, name one;
        None for none.
      callbacks: Where the callbacks of a program under it are answered, as the controller's
        `turns.start` takes them: `{"callbacks": <handle>, "clis": [...], "preload": <var>}`;
        None for a program that makes none.
      holding: What holds its process to its agent's fence, as the agent decided it and its
        turn says it went up (:mod:`hmz.coganchor.holding`); None for a launch no agent
        built. Not `held`, which says whether the controller runs it.
      owned: What the owner of this process starts it with, which has it start its programs
        (:mod:`hmz.coganchor.owned`); None for a launch this process starts, itself or through
        the controller. Nothing else is said of one the owner starts: it knows the rest.
    """

    cog: dict[str, Any] | None
    cred: dict[str, list[list[str]]] | None
    fence: dict[str, Any] | None
    callbacks: dict[str, Any] | None
    holding: Holding | None
    owned: Start | None

    def __init__(
        self,
        argv: Iterable[str] = (),
        *,
        cog: Mapping[str, Any] | None = None,
        cred: Mapping[str, list[list[str]]] | None = None,
        fence: Mapping[str, Any] | None = None,
        callbacks: Mapping[str, Any] | None = None,
        holding: Holding | None = None,
        owned: Start | None = None,
    ) -> None:
        super().__init__(argv)
        self.cog = dict(cog) if cog is not None else None
        self.cred = dict(cred) if cred is not None else None
        self.fence = dict(fence) if fence is not None else None
        self.callbacks = dict(callbacks) if callbacks is not None else None
        self.holding = holding
        self.owned = owned

    @classmethod
    def of(cls, argv: Iterable[str]) -> Launch:
        """`argv` as a launch, keeping what it is held under where it is one already."""
        if isinstance(argv, Launch):
            return argv
        return cls(argv)

    @property
    def held(self) -> bool:
        """Whether coganchor holds it under anything, and so whether the controller runs it."""
        return (
            self.cog is not None
            or self.cred is not None
            or self.fence is not None
            or self.callbacks is not None
        )

    def fenced(self, fence: Fence, *, sandbox: str = "") -> Launch:
        """This launch, held inside `fence` as well, by `sandbox` or else the settings' backend.

        Args:
          fence: The fence.
          sandbox: The backend it is put up with, `landlock` or `bwrap`; "" for the one this
            machine's settings choose (:func:`hmz.coganchor.fence.chosen`).
        """
        from hmz.coganchor.fence import AUTO, chosen

        backend = sandbox or chosen()
        wrap: dict[str, Any] = {"policy": json.loads(fence.dumps())}
        if backend != AUTO:
            wrap["sandbox"] = backend
        return Launch(
            self,
            cog=self.cog,
            cred=self.cred,
            fence=wrap,
            callbacks=self.callbacks,
            holding=self.holding,
            owned=self.owned,
        )

    def calling(self, callbacks: Mapping[str, Any] | None) -> Launch:
        """This launch, its callbacks answered where `callbacks` says, or by none."""
        return Launch(
            self,
            cog=self.cog,
            cred=self.cred,
            fence=self.fence,
            callbacks=callbacks,
            holding=self.holding,
            owned=self.owned,
        )

    def spec(self) -> dict[str, Any]:
        """What the controller's `turns.start` is asked, less where and with what."""
        return {
            "cog": self.cog,
            "argv": list(self),
            "cred": self.cred,
            "fence": self.fence,
            "callbacks": self.callbacks,
        }

    def __repr__(self) -> str:
        return (
            f"Launch({list(self)!r}, cog={self.cog!r}, cred={self.cred!r}, "
            f"fence={self.fence!r}, callbacks={self.callbacks!r})"
        )


def spawnable(argv: Sequence[str]) -> list[str]:
    """A command a program outside Humanize can spawn, for a launch the controller runs.

    For what spawns its own process from a command line -- an SDK handed one, say -- rather
    than taking a process from here: a held launch becomes this interpreter running
    :func:`carried` on it, which is the turn with the spawned process's own streams.

    Args:
      argv: The launch, or a plain command.

    Returns:
      The command: `argv` itself where coganchor holds it under nothing. A cog's secret is
      named by the file it is kept in (:func:`hmz.coganchor.argv.kept`). For a launch an
      agent built, the spawned process reports what its turn says of its fence into a file
      its holding made and reads (:meth:`~hmz.coganchor.holding.Holding.reporting`).
    """
    launch = Launch.of(argv)
    if _owned(launch) is not None:
        raise ValueError(
            "its owner starts this program: give what spawns it `relayed` in its place"
        )
    if not launch.held:
        return list(launch)
    spec = launch.spec()
    if launch.holding is not None:
        spec["report"] = launch.holding.reporting()
    if spec["cog"] is not None and spec["cog"].get("token") is not None:
        from hmz.coganchor.argv import kept

        # By the file it is kept in, never by itself: a command line is in every user's `ps`.
        cog = dict(spec["cog"])
        cog["token-file"] = kept(cog.pop("token"))
        spec["cog"] = cog
    # The controller this process reaches, whatever the spawned process's environment says:
    # an SDK may hand it another `TMPDIR`, or none.
    from hmz.coganchor._internal.places import machine

    spec["machine"] = str(machine())
    # `-E`: what holds an agent imports nothing from where a variable of the user's has Python
    # look, which may be the workspace. The agent itself is started with them as they are.
    return [sys.executable, "-EPm", "hmz.coganchor.launch", json.dumps(spec)]


def popen(
    argv: Sequence[str],
    *,
    stdin: int | IO[Any] | None = None,
    stdout: int | IO[Any] | None = None,
    stderr: int | IO[Any] | None = None,
    encoding: str | None = None,
    errors: str | None = None,
    bufsize: int = -1,
    env: Mapping[str, str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
    start_new_session: bool = False,
) -> subprocess.Popen[Any]:
    """Starts a launch, as `subprocess.Popen` starts a command.

    Args:
      argv: The launch, or a plain command.
      stdin: As `Popen` takes it. Held, only `PIPE` and `DEVNULL` -- or None, read as `DEVNULL`.
      stdout: As `Popen` takes it. Held, only `PIPE`.
      stderr: As `Popen` takes it. Held, only `PIPE` and `STDOUT`.
      encoding: As `Popen` takes it.
      errors: As `Popen` takes it.
      bufsize: As `Popen` takes it; 1 reads and writes a line at a time.
      env: As `Popen` takes it.
      cwd: As `Popen` takes it.
      start_new_session: As `Popen` takes it, for a plain command: a held one is the
        controller's to put in a session of its own.

    Returns:
      The process, a :class:`Carried` for a launch the controller runs.

    Raises:
      OSError: Where it could not be started, as `Popen` raises it: the controller's refusal
        too (:func:`_refused`), and the owner's.
    """
    launch = Launch.of(argv)
    if (start := _owned(launch)) is not None:
        return start.owner.starts(
            start,
            launch,
            env=env,
            cwd=cwd,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            encoding=encoding,
            errors=errors,
            lines=bufsize == 1,
        )
    if not launch.held:
        from hmz.coganchor.machines.asking import ends_with_us

        # Found here: what runs between the fork and the program is no place to look.
        ends = ends_with_us()

        def starts() -> subprocess.Popen[Any]:
            return subprocess.Popen(
                list(launch),
                stdin=stdin,
                stdout=stdout,
                stderr=stderr,
                encoding=encoding,
                errors=errors,
                bufsize=bufsize,
                env=env,
                cwd=cwd,
                start_new_session=start_new_session,
                preexec_fn=ends,  # noqa: PLW1509 -- one system call, found before the fork
            )

        return starts() if ends is None else _kept_by_a_thread(starts)
    turn = _started(launch, env, cwd)
    return Carried(
        turn,
        list(launch),
        stdin=stdin,
        merged=stderr == subprocess.STDOUT,
        encoding=encoding,
        errors=errors,
        lines=bufsize == 1,
    )


def _owned(launch: Launch) -> Start | None:
    """What the owner of this process starts a launch with, or None where it starts none."""
    if launch.owned is not None:
        return launch.owned
    from hmz.coganchor.owned import unsessioned

    start = unsessioned()
    if start is not None and launch.held:
        raise ValueError(
            "a program that the owner starts for no session is held to nothing, and this one "
            "is to be held"
        )
    return start


def _kept_by_a_thread(
    starts: Callable[[], subprocess.Popen[Any]],
) -> subprocess.Popen[Any]:
    """Starts a process on a thread of its own, which lasts until the process has ended.

    Which the process ends with (:func:`~hmz.coganchor.machines.asking.ends_with_us`): the
    thread asking may be a turn's, whose CLI is held open for the turns after it.
    """
    started: Future[subprocess.Popen[Any]] = Future()

    def keeps() -> None:
        try:
            process = starts()
        except BaseException as why:  # noqa: BLE001 -- raised where it was asked for
            started.set_exception(why)
            return
        started.set_result(process)
        # Left for whoever holds it to reap, who may have by now.
        with contextlib.suppress(ChildProcessError):
            os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT)

    threading.Thread(target=keeps, name="hmz-launch", daemon=True).start()
    return started.result()


def run(
    argv: Sequence[str],
    *,
    input: str | bytes | None = None,  # noqa: A002 -- as `subprocess.run` names it
    capture_output: bool = False,
    text: bool | None = None,
    encoding: str | None = None,
    errors: str | None = None,
    env: Mapping[str, str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
    timeout: float | None = None,
    stdin: int | None = None,
    check: bool = False,
) -> subprocess.CompletedProcess[Any]:
    """Runs a launch to its end, as `subprocess.run` runs a command.

    A held launch is the controller's `procs.run`, and one the owner starts its `process.run`,
    whose streams are always captured; any other is `subprocess.run` itself.

    Returns:
      What it exited with, and what it wrote.

    Raises:
      OSError: Where it cannot be started -- the controller refusing a held one among them.
      subprocess.TimeoutExpired: Past `timeout`.
      subprocess.CalledProcessError: Where `check` is set and it exits other than 0.
    """
    launch = Launch.of(argv)
    start = _owned(launch)
    if start is None and not launch.held:
        return subprocess.run(
            list(launch),
            input=input,
            capture_output=capture_output,
            text=text,
            encoding=encoding,
            errors=errors,
            env=env,
            cwd=cwd,
            timeout=timeout,
            stdin=stdin,
            check=check,
        )
    texted = bool(text or encoding or errors)
    fed = input.encode(encoding or "utf-8") if isinstance(input, str) else input
    if start is not None:
        said = start.owner.runs(
            start, launch, input=fed, env=env, cwd=cwd, timeout=timeout
        )
        out, err, code = said.stdout, said.stderr, said.returncode
    elif launch.cog is not None or launch.callbacks is not None:
        # Anchored, or calling back: a turn like any other, as only a turn has either.
        started = popen(
            launch,
            stdin=subprocess.PIPE if fed is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=cwd,
        )
        out, err = started.communicate(fed, timeout)
        code = started.returncode
    else:
        from hmz.coganchor import controller

        # Refused by the controller, as a command `subprocess.run` cannot start: an `OSError`
        # (:func:`_refused`), never the controller's protocol.
        with _refused():
            done = controller.shared().procs_run(
                list(launch),
                cred=launch.cred,
                fence=launch.fence,
                cwd=os.fspath(cwd) if cwd is not None else str(Path.cwd()),
                env=dict(env) if env is not None else dict(os.environ),
                input=fed,
                timeout=timeout,
            )
        out, err, code = done.stdout, done.stderr, done.returncode
    out, err = out or b"", err or b""
    if texted:
        out = out.decode(encoding or "utf-8", errors or "strict")
        err = err.decode(encoding or "utf-8", errors or "strict")
        if start is not None:
            # As `subprocess.run` reads text.
            out, err = (
                one.replace("\r\n", "\n").replace("\r", "\n") for one in (out, err)
            )
    ran = subprocess.CompletedProcess(list(launch), code, out, err)
    if check:
        ran.check_returncode()
    return ran


def carried(
    argv: Sequence[str],
    *,
    input: bytes | None = None,  # noqa: A002 -- as `subprocess.run` names it
    env: Mapping[str, str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
    report: Mapping[str, Any] | None = None,
) -> int:
    """Runs a launch with this process's own three streams, and waits for it.

    A signal aimed at this process is aimed at the turn: whatever asked for it -- a flow taking
    a session down, a service manager -- asked for the agent to stop, and coganchor is what
    stops it, bringing back what it has to on the way. So it is passed on rather than acted on,
    from the main thread, which is the one a handler can be put up on. `SIGINT` is the
    exception, and is ignored: a ctrl-c at a terminal already reaches the whole group of a
    plain process, and a held one is told it here.

    Args:
      argv: The launch, or a plain command.
      input: What its standard input reads in place of this process's own, then its end.
      env: Its whole environment, or None for this process's own.
      cwd: Where it starts, or None for here.
      report: The file to write what a held one's turn says of its fence into, as the
        process that spawned this one made it (:func:`spawnable`): the backend of its start,
        then each fence put up for it elsewhere, each a line written before anything it wrote
        after it is passed on (:class:`~hmz.coganchor.holding.Reporter`).

    Returns:
      Its exit status, or 128 plus the signal that ended it.
    """
    launch = Launch.of(argv)
    started: subprocess.Popen[Any]
    pumps: list[threading.Thread] = []
    done = threading.Event()
    told = None
    if not launch.held:
        started = subprocess.Popen(
            list(launch),
            stdin=subprocess.PIPE if input is not None else None,
            env=env,
            cwd=cwd,
        )
        if input is not None and started.stdin is not None:
            with contextlib.suppress(OSError):
                started.stdin.write(input)
            with contextlib.suppress(OSError):
                started.stdin.close()
    else:
        turn = _started(launch, env, cwd)
        if report is not None:
            from hmz.coganchor.holding import Reporter

            told = Reporter.into(report, turn)
        started = Carried(turn, list(launch), stdin=subprocess.PIPE)
        pumps, done = _pumped(started, input, told)
    was: dict[int, Any] = {}

    def passed(signum: int, _frame: object) -> None:
        with contextlib.suppress(OSError):
            started.send_signal(signum)

    if threading.current_thread() is threading.main_thread():
        for signum, then in (
            (signal.SIGINT, passed if launch.held else signal.SIG_IGN),
            (signal.SIGTERM, passed),
            (signal.SIGQUIT, passed),
            (signal.SIGHUP, passed),
        ):
            with contextlib.suppress(OSError, ValueError):
                was[signum] = signal.signal(signum, then)
    try:
        status = started.wait()
    finally:
        for signum, before in was.items():
            with contextlib.suppress(OSError, ValueError):
                signal.signal(signum, signal.SIG_DFL if before is None else before)
    done.set()
    for pump in pumps:
        pump.join(timeout=_DRAINING)
    if told is not None:
        told()
        told.close()
    return _SIGNALLED - status if status < 0 else status


def signalled(proc: subprocess.Popen[Any], sig: int) -> None:
    """Signals a process and the session it leads, which for a held one the controller does.

    Raises:
      ProcessLookupError: Where a plain process's group is already gone.
      PermissionError: Where macOS says so of a group already gone.
    """
    if isinstance(proc, Carried):
        # A controller that has gone has taken its turns with it.
        with contextlib.suppress(OSError):
            proc.signals(sig)
        return
    os.killpg(proc.pid, sig)


#: What a status has added to it to say a signal ended the command, as every shell reports it.
_SIGNALLED = 128

#: How long what a turn wrote is given to reach this process's streams once it has exited.
_DRAINING = 5.0

#: The pid a turn whose process is not this machine's to name is said to have: one no system
#: hands out, so that whatever asks the system about it hears there is no such process.
NOWHERE = 2**31 - 1


class Carried(subprocess.Popen[Any]):
    """A turn of the controller's, read and written as a `Popen` is.

    Its streams are the turn's, as text where it was asked for in text. What signals it signals
    the turn, which the controller passes to everything the turn started; where the turn's
    process is not one this machine can name, its `pid` is one nothing is, so that whatever
    asks the system about it hears that there is no such process.
    """

    def __init__(
        self,
        turn: Turn,
        args: list[str],
        *,
        stdin: int | IO[Any] | None = None,
        merged: bool = False,
        encoding: str | None = None,
        errors: str | None = None,
        lines: bool = False,
    ) -> None:
        # Not `Popen.__init__`, which would start a process.
        self._turn = turn
        self._dressed(args, turn.pid or NOWHERE, encoding=encoding, errors=errors)
        self.stdin = self._texted(turn.stdin, writing=True, lines=lines)
        if stdin != subprocess.PIPE:
            # Nothing to say to it: its standard input ends as it starts, as `/dev/null` would.
            with contextlib.suppress(OSError, ValueError):
                turn.stdin.close()
            self.stdin = None
        if merged and turn.stderr is not None and turn.stdout is not None:
            # One stream of both, in the order they were said, as `stderr=STDOUT` is.
            self.stdout = self._texted(
                cast("IO[bytes]", io.BufferedReader(_Merged(turn.stdout, turn.stderr)))
            )
        else:
            self.stdout = self._texted(turn.stdout)
        self.stderr = None if merged else self._texted(turn.stderr)

    def _dressed(
        self, args: list[str], pid: int, *, encoding: str | None, errors: str | None
    ) -> None:
        """Sets what the rest of `Popen` reads, which has started nothing."""
        self.args = args
        self.pid = pid
        self.returncode = None
        self._child_created = False
        self.text_mode = encoding is not None or errors is not None
        self.encoding = encoding
        self.errors = errors
        self._closed_child_pipe_fds = True
        self._waitpid_lock = threading.Lock()
        self._input = None
        self._communication_started = False
        self.universal_newlines = self.text_mode

    def _texted(
        self, stream: Any, *, writing: bool = False, lines: bool = False
    ) -> Any:
        """One of its streams, as text where it was asked for in text."""
        if stream is None or not self.text_mode:
            return stream
        return io.TextIOWrapper(
            stream,
            encoding=self.encoding or "utf-8",
            errors=self.errors or "strict",
            line_buffering=lines and writing,
            write_through=writing,
        )

    @property
    def local(self) -> bool:
        """Whether its process is one this machine can name, and so ask the system about."""
        return self.pid != NOWHERE

    def poll(self) -> int | None:
        if self.returncode is None:
            self.returncode = self._turn.poll()
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        if self.returncode is None:
            self.returncode = self._turn.wait(timeout)
        return self.returncode

    def send_signal(self, sig: int) -> None:
        if self.poll() is None:
            with _refused():
                self._turn.send_signal(sig)

    def terminate(self) -> None:
        self.send_signal(signal.SIGTERM)

    def kill(self) -> None:
        self.send_signal(signal.SIGKILL)

    def signals(self, sig: int) -> None:
        """Signals it and everything it started."""
        self.send_signal(sig)

    def communicate(
        self,
        input: Any = None,  # noqa: A002 -- as `Popen` names it
        timeout: float | None = None,
    ) -> tuple[Any, Any]:
        said: dict[str, list[Any]] = {}

        def read(name: str, stream: IO[Any] | None) -> None:
            if stream is None:
                return
            said[name] = []
            with contextlib.suppress(OSError, ValueError):
                reading = getattr(stream, "read1", None) or stream.read
                while chunk := reading(65536):
                    said[name].append(chunk)
            # Read to its end, and so done with, as `Popen.communicate` leaves its pipes.
            with contextlib.suppress(OSError, ValueError):
                stream.close()

        def whole(name: str) -> Any:
            if name not in said:
                return None
            return ("" if self.text_mode else b"").join(said[name])

        readers = [
            threading.Thread(target=read, args=(name, stream), daemon=True)
            for name, stream in (("out", self.stdout), ("err", self.stderr))
        ]
        for reader in readers:
            reader.start()
        _, wrong = feeds(self.stdin, input)
        try:
            self.wait(timeout)
        except subprocess.TimeoutExpired:
            # Taken down, and what it had said by then said with it, as `subprocess.run` does.
            self.kill()
            for reader in readers:
                reader.join(_DRAINING)
            if wrong:
                raise wrong[0] from None
            raise subprocess.TimeoutExpired(
                self.args, timeout or 0.0, whole("out"), whole("err")
            ) from None
        for reader in readers:
            reader.join(timeout)
        if wrong:
            raise wrong[0]
        return whole("out"), whole("err")

    def __del__(self) -> None:
        return


class _Merged(io.RawIOBase):
    """A turn's two output streams read as one, chunk by chunk in the order they arrive."""

    def __init__(self, *streams: IO[bytes]) -> None:
        self._chunks: queue.SimpleQueue[bytes] = queue.SimpleQueue()
        self._open = len(streams)
        self._held = b""
        for stream in streams:
            threading.Thread(target=self._pump, args=(stream,), daemon=True).start()

    def _pump(self, stream: IO[bytes]) -> None:
        with contextlib.suppress(OSError, ValueError):
            reading = getattr(stream, "read1", None) or stream.read
            while chunk := reading(65536):
                self._chunks.put(chunk)
        with contextlib.suppress(OSError, ValueError):
            stream.close()
        self._chunks.put(b"")

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        while not self._held and self._open:
            self._held = self._chunks.get()
            if not self._held:
                self._open -= 1
        taken, self._held = self._held[: len(buffer)], self._held[len(buffer) :]
        buffer[: len(taken)] = taken
        return len(taken)


def _started(
    launch: Launch, env: Mapping[str, str] | None, cwd: str | os.PathLike[str] | None
) -> Turn:
    """Asks the controller for a held launch, in this process's environment where none is said.

    The controller is a process of its own, whose environment is not this one's: what a turn
    inherits is said to it in full. The launch's holding hears the turn, whose answers say
    what fence went up for it.
    """
    from hmz.coganchor import controller

    # A turn with no cog to anchor it is a program of the controller's own machine, under
    # the cred or the fence it is held to.
    with _refused():
        turn = controller.shared().start_turn(
            launch.cog,
            list(launch),
            cred=launch.cred,
            fence=launch.fence,
            callbacks=launch.callbacks,
            env=dict(env) if env is not None else dict(os.environ),
            cwd=os.fspath(cwd)
            if cwd is not None
            else (None if launch.cog else str(Path.cwd())),
        )
    if launch.holding is not None:
        launch.holding.started(turn)
    return turn


@contextlib.contextmanager
def _refused() -> Generator[None]:
    """The controller's refusal of what a launch is asked, raised as a process's own failure.

    An `OSError`, as `Popen` raises one: whoever starts or signals a launch handles it as it
    handles a command's, and none of the controller's protocol reaches it.
    """
    from hmz.coganchor._internal.rpc import RpcError

    try:
        yield
    except RpcError as error:
        raise OSError(error.message) from error


def feeds(stdin: IO[Any] | None, text: Any) -> tuple[threading.Thread, list[Exception]]:
    """Writes a turn all it is to read, then its end, on a thread of its own.

    A write waits until the turn's program took it, which one that is timed, read, or sent a
    signal meanwhile may never do; it is let go of as that program ends.

    Args:
      stdin: The turn's standard input, or None where it has none.
      text: All that is written there.

    Returns:
      The thread, and what the write could not be made for: nothing where the program merely
      reads no more, which its own exit tells of.
    """
    wrong: list[Exception] = []

    def writes() -> None:
        if stdin is None:
            return
        try:
            if text:
                stdin.write(text)
        except OSError:
            pass
        except Exception as why:  # noqa: BLE001 -- raised by whoever waits for the turn
            wrong.append(why)
        finally:
            with contextlib.suppress(OSError, ValueError):
                stdin.close()

    thread = threading.Thread(target=writes, daemon=True)
    thread.start()
    return thread, wrong


def _pumped(
    started: subprocess.Popen[Any],
    fed: bytes | None,
    told: Callable[[], None] | None = None,
) -> tuple[list[threading.Thread], threading.Event]:
    """Copies this process's three streams to and from a turn, each on a thread of its own.

    Args:
      started: The turn.
      fed: What its standard input reads, then its end; None for this process's own.
      told: Asked before each piece of its output is passed on, so that whatever is to be
        said ahead of that output is.

    Returns:
      The pumps of its output, to wait for once it has exited, and what tells the one of its
      input to stop.
    """
    done = threading.Event()

    def copy(source: IO[bytes] | int | None, sink: IO[bytes] | int | None) -> None:
        with contextlib.suppress(OSError, ValueError):
            while True:
                if isinstance(source, int):
                    # Looked at rather than read until it is ready, so that this process's own
                    # standard input is let go of once the turn is over.
                    while (
                        not done.is_set()
                        and not select.select([source], [], [], 0.2)[0]
                    ):
                        pass
                    if done.is_set():
                        break
                chunk = (
                    os.read(source, 65536)
                    if isinstance(source, int)
                    else cast("Any", source).read1(65536)
                    if source is not None
                    else b""
                )
                if not chunk:
                    break
                if told is not None and sink in (1, 2):
                    told()
                if isinstance(sink, int):
                    os.write(sink, chunk)
                elif sink is not None:
                    sink.write(chunk)
                    sink.flush()
        if sink is not None and not isinstance(sink, int):
            with contextlib.suppress(OSError, ValueError):
                sink.close()

    pumps = [
        threading.Thread(target=copy, args=(started.stdout, 1), daemon=True),
        threading.Thread(target=copy, args=(started.stderr, 2), daemon=True),
    ]
    if fed is not None:
        feeds(started.stdin, fed)
    else:
        # Not waited on: this process's standard input may never end. Let go of once the turn
        # has exited (`done`).
        threading.Thread(target=copy, args=(0, started.stdin), daemon=True).start()
    for pump in pumps:
        pump.start()
    return pumps, done


def main(argv: Sequence[str]) -> int:
    """Runs the launch :func:`spawnable` wrote, with this process's own three streams.

    Args:
      argv: The launch's spec, as JSON, as the only argument.

    Returns:
      The turn's exit status.
    """
    (spec,) = argv
    said = json.loads(spec)
    if isinstance(at := said.get("machine"), str):
        from hmz.coganchor._internal import places

        places._INSTEAD["machine"] = Path(at)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    cog = said.get("cog")
    if cog is not None and "token-file" in cog:
        # Named by the file :func:`spawnable` kept it in; the controller is told the secret
        # itself, over a socket only this user may open.
        cog["token"] = Path(cog.pop("token-file")).read_text()
    launch = Launch(
        said["argv"],
        cog=cog,
        cred=said.get("cred"),
        fence=said.get("fence"),
        callbacks=said.get("callbacks"),
    )
    report = said.get("report")
    return carried(
        launch,
        report=cast("dict[str, Any]", report) if isinstance(report, dict) else None,
    )


if __name__ == "__main__":
    from hmz.coganchor._internal import memory

    memory.withheld()
    sys.exit(main(sys.argv[1:]))
