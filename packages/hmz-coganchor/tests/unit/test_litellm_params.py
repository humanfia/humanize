"""What a litellm account comes to as the parameters of a call: its key, and where that goes."""

from __future__ import annotations

import pytest

from hmz.coganchor import litellm_params
from hmz.coganchor._internal.model.accounts import Provider
from hmz.coganchor.backends import LITELLM_WAYS


def _account(way: str, **env: str) -> Provider:
    """An account made by `way`, whose every question is answered: with `env`, or a word."""
    held = next(one for one in LITELLM_WAYS if one.name == way)
    answers = {one.env: one.fixed or f"the-{one.env.lower()}" for one in held.asks}
    return Provider(
        cli="litellm", name="mine", way=way, env={**answers, **dict(held.sets), **env}
    )


def _sent(way: str, model: str, **env: str) -> dict[str, str]:
    account = _account(way, **env)
    return litellm_params.credentials(
        account, litellm_params.spelled(model, account), ()
    )


@pytest.mark.parametrize("way", [one.name for one in LITELLM_WAYS])
def test_every_way_says_where_a_turn_goes(way: str) -> None:
    sent = _sent(way, "some-model")

    assert sent.get("api_base") or sent.get("aws_bedrock_runtime_endpoint")


@pytest.mark.parametrize(
    ("way", "model", "address"),
    [
        ("openai-key", "gpt-5", "https://api.openai.com/v1"),
        ("anthropic-key", "claude-x", "https://api.anthropic.com/v1/messages"),
        ("xai-key", "grok-4", "https://api.x.ai/v1"),
        ("openrouter-key", "openrouter/auto", "https://openrouter.ai/api/v1"),
        ("deepseek-key", "deepseek-chat", "https://api.deepseek.com/beta"),
        ("groq-key", "llama-x", "https://api.groq.com/openai/v1"),
        ("mistral-key", "mistral-x", "https://api.mistral.ai/v1"),
        # Google's API has two versions, and litellm calls a model by the one it knows for it.
        *(
            (
                "gemini-key",
                model,
                f"https://generativelanguage.googleapis.com/{version}",
            )
            for model, version in (
                ("gemini-2.5-flash", "v1beta"),
                ("gemini-exp-1206", "v1beta"),
                ("gemma-3-27b-it", "v1beta"),
                ("12345", "v1beta"),
                ("gemini-3-pro-preview", "v1alpha"),
                ("gemini-flash-latest", "v1alpha"),
            )
        ),
    ],
)
def test_a_vendors_key_goes_to_that_vendor(way: str, model: str, address: str) -> None:
    sent = _sent(way, model)

    assert sent["api_base"] == address
    assert sent["api_key"].startswith("the-")


@pytest.mark.parametrize("way", ["openai-gateway", "anthropic-gateway"])
def test_a_gateways_key_goes_to_that_gateway(way: str) -> None:
    assert _sent(
        way, "m", LITELLM_GATEWAY_URL="http://gateway", LITELLM_GATEWAY_KEY="key"
    ) == {"api_base": "http://gateway", "api_key": "key"}


def test_azures_key_goes_to_the_resource_of_the_account() -> None:
    assert _sent(
        "azure", "gpt", AZURE_API_BASE="https://mine.example", AZURE_API_KEY="key"
    ) == {
        "api_base": "https://mine.example",
        "api_key": "key",
        "api_version": "2024-10-21",
    }


@pytest.mark.parametrize(
    ("model", "region", "said"),
    [
        (
            "anthropic.claude-x",
            "eu-west-1",
            {
                "aws_bedrock_runtime_endpoint": (
                    "https://bedrock-runtime.eu-west-1.amazonaws.com"
                )
            },
        ),
        (
            "converse/m",
            "cn-north-1",
            {
                "aws_bedrock_runtime_endpoint": (
                    "https://bedrock-runtime.cn-north-1.amazonaws.com.cn"
                )
            },
        ),
        (
            "agent/one/alias",
            "us-east-1",
            {"api_base": "https://bedrock-agent-runtime.us-east-1.amazonaws.com"},
        ),
        (
            "mantle/anthropic.claude-x",
            "us-east-1",
            {"api_base": "https://bedrock-mantle.us-east-1.api.aws"},
        ),
        (
            "claude_platform/claude-x",
            "us-east-1",
            {"api_base": "https://aws-external-anthropic.us-east-1.api.aws"},
        ),
        # litellm goes to the region the ARN names, and by no variable.
        ("agentcore/arn:aws:bedrock-agentcore:us-west-2:1:runtime/x", "eu-west-1", {}),
    ],
)
def test_a_model_of_bedrock_is_called_in_the_region_of_the_account(
    model: str, region: str, said: dict[str, str]
) -> None:
    assert _sent("bedrock", model, AWS_PROFILE="p", AWS_REGION_NAME=region) == {
        "aws_profile_name": "p",
        "aws_region_name": region,
        # litellm looks for no key of Bedrock's in the environment.
        "api_key": "",
        **said,
    }


@pytest.mark.parametrize(
    ("location", "regions", "host"),
    [
        ("europe-west4", (), "europe-west4-aiplatform.googleapis.com"),
        ("global", (), "aiplatform.googleapis.com"),
        ("eu", (), "aiplatform.eu.rep.googleapis.com"),
        ("europe-west4", ("global",), "aiplatform.googleapis.com"),
        ("us-east5", ("global", "us-east5"), "us-east5-aiplatform.googleapis.com"),
    ],
)
def test_a_model_of_vertex_is_called_where_its_location_is_served(
    location: str, regions: tuple[str, ...], host: str
) -> None:
    account = _account("vertex", VERTEXAI_PROJECT="p", VERTEXAI_LOCATION=location)

    assert litellm_params.credentials(account, "vertex_ai/m", regions) == {
        "vertex_project": "p",
        "vertex_location": location,
        "api_base": f"https://{host}",
    }


@pytest.mark.parametrize(
    ("model", "said"),
    [
        ("xai/grok-4.3", {"api_base": "v1/{}/endpoints/openapi"}),
        ("openai/meta/llama-x", {"api_base": "v1/{}/endpoints/openapi"}),
        ("openai/123", {"api_base": "v1beta1/{}/endpoints/123"}),
        ("123", {}),
    ],
)
def test_a_model_of_the_model_garden_is_called_at_its_endpoint(
    model: str, said: dict[str, str]
) -> None:
    sent = _sent("vertex", model, VERTEXAI_PROJECT="p", VERTEXAI_LOCATION="us-east5")

    at = "https://us-east5-aiplatform.googleapis.com/"
    assert {name: sent[name] for name in sent if name == "api_base"} == {
        name: at + path.format("projects/p/locations/us-east5")
        for name, path in said.items()
    }


@pytest.mark.parametrize(
    ("way", "variable"),
    [(way.name, one.env) for way in LITELLM_WAYS for one in way.asks if not one.fixed],
)
def test_an_account_lacking_an_answer_is_refused_and_not_filled_from_elsewhere(
    way: str, variable: str
) -> None:
    with pytest.raises(ValueError, match=variable):
        _sent(way, "m", **{variable: ""})


def test_an_answer_nobody_was_asked_for_is_the_one_its_way_fixes() -> None:
    sent = _sent("bedrock", "m", AWS_REGION_NAME="")

    assert sent["aws_region_name"] == "us-east-1"


@pytest.mark.parametrize(
    ("way", "model", "names"),
    [
        ("vertex", "vertex_ai/m", {"VERTEXAI_CREDENTIALS"}),
        ("bedrock", "bedrock/converse/m", {"AWS_ROLE_NAME"}),
        (
            "bedrock",
            "bedrock/claude_platform/m",
            {"AWS_ROLE_NAME", "ANTHROPIC_AWS_API_KEY", "AWS_BEARER_TOKEN_BEDROCK"},
        ),
        ("azure", "azure/m", set[str]()),
        ("openai-key", "openai/claude_platform/m", set[str]()),
    ],
)
def test_what_no_call_sets_aside_is_named(
    way: str, model: str, names: set[str]
) -> None:
    def outranks(provider: Provider | None, value: str = "x") -> set[str]:
        said = (
            litellm_params.outranking(provider, model, {name: value})
            for name in (
                "ANTHROPIC_AWS_API_KEY",
                "AWS_BEARER_TOKEN_BEDROCK",
                "AWS_ROLE_NAME",
                "VERTEXAI_CREDENTIALS",
            )
        )
        return {name for name in said if name}

    assert outranks(_account(way)) == names
    # litellm takes on a role of no name, and passes over everything else that is empty.
    assert outranks(_account(way), "") == names & {"AWS_ROLE_NAME"}
    assert outranks(None) == set()
    # An account that has an address goes there, whichever way it names.
    gateway = _account(
        way, LITELLM_GATEWAY_URL="http://gateway", LITELLM_GATEWAY_KEY="key"
    )
    assert outranks(gateway) == set()


def test_no_account_says_nothing_of_where_a_turn_goes() -> None:
    assert litellm_params.credentials(None, "openai/gpt-5") == {}


@pytest.mark.parametrize(
    ("profile", "named"),
    [
        ({"region"}, True),
        (set[str](), True),
        (None, False),
        ({"aws_access_key_id", "aws_secret_access_key"}, False),
        ({"credential_process"}, False),
        ({"login_session"}, False),
        ({"role_arn", "credential_source"}, False),
        ({"sso_session", "sso_account_id", "sso_role_name"}, False),
        ({"role_arn", "web_identity_token_file"}, False),
    ],
)
def test_what_boto3_goes_on_to_is_named_where_the_profile_has_no_sign_in(
    profile: set[str] | None, named: bool
) -> None:
    full = "AWS_CONTAINER_CREDENTIALS_FULL_URI"
    relative = "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI"

    def outranks(*names: str, boto: bool = True) -> str:
        return litellm_params.outranking(
            _account("bedrock"),
            "bedrock/m",
            dict.fromkeys(names, ""),
            profile=profile,
            boto=boto,
        )

    older = "AWS_CREDENTIAL_FILE"
    assert outranks(full, "BOTO_CONFIG", older) == (older if named else "")
    assert outranks(full, "BOTO_CONFIG") == ("BOTO_CONFIG" if named else "")
    # A file with no keys of Amazon's is passed over.
    assert outranks(full, "BOTO_CONFIG", boto=False) == (full if named else "")
    assert outranks("BOTO_CONFIG", boto=False) == ""
    # boto3 looks at the relative one first, and at each where it is set at all.
    assert outranks(full, relative) == (relative if named else "")
    assert outranks(full) == (full if named else "")
    assert outranks() == ""


@pytest.mark.parametrize(
    ("environ", "named"),
    [
        ({}, True),
        ({"AWS_EC2_METADATA_DISABLED": "false"}, True),
        ({"AWS_EC2_METADATA_DISABLED": "true"}, False),
        ({"AWS_EC2_METADATA_DISABLED": "TRUE"}, False),
        # An empty one is none: boto3 asks where it always does.
        ({"AWS_EC2_METADATA_SERVICE_ENDPOINT": ""}, False),
    ],
)
def test_a_server_of_a_machine_s_role_is_named_last_and_where_it_is_asked(
    environ: dict[str, str], named: bool
) -> None:
    server = "AWS_EC2_METADATA_SERVICE_ENDPOINT"
    container = "AWS_CONTAINER_CREDENTIALS_FULL_URI"

    def outranks(*profile: str, **more: str) -> str:
        said = {server: "http://127.0.0.1:1/", **environ, **more}
        account = _account("bedrock")
        return litellm_params.outranking(account, "bedrock/m", said, profile=profile)

    assert outranks("region") == (server if named else "")
    assert outranks("region", **{container: "x"}) == container
    assert outranks("aws_access_key_id") == ""


def test_a_token_is_named_for_a_model_called_through_responses() -> None:
    environ = {"AWS_BEARER_TOKEN_BEDROCK": "x", "ANTHROPIC_AWS_API_KEY": "x"}

    def outranks(way: str, *, responses: bool) -> str:
        return litellm_params.outranking(
            _account(way), "bedrock/m", environ, responses=responses
        )

    assert outranks("bedrock", responses=True) == "AWS_BEARER_TOKEN_BEDROCK"
    assert outranks("bedrock", responses=False) == ""
    assert outranks("azure", responses=True) == ""
