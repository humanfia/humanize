"""`hmz.harnessdrivers._engine.prices`: unit prices, and what tokens come to at them.

As the owner hands the list over: nothing here fetches it or keeps it.
"""

from __future__ import annotations

import contextlib
import json
import re
from collections import Counter
from typing import Any

import pytest

from hmz.harnessdrivers._engine import prices


def _model(
    ident: str, name: str, provider: str = "anthropic", **per: float
) -> dict[str, Any]:
    return {
        "id": ident,
        "name": name,
        "provider": provider,
        "pricingItems": [
            {"category": f"{kind}_tokens", "price": rate} for kind, rate in per.items()
        ],
    }


def _listing(**overrides: Any) -> dict[str, Any]:
    newest = {
        "date": "2026-09-01",
        "models": [
            {
                **_model("claude-sonnet-5", "Claude Sonnet 5", input=3, output=15),
                "pricingItems": [
                    {"category": "input_tokens", "price": 3},
                    {"category": "input_tokens", "price": 6},  # a longer-context tier
                    {"category": "output_tokens", "price": 15},
                    {"category": "cache_read_tokens", "price": 0.3},
                    {"category": "cache_write_tokens", "price": 3.75},
                    {"category": "cache_storage", "price": 4.5},
                ],
            },
            _model("claude-haiku-4.5", "Claude Haiku 4.5", input=1, output=5),
            _model("claude-opus-5", "Claude Opus 5", input=5, output=25),
            _model("gpt-5.6-sol", "GPT-5.6 Sol", "openai", input=2, output=8),
            _model("nameless-out", "", "x", output=2),
            _model("unpriced", "Unpriced", "x"),
            {"id": "", "pricingItems": [{"category": "input_tokens", "price": 1}]},
            {
                "id": "odd",
                "pricingItems": [
                    {"category": "input_tokens", "price": True},
                    {"category": "output_tokens", "price": -1},
                    {"category": "input_tokens", "price": "1"},
                    "junk",
                ],
            },
            "junk",
        ],
    }
    older = {"date": "2024-01-01", "models": [_model("claude-sonnet-5", "", input=99)]}
    return {
        "currency": "USD",
        "unit": "per 1M tokens",
        "versions": [older, newest, "junk"],
        **overrides,
    }


@pytest.fixture
def listed() -> prices.Listing:
    return prices.published(_listing())


def test_nothing_is_priced_before_a_list_is_handed_over() -> None:
    assert prices.NOTHING.price("claude-sonnet-5") is None
    assert prices.NOTHING.quote({"input": 1000}, "claude-sonnet-5") == prices.Quote(
        0.0, complete=False, missing=("input",)
    )


def test_the_newest_version_is_read_and_the_first_tier_of_a_kind(
    listed: prices.Listing,
) -> None:
    priced = listed.price("claude-sonnet-5")
    assert priced is not None
    # Whatever order the versions are in, and what is charged by the hour left out.
    assert priced.per_million == {
        "input": 3.0,
        "output": 15.0,
        "cache_read": 0.3,
        "cache_write": 3.75,
    }


@pytest.mark.parametrize(
    ("asked", "found"),
    [
        ("claude-sonnet-5", "claude-sonnet-5"),
        ("anthropic/claude-sonnet-5", "claude-sonnet-5"),
        ("us.anthropic.claude-sonnet-5-v1:0", "claude-sonnet-5"),
        ("Claude Sonnet 5", "claude-sonnet-5"),
        ("claude-sonnet-5@latest", "claude-sonnet-5"),
        ("claude-haiku-4-5-20251001", "claude-haiku-4.5"),
        ("claude-haiku-4-5", "claude-haiku-4.5"),
        ("aws/anthropic/bedrock-claude-opus-5", "claude-opus-5"),
        ("vertex-claude-opus-5", "claude-opus-5"),
        ("openai/GPT-5.6-SOL", "gpt-5.6-sol"),
    ],
)
def test_price_matches_spellings_of_one_model(
    listed: prices.Listing, asked: str, found: str
) -> None:
    priced = listed.price(asked)
    assert priced is not None
    assert priced.model == found


@pytest.mark.parametrize("asked", ["gpt-5", "claude-sonnet", "unpriced", "", "odd"])
def test_price_never_guesses(listed: prices.Listing, asked: str) -> None:
    assert listed.price(asked) is None


def test_price_carries_the_provider(listed: prices.Listing) -> None:
    priced = listed.price("gpt-5.6-sol")
    assert priced is not None
    assert priced.provider == "openai"
    assert priced.per_million == {"input": 2.0, "output": 8.0}


@pytest.mark.parametrize(
    ("usage", "dollars"),
    [
        ({"input": 1_000_000, "output": 1_000_000}, 18.0),
        ({"input": 500_000}, 1.5),
        # Reasoning is billed as output.
        ({"reasoning": 1_000_000}, 15.0),
        ({"cache_read": 1_000_000}, 0.3),
        # A kind nobody prices adds nothing, but the rest still count.
        ({"input": 1_000_000, "mystery": 10**9}, 3.0),
    ],
)
def test_cost(listed: prices.Listing, usage: dict[str, float], dollars: float) -> None:
    assert listed.quote(usage, "claude-sonnet-5").dollars == pytest.approx(dollars)


def test_a_cache_write_falls_back_to_the_input_price(listed: prices.Listing) -> None:
    assert listed.quote(
        {"cache_write": 1_000_000}, "gpt-5.6-sol"
    ).dollars == pytest.approx(2.0)


def test_a_cache_read_never_falls_back_to_the_input_price(
    listed: prices.Listing,
) -> None:
    assert listed.quote({"cache_read": 1_000_000}, "gpt-5.6-sol") == prices.Quote(
        0.0, complete=False, missing=("cache_read",)
    )


@pytest.mark.parametrize(
    ("usage", "missing"),
    [
        ({}, ()),
        ({"input": 0, "output": 0}, ()),
        ({"mystery": 100}, ("mystery",)),
        ({"input": -5}, ()),
    ],
)
def test_a_kind_nobody_prices_is_named_and_never_known_to_be_free(
    listed: prices.Listing, usage: dict[str, float], missing: tuple[str, ...]
) -> None:
    assert listed.quote(usage, "claude-sonnet-5") == prices.Quote(
        0.0, complete=not missing, missing=missing
    )


def _in_yuan(**overrides: Any) -> dict[str, Any]:
    """The listing with a model priced in yuan, the first input item of it in dollars."""
    listing = _listing(**overrides)
    listing["versions"][1]["models"].append(
        {
            "id": "glm-5.3",
            "name": "GLM-5.3",
            "provider": "zhipu",
            "pricingItems": [
                {"category": "input_tokens", "price": 8, "currency": "CNY"},
                {"category": "input_tokens", "price": 1.5},
                {"category": "output_tokens", "price": 28, "currency": "CNY"},
            ],
        }
    )
    listing["versions"][1]["models"].append(
        {
            "id": "yuan-only",
            "pricingItems": [
                {"category": "output_tokens", "price": 4, "currency": "CNY"}
            ],
        }
    )
    return listing


def test_a_price_in_yuan_is_turned_into_dollars_at_the_lists_rate() -> None:
    listing = prices.published(_in_yuan(exchangeRate={"pair": "USD/CNY", "usdCny": 8}))
    priced = listing.price("glm-5.3")
    assert priced is not None
    assert priced.per_million == {"input": 1.0, "output": 3.5}
    yuan = listing.price("yuan-only")
    assert yuan is not None
    assert yuan.per_million == {"output": 0.5}
    # An item that names no currency is in dollars.
    sonnet = listing.price("claude-sonnet-5")
    assert sonnet is not None
    assert sonnet.per_million["input"] == 3.0


@pytest.mark.parametrize(
    "rate",
    [
        None,
        {"pair": "USD/EUR", "usdCny": 8},
        {"pair": "USD/CNY", "usdCny": 0},
        {"pair": "USD/CNY", "usdCny": -8},
        {"pair": "USD/CNY", "usdCny": float("nan")},
        {"pair": "USD/CNY", "usdCny": True},
        {"pair": "USD/CNY", "usdCny": "8"},
        {"pair": "USD/CNY"},
        "8",
    ],
)
def test_a_price_in_yuan_without_a_usable_rate_is_left_out(rate: object) -> None:
    said = _in_yuan() if rate is None else _in_yuan(exchangeRate=rate)
    listing = prices.published(said)
    priced = listing.price("glm-5.3")
    assert priced is not None
    # The dollar item behind it is taken instead; the yuan never lands as dollars.
    assert priced.per_million == {"input": 1.5}
    assert listing.price("yuan-only") is None


@pytest.mark.parametrize(
    "said",
    [
        _listing(currency="EUR"),
        _listing(unit="per 1K tokens"),
        _listing(versions=[]),
        _listing(versions="not a list"),
        _listing(versions=[{"date": "2026-01-01", "models": []}]),
        _listing(versions=[{"date": "2026-01-01", "models": [_model("x", "X")]}]),
    ],
)
def test_a_list_that_cannot_be_read_as_dollars_a_token_prices_nothing(
    said: dict[str, Any],
) -> None:
    listing = prices.published(said)
    assert all(
        listing.price(model) is None for model in ("claude-sonnet-5", "x", "unpriced")
    )


def _bad(rate: str) -> str:
    """A listing whose one odd model is priced at `rate`, as JSON spells it."""
    listing = _listing()
    listing["versions"][1]["models"].append(
        _model("bad-model", "Bad Model", output=12345)
    )
    return json.dumps(listing).replace("12345", rate)


@pytest.mark.parametrize(
    "rate", ["NaN", "Infinity", "-Infinity", "1e400", "1" + "0" * 400]
)
def test_a_price_that_is_not_a_number_refuses_every_price(rate: str) -> None:
    with pytest.raises(
        prices.PriceError, match=r"bad-model's output.*the setting prices"
    ):
        prices.published(json.loads(_bad(rate)))


def _written(price: float, duration: str | None) -> dict[str, Any]:
    return {
        "category": "cache_write_tokens",
        "price": price,
        "conditions": {"contextRange": "all", "cacheDuration": duration},
    }


def _with_hours(*writes: dict[str, Any]) -> dict[str, Any]:
    """The listing with a model sold two cache writes, five-minute and one-hour (#553)."""
    listing = _listing()
    listing["versions"][1]["models"].append(
        {
            "id": "claude-opus-5-5",
            "pricingItems": [
                {"category": "input_tokens", "price": 4},
                *writes,
                {"category": "cache_read_tokens", "price": 0.2},
                {"category": "output_tokens", "price": 20},
            ],
        }
    )
    return listing


@pytest.mark.parametrize(
    "writes",
    [
        (_written(5, "5m"), _written(8, "1h")),
        (_written(8, "1h"), _written(5, "5m")),
    ],
)
def test_a_one_hour_cache_write_is_kept_beside_the_five_minute_one(
    writes: tuple[dict[str, Any], ...],
) -> None:
    listing = prices.published(_with_hours(*writes))
    priced = listing.price("claude-opus-5-5")
    assert priced is not None
    assert priced.per_million == {
        "input": 4.0,
        "cache_write": 5.0,
        "cache_write_1h": 8.0,
        "cache_read": 0.2,
        "output": 20.0,
    }
    # The issue's row: 100,000 tokens written to the one-hour cache, at list price.
    usage = {"input": 6.0, "output": 500.0, "cache_write": 100_000.0}
    assert listing.quote(
        usage, "claude-opus-5-5", hour=100_000
    ).dollars == pytest.approx(0.810024)
    # Counted as five-minute writes where nobody says otherwise, as before.
    assert listing.quote(usage, "claude-opus-5-5").dollars == pytest.approx(0.510024)
    # Writes counted in an earlier reckoning and only now said to be one-hour ones: what
    # they cost beyond the five-minute price they were counted at.
    assert listing.quote({}, "claude-opus-5-5", hour=100_000).dollars == pytest.approx(
        0.3
    )


def test_one_hour_writes_of_a_model_without_a_one_hour_price_cost_a_cache_write(
    listed: prices.Listing,
) -> None:
    usage = {"cache_write": 1_000_000.0}
    assert listed.quote(
        usage, "claude-sonnet-5", hour=1_000_000
    ).dollars == pytest.approx(3.75)


def test_a_one_hour_price_that_is_not_a_number_refuses_every_price() -> None:
    listing = _with_hours(_written(5, "5m"), _written(float("nan"), "1h"))
    with pytest.raises(prices.PriceError, match=r"cache_write_1h"):
        prices.published(listing)


def _ranged(
    kind: str, price: float, within: str, currency: str = "USD"
) -> dict[str, Any]:
    return {
        "category": f"{kind}_tokens",
        "price": price,
        "currency": currency,
        "conditions": {"contextRange": within, "cacheDuration": None},
    }


def _with_tiers(*models: dict[str, Any]) -> dict[str, Any]:
    """The listing with models priced higher past a long-context line (#554)."""
    listing = _listing(exchangeRate={"pair": "USD/CNY", "usdCny": 5.0})
    listing["versions"][1]["models"].extend(models)
    return listing


#: Priced the way the list prices GPT-6 Astra: a request past 272k tokens of prompt is
#: priced at the dearer tier for the whole of it.
_LONG = {
    "id": "long-1",
    "pricingItems": [
        _ranged("input", 2, "input <= 272k tokens"),
        _ranged("cache_read", 0.1, "input <= 272k tokens"),
        _ranged("output", 10, "input <= 272k tokens"),
        _ranged("input", 4, "input > 272k tokens"),
        _ranged("cache_read", 0.2, "input > 272k tokens"),
        _ranged("output", 15, "input > 272k tokens"),
    ],
}


@pytest.fixture
def tiered() -> prices.Listing:
    return prices.published(
        _with_tiers(
            _LONG,
            {
                "id": "stepped-1",
                "pricingItems": [
                    _ranged("input", 1, "input < 32k tokens", "CNY"),
                    _ranged("input", 2, "input >= 32k tokens", "CNY"),
                    _ranged("output", 4, "input <= 32k tokens"),
                    _ranged("output", 5, "32k < input <= 128k tokens"),
                    _ranged("output", 6, "128K < input <= 256k tokens"),
                    _ranged("output", 7, "256k < prompt <= 1M tokens"),
                    _ranged("output", 8, "prompt > 1.5M tokens"),
                    _ranged("output", 9, "input > some tokens"),
                ],
            },
            {
                "id": "hours-1",
                "pricingItems": [
                    _ranged("input", 1, "input <= 200k tokens"),
                    _ranged("input", 2, "input > 200k tokens"),
                    *(
                        {
                            "category": "cache_write_tokens",
                            "price": rate,
                            "conditions": {"contextRange": within, "cacheDuration": d},
                        }
                        for rate, within, d in [
                            (1.25, "input <= 200k tokens", "5m"),
                            (2, "input <= 200k tokens", "1h"),
                            (2.5, "input > 200k tokens", "5m"),
                            (4, "input > 200k tokens", "1h"),
                        ]
                    ),
                    _ranged("input", 3, "input > 400k tokens"),
                ],
            },
        ),
    )


def test_each_long_context_tier_is_kept_by_the_line_it_is_above(
    tiered: prices.Listing,
) -> None:
    priced = tiered.price("stepped-1")
    assert priced is not None
    # The standard price is `per_million`, whatever order the list gives the tiers in.
    assert priced.per_million == {"input": 0.2, "output": 4.0}
    assert priced.tiers == {
        31_999: {"input": 0.4},
        32_000: {"output": 5.0},
        128_000: {"output": 6.0},
        256_000: {"output": 7.0},
        1_500_000: {"output": 8.0},
    }
    long = tiered.price("long-1")
    assert long is not None
    assert long.per_million == {"input": 2.0, "cache_read": 0.1, "output": 10.0}
    assert long.tiers == {272_000: {"input": 4.0, "cache_read": 0.2, "output": 15.0}}
    flat = tiered.price("claude-opus-5")
    assert flat is not None
    assert flat.tiers == {}


@pytest.mark.parametrize(
    ("prompt", "line"),
    [(271_999, 0), (272_000, 0), (272_001, 272_000)],
)
def test_a_request_is_tiered_by_how_long_its_prompt_was(
    tiered: prices.Listing, prompt: int, line: int
) -> None:
    request = {"input": 1.0, "cache_read": prompt - 1.0, "output": 10.0}
    expected = {
        f"input>{line}": 1.0,
        f"cache_read>{line}": prompt - 1.0,
        f"output>{line}": 10.0,
    }
    assert tiered.tiered(request, "long-1") == (expected if line else {})


def test_a_request_is_marked_past_every_line_its_prompt_is_past(
    tiered: prices.Listing,
) -> None:
    assert tiered.tiered({"input": 200_000.0, "output": 1.0}, "stepped-1") == {
        f"{kind}>{line}": tokens
        for line in (31_999, 32_000, 128_000)
        for kind, tokens in (("input", 200_000.0), ("output", 1.0))
    }
    assert tiered.tiered({"input": 1e9}, "unlisted") == {}
    assert tiered.tiered({"input": 1e9}, "claude-opus-5") == {}


def test_a_request_past_the_line_is_priced_at_its_tier_and_a_total_is_not(
    tiered: prices.Listing,
) -> None:
    # One request of 300k tokens of prompt costs what the list says past the line.
    one = {"input": 300_000.0, "output": 1000.0}
    marked = tiered.tiered(one, "long-1")
    assert tiered.quote(one, "long-1", tiered=marked).dollars == pytest.approx(
        0.3 * 4 + 0.001 * 15
    )
    # Two of 150k each, the same tokens added up, are both under it.
    assert tiered.tiered({"input": 150_000.0, "output": 500.0}, "long-1") == {}
    assert tiered.quote(one, "long-1").dollars == pytest.approx(0.3 * 2 + 0.001 * 10)


def test_a_tier_that_does_not_price_a_kind_leaves_it_at_the_standard_price(
    tiered: prices.Listing,
) -> None:
    usage = {"input": 1_000_000.0, "output": 1_000_000.0}
    # `stepped-1` past 31,999 prices input alone: its output there is the standard price.
    marked = {"input>31999": 1_000_000.0, "output>31999": 1_000_000.0, "odd": 1.0}
    assert tiered.quote(usage, "stepped-1", tiered=marked).dollars == pytest.approx(
        0.4 + 4
    )


def test_one_hour_writes_past_the_line_are_priced_at_the_tiers_one_hour_rate(
    tiered: prices.Listing,
) -> None:
    one = {"input": 10.0, "cache_read": 150_000.0, "cache_write": 100_000.0}
    marked = tiered.tiered(one, "hours-1", hour=100_000)
    assert marked["cache_write_1h>200000"] == 100_000
    bill = tiered.quote(one, "hours-1", hour=100_000, tiered=marked).dollars
    assert bill == pytest.approx(10 * 2 / 1e6 + 0.4)
    # Under the line, the standard one-hour rate.
    assert tiered.tiered({"input": 10.0}, "hours-1", hour=5) == {}
    assert tiered.quote(one, "hours-1", hour=100_000).dollars == pytest.approx(
        10 / 1e6 + 0.2
    )


def test_a_tier_pricing_a_one_hour_write_alone_keeps_the_standard_five_minute_one() -> (
    None
):
    hour = {"cacheDuration": "1h"}
    listing = prices.published(
        _with_tiers(
            {
                "id": "sparse-1",
                "pricingItems": [
                    _ranged("input", 1, "all"),
                    _written(3, "5m"),
                    _written(4, "1h"),
                    {
                        **_ranged("cache_write", 8, "input > 200k tokens"),
                        "conditions": {"contextRange": "input > 200k tokens", **hour},
                    },
                ],
            }
        ),
    )
    one = {"cache_write": 1_000_000.0}
    marked = listing.tiered(one, "sparse-1", hour=1_000_000)

    # Its own one-hour price past the line, over the five-minute one it inherits.
    assert listing.quote(
        one, "sparse-1", hour=1_000_000, tiered=marked
    ) == prices.Quote(8.0, complete=True)


def test_one_hour_writes_all_past_a_line_whose_tier_sells_them_are_known() -> None:
    listing = prices.published(
        _with_tiers(
            {
                "id": "hourless-1",
                "pricingItems": [
                    _ranged("input", 1, "all"),
                    _written(3, "5m"),
                    {
                        **_ranged("cache_write", 8, "input > 200k tokens"),
                        "conditions": {
                            "contextRange": "input > 200k tokens",
                            "cacheDuration": "1h",
                        },
                    },
                ],
            }
        ),
    )
    one = {"cache_write": 1_000_000.0}

    # None under the line, where the list sells no one-hour write.
    marked = listing.tiered(one, "hourless-1", hour=1_000_000)
    assert listing.quote(
        one, "hourless-1", hour=1_000_000, tiered=marked
    ) == prices.Quote(8.0, complete=True)
    # And one under it.
    assert not listing.quote(one, "hourless-1", hour=1_000_000).complete


def test_a_quote_rounds_as_a_budget_counts_it(listed: prices.Listing) -> None:
    usage = {"input": 99_000, "output": 500}

    # To the last bit as a budget always counted it, so that one spent to the cent is spent.
    assert listed.quote(usage, "gpt-5.6-sol").dollars == (
        99_000 * 2.0 / 1e6 + 500 * 8.0 / 1e6
    )


def test_a_quote_past_what_a_float_holds_is_not_known() -> None:
    listing = _listing()
    listing["versions"][1]["models"].append(
        _model("dear-1", "Dear 1", "x", input=1e308)
    )
    listing = prices.published(listing)
    priced = listing

    # Scaled before it is summed: ten tokens at that rate are a number of dollars.
    assert priced.quote({"input": 10}, "dear-1") == prices.Quote(1e303, complete=True)
    assert not priced.quote({"input": 1e12}, "dear-1").complete


def test_a_kind_a_tier_does_not_price_costs_what_it_costs_at_the_line_below(
    tiered: prices.Listing,
) -> None:
    # Past 400k `hours-1` prices input alone: its writes there are at the price past 200k,
    # and its input at the price past 400k.
    one = {"input": 500_000.0, "cache_write": 1_000_000.0}
    marked = tiered.tiered(one, "hours-1")
    assert tiered.quote(one, "hours-1", tiered=marked).dollars == pytest.approx(
        1.5 + 2.5
    )
    # And `stepped-1` prices input past 31,999 and output past 128k at what those lines say.
    two = {"input": 200_000.0, "output": 1_000_000.0}
    marked = tiered.tiered(two, "stepped-1")
    assert tiered.quote(two, "stepped-1", tiered=marked).dollars == pytest.approx(
        0.08 + 6
    )


def test_a_line_between_adds_nothing_to_what_a_request_past_the_highest_costs() -> None:
    two = [
        _ranged("input", 8, "input <= 64k tokens"),
        _ranged("input", 10, "input > 64k tokens"),
    ]
    three = [*two, _ranged("input", 9, "input > 32k tokens")]
    listing = prices.published(
        _with_tiers(
            {"id": "two-1", "pricingItems": two},
            {"id": "three-1", "pricingItems": three},
        ),
    )
    one = {"input": 150_000.0}

    # To the last bit, so that a budget it spends to the cent is spent by either.
    quoted = [
        listing.quote(one, model, tiered=listing.tiered(one, model)).dollars
        for model in ("two-1", "three-1")
    ]
    assert quoted == [1.5, 1.5]


def test_one_hour_writes_sold_first_past_a_higher_line_are_known() -> None:
    def written(rate: float, within: str, duration: str) -> dict[str, Any]:
        conditions = {"contextRange": within, "cacheDuration": duration}
        return {
            "category": "cache_write_tokens",
            "price": rate,
            "conditions": conditions,
        }

    listing = prices.published(
        _with_tiers(
            {
                "id": "late-1",
                "pricingItems": [
                    _ranged("input", 1, "all"),
                    written(3, "input <= 200k tokens", "5m"),
                    written(6, "input > 200k tokens", "5m"),
                    written(8, "input > 400k tokens", "1h"),
                ],
            }
        ),
    )
    one = {"cache_write": 1_000_000.0}

    # All of them past the line that sells them, none ending where nothing does.
    quote = listing.quote(
        one, "late-1", hour=1e6, tiered=listing.tiered(one, "late-1", hour=1e6)
    )
    assert quote == prices.Quote(8.0, complete=True)


def test_a_model_run_in_a_long_window_is_the_model(tiered: prices.Listing) -> None:
    assert tiered.price("long-1[1m]") == tiered.price("long-1")
    assert tiered.tiered({"input": 300_000.0}, "long-1[1m]") == {
        "input>272000": 300_000.0
    }


def test_a_model_the_list_gives_in_its_long_window_is_that_one() -> None:
    listing = prices.published(
        _with_tiers(
            {"id": "wide-1[1m]", "pricingItems": [_ranged("input", 9, "all")]},
            {"id": "wide-1", "pricingItems": [_ranged("input", 1, "all")]},
            {"id": "only-1[1m]", "pricingItems": [_ranged("input", 9, "all")]},
        ),
    )

    # The spelling the list gives wins over the model it is a window of.
    quoted = [
        listing.quote({"input": 1_000_000.0}, model).dollars
        for model in ("wide-1[1m]", "wide-1", "only-1[1m]")
    ]
    assert quoted == [9.0, 1.0, 9.0]


def test_a_request_said_again_past_a_higher_line_costs_what_it_costs_said_once(
    tiered: prices.Listing,
) -> None:
    # What a backend said of one request and then said again of it, at more prompt: marked
    # each time, and counted for the most either time marked it past each line.
    first, then = {"input": 250_000.0}, {"input": 450_000.0}
    told = Counter(tiered.tiered(first, "hours-1")) | Counter(
        tiered.tiered(then, "hours-1")
    )
    whole = tiered.quote(then, "hours-1", tiered=tiered.tiered(then, "hours-1"))
    assert tiered.quote(then, "hours-1", tiered=told) == whole
    assert whole.dollars == pytest.approx(0.45 * 3)


def test_a_tier_price_that_is_not_a_number_refuses_every_price() -> None:
    listing = _with_tiers(
        {
            "id": "long-2",
            "pricingItems": [
                _ranged("input", 2, "input <= 272k tokens"),
                _ranged("input", float("inf"), "input > 272k tokens"),
            ],
        }
    )
    with pytest.raises(prices.PriceError, match=r"long-2"):
        prices.published(listing)


# ------------------------------------------------------------------------ a service tier


#: The requests the cases below price: with cache reads and writes, short, and past a line.
_FAST = {
    "input": 1000.0,
    "output": 100.0,
    "cache_read": 10_000.0,
    "cache_write": 3000.0,
}
_SHORT = {"input": 1000.0, "output": 100.0}
_PAST = {"input": 300_000.0, "output": 100.0}


@pytest.mark.parametrize(
    ("model", "requests", "dollars", "missing"),
    [
        # Fast mode where its provider publishes it: twice each standard rate, the one-hour
        # writes' surcharge too, all of it known.
        ("claude-opus-5-5", [(_FAST, "fast", 2000.0)], 2 * 0.029, ()),
        # A tier nothing here prices that model at: no money at all, its standard rates being
        # no floor under it -- Batch costs half -- and not known; the standard request beside
        # it at its own price.
        (
            "claude-opus-5-5",
            [(_SHORT, "", 0.0), (_SHORT, "batch", 0.0)],
            0.006,
            ("input>batch", "output>batch"),
        ),
        # A model nothing here prices a tier of, likewise.
        (
            "claude-haiku-4.5",
            [(_SHORT, "fast", 0.0)],
            0.0,
            ("input>fast", "output>fast"),
        ),
        # Past a long-context line, at Anthropic's rule: twice the standard rates across the
        # whole window, and nothing of the line's.
        (
            "claude-fable-5-2",
            [(_PAST, "fast", 0.0)],
            2 * (300_000 * 8 + 100 * 40) / 1e6,
            (),
        ),
        # And at OpenAI's: twice the rate for the same context length, under the line and past
        # it.
        ("gpt-6.3-astra", [(_SHORT, "fast", 0.0)], 2 * (1000 * 8 + 100 * 40) / 1e6, ()),
        (
            "gpt-6.3-astra",
            [(_PAST, "fast", 0.0)],
            2 * (300_000 * 16 + 100 * 60) / 1e6,
            (),
        ),
    ],
)
def test_a_request_at_a_dearer_tier_is_priced_at_its_published_multiple_or_not_known(
    model: str,
    requests: list[tuple[dict[str, float], str, float]],
    dollars: float,
    missing: tuple[str, ...],
) -> None:
    listing = prices.published(_served_listing())
    read = listing

    usage: Counter[str] = Counter()
    marked: Counter[str] = Counter()
    for request, tier, hour in requests:
        usage.update(request)
        marked.update(read.tiered(request, model, hour=hour, tier=tier))
    hours = sum(hour for _, _, hour in requests)
    quote = read.quote(usage, model, hour=hours, tiered=marked)

    assert quote.dollars == pytest.approx(dollars)
    assert set(quote.missing) == set(missing)
    assert quote.complete == (not missing)


def _served_listing() -> dict[str, Any]:
    """The list the tier and place cases price by: lined Fable and GPT beside the hours."""
    listing = _with_hours(_written(5, "5m"), _written(8, "1h"))
    listing["versions"][1]["models"] += [
        {
            "id": "claude-fable-5-2",
            "pricingItems": [
                _ranged("input", 8, "input <= 200k tokens"),
                _ranged("output", 40, "input <= 200k tokens"),
                _ranged("input", 16, "input > 200k tokens"),
                _ranged("output", 60, "input > 200k tokens"),
            ],
        },
        {
            "id": "gpt-6.3-astra",
            "pricingItems": [
                _ranged("input", 8, "input <= 272k tokens"),
                _ranged("output", 40, "input <= 272k tokens"),
                _ranged("input", 16, "input > 272k tokens"),
                _ranged("output", 60, "input > 272k tokens"),
            ],
        },
    ]
    return listing


@pytest.mark.parametrize(
    ("tier", "place", "dollars", "missing"),
    [
        # From one of OpenAI's data-residency hosts: a tenth more of all of it, the fast tier
        # past a line included; from nowhere it charges more for, as it is.
        ("", prices.OPENAI_RESIDENCY, 1.1 * (1000 * 8 + 100 * 40) / 1e6, ()),
        ("fast", prices.OPENAI_RESIDENCY, 1.1 * 2 * (1000 * 8 + 100 * 40) / 1e6, ()),
        ("", "", (1000 * 8 + 100 * 40) / 1e6, ()),
        # A place nothing here knows: not known, at what the rest came to.
        ("", "elsewhere", (1000 * 8 + 100 * 40) / 1e6, ("input>@elsewhere",)),
    ],
)
def test_a_request_from_a_dearer_place_is_priced_at_its_multiple_or_not_known(
    tier: str,
    place: str,
    dollars: float,
    missing: tuple[str, ...],
) -> None:
    listing = prices.published(_served_listing())
    read = listing

    marked = read.tiered(_SHORT, "gpt-6.3-astra", tier=tier, place=place)
    quote = read.quote(_SHORT, "gpt-6.3-astra", tiered=marked)

    assert quote.dollars == pytest.approx(dollars)
    assert set(quote.missing) >= set(missing)
    assert quote.complete == (not missing)


@pytest.mark.parametrize(
    ("base_url", "place"),
    [
        ("https://us.api.openai.com/v1", prices.OPENAI_RESIDENCY),
        ("https://EU.api.openai.com/v1", prices.OPENAI_RESIDENCY),
        ("https://xy.api.openai.com/v1", prices.OPENAI_RESIDENCY),
        ("https://api.openai.com/v1", ""),
        ("https://us.api.openai.com.example/v1", ""),
        ("https://gateway.example/us.api.openai.com", ""),
    ],
)
def test_a_data_residency_host_is_told_by_its_host_alone(
    base_url: str, place: str
) -> None:
    assert prices.placed(base_url) == place


# ------------------------------------------------------------------------------- a quote


def test_a_quote_of_every_token_priced_as_itself_is_complete(
    listed: prices.Listing,
) -> None:
    quote = listed.quote(
        {"input": 1_000_000, "output": 1_000_000, "reasoning": 1_000_000},
        "claude-sonnet-5",
    )

    # Reasoning is output, as a rule rather than a guess.
    assert quote == prices.Quote(33.0, complete=True)


def test_a_quote_counts_what_it_priced_and_names_what_it_could_not(
    listed: prices.Listing,
) -> None:
    quote = listed.quote(
        {"input": 1_000_000, "cache_read": 1_000_000, "cache_write": 1_000_000},
        "claude-haiku-4.5",
    )

    # A cache write at the input price is a floor under it, which never makes it known.
    assert quote.dollars == pytest.approx(2.0)
    assert not quote.complete
    assert quote.missing == ("cache_read", "cache_write")


def test_a_model_nobody_lists_quotes_no_money_and_never_a_known_nought(
    listed: prices.Listing,
) -> None:
    assert listed.quote({"input": 5, "output": 7}, "nobody-lists-me") == prices.Quote(
        0.0, complete=False, missing=("input", "output")
    )
    # What spent nothing cost nothing, priced or not.
    assert listed.quote({"input": 0}, "nobody-lists-me") == prices.Quote(
        0.0, complete=True
    )


def test_a_rate_of_nought_is_a_price() -> None:
    listing = _listing()
    listing["versions"][1]["models"].append(
        _model("free-1", "Free 1", "x", input=0, output=0)
    )
    listing = prices.published(listing)

    assert listing.quote({"input": 9, "output": 9}, "free-1") == prices.Quote(
        0.0, complete=True
    )


def test_one_hour_writes_are_known_only_where_the_list_sells_one_hour_writes() -> None:
    listing = prices.published(_with_hours(_written(5, "5m"), _written(8, "1h")))
    usage = {"cache_write": 1_000_000.0}

    assert listing.quote(usage, "claude-opus-5-5", hour=1_000_000) == prices.Quote(
        8.0, complete=True
    )
    # At the five-minute price, a floor under what they cost.
    without = listing.quote(usage, "claude-sonnet-5", hour=1_000_000)
    assert without.dollars == pytest.approx(3.75)
    assert not without.complete
    assert without.missing == ("cache_write_1h",)


def test_a_request_marked_past_a_line_the_list_has_no_tier_at_is_not_known(
    listed: prices.Listing,
) -> None:
    quote = listed.quote(
        {"input": 300_000}, "claude-sonnet-5", tiered={"input>272000": 300_000}
    )

    assert quote.dollars == pytest.approx(0.9)
    assert not quote.complete
    assert quote.missing == ("input>272000",)


def test_a_listing_cannot_be_changed(listed: prices.Listing) -> None:
    priced = listed.price("claude-sonnet-5")
    assert priced is not None
    with pytest.raises(TypeError):
        priced.per_million["input"] = 0.0  # pyright: ignore[reportIndexIssue]


@pytest.mark.parametrize(
    ("listed", "place", "multiple"),
    [
        # Released before the rule, as the list names it, dated or not: no premium.
        ("claude-sonnet-4", prices.CLOUD_REGIONAL, 1.0),
        ("claude-sonnet-4-20250514", prices.CLOUD_REGIONAL, 1.0),
        ("claude-haiku-4-5-20251001", prices.FOUNDRY_ZONE, 1.0),
        # Released after it, or a family nothing here knows: the premium.
        ("claude-haiku-4-5-20251001", prices.CLOUD_REGIONAL, 1.1),
        ("claude-nova-9", prices.ANTHROPIC_US, 1.1),
    ],
)
def test_a_place_charges_no_premium_for_a_model_before_its_rule_however_listed(
    listed: str, place: str, multiple: float
) -> None:
    key = re.sub(r"[^a-z0-9]", "", listed)
    read = prices.Listing({key: prices.Price(listed, "anthropic", {"output": 2.0})})
    usage = {"output": 1_000_000.0}
    marked = read.tiered(usage, listed, place=place)
    assert read.quote(usage, listed, tiered=marked).dollars == pytest.approx(
        2.0 * multiple
    )


def test_published_prices_nothing_of_what_is_no_list() -> None:
    assert not prices.published({}).price("claude-sonnet-5")
    odd = _listing()
    odd["versions"][1]["models"][1]["pricingItems"][0]["price"] = float("nan")
    with contextlib.suppress(prices.PriceError):
        assert not prices.published(odd).price("claude-haiku-4-5")
