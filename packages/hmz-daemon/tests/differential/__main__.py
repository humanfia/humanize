"""Runs the same script against two daemons, and says where what they did differs.

    python3 packages/hmz-daemon/tests/differential                  # Python against Rust
    python3 packages/hmz-daemon/tests/differential settings chat    # those cases alone
    python3 packages/hmz-daemon/tests/differential --left golden    # what is recorded, against Rust
    python3 packages/hmz-daemon/tests/differential --right python   # a case is steady at all
    python3 packages/hmz-daemon/tests/differential --record settings

`python` is the daemon of the commit in :data:`sides.ORACLE`, out of a worktree of its own:

    git worktree add --detach target/oracle 3c92922b0
    cd target/oracle && uv sync --frozen --all-extras && cargo build -p coganchor -p hmz-connector

`rust` is `target/debug/hmz-daemon`, or what `HMZ_DAEMON` names, on the interpreter `HMZ_PYTHON`
names or that of this repository's `.venv`. A case is a function of `cases/`, given one
:class:`sides.Side`. Everything it asks, everything it is told and every file left under the config
and data directories is compared, once ids, times and paths are replaced by which one they are;
nothing is left out but the Python environment that drivers are hosted in. What is meant to differ
is named by the case, with why, and with what is said there instead; so is what is meant to be told
in another order.

A case that needs what this machine has not is said to be skipped, and is not recorded there. One
that is recorded nowhere says why.
A case still `due` passes however it goes, until it is the same: it then has to say so no more.

Exit status: 0 where nothing differs, 1 where something does, 2 where a side could not be run.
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
from typing import TYPE_CHECKING, Any

sys.path.insert(0, str(Path(__file__).parent))

import cases
import macos
from settling import are_shared, settled, today
from sides import HAS_PYTHON, SIDES, UMASK, Elsewhere, Side

if TYPE_CHECKING:
    from collections.abc import Callable

GOLDEN = Path(__file__).with_name("golden")
#: How often a case is run at most, for its runs to draw names of their own on one day.
TRIES = 5


def golden(case: cases.Case) -> dict[str, Any]:
    """What was recorded of a case."""
    return json.loads((GOLDEN / f"{case.name}.json").read_text())


def told(case: cases.Case, side: str) -> object:
    """What one side did, settled."""
    if side == "golden":
        recorded = golden(case)
        return macos.recorded(case.name, recorded) if macos.HERE else recorded
    for _ in range(TRIES):
        day = today()
        with Side(side) as on:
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
    """What a side did, with the architecture the goldens were recorded on for this machine's."""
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
    """Every place two values differ in, as `at`, one side and the other."""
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


def reordered(
    case: cases.Case, left: Any, right: Any, place: Callable[[str], str]
) -> list[tuple[str, str, str]]:
    """Puts each two records that are meant to be in the other order on the right in the left's.

    Gives where the first of each two is, and the declaration it meets with why. A record is
    numbered by its place, which it leaves its number at.
    """
    found = []
    for sub, (one, other) in enumerate(zip(left["told"], right["told"], strict=False)):
        mine, theirs = one["records"], other["records"]
        for n in range(min(len(mine), len(theirs)) - 1):
            at = f"/told/{sub}/records/{n}"
            if (meant := case.reordered(place(at))) is None:
                continue
            first, then = theirs[n : n + 2]
            swapped = [_numbered(then, first), _numbered(first, then)]
            were = [_numbered(mine[n], first), _numbered(mine[n + 1], then)]
            if swapped == were and swapped != [first, then]:
                theirs[n : n + 2] = swapped
                found.append((at, *meant))
    return found


def _numbered(one: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """A record with the number of another."""
    return one | ({"seq": other["seq"]} if "seq" in other else {})


def shown(value: object) -> list[str]:
    if isinstance(value, str) and "\n" in value:
        return value.splitlines()
    return json.dumps(value, indent=1, ensure_ascii=False).splitlines()


def run(case: cases.Case, left: str, right: str) -> tuple[str, str]:
    """One case on both sides: how it went, and what to say of it."""
    try:
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            one, other = pool.map(lambda side: told(case, side), (left, right))
    except Elsewhere as why:
        return "skipped", f"  {why}"
    except Exception:  # noqa: BLE001 -- whatever broke is said, and the other cases go on
        return "broke", traceback.format_exc()
    is_macs = macos.HERE and left == "golden"
    place = macos.places(case.name, golden(case)) if is_macs else str
    differs, said, met = "same", [], set()
    for at, pattern, why in reordered(case, one, other, place):
        met.add(pattern)
        said.append(f"  {at}: meant to be told after the next: {why}")
    for at, mine, theirs in differences(one, other):
        meant = case.meant(place(at), mine, theirs)
        if meant is None and is_macs:
            meant = macos.meant(case.name, at, theirs)
        if meant is not None:
            pattern, why = meant
            met.add(pattern)
            said.append(f"  {at}: meant to differ: {why}")
            continue
        differs = "DIFFERS"
        lines = difflib.unified_diff(
            shown(mine), shown(theirs), left, right, lineterm="", n=2
        )
        said += [f"  {at}", *(f"    {line}" for line in lines)]
    # What is declared of Rust and not so is a declaration that would hide the next one there.
    declared = []
    if right == "rust" and left != "rust":
        declared = [*case.differs, *(pattern for pattern, _ in case.reorders)]
    if is_macs:
        declared += macos.declared(case.name)
    for pattern in declared:
        if pattern not in met:
            differs = "DIFFERS"
            said.append(f"  {pattern}: declared to differ, and nothing there does so")
    return differs, "\n".join(said)


def main() -> int:
    parser = argparse.ArgumentParser(prog="differential")
    parser.add_argument("cases", nargs="*", help="cases, or the start of their names")
    parser.add_argument("--left", choices=[*SIDES, "golden"], default="python")
    parser.add_argument("--right", choices=SIDES, default="rust")
    parser.add_argument("--record", action="store_true", help="record what Python does")
    parser.add_argument("--jobs", type=int, default=4)
    asked = parser.parse_args()
    # What a case writes itself has the modes of the daemons' files on every machine.
    os.umask(UMASK)
    chosen = [
        one
        for one in cases.every()
        if not asked.cases or any(one.name.startswith(name) for name in asked.cases)
    ]
    if not chosen:
        parser.error("no such case")
    if asked.record:
        # What reads the files another holds is recorded after it, and never left as it was.
        names = {one.name for one in chosen}
        chosen += [
            one for one in cases.every() if one.reads in names and one.name not in names
        ]
        for one in sorted(chosen, key=lambda one: bool(one.reads)):
            if one.unrecorded:
                print(f"skipped {one.name}: {one.unrecorded}")
                continue
            try:
                does = told(one, "python")
            except Elsewhere as why:
                print(f"skipped {one.name}: {why}")
                continue
            said = json.dumps(does, indent=1, ensure_ascii=False, sort_keys=True)
            (GOLDEN / f"{one.name}.json").write_text(said + "\n")
            print(f"recorded {one.name}")
        return 0
    unrecorded = []
    if asked.left == "golden":
        unrecorded = [
            one for one in chosen if not (GOLDEN / f"{one.name}.json").exists()
        ]
        chosen = [one for one in chosen if one not in unrecorded]
    skipped = [one.name for one in chosen if one.drives and not HAS_PYTHON]
    chosen = [one for one in chosen if one.name not in skipped]
    status = {"same": 0, "skipped": 0, "DIFFERS": 1, "broke": 2}
    worst = 0
    with concurrent.futures.ThreadPoolExecutor(asked.jobs) as pool:
        went = pool.map(lambda one: run(one, asked.left, asked.right), chosen)
        for one, outcome in zip(chosen, went, strict=True):
            how, said = outcome
            due = f" (due: {one.due})" if one.due else ""
            if one.due and how == "same" and asked.right == "rust":
                how, said = "DONE", "  it is no longer due: take `due` off the case"
                worst = max(worst, 1)
            elif not one.due:
                worst = max(worst, status[how])
            print(f"{how:8}{one.name}{due}")
            if said:
                print(said)
    for name in skipped:
        print(f"skipped {name}: no Python with hmz-drivers")
    for one in unrecorded:
        if one.unrecorded:
            print(f"skipped {one.name}: {one.unrecorded}")
        else:
            print(f"DIFFERS {one.name}: it is not recorded, and does not say why")
            worst = max(worst, 1)
    return worst


if __name__ == "__main__":
    raise SystemExit(main())
