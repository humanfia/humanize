"""The flow `docs/builder/workloads.md` prints, run as the page says. No picture is of it.

The page's flow, its manifest and both of its test files are read off the page, committed to
the scratch project and run. The whole-flow test talks to the stand-in agent, scripted per
test: the maker answers the caption prompt, and the reviewer answers the review prompt with a
typed verdict. The template in `examples/workloads/template/` is copied and run too.

Run it by naming it:
`uv run pytest tests/e2e/docs/test_docs_builder_workloads.py`.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from tests.e2e.docs.conftest import finds_flows, printed, pytested

if TYPE_CHECKING:
    from tests.e2e.docs.conftest import World

_PAGE = "builder/workloads"
_FLOW = ".hmz/flows/postcard"
_REPO = Path(__file__).resolve().parents[3]
_TEMPLATE = _REPO / "examples/workloads/template"

_TEMPLATE_RUNS = """# .hmz/tests/test_my_workload_runs.py
from hmz.sdk import Hmz

AGENTS = {"maker": "claude/claude-haiku-4-5", "reviewer": "claude/claude-haiku-4-5"}
BUDGET = {"output_tokens": 20000, "duration": 600}


def names_of(epic: str) -> list[str]:
    return [one["name"] for one in Hmz().epics.artifacts(epic)]


def test_the_output_ships_when_the_reviewer_approves() -> None:
    run = Hmz().run(
        "@local/my_workload",
        "Make a short report",
        agents=AGENTS,
        budget=BUDGET,
    )

    assert run.run() == "shipped"
    assert names_of(run.epic) == [
        "inputs/brief.json",
        "preview/output.txt",
        "deliverables/output.txt",
        "report/manifest.json",
    ]


def test_a_rejected_output_registers_no_deliverable() -> None:
    run = Hmz().run(
        "@local/my_workload",
        "REJECT: Make a short report",
        agents=AGENTS,
        budget=BUDGET,
    )

    assert run.run() == "rejected"
    assert names_of(run.epic) == [
        "inputs/brief.json",
        "preview/output.txt",
        "report/manifest.json",
    ]
"""


def _own(world: World, test: str) -> None:
    """Commits the page's flow to the project, and one of its test files."""
    world.committed(
        "Add the postcard workload flow",
        {
            **{
                one: printed(_PAGE, one)
                for one in (f"{_FLOW}/__init__.py", f"{_FLOW}/hmz.toml")
            },
            test: printed(_PAGE, f"# {test}"),
            # Has the project's own tests find the project under the bare `pytest` the flow
            # runs.
            "conftest.py": "",
        },
    )


def test_what_the_flow_decides_is_tested_without_an_agent(world: World) -> None:
    _own(world, "tests/test_postcard.py")
    finds_flows(world)
    said = pytested(world, "tests/test_postcard.py")
    assert "2 passed" in said, said


def test_the_whole_flow_is_run_and_asserted_on(world: World) -> None:
    _own(world, ".hmz/tests/test_postcard_runs.py")
    world.says(
        {
            # Matched first for the rejection task, so both its maker and reviewer turns use
            # this line; a maker turn takes no `json` and gets no caption, as scripted.
            "REJECT:": {"json": {"approved": False, "notes": "Too plain."}},
            "Review the postcard": {"json": {"approved": True, "notes": "Looks good."}},
            "Write a short caption": "Hello from the bike shop",
        }
    )
    said = pytested(world, ".hmz/tests/test_postcard_runs.py")
    assert "3 passed" in said, said


def test_the_template_runs_as_it_is_copied(world: World) -> None:
    world.committed(
        "Copy the workload template",
        {
            **{
                f".hmz/flows/my_workload/{name}": (_TEMPLATE / name).read_text()
                for name in ("__init__.py", "hmz.toml")
            },
            ".hmz/tests/test_my_workload_runs.py": _TEMPLATE_RUNS,
            "conftest.py": "",
        },
    )
    finds_flows(world)
    world.says(
        {
            "REJECT:": {"json": {"approved": False, "notes": "Too plain."}},
            "Review the preview": {"json": {"approved": True, "notes": "Looks good."}},
            "Prepare the workload": "Draft text",
        }
    )
    said = pytested(world, ".hmz/tests/test_my_workload_runs.py")
    assert "2 passed" in said, said
