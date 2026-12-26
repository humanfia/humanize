"""The tests `docs/builder/testing.md` prints, run as it says to. No picture is of them.

The page's flow, its manifest and both of its test files are read off the page: the one that
calls the flow's function with stand-ins of its own, and the one that runs the whole flow, whose
coder is the stand-in agent here. Run it by naming it:
`uv run pytest tests/e2e/docs/test_docs_builder_testing.py`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from tests.e2e.docs.conftest import finds_flows, printed, pytested

if TYPE_CHECKING:
    from tests.e2e.docs.conftest import World

_PAGE = "builder/testing"


def _own(world: World, test: str) -> None:
    """Commits the page's flow to the project, and one of its test files."""
    flow = ".hmz/flows/fix"
    world.committed(
        "Add the fix flow",
        {
            **{
                one: printed(_PAGE, one)
                for one in (f"{flow}/__init__.py", f"{flow}/hmz.toml")
            },
            test: printed(_PAGE, f"# {test}"),
            # Has the project's own tests find `shop` under the bare `pytest` the flow runs.
            "conftest.py": "",
        },
    )


def test_what_the_flow_decides_is_tested_without_an_agent(world: World) -> None:
    _own(world, "tests/test_fix.py")
    finds_flows(world)
    said = pytested(world, "tests/test_fix.py")
    assert "2 passed" in said, said


def test_the_whole_flow_is_run_and_asserted_on(world: World) -> None:
    _own(world, ".hmz/tests/test_fix_runs.py")
    said = pytested(world, ".hmz/tests/test_fix_runs.py")
    assert "3 passed" in said, said
    noted = (world.workspace / "NOTES.md").read_text("utf-8")
    assert noted == "Add a discount code to checkout: tests pass\n"
