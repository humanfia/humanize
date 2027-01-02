"""`docs/reference/environment.md` names what each harness's profile does."""

from __future__ import annotations

import re
from pathlib import Path

from hmz.harnessdrivers._engine import backends

_PAGE = Path(__file__).parents[2] / "docs" / "reference" / "environment.md"


def _section(heading: str) -> str:
    """What the page holds under a heading, up to the next one."""
    return re.split(
        r"\n#+ ", _PAGE.read_text().split(f"{heading}\n", 1)[1], maxsplit=1
    )[0]


def _row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip("|").split("|")]


def test_the_variables_removed_under_an_account_are_those_of_each_profile() -> None:
    listed: dict[str, set[str]] = {}
    said = (
        _section("### Removed under an account").split("```text\n")[1].split("```")[0]
    )
    for block in said.split("\n\n"):
        harness, *variables = block.split()
        listed[harness] = set(variables)

    taken = {one.name: set(one.hushes()) for one in backends.harnesses()}
    assert listed == {name: variables for name, variables in taken.items() if variables}


def test_the_homes_and_endpoints_are_those_of_each_profile() -> None:
    profiles = {one.name: one for one in backends.harnesses()}

    homes = re.findall(r"^\| `.*", _section("## Harness homes"), re.MULTILINE)
    for name, variable, under, default in map(_row, homes):
        profile = profiles.pop(name.strip("`"))
        assert variable == (f"`{profile.home_var}`" if profile.home_var else "none")
        assert under.strip("`") == profile.home_in
        assert default == f"`~/{profile.home_dir}`"
    assert set(profiles) == {"litellm", "acp"}

    points: dict[str, str] = {}
    for names, variable in map(
        _row, re.findall(r"^\| `.*", _section("### Endpoint"), re.MULTILINE)
    ):
        for name in names.split(", "):
            points[name.strip("`")] = "" if variable == "none" else variable.strip("`")
    kept = {one.name: one.endpoint for one in backends.harnesses() if one.name != "acp"}
    assert points == kept
