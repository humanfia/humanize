"""`hmz.flows.agents`: harnesses, permissions and what each harness grants."""

from __future__ import annotations

import dataclasses
import inspect
import operator
from typing import TYPE_CHECKING, Any

import pytest

from hmz.flows import (
    HARNESS_AGENTS,
    PRESETS,
    REFLECTIVE_MODES,
    Access,
    AcpAgent,
    Agent,
    AntigravityAgent,
    AskUserHookAgentMixin,
    BlockingPreToolUseHookAgentMixin,
    Budget,
    ClaudeCodeAgent,
    CodexAgent,
    CursorAgent,
    DeepSeekHarnessAgent,
    DevinAgent,
    ForkAgentMixin,
    ForkInPlaceAgentMixin,
    GoalCommandAgentMixin,
    Graceful,
    GrokBuildAgent,
    HarnessKind,
    InteractiveAgentMixin,
    KimiCodeAgent,
    LiteLLMAgent,
    LoopCommandAgentMixin,
    MemoryAgentMixin,
    MiMoCodeAgent,
    MiniMaxCodeAgent,
    OhMyPiAgent,
    OpenCodeAgent,
    Outworlder,
    Permission,
    PermissionRequestHookAgentMixin,
    PiAgent,
    QwenCodeAgent,
    Rule,
    SteeringAgentMixin,
    SubagentHookAgentMixin,
    SubagentStartHookAgentMixin,
    SubagentStopHookAgentMixin,
    SupervisedAgentMixin,
    Usage,
    allow,
    deny,
    read_only,
)

if TYPE_CHECKING:
    from unittest import mock

NONE, READ, WRITE = Access.NONE, Access.READ, Access.WRITE

# --------------------------------------------------------------------------------- Access


def test_accesses_order_as_they_widen() -> None:
    assert NONE < READ < WRITE
    assert WRITE > READ > NONE
    assert sorted([WRITE, NONE, READ]) == [NONE, READ, WRITE]


@pytest.mark.parametrize(
    ("left", "right", "lt", "le", "gt", "ge"),
    [
        (NONE, NONE, False, True, False, True),
        (NONE, READ, True, True, False, False),
        (READ, WRITE, True, True, False, False),
        (WRITE, NONE, False, False, True, True),
        (READ, "read", False, True, False, True),
        (READ, "write", True, True, False, False),
    ],
)
def test_accesses_compare_with_accesses_and_their_names(
    left: Access, right: str, lt: bool, le: bool, gt: bool, ge: bool
) -> None:
    assert (left < right, left <= right, left > right, left >= right) == (
        lt,
        le,
        gt,
        ge,
    )


@pytest.mark.parametrize("other", ["all", 1, None])
def test_an_access_does_not_compare_with_anything_else(other: Any) -> None:
    with pytest.raises(TypeError, match="is not an access"):
        operator.lt(READ, other)


# ------------------------------------------------------------------------------- Rule


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("/", "/"),
        ("/srv//data/", "/srv/data"),
        ("/./srv/./x", "/srv/x"),
        ("~", "~"),
        ("~/", "~"),
        ("~/a//b/", "~/a/b"),
        (".", "."),
        ("./", "."),
        ("./src/./x/", "./src/x"),
    ],
)
def test_a_rule_keeps_its_path_tidied(given: str, kept: str) -> None:
    assert Rule(given, READ).path == kept


@pytest.mark.parametrize(
    "path",
    [
        "",
        "src",
        "~other",
        "~/../x",
        "./a/../b",
        "/a/..",
        "/a*",
        "./?",
        "~/[ab]",
        "/a\0b",
        "$HOME",
    ],
)
def test_a_rule_refuses_a_path_anchored_nowhere_climbing_out_or_globbed(
    path: str,
) -> None:
    with pytest.raises(ValueError, match="a rule's path is"):
        Rule(path, READ)


def test_a_rule_takes_its_access_by_name_and_refuses_anything_else() -> None:
    made = Rule("/srv", "write")  # pyright: ignore[reportArgumentType]
    assert made == allow("/srv")
    assert type(made.access) is Access
    with pytest.raises(ValueError, match="all"):
        Rule("/srv", "all")  # pyright: ignore[reportArgumentType]


def test_the_three_makers_say_the_three_accesses() -> None:
    assert allow("~/x") == Rule("~/x", WRITE)
    assert read_only("~/x") == Rule("~/x", READ)
    assert deny("~/x") == Rule("~/x", NONE)


# ----------------------------------------------------------------------------- Permission


def test_a_permission_left_alone_changes_the_workdir_reads_the_rest_and_goes_online() -> (
    None
):
    granted = Permission()
    assert (granted.preset, granted.network, granted.granular) == (
        "workspace-write",
        True,
        (),
    )
    assert granted.rules == (read_only("/"), allow("."))
    assert PRESETS == ("read-only", "workspace-write", "danger-full-access")


@pytest.mark.parametrize(
    ("preset", "rules"),
    [
        ("read-only", (read_only("/"),)),
        ("workspace-write", (read_only("/"), allow("."))),
        ("danger-full-access", (allow("/"),)),
    ],
)
def test_a_preset_comes_to_its_rules_ahead_of_the_granular_ones(
    preset: str, rules: tuple[Rule, ...]
) -> None:
    granted = Permission(preset=preset, granular=[deny("~/.ssh")])  # pyright: ignore[reportArgumentType]
    assert granted.granular == (deny("~/.ssh"),)
    assert granted.rules == (*rules, deny("~/.ssh"))


@pytest.mark.parametrize(
    ("given", "error", "says"),
    [
        ({"preset": "workspace"}, ValueError, "preset is one of"),
        ({"network": 1}, TypeError, "network is a bool"),
        ({"network": "yes"}, TypeError, "network is a bool"),
        ({"granular": (("~/.ssh", "none"),)}, TypeError, "is not a Rule"),
    ],
)
def test_a_permission_refuses_what_is_not_one(
    given: dict[str, Any], error: type[Exception], says: str
) -> None:
    with pytest.raises(error, match=says):
        Permission(**given)


def test_a_permission_cannot_be_changed() -> None:
    granted = Permission()
    with pytest.raises(dataclasses.FrozenInstanceError):
        granted.network = False  # pyright: ignore[reportAttributeAccessIssue]


@pytest.mark.parametrize(
    ("granted", "path", "access"),
    [
        (Permission(), ".", WRITE),
        (Permission(), "./src/x", WRITE),
        (Permission(), "~", READ),
        (Permission(), "/etc", READ),
        (Permission(preset="read-only"), ".", READ),
        (Permission(preset="danger-full-access"), "~/x", WRITE),
        # The last rule that matches decides, deeper or not.
        (Permission(granular=(deny("~/.ssh"),)), "~/.ssh/id", NONE),
        (Permission(granular=(deny("~/.ssh"),)), "~/.sshx", READ),
        (Permission(granular=(deny("~/a/b"), read_only("~/a"))), "~/a/b", READ),
        (Permission(granular=(read_only("./out"),)), "./out", READ),
        (Permission(preset="read-only", granular=(allow("./"),)), ".", WRITE),
        # `~` and `.` are not resolved: an absolute rule does not reach them.
        (Permission(preset="read-only", granular=(deny("/home"),)), "~", READ),
        (Permission(preset="read-only", granular=(deny("/srv"),)), "/srv//x/", NONE),
    ],
)
def test_a_permission_gives_a_path_the_access_of_the_last_rule_matching_it(
    granted: Permission, path: str, access: Access
) -> None:
    assert granted.access(path) is access


def test_a_path_no_rule_matches_is_not_touched_and_one_no_rule_could_name_is_refused() -> (
    None
):
    granted = Permission(preset="read-only", granular=(deny("/"), read_only("~")))
    assert granted.access("/etc") is NONE
    assert granted.access("~/x") is READ
    with pytest.raises(ValueError, match="a rule's path is"):
        granted.access("src")


@pytest.mark.parametrize(
    "granted",
    [
        Permission(),
        Permission(preset="read-only", network=False),
        Permission(
            preset="danger-full-access", granular=(deny("~/.ssh"), allow("~/.ssh/x"))
        ),
        Permission(granular=(deny("/tmp"), read_only("./out"), allow("/srv"))),
    ],
)
def test_a_permission_covers_itself(granted: Permission) -> None:
    assert granted.covers(granted)


@pytest.mark.parametrize(
    ("wide", "narrow", "covers"),
    [
        (Permission(), Permission(), True),
        (Permission(), Permission(preset="read-only"), True),
        (Permission(preset="read-only"), Permission(), False),
        (Permission(network=False), Permission(), False),
        (Permission(), Permission(network=False), True),
        (Permission(preset="danger-full-access"), Permission(), True),
        (Permission(), Permission(preset="danger-full-access"), False),
        (Permission(preset="danger-full-access", network=False), Permission(), False),
        # A carve-out narrows: the wider holds the narrower, never the other way.
        (Permission(), Permission(granular=(deny("~/.ssh"),)), True),
        (Permission(granular=(deny("~/.ssh"),)), Permission(), False),
        (Permission(), Permission(granular=(allow("~/.cache"),)), False),
        (
            Permission(granular=(allow("~"),)),
            Permission(granular=(allow("~/.cache"),)),
            True,
        ),
        # The same rules said another way still cover.
        (
            Permission(preset="read-only", granular=(allow("."),)),
            Permission(),
            True,
        ),
        (
            Permission(),
            Permission(
                preset="danger-full-access", granular=(read_only("/"), allow("."))
            ),
            True,
        ),
    ],
)
def test_a_permission_covers_another_only_at_every_path_and_on_the_network(
    wide: Permission, narrow: Permission, covers: bool
) -> None:
    assert wide.covers(narrow) is covers


@pytest.mark.parametrize(
    ("wide", "narrow"),
    [
        # The workdir may lie beneath `/srv`, which the wider reads and does not write.
        (Permission(granular=(read_only("/srv"),)), Permission()),
        # ... or beneath the home, which the wider keeps out of.
        (Permission(granular=(deny("~"),)), Permission()),
        # The home may lie beneath `/home`, which the wider keeps out of.
        (
            Permission(granular=(deny("/home"),)),
            Permission(granular=(read_only("~/x"),)),
        ),
        # The home may lie inside the workdir, or the workdir inside the home: either way
        # the narrower writes what the wider only reads.
        (Permission(granular=(read_only("~"),)), Permission()),
        # The workdir may lie beneath `/tmp`, which the wider keeps out of.
        (Permission(granular=(deny("/tmp"),)), Permission()),
    ],
)
def test_a_permission_does_not_cover_one_wider_wherever_the_anchors_might_lie(
    wide: Permission, narrow: Permission
) -> None:
    assert not wide.covers(narrow)


@pytest.mark.parametrize(
    ("wide", "narrow", "covers"),
    [
        # A workdir it may write writes the temporary directories, whatever the rules say of
        # them -- but a rule beneath one still takes that much away.
        (Permission(granular=(deny("/tmp"), allow("."))), Permission(), True),
        (Permission(granular=(deny("/tmp/x"),)), Permission(), False),
        (Permission(), Permission(granular=(deny("/tmp/x"),)), True),
        # A permission that does not write its workdir writes no temporary directory.
        (
            Permission(preset="read-only"),
            Permission(preset="read-only", granular=(allow("/tmp"),)),
            False,
        ),
        (
            Permission(preset="read-only", granular=(allow("/tmp"), allow("/var/tmp"))),
            Permission(),
            False,
        ),
    ],
)
def test_the_temporary_directories_are_compared_as_the_workdir_grants_them(
    wide: Permission, narrow: Permission, covers: bool
) -> None:
    assert wide.covers(narrow) is covers


def _of(*rules: tuple[str, Access]) -> Permission:
    return Permission(granular=tuple(Rule(path, access) for path, access in rules))


@pytest.mark.parametrize("path", ["./secrets/key", "./Secrets/key", "./SECRETS"])
def test_no_more_is_asked_for_by_another_name_of_a_path(path: str) -> None:
    """The machine a narrower permission is for may take another name for the one kept."""
    wide = _of(("./secrets", NONE))
    assert not wide.covers(_of(("./secrets", NONE), (path, READ)))
    assert wide.covers(_of(("./secrets", NONE), ("./other", READ)))


@pytest.mark.parametrize(
    "path", ["/srv/STRASSE/key", "/System/Volumes/Data/srv/stra\u1e9ee", "/.vol/1/2"]
)
def test_no_more_is_asked_for_by_a_sharp_s_the_volume_or_a_number(path: str) -> None:
    wide = _of(("/srv/stra\u00dfe", NONE))
    assert not wide.covers(_of(("/srv/stra\u00dfe", NONE), (path, READ)))


def test_no_more_is_asked_for_by_either_form_of_an_accent_or_another_case() -> None:
    # On a volume that tells cases apart, and takes either form of an accent for the other.
    narrow = _of(("./caf\u00e9", NONE), ("./cafe\u0301", READ), ("./CAF\u00c9", NONE))
    assert not _of(("./caf\u00e9", NONE)).covers(narrow)
    # And where that is in a home, wherever that may be.
    wide = (("/Users/me", READ), ("/Users/me/caf\u00e9", NONE))
    more = (("~/cafe\u0301", READ), ("/Users/me/CAF\u00c9", NONE))
    assert not _of(*wide).covers(_of(*wide, *more))
    # Its users' volume too, and one that is found in a directory of one that does not.
    me = _of(("/Users/me/secrets", NONE))
    for path in ("/System/Volumes/Data/Users/me/secrets", "/users/me/secrets"):
        narrow = _of(
            ("/Users/me/secrets", NONE), (path, READ), ("/Users/me/SECRETS", NONE)
        )
        assert not me.covers(narrow), path


@pytest.mark.parametrize(
    ("kept", "path"),
    [
        ("/private/tmp/k", "/tmp/k"),
        ("/tmp/k", "/private/tmp/k"),
        ("/private/var/k", "/var/k/a"),
        ("/private/etc", "/etc/k"),
    ],
)
def test_no_more_is_asked_for_by_the_links_each_mac_has(kept: str, path: str) -> None:
    wide = _of((kept, NONE))
    for access in (READ, WRITE):
        assert not wide.covers(_of((kept, NONE), (path, access))), access
    assert wide.covers(_of((path, READ), (kept, NONE)))


def test_what_is_usual_is_still_covered() -> None:
    # What the wider one gives by another name is given by that, with less beside it.
    wide = (("./secrets", NONE), ("./Secrets/open", READ))
    assert _of(*wide).covers(_of(*wide, ("./other", NONE)))
    # What is kept by its number alone is said again, or may be given.
    numbered = _of(("/.vol/1/2", NONE))
    read, kept = ("/srv/a", READ), ("/.vol/1/2", NONE)
    assert not numbered.covers(_of(("/srv/a", WRITE)))
    assert numbered.covers(_of(read, kept))
    assert not numbered.covers(_of(kept, read))
    # And nothing usual is refused: the same rules, and more of them kept.
    usual = _of(("~/.ssh", NONE), ("~/Notes", WRITE))
    assert usual.covers(usual)
    assert usual.covers(_of(("~/.ssh", NONE), ("~/Notes", READ), ("./Own", NONE)))


# ------------------------------------------------------------------- the harness protocols

EVERY_MIXIN = (
    GoalCommandAgentMixin,
    LoopCommandAgentMixin,
    MemoryAgentMixin,
    SteeringAgentMixin,
    PermissionRequestHookAgentMixin,
    SubagentStartHookAgentMixin,
    SubagentStopHookAgentMixin,
    AskUserHookAgentMixin,
    ForkInPlaceAgentMixin,
    ForkAgentMixin,
    BlockingPreToolUseHookAgentMixin,
)

NOTHING: set[type] = set()
IN_PLACE: set[type] = {ForkInPlaceAgentMixin}
FORKS: set[type] = {ForkInPlaceAgentMixin, ForkAgentMixin}
SUBAGENTS: set[type] = {SubagentStartHookAgentMixin, SubagentStopHookAgentMixin}


@pytest.mark.parametrize(
    ("kind", "protocol", "mixins"),
    [
        (HarnessKind.CLAUDE, ClaudeCodeAgent, set(EVERY_MIXIN)),
        (
            HarnessKind.CODEX,
            CodexAgent,
            set(EVERY_MIXIN)
            - {LoopCommandAgentMixin, BlockingPreToolUseHookAgentMixin},
        ),
        (HarnessKind.CURSOR_AGENT, CursorAgent, SUBAGENTS),
        (HarnessKind.OPENCODE, OpenCodeAgent, IN_PLACE),
        (HarnessKind.MIMO, MiMoCodeAgent, IN_PLACE),
        (HarnessKind.MCODE, MiniMaxCodeAgent, SUBAGENTS),
        (
            HarnessKind.QWEN,
            QwenCodeAgent,
            IN_PLACE | {BlockingPreToolUseHookAgentMixin, MemoryAgentMixin},
        ),
        (
            HarnessKind.KIMI,
            KimiCodeAgent,
            {
                GoalCommandAgentMixin,
                SteeringAgentMixin,
                PermissionRequestHookAgentMixin,
                AskUserHookAgentMixin,
            }
            | FORKS,
        ),
        (HarnessKind.GROK, GrokBuildAgent, IN_PLACE | {MemoryAgentMixin}),
        (
            HarnessKind.PI,
            PiAgent,
            IN_PLACE | {SteeringAgentMixin, AskUserHookAgentMixin},
        ),
        (
            HarnessKind.OMP,
            OhMyPiAgent,
            IN_PLACE | {SteeringAgentMixin, AskUserHookAgentMixin},
        ),
        (HarnessKind.AGY, AntigravityAgent, NOTHING),
        (HarnessKind.DSH, DeepSeekHarnessAgent, {GoalCommandAgentMixin}),
        (HarnessKind.DEVIN, DevinAgent, NOTHING),
        (HarnessKind.LITELLM, LiteLLMAgent, FORKS),
        (HarnessKind.ACP, AcpAgent, IN_PLACE),
    ],
)
def test_each_harness_asks_for_what_it_can_do(
    kind: HarnessKind, protocol: type, mixins: set[type]
) -> None:
    assert HARNESS_AGENTS[kind] is protocol
    assert Agent in protocol.__mro__
    assert {one for one in EVERY_MIXIN if one in protocol.__mro__} == mixins


def test_every_harness_has_a_protocol() -> None:
    assert set(HARNESS_AGENTS) == set(HarnessKind)


def test_each_harness_takes_the_modes_its_driver_says(engine: mock.Mock) -> None:
    def harness(kind: str) -> tuple[frozenset[type], frozenset[str]]:
        return frozenset(), frozenset({"mcp"} if kind == "litellm" else {"cli", "mcp"})

    engine.harness = harness

    assert set(REFLECTIVE_MODES) == set(HarnessKind)
    assert REFLECTIVE_MODES[HarnessKind.LITELLM] == frozenset({"mcp"})
    assert all(
        modes == {"mcp", "cli"}
        for kind, modes in REFLECTIVE_MODES.items()
        if kind is not HarnessKind.LITELLM
    )


def test_a_harness_no_driver_answers_takes_no_modes(engine: mock.Mock) -> None:
    def harness(kind: str) -> None:
        del kind

    engine.harness = harness

    with pytest.raises(KeyError):
        REFLECTIVE_MODES[HarnessKind.KIMI]


def test_the_modes_cannot_be_changed() -> None:
    with pytest.raises(TypeError):
        REFLECTIVE_MODES[HarnessKind.KIMI] = frozenset()  # pyright: ignore[reportIndexIssue]


def test_the_harness_protocols_cannot_be_changed() -> None:
    with pytest.raises(TypeError):
        HARNESS_AGENTS[HarnessKind.CLAUDE] = Agent  # pyright: ignore[reportIndexIssue]


def test_an_outworlder_is_an_agent() -> None:
    assert Agent in inspect.getmro(Outworlder)


@pytest.mark.parametrize(
    ("common", "parts"),
    [
        (
            SubagentHookAgentMixin,
            {SubagentStartHookAgentMixin, SubagentStopHookAgentMixin},
        ),
        (InteractiveAgentMixin, {SteeringAgentMixin, AskUserHookAgentMixin}),
        (
            SupervisedAgentMixin,
            {
                SteeringAgentMixin,
                AskUserHookAgentMixin,
                GoalCommandAgentMixin,
                PermissionRequestHookAgentMixin,
            },
        ),
        (ForkAgentMixin, {ForkInPlaceAgentMixin}),
    ],
)
def test_a_common_set_is_its_parts(common: type, parts: set[type]) -> None:
    assert {one for one in EVERY_MIXIN if one in common.__mro__} - {common} == parts


def test_a_common_set_is_served_where_each_part_is() -> None:
    def serving(common: type) -> set[HarnessKind]:
        parts = {one for one in EVERY_MIXIN if one in common.__mro__}
        return {
            kind
            for kind, protocol in HARNESS_AGENTS.items()
            if parts <= set(protocol.__mro__)
        }

    assert serving(InteractiveAgentMixin) == {
        HarnessKind.CLAUDE,
        HarnessKind.CODEX,
        HarnessKind.KIMI,
        HarnessKind.PI,
        HarnessKind.OMP,
    }
    assert serving(SupervisedAgentMixin) == {
        HarnessKind.CLAUDE,
        HarnessKind.CODEX,
        HarnessKind.KIMI,
    }


# ------------------------------------------------------------------ what hmz.model writes


def test_the_budget_and_the_harnesses_are_hmz_models_own_classes() -> None:
    import hmz.model.budget
    import hmz.model.kinds

    assert Budget is hmz.model.budget.Budget
    assert Graceful is hmz.model.budget.Graceful
    assert Usage is hmz.model.budget.Usage
    assert HarnessKind is hmz.model.kinds.HarnessKind
