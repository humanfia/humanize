"""How a Claude Code process is billed: what its evidence classifies it as, and what holds it.

The evidence is what Claude Code 2.1.346 was seen to say, with fake credentials and no network:
`claude auth status --json` for each way it is pointed at a backend, a process's `system/init`,
and the settings layers it resolves its environment from.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

from hmz.harnessdrivers.builtin.claude.claude_driver.claude_billing import (
    CREDENTIALS,
    ROUTES,
    UNREAD,
    Basis,
    Environment,
    Held,
    classify,
    environment,
    invalidated,
    pins,
    stamp,
)
from hmz.harnessdrivers.builtin.claude.claude_driver.claude_settings import (
    Unreadable,
    parsed,
)
from hmz.harnessdrivers.engine import Counting, prices

_MAX = {
    "authMethod": "claude.ai",
    "apiProvider": "firstParty",
    "subscriptionType": "max",
}
_ENTERPRISE = {**_MAX, "subscriptionType": "enterprise"}
_TOKEN = {"authMethod": "oauth_token", "apiProvider": "firstParty"}
_KEY = {"authMethod": "api_key", "apiProvider": "firstParty"}
_SERVED = {"served_by_anthropic": True, "apiKeySource": "none"}
_KEYED = {"served_by_anthropic": True, "apiKeySource": "ANTHROPIC_API_KEY"}
_GATED = {"served_by_anthropic": False, "apiKeySource": "none"}
_US = json.dumps({"inference_geo": "us"})


def _env(**values: str) -> Environment:
    return Environment(values)


def _cloud(provider: str) -> dict[str, str]:
    return {"authMethod": "third_party", "apiProvider": provider}


@pytest.mark.parametrize(
    ("status", "env", "init", "basis", "place"),
    [
        # A plan that includes its use, nothing outranking it: the one exact class.
        (_MAX, _env(), _SERVED, Basis.SUBSCRIPTION, ""),
        ({**_MAX, "subscriptionType": "team"}, _env(), _SERVED, Basis.SUBSCRIPTION, ""),
        # Any credential that can outrank the sign-in -- a header of any kind among them, one
        # whose value cannot be told, a key helper -- a key the init names, or a managed
        # policy helper: unresolved, never exact.
        (
            _MAX,
            _env(ANTHROPIC_CUSTOM_HEADERS="X-Team: a"),
            _SERVED,
            Basis.UNRESOLVED,
            "",
        ),
        (
            _MAX,
            Environment({}, frozenset({"ANTHROPIC_AUTH_TOKEN"})),
            _SERVED,
            Basis.UNRESOLVED,
            "",
        ),
        (_MAX, Environment({}, helper=True), _SERVED, Basis.UNRESOLVED, ""),
        (_MAX, Environment({}, helper=None), _SERVED, Basis.UNRESOLVED, ""),
        (_MAX, _env(), _KEYED, Basis.UNRESOLVED, ""),
        # An init that does not say where its key comes from confirms nothing.
        (_MAX, _env(), {"served_by_anthropic": True}, Basis.UNRESOLVED, ""),
        (_MAX, Environment({}, policed=True), _SERVED, Basis.UNRESOLVED, ""),
        # An Enterprise plan bills every token: accounted, at the geography asked.
        (_ENTERPRISE, _env(), _SERVED, Basis.PER_TOKEN, ""),
        (
            _ENTERPRISE,
            _env(CLAUDE_CODE_EXTRA_BODY=_US),
            _SERVED,
            Basis.PER_TOKEN,
            prices.ANTHROPIC_US,
        ),
        # A geography that cannot be read is priced at the US-only rate: over, not under.
        (
            _KEY,
            _env(CLAUDE_CODE_EXTRA_BODY="{nope"),
            _KEYED,
            Basis.PER_TOKEN,
            prices.ANTHROPIC_US,
        ),
        (
            _KEY,
            _env(CLAUDE_CODE_EXTRA_BODY='{"inference_geo": "eu"}'),
            _KEYED,
            Basis.PER_TOKEN,
            prices.ANTHROPIC_US,
        ),
        (
            _KEY,
            _env(CLAUDE_CODE_EXTRA_BODY='{"inference_geo": "global"}'),
            _KEYED,
            Basis.PER_TOKEN,
            "",
        ),
        # A sign-in naming no plan, or one nothing here knows.
        ({**_MAX, "subscriptionType": None}, _env(), _SERVED, Basis.UNRESOLVED, ""),
        ({**_MAX, "subscriptionType": "galaxy"}, _env(), _SERVED, Basis.UNRESOLVED, ""),
        # `oauth_token` is a setup token only where CLAUDE_CODE_OAUTH_TOKEN alone is set.
        (_TOKEN, _env(CLAUDE_CODE_OAUTH_TOKEN="t"), _SERVED, Basis.PER_TOKEN, ""),
        (_TOKEN, _env(), _SERVED, Basis.UNRESOLVED, ""),
        (
            _TOKEN,
            _env(CLAUDE_CODE_OAUTH_TOKEN="t", ANTHROPIC_AUTH_TOKEN="b"),
            _SERVED,
            Basis.UNRESOLVED,
            "",
        ),
        (
            _TOKEN,
            Environment({}, frozenset({"CLAUDE_CODE_OAUTH_TOKEN"})),
            _SERVED,
            Basis.UNRESOLVED,
            "",
        ),
        # A key the init says is none is evidence contradicting itself.
        (_KEY, _env(), _SERVED, Basis.UNRESOLVED, ""),
        # Somebody else's endpoint is a gateway before the init says so; the init is final.
        (
            _MAX,
            _env(ANTHROPIC_BASE_URL="https://gw.example/v1"),
            None,
            Basis.GATEWAY,
            "",
        ),
        (
            _MAX,
            _env(ANTHROPIC_BASE_URL="https://api.anthropic.com"),
            None,
            Basis.SUBSCRIPTION,
            "",
        ),
        (_MAX, _env(), _GATED, Basis.GATEWAY, ""),
        (
            _KEY,
            _env(CLAUDE_CODE_EXTRA_BODY=_US),
            _GATED,
            Basis.GATEWAY,
            prices.ANTHROPIC_US,
        ),
        (_MAX, _env(), {"apiKeySource": "none"}, Basis.UNRESOLVED, ""),
        # An endpoint whose value cannot be told is no gateway before the init, which decides.
        (
            _KEY,
            Environment({}, frozenset({"ANTHROPIC_BASE_URL"})),
            None,
            Basis.PER_TOKEN,
            "",
        ),
        (
            _KEY,
            Environment({}, frozenset({"ANTHROPIC_BASE_URL"})),
            _GATED,
            Basis.GATEWAY,
            "",
        ),
        # The clouds that price themselves, at their premium; those Anthropic runs, per token.
        (_cloud("bedrock"), _env(), None, Basis.CLOUD, prices.CLOUD_REGIONAL),
        (_cloud("vertex"), _env(), None, Basis.CLOUD, prices.CLOUD_REGIONAL),
        (_cloud("foundry"), _env(), None, Basis.CLOUD, prices.FOUNDRY_ZONE),
        (
            _cloud("anthropicAws"),
            _env(CLAUDE_CODE_EXTRA_BODY=_US),
            None,
            Basis.PER_TOKEN,
            prices.ANTHROPIC_US,
        ),
        (_cloud("elsewhere"), _env(), None, Basis.UNRESOLVED, ""),
        (
            {"authMethod": "none", "apiProvider": "firstParty"},
            _env(),
            _SERVED,
            Basis.UNRESOLVED,
            "",
        ),
        ({}, _env(), None, Basis.UNRESOLVED, ""),
    ],
)
def test_a_process_is_classified_by_what_its_evidence_positively_says(
    status: dict[str, Any],
    env: Environment,
    init: dict[str, Any] | None,
    basis: Basis,
    place: str,
) -> None:
    billed = classify(status, env, init, pinned=False)
    assert (billed.basis, billed.place) == (basis, place)
    assert billed.counting is {
        Basis.SUBSCRIPTION: Counting.EXACT,
        Basis.UNRESOLVED: Counting.UNKNOWN,
    }.get(basis, Counting.ACCOUNTED)
    assert billed.why or basis is Basis.SUBSCRIPTION


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://me:secret@gw.example",
        "https://gw.example/v1?api_key=secret",
        "https://gw.example/v1#secret",
        "https://user:secret@[invalid",
        "gw.example",
    ],
)
def test_under_a_strict_cap_an_endpoint_that_could_carry_a_credential_is_unresolved(
    endpoint: str,
) -> None:
    # Never written on a command line, so nothing holds it for the run.
    env = _env(ANTHROPIC_BASE_URL=endpoint)
    assert classify(_KEY, env, _KEYED, pinned=True).basis is Basis.UNRESOLVED
    assert "ANTHROPIC_BASE_URL" not in pins(env)["env"]


def test_a_claude_whose_settings_nothing_reads_is_never_exact() -> None:
    # No credential is known to be absent, so no plan is known to be all that bills it, and
    # what it asks of where is unknown; under a strict cap nothing could hold it anyway.
    unread = classify(_MAX, UNREAD, _SERVED, pinned=False)
    assert (unread.basis, unread.place) == (Basis.UNRESOLVED, prices.ANTHROPIC_US)
    assert classify(_MAX, UNREAD, _SERVED, pinned=True).basis is Basis.UNRESOLVED
    keyed = classify(_KEY, UNREAD, _KEYED, pinned=False)
    assert (keyed.basis, keyed.place) == (Basis.PER_TOKEN, prices.ANTHROPIC_US)


def test_the_pins_hold_every_input_at_its_launch_value_and_write_no_credential() -> (
    None
):
    env = Environment(
        {
            "ANTHROPIC_API_KEY": "sk-ant-not-a-key",
            "ANTHROPIC_BASE_URL": "https://gw.example",
            "ANTHROPIC_BEDROCK_BASE_URL": "https://me:secret@bedrock.example",
        },
        frozenset({"CLAUDE_CODE_USE_VERTEX"}),
    )
    held = pins(env)
    said = held["env"]
    # Every unset credential empty, the one set not written at all.
    assert "ANTHROPIC_API_KEY" not in said
    assert all(said[name] == "" for name in CREDENTIALS if name != "ANTHROPIC_API_KEY")
    # Every route at its value, empty where unset -- but not one carrying credentials, nor
    # one only managed sources decide.
    assert said["ANTHROPIC_BASE_URL"] == "https://gw.example"
    assert said["CLAUDE_CODE_USE_BEDROCK"] == ""
    assert "ANTHROPIC_BEDROCK_BASE_URL" not in said
    assert "CLAUDE_CODE_USE_VERTEX" not in said
    assert set(said) <= {*CREDENTIALS, *ROUTES, "CLAUDE_CODE_EXTRA_BODY"}
    # Nothing asked of where, said as an empty body; no key helper, said as none.
    assert said["CLAUDE_CODE_EXTRA_BODY"] == "{}"
    assert held["apiKeyHelper"] == ""
    assert "apiKeyHelper" not in pins(Environment({}, helper=True))
    assert (
        pins(_env(CLAUDE_CODE_EXTRA_BODY=_US))["env"]["CLAUDE_CODE_EXTRA_BODY"] == _US
    )


def test_the_environment_resolves_as_claude_code_ranks_its_layers() -> None:
    managed = [
        {"env": {"CLAUDE_CODE_EXTRA_BODY": _US}},
        {
            "env": {
                "CLAUDE_CODE_EXTRA_BODY": "{}",
                "ANTHROPIC_BASE_URL": "https://m.example",
            }
        },
    ]
    ranked = [
        {"env": {"ANTHROPIC_BASE_URL": "https://gw.example"}},
        {
            "env": {
                "ANTHROPIC_BASE_URL": "https://other.example",
                "ANTHROPIC_API_KEY": "k",
            }
        },
        {"apiKeyHelper": "echo k"},
    ]
    env = environment(
        managed,
        ranked,
        {"ANTHROPIC_API_KEY": "process", "CLAUDE_CODE_USE_BEDROCK": "1"},
    )
    # The highest layer setting a variable wins -- the managed sources over every other, the
    # first of them over the rest -- and the process's own environment only where no layer
    # says it.
    assert env.values["CLAUDE_CODE_EXTRA_BODY"] == _US
    assert env.values["ANTHROPIC_BASE_URL"] == "https://m.example"
    assert env.values["ANTHROPIC_API_KEY"] == "k"
    assert env.values["CLAUDE_CODE_USE_BEDROCK"] == "1"
    assert env.helper is True
    # A higher layer's empty helper is no helper; a value that is no string cannot be told.
    assert (
        environment([], [{"apiKeyHelper": ""}, {"apiKeyHelper": "echo k"}], {}).helper
        is False
    )
    torn = environment([], [{"env": {"ANTHROPIC_PROFILE": 1}}], {})
    assert torn.unreadable == {"ANTHROPIC_PROFILE"}
    assert classify(_MAX, torn, _SERVED, pinned=False).basis is Basis.UNRESOLVED
    assert environment([{"policyHelper": {"path": "/x"}}], [], {}).policed


def test_the_managed_stamp_moves_only_with_what_decides_the_billing() -> None:
    managed = [{"env": {"ANTHROPIC_BASE_URL": "https://gw.example"}, "permissions": {}}]
    same = stamp(managed)
    # Anything else rewritten, or written back the same, is no change...
    assert stamp([{**managed[0], "permissions": {"deny": ["Bash"]}}]) == same
    assert stamp([dict(managed[0])]) == same
    # ...a credential, a route, a helper or the rank they come in is.
    keyed = {
        "env": {"ANTHROPIC_BASE_URL": "https://gw.example", "ANTHROPIC_API_KEY": "k"}
    }
    assert stamp([keyed]) != same
    assert stamp([{**managed[0], "apiKeyHelper": "echo k"}]) != same
    assert stamp([{}, *managed]) != same


@pytest.mark.parametrize(
    ("status", "init"),
    [
        # An init saying its key comes from nowhere in particular confirms nothing.
        (_MAX, {"served_by_anthropic": True, "apiKeySource": ""}),
        (_TOKEN, {"served_by_anthropic": True, "apiKeySource": ""}),
        # A probe answering what is no name for a sign-in, a provider or a plan.
        ({"authMethod": ["claude.ai"], "apiProvider": "firstParty"}, _SERVED),
        ({"authMethod": "claude.ai", "apiProvider": {"x": 1}}, _SERVED),
        ({**_MAX, "subscriptionType": ["max"]}, _SERVED),
    ],
)
def test_evidence_that_is_empty_or_malformed_confirms_nothing(
    status: dict[str, Any], init: dict[str, Any]
) -> None:
    env = _env(CLAUDE_CODE_OAUTH_TOKEN="t") if status is _TOKEN else _env()
    assert classify(status, env, init, pinned=False).basis is Basis.UNRESOLVED


def test_a_layer_setting_a_variable_to_null_sets_it_to_what_cannot_be_told() -> None:
    nulled = environment(
        [],
        [{"env": {"ANTHROPIC_BASE_URL": None, "ANTHROPIC_CUSTOM_HEADERS": None}}],
        {"ANTHROPIC_BASE_URL": "https://api.anthropic.com"},
    )
    assert {"ANTHROPIC_BASE_URL", "ANTHROPIC_CUSTOM_HEADERS"} <= nulled.unreadable
    assert classify(_MAX, nulled, _SERVED, pinned=False).basis is Basis.UNRESOLVED
    assert "ANTHROPIC_BASE_URL" not in pins(nulled)["env"]
    assert environment([], [{"apiKeyHelper": None}], {}).helper is None
    assert stamp([{"apiKeyHelper": None}]) != stamp([{}])


def test_an_init_neither_resolves_a_launch_left_unresolved_nor_undoes_a_confirmation() -> (
    None
):
    def held(status: dict[str, Any], env: Environment) -> Held:
        return Held(
            env, "{}", status, "", classify(status, env, pinned=False), pinned=False
        )

    # Unresolved as it launched, for what no init can answer: so it stays.
    shadowed = held(_MAX, _env(ANTHROPIC_API_KEY="k")).confirmed(_SERVED)
    assert (shadowed.billed.basis, shadowed.billed.confirmed) == (
        Basis.UNRESOLVED,
        True,
    )
    # Confirmed served by Anthropic, then said to be served by something else: not known.
    served = held(_MAX, _env()).confirmed(_SERVED)
    assert served.billed.basis is Basis.SUBSCRIPTION
    assert served.confirmed(_GATED).billed.basis is Basis.UNRESOLVED
    # A process started again under it is unconfirmed until its own init.
    assert not served.anew().billed.confirmed


def test_an_init_resolves_a_gateway_a_launch_could_not_but_not_what_made_it_invalid() -> (
    None
):
    # Nothing read of its settings, signed in with a token that can be anything: open at
    # launch, and a gateway once its init says something other than Anthropic serves it.
    opened = Held(
        UNREAD, "{}", _TOKEN, "", classify(_TOKEN, UNREAD, pinned=False), False
    )
    assert opened.billed.basis is Basis.UNRESOLVED
    gated = opened.confirmed(_GATED)
    assert (gated.billed.basis, gated.billed.place) == (
        Basis.GATEWAY,
        prices.ANTHROPIC_US,
    )
    # What moved as it was read stays invalid whatever an init says.
    moved = replace(opened, invalid="its managed settings changed while it was read")
    assert moved.confirmed(_GATED).billed.basis is Basis.UNRESOLVED


def test_a_settings_file_caught_half_written_is_never_a_layer_saying_nothing() -> None:
    assert parsed(b"", "settings.json") == {}
    assert parsed(b'{"env": {}}', "settings.json") == {"env": {}}
    with pytest.raises(Unreadable):
        parsed(
            b'{"env": {"CLAUDE_CODE_EXTRA_BODY": "{\\"inference_geo', "settings.json"
        )


def test_an_invalid_process_is_still_priced_at_the_geography_it_asks() -> None:
    us = _env(CLAUDE_CODE_EXTRA_BODY=_US)
    served = Held(
        us, "{}", _ENTERPRISE, "", classify(_ENTERPRISE, us, pinned=False), False
    )
    contradicted = served.confirmed(_SERVED).confirmed(_GATED)
    assert (contradicted.billed.basis, contradicted.billed.place) == (
        Basis.UNRESOLVED,
        prices.ANTHROPIC_US,
    )


def test_a_managed_plist_that_does_not_decode_cannot_be_read() -> None:
    with pytest.raises(Unreadable):
        parsed(b"<plist><dict>", "com.anthropic.claudecode.plist")


@pytest.mark.parametrize(
    "held",
    [
        b"<plist><dict><key>stamp</key><date>2026-12-18T00:30:00.000Z</date></dict></plist>",
        b"<plist><key>env</key></plist>",
    ],
)
def test_a_plist_whose_decoder_fails_any_way_cannot_be_read(held: bytes) -> None:
    with pytest.raises(Unreadable):
        parsed(held, "com.anthropic.claudecode.plist")


def test_an_invalidated_cloud_keeps_its_premium_and_a_plan_gives_way_to_its_geography() -> (
    None
):
    us = _env(CLAUDE_CODE_EXTRA_BODY=_US)
    cloud = classify(_cloud("bedrock"), us, pinned=False)
    plan = classify(_MAX, us, _SERVED, pinned=False)
    assert invalidated(cloud, "moved", us).place == prices.CLOUD_REGIONAL
    assert invalidated(plan, "moved", us).place == prices.ANTHROPIC_US
    assert invalidated(plan, "moved", us).basis is Basis.UNRESOLVED
