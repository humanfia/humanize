"""What each accounted thread of one Codex app server spent, response by response.

Where strict cost caps take what is accounted, an accounted thread's turns are counted from two
things Codex keeps of every response, and settled once each turn completes:

- the live completion, `rawResponse/completed`, which reaches a client that opted into raw
  events (`capabilities.experimentalApi` and `thread/start` `experimentalRawEvents`): the
  response's id and, where it said one, its usage. Charged as it lands, once per completion,
  at the model and service tier the turn asked for (the event names no model);
- the record, a `token_usage_record` row in the thread's rollout, which Codex writes for every
  response it got back with its usage, a compaction the turn waited for and a response cut off
  incomplete included: its id, its turn, the model it was asked of, and its usage. What the
  records hold beyond what was charged live -- a response no live completion announced, one
  recorded at another model or usage, a second row under one id -- is charged too
  (:meth:`Ledger.owed`), whatever the turn came to: a count under is never what is wanted.

A turn is **settled** (:meth:`Ledger.settle`) when `turn/completed` says it completed, the
rollout holds its `task_complete`, it had a live completion, its live completions and its
records match both ways -- every id announced live has its record and every record of the turn
was announced, with the same usage where the live one said it -- and no Guardian review shows
on the thread, all within the deadline. Anything else leaves it **not known**: a turn that did
not complete, a completion without usage (Codex writes no record of one), a response id named
twice, a record of no live completion, evidence that never came. Nothing is guessed.

Read off codex-cli 0.177.4 (`core/src/session/mod.rs::record_observed_response_completed`,
`record_response_token_usage`), verified against its app server.
"""

from __future__ import annotations

import json
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["DEADLINE", "LIVE", "Ledger", "kinds"]

#: How long after `turn/completed` a turn's records and terminal row may take to be read, in
#: seconds: they are on disk as it arrives, the rollout being written before it is announced,
#: unless the rollout is copied here from another machine.
DEADLINE = 30.0

#: How often the rollout is read again while a turn waits on it, in seconds.
_GLANCE = 0.05

#: What each kind of token is called in the usage Codex states as it goes -- a live completion's,
#: and a `thread/tokenUsage/updated`'s totals -- and in a record's.
LIVE = {
    "input": "inputTokens",
    "output": "outputTokens",
    "cache_read": "cachedInputTokens",
    "cache_write": "cacheWriteInputTokens",
}
_RECORDED = {
    "input": "input_tokens",
    "output": "output_tokens",
    "cache_read": "cached_input_tokens",
    "cache_write": "cache_write_input_tokens",
}

#: Every count a usage states, as a live completion and a record name them: what a record is held
#: to where its live completion said its usage, before either is read as the kinds it is priced
#: by -- two usages pricing alike can still disagree on what they count.
_LIVE_FIELDS = (
    "inputTokens",
    "cachedInputTokens",
    "cacheWriteInputTokens",
    "outputTokens",
    "reasoningOutputTokens",
    "totalTokens",
)
_RECORDED_FIELDS = (
    "input_tokens",
    "cached_input_tokens",
    "cache_write_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
    "total_tokens",
)

#: A usage as one live completion or record states it: every count, and the kinds it is priced by.
type _Said = tuple[tuple[int, ...], dict[str, int]]

#: A record, as read: the response's id, the model it was asked of, and its usage.
type _Record = tuple[str, str, _Said]


def _said(
    usage: Mapping[str, Any], fields: tuple[str, ...], names: Mapping[str, str]
) -> _Said | None:
    """One usage as stated: every count it names, and the kinds it is priced by.

    None for one with a count that is no whole number of tokens, which nothing can price.
    """
    counts: list[int] = []
    for one in fields:
        count = usage.get(one) or 0
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            return None
        counts.append(count)
    return tuple(counts), kinds(usage, names)


def kinds(usage: Mapping[str, Any], names: Mapping[str, str] = LIVE) -> dict[str, int]:
    """One usage Codex states, under the names every kind is counted by here.

    Codex counts the cached reads and the cache writes inside the input; each is taken back out,
    so that the kinds still add up to what crossed the wire: priced as plain input, cached reads
    would put an agent's bill, which is mostly cached reads, several times over the truth, and
    cache writes would go at the plain input's price rather than their own.

    Args:
      usage: The usage, as Codex states it.
      names: What it calls each kind: :data:`LIVE`, or a record's.

    Returns:
      Tokens by kind. A kind it did not state is left out, and a prompt that was wholly cached
      leaves no plain input at all.
    """
    broken = {kind: int(usage.get(named) or 0) for kind, named in names.items()}
    for cached in ("cache_read", "cache_write"):
        part = min(broken[cached], broken["input"])
        broken[cached] = part
        broken["input"] -= part
    return {kind: tokens for kind, tokens in broken.items() if tokens > 0}


@dataclass
class _Thread:
    """One accounted thread: its rollout, what was read of it, and what was announced live."""

    #: Where the server said the rollout is, and where it was found to be read here.
    said: str
    found: Path | None = None
    offset: int = 0
    tail: bytes = b""
    #: Each record read, by turn, in the order written.
    records: dict[str, list[_Record]] = field(default_factory=dict[str, list[_Record]])
    #: How many of each turn's records :meth:`Ledger.owed` has already gone through.
    taken: dict[str, int] = field(default_factory=dict[str, int])
    #: The turns the rollout says are over.
    complete: set[str] = field(default_factory=set[str])
    #: Whether the rollout shows a Guardian review's response, or a record that names no
    #: response or no model, or states a count that is no whole number, which nothing can
    #: pair or price.
    guarded: bool = False
    nameless: bool = False
    #: Each live completion, by turn: its response id and usage, None for none said.
    live: dict[str, list[tuple[str, _Said | None]]] = field(
        default_factory=dict[str, list[tuple[str, _Said | None]]]
    )
    #: How often each response id was named, live and in the records, across every turn of
    #: the thread: one response id is one response wherever it is named.
    announced: Counter[str] = field(default_factory=Counter[str])
    written: Counter[str] = field(default_factory=Counter[str])
    #: The model and tier each turn asked for, which its live completions were charged at.
    asked: dict[str, tuple[str, str]] = field(
        default_factory=dict[str, tuple[str, str]]
    )


class Ledger:
    """What each accounted thread of one app server was announced and recorded to spend."""

    def __init__(self, kept: Path | None = None) -> None:
        """Keeps nothing yet.

        Args:
          kept: Where the agent's sessions are kept here, laid out as Codex's home
            (`AgentBase.kept`), whose copy of a rollout is read where there is one: the path
            the server says is its own, which a supervisor may answer from there.
        """
        self._kept = kept
        self._threads: dict[str, _Thread] = {}
        self._lock = threading.Lock()

    def opened(self, thread: str, rollout: str) -> None:
        """Keeps a thread opened with raw events, whose rollout the server says is at `rollout`."""
        with self._lock:
            self._threads[thread] = _Thread(rollout)

    def holds(self, thread: str) -> bool:
        """Whether `thread` is one this ledger keeps: opened on this server with raw events."""
        with self._lock:
            return thread in self._threads

    def began(self, thread: str, turn: str, asked: tuple[str, str]) -> None:
        """Notes the model and tier a turn of the thread asked for, as its start is answered.

        What its records are priced at should they be read after the turn is over, with no
        live completion of it to say.
        """
        with self._lock:
            held = self._threads.get(thread)
            if held is not None:
                held.asked.setdefault(turn, asked)

    def completed(
        self,
        thread: str,
        turn: str,
        response: str,
        usage: Mapping[str, Any] | None,
        asked: tuple[str, str],
    ) -> tuple[dict[str, int] | None, str]:
        """Notes one live completion, and what it is charged as it lands.

        Args:
          thread: Its thread.
          turn: Its turn.
          response: The response's id.
          usage: Its usage as announced, or None for none.
          asked: The model and tier its turn asked for, which it is charged at.

        Returns:
          Its usage to charge now, by kind, or None for none said; and why its turn cannot be
          known from now on, or "": a completion without usage, which no record will ever
          price, one naming no response, or an id named before anywhere on the thread, which
          two responses share -- each charged all the same.
        """
        # A count that is no whole number says no usage anything can price.
        said = None if usage is None else _said(usage, _LIVE_FIELDS, LIVE)
        with self._lock:
            held = self._threads.get(thread)
            if held is None:
                return None if said is None else said[1], ""
            held.asked.setdefault(turn, asked)
            held.live.setdefault(turn, []).append((response, said))
            twice = held.announced[response] > 0
            held.announced[response] += 1
        if said is None:
            return None, f"response {response} completed without saying its usage"
        if not response:
            return said[1], "a response completed naming no id"
        if twice:
            return said[1], f"response id {response} was named twice"
        return said[1], ""

    def settle(
        self, thread: str, turn: str, status: str, deadline: float = DEADLINE
    ) -> str:
        """Whether one turn settled, reading its rollout for up to `deadline` seconds.

        Args:
          thread: Its thread.
          turn: The turn `turn/completed` named.
          status: The status it named.
          deadline: How long to wait for what the rollout has yet to say.

        Returns:
          "" for a turn settled, and otherwise why it is not known, at once where nothing the
          rollout could still say would change it.
        """
        until = time.monotonic() + deadline
        while True:
            why, definite = self._why(thread, turn, status)
            if not why or definite or time.monotonic() >= until:
                return why
            time.sleep(_GLANCE)

    def owed(self, thread: str) -> list[tuple[str, str, dict[str, int], str | None]]:
        """What the thread's records hold beyond what was charged live, once each.

        Read afresh first: a record already on disk is owed whether or not its turn settled.
        Each record is paired, in the order written, with a live completion of its id and its
        turn that was charged: one recorded at the model its turn asked for and at the usage
        announced, count for count, is that completion's. Any other is owed in full, at the
        model it names: a response no live completion announced -- cut off incomplete, say --,
        one recorded at another model or usage, and a row under an id beyond as many as were
        charged.

        Returns:
          Each record owed, as (turn, model, usage by kind, the tier its turn asked for or None
          where no live completion of the turn said), none of them owed again.
        """
        with self._lock:
            held = self._threads.get(thread)
        if held is None:
            return []
        self._read(thread, held)
        with self._lock:
            owed: list[tuple[str, str, dict[str, int], str | None]] = []
            for turn, rows in held.records.items():
                first = held.taken.get(turn, 0)
                charged = [
                    (one, usage) for one, usage in held.live.get(turn, ()) if usage
                ]
                model, tier = held.asked.get(turn, (None, None))
                for nth in range(first, len(rows)):
                    response, named, usage = rows[nth]
                    before = sum(1 for one, _, _ in rows[:nth] if one == response)
                    paired = [said for one, said in charged if one == response]
                    if (
                        before < len(paired)
                        and paired[before][0] == usage[0]
                        and named == model
                    ):
                        continue
                    owed.append((turn, named, usage[1], tier))
                held.taken[turn] = len(rows)
            return owed

    def _why(self, thread: str, turn: str, status: str) -> tuple[str, bool]:
        """Why `turn` is not settled now, reading what more its rollout says.

        Returns:
          The reason, "" for none; and whether it holds whatever the rollout says later.
        """
        with self._lock:
            held = self._threads.get(thread)
        if held is None:
            return "its thread was not opened with raw events", True
        readable = self._read(thread, held)
        if status != "completed":
            # Read all the same, for its records: they are charged whatever it came to.
            return f"its turn ended {status}", True
        with self._lock:
            live = list(held.live.get(turn, ()))
            records = list(held.records.get(turn, ()))
            complete = turn in held.complete
            guarded, nameless = held.guarded, held.nameless
            thread_wide = held.announced + held.written
        if guarded:
            return "a Guardian review spent on its thread", True
        if nameless:
            return (
                "a record on its thread names no response, no model or no whole count",
                True,
            )
        if any(usage is None for _, usage in live):
            return "a response completed without saying its usage", True
        if any(not one for one, _ in live):
            return "a response completed naming no id", True
        announced = Counter(one for one, _ in live)
        written = Counter(one for one, _, _ in records)
        if any(count > 1 for count in (*announced.values(), *written.values())) or any(
            thread_wide[one] > announced[one] + written[one]
            for one in announced | written
        ):
            return "a response id was named twice", True
        if not live:
            return "no response of it completed live", False
        if not readable:
            return "its rollout cannot be read here", False
        if not complete:
            return "its rollout does not say it is over", False
        if missing := sorted(set(announced) - set(written)):
            return f"no record of {', '.join(missing)}", False
        if unannounced := sorted(set(written) - set(announced)):
            # For good: a turn's responses are all announced before it is said to complete.
            return f"{', '.join(unannounced)} recorded but never announced", True
        said = {one: usage[0] for one, usage in live if usage is not None}
        for response, _, usage in records:
            if said.get(response) != usage[0]:
                return f"{response} was recorded at another usage than announced", True
        return "", True

    def _read(self, thread: str, held: _Thread) -> bool:
        """Reads what more the thread's rollout says; False where it cannot be read yet."""
        if held.found is None:
            held.found = self._found(thread, held.said)
            if held.found is None:
                return False
        try:
            with held.found.open("rb") as rollout:
                rollout.seek(held.offset)
                fresh = rollout.read()
        except OSError:
            return False
        with self._lock:
            held.offset += len(fresh)
            lines = (held.tail + fresh).split(b"\n")
            held.tail = lines.pop()
            for line in lines:
                _row(held, line)
        return True

    def _found(self, thread: str, said: str) -> Path | None:
        """Where a thread's rollout is read here: its copy where sessions are kept, or as said."""
        if self._kept is not None:
            for one in sorted(self._kept.glob(f"sessions/**/rollout-*{thread}.jsonl")):
                return one
        return Path(said) if said and Path(said).is_file() else None


def _row(held: _Thread, line: bytes) -> None:
    """Takes one rollout row in: a record, a turn's end, or a Guardian review's response.

    A row is written bare or inside an envelope, as everywhere else Codex's rollout is read.
    """
    try:
        row: object = json.loads(line)
    except ValueError:
        return
    if not isinstance(row, dict):
        return
    said = cast("dict[str, Any]", row)
    envelope = cast("dict[str, Any]", said.get("envelope") or {})
    payload = cast(
        "dict[str, Any]", said.get("payload") or envelope.get("payload") or {}
    )
    if said.get("type") == "token_usage_record":
        usage = cast("dict[str, Any]", payload.get("usage") or {})
        response = str(payload.get("response_id") or "")
        model = str(payload.get("model") or "")
        said = _said(usage, _RECORDED_FIELDS, _RECORDED)
        held.nameless = held.nameless or not response or not model or said is None
        if said is None:
            return
        held.written[response] += 1
        held.records.setdefault(str(payload.get("turn_id") or ""), []).append(
            (response, model, said)
        )
    elif payload.get("type") == "task_complete":
        held.complete.add(str(payload.get("turn_id") or ""))
    elif payload.get("type") == "raw_response_completed" and payload.get("guardian"):
        held.guarded = True
