"""Whose key, organization and sign-in a turn of `LiteLLMAgent` is sent with.

litellm itself makes the call; no request leaves this machine.
"""

from __future__ import annotations

import enum
import json
import os
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Self

import pytest

from hmz.coganchor.agents import Failed
from hmz.harnessdrivers.builtin.litellm import litellm_agent
from hmz.harnessdrivers.builtin.litellm.litellm_agent import (
    LiteLLMAgent,
    LiteLLMAgentConfig,
)
from tests.support.litellm_calls import KEY, agent, refusing

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    import httpx

#: What every credential of somebody else's in the environment has in it.
OTHER = "of-somebody-else"


@pytest.fixture(autouse=True)
def sent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[httpx.Request]:
    """Each request a turn sent, with two AWS profiles there, of which `mine` is one."""
    keys = {"mine": "MINEKEY", "default": "DEFAULTKEY"}
    (tmp_path / "aws").write_text(
        "".join(
            f"[{name}]\naws_access_key_id = {key}\naws_secret_access_key = fake\n"
            for name, key in keys.items()
        )
    )
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "aws"))
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("ANTHROPIC_AWS_WORKSPACE_ID", "fake")
    return refusing(monkeypatch)


def _takes(held: LiteLLMAgent) -> str:
    """Takes a turn, which no provider here answers, and says what it failed with."""
    with pytest.raises(Failed) as failed:
        held.new()("hello")
    return str(failed.value)


def _alone(model: str) -> LiteLLMAgent:
    """An agent under no account."""
    return LiteLLMAgent(LiteLLMAgentConfig(model=model, effort=""))


def _said(sent: list[httpx.Request]) -> str:
    """All that the requests say, wherever they say it."""
    return str(
        [(one.url, one.headers.multi_items(), one.content.decode()) for one in sent]
    )


# ------------------------------------------------------------------------------ Amazon's


RUNTIME = ("converse/anthropic.claude-x", "invoke/anthropic.claude-3-x")
MANTLE = ("mantle/anthropic.claude-x", "mantle/openai.gpt-oss-120b")
PLATFORM = "claude_platform/claude-sonnet-4-5"
#: What litellm calls through OpenAI's Responses API: by its spelling, and by its catalogue.
RESPONSES = ("responses/us.openai.gpt-5.5", "bedrock_mantle/openai.gpt-5.5")
CORE = "agentcore/arn:aws:bedrock-agentcore:us-west-2:123456789012:runtime/x"


@pytest.mark.parametrize(
    "model",
    [*RUNTIME, "us.openai.gpt-5.5", "responses/amazon.nova-pro-v1:0", *MANTLE, CORE],
)
def test_an_account_signs_as_its_own_aws_profile(
    monkeypatch: pytest.MonkeyPatch, sent: list[httpx.Request], model: str
) -> None:
    """REQ-HRNDRV-041: a token for Bedrock exported; a model of Bedrock Mantle.

    REQ-HRNDRV-042: a key of another route.
    """
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", f"token-{OTHER}")
    monkeypatch.setenv("ANTHROPIC_AWS_API_KEY", f"key-{OTHER}")

    _takes(agent(monkeypatch, "bedrock", model))

    assert sent
    for one in sent:
        assert one.headers["authorization"].startswith(
            "AWS4-HMAC-SHA256 Credential=MINEKEY/"
        )
    assert OTHER not in _said(sent)


def test_no_account_sends_the_token_exported_for_bedrock(
    monkeypatch: pytest.MonkeyPatch, sent: list[httpx.Request]
) -> None:
    """REQ-HRNDRV-041: no account."""
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", f"token-{OTHER}")
    monkeypatch.setenv("AWS_REGION_NAME", "eu-west-1")

    _takes(_alone(f"bedrock/{RUNTIME[0]}"))

    (one,) = sent
    assert one.headers["authorization"] == f"Bearer token-{OTHER}"


@pytest.mark.parametrize(
    ("variable", "model"),
    [
        ("ANTHROPIC_AWS_API_KEY", PLATFORM),
        *(("AWS_BEARER_TOKEN_BEDROCK", model) for model in (PLATFORM, *RESPONSES)),
        *(
            ("AWS_ROLE_NAME", model)
            for model in (
                *RUNTIME,
                *MANTLE,
                *RESPONSES,
                PLATFORM,
                CORE,
                "agent/AAAAAAAAAA/BBBB",
            )
        ),
    ],
)
def test_an_account_is_refused_where_a_variable_comes_before_its_profile(
    monkeypatch: pytest.MonkeyPatch,
    sent: list[httpx.Request],
    variable: str,
    model: str,
) -> None:
    """REQ-HRNDRV-042: a key for the Claude platform exported; a role exported.

    REQ-HRNDRV-041: a token for Bedrock exported, where litellm puts it first.
    """
    said = f"arn:aws:iam::123456789012:role/{OTHER}"
    monkeypatch.setenv(variable, said)

    why = _takes(agent(monkeypatch, "bedrock", model))

    assert variable in why
    assert OTHER not in why
    assert sent == []


@pytest.mark.parametrize(
    ("variable", "model"),
    [
        ("ANTHROPIC_AWS_API_KEY", PLATFORM),
        *(("AWS_BEARER_TOKEN_BEDROCK", model) for model in (PLATFORM, *RESPONSES)),
    ],
)
def test_a_variable_that_is_empty_refuses_nothing(
    monkeypatch: pytest.MonkeyPatch,
    sent: list[httpx.Request],
    variable: str,
    model: str,
) -> None:
    monkeypatch.setenv(variable, "")

    _takes(agent(monkeypatch, "bedrock", model))

    (one,) = sent
    assert "Credential=MINEKEY/" in one.headers["authorization"]


CONTAINER = (
    "AWS_CONTAINER_CREDENTIALS_FULL_URI",
    "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
)

_ASSUMED = """<AssumeRoleResponse><AssumeRoleResult><Credentials>
<AccessKeyId>ROLEKEY</AccessKeyId><SecretAccessKey>fake</SecretAccessKey>
<SessionToken>fake</SessionToken><Expiration>2099-01-01T00:00:00Z</Expiration>
</Credentials></AssumeRoleResult></AssumeRoleResponse>"""


def _profile(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, said: str) -> None:
    """Has the profile `mine` hold a region and what is said, and nothing else sign in."""
    (tmp_path / "aws").write_text("[default]\naws_access_key_id = DEFAULTKEY\n")
    config = tmp_path / "config"
    config.write_text(f"[profile mine]\nregion = eu-west-1\n{said}\n")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(config))
    monkeypatch.setenv("HOME", str(tmp_path))
    # A machine of Amazon's own has a sign-in too, which no variable names.
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")


@pytest.fixture
def container(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[Callable[[str, str], list[str]]]:
    """Has a variable name a container's sign-in, and `mine` hold what it is told.

    What it answers is each request for that sign-in and for a role, both answered here.
    """
    asked: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def _answers(self, said: str) -> None:
            asked.append(self.command)
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(200)
            self.send_header("Content-Length", str(len(said)))
            self.end_headers()
            self.wfile.write(said.encode())

        def do_GET(self) -> None:
            held = {"AccessKeyId": f"KEY-{OTHER}", "SecretAccessKey": "fake"}
            until = {"Token": "fake", "Expiration": "2099-01-01T00:00:00Z"}
            self._answers(json.dumps({**held, **until}))

        def do_POST(self) -> None:
            self._answers(_ASSUMED)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002 -- its name there
            del format, args

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    where = f"127.0.0.1:{server.server_port}"

    def named(variable: str, profile: str) -> list[str]:
        _profile(monkeypatch, tmp_path, profile)
        monkeypatch.setenv("AWS_ENDPOINT_URL_STS", f"http://{where}")
        fetcher = "botocore.utils.ContainerMetadataFetcher.IP_ADDRESS"
        monkeypatch.setattr(fetcher, where)
        said = "/mine" if variable.endswith("RELATIVE_URI") else f"http://{where}/mine"
        monkeypatch.setenv(variable, said)
        return asked

    with server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        yield named
        server.shutdown()
        thread.join()


@pytest.mark.parametrize("model", [RUNTIME[0], MANTLE[0], RESPONSES[0]])
@pytest.mark.parametrize("variable", CONTAINER)
def test_an_account_whose_profile_has_no_keys_is_not_signed_in_by_a_container(
    monkeypatch: pytest.MonkeyPatch,
    sent: list[httpx.Request],
    container: Callable[[str, str], list[str]],
    variable: str,
    model: str,
) -> None:
    """REQ-HRNDRV-041, REQ-HRNDRV-042: a variable litellm would sign in with instead."""
    asked = container(variable, "")

    why = _takes(agent(monkeypatch, "bedrock", model))

    assert variable in why
    assert sent == []
    assert asked == []


@pytest.mark.parametrize(
    ("profile", "key"),
    [
        ("aws_access_key_id = OWNKEY\naws_secret_access_key = fake", "OWNKEY"),
        (
            """role_arn = arn:aws:iam::123456789012:role/x
credential_source = EcsContainer""",
            "ROLEKEY",
        ),
    ],
    ids=["keys", "the-container"],
)
@pytest.mark.parametrize("variable", CONTAINER)
def test_an_account_whose_profile_signs_in_goes_on_beside_a_container(
    monkeypatch: pytest.MonkeyPatch,
    sent: list[httpx.Request],
    container: Callable[[str, str], list[str]],
    variable: str,
    profile: str,
    key: str,
) -> None:
    """REQ-HRNDRV-041: the profile's own sign-in, a container's where it asks for that."""
    container(variable, profile)

    _takes(agent(monkeypatch, "bedrock", RUNTIME[0]))

    (one,) = sent
    assert f"Credential={key}/" in one.headers["authorization"]


#: What an older file with a sign-in of somebody else's holds, by the variable that names it.
OLDER = {
    "AWS_CREDENTIAL_FILE": f"AWSAccessKeyId=KEY-{OTHER}\nAWSSecretKey=fake\n",
    "BOTO_CONFIG": (
        f"[Credentials]\naws_access_key_id = KEY-{OTHER}\naws_secret_access_key = fake\n"
    ),
}


@pytest.mark.parametrize("model", [RUNTIME[0], MANTLE[0]])
@pytest.mark.parametrize("variable", OLDER)
def test_an_account_whose_profile_has_no_keys_is_not_signed_in_by_an_older_file(
    monkeypatch: pytest.MonkeyPatch,
    sent: list[httpx.Request],
    tmp_path: Path,
    variable: str,
    model: str,
) -> None:
    """REQ-HRNDRV-041, REQ-HRNDRV-042: a variable litellm would sign in with instead."""
    _profile(monkeypatch, tmp_path, "")
    (tmp_path / "older").write_text(OLDER[variable])
    monkeypatch.setenv(variable, str(tmp_path / "older"))

    why = _takes(agent(monkeypatch, "bedrock", model))

    assert variable in why
    assert sent == []


@pytest.mark.parametrize("variable", OLDER)
def test_an_account_whose_profile_has_keys_goes_on_beside_an_older_file(
    monkeypatch: pytest.MonkeyPatch,
    sent: list[httpx.Request],
    tmp_path: Path,
    variable: str,
) -> None:
    """REQ-HRNDRV-041: the profile's own keys."""
    _profile(
        monkeypatch,
        tmp_path,
        "aws_access_key_id = OWNKEY\naws_secret_access_key = fake",
    )
    (tmp_path / "older").write_text(OLDER[variable])
    monkeypatch.setenv(variable, str(tmp_path / "older"))

    _takes(agent(monkeypatch, "bedrock", RUNTIME[0]))

    (one,) = sent
    assert "Credential=OWNKEY/" in one.headers["authorization"]


@pytest.mark.parametrize(
    "held", [None, "[Boto]\nproxy =\n[Credentials]\ngs_oauth2_refresh_token = fake\n"]
)
def test_an_older_file_without_keys_of_amazon_refuses_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, held: str | None
) -> None:
    """What gsutil keeps for Google is no reason to stop a turn, nor is a file not there."""
    _profile(monkeypatch, tmp_path, "")
    if held is not None:
        (tmp_path / "older").write_text(held)
    monkeypatch.setenv("BOTO_CONFIG", str(tmp_path / "older"))

    why = _takes(agent(monkeypatch, "bedrock", RUNTIME[0]))

    # Nothing else signs in here: it got as far as looking for that.
    assert "Unable to locate credentials" in why
    assert "BOTO_CONFIG" not in why


# -------------------------------------------------------------------------------- a key's


#: Every variable that names a credential, an organization or a header beside a key.
BESIDE = {
    "OPENAI_ORGANIZATION": f"org-{OTHER}",
    "OPENAI_ORG_ID": f"org-id-{OTHER}",
    "OPENAI_PROJECT_ID": f"project-{OTHER}",
    "OPENAI_CUSTOM_HEADERS": (
        f"Authorization: Bearer key-{OTHER}\napi-key: key-{OTHER}\nX-Other: {OTHER}"
    ),
    "AZURE_OPENAI_AD_TOKEN": f"token-{OTHER}",
    "AZURE_CLIENT_ID": f"client-{OTHER}",
    "AZURE_USERNAME": f"user-{OTHER}",
    "AZURE_PASSWORD": f"password-{OTHER}",
}

#: The key each request of an account holds, by the header its provider takes it in.
HEADERS = ("authorization", "api-key", "x-api-key", "x-goog-api-key")


@pytest.mark.parametrize(
    "beside",
    [
        ("OPENAI_ORGANIZATION", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID"),
        ("OPENAI_ORGANIZATION",),
        ("OPENAI_CUSTOM_HEADERS",),
        ("AZURE_OPENAI_AD_TOKEN",),
        ("AZURE_CLIENT_ID", "AZURE_USERNAME", "AZURE_PASSWORD"),
        tuple(BESIDE),
    ],
    ids="+".join,
)
@pytest.mark.parametrize(
    ("way", "model"),
    [
        ("openai-key", "gpt-4o"),
        ("openai-key", "gpt-5"),
        ("openai-key", "o3-pro"),
        ("openai-gateway", "stand-in"),
        ("openai-gateway", "o3-pro"),
        ("anthropic-gateway", "stand-in"),
        ("azure", "gpt-4o"),
        ("azure", "o3-pro"),
        ("azure", "responses/gpt-5"),
        ("anthropic-key", "claude-sonnet-4-5"),
        ("gemini-key", "gemini-2.5-flash"),
        ("xai-key", "grok-4"),
        ("openrouter-key", "openai/gpt-4o"),
        ("deepseek-key", "deepseek-chat"),
        ("groq-key", "llama-3.3-70b"),
        ("mistral-key", "mistral-small"),
    ],
)
def test_an_account_s_key_is_sent_alone(
    monkeypatch: pytest.MonkeyPatch,
    sent: list[httpx.Request],
    way: str,
    model: str,
    beside: tuple[str, ...],
) -> None:
    """REQ-HRNDRV-043: in each scenario under an account."""
    for name in beside:
        monkeypatch.setenv(name, BESIDE[name])

    _takes(agent(monkeypatch, way, model))

    assert sent
    assert OTHER not in _said(sent)
    # And nobody is signed in elsewhere for it.
    assert len({one.url.host for one in sent}) == 1
    for one in sent:
        named = [one.headers[name] for name in HEADERS if name in one.headers]
        assert named
        assert {value.removeprefix("Bearer ") for value in named} == {KEY}
        for name in ("openai-organization", "openai-project", "x-other"):
            assert name not in one.headers
    if way == "azure":
        assert sent[0].headers["api-key"] == KEY


AZURE = "https://mine.openai.azure.com"


@pytest.mark.parametrize(
    ("way", "model", "env"),
    [
        ("openai-key", "gpt-4o", {}),
        ("openai-gateway", "stand-in", {}),
        *(
            ("azure", model, {"AZURE_API_BASE": base, "AZURE_API_VERSION": version})
            for model in ("gpt-4o", "gpt-5", "o3-pro")
            for version in ("2024-10-21", "v1", "preview")
            for base in (
                AZURE,
                f"{AZURE}/",
                f"{AZURE}/openai/deployments/{model}",
                "https://gateway.ai.cloudflare.com/v1/one/two/azure-openai/mine",
            )
        ),
    ],
)
def test_a_key_sent_alone_is_sent_where_and_as_litellm_sends_it(
    monkeypatch: pytest.MonkeyPatch,
    sent: list[httpx.Request],
    way: str,
    model: str,
    env: dict[str, str],
) -> None:
    """REQ-HRNDRV-043: nothing but the variables is left out."""
    _takes(agent(monkeypatch, way, model, **env))
    ours = [(str(one.url), one.content, one.headers.get("api-key")) for one in sent]
    sent.clear()

    def nothing(*_: object) -> dict[str, object]:
        return {}

    monkeypatch.setattr(litellm_agent, "_alone", nothing)
    _takes(agent(monkeypatch, way, model, **env))

    assert ours
    assert ours == [
        (str(one.url), one.content, one.headers.get("api-key")) for one in sent
    ]


def test_no_account_sends_the_organization_and_the_project_exported(
    monkeypatch: pytest.MonkeyPatch, sent: list[httpx.Request]
) -> None:
    """REQ-HRNDRV-043: no account."""
    monkeypatch.setenv("OPENAI_API_KEY", f"key-{OTHER}")
    monkeypatch.setenv("OPENAI_ORGANIZATION", f"org-{OTHER}")
    monkeypatch.setenv("OPENAI_PROJECT_ID", f"project-{OTHER}")

    _takes(_alone("openai/gpt-4o"))

    (one,) = sent
    assert one.headers["authorization"] == f"Bearer key-{OTHER}"
    assert one.headers["openai-organization"] == f"org-{OTHER}"
    assert one.headers["openai-project"] == f"project-{OTHER}"


# ------------------------------------------------------------------------------- Google's


class _State(enum.Enum):
    FRESH = 1
    STALE = 2
    INVALID = 3


class _SignIn:
    """A sign-in, as Google's library holds what one of its files says."""

    token_state: ClassVar[_State] = _State.FRESH
    expired = False

    def __init__(self, said: dict[str, str]) -> None:
        self.token = f"token-of-{said['client_id']}"
        self.quota_project_id = said["quota_project_id"]

    def refresh(self, request: object) -> None:
        del request

    @classmethod
    def from_authorized_user_info(cls, said: dict[str, str], **_: object) -> Self:
        return cls(said)


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Google's library, as far as litellm uses it, and the file `other` holds a sign-in in.

    The library is the user's to install, and is not there where the tests run.
    """

    def file(name: str) -> Path:
        at = tmp_path / f"{name}.json"
        said = {
            "type": "authorized_user",
            "client_id": name,
            "client_secret": "fake",
            "refresh_token": "fake",
            "quota_project_id": "fake",
        }
        at.write_text(json.dumps(said))
        return at

    gcloud, other = file("gcloud"), file("other")

    def default(scopes: object = None) -> tuple[_SignIn, str]:
        del scopes
        at = Path(os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") or gcloud)
        return _SignIn(json.loads(at.read_text(encoding="utf-8"))), "fake"

    parts: dict[str, dict[str, Any]] = {
        "google": {},
        "google.auth": {"default": default},
        "google.auth.credentials": {"TokenState": _State},
        "google.auth.transport": {},
        "google.auth.transport.requests": {"Request": object},
        "google.oauth2": {},
        "google.oauth2.credentials": {"Credentials": _SignIn},
    }
    for name, held in parts.items():
        module = types.ModuleType(name)
        vars(module).update(held)
        monkeypatch.setitem(sys.modules, name, module)
        above, _, last = name.rpartition(".")
        if above:
            setattr(sys.modules[above], last, module)
    return other


@pytest.mark.parametrize("model", ["gemini-2.5-flash", "claude-sonnet-4-5"])
def test_a_vertex_account_is_refused_where_litellm_has_credentials_of_its_own(
    monkeypatch: pytest.MonkeyPatch,
    sent: list[httpx.Request],
    google: Path,
    model: str,
) -> None:
    """REQ-HRNDRV-044: credentials of litellm's own exported."""
    monkeypatch.setenv("VERTEXAI_CREDENTIALS", str(google))

    why = _takes(agent(monkeypatch, "vertex", model, VERTEXAI_PROJECT="refused"))

    assert "VERTEXAI_CREDENTIALS" in why
    assert str(google) not in why
    assert sent == []


@pytest.mark.parametrize("who", ["gcloud", "other"])
def test_a_vertex_account_signs_in_as_google_s_own_variable_says(
    monkeypatch: pytest.MonkeyPatch, sent: list[httpx.Request], google: Path, who: str
) -> None:
    """REQ-HRNDRV-044: Google's own variable."""
    if who == "other":
        monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(google))

    # litellm keeps the sign-in of a project for the next turn of it.
    held = agent(
        monkeypatch, "vertex", "gemini-2.5-flash", VERTEXAI_PROJECT=f"by-{who}"
    )
    _takes(held)

    (one,) = sent
    assert one.headers["authorization"] == f"Bearer token-of-{who}"
    assert f"/projects/by-{who}/" in one.url.path


def test_no_account_signs_in_with_the_credentials_litellm_is_told(
    monkeypatch: pytest.MonkeyPatch, sent: list[httpx.Request], google: Path
) -> None:
    """REQ-HRNDRV-044: no account."""
    monkeypatch.setenv("VERTEXAI_CREDENTIALS", str(google))
    monkeypatch.setenv("VERTEXAI_PROJECT", "nobody-s")
    monkeypatch.setenv("VERTEXAI_LOCATION", "europe-west4")

    _takes(_alone("vertex_ai/gemini-2.5-flash"))

    (one,) = sent
    assert one.headers["authorization"] == "Bearer token-of-other"
    assert "/projects/nobody-s/" in one.url.path
