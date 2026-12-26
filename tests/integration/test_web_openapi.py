"""The page's server answers as `protocol/web/openapi.yaml` states, asked over HTTP as it is.

Each answer is held to what the contract declares of its path: its status, its headers, its
media type and its body. The rest is who is let in, and in which order that is asked.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import os
import re
import socket
import urllib.parse
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import jsonschema
import pytest
import yaml
from websockets.exceptions import InvalidStatus

import hmz.web
from tests.support.doubles_web import PATIENCE, Answer, Browser, served

if TYPE_CHECKING:
    from collections.abc import Iterator

    from hmz.web.site import Site

CONTRACT = Path(__file__).resolve().parents[2] / "protocol/web/openapi.yaml"

#: Headers of HTTP itself, which every answer may carry and the contract says nothing of.
HTTP = frozenset({"date", "server", "content-length", "content-type", "connection"})

NOT_LOOPBACK = "Open the address hmz web printed, on the machine it runs on."
NOT_ALLOWED = "This Host header is not allowed by hmz web."
NOT_ADMITTED = "Open the address hmz web printed to let this browser in."
NOT_THE_KEY = "That key is not this server's: open the address hmz web printed."

#: What only a browser that was let in is given.
PROTECTED = ("/here", "/rpc", "/dial?route=local", f"/artifacts/one/{'0' * 64}")

#: As the page's own script asks.
SAME = {"Sec-Fetch-Site": "same-origin"}


@cache
def _document() -> dict[str, Any]:
    def whole(one: Any) -> Any:
        if isinstance(one, list):
            return [whole(each) for each in cast("list[Any]", one)]
        if not isinstance(one, dict):
            return one
        said = cast("dict[str, Any]", one)
        if isinstance(said.get("$ref"), str):
            found: Any = read
            for part in said["$ref"].removeprefix("#/").split("/"):
                found = found[part]
            return whole(found)
        return {key: whole(each) for key, each in said.items()}

    read = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    return cast("dict[str, Any]", whole(read))


def _policy(name: str) -> str:
    return _document()["components"]["schemas"][name]["const"]


def _operation(path: str) -> dict[str, Any]:
    """What the contract declares of the path a request names."""
    paths = _document()["paths"]
    plain = path.partition("?")[0]
    if plain.startswith("/artifacts/"):
        plain = "/artifacts/{name}/{digest}"
    return paths.get(plain, paths["/{path}"])["get"]


def _held(path: str, answer: Answer) -> None:
    """Fails where an answer is not one the contract declares of its path."""
    declared = _operation(path)["responses"]
    said = declared.get(str(answer.status), declared["default"])
    if str(answer.status) not in declared:
        assert answer.status in (403, 405, 500), f"{path}: {answer.status}"
    headers = {name.lower(): one for name, one in said["headers"].items()}
    for name, one in headers.items():
        if one.get("required"):
            assert name in answer.headers, f"{path}: {answer.status} without {name}"
        if name in answer.headers and "schema" in one:
            jsonschema.validate(answer.headers[name], one["schema"])
    more = answer.headers.keys() - headers.keys() - HTTP
    assert not more, f"{path}: {answer.status} with {sorted(more)}"
    content = said.get("content")
    if content is None:
        assert answer.body == b""
        return
    kinds = {one.partition(";")[0]: one for one in content}
    kind = answer.headers["content-type"]
    assert kind.partition(";")[0] in kinds, f"{path}: {kind}"
    if kind.startswith("application/json") and answer.status != 200:
        assert kind in content
        jsonschema.validate(answer.json(), content[kind]["schema"])


@pytest.fixture
def site() -> Iterator[Site]:
    with served() as up:
        yield up


def _key(site: Site) -> str:
    query = urllib.parse.urlsplit(site.address).query
    return urllib.parse.parse_qs(query)["key"][0]


def _elsewhere() -> str:
    """An address of this machine that is no loopback one."""
    with contextlib.suppress(OSError), socket.socket(type=socket.SOCK_DGRAM) as asks:
        # Nothing is sent: it is only asked which address would be.
        asks.connect(("192.0.2.1", 9))
        found = asks.getsockname()[0]
        if not found.startswith("127."):
            return found
    why = "this machine has no address but its loopback ones"
    # Where every change is checked it has one, and nothing is to pass for want of it.
    if os.environ.get("CI"):
        pytest.fail(why)
    pytest.skip(why)


def _from(source: str, site: Site, path: str, host: str = "") -> Answer:
    asked = http.client.HTTPConnection(
        "127.0.0.1", site.port, timeout=PATIENCE, source_address=(source, 0)
    )
    with contextlib.closing(asked):
        asked.request("GET", path, headers={"Host": host} if host else {})
        said = asked.getresponse()
        headers = {name.lower(): one for name, one in said.getheaders()}
        return Answer(said.status, headers, said.read())


# ---------------------------------------------------------------------------- who is let in


def test_req_web_001_a_client_that_is_not_on_loopback_is_refused(site: Site) -> None:
    """REQ-WEB-001."""
    source = _elsewhere()
    for path in ("/", f"/?key={_key(site)}", "/index.html", *PROTECTED):
        answer = _from(source, site, path)
        assert (answer.status, answer.json()) == (403, {"error": NOT_LOOPBACK}), path
        assert "set-cookie" not in answer.headers
        _held(path, answer)
    assert _from("127.0.0.1", site, "/").status == 200


def test_req_web_002_a_host_not_allowed_is_refused_before_all_that_follows() -> None:
    """REQ-WEB-002."""
    with served(allow_hosts=["example.internal"]) as site:
        good = Browser(site, host="example.internal")
        assert good.signs_in().status == 303
        assert good.get("/here", **SAME).status == 200
        for evil in (
            "evil.invalid",
            f"evil.invalid:{site.port}",
            f"127.0.0.1:{site.port}",
            "example.internal.evil.invalid",
            "sub.example.internal",
            "",
        ):
            other = Browser(site, host=evil or " ", cookie=good.cookie)
            for path in ("/", f"/?key={_key(site)}", "/index.html", *PROTECTED):
                answer = other.get(path, **SAME)
                assert (answer.status, answer.json()) == (403, {"error": NOT_ALLOWED})
                assert "set-cookie" not in answer.headers
                _held(path, answer)


def test_req_web_003_a_key_of_32_random_bytes_is_asked_for_at_each_start() -> None:
    """REQ-WEB-003."""
    keys: set[str] = set()
    cookie = ""
    for _ in range(3):
        with served() as site:
            key = _key(site)
            assert re.fullmatch(r"[A-Za-z0-9_-]{43}", key)
            assert len(base64.urlsafe_b64decode(key + "=")) == 32
            keys.add(key)
            port = site.port
            stale = f"hmz-{port}={cookie.partition('=')[2]}" if cookie else ""
            for held in ("", stale, f"hmz-{port}={key[:-1]}", f"hmz-{port + 1}={key}"):
                stranger = Browser(site, cookie=held)
                for path in PROTECTED:
                    answer = stranger.get(path, **SAME)
                    assert (answer.status, answer.json()) == (
                        401,
                        {"error": NOT_ADMITTED},
                    ), (path, held)
                    _held(path, answer)
                for path in PROTECTED[1:3]:
                    with pytest.raises(InvalidStatus) as refused:
                        stranger.opens(path)
                    assert refused.value.response.status_code == 401
            for wrong in ("", key[:-1], key + "A", key.swapcase()):
                answer = Browser(site).get(f"/?key={wrong}")
                assert (answer.status, answer.json()) == (403, {"error": NOT_THE_KEY})
                assert "set-cookie" not in answer.headers
            browser = Browser(site)
            _held("/", browser.signs_in())
            assert browser.cookie == f"hmz-{port}={key}"
            cookie = browser.cookie
            here = browser.get("/here", **SAME)
            assert here.json() == {"here": str(Path.cwd())}
            _held("/here", here)
            # Let in, and still not from the page of another site.
            for cross in ("cross-site", "same-site", "none"):
                answer = browser.get("/here", **{"Sec-Fetch-Site": cross})
                assert answer.status == 403
                _held("/here", answer)
    assert len(keys) == 3


def test_inv_web_002_the_checks_are_made_in_their_order() -> None:
    """INV-WEB-002: where several would refuse a request, the first of them does."""
    with served(allow_hosts=["example.internal"]) as site:
        for path in ("/", f"/?key={_key(site)}", "/?key=wrong", *PROTECTED, "/nothing"):
            wrong = Browser(site, host="evil.invalid").get(path)
            assert wrong.json() == {"error": NOT_ALLOWED}, path
        named = Browser(site, host="example.internal")
        for path in PROTECTED:
            assert named.asks("POST", path).status == 401
        assert named.asks("POST", "/?key=wrong").status == 405
        assert named.get("/?key=wrong").json() == {"error": NOT_THE_KEY}
        named.signs_in()
        for path in PROTECTED:
            assert named.asks("POST", path, headers=SAME).status == 405
        for path in PROTECTED[1:3]:
            answer = named.get(path, **SAME)
            assert answer.status == 400
            _held(path, answer)


def test_inv_web_002_who_is_not_on_loopback_is_refused_before_all_else() -> None:
    """INV-WEB-002."""
    source = _elsewhere()
    with served(allow_hosts=["example.internal"]) as site:
        for path in ("/", *PROTECTED):
            for host in ("evil.invalid", "example.internal"):
                assert _from(source, site, path, host).json() == {"error": NOT_LOOPBACK}


# ------------------------------------------------------------------------- what is answered


def test_req_web_004_every_page_states_its_policy(site: Site) -> None:
    """REQ-WEB-004."""
    static = Path(str(hmz.web.__file__)).parent / "static"
    pages = [one.relative_to(static).as_posix() for one in static.rglob("*.html")]
    assert "index.html" in pages
    browser = Browser(site)
    for page in ("", *pages):
        answer = browser.get(f"/{page}")
        assert answer.status == 200
        frame = page == "faces/frame.html"
        wanted = _policy("FacePolicy" if frame else "PagePolicy")
        assert answer.headers["content-security-policy"] == wanted, page
        _held(f"/{page}", answer)


@pytest.mark.parametrize(
    "method", ["HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "QUERY"]
)
def test_inv_web_001_nothing_but_get_is_served(site: Site, method: str) -> None:
    """INV-WEB-001: any other method is refused 405 on any path, once let in."""
    browser = Browser(site)
    browser.signs_in()
    for path in ("/", "/index.html", "/nothing.js", *PROTECTED):
        answer = browser.asks(method, path, headers=SAME)
        assert answer.status == 405, path
        if method != "HEAD":
            _held(path, answer)


@pytest.mark.parametrize("path", ["/rpc", "/dial?route=nothing"])
def test_inv_web_001_a_handshake_is_answered_as_declared(site: Site, path: str) -> None:
    """INV-WEB-001: the 101 that opens a WebSocket, and nothing of it but what is stated."""
    browser = Browser(site)
    browser.signs_in()
    key = base64.b64encode(bytes(16)).decode()
    asks = {"Connection": "Upgrade", "Upgrade": "websocket", "Sec-WebSocket-Key": key}
    answer = browser.get(path, **asks, **SAME, **{"Sec-WebSocket-Version": "13"})
    assert answer.status == 101
    _held(path, answer)


def test_inv_web_001_every_answer_is_one_the_contract_declares(site: Site) -> None:
    """INV-WEB-001: whatever is asked for, among it what is no file of the page's."""
    browser = Browser(site)
    static = Path(str(hmz.web.__file__)).parent / "static"
    for one in static.rglob("*"):
        path = f"/{one.relative_to(static).as_posix()}"
        if not one.is_file() or not re.fullmatch(r"/([\w-]+/)*[\w-]+\.[a-z0-9]+", path):
            continue
        answer = browser.get(path, Origin="null")
        assert answer.status == 200, path
        # What is read is the file, byte for byte, and marked for the faces' frame alone.
        digest = hashlib.sha256(answer.body).digest()
        assert digest == hashlib.sha256(one.read_bytes()).digest()
        shared = path.startswith("/vendor/")
        assert ("access-control-allow-origin" in answer.headers) == shared, path
        assert "access-control-allow-origin" not in browser.get(path).headers
        _held(path, answer)
        again = browser.get(path, **{"If-None-Match": answer.headers["etag"]})
        assert (again.status, again.body) == (304, b"")
        _held(path, again)
    for path in (
        "/nothing.js",
        "/nothing",
        "/../site.py",
        "/%2e%2e/site.py",
        "/index.html/",
        "/vendor//index.html",
        "/vendor",
        "/" + "a" * 300 + ".js",
        "/.hidden.js",
        "/INDEX.HTML",
    ):
        answer = browser.get(path)
        assert answer.status == 404, path
        assert answer.json() == {"error": "There is nothing here by that name."}
        _held("/{path}", answer)
