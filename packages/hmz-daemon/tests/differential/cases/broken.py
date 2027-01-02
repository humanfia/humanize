"""What is left of a driver's install, update or removal that did not get to its end.

The daemon is killed while a git, or what installs what a driver depends on, has not come to an
end; its disk is full; two clients change one driver at once; what was fetched holds nothing that
loads. Whatever was there before is there still, whole, and the same is asked for again.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import signal
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

from shutting import small
from sides import PATIENCE, Elsewhere, real_git

from . import case
from .drivers import package
from .repos import commit, put

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterator

    from sides import Session, Side

#: A program that waits while it is asked for something `word` holds every word of, until `goes`
#: is there.
_WAITS = """\
#!/bin/sh
here={root}/held
if [ -e $here/word ]; then
  waits=1
  for word in $(cat $here/word); do
    case "{name} $*" in *$word*) ;; *) waits= ;; esac
  done
  if [ -n "$waits" ]; then
    touch $here/asked
    for i in $(seq 3000); do [ -e $here/goes ] && break; sleep 0.01; done
    rm $here/asked
  fi
fi
{does}
"""

#: What stands in for the uv a driver's dependencies are installed by.
_UV = """\
while [ $# -gt 0 ]; do
  [ "$1" = --target ] && at=$2
  last=$1
  shift
done
mkdir -p "$at"
echo half > "$at/half.py"
[ -e $here/fails ] && { echo "error: no version of $last" >&2; exit 1; }
echo "$last" > "$at/whole.py"
rm "$at/half.py"
"""


class Held:
    """The programs of a side that wait where they are told to."""

    def __init__(self, on: Side, names: Collection[str] = ("git", "uv")) -> None:
        self.on, self.at = on, on.root / "held"
        self.at.mkdir()
        does = {"git": f'exec "{real_git()}" "$@"', "uv": _UV}
        for name in names:
            to = on.bin / name
            to.write_text(_WAITS.format(root=on.root, name=name, does=does[name]))
            to.chmod(0o755)

    @contextlib.contextmanager
    def at_word(self, word: str) -> Iterator[None]:
        """Has them wait at every word of `word`, once within, until it is left."""
        (self.at / "word").write_text(word)
        try:
            yield
        finally:
            (self.at / "word").unlink()
            (self.at / "goes").touch()
            until(lambda: not (self.at / "asked").exists(), "it did not go on")
            (self.at / "goes").unlink()

    def waits(self) -> None:
        until((self.at / "asked").exists, "nothing waited")

    def killed(self, client: Session, word: str, method: str, **params: Any) -> Session:
        """Kills the daemon, with all it started, where a call waits at `word`; and starts it."""
        with self.at_word(word):
            asked = {"jsonrpc": "2.0", "id": "x", "method": method, "params": params}
            client.says(asked)
            self.waits()
            kills(self.on)
            (self.at / "asked").unlink()
        return self.on.start()


def until(holds: Callable[[], object], why: str) -> None:
    last = time.monotonic() + PATIENCE
    while not holds():
        assert time.monotonic() < last, why
        time.sleep(0.02)


def kills(on: Side) -> None:
    daemon = on._daemon  # noqa: SLF001
    assert daemon is not None
    daemon.kill()
    daemon.wait()
    for one in on._leaders():  # noqa: SLF001
        with contextlib.suppress(ProcessLookupError):
            os.killpg(one, signal.SIGKILL)
    for one in on._sessions:  # noqa: SLF001
        one.close()
    on._sessions.clear()  # noqa: SLF001
    on._daemon = None  # noqa: SLF001


def quietly(on: Side, client: Session, method: str, **params: Any) -> Any:
    """Calls a method with nothing kept of it."""
    kept = len(on.kept)
    said = client.call(method, **params)
    del on.kept[kept:]
    return said


def at_once(on: Side, *calls: tuple[Session, str, dict[str, Any]]) -> None:
    """Asks each of a session of its own at the same moment, and keeps them in their order."""
    before = len(on.kept)
    with ThreadPoolExecutor(len(calls)) as pool:
        for one in [
            pool.submit(client.call, method, **params)
            for client, method, params in calls
        ]:
            one.result()
    for said in on.kept[before:]:
        # What there is besides is a matter of which came first.
        if "result" in said:
            said["result"] = said["result"].get("said", said["result"].get("touched"))
    order = [client.name for client, *_ in calls]
    on.kept[before:] = sorted(
        on.kept[before:], key=lambda one: order.index(one["session"])
    )


def tidies(on: Side) -> None:
    """Takes away what is hidden beside a place, and says what it was, with no name of chance in it.

    With it goes what is in a clone, of which it is only compared where it stands. The daemon is
    stopped by then, so nothing writes where this takes away.
    """
    on.stop()
    found = []
    for base in (on.data / "hmz", on.root / "cache/hmz"):
        for at in sorted(base.rglob(".*")):
            if at.name == ".git" and at.is_dir():
                shutil.rmtree(at)
            elif at.is_dir() and at.name != ".downloads":
                name = re.sub(r"\.(\w{8}|[0-9a-f]{32})$", ".<other>", at.name)
                found.append(f"{at.parent.relative_to(on.root)}/{name}")
                shutil.rmtree(at)
    on.says("left beside", found)


def held_by(on: Side, *names: str) -> None:
    """Says what every file of these names holds, by where it is."""
    said = {}
    for base in (on.data / "hmz", on.root / "cache/hmz"):
        for name in names:
            for at in sorted(base.rglob(name)):
                within = at.relative_to(on.root)
                if not any(part.startswith(".") for part in within.parts):
                    said[str(within)] = at.read_text()
    on.says("held", said)


def drives(on: Side, client: Session, method: str, **params: Any) -> None:
    """Asks something of a driver, and keeps what is said of that one alone."""
    said = quietly(on, client, method, **params)
    said = said.get("touched", said)
    named = ("id", "loads", "installed", "site", "code", "message", "removed")
    said = said.get("error", said) if "code" in str(said.get("error")) else said
    on.says(method, {one: said[one] for one in named if one in said})


def said_of(on: Side, client: Session, method: str, **params: Any) -> None:
    """Asks for what is refused, and keeps why, with no name drawn by chance in it."""
    said = quietly(on, client, method, **params)
    why = said.get("error", {}).get("message", "done")
    on.says(method, re.sub(r"(/\.[\w-]+)\.\w+(?=['/])", r"\1.<other>", why))


@case(drives=True)
def drivers(on: Side) -> None:
    """Killed while a driver is fetched, and while what it depends on is installed."""
    held = Held(on)
    client = on.start()
    for kind in ("env", "harness"):
        one = on.root / f"srv/{kind}"
        package(one, kind, "one")
        put(one / "version", "1")
        commit(one)
        method, what = f"{kind}drivers.install", {"source": f"git+file://{one}"}
        client = held.killed(client, f"clone srv/{kind}", method, **what)
        drives(on, client, f"{kind}drivers.get", id="one")
        drives(on, client, method, **what)
        package(one, kind, "one", 'dependencies = ["some>=2"]')
        put(one / "version", "2")
        commit(one)
        client = held.killed(client, "uv some", method, **what)
        drives(on, client, f"{kind}drivers.get", id="one")
        held_by(on, "version")
        (held.at / "fails").touch()
        drives(on, client, method, **what)
        drives(on, client, f"{kind}drivers.get", id="one")
        (held.at / "fails").unlink()
        drives(on, client, method, **what)
        drives(on, client, f"{kind}drivers.get", id="one")
        held_by(on, "half.py", "whole.py")
        drives(on, client, f"{kind}drivers.remove", id="one")
        drives(on, client, f"{kind}drivers.get", id="one")
    tidies(on)


@case(drives=True)
def drivers_at_once(on: Side) -> None:
    """Two clients install the same driver at once, which depends on something."""
    Held(on)
    one = on.start()
    other = on.session("other")
    for kind in ("env", "harness"):
        source = on.root / f"srv/{kind}"
        package(source, kind, "one", 'dependencies = ["some"]')
        commit(source)
        install = f"{kind}drivers.install", {"source": f"git+file://{source}"}
        at_once(on, (one, *install), (other, *install))
        drives(on, one, f"{kind}drivers.get", id="one")
        held_by(on, "half.py", "whole.py")
    tidies(on)


@case(drives=True)
def drivers_that_load_not(on: Side) -> None:
    """A newer version of a driver that is none, another's, or whose code raises."""
    Held(on)
    client = on.start()
    for kind, other in (("env", "harness"), ("harness", "env")):
        one = on.root / f"srv/{kind}"
        package(one, kind, "one")
        put(one / "version", "1")
        commit(one)
        what = {"source": f"git+file://{one}"}
        drives(on, client, f"{kind}drivers.install", **what)
        was = (one / "hmz.toml").read_text()
        for number, said in enumerate(
            (
                "not = [toml",
                was.replace(f'"{kind}-driver"', f'"{other}-driver"'),
                was.replace('format = "0"', 'format = "9"'),
                was + 'requires-python = "<3"\n',
                was.replace("[driver]", 'requires-python = "<3"\n[driver]'),
                was.replace("one_driver:Driver", "nowhere"),
                None,
                was.replace("one_driver:Driver", "nowhere:Driver"),
            ),
            2,
        ):
            (one / "hmz.toml").unlink(missing_ok=True)
            if said is not None:
                put(one / "hmz.toml", said)
            put(one / "version", str(number))
            commit(one)
            drives(on, client, f"{kind}drivers.install", **what)
            drives(on, client, f"{kind}drivers.get", id="one")
            held_by(on, "version")
        shutil.rmtree(one)
        drives(on, client, f"{kind}drivers.install", **what)
    tidies(on)


@case(drives=True)
def read_only(on: Side) -> None:
    """What cannot be written beside, nor taken away."""
    if os.geteuid() == 0:
        raise Elsewhere("root writes everywhere")
    one = on.root / "one"
    package(one, "env", "one")
    Held(on)
    client = on.start()
    drives(on, client, "envdrivers.install", source=str(one))
    shut = [on.data / "hmz/envdrivers"]
    for at in shut:
        at.chmod(0o555)
    try:
        said_of(on, client, "envdrivers.install", source=str(one))
        said_of(on, client, "envdrivers.remove", id="one")
    finally:
        for at in shut:
            at.chmod(0o755)
    drives(on, client, "envdrivers.remove", id="one")
    tidies(on)


@case(drives=True)
def full(on: Side) -> None:
    """A disk that fills while a driver is brought to it.

    To be run one at a time, as two of them would fill one disk for each other.
    """
    small(on)
    one = on.root / "one"
    package(one, "env", "one", 'dependencies = ["some"]')
    Held(on)
    client = on.start()
    drives(on, client, "envdrivers.install", source=str(one))
    (one / "large").write_bytes(os.urandom(4 << 20))
    put(one / "version", "2")
    filler = on.root / "filler"

    def fills(leaves: int) -> None:
        disk = os.statvfs(on.root)
        with filler.open("wb") as file:
            os.posix_fallocate(file.fileno(), 0, disk.f_bavail * disk.f_frsize - leaves)

    for leaves in (1 << 20, 6 << 20):
        fills(leaves)
        said_of(on, client, "envdrivers.install", source=str(one))
        filler.unlink()
        held_by(on, "version")
        drives(on, client, "envdrivers.get", id="one")
    drives(on, client, "envdrivers.install", source=str(one))
    held_by(on, "version")
    tidies(on)
