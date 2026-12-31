"""What the validator of `protocol/` refuses in a `behavior.md` and in a delta to one.

`.agents/skills/protocol-coding/scripts/protocol_validate.py` is run on a copy of a unit that
states no clause, as `protocol/tui/` does, and on one of a unit that does.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.support import manifests

ROOT = Path(__file__).resolve().parents[2]
VALIDATOR = ROOT / ".agents/skills/protocol-coding/scripts/protocol_validate.py"

#: No clause of the contract, so its id is put together where it is read.
UNIT = "TUI"
ID = f"REQ-{UNIT}-900"

NONE = "There are none beyond what the files beside this one state."

CLAUSE = """### Requirement: {id} An answer

{statement}

#### Scenario: Asked
- **GIVEN** a question
- **WHEN** it is asked
- **THEN** it is answered
"""


@pytest.fixture
def unit(tmp_path: Path) -> Path:
    """A copy of a unit without clauses."""
    return Path(shutil.copytree(ROOT / "protocol/tui", tmp_path / "tui"))


def _refused(unit: Path, *more: str) -> set[str]:
    """The codes a unit is refused with, warnings among them; none where it passes."""
    line = [sys.executable, str(VALIDATOR), str(unit), "--strict-warnings", "--json"]
    ran = subprocess.run([*line, *more], capture_output=True, text=True, check=False)
    said = json.loads(ran.stdout)
    codes = {one["code"] for one in [*said["errors"], *said["warnings"]]}
    assert (ran.returncode == 0) == (not codes), ran.stdout
    return codes


def _states(unit: Path, requirements: str, more: str = "") -> None:
    """Has the `behavior.md` of a unit hold these requirements, and what comes after them."""
    file = unit / "behavior.md"
    head = file.read_text("utf-8").partition("## Requirements\n")[0]
    file.write_text(f"{head}## Requirements\n\n{requirements}\n{more}", "utf-8")


def _delta(unit: Path, inbound: str, more: str = "") -> set[str]:
    """What a delta to a unit is refused with."""
    file = unit.parent / "delta.md"
    file.write_text(
        f"# Delta\n\n## Inbound Contract Diff\n\n{inbound}\n\n"
        "## Outbound Effects Diff\n\nNone.\n\n"
        f"{more}\n\n## Compatibility\n\n- **Level:** `additive`\n",
        "utf-8",
    )
    return _refused(unit, "--delta", str(file))


def test_a_unit_may_say_that_it_has_no_clause(unit: Path) -> None:
    _states(unit, NONE)
    assert _refused(unit) == set()
    _states(unit, "")
    assert _refused(unit) == {"BEHAVIOR_NO_REQUIREMENTS"}


def test_a_clause_without_an_id_is_not_taken_for_a_word_on_having_none(
    unit: Path,
) -> None:
    _states(unit, "The interface SHALL answer.")
    assert _refused(unit) == {"BEHAVIOR_REQ_HEADER"}


@pytest.mark.parametrize(
    "statement",
    [
        "The interface SHALL answer.",
        "Humanize SHALL answer.",
        "`hmz-connector stdio` SHALL answer.",
        "WHEN asked, the interface SHALL answer.",
    ],
)
def test_a_clause_says_who_answers(unit: Path, statement: str) -> None:
    _states(unit, CLAUSE.format(id=ID, statement=statement))
    assert _refused(unit) == set()


@pytest.mark.parametrize("statement", ["It SHALL answer.", "Nobody MUST answer."])
def test_a_clause_that_names_nobody_is_refused(unit: Path, statement: str) -> None:
    _states(unit, CLAUSE.format(id=ID, statement=statement))
    assert _refused(unit) == {"BEHAVIOR_REQ_EARS"}


@pytest.mark.parametrize("title", ["Invariant", "Requirement", "Requirements"])
def test_a_section_that_would_not_be_read_is_refused(unit: Path, title: str) -> None:
    clause = CLAUSE.format(id=ID, statement="The interface SHALL answer.")
    _states(unit, NONE, f"\n## {title}\n\n{clause}")
    assert "BEHAVIOR_UNKNOWN_SECTION" in _refused(unit)


def test_a_delta_may_change_an_interface_alone(unit: Path) -> None:
    assert _delta(unit, "- `hmz-tui.1`: `--quiet` is new.") == set()


@pytest.mark.parametrize(
    "nothing",
    [
        "",
        "None.",
        "- None",
        "No change.",
        "### `hmz-tui.1`",
        "### `hmz-tui.1`\n\nNone.",
    ],
)
def test_a_delta_that_changes_nothing_is_refused(unit: Path, nothing: str) -> None:
    assert _delta(unit, nothing) == {"DELTA_EMPTY"}


@pytest.mark.parametrize(
    ("section", "code"),
    [
        (
            "## ADDED Requirements\n\nThe interface SHALL answer.",
            "BEHAVIOR_REQ_HEADER",
        ),
        (
            f"## REMOVED Requirements\n\n### Requirement: {ID} Gone\n\n- **Reason:** Gone.",
            "DELTA_REMOVED_MISSING",
        ),
        ("## ADDED Requirement\n\nSomething.", "DELTA_UNKNOWN_SECTION"),
    ],
)
def test_a_delta_changes_clauses_by_the_ids_there_are(
    unit: Path, section: str, code: str
) -> None:
    assert code in _delta(unit, "- `hmz-tui.1`: `--quiet` is new.", section)


def test_an_exception_that_cannot_be_read_is_no_fewer_exceptions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Else a manifest would allow what it says that it does not."""
    held = tmp_path / "web"
    held.mkdir()
    said = (ROOT / "protocol/web/effects.yaml").read_text("utf-8")
    monkeypatch.setattr(manifests, "PROTOCOL", tmp_path)
    (held / "effects.yaml").write_text(said, "utf-8")
    assert manifests.taken("web") is not None
    (held / "effects.yaml").write_text(
        said.replace("#   network.outbound: ", "#   network.outbound "), "utf-8"
    )
    with pytest.raises(AssertionError, match=r"network\.outbound"):
        manifests.taken("web")
