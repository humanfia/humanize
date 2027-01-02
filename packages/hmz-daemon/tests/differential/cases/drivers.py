"""`envdrivers.*` and `harnessdrivers.*`: what is installed, listed, hidden and removed."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import case, puts
from .flowverses import commit, put, ref, verse

if TYPE_CHECKING:
    from pathlib import Path

    from sides import Side

#: Where a driver of Humanize's own is, in the package Rust has it of.
ITS_PACKAGE = puts(
    (
        "^<daemon>/packages/hmz-daemon/src/hmz/(env|harness)drivers/builtin/",
        "<repo>/packages/hmz-drivers/",
    )
)
#: Each side has Humanize's own drivers where its own Python has them, among those a call answers.
OWN = {
    r"/calls/\d+/result/(env|harness)_drivers/\d+/at": (
        "Humanize's own drivers are in the package of each side",
        ITS_PACKAGE,
    ),
}


def _described(said: Any) -> object:
    """What an env driver of Humanize's own said of its settings, as it says it now."""
    named = puts((r"`runtimes\.", "`machines."))(said)
    if not isinstance(named, str) or "`machines.slurm." not in named:
        return named
    return puts(
        (
            r"The fields a runtime under (\S+) has always had, read as they were\.",
            (
                r"The settings of a runtime under \1. A `python` or a `via` saved in one\n"
                r"says nothing, and is read as if it were not there."
            ),
        ),
        (r"(?s)  python: Accepted.*?(?=  run_args: )", ""),
    )(named)


#: What each env driver of Humanize's own says of its settings, by the name they are written under,
#: and the two the Slurm one has no more.
NAMED = {
    r"/calls/\d+/result/env_drivers/\d+/schema/description": (
        "the settings of a machine are named by `machines`: Python's still said `runtimes`",
        _described,
    ),
    r"/calls/\d+/result/env_drivers/\d+/schema/properties/(python|via)": (
        "a Slurm machine has no `python` and no `via`, which did nothing",
        lambda said: "<absent>" if isinstance(said, dict) else None,
    ),
}
#: What the listings of harness drivers differ in besides.
_LISTED = OWN | {
    r"/calls/\d+/result/((harness_drivers/\d+|touched)/)?error": (
        "why a driver does not load is said by its process, which has no exception's name first",
        puts(
            (
                r"^ValueError: (?=(\w+)_driver:)",
                r"the harness driver \1 cannot be loaded: ",
            )
        ),
    ),
}
_LOADED = _LISTED | {
    r"/calls/3/result/at": (
        "one of Humanize's own is asked for by its id",
        ITS_PACKAGE,
    ),
}


def package(
    at: Path, kind: str, driver_id: str, rest: str = "", object_: str = ""
) -> None:
    said = f'format = "0"\ntype = "{kind}-driver"\nid = "{driver_id}"\n'
    said += f'name = "The {driver_id}"\ndescription = "About {driver_id}"\n{rest}\n'
    said += f'[driver]\nobject = "{object_ or driver_id + "_driver:Driver"}"\n'
    put(at / "hmz.toml", said)
    put(at / f"{driver_id}_driver.py", "raise RuntimeError('not to be run')\n")


@case(drives=True, differs=OWN)
def env(on: Side) -> None:
    """One env driver installed from everywhere, hidden, and removed."""
    one = on.root / "from"
    package(one, "env", "one")
    commit(one)
    package(on.data / "hmz/envdrivers/by-hand", "env", "two")
    package(on.data / "hmz/envdrivers/again", "env", "two")
    package(on.data / "hmz/envdrivers/later", "env", "later", 'requires-python = "<3"')
    package(on.project / ".hmz/envdrivers/mine it's", "env", "mine")
    flows = verse(on.root / "theirs")
    ref(flows / "one", f"git+file://{one}@main", of="env-driver")
    client = on.start()
    where = {"workspace": str(on.project)}
    client.call("envdrivers.list")
    client.call("envdrivers.get", id="mine", **where)
    client.call("envdrivers.install", source=str(one))
    client.call("envdrivers.install", source=f"git+file://{one}@main")
    client.call("flowverses.add", url=str(on.root / "theirs"))
    client.call("envdrivers.install", source="@theirs/one")
    client.call("envdrivers.get", id="one")
    client.call("envdrivers.list", **where)
    for name in ("two", "ssh", "none", "one", "one", "one", "@theirs", "@theirs/none"):
        client.call("envdrivers.remove", id=name)
    client.call("envdrivers.remove", id="mine", **where)


@case(drives=True)
def refusals(on: Side) -> None:
    one = on.root / "one"
    package(one, "env", "one")
    package(on.root / "harness", "harness", "one")
    put(on.root / "wrong/hmz.toml", 'format = "0"\ntype = "env-driver"\n')
    ref(on.root / "to-flow", "git+file:///srv/x")
    ref(on.root / "to-ref", "./other", of="env-driver")
    ref(on.root / "to-ref/other", "./more", of="env-driver")
    package(on.root / "later", "env", "later", 'requires-python = "<3"')
    client = on.start()
    for source, version in (
        ("", ""),
        ("ftp://x.test/x", ""),
        ("@x", ""),
        ("@none/x", ""),
        ("@local/x", ""),
        ("@official/x", ""),
        (str(one), "v1"),
        (str(on.root / "harness"), ""),
        (str(on.root / "wrong"), ""),
        (str(on.root / "to-flow"), ""),
        (str(on.root / "to-ref"), ""),
        (str(on.root / "later"), ""),
        (str(on.root / "nowhere"), ""),
        ("https://x.test/x.rar", ""),
    ):
        client.call("envdrivers.install", source=source, version=version)
    client.call("envdrivers.get", id="none")


@case(drives=True, differs=_LOADED)
def harness(on: Side) -> None:
    """One harness driver whose code raises, among Humanize's own."""
    one = on.root / "one"
    package(one, "harness", "one")
    client = on.start()
    client.call("harnessdrivers.install", source=str(one))
    client.call("harnessdrivers.get", id="one")
    client.call("harnessdrivers.get", id="claude-code")
    client.call("harnessdrivers.install", source="@theirs/one")
    client.call("harnessdrivers.remove", id="claude")
    client.call("harnessdrivers.remove", id="one")
    client.call("harnessdrivers.remove", id="one")


@case(drives=True)
def skills(on: Side) -> None:
    on.settings('[clis]\nmine = ["mine", "--acp"]\nclaude = ["x"]\nbad = "x"\n')
    on.program("claude", "")
    client = on.start()
    client.call("harnesses.skills")


@case(drives=True, differs=_LISTED)
def of_a_workspace(on: Side) -> None:
    """What a project refers to is installed, looked at and removed for it."""
    one, two = on.root / "one", on.root / "two"
    package(one, "env", "one")
    commit(one, "v1.0.0", "v1.1.0")
    package(two, "harness", "two")
    flows = verse(on.root / "theirs")
    ref(flows / "one", f"git+file://{one}", of="env-driver")
    package(on.project / ".hmz/harnessdrivers/mine", "harness", "mine")
    client = on.start()
    where = {"workspace": str(on.project)}
    client.call("harnessdrivers.list")
    client.call("harnessdrivers.list", **where)
    client.call("flowverses.add", url=str(on.root / "theirs"), **where)
    client.call("envdrivers.install", source="@theirs/one", version="v1.0.0", **where)
    client.call("envdrivers.install", source="@theirs/one", version="v9", **where)
    client.call("envdrivers.get", id="one", **where)
    client.call("harnessdrivers.install", source=str(two), **where)
    client.call("harnessdrivers.get", id="two", **where)
    client.call("harnessdrivers.get", id="mine", **where)
    client.call("harnessdrivers.list", **where)
    client.call("flowverses.fetch", name="theirs", **where)
    client.call("harnessdrivers.remove", id="two", **where)
    client.call("envdrivers.remove", id="one", **where)
    client.call("envdrivers.list", **where)
