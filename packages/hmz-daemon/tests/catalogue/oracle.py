"""What the Python daemon's own functions say of random prices, models, figures and texts.

Run on the interpreter of the oracle, it writes a line of JSON for each case:

    target/oracle/.venv/bin/python packages/hmz-daemon/tests/catalogue/oracle.py |
        gzip -9n > packages/hmz-daemon/tests/catalogue/golden.jsonl.gz

`tests/catalogue.rs` holds the Rust daemon to every line. For a longer comparison, name a seed
and how many price lists, as `oracle.py 7 2000`, and put the file in the golden one's place while
that test runs.
"""

from __future__ import annotations

import json
import math
import random
import string
import sys
from pathlib import Path
from typing import Any

from hmz.coganchor import prices
from hmz.daemon._internal import telemetry
from hmz.daemon._internal.model import figures

IDS = [
    "claude-opus-5.5", "claude-opus-5", "claude-fable-5.2", "claude-mythos-5-2", "claude-haiku-4.5",
    "claude-haiku-4-5-20251001", "claude-sonnet-4", "claude-opus-4-1-20250805", "claude-3-5-haiku",
    "claude-sonnet-5", "claude-sonnet-5[1m]", "gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra",
    "gpt-6-luna", "gpt-5.6-sol", "gpt-5", "kimi-k3", "glm-5", "bedrock-odd", "deepseek-v4",
    "Qwen4 Max", "o7", "m-20250101",
]  # fmt: skip
FRONTS = ["", "", "", "anthropic/", "us.anthropic.", "aws/anthropic/bedrock-", "openai/", "eu.",
          "vertex-", "a/b/", " ", "x.y.z."]  # fmt: skip
ENDS = ["", "", "", "", "[1m]", "-20251001", "@20250929", "-latest", "-v1:0", "-v2", "@stable",
        "_2025-01-01", ":0", "-latest[1m]", "-20251001-v1:0", "x"]  # fmt: skip
CATEGORIES = ["input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
              "cache_storage", "image", ""]  # fmt: skip
RANGES = [
    None, None, None, None, "all", "input <= 200k tokens", "input > 200k tokens",
    "input > 272k tokens", "input >= 32k tokens", "32k < input <= 128k tokens",
    "128K < prompt", "256k < prompt <= 1M tokens", "prompt > 1M", "input > 1.5k", "input > 1.2.3k",
    "input>=0", "0.5m<input", "input > 200000 tokens", "", 7,
]  # fmt: skip
KINDS = ["input", "output", "cache_read", "cache_write", "reasoning"]
PLACES = [prices.OPENAI_RESIDENCY, prices.ANTHROPIC_US, prices.CLOUD_REGIONAL,
          prices.FOUNDRY_ZONE, "the-moon"]  # fmt: skip
TIERS = ["", "", "", "fast", "fast", "fast", "batch", "priority", "200000", "fast>200000",
         "?"]  # fmt: skip


def says(**said: object) -> None:
    print(json.dumps(said, separators=(",", ":")))


# ---------------------------------------------------------------------- lists


def rate(of: random.Random) -> object:
    match of.random():
        case r if r < 0.55:
            return round(of.uniform(0, 75), of.choice([0, 1, 2, 3, 4]))
        case r if r < 0.75:
            return of.randrange(0, 80)
        case r if r < 0.9:
            return of.uniform(0, 30)
        case r if r < 0.93:
            return -1
        case r if r < 0.95:
            return True
        case r if r < 0.97:
            return "3"
        case r if r < 0.98:
            return None
        case _:
            return of.choice([1e-9, 1e300, 0, 0.1 + 0.2])


def item(of: random.Random, category: str | None = None) -> object:
    said: dict[str, Any] = {
        "category": category or of.choice(CATEGORIES),
        "price": rate(of),
    }
    conditions: dict[str, Any] = {}
    if (within := of.choice(RANGES)) is not None and category is None:
        conditions["contextRange"] = within
    if of.random() < 0.3:
        conditions["cacheDuration"] = of.choice(["1h", "5m", "1h"])
    if conditions or of.random() < 0.2:
        said["conditions"] = conditions
    if of.random() < 0.15:
        said["currency"] = of.choice(["CNY", "CNY", "USD", "EUR", "", None])
    return said


def model(of: random.Random) -> object:
    if of.random() < 0.02:
        return "junk"
    ident = of.choice(IDS)
    items = [
        item(of, one) for one in CATEGORIES[:4] if of.random() < 0.8
    ]  # the standard price of most
    items += [item(of) for _ in range(of.choice([0, 0, 2, 5, 13]))]
    if of.random() < 0.1:
        of.shuffle(items)
    if of.random() < 0.02:
        items.append("junk")
    return {
        "id": ident if of.random() < 0.97 else "",
        "name": of.choice([ident.replace("-", " ").title(), "", "Same Name", None]),
        "provider": of.choice(["anthropic", "openai", "", 5, None]),
        "pricingItems": items if of.random() < 0.98 else None,
    }


def listed(of: random.Random) -> object:
    versions = [
        {
            "date": f"2026-{of.randrange(1, 13):02}-01",
            "models": [model(of) for _ in range(of.randrange(1, 12))],
        }
        for _ in range(of.randrange(1, 4))
    ]
    said: dict[str, Any] = {
        "currency": "USD",
        "unit": "per 1M tokens",
        "versions": versions,
    }
    if of.random() < 0.7:
        usd: dict[str, Any] = {"pair": "USD/CNY", "usdCny": of.uniform(6.5, 7.5)}
        said["exchangeRate"] = usd
        if of.random() < 0.2:
            usd |= of.choice(
                [{"pair": "CNY/USD"}, {"usdCny": 0}, {"usdCny": True}, {"usdCny": -7}]
            )
    if of.random() < 0.06:
        said |= of.choice(
            [
                {"currency": "CNY"},
                {"unit": "per 1K tokens"},
                {"versions": []},
                {"versions": {"a": 1}},
                {"currency": None},
            ]
        )
    elif of.random() < 0.1:
        bad = of.choice([math.nan, math.inf, -math.inf])
        newest = max(versions, key=lambda one: one["date"])
        newest["models"].append(
            {"id": "bad", "pricingItems": [{"category": "input_tokens", "price": bad}]}
        )
    elif of.random() < 0.05:
        versions.insert(of.randrange(0, 2), "junk")  # pyright: ignore[reportArgumentType]
    return said


# --------------------------------------------------------------------- quotes


def tokens(of: random.Random) -> float:
    match of.random():
        case r if r < 0.1:
            return 0.0
        case r if r < 0.6:
            return float(of.randrange(1, 5000))
        case r if r < 0.93:
            return float(of.randrange(1, 1_500_000))
        case r if r < 0.96:
            return of.uniform(0, 1e6)
        case r if r < 0.98:
            return float(of.randrange(1, 10**15))
        case _:
            return of.choice([200000.0, 200001.0, 272000.0, 1e307, 1e303])


def spelled(of: random.Random) -> str:
    said = of.choice(FRONTS) + of.choice(IDS) + of.choice(ENDS)
    return of.choice([said, said, said.upper(), said.replace("-", "_"), said.title()])


def spending(of: random.Random, name: str, listing: prices.Listing) -> dict[str, Any]:
    """What one or more requests spent, marked as the list marks each.

    Half are of tokens the list may well price, and the other half of anything at all, marks no
    list gives among them.
    """
    found = listing.price(name)
    plain = found is not None and of.random() < 0.5
    per = found.per_million if plain and found else {}
    sold = [one for one in KINDS if prices._BILLED.get(one, one) in per]
    fast = found is not None and prices._served(found, "fast") is not None
    usage: dict[str, float] = {}
    tiered: dict[str, float] = {}
    hour = 0.0
    served_from = of.choice(["", "", "", *PLACES[:4]])
    for _ in range(of.choice([1, 1, 1, 2, 3, 6])):
        kinds = [*KINDS, "web_search"] if of.random() < 0.03 else KINDS
        kinds = [one for one in sold or kinds if of.random() < 0.8]
        of.shuffle(kinds)
        request = {one: tokens(of) for one in kinds}
        written = request.get("cache_write", 0.0)
        long = of.choice([0.0, 0.0, written, float(int(written * of.random()))])
        tier, place = of.choice(TIERS), of.choice(["", "", "", "", *PLACES])
        if plain:
            tier = "fast" if fast and of.random() < 0.5 else ""
            place = served_from
            long = long if prices._surcharge(per) is not None else 0.0
        marks = listing.tiered(request, name, hour=long, tier=tier, place=place)
        says(
            is_="marks", model=name, request=list(request.items()), hour=long, tier=tier,
            place=place, marks=list(marks.items()),
        )  # fmt: skip
        for into, more in ((usage, request), (tiered, marks)):
            for kind, count in more.items():
                into[kind] = into.get(kind, 0.0) + count
        hour += long
    if not plain and of.random() < 0.3:
        mark = of.choice(
            ["999", "200000", "31999", "fast", "fast>999", "fast>200000", "batch>200000", "?",
             "", "@", "@the-moon", "@anthropic-us", "other"]
        )  # fmt: skip
        tiered[f"{of.choice([*KINDS, prices._HOUR])}>{mark}"] = tokens(of)
    if not plain and of.random() < 0.1:
        hour += tokens(of)
    if of.random() < 0.5:
        # As the wire hands them over, by name.
        usage, tiered = dict(sorted(usage.items())), dict(sorted(tiered.items()))
    return {"usage": usage, "hour": hour, "tiered": tiered}


def lists(of: random.Random, many: int, quotes: int) -> None:
    for _ in range(many):
        said = listed(of)
        kept: dict[str, Any] | None = None
        error = ""
        try:
            kept = prices._trim(json.loads(json.dumps(said)), "https://a/é", '"tag"')
        except prices.PriceError as why:
            error = str(why)
        if kept is not None:
            kept["fetched"] = 1790000000.25
        text = json.dumps(kept)
        says(is_="list", said=json.dumps(said), kept=text, error=error)
        if kept is None:
            continue
        at = Path("/run/prices.json")
        prices._held = lambda _, kept=kept: json.loads(json.dumps(kept))  # type: ignore[assignment]
        listing = prices.Listing(prices._read(at))
        for _ in range(quotes):
            name = spelled(of)
            if listing._index and of.random() < 0.5:
                name = of.choice([*listing._index.values()]).model
            asked = spending(of, name, listing)
            found = listing.price(name)
            quote, priced = prices._reckoned(
                found, asked["usage"], asked["hour"], asked["tiered"]
            )
            says(
                is_="quote", model=name, found=found.model if found else None,
                usage=list(asked["usage"].items()), hour=asked["hour"],
                tiered=list(asked["tiered"].items()), dollars=repr(quote.dollars),
                complete=quote.complete, missing=quote.missing, priced=priced,
            )  # fmt: skip


# --------------------------------------------------------------- figures, texts


def said_figures(of: random.Random, many: int) -> None:
    edges = [0.0, 0.5, 1.5, 2.5, 0.125, 0.00005, 0.00015, 0.005, 0.015, 0.045, 99.995, 100.5,
             999.5, 1e6, 999_950.0, 59.999, 60.0, 3599.999, 3600.0, 1e18, -1.0]  # fmt: skip
    for one in [*edges, *(10 ** of.uniform(-6, 15) for _ in range(many))]:
        says(
            is_="figure",
            of=one,
            thousands=figures.thousands(one),
            lasting=figures.lasting(one),
            money=figures.money(one),
            more=figures.money(one, complete=False),
            sized=figures.sized(max(int(one), 0)),
        )


PIECES = [
    "https://me:pw@example.com/x", "//a@b", "?token=abc&max_tokens=3", "&x_api-key=1234",
    "sk-", "ghp_", "AIza", "eyJ", ".", "Bearer ", "bearer\t", '"api_key": "',
    '"input_tokens": 5', "API_KEY=", "password=", '"', "'", " ", "\n", "/home/alice/x",
    "/Users/bob", "Command 'claude -p hi' ", "returned non-zero", "timed out", "é", "=", "@", "//",
    "s3cr3tv4lue", "?X-Amz-Signature=", ",", "}",
]  # fmt: skip


def texts(of: random.Random, many: int) -> None:
    letters = string.ascii_letters + string.digits + "_-"
    for _ in range(many):
        said = "".join(
            of.choice(PIECES)
            if of.random() < 0.6
            else "".join(of.choices(letters, k=of.randrange(1, 24)))
            for _ in range(of.choice([3, 6, 9, 9, 60]))
        )
        says(
            is_="text",
            said=said,
            plainer=telemetry._plainer(said),
            scrubbed=telemetry.scrubbed(said, "[gone]"),
        )


def main(seed: int = 17, many: int = 24) -> None:
    of = random.Random(seed)
    for _ in range(many * 5):
        name = spelled(of)
        says(is_="keys", model=name, keys=prices._keys(name))
    lists(of, many, 20)
    said_figures(of, many * 5)
    texts(of, many * 5)


if __name__ == "__main__":
    main(*map(int, sys.argv[1:]))
