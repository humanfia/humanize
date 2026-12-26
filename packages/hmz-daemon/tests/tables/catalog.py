"""Records what the Python daemon made of manifests, URLs and tags, for the Rust one to meet.

Run with the interpreter of a checkout of the Python daemon, which `hmz.runtime` is imported from:

    target/oracle/.venv/bin/python packages/hmz-daemon/tests/tables/catalog.py

What the contract has the two do differently -- format `1`, the env mixins there are, a value of
another type taken for the one wanted -- is not among what is written down here.
"""

from __future__ import annotations

import json
import random
from pathlib import Path, PurePosixPath
from typing import Any

from hmz.daemon._internal.model import verses as names
from hmz.runtime.flowing import index
from hmz.runtime.flowing import manifest as manifests

HERE = Path(__file__).parent
PICK = random.Random(20260731)  # noqa: S311 -- the same table each time
#: A value a manifest leaves out.
GONE = object()


def written(value: Any) -> str:
    """A value as TOML writes it in one line."""
    match value:
        case bool():
            return "true" if value else "false"
        case str():
            return json.dumps(value)
        case list():
            return "[" + ", ".join(written(one) for one in value) + "]"
        case dict():
            held = (f"{json.dumps(key)} = {written(one)}" for key, one in value.items())
            return "{" + ", ".join(held) + "}"
        case _:
            return repr(value)


URLS = [
    "git+https://h.test/o/r@v1#a/b",
    "https://h.test/a.tar.gz",
    " https://h.test/a.zip ",
    "http://h.test/a.zip",
    "https://h.test/a",
    "./here",
    "",
    3,
]
LOCATED = {
    "format": ["0"] * 40 + ["2", 0, 1, GONE, [1.5, True, {"a": "b"}]],
    "name": ["n", 'N "x"', GONE, 4, "é"],
    "description": [GONE, "about", 7],
    "url": [GONE, GONE, *URLS],
}
PACKAGED = {
    **LOCATED,
    "dependencies": [
        GONE,
        [],
        ["requests >= 2 ", "a[x,y]==1.*; python_version < '3'"],
        ["a b"],
        ["x @ file:///y"],
        ["x@"],
        ["a>>1"],
        ["a; b"],
        ["a (>=1"],
        ["a[x"],
        ["a[x y]"],
        ["a>=1.*"],
        ["a>=1+b"],
        ["a==1a1.*"],
        ["a ; python_version not 'x'"],
        ["a ; (python_version == 'x'"],
        ["a ; python_version == '3' or"],
        ["a @ https://h.test/a b"],
        ["-a"],
        ["é ; x"],
        [3, "a"],
        "a",
    ],
    "requires-python": [GONE, ">=3.12", " >=3.12,<4 ", "zz", 3, "", "~=3"],
    "id": ["x", "x-y", "x_y", "X", "", GONE, 5, "x\n"],
}
OBJECTS = [
    "a:b",
    "a.b:C",
    "a",
    ":b",
    "a:",
    "a:b:c",
    "1a:b",
    "a:class",
    "a..b:c",
    GONE,
    2,
]
ENV = {
    "object": OBJECTS,
    "env-mixins": [
        GONE,
        ["image"],
        ["gpu", "cpu", "memory"],
        ["gpu", "gpu"],
        "gpu",
        [3],
    ],
    "pool": [GONE, "none", "compute", "accelerated", "x", 3],
    "here-default": [GONE, True, False, "x", 7],
    "address": [GONE, ".+", "(", "[a", "a)", "(?!x)y", "*", 3],
}
HARNESS = {
    "object": OBJECTS,
    "aliases": [GONE, [], ["y"], ["y", "z"], ["x"], ["y", "y"], ["Y"], 3],
    "agent-mixins": [GONE, ["fork"], ["fork", "steering"], ["fork", "fork"], ["zz"]],
    "reflective": [
        GONE,
        ["cli"],
        ["mcp"],
        ["mcp", "cli"],
        ["cli", "cli"],
        ["a", "cli"],
    ],
    "environment": [GONE, True, False, 3],
    "order": [GONE, 0, 10, -1, 1.5, "x"],
}
ENTRY = {
    "function": OBJECTS,
    "name": [GONE, "n", 3],
    "description": [GONE, "d", 3],
}


def table(of: dict[str, list[Any]], *, steady: float = 0.85) -> dict[str, Any]:
    """A table of a value for each key, most often the first there is for it."""
    held = {}
    for key, values in of.items():
        value = values[0] if PICK.random() < steady else PICK.choice(values)
        if value is not GONE:
            held[key] = value
    return held


def manifest() -> str:
    kind = PICK.choice(manifests.TYPES)
    match kind:
        case "flow":
            held = table({**LOCATED, "id": PACKAGED["id"]})
            keys = PICK.sample(["main", "a.b", "-x", "b c", "two"], PICK.randrange(4))
            held["entries"] = {key: table(ENTRY, steady=0.8) for key in sorted(keys)}
            if PICK.random() < 0.1:
                held["entries"] = PICK.choice([3, {"main": 3}, []])
        case "flowverse":
            held = table(LOCATED)
            said = [".", "flows", "./a//b/", "../a", "/a", "a\\b", " a ", "", 3, GONE]
            held |= table({"flows": said}, steady=0.2)
        case "env-driver" | "harness-driver":
            held = table(PACKAGED)
            held["driver"] = table(ENV if kind == "env-driver" else HARNESS, steady=0.7)
            if PICK.random() < 0.05:
                held["driver"] = 3
        case _:
            held = table({"format": LOCATED["format"]})
            of = [*manifests.OF, "ref", 3, GONE]
            target = table({"of": of, "url": [*URLS, GONE]}, steady=0.4)
            held["ref"] = target if PICK.random() < 0.95 else 3
    if PICK.random() < 0.9:
        held["type"] = kind
    elif PICK.random() < 0.8:
        held["type"] = PICK.choice(["python", 3, True, [1], {"a": 1}, "it's"])
    held["unknown"] = 1
    return "".join(f"{json.dumps(key)} = {written(one)}\n" for key, one in held.items())


def made(text: str) -> dict[str, Any]:
    """What a manifest says, or what is wrong with it."""
    try:
        said = manifests.loads(text)
    except manifests.ManifestError as why:
        return {"text": text, "error": str(why)}
    held = said.model_dump(mode="json", by_alias=True)
    return {"text": text, "said": {**held, "ref": held.get("ref")}}


PARTS = {
    "scheme": [
        "git+https://",
        "git+file://",
        "git+ssh://",
        "https://",
        "http://",
        "git+",
        "",
    ],
    "host": ["h.test", "GitHub.com", "u:p@github.com:443", "git@h.test", ""],
    "path": [
        "/o/r",
        "/o/r.git",
        "/o/r/",
        "/@scope/r",
        "/srv/no%20where",
        "/o/a.tar.gz",
        "/o/A.ZIP",
        "",
        "/",
    ],
    "at": ["", "", "@v1", "@feat/x", "@", "@refs/tags/v1"],
    "query": ["", "", "", "?a=b"],
    "fragment": ["", "", "#a", "#a/b/", "#./a//b", "#../a", "#a\\b", "#"],
}


def source(url: str) -> dict[str, Any]:
    held: dict[str, Any] = {"url": url}
    for name, local in (("published", False), ("reached", True)):
        try:
            read = manifests.source(url, local=local)
        except ValueError as why:
            held[name] = {"error": str(why)}
        else:
            held[name] = {
                "kind": read.kind,
                "url": read.url,
                "at": read.ref,
                "within": read.path,
                "tail": index._id(read),  # noqa: SLF001 -- what is recorded
            }
    if "error" not in held["reached"] and held["reached"]["kind"] != "path":
        said = url.strip()
        held["key"] = names.url_key(said, resolve=Path.resolve)
        at = names.fetched_at("x", said, resolve=Path.resolve)
        held["kept"] = str(at.relative_to(PurePosixPath("flowverses")))
    return held


TAGS = [
    "v1.0.0",
    "v1.10.0",
    "v1.2.0",
    "v2.0.0-rc.1",
    "v2.0.0-rc.1+b",
    "v01.0.0",
    "v1.0",
    "a-v3.0.0",
    "b-v4.0.0",
    "a-b-v5.0.0",
    "a-v3.0.0-v2",
    "1.0.0",
    "-v1.0.0",
    "main",
]


def tag(said: str, prefix: str) -> dict[str, Any]:
    held = index._ordered(said, prefix)  # noqa: SLF001 -- what is recorded
    return {
        "tag": said,
        "prefix": prefix,
        "semver": None if held is None else str(held),
        "foreign": index._foreign(said, prefix),  # noqa: SLF001 -- what is recorded
    }


def main() -> None:
    texts = list(dict.fromkeys(manifest() for _ in range(600)))
    urls = [
        *(str(one) for one in URLS),
        "a/b.zip",
        "~/x",
        *("".join(PICK.choice(one) for one in PARTS.values()) for _ in range(220)),
    ]
    for name, held in {
        "manifests": [made(text) for text in texts],
        "sources": [source(url) for url in dict.fromkeys(urls)],
        "tags": [tag(said, prefix) for prefix in ("", "a", "a-b") for said in TAGS],
    }.items():
        lines = ",\n".join(json.dumps(one, ensure_ascii=False) for one in held)
        (HERE / f"{name}.json").write_text(f"[\n{lines}\n]\n", encoding="utf-8")


if __name__ == "__main__":
    main()
