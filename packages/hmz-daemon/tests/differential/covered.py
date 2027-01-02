"""What of `protocol/daemon` the goldens hold, and what no case of them ever sees.

    python3 packages/hmz-daemon/tests/differential/covered.py [golden]

The goldens are what the daemon is held to: a method that is only ever refused in them, an error
declared and never answered, and a member of a message that is empty wherever it is told are each
held by nothing here. Each is said, but those of :data:`NEVER`, which cannot be had from the daemon
by any case, with why.

Exit status: 0 where nothing is left that is not explained, 1 where something is.
"""

from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterator

HERE = Path(__file__).parent
CONTRACT = json.loads(
    (HERE.parents[3] / "protocol/daemon/openrpc.json").read_text(encoding="utf-8")
)

#: Of every method, and said by none of its own: what no request, no JSON of its schema and no
#: whole line are answered with, and a call given up. The cases of `session` hold them.
OF_ALL = {"InvalidRequest", "InvalidParams", "InternalError", "Cancelled", "TooLarge"}

#: What a subscription is told, each by the `type` of its messages.
KINDS = [
    "welcome",
    "live",
    "gone",
    "started",
    "opened",
    "event",
    "asked",
    "answered",
    "withdrawn",
    "shown",
    "said",
    "unsaid",
    "refused",
    "unheld",
    "dropped",
    "shell",
    "printed",
    "notice",
    "stopping",
    "ended",
    "env_used",
    "clients",
    "claims",
    "away",
    "run",
    "sessions",
    "calls",
    "waiting",
    "pending",
    "usage",
    "board",
    "envs",
    "figures",
    "term",
    "term_exit",
]

#: What is said by one word of a few, by where it is said.
WORDS = {
    "ended.how": ("done", "stopped", "budget", "refused", "failed", "crashed"),
    "ended.error": ("DurationExceeded", "CostExceeded", "OutputTokensExceeded", "EnvCommandFailed"),
    "withdrawn.why": ("away", "over"),
    "dropped.because": ("stopped", "ended"),
    "asked.mode": ("ask", "listen"),
    "notice of": ("done", "failed", "stopped", "asked", "listening"),
    "context of": ("markdown", "code", "diff", "table", "image", "json", "chart"),
    "gone.why": (
        "let go", "the host was closed", "too far behind; attach again", "the host went away",
        "out of Ai-chan's scope",
    ),
}  # fmt: skip

#: Members of a message there only where something is said with them, by its `type`.
AT_TIMES = {"ended": ("fields.own", "fields.returncode")}

#: What no case can have, by a pattern of the lines below, and why.
NEVER = {
    r"epic\.board never succeeds|board\.items .*": "no epic has a board: nothing "
    "gives one to who it asks, and a board is refused of any other (case `talks-board`)",
    r"rpc\.discover never succeeds": "it answers with the contract of the daemon asked: held "
    "to `protocol/daemon` by the case `session-discovered`",
    r"session\.cancel never succeeds": "it is a notification, which nothing answers: what "
    "becomes of the call given up is in the case `session-given-up`",
    r"(btw\.(list|leave)|runs\.(list|usage|attempt)|flows\.list|settings\.forget"
    r"|chat\.(harness\.)?list) is never refused 404": "declared of all that take a workspace: "
    "these take one whose directory has gone, and look nothing else up",
    r"(files\.create|chat\.(get|fork|archive|unarchive|delete|harness\.adopt)) is never "
    r"refused 400": "declared of its family: nothing it is told is refused as a value",
    r"chat\.(get|list|harness\.(list|get)) is never refused 409": "declared of its family: "
    "what only reads conflicts with nothing",
    r"hosts\.env\.list is never refused 404": "declared of its family: it names no environment",
    r"opened\.harness .*": "only of a session asked to have its harness on, or off, the machine of "
    "its work, as a flow asks for (src/harness/tests/regained.rs)",
    r"opened\.person .*": "what a person is asked in is told by `asked`: only an agent opens one",
    r"accounts\.models is never refused 400": "an account that is not there answers 404",
    r"epic\.(face|status) is never refused 409": "only where the link to its host closes "
    "between the look-up and the call: by the next one the subscription has gone, 410",
    r"(hosts\.open|epic\.attach) is never refused 503": "only where a runner cannot be "
    "started, in words of the system's own (src/hosts/tests.rs)",
    r"live\.elided .*|gone\.why is never 'too far behind; attach again'": "takes 32 MiB of "
    "history or a client that reads none of it (tests/runners.rs, src/host/tests.rs)",
    r"gone\.why is never \"out of Ai-chan's scope\"": "told only over her own link, whose "
    "tools attach to nothing (src/hosts/tests/attaching.rs)",
    r"folders\.(trust|distrust) is never refused 503": "only of a machine `env` names that cannot "
    "be reached, which no case has",
    r"folders\.(trust|distrust) is never refused 403": "only to Ai-chan, whose cases need "
    "bubblewrap to be recorded (tests/aichan.rs: a_conversation_is_held_to_its_workspace)",
}

#: What Ai-chan is told of a call refused her, 403 over the link her tools ask it on.
HERS = re.compile(
    r"failed: Refused: (?:([\w.]+) is out of Ai-chan's scope: |Ai-chan cannot call ([\w.]+)\.)"
)


def empty(value: object) -> bool:
    return value is None or value is False or value in ("", [], {}, 0)


def members(one: dict[str, Any], at: str = "") -> Iterator[tuple[str, object]]:
    """Every member of a message, and of what is in it, by where it is."""
    for name, value in one.items():
        yield f"{at}{name}", value
        if at.count(".") > 1 or name in ("params", "names", "agents", "text", "value"):
            continue
        for row in value if isinstance(value, list) else [value]:
            if isinstance(row, dict):
                yield from members(row, f"{at}{name}.")


class Held:
    """What some goldens hold."""

    def __init__(self, goldens: Path) -> None:
        self.succeeded: set[str] = set()
        self.refused: dict[str, set[int]] = collections.defaultdict(set)
        self.told: dict[str, dict[str, bool]] = collections.defaultdict(dict)
        self.words: dict[str, set[str]] = collections.defaultdict(set)
        for at in sorted(goldens.glob("*.json")):
            said = json.loads(at.read_text(encoding="utf-8"))
            for one in said["calls"]:
                self._called(one)
            for sub in said["told"]:
                for message in (*sub["records"], *sub["stands"].values()):
                    self._takes(message)

    def _called(self, one: dict[str, Any]) -> None:
        if "case" in one:
            if one["case"] == "refused":
                for method, ways in one["found"].items():
                    self._swept(method, ways)
            elif asked := re.match(r"\d+ ([\w.]+) \[", one["case"]):
                # One of a list of calls, kept as what it asked and was answered.
                found = one["found"]
                error = found.get("error") if isinstance(found, dict) else None
                if isinstance(error, dict) and "code" in error:
                    self.refused[asked[1]].add(error["code"])
                else:
                    self.succeeded.add(asked[1])
            else:
                self._within(one["found"])
        elif "method" in one and "error" in one:
            self.refused[one["method"]].add(one["error"]["code"])
        elif "method" in one:
            self.succeeded.add(one["method"])
            self._within(one.get("result"))

    def _swept(self, method: str, ways: dict[str, Any]) -> None:
        for said in ways.values():
            text = said.get("refused", said) if isinstance(said, dict) else said
            if isinstance(text, str) and (code := re.match(r"-?\d+(?= )", text)):
                self.refused[method].add(int(code[0]))

    def _within(self, found: object) -> None:
        """Takes the messages a case kept as it was told them."""
        if isinstance(found, dict):
            if found.get("type") in KINDS:
                self._takes(found)
            for one in found.values():
                self._within(one)
        elif isinstance(found, list):
            for one in found:
                self._within(one)

    def _takes(self, message: dict[str, Any]) -> None:
        kind = message.get("type", "")
        if kind == "event" and (hers := HERS.match(str(message["text"]))):
            self.refused[hers[1] or hers[2]].add(403)
        for at, value in members(message):
            self.told[kind][at] = self.told[kind].get(at, False) or not empty(value)
            if f"{kind}.{at}" in WORDS:
                self.words[f"{kind}.{at}"].add(str(value))
            if at == "context.kind":
                self.words["context of"].add(str(value))
        if isinstance(notice := message.get("notice"), dict):
            self.words["notice of"].add(notice["kind"])

    def lacks(self) -> Iterator[str]:
        """What the contract has and they do not, a line each."""
        errors = CONTRACT["components"]["errors"]
        for method in CONTRACT["methods"]:
            name = method["name"]
            if name not in self.succeeded:
                yield f"{name} never succeeds"
            for one in method.get("errors", ()):
                called = one["$ref"].rpartition("/")[2]
                code = errors[called]["code"]
                if called not in OF_ALL and code not in self.refused[name]:
                    yield f"{name} is never refused {code}"
        for kind in KINDS:
            if kind not in self.told:
                yield f"{kind} is never told"
            for at, full in self.told[kind].items():
                if not full:
                    yield f"{kind}.{at} is empty wherever it is told"
        for kind, ats in AT_TIMES.items():
            for at in ats:
                if at not in self.told[kind]:
                    yield f"{kind}.{at} is never told"
        for at, words in WORDS.items():
            for word in words:
                if word not in self.words[at]:
                    yield f"{at} is never {word!r}"


def main() -> int:
    goldens = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "golden"
    left, met = [], collections.Counter[str]()
    for line in Held(goldens).lacks():
        why = next((one for one in NEVER if re.fullmatch(one, line)), None)
        if why is None:
            left.append(line)
        else:
            met[why] += 1
    # One that is had after all is no longer explained away.
    left += [f"no longer so: {one}" for one in NEVER if one not in met]
    print("\n".join([*left, f"{len(left)} left, {met.total()} explained"]))
    return 1 if left else 0


if __name__ == "__main__":
    raise SystemExit(main())
