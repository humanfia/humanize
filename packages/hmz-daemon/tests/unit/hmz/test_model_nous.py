"""`hmz.model.nous`: a nous written down, its graphs, and how both are carried."""

from __future__ import annotations

import pytest

from hmz.daemon._internal.model.nous import (
    ANY,
    DEFAULT,
    POLICIES,
    STRATEGIES,
    Graph,
    Node,
    Nous,
    bare,
    chain,
    comes_round,
    counted,
    graph_of,
    loops,
    named,
    names_of,
    shown,
    spec,
    written,
)


def test_policies_and_strategies_are_named_once() -> None:
    for names in ([one.name for one in POLICIES], [one.name for one in STRATEGIES]):
        assert len(names) == len(set(names))
    assert named(DEFAULT) is not None
    assert named("never-heard-of-it") is None
    assert STRATEGIES[0].name == "shuffle"


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (("claude", "claude-opus-5"), "claude/claude-opus-5"),
        (("claude", "claude-opus-5", "work"), "claude@work/claude-opus-5"),
        (("claude", "claude-opus-5", "work", "high"), "claude@work/claude-opus-5:high"),
        (("claude", "claude-opus-5", "", "auto"), "claude/claude-opus-5"),
        (("kimi", "moonshot/kimi-k3"), "kimi/moonshot/kimi-k3"),
        (("opencode", "ollama/qwen3:latest"), "opencode/ollama/qwen3:latest:auto"),
        (
            ("opencode", "ollama/qwen3:latest", "", "auto"),
            "opencode/ollama/qwen3:latest:auto",
        ),
        (
            ("opencode", "ollama/qwen3:latest", "", "high"),
            "opencode/ollama/qwen3:latest:high",
        ),
    ],
)
def test_spec(args: tuple[str, ...], said: str) -> None:
    assert spec(*args) == said


def test_a_graph_reads_every_shape_it_is_written_in() -> None:
    assert graph_of("codex/b") == chain(["codex/b"])
    assert graph_of(["codex/b", "grok/c"]) == chain(["codex/b", "grok/c"])
    assert graph_of(None) is None
    listed = graph_of(
        {
            "start": "p",
            "nodes": [
                {
                    "id": "p",
                    "balance": "cost",
                    "among": ["kimi/x", {"nous": "opencode/y", "weight": 3}],
                }
            ],
        }
    )
    assert listed == Graph(
        "p", (Node("p", balance="cost", among=(("kimi/x", 1), ("opencode/y", 3))),)
    )
    with pytest.raises(TypeError):
        graph_of(7)


def test_a_chain_is_nodes_each_going_on_to_the_next_on_any_fault() -> None:
    made = chain(["codex/b", "grok/c"])
    assert made is not None
    assert made == Graph(
        "n1", (Node("n1", use="codex/b", on=((ANY, "n2"),)), Node("n2", use="grok/c"))
    )
    assert made.chained() == ("codex/b", "grok/c")
    assert chain([]) is None


def test_a_graph_is_carried_whole_and_read_back_as_it_was() -> None:
    graph = Graph(
        "pool",
        (
            Node(
                "pool",
                balance="cost",
                among=(("kimi/x", 1), ("opencode/y", 3)),
                spread=1,
                on=(("spent", "last"),),
            ),
            Node("last", use="grok/c"),
        ),
    )
    assert graph_of(shown(graph)) == graph
    assert shown(None) is None
    assert graph_of(written(graph)) == graph


def test_a_chain_is_written_as_a_list_and_one_nous_as_itself() -> None:
    assert written(Graph("n1", (Node("n1", use="codex/b"),))) == "codex/b"
    two = chain(["codex/b", "grok/c"])
    assert two is not None
    assert written(two) == ["codex/b", "grok/c"]


def test_a_nous_is_virtual_for_a_graph_and_says_something_for_any_of_it() -> None:
    assert not Nous("claude/a").says()
    assert Nous("claude/a", tries=1).says()
    assert Nous("smart", graph=chain(["claude/a"])).virtual


def test_a_concrete_nous_without_its_effort_is_bare() -> None:
    assert bare("claude/opus:high") == "claude/opus"
    assert bare("claude/opus") == ""
    assert bare("smart") == ""


def test_the_nous_one_names_are_those_of_its_graph_and_its_then() -> None:
    one = Nous("smart", graph=chain(["claude/a", "fast"]), then=chain(["codex/b"]))
    assert names_of(one) == {"claude/a", "fast", "codex/b"}


def test_nous_that_name_one_another_round_are_refused() -> None:
    fast = Nous("fast", graph=chain(["claude/a"]))
    loops({"fast": fast, "codex/b": Nous("codex/b", then=chain(["fast"]))})
    with pytest.raises(ValueError, match="fast -> smart -> fast comes round"):
        loops(
            {
                "fast": Nous("fast", graph=chain(["smart"])),
                "smart": Nous("smart", graph=chain(["fast"])),
            }
        )
    with pytest.raises(ValueError, match="names ghost, which is no nous written down"):
        loops({"fast": Nous("fast", graph=chain(["ghost"]))})
    # What is written against a concrete nous without its effort is every effort of it.
    with pytest.raises(ValueError, match="comes round"):
        comes_round(
            {"claude/a": Nous("claude/a", then=chain(["claude/a:high"]))}, "claude/a"
        )


@pytest.mark.parametrize(
    ("said", "count"), [(3, 3), ("4", 4), (-1, 0), (None, 0), ("x", 0), (1e400, 0)]
)
def test_counted_is_none_for_what_is_no_count(said: object, count: int) -> None:
    assert counted(said) == count
