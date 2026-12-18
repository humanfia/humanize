"""`hmz.coganchor.nous`: what an agent thinks with, and where a turn goes when it cannot."""

from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING, Any

import pytest
import tomlkit

from hmz import settings
from hmz.coganchor import backends, nous, prices
from hmz.coganchor.nous import Run, Wait
from hmz.model.nous import (
    ANY,
    DEFAULT,
    POLICIES,
    Graph,
    Member,
    Node,
    Nous,
    chain,
    graph_of,
    named,
    shown,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


def test_every_fault_has_exactly_one_answer() -> None:
    faults = [one.fault for one in nous.ANSWERS]
    assert sorted(faults) == sorted(backends.FAULTS)


@pytest.mark.parametrize("answer", nous.ANSWERS, ids=lambda one: one.fault)
def test_every_answer_is_well_formed(answer: nous.Answer) -> None:
    assert answer.about
    assert answer.tries >= 0
    assert answer.least >= 0
    assert not answer.policy or named(answer.policy) is not None
    if answer.held:
        assert answer.tries == 0


@pytest.mark.parametrize("fault", ["", "never-heard-of-it"])
def test_answers_an_unclassified_failure_as_a_turn_always_was(fault: str) -> None:
    assert nous.answers(fault) == nous.Answer(fault, "failed")


def test_a_fenced_turn_is_told_the_permission_field_that_lets_it_through() -> None:
    fix = nous.answers("fenced").fix
    assert "give the role network=True" in fix
    assert "online" not in fix


def test_policies_and_strategies_are_named_once() -> None:
    for names in (
        [one.name for one in POLICIES],
        [one.name for one in nous.strategies()],
    ):
        assert len(names) == len(set(names))
    assert named(DEFAULT) is not None
    assert nous.strategies()[0].name == "shuffle"


@pytest.mark.parametrize(
    ("said", "read"),
    [
        ("claude/claude-opus-5", "claude/claude-opus-5"),
        (" claude-code @ work / claude-opus-5:high ", "claude@work/claude-opus-5:high"),
        ("claude/claude-opus-5:auto", "claude/claude-opus-5"),
        ("grok-build/grok-5", "grok/grok-5"),
        ("opencode/ollama/qwen3:8b", "opencode/ollama/qwen3:8b"),
        ("opencode/ollama/qwen3:latest:auto", "opencode/ollama/qwen3:latest:auto"),
        ("opencode/ollama/qwen3:latest:", "opencode/ollama/qwen3:latest:auto"),
        ("smart", "smart"),
        ("claude", ""),
        ("claude/", ""),
        ("claude@/m", ""),
        ("nobody/m", ""),
        ("two words", ""),
        ("", ""),
    ],
)
def test_reads(said: str, read: str) -> None:
    assert nous.reads(said) == read


def test_nothing_written_is_a_nous_that_says_nothing() -> None:
    assert nous.every() == []
    assert nous.rule("claude/m") == Nous("claude/m")
    assert not nous.rule("claude/m").says()


def test_a_concrete_nous_with_an_effort_has_what_is_written_without_it() -> None:
    nous.retrying("claude/m", 2, "constant", 0)
    assert nous.rule("claude/m:high").tries == 2
    nous.retrying("claude/m:high", 5, "constant", 0)
    assert nous.rule("claude/m:high").tries == 5
    assert nous.rule("claude/m:low").tries == 2


def test_a_model_ending_in_a_word_keeps_its_name_where_its_effort_is_dropped() -> None:
    nous.retrying("opencode/ollama/qwen3:latest:auto", 2, "constant", 0)
    assert nous.rule("opencode/ollama/qwen3:latest:high").tries == 2
    assert nous.rule("opencode/ollama/qwen3:latest").tries == 0


def test_then_writes_a_chain_down_as_a_list() -> None:
    made = nous.then("claude/a", ["codex/b", "grok-build/c"])
    assert made.then == chain(["codex/b", "grok/c"])
    assert settings.read()["nous"] == {
        "claude/a": {
            "tries": 0,
            "policy": DEFAULT,
            "timeout": 0.0,
            "then": ["codex/b", "grok/c"],
        }
    }
    nous.then("claude/a", "codex/b")
    assert settings.read()["nous"]["claude/a"]["then"] == "codex/b"


@pytest.mark.parametrize("nowhere", [[], "", "  ", None])
def test_then_nowhere_takes_the_nous_away(nowhere: Sequence[str] | None) -> None:
    nous.then("claude/a", ["codex/b"])
    assert nous.then("claude/a", nowhere) == Nous("claude/a")
    assert nous.every() == []


def _smart() -> Graph:
    return Graph(
        "pool",
        (
            Node(
                "pool",
                balance="least-busy",
                among=(("claude@work/a", 1), ("claude@team/a", 2)),
                on=(("spent", "other"), (ANY, "cheap")),
            ),
            Node("other", use="codex/b", on=((ANY, "cheap"),)),
            Node("cheap", use="grok/c"),
        ),
    )


def test_a_virtual_nous_is_written_whole_and_read_back() -> None:
    made = nous.put(Nous("smart", tries=1, graph=_smart()))
    assert nous.every() == [made]
    assert settings.read()["nous"]["smart"]["graph"] == {
        "start": "pool",
        "nodes": {
            "pool": {
                "balance": "least-busy",
                "among": {"claude@work/a": 1, "claude@team/a": 2},
                "on": {"spent": "other", ANY: "cheap"},
            },
            "other": {"use": "codex/b", "next": "cheap"},
            "cheap": {"use": "grok/c"},
        },
    }
    assert graph_of(shown(made.graph)) == made.graph


@pytest.mark.parametrize(
    ("made", "why"),
    [
        (Nous("nobody/a", tries=1), "is not a nous"),
        (Nous("claude/a", graph=chain(["codex/b"])), "has no graph"),
        (Nous("smart"), "needs a graph"),
        (Nous("claude/a", tries=1, policy="sometimes"), "is not a retry policy"),
        (Nous("claude/a", tries=-1), "counts"),
        (Nous("claude/a", tries=1, timeout=math.inf), "counts"),
        (Nous("claude/a", then=chain(["claude-code/a"])), "comes round"),
        (Nous("claude/a", then=chain(["ghost"])), "no nous written down"),
        (Nous("smart", graph=Graph("x", (Node("p", use="codex/b"),))), "is no node"),
        (
            Nous(
                "smart", graph=Graph("p", (Node("p", use="codex/b", on=((ANY, "p"),)),))
            ),
            "come round",
        ),
        (
            Nous(
                "smart",
                graph=Graph("p", (Node("p", use="codex/b"), Node("q", use="grok/c"))),
            ),
            "cannot be reached",
        ),
        (
            Nous(
                "smart",
                graph=Graph("p", (Node("p", use="codex/b", on=(("late", "p"),)),)),
            ),
            "no fault class",
        ),
        (
            Nous(
                "smart",
                graph=Graph("p", (Node("p", balance="dice", among=(("kimi/x", 1),)),)),
            ),
            "no strategy",
        ),
        (
            Nous(
                "smart",
                graph=Graph(
                    "p",
                    (Node("p", balance="cost", among=(("kimi/x", 1), ("kimi/x", 2))),),
                ),
            ),
            "twice",
        ),
        (
            Nous("smart", graph=Graph("p", (Node("p", balance="cost"),))),
            "balances nothing",
        ),
    ],
)
def test_put_refuses_a_nous_that_cannot_be(made: Nous, why: str) -> None:
    with pytest.raises(ValueError, match=why):
        nous.put(made)
    assert nous.every() == []


def test_check_says_what_put_would_without_writing() -> None:
    made = nous.check(Nous("claude-code/a", tries=1))
    assert made == Nous("claude/a", tries=1)
    assert nous.every() == []
    looped = Nous("a", graph=chain(["b"]))
    with pytest.raises(ValueError, match="comes round"):
        nous.check(looped, [Nous("b", graph=chain(["a"]))])
    assert nous.checked(
        "smart", Graph("n1", (Node("n1", use="claude-code/a"),))
    ) == chain(["claude/a"])
    with pytest.raises(ValueError, match="smart: the start"):
        nous.checked("smart", Graph("x", (Node("p", use="codex/b"),)))


def test_nous_that_name_one_another_round_are_refused() -> None:
    nous.put(Nous("a", graph=chain(["codex/b"])))
    nous.put(Nous("b", graph=chain(["a"])))
    with pytest.raises(ValueError, match="comes round"):
        nous.put(Nous("a", graph=chain(["b"])))


def test_a_virtual_nous_another_names_is_not_cleared_and_renames_with_it() -> None:
    nous.put(Nous("inner", graph=chain(["codex/b"])))
    nous.then("claude/a", ["inner"])
    with pytest.raises(ValueError, match="still names inner"):
        nous.clear("inner")
    nous.renamed("inner", "kept")
    assert [one.name for one in nous.every()] == ["kept", "claude/a"]
    assert nous.rule("claude/a").then == chain(["kept"])
    nous.put(Nous("other", graph=chain(["grok/c"])))
    with pytest.raises(ValueError, match="already a nous"):
        nous.renamed("other", "kept")
    assert nous.clear("other")
    assert nous.clear("claude-code/a")
    assert nous.clear("kept")
    assert not nous.clear("kept")


def test_entry_is_where_a_walk_starts() -> None:
    nous.put(Nous("smart", graph=_smart()))
    nous.put(Nous("outer", graph=chain(["smart", "codex/b"])))
    assert nous.entry("outer") == "claude@work/a"
    assert nous.entry("claude/x:high") == "claude/x:high"
    with pytest.raises(ValueError, match="no nous written down"):
        nous.entry("ghost")


def _hand_written(held: dict[str, Any]) -> None:
    at = settings.where()
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(tomlkit.dumps(held), encoding="utf-8")


def test_the_old_fallbacks_are_read_as_then_and_dropped_at_the_next_write() -> None:
    _hand_written(
        {
            "fallbacks": [
                "not a row",
                {"spec": "claude/a", "to": ["codex/b"], "tries": 2, "policy": "linear"},
                {"spec": "nobody/a", "to": ["codex/b"]},
            ]
        }
    )
    assert nous.every() == [Nous("claude/a", 2, "linear", 0.0, then=chain(["codex/b"]))]
    nous.retrying("grok/c", 1, "constant", 0)
    held = settings.read()
    assert "fallbacks" not in held
    assert list(held["nous"]) == ["claude/a", "grok/c"]


def test_old_fallbacks_that_name_one_another_round_do_not_refuse_the_next_write() -> (
    None
):
    _hand_written(
        {
            "fallbacks": [
                {"spec": "claude/a", "to": ["codex/b"], "tries": 2, "policy": "linear"},
                {"spec": "codex/b", "to": ["claude/a"], "tries": 1, "policy": "linear"},
            ]
        }
    )
    assert nous.every() == [Nous("claude/a", 2, "linear", 0.0, then=chain(["codex/b"]))]
    nous.retrying("grok/c", 1, "constant", 0)
    held = settings.read()
    assert "fallbacks" not in held
    assert list(held["nous"]) == ["claude/a", "grok/c"]
    with pytest.raises(ValueError, match="comes round"):
        nous.then("codex/b", ["claude/a"])


def test_an_entry_that_names_those_before_it_round_is_ignored_when_read() -> None:
    _hand_written(
        {
            "nous": {
                "claude/a": {"tries": 1, "then": "codex/b"},
                "codex/b": {"then": "claude/a:high"},
            }
        }
    )
    assert [one.name for one in nous.every()] == ["claude/a"]
    nous.retrying("grok/c", 1, "constant", 0)
    assert list(settings.read()["nous"]) == ["claude/a", "grok/c"]


def test_every_reads_what_somebody_wrote_by_hand_forgivingly() -> None:
    _hand_written(
        {
            "nous": {
                "nobody/a": {"tries": 1},
                "claude/a": {"tries": "3", "timeout": "inf", "policy": "sometimes"},
                "claude/b": {},
                "smart": {"tries": 1},
                "codex/b": {"graph": ["grok/c"]},
                "grok/c": {"tries": -2, "then": {"start": "x", "nodes": "no"}},
                "kimi/d": "not a mapping",
            }
        }
    )
    assert nous.every() == [Nous("claude/a", 3, DEFAULT, 0.0)]


def test_edges_written_by_hand_under_a_plain_on_are_read_and_kept() -> None:
    at = settings.where()
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(
        "[nous.smart.graph]\n"
        'start = "first"\n'
        "\n"
        "[nous.smart.graph.nodes]\n"
        'first = {use = "claude/a", on = {spent = "other", "*" = "cheap"}}\n'
        'other = {use = "codex/b", next = "cheap"}\n'
        'cheap = {use = "grok/c"}\n',
        encoding="utf-8",
    )
    graph = Graph(
        "first",
        (
            Node("first", use="claude/a", on=(("spent", "other"), (ANY, "cheap"))),
            Node("other", use="codex/b", on=((ANY, "cheap"),)),
            Node("cheap", use="grok/c"),
        ),
    )
    assert [(one.name, one.graph) for one in nous.every()] == [("smart", graph)]
    nous.retrying("grok/c", 1, "constant", 0)
    assert list(settings.read()["nous"]) == ["smart", "grok/c"]


def test_an_unreadable_file_is_nothing_and_refuses_a_write() -> None:
    at = settings.where()
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text("nous = [unclosed\n", encoding="utf-8")
    assert nous.every() == []
    with pytest.raises(OSError, match="cannot be read"):
        nous.then("claude/a", ["codex/b"])


@pytest.mark.parametrize(
    ("policy", "waits"),
    [
        ("none", [0, 0, 0, 0, 0]),
        ("constant", [0, 1, 1, 1, 1]),
        ("linear", [0, 1, 2, 3, 4]),
        ("exponential", [0, 1, 2, 4, 8]),
        ("fibonacci", [0, 1, 1, 2, 3]),
    ],
)
def test_waits(policy: str, waits: list[float]) -> None:
    assert [nous.waits(policy, attempt) for attempt in range(1, 6)] == waits


def test_jitter_waits_anywhere_up_to_the_exponential(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def highest(_low: float, high: float) -> float:
        return high

    monkeypatch.setattr(random, "uniform", highest)
    assert [nous.waits("exponential-jitter", one) for one in range(1, 6)] == [
        0,
        1,
        2,
        4,
        8,
    ]
    assert nous.waits("exponential-jitter", 10**6) == nous.CEILING


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _walked(
    root: str, faults: dict[str, str], *, memo: dict[str, str] | None = None
) -> list[str]:
    """Every step a walk takes, each concrete nous failing with the fault given for it."""
    clock = _Clock()
    walk = nous.Walk(root, memo=memo, clock=clock)
    steps: list[str] = []
    step = walk.next()
    while step is not None:
        if isinstance(step, Wait):
            clock.now += step.seconds
            steps.append(f"wait {step.seconds:.0f}")
            step = walk.next()
            continue
        assert isinstance(step, Run)
        steps.append(step.nous)
        if step.nous not in faults:
            walk.landed()
            break
        step = walk.next(faults[step.nous])
    return steps


def test_a_nous_with_nothing_written_is_one_step() -> None:
    assert _walked("claude/a", {"claude/a": ""}) == ["claude/a"]


def test_a_concrete_nous_walks_its_then_and_its_then_walks_on() -> None:
    nous.then("claude/a", ["codex/b", "grok/c"])
    nous.then("codex/b", ["kimi/d"])
    assert _walked("claude/a:high", {"claude/a:high": "", "codex/b": ""}) == [
        "claude/a:high",
        "codex/b",
        "kimi/d",
    ]


def test_edges_follow_the_fault() -> None:
    nous.put(Nous("smart", graph=_smart()))
    failing = {"claude@team/a": "spent", "claude@work/a": "spent"}
    # The heavier first where both are as busy, then the other, then the edge for `spent`.
    assert _walked("smart", failing) == ["claude@team/a", "claude@work/a", "codex/b"]
    failing = dict.fromkeys(failing, "refused")
    assert _walked("smart", failing)[2:] == ["grok/c"]


def test_a_balance_node_tries_spread_members_and_keeps_what_answered() -> None:
    nous.put(
        Nous(
            "pool",
            graph=Graph(
                "p",
                (
                    Node(
                        "p",
                        balance="round-robin",
                        among=(("kimi/x", 1), ("opencode/y", 1)),
                        spread=1,
                    ),
                ),
            ),
        )
    )
    first = _walked("pool", {"kimi/x": "", "opencode/y": ""})
    assert len(first) == 1
    memo: dict[str, str] = {}
    landed = _walked("pool", {}, memo=memo)
    assert memo == {"pool>p": landed[0]}
    for _ in range(3):
        assert _walked("pool", {}, memo=memo) == landed


def test_a_virtual_nous_is_walked_again_as_its_envelope_says() -> None:
    nous.put(Nous("v", tries=2, policy="constant", graph=chain(["kimi/x"])))
    assert _walked("v", {"kimi/x": "dropped"}) == [
        "kimi/x",
        "wait 1",
        "kimi/x",
        "wait 1",
        "kimi/x",
    ]
    assert _walked("v", {"kimi/x": "refused"}) == ["kimi/x"]
    nous.put(
        Nous("v", tries=5, policy="constant", timeout=1.5, graph=chain(["kimi/x"]))
    )
    assert _walked("v", {"kimi/x": "dropped"}) == ["kimi/x", "wait 1", "kimi/x"]


def test_a_nous_skipped_past_a_timeout_fails_with_the_fault_before_it() -> None:
    inner = Graph(
        "a",
        (
            Node("a", use="claude/a", on=(("throttled", "b"),)),
            Node("b", use="claude/b", on=(("throttled", "c"),)),
            Node("c", use="claude/c"),
        ),
    )
    nous.put(Nous("v", tries=3, policy="constant", timeout=15, graph=inner))
    _skipped_past_fifteen_seconds()
    late = "claude/never-begun"
    pool = Node("c", balance="round-robin", among=((late, 1), ("claude/d", 1)))
    nous.put(
        Nous(
            "v",
            tries=3,
            policy="constant",
            timeout=15,
            graph=Graph("a", (*inner.nodes[:2], pool)),
        )
    )
    _skipped_past_fifteen_seconds()
    # A member that was never begun was not rate-limited: it is still the first one picked.
    among = ((late, 1), ("claude/e", 1))
    nous.put(Nous("next", graph=Graph("n", (Node("n", balance="cost", among=among),))))
    assert _walked("next", {}) == [late]


def _skipped_past_fifteen_seconds() -> None:
    outer = Graph(
        "x", (Node("x", use="v", on=(("throttled", "y"),)), Node("y", use="codex/o"))
    )
    nous.put(Nous("p", graph=outer))
    clock = _Clock()
    walk = nous.Walk("p", clock=clock)
    steps: list[str] = []
    step = walk.next()
    while isinstance(step, Run):
        steps.append(step.nous)
        clock.now += 10  # ten seconds a turn, so the third is past v's fifteen
        step = walk.next("throttled")
    # claude/c is never begun, and v fails `throttled` as its last turn did: p's edge is taken.
    assert step is None
    assert steps == ["claude/a", "claude/b", "codex/o"]


def test_a_throttled_virtual_nous_waits_at_least_the_throttled_wait() -> None:
    nous.put(Nous("v", tries=1, policy="none", graph=chain(["kimi/x"])))
    assert _walked("v", {"kimi/x": "throttled"}) == ["kimi/x", "wait 30", "kimi/x"]


def test_a_virtual_nous_nobody_wrote_down_fails_where_it_is_named() -> None:
    nous.put(Nous("v", graph=chain(["kimi/x"])))
    _hand_written({"nous": {"v": {"graph": ["ghost", "kimi/x"]}}})
    assert _walked("v", {}) == ["kimi/x"]


def _last(members: Sequence[Member]) -> str:
    return members[-1].name


@pytest.mark.parametrize(
    ("strategy", "expect"),
    [
        ("cost", "opencode/cost-y"),
        ("least-busy", "kimi/least-busy-x"),
        ("latency", "kimi/latency-x"),
        ("mine", "grok/mine-z"),
    ],
)
def test_strategies_pick_by_what_they_say(
    strategy: str, expect: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    nous.strategy("mine", "the last one", _last)
    x, y, z = f"kimi/{strategy}-x", f"opencode/{strategy}-y", f"grok/{strategy}-z"
    priced = {f"{strategy}-x": 9.0, f"{strategy}-y": 1.0}

    def price(model: str) -> prices.Price | None:
        if model not in priced:
            return None
        return prices.Price(model, "", {"input": priced[model], "output": 0.0})

    monkeypatch.setattr(prices, "price", price)
    nous.started([y])
    nous.finished([z], 5.0)
    try:
        nous.put(
            Nous(
                "pool",
                graph=Graph(
                    "p", (Node("p", balance=strategy, among=((x, 1), (y, 1), (z, 1))),)
                ),
            )
        )
        assert _walked("pool", {})[0] == expect
    finally:
        nous.finished([y], 0.0)


def test_a_turn_at_a_member_that_is_a_backend_is_counted_once() -> None:
    plain, inner = "kimi/counted-once", "opencode/counted-inside"
    nous.put(Nous("wrapped", graph=chain([inner])))
    among = ((plain, 1), ("wrapped", 1))
    nous.put(
        Nous("pool", graph=Graph("p", (Node("p", balance="least-busy", among=among),)))
    )
    taken: list[tuple[str, ...]] = []
    try:
        for _ in range(3):
            walk = nous.walk("pool")
            step = walk.next()
            assert isinstance(step, Run)
            taken.append((*walk.picks(), step.nous))
            nous.started(taken[-1])
        # One turn at each member is a tie, which the member written first wins.
        assert [names[0] for names in taken] == [plain, "wrapped", plain]
    finally:
        for names in taken:
            nous.finished(names, 0.0, 100)
    nous.put(Nous("pool", graph=Graph("p", (Node("p", balance="usage", among=among),))))
    nous.finished(("wrapped", inner), 0.0, 150)
    # 200 tokens over two turns at the backend, 250 over two at the other.
    assert _walked("pool", {})[0] == plain


def test_a_member_that_was_rate_limited_is_picked_last() -> None:
    hot, cold = "kimi/rate-limited", "opencode/cool"
    nous.finished([hot], 1.0, fault="throttled")
    among = ((hot, 1), (cold, 1))
    nous.put(Nous("pool", graph=Graph("p", (Node("p", balance="cost", among=among),))))
    assert _walked("pool", {cold: "dropped"}) == [cold, hot]


def test_a_member_that_answered_past_a_rate_limit_inside_it_keeps_its_session() -> None:
    first, second, other = "kimi/inner-hot", "kimi/inner-cool", "opencode/outside"
    nous.put(Nous("chain", graph=chain([first, second])))
    among = (("chain", 1), (other, 1))
    nous.put(Nous("pool", graph=Graph("p", (Node("p", balance="cost", among=among),))))
    memo: dict[str, str] = {}
    walk = nous.walk("pool", memo=memo)
    assert walk.next() == Run(first, Nous(first))
    nous.finished((*walk.picks(), first), 1.0, fault="throttled")
    assert walk.next("throttled") == Run(second, Nous(second))
    nous.finished((*walk.picks(), second), 1.0)
    walk.landed()
    assert memo == {"pool>p": "chain"}
    assert _walked("pool", {first: "dropped"}, memo=memo) == [first, second]


def test_a_member_that_was_rate_limited_through_and_through_is_picked_last() -> None:
    first, second, other = "kimi/all-hot-a", "kimi/all-hot-b", "opencode/spare"
    nous.put(Nous("spent-chain", graph=chain([first, second])))
    among = (("spent-chain", 1), (other, 1))
    nous.put(Nous("pool", graph=Graph("p", (Node("p", balance="cost", among=among),))))
    memo = {"pool>p": "spent-chain"}
    faults = {first: "throttled", second: "spent", other: "dropped"}
    assert _walked("pool", faults, memo=memo) == [first, second, other]
    assert _walked("pool", {}, memo=memo) == [other]


def test_a_strategy_of_ones_own_cannot_take_a_built_in_name() -> None:
    with pytest.raises(ValueError, match="cannot name"):
        nous.strategy("shuffle", "", _last)


def _rules(*written: Nous) -> dict[str, Nous]:
    """A reading of the nous book as a hand might write one, by name."""
    return {one.name: one for one in written}


def test_reachable_names_every_route_in_the_order_a_walk_comes_to_it() -> None:
    # Every member of a balance node whatever its strategy and spread, the nous nested in one
    # of them, the `then` of a nous a stand-in takes the turn at, and the root's own `then`:
    # each as the agent taking the turn there is configured, at the effort the nous names or
    # else at the agent's own carried down that harness's ladder.
    nous.put(Nous("inner", graph=chain(["grok/c", "codex/b"])))
    nous.then("codex/b", ["kimi/k"])
    pool = Node(
        "pool",
        balance="cost",
        among=(("claude@team/a:xhigh", 2), ("inner", 1)),
        spread=1,
        on=((ANY, "last"),),
    )
    # The start written after the node it goes on to.
    graph = Graph("pool", (Node("last", use="dsh/d"), pool))
    nous.put(Nous("smart", graph=graph, then=chain(["opencode/o:low"])))
    assert nous.reachable("smart", nous.book()) == (
        "claude@team/a:xhigh",
        "grok/c:xhigh",
        "codex/b:xhigh",
        "kimi/k:medium",
        "dsh/d:low",
        "opencode/o:low",
    )


def test_reachable_reads_an_efforts_own_entry_before_the_bare_one() -> None:
    nous.then("codex/b", ["kimi/bare"])
    nous.then("codex/b:low", ["kimi/exact"])
    rules = nous.book()
    assert nous.reachable("codex/b:low", rules) == ("codex/b:low", "kimi/exact:low")
    assert nous.reachable("codex/b:high", rules) == ("codex/b:high", "kimi/bare:high")


def test_reachable_tells_routes_apart_by_harness_account_model_and_effort() -> None:
    among = (
        ("claude/a", 1),
        ("claude@work/a", 1),
        ("claude@team/a", 1),
        ("claude/a:low", 1),
        ("codex/a", 1),
    )
    nous.put(
        Nous("pool", graph=Graph("p", (Node("p", balance="shuffle", among=among),)))
    )
    assert nous.reachable("pool", nous.book()) == (
        "claude/a",
        "claude@work/a",
        "claude@team/a",
        "claude/a:low",
        "codex/a",
    )
    # The agent's own nous without its effort is the agent itself, at its own.
    nous.then("claude/a:high", ["claude/a", "codex/a"])
    assert nous.reachable("claude/a:high", nous.book()) == (
        "claude/a:high",
        "codex/a:high",
    )


def test_reachable_goes_no_further_round_or_deeper_than_a_walk() -> None:
    # Written by hand: what is written down holds no loop and nothing this deep.
    round_y = Graph(
        "x",
        (
            Node("x", use="x", on=(("spent", "w"), ("missing", "k"))),
            Node("w", use="grok/w"),
            Node("k", use="kimi/three"),
        ),
    )
    looped = _rules(
        Nous("r", graph=chain(["claude/one", "x"])),
        Nous("x", graph=chain(["y", "codex/two"])),
        Nous("y", graph=round_y),
    )
    # `x` under `y` under `x` is a walk come round, which fails `missing` there.
    assert nous.reachable("r", looped) == ("claude/one", "kimi/three", "codex/two")
    # Under `y` under `w`, `x` takes turns, which can fail `spent` too.
    looped |= _rules(
        Nous("r", graph=chain(["claude/one", "x", "w"])),
        Nous("w", graph=chain(["y"])),
    )
    assert nous.reachable("r", looped) == (
        "claude/one",
        "kimi/three",
        "codex/two",
        "grok/w",
    )
    # A harness with no word for the effort named: no agent is made there, and the walk
    # goes on to its `then`.
    unserved = _rules(
        Nous("v", graph=chain(["claude/a", "dsh/d:xhigh"])),
        Nous("dsh/d:xhigh", then=chain(["grok/g"])),
    )
    assert nous.reachable("v", unserved) == ("claude/a", "grok/g")
    deep = {f"v{at}": Nous(f"v{at}", graph=chain([f"v{at + 1}"])) for at in range(29)}
    deep["v29"] = Nous("v29", graph=chain(["far"]))
    deep["far"] = Nous("far", graph=chain(["codex/far"]))
    deep["root"] = Nous("root", graph=chain(["claude/first", "v0"]))
    # A book as deep as a walk goes and every graph of it long is walked to its end.
    long = _rules(
        *(
            Nous(
                f"level{at}",
                graph=chain(
                    ["claude/a"] * 35 + [f"level{at + 1}" if at < 28 else "kimi/final"]
                ),
            )
            for at in range(29)
        )
    )
    assert nous.reachable("level0", long) == ("claude/a", "kimi/final")
    # `far` is come to 31 deep, and what it names is deeper than a walk goes...
    assert nous.reachable("root", deep) == ("claude/first",)
    # ...until `far` is named nearer the root as well.
    deep["root"] = Nous("root", graph=chain(["claude/first", "v0", "far"]))
    assert nous.reachable("root", deep) == ("claude/first", "codex/far")


def test_reachable_leaves_a_node_only_by_the_edges_its_failures_can_take() -> None:
    # Written by hand: what is written down nests nothing this deep and names no nous
    # nobody wrote down.
    nest = _rules(*(Nous(f"d{at}", graph=chain([f"d{at + 1}"])) for at in range(40)))
    after_nest = Graph(
        "top",
        (
            Node("top", use="claude/top", on=((ANY, "deep"),)),
            Node("deep", use="d0", on=(("spent", "never"), ("missing", "after"))),
            Node("never", use="codex/never"),
            Node("after", use="grok/after"),
        ),
    )
    # No turn is taken under `d0`, which a walk leaves by its `missing` edge alone.
    assert nous.reachable("v", nest | _rules(Nous("v", graph=after_nest))) == (
        "claude/top",
        "grok/after",
    )
    # A nous fails as its `then` does: here `missing`, whatever its own turn failed with.
    after_then = Graph(
        "a",
        (
            Node("a", use="claude/a", on=(("throttled", "b"), ("missing", "c"))),
            Node("b", use="codex/b"),
            Node("c", use="grok/c"),
        ),
    )
    held = _rules(Nous("v", graph=after_then), Nous("claude/a", then=chain(["ghost"])))
    assert nous.reachable("v", held) == ("claude/a", "grok/c")
    # A nous its own timeout cuts short hands on the fault of the turn taken last: a turn of
    # `claude/a` failing `spent` past the deadline skips `codex/b` with that fault, where on
    # time `codex/b` and then its `then` fail `missing`.
    held = _rules(
        Nous("x", timeout=5.0, graph=chain(["claude/a", "codex/b"])),
        Nous("codex/b", then=chain(["ghost"])),
        Nous(
            "r",
            graph=Graph(
                "x",
                (
                    Node("x", use="x", on=(("spent", "s"), ("missing", "m"))),
                    Node("s", use="grok/s"),
                    Node("m", use="kimi/m"),
                ),
            ),
        ),
    )
    assert nous.reachable("r", held) == ("claude/a", "codex/b", "grok/s", "kimi/m")
    held |= _rules(Nous("x", graph=chain(["claude/a", "codex/b"])))
    assert nous.reachable("r", held) == ("claude/a", "codex/b", "kimi/m")
    # So does one whose deadline falls before its balance node picks, though no turn is
    # taken under it: the node hands on the fault it was come to with.
    pick = Graph("b", (Node("b", balance="shuffle", among=(("ghost", 1),)),))
    held = _rules(
        Nous("timed", timeout=1e-9, graph=pick),
        Nous(
            "r",
            graph=Graph(
                "a",
                (
                    Node("a", use="claude/a", on=((ANY, "timed"),)),
                    Node("timed", use="timed", on=(("refused", "s"), ("missing", "m"))),
                    Node("s", use="codex/s"),
                    Node("m", use="kimi/m"),
                ),
            ),
        ),
    )
    assert nous.reachable("r", held) == ("claude/a", "codex/s", "kimi/m")
    held |= _rules(Nous("timed", graph=pick))
    assert nous.reachable("r", held) == ("claude/a", "kimi/m")
