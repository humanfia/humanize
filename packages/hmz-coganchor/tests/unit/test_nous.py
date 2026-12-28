"""`hmz.coganchor.nous`: what an agent thinks with, and where a turn goes when it cannot."""

from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING, Any

import pytest
import tomlkit

from hmz.coganchor import backends, nous, prices
from hmz.coganchor._internal import settings
from hmz.coganchor._internal.model.nous import (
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
from hmz.coganchor.nous import Run, Wait

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence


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


def test_an_unmirrored_turn_is_told_an_argument_a_turn_takes() -> None:
    fix = nous.answers("unmirrored").fix
    assert fix.endswith("or pass the turn's own env as harness_env")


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
    def __init__(self, ticks: Sequence[float] = ()) -> None:
        self.now = ticks[-1] if ticks else 0.0
        self._ticks = iter(ticks)

    def __call__(self) -> float:
        return next(self._ticks, self.now)


def _rules(*written: Nous) -> dict[str, Nous]:
    """A reading of the nous book as a hand might write one, by name."""
    return {one.name: one for one in written}


def _pool(
    name: str,
    members: Sequence[str],
    *,
    spread: int = 0,
    balance: str = "cost",
    on: tuple[tuple[str, str], ...] = (),
    extra: tuple[Node, ...] = (),
) -> Nous:
    node = Node(
        "p",
        balance=balance,
        among=tuple((one, 1) for one in members),
        spread=spread,
        on=on,
    )
    return Nous(name, graph=Graph("p", (node, *extra)))


_UNPRICED = prices.Listing({})


def _walked(
    root: str,
    faults: dict[str, str],
    *,
    memo: dict[str, str] | None = None,
    rules: Mapping[str, Nous] | None = None,
    skips: set[str] | dict[str, str] | None = None,
    clock: Callable[[], float] | None = None,
    listing: prices.Listing | None = None,
) -> list[str]:
    """Every step a walk takes, each concrete nous failing with the fault given for it."""
    tick = _Clock() if clock is None else clock
    priced = _UNPRICED if listing is None and rules is not None else listing
    walk = nous.Walk(root, memo=memo, clock=tick, rules=rules, prices=priced)
    steps: list[str] = []
    step = walk.next()
    while step is not None:
        if isinstance(step, Wait):
            if isinstance(tick, _Clock):
                tick.now += step.seconds
            steps.append(f"wait {step.seconds:.0f}")
            step = walk.next()
            continue
        assert isinstance(step, Run)
        steps.append(step.nous)
        if skips is not None and step.nous in skips:
            fault = "missing" if isinstance(skips, set) else skips[step.nous]
            step = walk.next(fault, skipped=True)
            continue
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


def test_a_skipped_balance_member_spends_no_spread_and_is_not_cooled() -> None:
    skip, good = "kimi/skip-spread-a", "opencode/skip-spread-b"
    rules = _rules(_pool("pool", (skip, good), spread=1))
    # Skipping `skip` -- even when carrying a retryable/cooling fault -- spends 0 spread,
    # tries `good`, and leaves `skip` uncooled.
    assert _walked("pool", {}, rules=rules, skips={skip: "throttled"}) == [skip, good]
    assert _walked("pool", {}, rules=rules) == [skip]


def test_attempted_balance_failures_spend_spread_and_cool_members() -> None:
    skip1, fail1 = "kimi/spread-count-skip1", "opencode/spread-count-fail1"
    skip2, fail2 = "grok/spread-count-skip2", "claude/spread-count-fail2"
    unreached = "codex/spread-count-unreached"
    rules = _rules(
        _pool("pool", (skip1, fail1, skip2, fail2, unreached), spread=2),
        _pool("cool-check", (fail1, skip1)),
    )
    assert _walked(
        "pool",
        {fail1: "throttled", fail2: "dropped"},
        rules=rules,
        skips={skip1, skip2},
    ) == [skip1, fail1, skip2, fail2]
    # `fail1` was cooled by its real throttled failure, while `skip1` stayed warm.
    assert _walked("cool-check", {}, rules=rules) == [skip1]

    # A skipped trailing candidate does not overwrite the real fault of an attempted member.
    real_fail, trail_skip = "kimi/spread-keep-fault-a", "opencode/spread-keep-fault-b"
    on_throttled, on_missing = "grok/spread-keep-fault-t", "claude/spread-keep-fault-m"
    preserved = _rules(
        _pool(
            "fault-preserved",
            (real_fail, trail_skip),
            spread=2,
            on=(("throttled", "t"), ("missing", "m")),
            extra=(Node("t", use=on_throttled), Node("m", use=on_missing)),
        )
    )
    assert _walked(
        "fault-preserved",
        {real_fail: "throttled"},
        rules=preserved,
        skips={trail_skip: "missing"},
    ) == [real_fail, trail_skip, on_throttled]


@pytest.mark.parametrize(
    (
        "inner_name",
        "inner_members",
        "second",
        "inner_spread",
        "outer_spread",
        "faults",
        "skips",
        "first_walk",
        "next_walk",
    ),
    [
        # `inner-two` runs two nodes but spends only one unit of `outer`'s spread.
        (
            "inner-two",
            ("kimi/ns-a", "opencode/ns-b"),
            "grok/ns-c",
            2,
            2,
            {
                "kimi/ns-a": "dropped",
                "opencode/ns-b": "dropped",
                "grok/ns-c": "dropped",
            },
            {},
            ["kimi/ns-a", "opencode/ns-b", "grok/ns-c"],
            None,
        ),
        # An all-skipped inner subtree spends 0 outer spread and stays uncooled.
        (
            "inner-skip",
            ("kimi/ns-skip-a", "opencode/ns-skip-b"),
            "grok/ns-skip-c",
            1,
            1,
            {},
            {"kimi/ns-skip-a": "throttled", "opencode/ns-skip-b": "throttled"},
            ["kimi/ns-skip-a", "opencode/ns-skip-b", "grok/ns-skip-c"],
            ["kimi/ns-skip-a"],
        ),
        # An inner subtree with one skip and one throttled failure spends 1 spread and cools.
        (
            "inner-mix",
            ("kimi/ns-mix-a", "opencode/ns-mix-b"),
            "grok/ns-mix-c",
            1,
            1,
            {"opencode/ns-mix-b": "throttled"},
            {"kimi/ns-mix-a": "missing"},
            ["kimi/ns-mix-a", "opencode/ns-mix-b"],
            ["grok/ns-mix-c"],
        ),
    ],
)
def test_a_nested_balance_member_counts_at_most_once_toward_outer_spread(
    inner_name: str,
    inner_members: tuple[str, str],
    second: str,
    inner_spread: int,
    outer_spread: int,
    faults: dict[str, str],
    skips: dict[str, str],
    first_walk: list[str],
    next_walk: list[str] | None,
) -> None:
    rules = _rules(
        _pool(inner_name, inner_members, spread=inner_spread),
        _pool("outer", (inner_name, second, "claude/ns-third"), spread=outer_spread),
    )
    assert _walked("outer", faults, rules=rules, skips=skips) == first_walk
    if next_walk is not None:
        assert _walked("outer", {}, rules=rules) == next_walk


def test_advancing_past_wait_does_not_spend_balance_spread() -> None:
    skip, good = "kimi/wait-skip-a", "opencode/wait-skip-b"
    rules = _rules(
        Nous(
            "retrying-skip",
            tries=1,
            policy="constant",
            graph=Graph("n", (Node("n", use=skip),)),
        ),
        _pool("pool-wait-skip", ("retrying-skip", good), spread=1),
    )
    clock = _Clock()
    walk = nous.Walk("pool-wait-skip", clock=clock, rules=rules, prices=_UNPRICED)
    step = walk.next()
    assert isinstance(step, Run)
    assert step.nous == skip
    waiting = walk.next("throttled", skipped=True)
    assert isinstance(waiting, Wait)
    clock.now += waiting.seconds
    # Advancing past Wait is not a new member attempt and must neither spend spread nor cool.
    retry = walk.next("throttled")
    assert isinstance(retry, Run)
    assert retry.nous == skip
    nxt = walk.next("throttled", skipped=True)
    assert isinstance(nxt, Run)
    assert nxt.nous == good
    # `retrying-skip` stayed warm because it never attempted a real Run.
    assert _walked("pool-wait-skip", {}, rules=rules) == [skip]

    # Real retries separated by Wait still consume at most one unit of spread.
    flaky, second, third = (
        "kimi/wait-real-a",
        "opencode/wait-real-b",
        "grok/wait-real-c",
    )
    real_rules = _rules(
        Nous(
            "retrying-real",
            tries=1,
            policy="constant",
            graph=Graph("n", (Node("n", use=flaky),)),
        ),
        _pool("pool-wait-real", ("retrying-real", second, third), spread=2),
    )
    assert _walked(
        "pool-wait-real", {flaky: "dropped", second: "dropped"}, rules=real_rules
    ) == [flaky, "wait 1", flaky, second]


def test_an_entirely_skipped_balance_ends_as_missing() -> None:
    s1, s2, fallback = (
        "kimi/all-skip-1",
        "opencode/all-skip-2",
        "grok/all-skip-fallback",
    )
    # Even if skipped with the default empty fault, exhausting all candidates ends as `missing`.
    direct = _rules(
        _pool(
            "all-skipped",
            (s1, s2),
            spread=1,
            on=(("missing", "fb"),),
            extra=(Node("fb", use=fallback),),
        )
    )
    assert _walked("all-skipped", {}, rules=direct, skips={s1: "", s2: ""}) == [
        s1,
        s2,
        fallback,
    ]

    # Even when entered after another fault, an entirely skipped balance ends as `missing`.
    first, wrong = "claude/all-skip-before", "codex/all-skip-wrong"
    after = _rules(
        Nous(
            "after-fault",
            graph=Graph(
                "a",
                (
                    Node("a", use=first, on=(("throttled", "p"),)),
                    Node(
                        "p",
                        balance="cost",
                        among=((s1, 1), (s2, 1)),
                        spread=1,
                        on=(("missing", "fb"), ("throttled", "bad")),
                    ),
                    Node("fb", use=fallback),
                    Node("bad", use=wrong),
                ),
            ),
        )
    )
    assert _walked(
        "after-fault",
        {first: "throttled"},
        rules=after,
        skips={s1: "throttled", s2: "throttled"},
    ) == [first, s1, s2, fallback]


def test_unlimited_spread_and_sticky_picks_with_skips() -> None:
    s1, f1 = "kimi/unlim-skip1", "opencode/unlim-fail1"
    s2, good = "grok/unlim-skip2", "claude/unlim-good"
    rules = _rules(
        _pool("unlimited", (s1, f1, s2, good), spread=0),
        _pool("sticky-skip", (s1, good), spread=1),
    )
    memo: dict[str, str] = {}
    assert _walked(
        "unlimited", {f1: "dropped"}, memo=memo, rules=rules, skips={s1, s2}
    ) == [s1, f1, s2, good]
    assert memo == {"unlimited>p": good}
    assert _walked("unlimited", {}, memo=memo, rules=rules, skips={s1, s2}) == [good]

    # When a sticky remembered pick becomes skipped under spread=1, the balance moves on and
    # updates the sticky pick once the sibling answers.
    sticky_memo = {"sticky-skip>p": s1}
    assert _walked("sticky-skip", {}, memo=sticky_memo, rules=rules, skips={s1}) == [
        s1,
        good,
    ]
    assert sticky_memo == {"sticky-skip>p": good}
    assert _walked("sticky-skip", {}, memo=sticky_memo, rules=rules) == [good]


@pytest.mark.parametrize(
    ("members", "skips", "ticks", "expected"),
    [
        # 1-member pool: deadline expires between _balance and _nous checks.
        (
            ("claude/dl-b",),
            {},
            (0.0, 0.0, 0.0, 9.9, 10.0),
            ["claude/dl-a", "codex/dl-t"],
        ),
        # 2-member pool: same deadline expiry during selection preserves fault too.
        (
            ("claude/dl-b", "claude/dl-c"),
            {},
            (0.0, 0.0, 0.0, 9.9, 10.0),
            ["claude/dl-a", "codex/dl-t"],
        ),
        # Multi-member pool: 1st skipped, deadline expires before picking 2nd.
        (
            ("kimi/dl-skip", "claude/dl-b"),
            {"kimi/dl-skip": "throttled"},
            (0.0, 0.0, 0.0, 5.0, 5.0, 10.0),
            ["claude/dl-a", "kimi/dl-skip", "codex/dl-t"],
        ),
        # Multi-member pool: 1st skipped, deadline expires during selection of 2nd.
        (
            ("kimi/dl-skip", "claude/dl-b"),
            {"kimi/dl-skip": "throttled"},
            (0.0, 0.0, 0.0, 5.0, 5.0, 9.9, 10.0),
            ["claude/dl-a", "kimi/dl-skip", "codex/dl-t"],
        ),
        # All members skipped with time left: genuinely missing.
        (
            ("kimi/dl-s1", "opencode/dl-s2"),
            {"kimi/dl-s1": "throttled", "opencode/dl-s2": "throttled"},
            (0.0, 0.0, 0.0, 5.0),
            ["claude/dl-a", "kimi/dl-s1", "opencode/dl-s2", "grok/dl-m"],
        ),
        # Empty pool with time left vs deadline already expired.
        ((), {}, (0.0, 0.0, 0.0, 5.0), ["claude/dl-a", "grok/dl-m"]),
        ((), {}, (0.0, 0.0, 0.0, 10.0), ["claude/dl-a", "codex/dl-t"]),
    ],
)
def test_a_balance_deadline_expiry_preserves_the_preceding_fault(
    members: tuple[str, ...],
    skips: dict[str, str],
    ticks: tuple[float, ...],
    expected: list[str],
) -> None:
    rules = _rules(
        Nous(
            "outer",
            graph=Graph(
                "x",
                (
                    Node("x", use="v", on=(("throttled", "t"), ("missing", "m"))),
                    Node("t", use="codex/dl-t"),
                    Node("m", use="grok/dl-m"),
                ),
            ),
        ),
        Nous(
            "v",
            timeout=10.0,
            graph=Graph(
                "a",
                (
                    Node("a", use="claude/dl-a", on=(("throttled", "p"),)),
                    Node(
                        "p",
                        balance="cost",
                        among=tuple((one, 1) for one in members),
                        spread=1,
                    ),
                ),
            ),
        ),
    )
    assert (
        _walked(
            "outer",
            {"claude/dl-a": "throttled"},
            rules=rules,
            skips=skips,
            clock=_Clock(ticks),
        )
        == expected
    )


@pytest.mark.parametrize(
    ("then", "skips", "expected"),
    [
        # Inner timeout alone stops at the deadline and preserves the preceding fault.
        (None, {}, ["claude/dl-a", "codex/dl-t"]),
        # Inner timeout followed by an all-skipped `then` balance finishes as `missing`.
        (
            Graph("q", (Node("q", balance="cost", among=(("kimi/dl-then-skip", 1),)),)),
            {"kimi/dl-then-skip": "throttled"},
            ["claude/dl-a", "kimi/dl-then-skip", "grok/dl-m"],
        ),
        # Inner timeout followed by a missing `then` finishes as `missing`, matching `reachable`.
        (
            Graph("q", (Node("q", use="ghost"),)),
            {},
            ["claude/dl-a", "grok/dl-m"],
        ),
    ],
)
def test_a_virtual_balance_member_timeout_respects_its_terminal_outcome(
    then: Graph | None,
    skips: dict[str, str],
    expected: list[str],
) -> None:
    rules = _rules(
        Nous(
            "outer",
            graph=Graph(
                "a",
                (
                    Node("a", use="claude/dl-a", on=(("throttled", "p"),)),
                    Node(
                        "p",
                        balance="cost",
                        among=(("dl-inner", 1),),
                        on=(("throttled", "t"), ("missing", "m")),
                    ),
                    Node("t", use="codex/dl-t"),
                    Node("m", use="grok/dl-m"),
                ),
            ),
        ),
        Nous(
            "dl-inner",
            timeout=5.0,
            graph=Graph("i", (Node("i", use="claude/dl-b"),)),
            then=then,
        ),
    )
    walked = _walked(
        "outer",
        {"claude/dl-a": "throttled"},
        rules=rules,
        skips=skips,
        clock=_Clock((0.0, 0.0, 5.0)),
    )
    assert walked == expected
    assert set(walked) <= set(nous.reachable("outer", rules))


@pytest.mark.parametrize(
    ("first", "skips", "ticks", "expected"),
    [
        # Inner all-skipped balance establishes `missing` before a later deadline expiry.
        (
            "kimi/dl-before-late",
            {"kimi/dl-before-late": "throttled"},
            (0.0, 0.0, 0.0, 0.0, 5.0),
            ["claude/dl-a", "kimi/dl-before-late", "grok/dl-m"],
        ),
        # Inner missing balance establishes `missing` before a later deadline expiry.
        (
            "ghost",
            {},
            (0.0, 0.0, 0.0, 5.0),
            ["claude/dl-a", "grok/dl-m"],
        ),
    ],
)
def test_a_nested_missing_outcome_before_timeout_is_preserved_by_outer_balance(
    first: str,
    skips: dict[str, str],
    ticks: tuple[float, ...],
    expected: list[str],
) -> None:
    rules = _rules(
        Nous(
            "outer",
            graph=Graph(
                "a",
                (
                    Node("a", use="claude/dl-a", on=(("throttled", "p"),)),
                    Node(
                        "p",
                        balance="cost",
                        among=(("dl-inner-late", 1),),
                        on=(("throttled", "t"), ("missing", "m")),
                    ),
                    Node("t", use="codex/dl-t"),
                    Node("m", use="grok/dl-m"),
                ),
            ),
        ),
        Nous(
            "dl-inner-late",
            timeout=5.0,
            graph=Graph(
                "q",
                (
                    Node(
                        "q",
                        balance="cost",
                        among=((first, 1),),
                        on=(("missing", "late"),),
                    ),
                    Node("late", use="claude/dl-late"),
                ),
            ),
        ),
    )
    walked = _walked(
        "outer",
        {"claude/dl-a": "throttled"},
        rules=rules,
        skips=skips,
        clock=_Clock(ticks),
    )
    assert walked == expected
    assert set(walked) <= set(nous.reachable("outer", rules))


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


def test_reachable_names_every_route_in_the_order_a_walk_comes_to_it() -> None:
    # Every member of a balance node whatever its strategy and spread, the nous nested in one
    # of them, the `then` of a nous a stand-in takes the turn at, and the root's own `then`:
    # the first member's pin belongs only to it.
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
        "grok/c",
        "codex/b",
        "kimi/k",
        "dsh/d",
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
