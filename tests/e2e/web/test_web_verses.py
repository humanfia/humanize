"""`hmz-web` and the flowverses: adding one, installing out of it, updating and taking it away.

A flowverse here is a real one, on this machine: a directory whose `hmz.toml` says it is one,
holding a flow of two entry points, pointing with a ref to a flow at another -- `demo`, of two entry
points too, in a repository of its own tagged `v1.0.0`, `v1.1.0` and `other` -- and holding an
entry whose `hmz.toml` cannot be read. The page adds it, says what it skipped and why, installs
the older version of `demo`, is told of the newer one, offers its entry points on a new epic,
updates it, uninstalls it and removes the flowverse, as somebody would from the Flows page.
"""

from __future__ import annotations

import shutil
import subprocess
import uuid
from typing import TYPE_CHECKING, Any

import pytest
from playwright.sync_api import expect

from hmz.sdk._internal.places import data
from hmz.sdk._internal.rpc import RpcError
from tests.e2e.web.doubles_browser import ENGINES, Wire, go, opened
from tests.support.doubles_core import install
from tests.support.doubles_web import Browser, Session, served

if TYPE_CHECKING:
    from pathlib import Path

#: Local is a daemon of this process, which the page reaches over `/rpc` as any other.
pytestmark = pytest.mark.usefixtures("daemon")

#: A flow of two entry points, `x` and `y`: one agent, one turn, each.
_FLOW = '''
from hmz.flows import (
    Agent, AgentCollection, EnvCollection, FlowContext, FlowParams, LocalEnv, flow,
)


class Agents(AgentCollection):
    """The one."""

    solo: Agent


class Envs(EnvCollection):
    """Where it works."""

    workspace: LocalEnv


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def x(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """One agent, one turn."""
    one = agents["solo"]
    return await one.run(task, session=await one.spawn(), env=envs["workspace"])


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def y(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> str:
    """One agent, one turn, again."""
    one = agents["solo"]
    return await one.run(task, session=await one.spawn(), env=envs["workspace"])
'''

#: What is drawn with a shadow: nothing floats by one, a hairline edge parts it from the page.
_SHADOWED = """() => [...document.querySelectorAll('*')]
  .filter((one) => getComputedStyle(one).boxShadow !== 'none')
  .map((one) => `${one.tagName.toLowerCase()}.${one.className}`)"""


def _git(at: Path, *argv: str) -> str:
    said = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv],
        cwd=at,
        capture_output=True,
        text=True,
        check=True,
    )
    return said.stdout.strip()


def _flow(at: Path, id_: str, about: str) -> None:
    """Writes a flow of two entry points, `x` and `y`, into a directory."""
    at.mkdir(parents=True, exist_ok=True)
    (at / "two.py").write_text(_FLOW)
    (at / "hmz.toml").write_text(
        f'format = "0"\ntype = "flow"\nid = "{id_}"\nname = "{id_.title()}"\n'
        f'description = "{about}"\n\n'
        '[entries.x]\nfunction = "two:x"\nname = "X"\ndescription = "The first way in."\n\n'
        '[entries.y]\nfunction = "two:y"\nname = "Y"\ndescription = "The second way in."\n'
    )


@pytest.fixture
def index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """A flowverse on this machine holding `held`, pointing at `demo`, and skipping `broken`."""
    install(tmp_path, monkeypatch)
    # The home it gives the CLI is this machine's home, whose flowverses these are.
    (tmp_path / "home").mkdir(exist_ok=True)
    demo = tmp_path / "demo"
    _flow(demo, "demo", "Two ways in, 1.0.")
    _git(demo, "init", "-q")
    _git(demo, "add", ".")
    _git(demo, "commit", "-qm", "one")
    _git(demo, "tag", "v1.0.0")
    _flow(demo, "demo", "Two ways in, 1.1.")
    _git(demo, "commit", "-qam", "two")
    _git(demo, "tag", "v1.1.0")
    _git(demo, "tag", "other")
    listing = tmp_path / "theirs"
    (listing / "flows" / "demo").mkdir(parents=True)
    (listing / "hmz.toml").write_text(
        'format = "0"\ntype = "flowverse"\nname = "Theirs"\nflows = "flows"\n'
    )
    (listing / "flows" / "demo" / "hmz.toml").write_text(
        f'format = "0"\ntype = "ref"\n[ref]\nof = "flow"\nurl = "git+{demo.as_uri()}"\n'
    )
    _flow(listing / "flows" / "held", "held", "Held in the flowverse itself.")
    (listing / "flows" / "broken").mkdir()
    (listing / "flows" / "broken" / "hmz.toml").write_text("not toml")
    return listing


def _writes(page: Session, method: str, **params: Any) -> Any:
    """Calls a write, as the page does: with an `idem` of its own."""
    return page.call(method, **params, idem=uuid.uuid4().hex)


def test_a_flow_is_installed_updated_and_uninstalled_out_of_a_flowverse(
    index: Path,
) -> None:
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        with browser.session() as page:
            added = _writes(page, "flowverses.add", url=str(index), name="theirs")
            named = [one["name"] for one in added["verses"]]
            assert "theirs" in named
            assert "local" not in named
            assert "user" not in named
            verse = next(one for one in added["verses"] if one["name"] == "theirs")
            assert (verse["source"], verse["origin"]) == ("local", "user")
            assert added["skipped"] == []
            # A second ref to a flowverse of the name, deeper among your flows, is passed over.
            clash = data() / "flows" / "deep" / "theirs"
            clash.mkdir(parents=True)
            (clash / "hmz.toml").write_text(
                f'format = "0"\ntype = "ref"\n[ref]\nof = "flowverse"\nurl = "{index}"\n'
            )
            passed = page.call("flowverses.list")["skipped"]
            assert [one["at"] for one in passed] == [str(clash)]
            assert "names a flowverse theirs already" in passed[0]["why"]
            shutil.rmtree(clash.parent)
            listed = page.call("flowverses.get", name="theirs")
            assert listed["error"] == ""
            assert (listed["source"], listed["origin"]) == ("local", "user")
            flows = {one["id"]: one for one in listed["flows"]}
            assert sorted(flows) == ["demo", "held"]
            demo = flows["demo"]
            assert (demo["flow"], demo["kind"], demo["installed"]) == (
                "@theirs/demo",
                "ref",
                "",
            )
            assert [one["version"] for one in demo["versions"]] == [
                "v1.1.0",
                "v1.0.0",
                "other",
            ]
            assert demo["default"] == "v1.1.0"
            assert [one["version"] for one in flows["held"]["versions"]] == ["current"]
            assert flows["held"]["entries"] == [
                {"key": "x", "name": "X", "description": "The first way in."},
                {"key": "y", "name": "Y", "description": "The second way in."},
            ]
            # Not installed, its default version not fetched: nothing fetched to list them.
            assert demo["entries"] == []
            assert ["broken" in one["at"] for one in listed["skipped"]] == [True]

            done = _writes(
                page, "flowverses.install", flow="@theirs/demo", version="v1.0.0"
            )
            assert done["updates"] == [
                {"flow": "@theirs/demo", "from": "v1.0.0", "to": "v1.1.0"}
            ]
            offered = page.call("flows.list", workspace=str(site.here))["flows"]
            assert {"@theirs/demo:x", "@theirs/demo:y"} <= {
                one["name"] for one in offered
            }

            _writes(page, "flowverses.install", flow="@theirs/demo", version="v1.1.0")
            assert page.call("flowverses.list")["updates"] == []
            # Its default version installed, its checkout is here to read them off.
            fetched = page.call("flowverses.get", name="theirs")
            assert [
                one["key"]
                for one in next(f for f in fetched["flows"] if f["id"] == "demo")[
                    "entries"
                ]
            ] == ["x", "y"]
            _writes(page, "flowverses.uninstall", flow="@theirs/demo")
            gone = _writes(page, "flowverses.remove", name="theirs")
            assert "theirs" not in [one["name"] for one in gone["verses"]]
            with pytest.raises(RpcError) as missing:
                page.call("flowverses.get", name="theirs")
            assert missing.value.code == 404


@pytest.mark.parametrize("engine", ENGINES)
def test_with_nothing_to_list_the_flows_say_so_and_offer_what_gets_it_there(
    index: Path, tmp_path: Path, engine: str
) -> None:
    # A flowverse that lists nothing: its `hmz.toml`, and no flow under it.
    bare = tmp_path / "bare"
    (bare / "flows").mkdir(parents=True)
    (bare / "hmz.toml").write_text(
        'format = "0"\ntype = "flowverse"\nname = "Bare"\nflows = "flows"\n'
    )
    # A daemon nothing is installed on yet, as one is before its first flowverse is fetched.
    wire = Wire(faked={"flows.list": lambda _: {"result": {"flows": [], "flow": ""}}})
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        # No flow installed: said where the cards would be, whatever folder the address names,
        # which the page asks nothing of and drops.
        go(page, f"/flows?workspace={site.here}")
        empty = page.locator("[data-hmz=flows] .empty")
        expect(empty.locator("strong")).to_have_text("No flows installed yet.")
        expect(page.locator("[data-hmz=flows] .card")).to_have_count(0)
        expect(page.locator("[data-hmz=bar] .bar-sub")).to_have_count(0)
        page.wait_for_url(lambda url: "workspace" not in url)
        assert wire.params("flows.list")
        assert not [one for one in wire.params("flows.list") if one]
        assert page.evaluate(_SHADOWED) == []
        # Its button opens the Flowverses, the first open, and the keys on their tab.
        empty.get_by_role("button", name="Browse Flowverses").click()
        tab = page.get_by_role("tab", name="Flowverses")
        expect(tab).to_have_attribute("aria-selected", "true")
        expect(tab).to_be_focused()
        page.wait_for_url(lambda url: "tab=verses" in url)
        shown = page.locator(".flow-detail")
        expect(shown.locator("h2")).to_have_text("Official")

        # A flowverse that lists none says so, and offers adding another: the form, at its URL.
        page.get_by_role("button", name="Add flowverse").click()
        form = page.locator("[data-hmz=add-verse-form]")
        form.get_by_role("textbox", name="URL").fill(str(bare))
        form.get_by_role("textbox", name="Name").fill("bare")
        form.get_by_role("button", name="Add").click()
        expect(shown.locator("h2")).to_have_text("bare")
        none = shown.locator(".empty")
        expect(none.locator("strong")).to_have_text("This flowverse lists no flow.")
        none.get_by_role("button", name="Add flowverse").click()
        expect(form).to_be_visible()
        expect(form.get_by_role("textbox", name="URL")).to_be_focused()

        # One not fetched yet offers fetching it, which is the arrow after its name pressed.
        unfetched: dict[str, Any] = {
            "name": "bare",
            "url": str(bare),
            "fixed": False,
            "fetched": False,
            "edited": False,
            "error": "",
            "flows": [],
            "skipped": [],
        }
        wire.faked["flowverses.get"] = lambda _: {"result": unfetched}
        page.locator("[role=tab][data-verse=bare]").click()
        expect(none.locator("strong")).to_have_text("Not fetched yet.")
        del wire.faked["flowverses.get"]
        none.get_by_role("button", name="Fetch").click()
        expect(page.locator(".flows-said .note")).to_have_text("Fetched bare.")
        expect(none.locator("strong")).to_have_text("This flowverse lists no flow.")
        expect(page.locator("[data-hmz=fetch-verse]")).to_be_focused()


@pytest.mark.parametrize("engine", ENGINES)
def test_the_flows_page_installs_out_of_a_flowverse_and_says_what_is_newer(
    index: Path, engine: str, tmp_path: Path
) -> None:
    wire = Wire()
    with served() as site, opened(site, engine=engine, routed=wire.routes) as page:
        page.get_by_role("link", name="Flows").click()
        page.get_by_role("tab", name="Flowverses").click()
        # The flowverses are tabs saying a name alone, and the first is open with no press:
        # no mark made of a letter, no word over its name, its address said once, under it.
        official = page.locator("[role=tab][data-verse=official]")
        expect(official).to_have_text("Official")
        expect(official).to_have_attribute("aria-selected", "true")
        expect(page.locator("[data-verse=local]")).to_have_count(0)
        expect(page.locator("[data-verse=user]")).to_have_count(0)
        shown = page.locator(".flow-detail")
        expect(shown.locator("h2")).to_have_text("Official")
        expect(page.locator("[data-hmz=flows] .card-mark")).to_have_count(0)
        expect(shown.locator("header .kicker")).to_have_count(0)
        expect(page.locator("[data-hmz=flows]")).not_to_contain_text("Built in")
        expect(page.locator("[data-hmz=flows]")).not_to_contain_text("github.com")
        expect(
            shown.get_by_text("https://github.com/humanfia/flowverse")
        ).to_have_count(1)
        # Read in one step: the page may draw it anew between finding it and measuring it.
        tall = page.evaluate(
            """() => document.querySelector('[role=tab][data-verse=official]')
                .getBoundingClientRect().height"""
        )
        assert tall == 29
        # Fetching it is an arrow with no frame, right after its name.
        fetch = shown.locator("[data-hmz=fetch-verse]")
        expect(fetch).to_have_attribute("title", "Fetch")
        expect(fetch).to_have_css("border-top-width", "0px")
        gap = page.evaluate(
            """() => document.querySelector('[data-hmz=fetch-verse]').getBoundingClientRect().left
                - document.querySelector('.flow-detail h2').getBoundingClientRect().right"""
        )
        assert 0 <= gap <= 8, gap
        # Nothing picks a workspace here.
        expect(
            page.locator("[data-hmz=bar] [data-hmz=workspace-picker]")
        ).to_have_count(0)
        add = page.get_by_role("button", name="Add flowverse")
        add.click()
        form = page.locator("[data-hmz=add-verse-form]")
        expect(form).to_be_visible()
        expect(official).to_have_attribute("aria-selected", "false")
        # Chosen again, its form gives way to the first flowverse.
        add.click()
        expect(shown.locator("h2")).to_have_text("Official")
        add.click()
        form.get_by_role("textbox", name="URL").fill(str(index))
        form.get_by_role("textbox", name="Name").fill("theirs")
        form.get_by_role("button", name="Add").click()

        # What it skipped is said, and why, folded under how many.
        shown = page.locator(".flow-detail")
        skipped = shown.locator("[data-hmz=verse-skipped]")
        expect(skipped.locator("summary")).to_have_text("1 skipped")
        skipped.locator("summary").click()
        expect(skipped.locator("[data-hmz=skipped]")).to_have_count(1)
        expect(skipped.locator("[data-hmz=skipped]")).to_contain_text("broken")
        # Where it is read from, and what names it.
        expect(shown.locator("[data-hmz=verse-whence]")).to_contain_text(
            "on the daemon"
        )
        expect(shown.locator("[data-hmz=verse-whence]")).to_contain_text(
            "named in your flows"
        )
        # What installing one may run is said once, over all of them.
        expect(shown.locator("[data-hmz=install-runs]")).to_have_text(
            "A package may run a command of its own as it is installed or updated, with "
            "all your rights and outside the sandbox. Install only what you trust."
        )
        # A flow not installed names the entry points its hmz.toml declares.
        expect(
            page.locator(
                "[data-hmz=release][data-flow='@theirs/held'] [data-hmz=entries] .chip"
            )
        ).to_have_text(["@theirs/held:x", "@theirs/held:y"])
        # A flow it holds has one version, `current`; one it points at, every tag of its
        # repository, the `v<semver>` ones apart from the rest, the newest picked.
        held = page.locator("[data-hmz=release][data-flow='@theirs/held']")
        expect(held).to_have_attribute("data-kind", "flow")
        expect(held).to_contain_text("Held in the flowverse itself.")
        expect(held.locator("option")).to_have_text(["current (default)"])
        demo = page.locator("[data-hmz=release][data-flow='@theirs/demo']")
        expect(demo).to_have_attribute("data-kind", "ref")
        expect(demo.locator("[data-hmz=flow-url]")).to_contain_text("git+file://")
        expect(demo.locator("optgroup[label=Releases] option")).to_have_text(
            ["v1.1.0 (default)", "v1.0.0"]
        )
        expect(demo.locator("optgroup[label='Other tags'] option")).to_have_text(
            ["other"]
        )
        expect(demo.get_by_role("combobox")).to_have_value("v1.1.0")
        demo.get_by_role("combobox").select_option("v1.0.0")
        # What installs a version ends its line, installed or not.
        ends = """(el) => {
            const row = el.querySelector('.row')
            return el.getBoundingClientRect().right - el.clientLeft
                - row.lastElementChild.getBoundingClientRect().right
        }"""
        assert abs(demo.evaluate(ends)) < 1
        demo.get_by_role("button", name="Install").click()
        expect(demo).to_contain_text("v1.0.0 installed")
        expect(demo.get_by_role("button", name="Uninstall")).to_be_visible()
        assert abs(demo.evaluate(ends)) < 1
        # Installed at the older version, the newer one is said to be out, picked, and what
        # installs it updates; its entry points are named.
        expect(page.locator("[data-hmz=update-banner]")).to_contain_text(
            "@theirs/demo v1.0.0 → v1.1.0"
        )
        expect(page.locator("[data-hmz=sidebar] [data-hmz=updates]")).to_have_text("1")
        expect(demo.locator("[data-hmz=release-update]")).to_have_text("v1.1.0 out")
        expect(demo.get_by_role("combobox")).to_have_value("v1.1.0")
        expect(demo.get_by_role("button", name="Update")).to_be_visible()
        expect(demo.locator("[data-hmz=entries] .chip")).to_have_text(
            ["@theirs/demo:x", "@theirs/demo:y"]
        )
        page.screenshot(path=tmp_path / "flowverses.png", full_page=True)

        # One popup at a time: a second tab's menu shuts the first's, the daemon's menu shuts
        # that, and Escape leaves none; and none of them is parted from the page by a shadow.
        floating = page.locator(".popover:visible")
        # (The later tab's first: its menu opens rightwards, clear of the tab before it.)
        page.locator("[role=tab][data-verse=theirs]").click(button="right")
        expect(floating).to_have_count(1)
        expect(floating).to_contain_text(str(index))
        page.locator("[role=tab][data-verse=official]").click(
            button="right", force=True
        )
        expect(floating).to_have_count(1)
        expect(floating.get_by_role("menuitem", name="Fetch")).to_be_visible()
        expect(floating).not_to_contain_text(str(index))
        assert page.evaluate(_SHADOWED) == []
        page.locator("[data-hmz=daemon-bar]").click(force=True)
        expect(floating).to_have_count(1)
        expect(floating.get_by_role("menuitem", name="Fetch")).to_have_count(0)
        page.keyboard.press("Escape")
        expect(floating).to_have_count(0)
        expect(page.locator("[aria-expanded=true][aria-haspopup]")).to_have_count(0)

        # Fetched out of a tab's menu, it says so until the daemon answers.
        wire.holds("flowverses.fetch")
        page.locator("[role=tab][data-verse=theirs]").click(button="right")
        page.get_by_role("menuitem", name="Fetch").click()
        expect(page.locator("[data-hmz=busy]")).to_have_text("Fetching theirs…")
        wire.waits(page)
        wire.lets_through()
        expect(page.locator("[data-hmz=busy]")).to_have_count(0)
        expect(page.locator(".flows-said .note")).to_have_text("Fetched theirs.")

        # And by the arrow after its name, which is busy until then: it says so where nothing
        # moves for it, and, pressed by the keys, keeps the focus once it is drawn again.
        wire.holds("flowverses.fetch")
        arrow = page.locator("[data-hmz=fetch-verse]")
        top = arrow.evaluate("(el) => el.getBoundingClientRect().top")
        arrow.focus()
        page.keyboard.press("Enter")
        expect(arrow).to_have_attribute("aria-busy", "true")
        expect(page.locator("[data-hmz=fetching-verse]")).to_have_text(
            "Fetching theirs…"
        )
        expect(page.locator("[data-hmz=busy]")).to_have_count(0)
        assert arrow.evaluate("(el) => el.getBoundingClientRect().top") == top
        wire.waits(page)
        wire.lets_through()
        expect(arrow).not_to_have_attribute("aria-busy", "true")
        expect(arrow).to_be_focused()

        # The tabs are one stop of the Tab key: the arrows move among them, Enter picks, and
        # what a tab opens is its panel. Its name stands where the first one's stood.
        theirs = page.locator("[role=tab][data-verse=theirs]")
        official = page.locator("[role=tab][data-verse=official]")
        expect(theirs).to_have_attribute("tabindex", "0")
        expect(official).to_have_attribute("tabindex", "-1")
        panel = page.get_by_role("tabpanel", name="theirs")
        expect(panel.locator("h2")).to_have_text("theirs")
        name_at = panel.locator("h2").evaluate("(el) => el.getBoundingClientRect().top")
        theirs.focus()
        page.keyboard.press("ArrowLeft")
        expect(official).to_be_focused()
        page.keyboard.press("Enter")
        panel = page.get_by_role("tabpanel", name="Official")
        expect(panel.locator("h2")).to_have_text("Official")
        assert (
            panel.locator("h2").evaluate("(el) => el.getBoundingClientRect().top")
            == name_at
        )

        # An address naming a flowverse that is not listed stands on the first.
        go(page, "/flows?tab=verses&verse=nosuch")
        expect(official).to_have_attribute("aria-selected", "true")
        expect(page.locator(".flow-detail h2")).to_have_text("Official")

        # Installed are its entry points, a card each, each of the flow installed: opened,
        # one names the other.
        page.get_by_role("tab", name="Installed").click()
        cards = page.locator(".card[data-flow^='@theirs/demo']")
        expect(cards).to_have_count(2)
        expect(cards.first).to_contain_text("v1.1.0 out")
        page.locator(".card[data-flow='@theirs/demo:x']").click()
        expect(page.locator(".flow-detail [data-hmz=entries]")).to_contain_text(":y")
        expect(
            page.locator(".flow-detail").get_by_role("button", name="Update to v1.1.0")
        ).to_be_visible()
        expect(page.locator(".flow-detail [data-hmz=install-runs]")).to_be_visible()
        wire.holds("flowverses.install")
        page.locator(".card[data-flow='@theirs/demo:y']").click(button="right")
        page.get_by_role("menuitem", name="Update to v1.1.0").click()
        expect(page.locator("[data-hmz=busy]")).to_have_text("Updating @theirs/demo…")
        wire.waits(page)
        wire.lets_through()
        expect(page.locator("[data-hmz=busy]")).to_have_count(0)
        expect(page.locator("[data-hmz=update-banner]")).to_have_count(0)


def test_a_new_epic_offers_each_entry_point_of_a_flow_installed(
    index: Path, tmp_path: Path
) -> None:
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        with browser.session() as rpc:
            _writes(rpc, "flowverses.add", url=str(index), name="theirs")
            _writes(rpc, "flowverses.install", flow="@theirs/demo", version="v1.0.0")
        with opened(site) as page:
            go(page, f"/new?workspace={site.here}")
            picker = page.locator("[data-hmz=flow]")
            picker.click()
            menu = page.get_by_role("menu", name="Flow")
            expect(menu).to_be_visible()
            # A flow of several entry points is offered as each of them, said in its words.
            x = menu.get_by_role("menuitem", name="@theirs/demo:x")
            expect(x).to_contain_text("The first way in.")
            expect(menu.get_by_role("menuitem", name="@theirs/demo:y")).to_contain_text(
                "The second way in."
            )
            expect(
                menu.get_by_role("menuitem", name="@theirs/demo", exact=True)
            ).to_have_count(0)
            page.screenshot(path=tmp_path / "new-epic-picker.png")
            # Picked, it is read and set up by the name of its entry point.
            x.click()
            expect(picker).to_have_text("Flow: @theirs/demo:x")
