"""`settings.*`, `workspaces.*` and `machines.*`: what is kept in `settings.toml`."""

from __future__ import annotations

import random
from typing import TYPE_CHECKING, Any

from . import case

if TYPE_CHECKING:
    from sides import Side

HAND = """\
# Written by hand.
language = "en"   # and kept

[machines.ssh.lab]
host = "lab.example"
"""


@case()
def read(on: Side) -> None:
    on.settings(HAND)
    client = on.start()
    client.call("settings.get")


@case(drives=True)
def machines(on: Side) -> None:
    on.settings(HAND)
    client = on.start()
    client.call("machines.list")
    client.call(
        "machines.set", driver="ssh", name="two", config={"host": "two.example"}
    )
    client.call("machines.set", driver="ssh", name="two", config={"host": "x"})
    client.call("machines.set", driver="none", name="x", config={})
    client.call("machines.remove", driver="ssh", name="missing")
    client.call("machines.remove", driver="ssh", name="lab")
    client.call("machines.list")


OLD = """\
[runtimes.ssh.lab]  # the lab
host = "lab.example"
fallback = ["ssh:gpu"]

[runtimes.docker.box]
endpoint = "ssh://box"

[machines.ssh.gpu]
host = "gpu.example"
auto = true
"""


@case()
def runtimes(on: Side) -> None:
    """Machines under their earlier name, in the file and in the methods."""
    on.settings(OLD)
    client = on.start()
    client.call("runtimes.list")
    client.call("machines.list")
    client.call("runtimes.remove", driver="ssh", name="none")
    client.call("runtimes.remove", driver="ssh", name="lab")
    client.call("machines.remove", driver="docker", name="box")
    client.call("runtimes.list")


FULL = """\
[workspaces."/other"]  # somebody else's
flow = "x"

[backup]
defaults = ["box", "none", "box"]
[[backup.targets]]
name = "box"
url = "https://me:pass@git.example/a"   # mine
policies = ["end", "end"]
[[backup.targets]]
name = "not one word"
url = "u"
[[backup.targets]]
name = "often"
url = " git@host:x "
every = 5

[[ice_servers]]
urls = ["turn:a", "stun:b"]
username = "u"
credential = "secret"
[[ice_servers]]
urls = "stun:c"

[notifications]
kinds.done = false
system = "no"

[tui]
theme = "nord"
appearance = "sideways"
extra = 1
"""


@case()
def written(on: Side) -> None:
    """Every member written, and what is shown of it."""
    on.settings(FULL)
    client = on.start()
    here = {"workspace": str(on.project)}
    shown = client.call("settings.get", **here, flow="none")
    client.call("settings.get", workspace="~/no/such")
    client.call(
        "settings.set", backup=shown["backup"], ice_servers=shown["ice_servers"]
    )
    client.call("settings.set", **here, chat="claude@work/opus:high", prefer="flow")
    client.call("settings.set", chat="claude/a/b:c", ai_chan="claude/opus:low")
    client.call(
        "settings.set",
        details=True,
        harness_sessions=True,
        every_epic=True,
        reports=True,
        listen=["tcp://127.0.0.1:0", "tcp://[::1]:65535", "p2p"],
        notifications={"kinds": {"asked": False}, "system": False},
        look={"appearance": "dark", "language": "zh-Hans"},
        ice_servers=[
            {"urls": "turn:c", "username": "me", "credential": "new"},
            {"urls": ["turn:a", "stun:b"], "username": "u", "credential": True},
        ],
        backup={
            "targets": [
                {"name": "one", "url": "u", "policies": ["session"], "every": 1}
            ],
            "defaults": ["one", "one"],
        },
    )
    setup = {
        "agents": {"builder": "claude@work/opus:high", "judge": "council", "x": "a/b:"},
        "envs": {"box": "ssh@lab/x", "none": "local"},
        "params": {"n": 1, "x": 1.5, "all": [1, "two", {"three": [True]}], "": ""},
        "budget": {
            "duration": "P1DT1.5H",
            "cost": 3,
            "graceful": {"duration": True, "cost": False, "output_tokens": True},
        },
        "profile_flow": True,
        "backup": ["one", "gone", "one"],
    }
    client.call("settings.set", **here, flow="./f.py:main", remembered=setup)
    client.call(
        "settings.set",
        **here,
        flow="./f.py:main",
        remembered={
            "agents": {"builder": "claude/opus"},
            "budget": {},
            "profile_flow": False,
            "profile_environment": True,
        },
    )
    client.call(
        "settings.set",
        **here,
        flow="git+https://git.example/x/y@v1#sub:main",
        remembered={"agents": {}, "budget": {"cost": "Infinity", "output_tokens": 7}},
    )
    client.call("settings.get", **here, flow="./f.py:main")
    client.call("settings.forget", workspace="/other")
    client.call("settings.forget", workspace="/other")
    client.call("settings.get", **here)


@case()
def refused(on: Side) -> None:
    """What `settings.set` refuses, writing nothing."""
    on.settings(FULL)
    client = on.start()
    target: dict[str, Any] = {"name": "one", "url": "u"}
    server: dict[str, Any] = {"urls": "turn:a"}
    wrong: list[dict[str, Any]] = [
        {"flow": "x"},
        {"workspace": "x"},
        {"workspace": "/no/such/"},
        {"chat": ""},
        {"chat": "nope"},
        {"chat": "claude"},
        {"chat": "claude/a,b"},
        {"prefer": "both"},
        {"ai_chan": "nope"},
        {"ai_chan": "nope/x"},
        {"listen": ["tcp://x:65536"]},
        {"listen": ["tcp://[1.2.3.4:5"]},
        {"listen": ["p2p", 5]},
        {"listen": [None]},
        {"listen": [True]},
        {"notifications": {"other": 1}},
        {"notifications": {"kinds": {"none": True}}},
        {"notifications": {"kinds": {"done": 1}}},
        {"look": {"theme": 1}},
        {"look": {"side": "x"}},
        {"look": {"appearance": "x", "language": "y"}},
        {"look": {"language": "fr"}},
        {"ice_servers": [{}]},
        {"ice_servers": [5]},
        {"ice_servers": [{"urls": []}]},
        {"ice_servers": [{"urls": ["http:x"]}]},
        {"ice_servers": [server | {"credential": False}]},
        {"ice_servers": [server | {"credential": True}]},
        {"ice_servers": [{"urls": ["turn:a", "stun:b"], "credential": True}]},
        {"ice_servers": [server | {"other": 1}]},
        {"backup": {"targets": 5}},
        {"backup": {"targets": [5]}},
        {"backup": {"defaults": 5}},
        {"backup": {"defaults": ["x", 5, "x"]}},
        {"backup": {"targets": [{}]}},
        {"backup": {"targets": [{"name": 5, "url": "u"}, {"name": "5", "url": "u"}]}},
        {"backup": {"targets": [{"name": "a b", "url": "u"}]}},
        {"backup": {"targets": [{"name": "one"}]}},
        {"backup": {"targets": [target, target]}},
        {"backup": {"targets": [target | {"policies": ["never", "end", 1]}]}},
        *(
            {"backup": {"targets": [target | {"every": n}]}}
            for n in (0, 1.0, True, "1")
        ),
        {"backup": {"targets": [target | {"url": "https://***@git.example/a"}]}},
        {"backup": {"targets": [{"name": "box", "url": "https://***@git.example/b"}]}},
        {"details": True, "prefer": "both"},
        {"flow": "./f.py"},
        {"remembered": {"agents": {}}},
    ]
    for one in wrong:
        client.call("settings.set", **one)
    here = {"workspace": str(on.project)}
    for flow in (
        " ", "goal", "@local/review:main", "a/b", "@x", "x:", ":x", ":?", "./f:?", "#x",
        "git+x", "git+https://h", "git+https://h/", "git+https://h/x@v#a/.b", "git+file:/x#a:?",
        "https://h/x#a",
    ):  # fmt: skip
        client.call("settings.set", **here, flow=flow, remembered={"agents": {}})
        client.call("settings.get", **here, flow=flow)
    for setup in (
        {},
        {"agents": 5},
        {"agents": {}, "z": 1, "a": 1},
        {"agents": {"a": "claude"}},
        {"agents": {"a": "claude/"}},
        {"agents": {"a": 5}},
        {"agents": {"a": "a b/c"}},
        {"agents": {"a": "a@/c"}},
        {"agents": {}, "envs": {"a": 1}},
        {"agents": {}, "params": 1},
        {"agents": {}, "budget": 1},
        {"agents": {}, "budget": {"duration": "1h"}},
        {"agents": {}, "budget": {"duration": 5}},
        {"agents": {}, "profile_flow": 1},
        {"agents": {}, "backup": "x"},
        {"agents": {}, "backup": ["a b"]},
    ):
        client.call("settings.set", **here, flow="./f", remembered=setup)


NUMBERS = """\
[workspaces."{here}".flows."./f.py".params]
most = inf
none = nan
born = 1979-05-27
next = 9223372036854775808
x = 9.034667692057475
"""


@case()
def numbers(on: Side) -> None:
    """Numbers to their last digit, and what JSON has no form for as its text.

    Of the daemon as it is built to ship: `cargo test` builds one that never rounds a float.
    """
    here = {"workspace": str(on.project), "flow": "./f.py"}
    on.settings(NUMBERS.replace("{here}", here["workspace"]))
    client = on.start()
    client.call("settings.get", **here)
    params = {
        "x": 9.034667692057475,
        "y": [0.12345678901234568, {"z": 1.7976931348623157e308}],
        "over": 2**63,
        "most": 2**64 - 1,
        "least": -(2**63),
    }
    client.call("settings.set", **here, remembered={"agents": {}, "params": params})


@case()
def unreadable(on: Side) -> None:
    """A file somebody left half-edited is read as nothing."""
    on.settings("[unended\n")
    client = on.start()
    client.call("settings.get")
    client.call("machines.list")
    client.call("workspaces.list")


def _sequence(on: Side, seed: int) -> None:
    """Sets and forgets, any after any: each leaves the text the other side leaves."""
    pick = random.Random(seed)  # noqa: S311 -- a script to run again, not a secret
    on.settings(pick.choice(["", HAND, FULL, HAND + FULL]))
    client = on.start()
    places = [on.project / one for one in ("a", "b.c", "d e")]
    for one in places:
        one.mkdir()
    agents = ["claude/opus", "claude@work/x:high", "council", "codex/a/b:c:low"]
    text = ["", "x", 'a "b"', "two\nlines", "é", "back\\slash"]

    def value(deep: int = 0) -> Any:
        kinds: list[Any] = [True, False, 0, -7, 1.5, 1e30, *text]
        if deep < 3:
            kinds.append({pick.choice(["k", "k.l", "m n"]): value(deep + 1)})
            kinds.append([value(deep + 1) for _ in range(pick.randrange(3))])
        return pick.choice(kinds)

    def setup() -> dict[str, Any]:
        said: dict[str, Any] = {
            "agents": {role: pick.choice(agents) for role in pick.sample("abc", 2)}
        }
        some = {
            "envs": {"box": pick.choice(["ssh@lab/x", "local/y"])},
            "params": {name: value() for name in pick.sample("pqr", pick.randrange(4))},
            "budget": pick.choice(
                [{}, {"cost": 2}, {"duration": "PT90M", "graceful": False}]
            ),
            "profile_flow": pick.random() < 0.5,
            "backup": pick.choice([None, [], ["box"]]),
        }
        return said | {name: some[name] for name in pick.sample(sorted(some), 2)}

    def members() -> dict[str, Any]:
        some: dict[str, Any] = {
            "details": pick.random() < 0.5,
            "reports": pick.random() < 0.5,
            "every_epic": pick.random() < 0.5,
            "harness_sessions": pick.random() < 0.5,
            "prefer": pick.choice(["native", "flow"]),
            "chat": pick.choice(["claude/opus", "claude@work/x:high"]),
            "ai_chan": pick.choice(["", "claude/opus:max"]),
            "listen": pick.choice([[], ["p2p"], ["tcp://127.0.0.1:0", "p2p"]]),
            "look": {"theme": pick.choice(text)},
            "notifications": {"system": pick.random() < 0.5},
            "ice_servers": pick.choice(
                [[], [{"urls": "stun:a"}, {"urls": ["turn:b"]}]]
            ),
            "backup": {
                "targets": [
                    {"name": name, "url": pick.choice(text[1:]), "policies": ["end"]}
                    for name in pick.sample(["one", "two", "box"], pick.randrange(4))
                ]
            },
        }
        return {
            name: some[name] for name in pick.sample(sorted(some), pick.randrange(1, 4))
        }

    for _ in range(12):
        where = str(pick.choice(places))
        match pick.randrange(6):
            case 0:
                client.call("settings.forget", workspace=where)
            case 1:
                client.call("workspaces.add", workspace=where)
            case 2:
                client.call("workspaces.forget", workspace=where)
            case 3:
                flow = pick.choice(["./f.py", "~/g:main", "git+https://h/x#y"])
                client.call(
                    "settings.set", workspace=where, flow=flow, remembered=setup()
                )
            case _:
                client.call("settings.set", workspace=where, **members())
        at = on.config / "hmz/settings.toml"
        on.says("settings.toml", at.read_text())


@case()
def sequence_one(on: Side) -> None:
    _sequence(on, 1)


@case()
def sequence_two(on: Side) -> None:
    _sequence(on, 2)


@case()
def sequence_three(on: Side) -> None:
    _sequence(on, 3)
