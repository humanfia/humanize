"""Flows named by a path, and by an id fetched by the git on this machine, run end to end.

Each repository here is one in the test's own directory, served as `https://git.test/...` by an
`insteadOf` of the home's own (`tests.support.served`), as a user's own `insteadOf` serves any.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hmz.sdk import Ask, Hmz
from tests.support.doubles_core import hmz_run, install, write_flow
from tests.support.served import HOST, committed, serve

pytestmark = pytest.mark.usefixtures("daemon")

#: A flow that needs no agent, and adds the task it was given to a list in the workspace.
FETCHED = """
from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams)
async def fetched(task, *, agents, envs, params, ctx):
    with open("fetched.txt", "a") as tasks:
        tasks.write(task + "\\n")
    return task
"""


#: A flow that asks its one `Outworlder` role once, and returns what it said.
ASKING = """
from hmz.flows import AgentCollection, EnvCollection, FlowParams, Outworlder, flow


class Agents(AgentCollection):
    boss: Outworlder


@flow(agents=Agents, envs=EnvCollection, params=FlowParams)
async def asking(task, *, agents, envs, params, ctx):
    boss = await agents["boss"].spawn()
    return await agents["boss"].run(f"ok {task}?", session=boss)
"""

#: A flow that can be picked up, and counts how often its epic's line ran it: what it
#: returns is also written to `counted.txt` in the workspace.
COUNTS = """
from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams, resumable=True)
async def counts(task, *, agents, envs, params, ctx):
    ctx.state["ran"] = ctx.state.get("ran", 0) + 1
    said = str(ctx.state["ran"])
    with open("counted.txt", "w") as counted:
        counted.write(said)
    return said
"""

#: The id the repository of flows is served as, and that of `fetched` in it.
REPOSITORY = f"{HOST}/team/flows"
FETCHED_ID = f"{REPOSITORY}//fetched"


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return install(tmp_path, monkeypatch)


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    """A repository holding `fetched/` and `asking/`, tagged `v1`, served as `REPOSITORY`."""
    at = tmp_path / "flows"
    write_flow(at, "fetched", FETCHED)
    write_flow(at, "asking", ASKING)
    committed(at, "flows", "v1")
    serve(at, "team/flows")
    return at


def test_a_flow_named_by_its_path_runs_as_it_is_there(project: Path) -> None:
    write_flow(project / "flows", "fetched", FETCHED)

    ran = hmz_run("-f", "./flows/fetched", "-p", "budget.cost=1", "go")

    assert ran.returncode == 0, ran.stderr
    assert (project / "fetched.txt").read_text() == "go\n"
    # Nothing was fetched for it, and nothing is said of a fetch.
    assert "commit" not in ran.stderr


def test_a_flow_named_by_an_id_is_fetched_and_what_was_fetched_is_said(
    repository: Path, project: Path
) -> None:
    first = committed(repository, "again")
    serve(repository, "team/flows")

    ran = hmz_run("-f", FETCHED_ID, "-p", "budget.cost=1", "first")

    assert ran.returncode == 0, ran.stderr
    assert (project / "fetched.txt").read_text() == "first\n"
    assert first in ran.stderr
    # The first of its repository on this machine: its author's code runs here, as the user.
    assert "outside the sandbox" in ran.stderr

    # Fetched again, at the commit it is at now; said to have been another the time before.
    second = committed(repository, "once more")
    serve(repository, "team/flows")
    ran = hmz_run("-f", FETCHED_ID, "-p", "budget.cost=1", "second")

    assert ran.returncode == 0, ran.stderr
    assert second in ran.stderr
    assert first in ran.stderr
    assert "outside the sandbox" not in ran.stderr
    assert (project / "fetched.txt").read_text() == "first\nsecond\n"

    # A version is a tag of its repository.
    ran = hmz_run("-f", f"{FETCHED_ID}@v1", "-p", "budget.cost=1", "third")

    assert ran.returncode == 0, ran.stderr
    assert "v1" in ran.stderr
    assert (project / "fetched.txt").read_text() == "first\nsecond\nthird\n"


def test_an_id_that_no_repository_answers_for_is_refused(project: Path) -> None:
    ran = hmz_run("-f", f"{HOST}/team/nobody", "-p", "budget.cost=1", "go")

    assert ran.returncode != 0
    assert f"{HOST}/team/nobody" in ran.stderr
    assert not (project / "fetched.txt").exists()


def test_an_entry_the_package_of_an_id_does_not_have_is_refused(
    repository: Path, project: Path
) -> None:
    ran = hmz_run("-f", f"{FETCHED_ID}:elsewhere", "-p", "budget.cost=1", "go")

    assert ran.returncode != 0
    # Its message lists the entries there are.
    assert "main" in ran.stderr
    assert not (project / "fetched.txt").exists()


class _Boss:
    """Somebody outside the run who answers whatever is asked the same way."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def away_for(self, role: str) -> bool:
        del role
        return False

    async def run(self, ask: Ask, role: str) -> str:
        del role
        self.asked.append(ask.prompt)
        return "yes boss"


def test_a_flow_of_an_id_run_with_an_outworlder_has_its_questions_answered_by_it(
    repository: Path, project: Path
) -> None:
    boss = _Boss()

    run = Hmz(project).run(
        f"{REPOSITORY}//asking", "it", budget={"cost": 1}, outworlder=boss
    )
    run.start()
    try:
        assert run.wait(20)
    finally:
        run.close()

    assert run.result == "yes boss"
    assert boss.asked == ["ok it?"]
    # Its place is the id without its version, and its entry the one it has.
    assert (run.ref, run.budget.cost) == (f"{REPOSITORY}//asking:main", 1)


def test_a_flow_named_by_a_path_whose_files_changed_is_resumed_as_they_are_now(
    project: Path,
) -> None:
    at = write_flow(project / "flows", "counts", COUNTS)
    line = ("-f", "./flows/counts", "-p", "budget.cost=1")
    told = f"{Path(at).resolve()} changed since the epic this one resumes last ran it"

    ran = hmz_run(*line, "go")
    assert ran.returncode == 0, ran.stderr
    assert (project / "counted.txt").read_text() == "1"

    # Picked up with its files as they were: nothing is said.
    ran = hmz_run(*line, "--resume", "go")
    assert ran.returncode == 0, ran.stderr
    assert (project / "counted.txt").read_text() == "2"
    assert "changed since the epic" not in ran.stdout + ran.stderr

    # Picked up after an edit: said once, and it goes on with the files as they are now.
    source = (project / "flows" / "counts" / "__init__.py").read_text()
    (project / "flows" / "counts" / "__init__.py").write_text(
        source.replace(
            'said = str(ctx.state["ran"])', "said = f\"now {ctx.state['ran']}\""
        )
    )
    ran = hmz_run(*line, "--resume", "go")

    assert ran.returncode == 0, ran.stderr
    assert (project / "counted.txt").read_text() == "now 3"
    said = ran.stdout + ran.stderr
    assert said.count(told) == 1, said
    assert "it goes on with its files as they are now" in said
