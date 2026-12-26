"""When a turn is tried again where it failed, and what a coding agent is started with there."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from . import case
from .routes import NAMED, chatted, flowed, goes, limited, program, taken

if TYPE_CHECKING:
    from sides import Side

ONE, TWO = [("a", "one")], [("a", "one"), ("a", "two")]


def patient(name: str, tries: int, policy: str = "none", more: str = "") -> str:
    """A nous that says how often it is tried again, and after what wait."""
    return f'[nous."{name}"]\ntries = {tries}\npolicy = "{policy}"\n{more}'


@case(drives=True, differs=NAMED)
def where_it_failed(on: Side) -> None:
    """As often as its nous says, or as a failure of its kind is owed whatever that says."""
    on.settings(
        patient("claude/m-odd", 2)
        + patient("claude/m-refused", 2)
        + patient("claude/m-crashed", 0)
        + patient("claude/m-killed", 2, "constant")
        + "".join(
            f'[nous.v-{way}]\ngraph = ["claude/m-{way}", "claude/m-good"]\n'
            for way in ("odd", "refused", "crashed", "killed")
        )
    )
    client, sub = flowed(on)
    for way in ("odd", "refused", "crashed", "killed"):
        # Each start of one that is killed is waited for a while.
        goes(client, sub, f"v-{way}", ONE if way == "killed" else TWO)
    taken(on)


@case(drives=True, differs=NAMED)
def the_whole_nous(on: Side) -> None:
    """One walked again from where it starts, as often as it says or until time is short.

    Time is short where the next wait, of a second, would end too late.
    """
    on.settings(
        patient("alone", 2, more='graph = ["claude/m-odd"]\n')
        + patient("both", 1, more='graph = ["claude/m-odd", "claude/m-crashed"]\n')
        + patient("held", 2, more='graph = ["claude/m-odd", "claude/m-refused"]\n')
        + patient("late", 5, "constant", 'timeout = 0.9\ngraph = ["claude/m-odd"]\n')
        + '[nous.v]\ngraph = ["both", "claude/m-good"]\n'
    )
    client, sub = flowed(on)
    for name in ("alone", "both", "held", "late", "v"):
        goes(client, sub, name, ONE)
    taken(on)


@case(drives=True, differs=NAMED)
def of_a_chat(on: Side) -> None:
    """Said to who has the chat as to who follows an epic."""
    on.settings(patient("claude/m-odd", 1, more='then = "claude/m-good"\n'))
    chatted(on, "claude/m-odd", "two")


#: The daemon itself is told of its Python this way, and all it is started with is an agent's too.
OWN_PYTHON = {
    r"/calls/\d+/found/\d+/1/HMZ_PYTHON": (
        (
            "a variable of this daemon's own (hmz-daemon.1), which a coding agent is given as "
            "the whole of what its driver is started with (`env.read` of "
            "protocol/harnessdriver/effects.yaml)"
        ),
        "<python>",
    )
}

#: A directory made for one start alone, named by chance.
MADE = re.compile(r"\bhmz\.[a-z0-9_]{8}\b")

#: What the stand-in was started with.
ENVIRONS = """
with (own / "environ.log").open("a") as kept:
    kept.write(json.dumps([model, dict(sorted(os.environ.items()))]) + "\\n")
"""


@case(
    drives=True,
    differs=NAMED | OWN_PYTHON,
    unrecorded="what the user's shell sets is a daemon's too, and another on each machine",
)
def environs(on: Side) -> None:
    """What a coding agent is started with at each route, by the account it is run as."""
    on.settings(
        limited("claude@key/m")
        + '[nous.v]\ngraph = ["claude/m-refused", "claude@key/m", "claude@own/m", '
        + '"claude/m-good"]\n'
    )
    on.env |= {
        "ANTHROPIC_API_KEY": "sk-ambient-refused",
        "ANTHROPIC_BASE_URL": "http://127.0.0.1:1",
        "AWS_REGION": "ambient",
        "HMZ_ODD": "said",
    }
    client, sub = flowed(on)
    source = program().replace(
        "\nfor line in sys.stdin:\n", f"\n{ENVIRONS}\nfor line in sys.stdin:\n"
    )
    assert ENVIRONS in source
    on.program("claude", source)
    key = {"cli": "claude", "name": "key", "way": "key"}
    client.call("accounts.create", **key, answers={"ANTHROPIC_API_KEY": "sk-refused"})
    own = {"cli": "claude", "name": "own", "way": "env"}
    said = {"ANTHROPIC_AUTH_TOKEN": "x-refused", "HMZ_ODD": "", "AWS_REGION": "own"}
    client.call(
        "accounts.create", **own, answers={**said, "ANTHROPIC_API_KEY": "sk-refused"}
    )
    goes(client, sub, "v", ONE)
    for at in sorted(on.root.rglob("environ.log")):
        said = MADE.sub("hmz.<made>", at.read_text())
        lines = [json.loads(one) for one in said.splitlines()]
        on.says("what each was started with", lines)
        at.unlink()
    taken(on)
    providers = on.data / "hmz/providers"
    on.says(
        "the directories of the accounts",
        [
            [str(one.relative_to(providers)), oct(one.stat().st_mode & 0o777)]
            for one in [providers, *sorted(providers.rglob("*"))]
            if one.is_dir()
        ],
    )
