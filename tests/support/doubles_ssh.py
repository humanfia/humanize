"""A stand-in for `ssh`, and the machine it reaches: this one, under a home of its own.

The `ssh` put first on `PATH` takes what the real one is told -- its options, the destination,
the command -- drops the options and the destination, and runs the command with the account shell in
the other machine's home: its own `HOME`, Humanize's directories, `TMPDIR` and login shell. A port
it is told to forward with `-L` it forwards over TCP, for as long as it runs. A destination with
`unreachable` in it is one it cannot reach, as `ssh` says so. For every session it writes its pid
and what it was told to `ssh.log` beside that home.

The machine has an `hmz` in `~/.local/bin` which is this one, saying whichever version it is
said to be installed at, or none, and a `uv` whose `tool install` installs the version asked,
9.9.9 where none is, or fails as it is told to. What that `hmz` is asked with `hmz update` it
writes down and answers itself, fetching nothing.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from importlib.metadata import version as installed
from pathlib import Path

import pytest

from tests.support import daemons
from tests.support.homes import places

from .doubles_daemon import login_shell

_SSH = """#!{python}
import json, os, socket, subprocess, sys, threading

HOME, PLACES, TMP, SHELL, LOG = {home!r}, {places!r}, {tmp!r}, {shell!r}, {log!r}
TAKES = set("BbcDEeFIiJLlmOopQRSWw")

args, forwards, at = sys.argv[1:], [], 0
dump = False
while at < len(args) and args[at].startswith("-"):
    flag = args[at][1:2]
    if flag == "G":
        dump = True
    if flag in TAKES:
        value = args[at][2:] or args[at + 1]
        at += 1 if args[at][2:] else 2
        if flag == "L":
            forwards.append(value)
    else:
        at += 1
host, command = args[at], " ".join(args[at + 1:])
if dump:
    print("hostname", host)
    print("controlmaster false")
    sys.exit(0)
with open(LOG, "a") as log:
    log.write(json.dumps([os.getpid(), *sys.argv[1:]]) + "\\n")
if "unreachable" in host:
    print(f"ssh: Could not resolve hostname {{host}}: Name or service not known",
          file=sys.stderr)
    sys.exit(255)


def pumps(source, sink):
    try:
        while chunk := source.recv(65536):
            sink.sendall(chunk)
    except OSError:
        pass
    for one in (source, sink):
        try:
            one.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def serves(listening, to):
    while True:
        near, _ = listening.accept()
        try:
            far = socket.create_connection(to)
        except OSError:
            near.close()
            continue
        for there in ((near, far), (far, near)):
            threading.Thread(target=pumps, args=there, daemon=True).start()


for spec in forwards:
    *bind, port, to, to_port = spec.split(":")
    listening = socket.socket()
    listening.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listening.bind((bind[0] if bind else "127.0.0.1", int(port)))
    except OSError as why:
        print(f"bind: {{why}}", file=sys.stderr)
        sys.exit(255)
    listening.listen()
    threading.Thread(
        target=serves, args=(listening, (to, int(to_port))), daemon=True
    ).start()

env = dict(os.environ, HOME=HOME, TMPDIR=TMP, SHELL=SHELL, **PLACES)
# Its machine directory in its own `TMPDIR`, never in the runtime directory of this one.
env.pop("XDG_RUNTIME_DIR", None)
os.chdir(HOME)
if not command:
    threading.Event().wait()
argv = [SHELL, "-c", command]
if not forwards:
    os.execve(argv[0], argv, env)
sys.exit(subprocess.run(argv, env=env).returncode)
"""

_HMZ = """#!/bin/sh
PATH="{path}"
if [ ! -f "$HOME/.hmz-version" ]; then echo "sh: hmz: not found" >&2; exit 127; fi
if [ "$1" = "--version" ]; then echo "hmz $(cat "$HOME/.hmz-version")"; exit 0; fi
if [ -f "$HOME/.hmz-old" ] && [ "$1" = "connector" ]; then
  echo "hmz: error: argument COMMAND: invalid choice: 'connector'" >&2; exit 2
fi
if [ "$1" = "update" ]; then
  echo "$@" >> "$HOME/hmz.log"
  [ -f "$HOME/.update-fails" ] || {{ echo "Fetching hmz-daemon" >&2; exit 0; }}
  cat "$HOME/.update-fails" >&2; exit 1
fi
# What its interface says on stderr is also kept, a stack dumped on SIGABRT among it.
if [ "$1" = "web" ]; then exec {python} -X faulthandler -m hmz "$@" 2>>"$HOME/web.err"; fi
exec {python} -m hmz "$@"
"""

#: What is put before `hmz`, so that it reaches no daemon and says why as the real one does.
_REFUSING = """#!/bin/sh
if [ "$1" = "connector" ] && [ "$2" = "stdio" ] && [ "$3" != "--help" ]; then
  echo "hmz: the daemon cannot be reached: {why}" >&2; exit 1
fi
"""

_UV = r"""#!/bin/sh
echo "$@" >> "$HOME/uv.log"
if [ "$2" = "uninstall" ]; then rm -f "$HOME/.hmz-version"; exit 0; fi
if [ -f "$HOME/.uv-fails" ]; then cat "$HOME/.uv-fails"; exit 2; fi
version=9.9.9
for said; do
  case "$said" in
    hmz==*) version="${said#hmz==}";;
    hmz\[*\]==*) version="${said#*==}";;
  esac
done
echo "Resolved 1 package in 3ms"
printf '%s' "$version" > "$HOME/.hmz-version"
echo "Installed 1 executable: hmz"
"""


@dataclass(frozen=True)
class Host:
    """The machine the stand-in reaches.

    Attributes:
      home: Its `HOME`.
      humanize: What its Humanize's directories are under (`tests.homes.places`).
      tmp: Its `TMPDIR`.
      log: Where each `ssh` run writes its pid and what it was told.
    """

    home: Path
    humanize: Path
    tmp: Path
    log: Path

    def installs(self, version: str | None) -> None:
        """Has its `hmz` say this version, or be missing."""
        held = self.home / ".hmz-version"
        if version is None:
            held.unlink(missing_ok=True)
        else:
            held.write_text(version)

    def predates_daemons(self) -> None:
        """Has its `hmz`, the one there or one installed, know no `hmz daemon`."""
        (self.home / ".hmz-old").touch()

    def cannot_install(self, why: str) -> None:
        """Has its `uv` fail saying `why`, installing nothing."""
        (self.home / ".uv-fails").write_text(why + "\n")

    def cannot_connect(self, why: str) -> None:
        """Has its `hmz daemon connect` fail saying `why`, its version answered as before."""
        at = self.home / ".local" / "bin" / "hmz"
        at.write_text(_REFUSING.format(why=why) + at.read_text())

    def cannot_fetch(self, why: str) -> None:
        """Has its `hmz update --programs` fail saying `why`, fetching nothing."""
        (self.home / ".update-fails").write_text(why + "\n")

    def runs_epics(self) -> None:
        """Has its daemon running, which holds its epics: this process, as one alive."""
        mine = self.tmp / f"hmz-{_UID}"
        mine.mkdir(mode=0o700, exist_ok=True)
        (mine / "daemon.json").write_text(f'{{\n  "pid": {os.getpid()}\n}}\n')

    def installed(self) -> str:
        """What `uv` was asked to install, one line a time."""
        held = self.home / "uv.log"
        return held.read_text() if held.exists() else ""

    def updated(self) -> str:
        """What `hmz update` was asked, one line a time."""
        held = self.home / "hmz.log"
        return held.read_text() if held.exists() else ""

    def pids(self) -> list[int]:
        """Every `ssh` run so far, by pid."""
        if not self.log.exists():
            return []
        return [json.loads(line)[0] for line in self.log.read_text().splitlines()]

    def told(self) -> list[list[str]]:
        """What every `ssh` run so far was told."""
        if not self.log.exists():
            return []
        return [json.loads(line)[1:] for line in self.log.read_text().splitlines()]


def faked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    version: str | None = None,
    *,
    shell: str | None = None,
) -> Host:
    """Puts the stand-in `ssh` first on `PATH`, reaching a machine of its own.

    Args:
      tmp_path: The test's own directory.
      monkeypatch: What puts `PATH` back.
      version: What its `hmz` says it is; this one's by default, so nothing is installed.
      shell: A real account shell to use in place of the isolated stand-in.

    Returns:
      The machine.
    """
    there = tmp_path / "there"
    host = Host(
        there / "home",
        there / "hmz",
        # Short, as a socket's path under it must be.
        Path(tempfile.mkdtemp(prefix="r", dir=os.environ["TMPDIR"])),
        there / "ssh.log",
    )
    (host.home / ".local" / "bin").mkdir(parents=True)
    # Where `uv` puts a program: beside the Python it runs on, and linked to from there.
    tool = host.home / ".local" / "share" / "uv" / "tools" / "hmz" / "bin"
    tool.mkdir(parents=True)
    (host.home / ".local" / "bin" / "hmz").symlink_to(tool / "hmz")
    host.humanize.mkdir()
    if shell is None:
        executable = login_shell(there / "login", profile=f"export PATH={os.defpath}")
    else:
        executable = shutil.which(shell)
        if executable is None:
            pytest.skip(f"{shell} is not installed")
    made = tmp_path / "bin"
    made.mkdir()
    for at, script in (
        (
            made / "ssh",
            _SSH.format(
                python=sys.executable,
                home=str(host.home),
                places=places(host.humanize),
                tmp=str(host.tmp),
                shell=executable,
                log=str(host.log),
            ),
        ),
        (
            tool / "hmz",
            _HMZ.format(python=sys.executable, path=daemons.path("$PATH")),
        ),
        # A daemon started from a login shell there finds its Python by the `hmz` it has.
        (tool / "python3", f'#!/bin/sh\nexec {sys.executable} "$@"\n'),
        (host.home / ".local" / "bin" / "uv", _UV),
        # Where macOS says a user's temporary directory is, which is this machine's own: its
        # daemon, running or not, is none of the machine's there.
        (
            host.home / ".local" / "bin" / "getconf",
            _GETCONF.format(tmp=str(host.tmp)),
        ),
        # Nor is one of this user's in the `/tmp` both have.
        (host.home / ".local" / "bin" / "id", _ID),
    ):
        at.write_text(script)
        at.chmod(0o755)
    monkeypatch.setenv("PATH", f"{made}{os.pathsep}{os.environ['PATH']}")
    host.installs(version or installed("hmz"))
    return host


#: The number of the user there, by which its daemon's directory is named: nobody's here.
_UID = os.getuid() + 1_000_000

#: `id`, answering with that.
_ID = f"""#!/bin/sh
if [ "$*" = -u ]; then echo {_UID}; else exec /usr/bin/id "$@"; fi
"""

#: `getconf`, answering where the machine's temporary directory is with its own.
_GETCONF = """#!/bin/sh
if [ "$1" = DARWIN_USER_TEMP_DIR ]; then echo "{tmp}/"; else exec /usr/bin/getconf "$@"; fi
"""


def written(*daemons: dict[str, object]) -> None:
    """Writes these daemons down in this machine's settings, as `daemons`."""
    from hmz.sdk._internal import settings

    settings.changes(lambda held: held.__setitem__("daemons", list(daemons)))
    assert tomllib.loads(settings.where().read_text())["daemons"]
