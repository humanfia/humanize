"""A driver process of either kind and format, which says what its package has it say.

`says.json` in the package holds what it does when it is asked something, by method: an `answer` in
place of the plain one, a `refuse` of a kind and why, the status it is to `die` with, `hang` for
no answer at all, `once` for the plain one as soon as there is a file of that name, or `half` for
none and a file of that name, which it takes a while to take away once its input ends; where it
`yields` too, it says that the call was given up once it is told so. One that is to die only the
`first` time leaves a file of that name for it. Every process adds a line, the directory of the
package and the method, to what `HMZ_TEST_HEARD` names, or to `heard` in the package, for each
message it hears.
"""

import hashlib
import json
import os
import sys
import time
import tomllib
from pathlib import Path

HALF: list[Path] = []
YIELDS: set[int] = set()
CODES = {
    "MethodNotFound": -32601,
    "EnvUnavailable": 503,
    "HarnessUnrecoverable": 500,
    "HarnessNotInstalled": 502,
}


class RefusedError(Exception):
    def __init__(self, kind: str, why: str) -> None:
        super().__init__(why)
        self.kind = kind


def info(manifest: dict) -> dict:
    if manifest["type"] == "env-driver":
        schema = {"type": "object", "properties": {}}
        return {"id": manifest["id"], "config_schema": schema, "capabilities": []}
    names = [manifest["id"], *manifest.get("driver", {}).get("aliases", [])]
    profile = {
        "name": manifest["id"],
        "aliases": names,
        "home_var": f"{manifest['id'].upper()}_HOME",
        "home_dir": f".{manifest['id']}",
        "logs": [],
        "efforts": ["high"],
        "skills": ["skills/*/SKILL.md", "notes/*.md"],
        "config": [f"{manifest['id']}/skills/*/SKILL.md"],
        "shared": [".agents/skills/*/SKILL.md"],
    }
    others = ("models", "accounts", "mirror", "adoption", "tally", "install")
    said = {"profile": profile, "traces": False, "skills": False}
    return said | dict.fromkeys(others)


def prepare(manifest: dict) -> dict:
    """Makes the site the contract names, as though what is wanted were installed in it."""
    wanted = {
        "dependencies": manifest["dependencies"],
        "implementation": "cpython",
        "platform": "linux-x86_64",
        "python": "3.13",
    }
    digest = hashlib.sha256(json.dumps(wanted, sort_keys=True).encode()).hexdigest()
    kind = manifest["type"].replace("-driver", "drivers")
    cache = Path(os.environ["XDG_CACHE_HOME"]) / "hmz" / kind / manifest["id"]
    (cache / digest[:16] / "site").mkdir(parents=True, exist_ok=True)
    return {}


def answer(method: str, root: Path, call: int) -> dict | None:
    manifest = tomllib.loads((root / "hmz.toml").read_text())
    said = root / "says.json"
    does = json.loads(said.read_text()).get(method, {}) if said.exists() else {}
    if "first" in does and Path(does["first"]).exists():
        does = {}
    elif "first" in does:
        Path(does["first"]).touch()
    if "die" in does:
        os._exit(does["die"])
    if "hang" in does:
        return None
    while "once" in does and not Path(does["once"]).exists():
        # A test that ended took its package with it, and so the file: nobody is to be waited for.
        if not root.exists():
            os._exit(0)
        time.sleep(0.01)
    if "half" in does:
        HALF.append(Path(does["half"]))
        HALF[-1].touch()
        if "yields" in does:
            YIELDS.add(call)
        return None
    if "refuse" in does:
        raise RefusedError(*does["refuse"])
    if "answer" in does:
        return does["answer"]
    match method:
        case "driver.hello":
            starts = {"starts": "owner"} if manifest["type"] == "harness-driver" else {}
            return {"protocol": "1", **starts}
        case "driver.info":
            return info(manifest)
        case "driver.prepare":
            return prepare(manifest)
    raise RefusedError("MethodNotFound", f"There is no method {method}.")


def says(message: dict) -> None:
    sys.stdout.buffer.write(json.dumps(message).encode() + b"\n")
    sys.stdout.buffer.flush()


def main() -> None:
    root = Path()
    for line in sys.stdin.buffer:
        message = json.loads(line)
        if message["method"] == "driver.hello":
            root = Path(message["params"]["plugin"]["root"])
        with Path(os.environ.get("HMZ_TEST_HEARD", root / "heard")).open("a") as heard:
            heard.write(f"{root.name} {message['method']}\n")
        if message["method"] == "rpc.cancel" and message["params"]["id"] in YIELDS:
            said = {"jsonrpc": "2.0", "id": message["params"]["id"]}
            why = {"kind": "Cancelled"}
            said["error"] = {"code": -32800, "message": "It was given up.", "data": why}
            says(said)
        if "id" not in message:
            continue
        said = {"jsonrpc": "2.0", "id": message["id"]}
        try:
            result = answer(message["method"], root, message["id"])
            if result is None:
                continue
            said["result"] = result
        except RefusedError as why:
            code = CODES[why.kind]
            said["error"] = {
                "code": code,
                "message": str(why),
                "data": {"kind": why.kind},
            }
        says(said)
    for half in HALF:
        time.sleep(0.3)
        half.unlink()


main()
