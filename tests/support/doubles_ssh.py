"""A stand-in for `ssh`, and the machine it reaches: this one, under a home of its own.

The `ssh` put first on `PATH` takes what the real one is told -- its options, the destination,
the command -- drops the options and the destination, and runs the command with the account shell in
the other machine's home: its own `HOME`, Humanize's directories, `TMPDIR` and login shell. A port
it is told to forward with `-L` it forwards over TCP, for as long as it runs. A destination with
`unreachable` in it is one it cannot reach, as `ssh` says so. For every session it writes its pid
and what it was told to `ssh.log` beside that home.

The machine has the programs of a release in its programs directory, this checkout's under
whichever version they are said to be of, or none, and a `curl` in `~/.local/bin`: that downloads
the archive of the release `Host.releases` has this client be of, or fails as it is told to.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

import pytest

from hmz.sdk._internal.reach import connector as connector_bin
from hmz.sdk._internal.reach import daemon as daemon_bin
from tests.support import releases
from tests.support.homes import THEIRS, places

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
# A machine with the programs alone has no Python the daemon there would find by itself.
env["HMZ_PYTHON"] = sys.executable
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

#: What a checkout's programs say they are of.
CHECKOUT = "0.0.0"

#: A program there: this checkout's, by the version it is said to be of.
_PROGRAM = """#!/bin/sh
if [ "$1" = --version ]; then echo "{name} {version}"; exit; fi
{first}
exec {real} "$@"
"""

#: An `hmz` there, whose `connector` is what every release up to 0.5 had, and which writes down
#: what it is asked.
_HMZ = """#!/bin/sh
echo "$*" >> "$HOME/hmz.log"
if [ "$1" = --version ]; then echo "hmz {version}"; exit; fi
if [ "$1" != connector ]; then
  echo "hmz: error: argument COMMAND: invalid choice: '$1'" >&2; exit 2
fi
if [ "$3" = --help ]; then exit; fi
shift
exec {real} "$@"
"""

#: Writes down what it is to download, and leaves the archive where it is told to.
_CURL = """#!/bin/sh
for said; do
  if [ "$before" = -o ]; then into=$said; fi
  before=$said
done
echo "$said" >> "$HOME/fetched.log"
if [ -f "$HOME/.no-network" ]; then exit 7; fi
exec cp "$HOME/../archive" "$into"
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

    @property
    def programs(self) -> Path:
        """Its programs directory."""
        return Path(places(self.humanize)["XDG_DATA_HOME"]) / "hmz" / "programs"

    def installs(self, version: str | None) -> None:
        """Has it hold the programs of this version alone, or of none, and no `hmz`."""
        shutil.rmtree(self.programs, ignore_errors=True)
        self._bin("hmz").unlink(missing_ok=True)
        if version is not None:
            for one, says in _programs(version).items():
                if version == CHECKOUT and one in releases.BUILDS:
                    # What runs there takes the checkout's own, not one that does nothing.
                    continue
                at = self.programs / version / one
                at.parent.mkdir(parents=True, exist_ok=True)
                at.write_text(says)
                at.chmod(0o755)

    def has_hmz(self, version: str) -> None:
        """Has it hold an `hmz` of this version and no programs."""
        self.installs(None)
        at = self._bin("hmz")
        at.write_text(_HMZ.format(version=version, real=connector_bin.found()))
        at.chmod(0o755)

    def cannot_connect(self, why: str) -> None:
        """Has its `hmz-connector` fail saying `why`, its version answered as before."""
        first = f"echo {shlex.quote(f'hmz: the daemon cannot be reached: {why}')} >&2; exit 1"
        for at in self.programs.glob("*/hmz-connector"):
            at.write_text(at.read_text().replace("\nexec ", f"\n{first}\nexec "))

    def releases(self, patch: pytest.MonkeyPatch, version: str) -> None:
        """Has this machine's SDK be of a release, whose archive that machine can download."""
        archive = releases.packed(**_programs(version))
        (self.home.parent / "archive").write_bytes(archive)
        said = {
            "version": version,
            "sha256": {releases.PLATFORM: hashlib.sha256(archive).hexdigest()},
        }
        manifest = self.home.parent / "programs.json"
        manifest.write_text(json.dumps(said))
        patch.setattr("hmz.sdk.programs.MANIFEST", manifest)
        for one in releases.CLIENTS:
            patch.setattr(f"{one}.version", lambda: version)

    def cannot_fetch(self, patch: pytest.MonkeyPatch) -> None:
        """Has neither it nor this machine reach what a release is downloaded from."""
        (self.home / ".no-network").touch()
        patch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")

    def held(self) -> list[str]:
        """The releases whose programs it has, and whatever else is where they are."""
        if not self.programs.is_dir():
            return []
        return sorted(one.name for one in self.programs.iterdir())

    def fetched(self) -> list[str]:
        """The address of each archive it was told to download."""
        held = self.home / "fetched.log"
        return held.read_text().splitlines() if held.exists() else []

    def asked_of_hmz(self) -> set[str]:
        """What that `hmz` was run with, each once."""
        held = self.home / "hmz.log"
        return set(held.read_text().splitlines()) if held.exists() else set()

    def _bin(self, name: str) -> Path:
        return self.home / ".local" / "bin" / name

    def runs_epics(self) -> None:
        """Has its daemon running, which holds its epics: this process, as one alive."""
        mine = self.tmp / f"hmz-{_UID}"
        mine.mkdir(mode=0o700, exist_ok=True)
        (mine / "daemon.json").write_text(f'{{\n  "pid": {os.getpid()}\n}}\n')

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

    def ran(self) -> list[list[str]]:
        """What every `ssh` run so far had the script there do: a mode, and what that takes."""
        return [one[5:] for one in self.runs()]

    def runs(self) -> list[list[str]]:
        """The command each `ssh` run so far had started there."""
        # As `exec /bin/sh -c 'eval "$(printf %b "$@")"' sh ...` puts it together there, and what
        # is run so is `exec /bin/sh -c 'eval "$1"' sh SCRIPT MODE ...`.
        every: list[list[str]] = []
        for told in self.told():
            said = "".join(shlex.split(told[-1])[5:])
            for told_as, one in (
                ("\\0047", "'"),
                ("\\0041", "!"),
                ("\\n", "\n"),
                ("\\0134", "\\"),
            ):
                said = said.replace(told_as, one)
            every.append(shlex.split(said)[1:])
        return every


def _programs(version: str) -> dict[str, str]:
    """Every program of a release, by its place among them."""
    held = {
        one.BINARY: _PROGRAM.format(
            name=one.BINARY, version=version, first="", real=one.found()
        )
        for one in (daemon_bin, connector_bin)
    }
    return held | dict.fromkeys(releases.BUILDS, "#!/bin/sh\n")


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
      version: What release its programs are of; this checkout's by default, so that none are put
        there.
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
    host.humanize.mkdir()
    if shell is None:
        executable = login_shell(there / "login", profile=f"export PATH={os.defpath}")
    else:
        executable = shutil.which(shell, path=THEIRS["PATH"])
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
        (host.home / ".local" / "bin" / "curl", _CURL),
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
    host.installs(version or CHECKOUT)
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
