"""The web interface's server: who it lets in, the page's files, `/here`, and `/rpc`.

Served over this machine's daemon -- the test's own, in this process -- and asked as a browser
asks: its files over HTTP, and JSON-RPC to the daemon over the WebSocket `/rpc`, through the
real bridge.
"""

from __future__ import annotations

import json
import re
import socket
import threading
import time
import urllib.parse
from pathlib import Path

import pytest
import yaml
from websockets.exceptions import ConnectionClosed, InvalidStatus

from hmz.sdk.frontend import controller, directories
from hmz.web import is_allowed_host, is_host, is_origin, kept_port, serve
from tests.support.doubles_daemon import WAITS, written
from tests.support.doubles_web import PATIENCE, Browser, served

#: The repository.
ROOT = Path(__file__).resolve().parents[2]

#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon")


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project `hmz-web` is started in, with a flow that runs until it is stopped."""
    at = tmp_path / "project"
    at.mkdir()
    written(at, "waits", WAITS)
    monkeypatch.chdir(at)
    return at


def test_a_browser_is_let_in_by_the_key_it_was_printed_and_nothing_else(
    project: Path,
) -> None:
    with served() as site:
        stranger = Browser(site)
        refused = stranger.get("/here")
        assert refused.status == 401
        assert refused.json() == {
            "error": "Open the address hmz-web printed to let this browser in."
        }
        assert stranger.get("/?key=a-guess").status == 403
        wrong = Browser(site, cookie=f"{site.cookie}=a-guess")
        assert wrong.get("/here").status == 401
        with pytest.raises(InvalidStatus) as closed:
            wrong.opens("/rpc")
        assert closed.value.response.status_code == 401

        browser = Browser(site)
        signed = browser.signs_in()

        assert signed.status == 303
        assert signed.headers["location"] == "/"
        assert "HttpOnly" in signed.headers["set-cookie"]
        assert "SameSite=Strict" in signed.headers["set-cookie"]
        here = browser.get("/here")
        assert here.status == 200
        assert here.headers["cache-control"] == "no-store"
        assert here.json() == {"here": str(project.resolve())}


def test_any_name_this_machine_is_reached_by_is_answered_but_only_with_the_key(
    project: Path,
) -> None:
    del project
    with served() as site:
        browser = Browser(site)
        browser.signs_in()

        # A page on another site that rebinds its own name to the loopback is handed that
        # name's cookies, never this one: it is a stranger, however it got here.
        assert Browser(site, host="evil.example").get("/here").status == 401
        # A port forwarded or proxied on to this one, from here, names what it likes.
        proxied = Browser(site, host="hmz.example", cookie=browser.cookie)
        assert proxied.get("/here").status == 200
        assert proxied.get("/").status == 200
        assert proxied.get("/here", Origin="http://hmz.example").status == 200
        # One that serves the page over HTTPS and hands on the `Host` it was asked is the
        # page's own too, a port left out being its scheme's.
        for came in (
            "https://hmz.example",
            "https://hmz.example:443",
            "https://HMZ.example",
            "http://hmz.example:80",
        ):
            assert proxied.get("/here", Origin=came).status == 200, came
        ported = Browser(site, host="hmz.example:8443", cookie=browser.cookie)
        assert ported.get("/here", Origin="https://hmz.example:8443").status == 200
        assert ported.get("/here", Origin="https://hmz.example").status == 403
        # Another site is not, whatever it is served over, nor one that says no origin.
        for came in (
            "https://evil.example",
            "https://hmz.example:8443",
            "https://hmz.example.evil.example",
            "https://evil.example@hmz.example",
            "https://hmz.example/",
            "ftp://hmz.example",
            "null",
            "",
        ):
            assert proxied.get("/here", Origin=came).status == 403, came
        # One that rewrites `Host` is not this server's own page to a browser that says
        # only where its page came from: nothing a proxy adds is believed.
        assert proxied.get("/here", Origin="http://public.example").status == 403
        forwarded = {"X-Forwarded-Host": "public.example", "X-Forwarded-Proto": "https"}
        assert (
            proxied.get("/here", Origin="https://public.example", **forwarded).status
            == 403
        )

        # Only this server's own page is admitted, as the browser says it.
        for came in ("same-site", "cross-site", "none"):
            assert browser.get("/here", **{"Sec-Fetch-Site": came}).status == 403
        assert browser.get("/here", Origin="http://127.0.0.1:3000").status == 403
        assert (
            browser.get("/here", Origin=f"https://127.0.0.1:{site.port}").status == 200
        )
        assert browser.get("/here", **{"Sec-Fetch-Site": "same-origin"}).status == 200
        with pytest.raises(InvalidStatus) as elsewhere:
            browser.opens(
                "/rpc", Origin="http://evil.example", **{"Sec-Fetch-Site": "cross-site"}
            )
        assert elsewhere.value.response.status_code == 403


def test_a_proxy_that_rewrites_host_is_admitted_only_for_the_origin_it_was_told(
    project: Path,
) -> None:
    del project
    with served(origin="https://Public.example") as site:
        browser = Browser(site)
        browser.signs_in()

        for came in ("https://public.example", "https://public.example:443"):
            assert browser.get("/here", Origin=came).status == 200, came
        # Its own page is still its own, and every other site still another.
        assert (
            browser.get("/here", Origin=f"http://127.0.0.1:{site.port}").status == 200
        )
        for came in (
            "http://public.example",
            "https://public.example:8443",
            "https://other.example",
            "null",
        ):
            assert browser.get("/here", Origin=came).status == 403, came
        # What the browser itself says is believed before any origin.
        said = {"Sec-Fetch-Site": "cross-site"}
        assert (
            browser.get("/here", Origin="https://public.example", **said).status == 403
        )
        # And the key is asked of it as of anybody.
        assert Browser(site).get("/here", Origin="https://public.example").status == 401


@pytest.mark.parametrize(
    "origin",
    ["public.example", "ftp://public.example", "https://public.example/x", "https://"],
)
def test_an_origin_that_is_not_one_is_refused_before_anything_listens(
    origin: str,
) -> None:
    assert not is_origin(origin)
    with pytest.raises(ValueError, match="is not an origin"), served(origin=origin):
        pass


@pytest.mark.parametrize(
    "argv",
    [
        ["--origin", "public.example"],
        # Each one given is read, though only the last is served.
        ["--origin", "public.example", "--origin", "https://example.org"],
    ],
)
def test_hmz_web_refuses_an_origin_that_is_not_one_as_a_usage_error(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    from hmz.web import run

    with pytest.raises(SystemExit) as refused:
        run(argv)

    assert refused.value.code == 2
    assert "public.example is not an origin" in capsys.readouterr().err


def _policy() -> str:
    """The Content-Security-Policy `protocol/web/openapi.yaml` serves a page with."""
    spec = yaml.safe_load(
        (Path(__file__).parents[2] / "protocol" / "web" / "openapi.yaml").read_text()
    )
    return spec["components"]["schemas"]["PagePolicy"]["const"]


def test_the_page_is_its_own_files_and_nothing_beside_them(project: Path) -> None:
    del project
    with served() as site:
        browser = Browser(site)

        # Served without the cookie.
        page = browser.get("/")
        assert page.status == 200
        assert page.headers["content-type"].startswith("text/html")
        assert page.headers["content-security-policy"] == _policy()
        assert page.headers["cache-control"] == "no-cache"
        for header, value in (
            ("x-content-type-options", "nosniff"),
            ("referrer-policy", "no-referrer"),
            ("x-frame-options", "DENY"),
        ):
            assert page.headers[header] == value
        script = browser.get("/hmz-sdk/client.js")
        assert script.headers["content-type"].startswith("text/javascript")
        assert (
            browser.get("/app.js", **{"If-None-Match": script.headers["etag"]}).status
            == 200
        )
        assert (
            browser.get(
                "/hmz-sdk/client.js", **{"If-None-Match": script.headers["etag"]}
            ).status
            == 304
        )

        # The language is set by a script of its own, before the page's: nothing is drawn in
        # another. The catalogs of every language are the page's files, JSON one a language,
        # which i18n.js fetches.
        scripts = re.findall(r'<script[^>]*src="([^"]+)"', page.body.decode())
        assert scripts.index("/lang.js") < scripts.index("/app.js")
        for path in ("/lang.js", "/i18n.js", "/views/settings/language.js"):
            script = browser.get(path)
            assert script.status == 200, path
            assert script.headers["content-type"].startswith("text/javascript"), path
            assert script.headers["cache-control"] == "no-cache", path
        for path in ("/i18n/en.json", "/i18n/zh-Hans.json", "/i18n/zh-Hant.json"):
            catalog = browser.get(path)
            assert catalog.status == 200, path
            assert catalog.headers["content-type"].startswith("application/json"), path
            assert catalog.headers["cache-control"] == "no-cache", path
            assert json.loads(catalog.body)["Cancel"], path

        for nothing in (
            "/../pyproject.toml",
            "/site.py",
            "/api/held",
            "/app.JS",
            "/.hidden.js",
        ):
            missing = browser.get(nothing)
            assert missing.status == 404, nothing
            assert missing.json() == {"error": "There is nothing here by that name."}
            assert missing.headers["content-type"] == "application/json; charset=utf-8"
        assert browser.get("/" + "a" * 200 + ".js").status == 404

        written_ = browser.asks("POST", "/", b"{}")
        assert written_.status == 405
        assert written_.json() == {"error": "Only the page's own files are here."}
        assert browser.asks("HEAD", "/app.js").status == 405
        # The cookie is asked before the method, of what only a browser let in is answered.
        assert browser.asks("POST", "/here").status == 401
        browser.signs_in()
        assert browser.asks("POST", "/here").status == 405
        for headers in ({}, {"Upgrade": "websocket", "Connection": "Upgrade"}):
            plain = browser.get("/rpc", **headers)
            assert plain.status == 400
            assert plain.json() == {"error": "Open this as a WebSocket."}


def test_the_editor_and_the_terminal_are_served_as_the_pages_own_files(
    project: Path,
) -> None:
    del project
    with served() as site:
        browser = Browser(site)

        for path, kind in (
            ("/vendor/codemirror.js", "text/javascript"),
            ("/vendor/xterm.js", "text/javascript"),
            ("/vendor/xterm_css.css", "text/css"),
        ):
            got = browser.get(path)
            assert got.status == 200, path
            assert got.headers["content-type"].startswith(kind), path
            assert got.headers["cache-control"] == "no-cache", path
            # Only a page is held to the policy; what it loads is held by the page's.
            assert "content-security-policy" not in got.headers, path
            # Each carries the licences of what was bundled into it.
            assert got.body.startswith(b"/*! Third-party code"), path
            assert b"MIT" in got.body[:20_000], path
            again = browser.get(path, **{"If-None-Match": got.headers["etag"]})
            assert again.status == 304, path

        # What builds them is not the page's.
        for nothing in ("/vendor/package.json", "/vendor/codemirror.mjs"):
            assert browser.get(nothing).status == 404, nothing

        # The editor's and the terminal's own scripts style what they draw, and nothing but the
        # page's own files is ever run.
        served_policy = browser.get("/").headers["content-security-policy"]
        policy = {
            name: value
            for name, _, value in (
                part.strip().partition(" ") for part in served_policy.split(";")
            )
        }
        assert policy["style-src"] == "'self' 'unsafe-inline'"
        assert policy["script-src"] == "'self'"
        # The page reaches nothing but its own server: `/rpc` and `/dial`.
        assert policy["connect-src"] == "'self'"


def test_a_picture_of_the_page_is_served_as_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz.web import site as files

    static = tmp_path / "static"
    (static / "ai-chan").mkdir(parents=True)
    (static / "ai-chan" / "avatar.webp").write_bytes(b"RIFF\x04\x00\x00\x00WEBP")

    # The page's own files alone are looked for in `static`.
    monkeypatch.setattr(files, "static", lambda: static)
    with served() as site:
        avatar = Browser(site).get("/ai-chan/avatar.webp")
        assert avatar.status == 200
        assert avatar.headers["content-type"] == "image/webp"
        assert avatar.body == b"RIFF\x04\x00\x00\x00WEBP"


def test_a_face_is_framed_by_the_page_alone_and_reaches_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz.web import site as files

    real = files.static()
    static = tmp_path / "static"
    (static / "faces").mkdir(parents=True)
    (static / "vendor").mkdir()
    for name in ("index.html", "app.js"):
        (static / name).write_bytes((real / name).read_bytes())
    (static / "faces" / "frame.html").write_bytes(
        (real / "faces" / "frame.html").read_bytes()
    )
    (static / "vendor" / "markdown.js").write_text("export {}\n")

    monkeypatch.setattr(files, "static", lambda: static)
    with served() as site:
        browser = Browser(site)

        # The page may frame its own files, and is framed by nothing.
        page = browser.get("/")
        assert "frame-src 'self'" in page.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
        assert page.headers["x-frame-options"] == "DENY"

        # The face's document: its own policy, framed by the page's origin alone.
        frame = browser.get("/faces/frame.html")
        assert frame.status == 200
        assert frame.headers["content-security-policy"] == (
            "default-src 'none'; script-src 'unsafe-inline' 'self'; "
            "style-src 'unsafe-inline' 'self'; img-src data: blob:; font-src data:; "
            "connect-src 'none'; frame-ancestors 'self'"
        )
        assert frame.headers["x-frame-options"] == "SAMEORIGIN"
        assert "access-control-allow-origin" not in frame.headers
        # Said in the file too, for a server that gives every page one policy.
        assert b"connect-src 'none'" in frame.body

        # A library a face imports from its opaque origin is shared with that origin alone;
        # nothing else is.
        library = browser.get("/vendor/markdown.js", Origin="null")
        assert library.headers["access-control-allow-origin"] == "null"
        elsewhere = browser.get("/vendor/markdown.js", Origin="https://example.com")
        assert "access-control-allow-origin" not in elsewhere.headers
        script = browser.get("/app.js", Origin="null")
        assert "access-control-allow-origin" not in script.headers
        assert script.headers["x-frame-options"] == "DENY"

        # A browser that has the library from the page asks a face's copy of it conditionally:
        # told it has it, it is told the face may read it too, and nothing else is.
        had = {"If-None-Match": library.headers["etag"]}
        kept = browser.get("/vendor/markdown.js", Origin="null", **had)
        assert kept.status == 304
        assert kept.headers["access-control-allow-origin"] == "null"
        elsewhere = browser.get(
            "/vendor/markdown.js", Origin="https://example.com", **had
        )
        assert elsewhere.status == 304
        assert "access-control-allow-origin" not in elsewhere.headers
        script = browser.get(
            "/app.js", Origin="null", **{"If-None-Match": script.headers["etag"]}
        )
        assert script.status == 304
        assert "access-control-allow-origin" not in script.headers


def test_the_client_of_the_daemons_is_served_as_it_is_to_the_page_alone(
    project: Path,
) -> None:
    """REQ-SDKJS-008: each module as the package has it, and none a flow's face may import."""
    del project
    package = ROOT / "packages/hmz-sdk-javascript/src"
    modules = sorted(package.rglob("*.js"))
    assert package / "index.js" in modules
    with served() as site:
        browser = Browser(site)
        for module in modules:
            path = f"/hmz-sdk/{module.relative_to(package).as_posix()}"
            script = browser.get(path)
            assert script.status == 200, path
            assert script.headers["content-type"].startswith("text/javascript"), path
            assert script.body == module.read_bytes(), path
            # A face asks from an opaque origin, and a browser refuses a module it is
            # answered without this header.
            for asked in ({}, {"If-None-Match": script.headers["etag"]}):
                face = browser.get(path, Origin="null", **asked)
                assert face.status == (304 if asked else 200), path
                assert "access-control-allow-origin" not in face.headers, path


def test_what_another_site_left_in_the_cookie_jar_is_not_this_ones_business(
    project: Path,
) -> None:
    del project
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        browser.cookie = f"$Version=1; theirs=a b; {browser.cookie}"

        assert browser.get("/here").status == 200


@pytest.mark.skipif(not socket.has_ipv6, reason="no IPv6 here")
def test_both_loopbacks_are_answered_on_one_port(project: Path) -> None:
    del project
    try:
        with socket.create_server(("::1", 0), family=socket.AF_INET6):
            pass
    except OSError:
        pytest.skip("no IPv6 loopback here")
    with served() as site:
        browser = Browser(site)
        browser.signs_in()

        there = Browser(
            site, host=f"[::1]:{site.port}", cookie=browser.cookie, at="::1"
        )
        assert there.get("/here").status == 200
        assert Browser(site, at="::1").get("/here").status == 401


def test_the_page_speaks_to_this_machines_daemon_over_rpc(project: Path) -> None:
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        with browser.session() as page:
            assert page.said["device"] == "local"
            listed = page.call("workspaces.list", here=str(project))
            assert str(project.resolve()) in str(listed)

            sub = page.call("epic.attach", workspace=str(project), figures=True)["sub"]
            page.until(
                lambda method, said: (
                    method == "epic.event"
                    and said["sub"] == sub
                    and said["message"]["type"] == "live"
                ),
                "live",
            )
            started = page.call(
                "epic.start",
                sub=sub,
                flow="./waits",
                task="t",
                budget={"cost": 1},
                idem="a",
            )
            assert started["run"] == 1
            page.until(
                lambda method, said: (
                    method == "epic.event"
                    and said["message"]["type"] == "started"
                    and said["message"]["task"] == "t"
                ),
                "the epic started",
            )
            running = page.call("hosts.running")["running"]
            assert [(one["workspace"], one["task"]) for one in running] == [
                (str(project.resolve()), "t")
            ]
            page.call("epic.stop", sub=sub, idem="b")
            page.until(
                lambda method, said: (
                    method == "epic.event" and said["message"]["type"] == "ended"
                ),
                "the epic ended",
            )
            page.call("hosts.stop", workspace=str(project))


class Leaving:
    """A daemon on its way out: found by whoever looks, it goes as the page's session reaches it.

    What an idle daemon does (REQ-DAEMON-027) in the moment between its last look for a client
    and its socket closing, held open for as long as the page takes to come.

    Attributes:
      heard: What the page had said by then.
    """

    def __init__(self, leaves: str) -> None:
        self._leaves = leaves
        self._at = controller(dial=False).socket
        self._at.unlink(missing_ok=True)
        self._listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._listening.bind(str(self._at))
        self._listening.listen()
        self.heard = b""
        self.gone = threading.Event()
        threading.Thread(target=self._goes, daemon=True, name="leaving").start()

    def _goes(self) -> None:
        # One that connects and lets go only looks whether a daemon runs.
        while True:
            one, _ = self._listening.accept()
            one.settimeout(0.5)
            try:
                looking = not one.recv(1, socket.MSG_PEEK)
            except TimeoutError:
                looking = False
            if not looking:
                break
            one.close()
        one.settimeout(PATIENCE)
        if self._leaves == "having read":
            self.heard = one.recv(1 << 16)
        self._at.unlink()
        self._listening.close()
        # What it never read is dropped with it, which resets the connection.
        one.close()
        self.gone.set()


@pytest.mark.parametrize("leaves", ["having read", "unread"])
def test_a_daemon_that_goes_as_the_page_reaches_it_is_started_again(
    project: Path, leaves: str
) -> None:
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        # The daemon the interface started, idle since, goes by itself: another is in its place.
        ending = time.monotonic() + PATIENCE
        while controller(dial=False).running:
            assert time.monotonic() < ending, "the daemon never went"
            time.sleep(0.05)
        leaving = Leaving(leaves)

        with browser.session() as page:
            assert leaving.gone.is_set()
            assert page.said["device"] == "local"
            listed = page.call("workspaces.list", here=str(project))
            assert str(project.resolve()) in str(listed)
        assert (b"session.hello" in leaving.heard) == (leaves == "having read")


def test_a_text_message_on_rpc_closes_it(project: Path) -> None:
    del project
    with served() as site:
        browser = Browser(site)
        browser.signs_in()
        socket_ = browser.opens("/rpc")
        socket_.send("hello")
        with pytest.raises(ConnectionClosed):
            socket_.recv(timeout=PATIENCE)


def test_the_port_listened_on_is_kept_and_listened_on_again(project: Path) -> None:
    del project
    assert kept_port() == 0
    directories().state.mkdir(parents=True, exist_ok=True)
    (directories().state / "web-port").write_text("70000")
    assert kept_port() == 0

    said: list[str] = []

    def serves() -> None:
        stopping = threading.Event()

        def shown(address: str) -> None:
            said.append(address)
            # Told to stop as the address is said, before serving begins: serving ends as it
            # begins, and so does the call.
            stopping.set()

        serve(shown=shown, stopping=stopping)

    serves()
    port = kept_port()
    assert port > 0
    assert said == [said[0]]
    assert f":{port}/?key=" in said[0]
    assert (directories().state / "web-port").read_text() == str(port)
    written_at = (directories().state / "web-port").stat().st_mtime_ns

    serves()
    assert f":{port}/?key=" in said[1]
    assert (directories().state / "web-port").stat().st_mtime_ns == written_at

    # The port kept taken, any free one is listened on.
    with socket.create_server(("127.0.0.1", port)):
        serves()
    assert f":{port}/?key=" not in said[2]
    assert kept_port() != port


def test_a_page_it_cannot_remove_does_not_keep_it_serving(project: Path) -> None:
    del project
    stopping = threading.Event()
    pages: list[Path] = []
    ended: list[OSError | None] = []

    def opened(uri: str) -> None:
        # The page made a directory by the same name, which no unlink removes.
        page = Path(urllib.parse.unquote(urllib.parse.urlsplit(uri).path))
        page.unlink()
        page.mkdir()
        pages.append(page)
        stopping.set()

    def serves() -> None:
        try:
            serve(shown=lambda _: None, opened=opened, stopping=stopping)
        except OSError as why:
            ended.append(why)
        else:
            ended.append(None)

    # Served off this thread, so that one that never stops fails the test rather than
    # holding it.
    serving = threading.Thread(target=serves, daemon=True, name="hmz-web-test")
    serving.start()
    serving.join(PATIENCE)
    assert ended, "still serving"
    # Stopped all the same, and why the page is left said as the way out.
    assert isinstance(ended[0], OSError)
    assert ended[0].filename == str(pages[0])
    pages[0].rmdir()


def test_explicit_host_binding_and_loopback_enforcement(project: Path) -> None:
    del project
    with served(host="127.0.0.1") as site:
        assert site.loopback_only is True
        assert site.address.startswith(f"http://127.0.0.1:{site.port}/?key=")
        browser = Browser(site)
        browser.signs_in()
        assert browser.get("/here").status == 200

    with served(host="0.0.0.0") as site:  # noqa: S104
        assert site.loopback_only is False
        assert site.address.startswith(f"http://0.0.0.0:{site.port}/?key=")
        # Key cookie and origin checks still apply on non-loopback bindings.
        stranger = Browser(site)
        assert stranger.get("/here").status == 401
        browser = Browser(site)
        browser.signs_in()
        assert browser.get("/here").status == 200
        assert browser.get("/here", Origin="https://evil.example").status == 403
        assert browser.get("/here", **{"Sec-Fetch-Site": "cross-site"}).status == 403


@pytest.mark.skipif(not socket.has_ipv6, reason="no IPv6 here")
def test_explicit_ipv6_loopback_host_formats_bracketed_address(project: Path) -> None:
    del project
    try:
        with socket.create_server(("::1", 0), family=socket.AF_INET6):
            pass
    except OSError:
        pytest.skip("no IPv6 loopback here")
    with served(host="::1") as site:
        assert site.loopback_only is True
        assert site.address.startswith(f"http://[::1]:{site.port}/?key=")
        browser = Browser(site, host=f"[::1]:{site.port}", at="::1")
        browser.signs_in()
        assert browser.get("/here").status == 200


def test_allow_host_restricts_host_header_and_admits_matching_origins(
    project: Path,
) -> None:
    del project
    with served(
        allow_hosts=("HMZ.example", "proxy.example:8443", "[::1]:9443")
    ) as site:
        # Unlisted Host headers are refused with 403 before sign-in or file serving.
        disallowed = Browser(site, host="evil.example")
        refused = disallowed.get("/")
        assert refused.status == 403
        assert refused.json() == {
            "error": "This Host header is not allowed by hmz-web."
        }
        assert Browser(site).get("/").status == 403
        assert Browser(site, host="proxy.example").get("/").status == 403
        assert Browser(site, host="proxy.example:9000").get("/").status == 403

        # Host-only entry matches with or without port, case-insensitively.
        allowed = Browser(site, host="hmz.example")
        assert allowed.get("/").status == 200
        allowed.signs_in()
        assert allowed.get("/here").status == 200
        assert (
            Browser(site, host="hmz.example:8443", cookie=allowed.cookie)
            .get("/here")
            .status
            == 200
        )

        # Host:port entry matches only that exact port.
        ported = Browser(site, host="proxy.example:8443", cookie=allowed.cookie)
        assert ported.get("/here").status == 200
        assert ported.get("/here", Origin="https://proxy.example:8443").status == 200
        assert ported.get("/here", Origin="https://hmz.example").status == 200
        assert ported.get("/here", Origin="https://evil.example").status == 403
        assert ported.get("/here", **{"Sec-Fetch-Site": "cross-site"}).status == 403

        # IPv6 bracketed entry matches too.
        v6 = Browser(site, host="[::1]:9443", cookie=allowed.cookie)
        assert v6.get("/here").status == 200
        assert v6.get("/here", Origin="https://[::1]:9443").status == 200

        # Cookie is still required even when Host is allowed.
        assert Browser(site, host="hmz.example").get("/here").status == 401


@pytest.mark.parametrize("bad_host", ["not-an-ip", "http://127.0.0.1", "127.0.0.1:80"])
def test_invalid_host_is_refused_before_listening(bad_host: str) -> None:
    assert not is_host(bad_host)
    with (
        pytest.raises(ValueError, match="is not a listen address"),
        served(host=bad_host),
    ):
        pass


@pytest.mark.parametrize(
    "bad_allow", ["https://hmz.example", "hmz.example/path", "hmz.example:0", "::1"]
)
def test_invalid_allow_host_is_refused_before_listening(bad_allow: str) -> None:
    assert not is_allowed_host(bad_allow)
    with (
        pytest.raises(ValueError, match="is not a host"),
        served(allow_hosts=(bad_allow,)),
    ):
        pass


def test_security_warning_is_printed_only_for_non_default_exposure(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    del project

    def run_once(
        *, host: str = "", origin: str = "", allow_hosts: tuple[str, ...] = ()
    ) -> str:
        stopping = threading.Event()
        serve(
            stopping=stopping,
            port=0,
            host=host,
            origin=origin,
            allow_hosts=allow_hosts,
            shown=lambda _: stopping.set(),
        )
        return capsys.readouterr().err

    # Default loopback and explicit loopback hosts emit no warning.
    assert run_once() == ""
    assert run_once(host="127.0.0.1") == ""
    assert run_once(host="localhost") == ""

    # Non-loopback --host, --allow-host, and --origin each emit an unmistakable warning.
    warn_host = run_once(host="0.0.0.0")  # noqa: S104
    assert "WARNING:" in warn_host
    assert "--host 0.0.0.0" in warn_host
    assert "your responsibility" in warn_host

    warn_allow = run_once(allow_hosts=("hmz.example",))
    assert "WARNING:" in warn_allow
    assert "--allow-host" in warn_allow
    assert "your responsibility" in warn_allow

    warn_origin = run_once(origin="https://hmz.example")
    assert "WARNING:" in warn_origin
    assert "--origin" in warn_origin
    assert "your responsibility" in warn_origin
