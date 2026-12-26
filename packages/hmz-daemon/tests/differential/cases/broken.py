"""What is left of a package's install, update or removal that did not get to its end.

The daemon is killed while a git, or what installs what a driver depends on, has not come to an
end; its disk is full; two clients change one package at once; what was fetched holds nothing that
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

from sides import PATIENCE, Elsewhere

from . import UNREAD, case
from .drivers import package
from .flowverses import commit, flow, put, ref, verse

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from sides import Session, Side

#: A program that waits while it is asked for something `word` holds every word of, until `goes`
#: is there. It says which process of it clones Humanize's own flowverse, as a daemon does once it
#: has started.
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
case "{name} $*" in
  "git "*"clone "*/humanfia/flowverse*) echo $$ > $here/new; mv $here/new $here/official ;;
esac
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

    def __init__(self, on: Side) -> None:
        self.on, self.at = on, on.root / "held"
        self.at.mkdir()
        for name, does in (("git", 'exec /usr/bin/git "$@"'), ("uv", _UV)):
            to = on.bin / name
            to.write_text(_WAITS.format(root=on.root, name=name, does=does))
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
        settles(self.on)
        with self.at_word(word):
            asked = {"jsonrpc": "2.0", "id": "x", "method": method, "params": params}
            client.says(asked)
            self.waits()
            kills(self.on)
            (self.at / "asked").unlink()
        (self.at / "official").unlink()
        return self.on.start()


def until(holds: Callable[[], object], why: str) -> None:
    last = time.monotonic() + PATIENCE
    while not holds():
        assert time.monotonic() < last, why
        time.sleep(0.02)


def settles(on: Side) -> None:
    """Waits for the clone of Humanize's own flowverse, begun as the daemon starts, to end.

    In the middle of it there is what it is making, and stays where the daemon is killed: no case
    here is about that. The programs of :class:`Held` say which process it is.
    """
    clones = on.data / "hmz/flowverses/official/clones"

    def over() -> bool:
        try:
            os.kill(int((on.root / "held/official").read_text()), 0)
        except FileNotFoundError:
            return False
        except ProcessLookupError:
            return not any(clones.glob(".*"))
        return False

    until(over, "the clone of the official flowverse did not begin and end")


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


def fetched(on: Side, client: Session, name: str) -> None:
    """Waits for a daemon that has started to have fetched a flowverse, as it does by itself."""

    def there() -> bool:
        said = quietly(on, client, "flowverses.list")
        return any(one["name"] == name and one["fetched"] for one in said["verses"])

    until(there, f"{name} was not fetched")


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
    stopped by then: once it has cloned Humanize's own flowverse it fetches every other, and git
    would write where this takes away.
    """
    settles(on)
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
    """Asks for what is refused, and keeps why, with no name drawn by chance in it.

    A clone is made in a directory of such a name in Python, and beneath one here; one for a
    pinned commit is called by the name alone there.
    """
    said = quietly(on, client, method, **params)
    why = said.get("error", {}).get("message", "done")
    why = re.sub(
        r"(/pinned/\w+/\.)(?:clone\.\w+/clone|[0-9a-f]+)(?=/)", r"\1<other>", why
    )
    on.says(method, re.sub(r"(/\.[\w-]+)\.\w+(?:/clone)?(?=['/])", r"\1.<other>", why))


def theirs(on: Side) -> tuple[Path, str]:
    """A flowverse in a repository, of one flow within and one in a repository of its own."""
    there, held = on.root / "srv/theirs", on.root / "srv/flows"
    flow(held / "x", "x")
    put(held / "x/version", "1")
    commit(held, "v1.0.0")
    flows = verse(there)
    ref(flows / "x", f"git+file://{held}#x")
    flow(flows / "inner", "inner")
    commit(there)
    return there, f"git+file://{there}"


def tags(on: Side, version: str) -> None:
    held = on.root / "srv/flows"
    put(held / "x/version", version)
    commit(held, f"v{version}")


@case(
    differs=UNREAD
    | {
        r"/calls/\d+/found": (
            "a clone's hidden directory, swept once it is old, is there before its git is started",
            r'\["data/hmz/flowverses/theirs/clones/\.<hex \d+>\.<other>"\]',
        )
    }
)
def adding(on: Side) -> None:
    """Killed while a flowverse is cloned for the first time."""
    _, url = theirs(on)
    held = Held(on)
    client = on.start()
    client = held.killed(client, "clone srv/theirs", "flowverses.add", url=url)
    fetched(on, client, "theirs")
    client.call("flowverses.add", url=url)
    client.call("flowverses.get", name="theirs")
    client.call("flowverses.install", flow="@theirs/x")
    tidies(on)


@case(differs=UNREAD)
def fetching(on: Side) -> None:
    """Killed while one is fetched again, and while what was fetched is put in place."""
    there, url = theirs(on)
    held = Held(on)
    client = on.start()
    client.call("flowverses.add", url=url)
    client.call("flowverses.install", flow="@theirs/inner")
    clones = on.data / "hmz/flowverses/theirs/clones"
    for word in ("fetch srv/theirs", "reset theirs"):
        flow(there / "flows" / word.split()[0], word.split()[0])
        commit(there)
        client = held.killed(client, word, "flowverses.fetch", name="theirs")
        # As the daemon starts it fetches it by itself, which Python lets another run into.
        new = f"*/flows/{word.split()[0]}/hmz.toml"
        until(lambda new=new: any(clones.glob(new)), "it was not fetched on")
        time.sleep(0.5)
        client.call("flowverses.fetch", name="theirs")
        client.call("flowverses.get", name="theirs")
    tidies(on)


@case(differs=UNREAD)
def installing(on: Side) -> None:
    """Killed while a flow is fetched to be installed, and to be switched to another version."""
    _, url = theirs(on)
    held = Held(on)
    client = on.start()
    client.call("flowverses.add", url=url)
    for version, word in (("1.0.0", "clone srv/flows"), ("2.0.0", "checkout")):
        if version != "1.0.0":
            tags(on, version)
        client.call("flowverses.fetch", name="theirs")
        what = {"flow": "@theirs/x", "version": f"v{version}"}
        client = held.killed(client, word, "flowverses.install", **what)
        client.call("flowverses.list")
        held_by(on, "version")
        client.call("flowverses.install", **what)
    held_by(on, "version")
    tidies(on)


@case(differs=UNREAD)
def skills(on: Side) -> None:
    """Killed while a skill of the next version of a flow is fetched, which it then has not."""
    there, url = theirs(on)
    kept = on.root / "srv/acme/skills"
    put(kept / "skills/y/SKILL.md", "# y\n")
    commit(kept)
    held = Held(on)
    client = on.start()
    client.call("flowverses.add", url=url)
    client.call("flowverses.install", flow="@theirs/inner")
    put(there / "flows/inner/version", "2")
    named = f"class A:\n    _skills = ('file://{kept}#y',)\n"
    put(there / "flows/inner/roles.py", named)
    commit(there)
    client.call("flowverses.fetch", name="theirs")
    what = {"flow": "@theirs/inner"}
    client = held.killed(client, "srv/acme", "flowverses.install", **what)
    client.call("flowverses.list")
    put(there / "flows/inner/roles.py", named.replace("#y", "#none"))
    commit(there)
    client.call("flowverses.fetch", name="theirs")
    client.call("flowverses.install", **what)
    client.call("flowverses.list")
    tidies(on)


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


@case(differs=UNREAD)
def flows_at_once(on: Side) -> None:
    """Two clients add, fetch, install, switch and remove the same at once."""
    _, url = theirs(on)
    Held(on)
    one = on.start()
    other = on.session("other")
    add = {"url": url, "name": "theirs"}
    at_once(
        on,
        (one, "flowverses.add", add),
        (other, "flowverses.add", {**add, "name": "too"}),
    )
    install = "flowverses.install", {"flow": "@theirs/x"}
    at_once(on, (one, *install), (other, *install))
    tags(on, "2.0.0")
    one.call("flowverses.fetch", name="theirs")
    at_once(on, (one, *install), (other, *install))
    held_by(on, "version")
    one.call("flowverses.list")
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


@case()
def taken_meanwhile(on: Side) -> None:
    """What is being fetched is named again, and what a flow is installed out of is taken away."""
    _, url = theirs(on)
    held = Held(on)
    one = on.start()
    other = on.session("other")
    add = "flowverses.add", {"url": url}
    before = len(on.kept)
    with ThreadPoolExecutor(2) as pool:
        with held.at_word("clone srv/theirs"):
            adds = pool.submit(one.call, add[0], **add[1])
            held.waits()
            again = pool.submit(other.call, add[0], **add[1])
            time.sleep(0.3)
        adds.result(), again.result()
        on.kept[before:] = sorted(on.kept[before:], key=lambda one: one["session"])
        before = len(on.kept)
        with held.at_word("clone srv/flows"):
            installs = pool.submit(one.call, "flowverses.install", flow="@theirs/x")
            held.waits()
            removes = pool.submit(other.call, "flowverses.remove", name="theirs")
            time.sleep(0.3)
        installs.result(), removes.result()
        on.kept[before:] = sorted(on.kept[before:], key=lambda one: one["session"])
    one.call("flowverses.list")
    tidies(on)


#: What meant to differ of a manifest that is none.
_WORDS = {
    r".*/(message|error)": (
        "the words of each side's own reader of TOML, and of the formats it reads",
        r"(.*hmz\.toml is not TOML: .* \(at line 1, column 8\)|.*Input should be '0' or '1')",
    ),
}


@case(differs=_WORDS)
def flows_that_load_not(on: Side) -> None:
    """A newer version that holds no flow, another, or none that is whole."""
    there, url = theirs(on)
    held = on.root / "srv/flows"
    Held(on)
    client = on.start()
    client.call("flowverses.add", url=url)
    client.call("flowverses.install", flow="@theirs/x")
    was = (held / "x/hmz.toml").read_text()
    for version, said in (
        ("1.1.0", "not = [toml"),
        ("1.2.0", was.replace('id = "x"', 'id = "y"')),
        ("1.3.0", was.replace('"flow"', '"env-driver"')),
        ("1.4.0", was.replace('format = "0"', 'format = "9"')),
        ("1.5.0", was.replace('function = "__init__:main"', "")),
        ("1.6.0", None),
        ("1.7.0", was.replace("__init__", "nowhere")),
    ):
        (held / "x/hmz.toml").unlink(missing_ok=True)
        if said is not None:
            put(held / "x/hmz.toml", said)
        tags(on, version)
        client.call("flowverses.fetch", name="theirs")
        client.call("flowverses.install", flow="@theirs/x", version=f"v{version}")
        client.call("flowverses.install", flow="@theirs/x")
        held_by(on, "version")
    put(there / "hmz.toml", "not = [toml")
    commit(there)
    client.call("flowverses.fetch", name="theirs")
    client.call("flowverses.install", flow="@theirs/inner")
    client.call("flows.list")
    shutil.rmtree(there)
    client.call("flowverses.fetch", name="theirs")
    client.call("flowverses.get", name="theirs")
    tidies(on)


@case(drives=True, differs=_WORDS)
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
    _, url = theirs(on)
    one = on.root / "one"
    package(one, "env", "one")
    Held(on)
    client = on.start()
    client.call("flowverses.add", url=url)
    client.call("flowverses.install", flow="@theirs/x")
    drives(on, client, "envdrivers.install", source=str(one))
    tags(on, "2.0.0")
    client.call("flowverses.fetch", name="theirs")
    kept = on.data / "hmz/flowverses"
    shut = [
        kept / "theirs/installed",
        on.data / "hmz/envdrivers",
        kept,
        kept / "theirs",
    ]
    shut.append(on.data / "hmz/flows/theirs")
    for at in shut:
        at.chmod(0o555)
    try:
        said_of(on, client, "flowverses.install", flow="@theirs/x")
        said_of(on, client, "flowverses.uninstall", flow="@theirs/x")
        said_of(on, client, "envdrivers.install", source=str(one))
        said_of(on, client, "envdrivers.remove", id="one")
        said_of(on, client, "flowverses.add", url=url, name="other")
        said_of(on, client, "flowverses.remove", name="theirs")
        client.call("flowverses.list")
    finally:
        for at in shut:
            at.chmod(0o755)
    client.call("flowverses.remove", name="theirs")
    drives(on, client, "envdrivers.remove", id="one")
    tidies(on)


#: How large a disk may be that is filled here: one made for it, and no other.
_SMALL = 1 << 30


@case(drives=True, differs=UNREAD)
def full(on: Side) -> None:
    """A disk that fills while a flowverse, a flow or a driver is brought to it.

    Asked of one side after the other, as they would fill one disk for each other: recorded, and
    that against Rust.
    """
    disk = os.statvfs(on.root)
    if disk.f_blocks * disk.f_frsize > _SMALL:
        raise Elsewhere("the homes are on no small disk of their own")
    there, url = theirs(on)
    held, one = on.root / "srv/flows", on.root / "one"
    package(one, "env", "one", 'dependencies = ["some"]')
    Held(on)
    client = on.start()
    client.call("flowverses.add", url=url)
    client.call("flowverses.install", flow="@theirs/x")
    drives(on, client, "envdrivers.install", source=str(one))
    for at in (there / "flows/inner", held / "x", one):
        (at / "large").write_bytes(os.urandom(4 << 20))
        put(at / "version", "2")
    commit(held, "v2.0.0")
    # What the repositories tag is asked while there is room, and the flowverse has more after.
    client.call("flowverses.fetch", name="theirs")
    client.call("flowverses.get", name="theirs")
    commit(there)
    filler = on.root / "filler"

    def fills(leaves: int) -> None:
        disk = os.statvfs(on.root)
        with filler.open("wb") as file:
            os.posix_fallocate(file.fileno(), 0, disk.f_bavail * disk.f_frsize - leaves)

    for leaves in (1 << 20, 6 << 20):
        for method, what in (
            ("flowverses.add", {"url": url, "name": "other"}),
            ("flowverses.fetch", {"name": "theirs"}),
            ("flowverses.install", {"flow": "@theirs/x", "version": "v2.0.0"}),
            ("envdrivers.install", {"source": str(one)}),
        ):
            fills(leaves)
            said_of(on, client, method, **what)
            filler.unlink()
            held_by(on, "version")
            client.call("flowverses.list")
            drives(on, client, "envdrivers.get", id="one")
    client.call("flowverses.fetch", name="theirs")
    client.call("flowverses.install", flow="@theirs/x", version="v2.0.0")
    drives(on, client, "envdrivers.install", source=str(one))
    held_by(on, "version")
    tidies(on)
