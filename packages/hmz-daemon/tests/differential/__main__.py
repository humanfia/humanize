"""Runs each script against a daemon, and says where what it did is not what is recorded of it.

    python3 packages/hmz-daemon/tests/differential                  # every case against its record
    python3 packages/hmz-daemon/tests/differential settings chat    # those cases alone
    python3 packages/hmz-daemon/tests/differential --record settings

The daemon is `target/debug/hmz-daemon`, or what `HMZ_DAEMON` names, on the interpreter
`HMZ_PYTHON` names or that of this repository's `.venv`. A case is a function of `cases/`, given one
:class:`sides.Side`, and its record is `golden/<case>.json`. Everything it asks, everything it is
told and every file left under the config and data directories is compared, once ids, times and
paths are replaced by which one they are; nothing is left out but the Python environment that
drivers are hosted in.

A record is what the daemon did when it was made with `--record`, and no more right than that: what
changes in one is held to the contract by whoever reviews it, and a fault of the daemon is mended,
never recorded.

A case that needs what this machine has not is said to be skipped, and is not recorded there.

Exit status: 0 where nothing differs, 1 where something does, 2 where a case could not be run.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import difflib
import json
import os
import platform
import sys
import traceback
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import cases
import macos
from settling import are_shared, settled, today
from sides import HAS_PYTHON, UMASK, Elsewhere, Side

GOLDEN = Path(__file__).with_name("golden")
#: How often a case is run at most, for its runs to draw names of their own on one day.
TRIES = 5


def golden(case: cases.Case) -> dict[str, Any]:
    """What is recorded of a case."""
    return json.loads((GOLDEN / f"{case.name}.json").read_text())


def told(case: cases.Case) -> object:
    """What the daemon did, settled."""
    for _ in range(TRIES):
        day = today()
        with Side() as on:
            case.does(on)
            said = on.told()
            if not are_shared(said, on):
                said = macos.as_recorded(said) if macos.HERE else as_recorded(said)
                said = settled(said, on)
                # Days are counted back from the one it is, which was another as it began.
                if day == today():
                    return said
    raise AssertionError(f"{TRIES} times two runs drew one name, or a day ended")


def as_recorded(said: Any) -> Any:
    """What a daemon did, with the architecture the goldens were recorded on for this machine's."""
    match said:
        case {"system": "Linux", "machine": machine, **more} if (
            machine == platform.machine()
        ):
            return {**as_recorded(more), "system": "Linux", "machine": "x86_64"}
        case dict():
            return {one: as_recorded(value) for one, value in said.items()}
        case list():
            return [as_recorded(one) for one in said]
    return said


def differences(
    left: object, right: object, at: str = ""
) -> list[tuple[str, object, object]]:
    """Every place two values differ in, as `at`, the one and the other."""
    if isinstance(left, dict) and isinstance(right, dict):
        found = []
        for key in sorted({*left, *right}):
            one, other = left.get(key, "<absent>"), right.get(key, "<absent>")
            found += differences(one, other, f"{at}/{key}")
        return found
    if isinstance(left, list) and isinstance(right, list) and len(left) == len(right):
        pairs = enumerate(zip(left, right, strict=True))
        return [one for n, pair in pairs for one in differences(*pair, f"{at}/{n}")]
    return [] if left == right and type(left) is type(right) else [(at, left, right)]


def shown(value: object) -> list[str]:
    if isinstance(value, str) and "\n" in value:
        return value.splitlines()
    return json.dumps(value, indent=1, ensure_ascii=False).splitlines()


def run(case: cases.Case) -> tuple[str, str]:
    """One case against its record: how it went, and what to say of it."""
    recorded = golden(case)
    try:
        here = told(case)
    except Elsewhere as why:
        return "skipped", f"  {why}"
    except Exception:  # noqa: BLE001 -- whatever broke is said, and the other cases go on
        return "broke", traceback.format_exc()
    if macos.HERE:
        recorded = macos.recorded(case.name, recorded)
    differs, said, met = "same", [], set()
    for at, was, is_ in differences(recorded, here):
        if macos.HERE and (meant := macos.meant(case.name, at, is_)) is not None:
            pattern, why = meant
            met.add(pattern)
            said.append(f"  {at}: meant to differ: {why}")
            continue
        differs = "DIFFERS"
        lines = difflib.unified_diff(
            shown(was), shown(is_), "recorded", "here", lineterm="", n=2
        )
        said += [f"  {at}", *(f"    {line}" for line in lines)]
    # What is declared of a Mac and not so is a declaration that would hide the next one there.
    for pattern in macos.declared(case.name) if macos.HERE else ():
        if pattern not in met:
            differs = "DIFFERS"
            said.append(f"  {pattern}: declared to differ, and nothing there does so")
    return differs, "\n".join(said)


def records(chosen: list[cases.Case], jobs: int) -> int:
    """Writes down what the daemon does now."""
    # What reads the files another holds is recorded after it, and never left as it was.
    names = {one.name for one in chosen}
    chosen = chosen + [
        one for one in cases.every() if one.reads in names and one.name not in names
    ]

    worst = 0

    def keeps(case: cases.Case) -> str:
        nonlocal worst
        try:
            does = told(case)
        except Elsewhere as why:
            return f"skipped {case.name}: {why}"
        except Exception:  # noqa: BLE001 -- whatever broke is said, and the other cases go on
            worst = 2
            return f"broke   {case.name}\n{traceback.format_exc()}"
        said = json.dumps(does, indent=1, ensure_ascii=False, sort_keys=True)
        (GOLDEN / f"{case.name}.json").write_text(said + "\n")
        return f"recorded {case.name}"

    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for reading in (False, True):
            for said in pool.map(
                keeps, [one for one in chosen if bool(one.reads) is reading]
            ):
                print(said, flush=True)
    return worst


def main() -> int:
    parser = argparse.ArgumentParser(prog="differential")
    parser.add_argument("cases", nargs="*", help="cases, or the start of their names")
    parser.add_argument("--record", action="store_true", help="record what it does")
    parser.add_argument(
        "--jobs",
        type=int,
        help="how many at once: 4, or 1 to record, as some fill the disk of them all",
    )
    asked = parser.parse_args()
    jobs = asked.jobs or (1 if asked.record else 4)
    # What a case writes itself has the modes of the daemon's files on every machine.
    os.umask(UMASK)
    chosen = [
        one
        for one in cases.every()
        if not asked.cases or any(one.name.startswith(name) for name in asked.cases)
    ]
    if not chosen:
        parser.error("no such case")
    skipped = [one.name for one in chosen if one.drives and not HAS_PYTHON]
    chosen = [one for one in chosen if one.name not in skipped]
    for name in skipped:
        print(f"skipped {name}: no Python with hmz-drivers")
    if asked.record:
        return records(chosen, jobs)
    worst = 0
    for one in chosen:
        if not (GOLDEN / f"{one.name}.json").exists():
            print(f"DIFFERS {one.name}: it is not recorded")
            worst = 1
    chosen = [one for one in chosen if (GOLDEN / f"{one.name}.json").exists()]
    status = {"same": 0, "skipped": 0, "DIFFERS": 1, "broke": 2}
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for one, (how, said) in zip(chosen, pool.map(run, chosen), strict=True):
            worst = max(worst, status[how])
            print(f"{how:8}{one.name}")
            if said:
                print(said)
    return worst


if __name__ == "__main__":
    raise SystemExit(main())
