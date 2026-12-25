"""`Hmz().nous`: the nous a daemon has written, read and written through `nous.*` alone."""

from __future__ import annotations

import copy
from typing import Any, Self

import pytest

from hmz.sdk._internal.model import Refused
from hmz.sdk._internal.model.nous import Graph, Node, Nous
from hmz.sdk.families.nous import Nous as Family
from hmz.sdk.nous import NousBook

CAREFUL: dict[str, Any] = {
    "start": "n1",
    "nodes": [
        {
            "id": "n1",
            "use": "claude/opus",
            "balance": "",
            "among": [],
            "spread": 0,
            "on": {"*": "n2"},
        },
        {
            "id": "n2",
            "use": "claude/haiku",
            "balance": "",
            "among": [],
            "spread": 0,
            "on": {},
        },
    ],
}

BOOK: dict[str, Any] = {
    "nous": [
        {
            "name": "careful",
            "virtual": True,
            "tries": 2,
            "policy": "linear",
            "timeout": 0.0,
            "graph": CAREFUL,
            "then": None,
        },
        {
            "name": "claude/opus",
            "virtual": False,
            "tries": 1,
            "policy": "exponential-jitter",
            "timeout": 5.0,
            "graph": None,
            "then": {
                "start": "n1",
                "nodes": [
                    {
                        "id": "n1",
                        "use": "",
                        "balance": "shuffle",
                        "among": [{"nous": "codex/gpt", "weight": 2}],
                        "spread": 1,
                        "on": {},
                    }
                ],
            },
        },
    ],
    "policies": [
        {"name": "none", "about": "at once"},
        {"name": "linear", "about": "longer each time"},
        {"name": "exponential-jitter", "about": "doubling, at random"},
    ],
    "default": "exponential-jitter",
    "strategies": [{"name": "shuffle", "about": "at random"}],
    "faults": ["throttled", "retired", "*"],
    "concrete": ["claude/opus"],
    "scanning": False,
}


class Daemon:
    """A daemon's `nous.*`, answering one book, and every session opened to it."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.opened = self.closed = 0
        self.refuse: Refused | None = None

    def connect(self) -> Session:
        self.opened += 1
        return Session(self)


class Session:
    """One session with the daemon, as `Client` is one."""

    def __init__(self, daemon: Daemon) -> None:
        self.daemon = daemon
        self.nous = Family(self)  # pyright: ignore[reportArgumentType]

    def call(
        self,
        method: str,
        params: dict[str, Any],
        *,
        idem: str | None = None,
        seconds: float | None = None,
    ) -> dict[str, Any]:
        del idem, seconds
        self.daemon.asked.append((method, params))
        if self.daemon.refuse is not None:
            raise self.daemon.refuse
        said = copy.deepcopy(BOOK)
        if method == "nous.rename":
            for one in said["nous"]:
                if one["name"] == params["name"]:
                    one["name"] = params["to"]
        return said

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.daemon.closed += 1


@pytest.fixture
def daemon() -> Daemon:
    return Daemon()


@pytest.fixture
def book(daemon: Daemon) -> NousBook:
    return NousBook(daemon.connect)  # pyright: ignore[reportArgumentType]


def test_making_one_reaches_no_daemon(daemon: Daemon) -> None:
    NousBook(daemon.connect)  # pyright: ignore[reportArgumentType]
    assert daemon.opened == 0


def test_all_is_what_nous_list_answers_each_in_a_session_closed(
    book: NousBook, daemon: Daemon
) -> None:
    every = book.all()
    assert daemon.asked == [("nous.list", {})]
    assert (daemon.opened, daemon.closed) == (1, 1)
    careful, opus = every
    assert careful == Nous(
        "careful",
        2,
        "linear",
        0.0,
        Graph(
            "n1",
            (
                Node("n1", use="claude/opus", on=(("*", "n2"),)),
                Node("n2", use="claude/haiku"),
            ),
        ),
        None,
    )
    assert careful.virtual
    assert not opus.virtual
    assert opus.then == Graph(
        "n1", (Node("n1", balance="shuffle", among=(("codex/gpt", 2),), spread=1),)
    )


def test_the_words_a_nous_is_written_with_are_the_daemons(book: NousBook) -> None:
    assert book.default == "exponential-jitter"
    assert [one.name for one in book.policies()] == [
        "none",
        "linear",
        "exponential-jitter",
    ]
    linear = book.named("linear")
    assert linear is not None
    assert linear.about == "longer each time"
    assert book.named("never") is None
    assert [(one.name, one.about) for one in book.strategies()] == [
        ("shuffle", "at random")
    ]
    assert book.faults() == ("throttled", "retired", "*")


def test_a_strategy_is_not_added_from_a_program() -> None:
    assert not hasattr(NousBook, "strategy")


@pytest.mark.parametrize(
    ("said", "read"),
    [
        ("claude/opus", "claude/opus"),
        ("  claude@work/opus:high ", "claude@work/opus:high"),
        ("claude/opus:auto", "claude/opus"),
        ("ollama/qwen3:latest:auto", "ollama/qwen3:latest:auto"),
        ("careful", "careful"),
        ("not a nous", ""),
        ("claude@/opus", ""),
        ("claude/", ""),
    ],
)
def test_reads_spells_a_nous_asking_nobody(
    book: NousBook, daemon: Daemon, said: str, read: str
) -> None:
    assert book.reads(said) == read
    assert daemon.opened == 0


def test_spec_puts_the_four_together(book: NousBook) -> None:
    assert (
        book.spec("codex", "gpt-5.6-sol", "work", "high")
        == "codex@work/gpt-5.6-sol:high"
    )
    assert book.spec("claude", "opus") == "claude/opus"


def test_graph_reads_every_shape_and_shown_carries_it(book: NousBook) -> None:
    chain = book.graph(["claude/opus", "claude/haiku"])
    assert chain is not None
    assert book.shown(chain) == CAREFUL
    assert book.graph(CAREFUL) == chain
    assert book.graph("claude/opus") == Graph("n1", (Node("n1", use="claude/opus"),))
    assert book.graph(None) is None
    assert book.shown(None) is None
    balanced = book.graph(
        {
            "start": "b",
            "nodes": {
                "b": {
                    "balance": "shuffle",
                    "among": ["x/a", {"nous": "y/b", "weight": 3}],
                }
            },
        }
    )
    assert balanced == Graph(
        "b", (Node("b", balance="shuffle", among=(("x/a", 1), ("y/b", 3))),)
    )
    with pytest.raises(TypeError):
        book.graph(3)


def test_rule_falls_back_to_the_nous_without_its_effort(book: NousBook) -> None:
    assert book.rule("claude/opus:high").tries == 1
    assert book.rule("claude/opus:high").name == "claude/opus:high"
    assert book.rule("codex/gpt") == Nous("codex/gpt")


def test_entry_walks_to_the_first_concrete_nous(book: NousBook) -> None:
    assert book.entry("careful") == "claude/opus"
    assert book.entry("claude/haiku") == "claude/haiku"
    with pytest.raises(ValueError, match="no nous written down"):
        book.entry("nobody")


def test_check_refuses_what_put_would_and_writes_nothing(
    book: NousBook, daemon: Daemon
) -> None:
    made = book.check(
        Nous("fast", graph=Graph("n1", (Node("n1", use="claude/opus:auto"),)))
    )
    assert made.graph == Graph("n1", (Node("n1", use="claude/opus"),))
    with pytest.raises(ValueError, match="needs a graph"):
        book.check(Nous("fast"))
    with pytest.raises(ValueError, match="no nous written down"):
        book.check(Nous("fast", graph=Graph("n1", (Node("n1", use="ghost"),))))
    with pytest.raises(ValueError, match="comes round"):
        book.check(
            Nous("careful", graph=Graph("n1", (Node("n1", use="careful"),))), among=[]
        )
    with pytest.raises(ValueError, match="no fault class"):
        book.checked("x", Graph("n1", (Node("n1", use="a/b", on=(("melted", "n1"),)),)))
    with pytest.raises(ValueError, match="no strategy"):
        book.checked(
            "x", Graph("n1", (Node("n1", balance="greedy", among=(("a/b", 1),)),))
        )
    assert all(method == "nous.list" for method, _ in daemon.asked)


def test_write_sends_the_nous_whole_and_answers_it_as_written(
    book: NousBook, daemon: Daemon
) -> None:
    made = book.write("careful", graph=["claude/opus", "claude/haiku"], tries=2)
    assert daemon.asked == [
        (
            "nous.set",
            {
                "name": "careful",
                "tries": 2,
                "timeout": 0.0,
                "graph": CAREFUL,
            },
        )
    ]
    assert made == book.all()[0]


def test_put_of_one_saying_nothing_is_answered_as_given(
    book: NousBook, daemon: Daemon
) -> None:
    made = book.put(Nous("codex/gpt:auto", policy=""))
    assert daemon.asked[0][0] == "nous.set"
    assert made == Nous("codex/gpt", policy="exponential-jitter")


def test_retrying_and_then_write_over_what_is_written(
    book: NousBook, daemon: Daemon
) -> None:
    book.retrying("claude/opus", 3, "none", 9.0)
    sent = daemon.asked[-1]
    assert sent[0] == "nous.set"
    assert sent[1]["tries"] == 3
    assert sent[1]["policy"] == "none"
    assert sent[1]["timeout"] == 9.0
    assert sent[1]["then"]["nodes"][0]["balance"] == "shuffle"
    book.then("claude/opus", "claude/haiku")
    assert daemon.asked[-1][1]["then"] == {
        "start": "n1",
        "nodes": [
            {
                "id": "n1",
                "use": "claude/haiku",
                "balance": "",
                "among": [],
                "spread": 0,
                "on": {},
            }
        ],
    }
    book.then("claude/opus", None)
    assert "then" not in daemon.asked[-1][1]


def test_a_refusal_is_a_value_error(book: NousBook, daemon: Daemon) -> None:
    daemon.refuse = Refused("bad", code=400)
    with pytest.raises(ValueError, match="bad"):
        book.write("x/y", policy="never")


def test_renamed_asks_nous_rename(book: NousBook, daemon: Daemon) -> None:
    made = book.renamed(" careful ", "wary")
    assert daemon.asked == [("nous.rename", {"name": "careful", "to": "wary"})]
    assert made.name == "wary"
    assert made.virtual


def test_clear_is_whether_there_was_one(book: NousBook, daemon: Daemon) -> None:
    assert book.clear("claude/opus:auto")
    assert daemon.asked == [("nous.clear", {"name": "claude/opus"})]
    daemon.refuse = Refused("nothing", code=404)
    assert not book.clear("codex/gpt")
    daemon.refuse = Refused("still named", code=400)
    with pytest.raises(ValueError, match="still named"):
        book.clear("careful")
