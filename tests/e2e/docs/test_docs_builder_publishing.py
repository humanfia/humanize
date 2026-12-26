"""The pictures of `docs/builder/publishing.md`: a flowverse, its refs to flows, and their tags.

One flowverse, `alex/flowverse`, added as `team`. Its `hmz.toml` names `flows`, which holds
two refs to flows and one entry that does not read: `review`, whose repository is tagged `v0.1.0`,
`v0.2.0`, `v0.3.0-rc.1` and `nightly`, and `tools/lint`, tagged `v1.0.0` and `v1.1.0`. The
page's own script adds the flowverse, installs `review` and says what it skipped, and copies
`review` into the project; `hmz flow source show` lists every version; and the app shows the
flowverse with what it skipped. Run it by naming it:
`uv run pytest e2e/docs/test_docs_builder_publishing.py`.

Nothing is fetched from anywhere: the suite tells git that `https://github.com/` is a
directory of this machine's, so the repositories made there are cloned, listed and installed
by the interfaces as real ones would be, under the names a reader would give theirs.
"""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

from playwright.sync_api import expect

from tests.e2e.docs import shots
from tests.e2e.docs.conftest import official
from tests.e2e.web.doubles_browser import go

if TYPE_CHECKING:
    from pathlib import Path

    from tests.e2e.docs.conftest import World

#: What every picture of the page is named after.
_PAGE = "builder-publishing"

#: What the person's flowverse is called once added, and where it lives.
_VERSE = "team"
_URL = "git+https://github.com/alex/flowverse"

#: What each flow says of itself.
_ABOUT = {
    "review": "Review the current diff and write the findings to REVIEW.md.",
    "lint": "Run the linters and fix what they report.",
}

#: Each flow's tags, oldest first: one commit apiece.
_TAGS = {
    "review": ("v0.1.0", "v0.2.0", "v0.3.0-rc.1", "nightly"),
    "lint": ("v1.0.0", "v1.1.0"),
}

#: A flow of one agent and one turn, as each of the two repositories holds it.
_FLOW = '''from hmz.flows import (
    Agent,
    AgentCollection,
    EnvCollection,
    FlowContext,
    FlowParams,
    LocalEnv,
    flow,
)


class Agents(AgentCollection):
    worker: Agent


class Envs(EnvCollection):
    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def NAME(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> None:
    """ABOUT"""
    worker = agents["worker"]
    session = await worker.spawn()
    await worker.run(task, session=session, env=envs["workspace"])
'''

#: The page's script: the flowverse added, the flow installed, and what was skipped.
_INSTALL = """from hmz.sdk import Hmz

verses = Hmz().verses
verses.add("git+https://github.com/alex/flowverse", "team")

for one in verses.install("@team/review"):
    print("installed", one.called, one.version)

for bad in verses.index("team").skipped:
    print("skipped", bad.at.name, "-", bad.why)
"""

#: The page's other script: the installed flow copied into the project.
_FORK = """import os

from hmz.sdk import Hmz

flows = Hmz().flows
print(os.path.relpath(flows.fork("@team/review")))
print([one.name for one in flows.all() if one.whose == "local"])
"""


def _git(at: Path, *argv: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=Alex Kim", "-c", "user.email=alex@example.com", *argv],
        cwd=at,
        check=True,
        capture_output=True,
    )


def _repository(github: Path, name: str) -> None:
    """A flow's repository, `alex/<name>-flow`, the flow in `<name>/`, a commit per tag."""
    repo = github / f"{name}-flow"
    (repo / name).mkdir(parents=True)
    (repo / name / "hmz.toml").write_text(
        f'format = "0"\ntype = "flow"\nid = "{name}"\nname = "{name.title()}"\n'
        f'description = "{_ABOUT[name]}"\n\n[entries.main]\nfunction = "{name}:{name}"\n'
    )
    _git(repo, "init", "-q", "-b", "main")
    for tag in _TAGS[name]:
        (repo / name / f"{name}.py").write_text(
            _FLOW.replace("NAME", name).replace("ABOUT", _ABOUT[name]) + f"\n# {tag}\n"
        )
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", f"{name} {tag}")
        _git(repo, "tag", tag)


def _ref(at: Path, url: str) -> None:
    at.mkdir(parents=True)
    (at / "hmz.toml").write_text(
        f'format = "0"\ntype = "ref"\n[ref]\nof = "flow"\nurl = "{url}"\n'
    )


def _published(tmp_path: Path) -> None:
    """The flowverse as the page has it: two refs to flows, and an entry written wrong."""
    github = tmp_path / "no-github" / "alex"
    for name in _TAGS:
        _repository(github, name)
    listing = github / "flowverse"
    (listing / "flows").mkdir(parents=True)
    (listing / "hmz.toml").write_text(
        'format = "0"\ntype = "flowverse"\nname = "Team flows"\n'
        'description = "The flows the team runs."\n'
        f'url = "{_URL}"\nflows = "flows"\n'
    )
    _ref(listing / "flows" / "review", "git+https://github.com/alex/review-flow#review")
    _ref(
        listing / "flows" / "tools" / "lint",
        "git+https://github.com/alex/lint-flow#lint",
    )
    # And one written with its format a number, which is not listed.
    (listing / "flows" / "triage").mkdir()
    (listing / "flows" / "triage" / "hmz.toml").write_text(
        'format = 0\ntype = "ref"\n[ref]\nof = "flow"\nurl = "git+https://github.com/alex/triage-flow"\n'
    )
    _git(listing, "init", "-q", "-b", "main")
    _git(listing, "add", "-A")
    _git(listing, "commit", "-q", "-m", "The team's flows")


def test_a_script_installs_a_version_and_copies_it(
    world: World, tmp_path: Path
) -> None:
    _published(tmp_path)
    (world.workspace / "install.py").write_text(_INSTALL)
    (world.workspace / "fork.py").write_text(_FORK)
    shots.cli(["python", "install.py"], f"{_PAGE}-install", columns=96)
    held = {
        one["flow"]: one["version"]
        for one in world.call("flowverses.list")["installed"]
        if one["verse"] == _VERSE
    }
    assert held == {"@team/review": "v0.2.0"}
    shots.cli(["python", "fork.py"], f"{_PAGE}-fork", columns=64)
    assert (world.workspace / ".hmz" / "flows" / "review" / "hmz.toml").is_file()


def test_the_command_line_shows_every_version(world: World, tmp_path: Path) -> None:
    _published(tmp_path)
    world.call("flowverses.add", url=_URL, name=_VERSE)
    world.call("flowverses.install", flow=f"@{_VERSE}/review", version="")
    said = subprocess.run(
        [sys.executable, "-m", "hmz", "flow", "source", "show", _VERSE],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    # In order newest first, then the tag out of order, then what was skipped. A version's
    # line starts with its flow; the entry points under them are indented.
    shown = [
        line.split()[1]
        for line in said.splitlines()
        if line.startswith("@team/review ")
    ]
    assert shown == ["v0.3.0-rc.1", "v0.2.0", "v0.1.0", "nightly"], said
    assert "nightly *" in said, said
    assert "1 skipped" in said, said
    shots.cli(["hmz", "flow", "source", "show", _VERSE], f"{_PAGE}-show", columns=96)


def test_the_app_lists_the_flowverse_and_what_it_skipped(
    world: World, tmp_path: Path
) -> None:
    official(world, tmp_path)
    _published(tmp_path)
    world.call("flowverses.add", url=_URL, name=_VERSE)
    world.call("flowverses.install", flow=f"@{_VERSE}/review", version="")
    with world.page(desktop=True) as page:
        go(page, "/flows")
        page.get_by_role("tab", name="Flowverses").click()
        page.get_by_role("tab", name=_VERSE).click()
        expect(page.get_by_text("v0.2.0 installed")).to_be_visible()
        skipped = page.get_by_text("1 skipped")
        expect(skipped).to_be_visible()
        skipped.click()
        expect(page.get_by_text('format is the string "0"')).to_be_visible()
        shots.web(page, f"{_PAGE}-index", window="desktop")
