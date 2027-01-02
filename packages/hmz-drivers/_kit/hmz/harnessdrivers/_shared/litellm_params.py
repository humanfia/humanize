"""The ways a litellm account is made, and what one comes to as litellm's own parameters.

litellm speaks every vendor's API, gateways and clouds alike, so a turn of the `litellm`
backend is one SDK call in this process, under whichever account it runs as: an OpenAI key,
somebody's OpenAI-compatible router, a model on Bedrock, Vertex or Azure. Which model string
that call is sent to, which credentials go with it and where they go is said here.

Where they go is said for every account, although litellm knows it for each provider: left
unsaid, litellm takes it from a variable such as `OPENAI_BASE_URL`, and an account's key would
go to whatever address the environment happens to name. So is that there is no key where an
account signs in without one. What litellm puts before an account whatever a call says is told
by :func:`outranking`.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .ways import Asked, Way

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from .ways import Provider

__all__ = ["LITELLM_WAYS", "credentials", "outranking", "prefix", "spelled"]

#: The ways litellm has in: its own key for each vendor it speaks, a gateway apiece for the
#: two protocols it speaks to somebody else's endpoint, and the clouds. They are the ways an
#: account of the `litellm` harness is made by.
LITELLM_WAYS: tuple[Way, ...] = (
    *(
        Way(
            name=f"{vendor}-key",
            about=about,
            asks=(Asked(env=env, about="the API key", secret=True),),
        )
        for vendor, env, about in (
            (
                "openai",
                "OPENAI_API_KEY",
                "an OpenAI API key, from the platform",
            ),
            (
                "anthropic",
                "ANTHROPIC_API_KEY",
                "an Anthropic API key, from the console",
            ),
            (
                "gemini",
                "GEMINI_API_KEY",
                "a Gemini API key, from Google AI Studio",
            ),
            ("xai", "XAI_API_KEY", "an xAI API key, from the console"),
            ("openrouter", "OPENROUTER_API_KEY", "an OpenRouter API key"),
            (
                "deepseek",
                "DEEPSEEK_API_KEY",
                "a DeepSeek API key, from the platform",
            ),
            ("groq", "GROQ_API_KEY", "a Groq API key, from the console"),
            (
                "mistral",
                "MISTRAL_API_KEY",
                "a Mistral API key, from La Plateforme",
            ),
        )
    ),
    # A gateway apiece for the two protocols litellm speaks to somebody else's
    # endpoint: the URL and the key, and the protocol said by the way. A turn names
    # the id the gateway serves, and the driver puts the protocol in front of it.
    Way(
        name="openai-gateway",
        about=(
            "an endpoint speaking OpenAI's API -- a proxy, a router, another vendor"
        ),
        asks=(
            Asked(env="LITELLM_GATEWAY_URL", about="where it is, as a URL"),
            Asked(env="LITELLM_GATEWAY_KEY", about="the key it takes", secret=True),
        ),
        sets=(("LITELLM_GATEWAY_API", "openai"),),
    ),
    Way(
        name="anthropic-gateway",
        about=(
            "an endpoint speaking Anthropic's Messages API -- a proxy, a router, "
            "another vendor"
        ),
        asks=(
            Asked(env="LITELLM_GATEWAY_URL", about="where it is, as a URL"),
            Asked(env="LITELLM_GATEWAY_KEY", about="the key it takes", secret=True),
        ),
        sets=(("LITELLM_GATEWAY_API", "anthropic"),),
    ),
    # The clouds, each as the parameters litellm's provider for it takes: a turn
    # names `bedrock/...`, `vertex_ai/...` or `azure/...`. The cloud's own sign-in --
    # the AWS profile, gcloud's application default credentials -- is wherever that
    # cloud's tools keep it.
    Way(
        name="bedrock",
        about="models on Amazon Bedrock, under an AWS account of yours",
        asks=(
            Asked(env="AWS_PROFILE", about="the AWS profile to run as"),
            Asked(env="AWS_REGION_NAME", about="the region", fixed="us-east-1"),
        ),
    ),
    Way(
        name="vertex",
        about="models on Vertex AI, under a Google Cloud project of yours",
        asks=(
            Asked(env="VERTEXAI_PROJECT", about="the project id"),
            Asked(
                env="VERTEXAI_LOCATION",
                about="the location",
                fixed="us-central1",
            ),
        ),
    ),
    Way(
        name="azure",
        about="OpenAI's models on an Azure OpenAI resource of yours",
        asks=(
            Asked(
                env="AZURE_API_BASE",
                about="the resource, as a URL: https://<resource>.openai.azure.com",
            ),
            Asked(env="AZURE_API_KEY", about="the API key", secret=True),
            Asked(
                env="AZURE_API_VERSION",
                about="the API version",
                fixed="2024-10-21",
            ),
        ),
    ),
)

#: The variables a gateway account -- somebody's OpenAI-compatible endpoint -- is made of,
#: and which protocol of litellm's it speaks.
_URL = "LITELLM_GATEWAY_URL"
_KEY = "LITELLM_GATEWAY_KEY"
_API = "LITELLM_GATEWAY_API"

#: The clouds, each as the provider litellm names it by, the variables its account was made
#: with and the litellm parameter each of them is passed as.
_CLOUDS: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "bedrock": (
        "bedrock",
        (("AWS_PROFILE", "aws_profile_name"), ("AWS_REGION_NAME", "aws_region_name")),
    ),
    "vertex": (
        "vertex_ai",
        (
            ("VERTEXAI_PROJECT", "vertex_project"),
            ("VERTEXAI_LOCATION", "vertex_location"),
        ),
    ),
    "azure": (
        "azure",
        (
            ("AZURE_API_BASE", "api_base"),
            ("AZURE_API_KEY", "api_key"),
            ("AZURE_API_VERSION", "api_version"),
        ),
    ),
}

#: Where each vendor's own API is: the addresses litellm goes to for a turn when no variable
#: names another. Anthropic's is whole, as litellm completes a shorter one only while
#: `LITELLM_ANTHROPIC_DISABLE_URL_SUFFIX` does not forbid it. Gemini's version is the model's:
#: :func:`_gemini`.
_VENDORS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1/messages",
    "gemini": "https://generativelanguage.googleapis.com",
    "xai": "https://api.x.ai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "deepseek": "https://api.deepseek.com/beta",
    "groq": "https://api.groq.com/openai/v1",
    "mistral": "https://api.mistral.ai/v1",
}

#: The Gemini models litellm calls by `v1beta`: those before Gemini 3, the Gemmas and the
#: tuned ones, whose ids are numbers. Every other goes by `v1alpha`.
_BETA = re.compile(
    r"gemini-(?:[12](?:\.\d+)?|exp|(?:pro|flash)(?!-(?:lite-)?latest$))(?:-|$)|gemma-|\d+$"
)

#: What the hosts of an AWS partition end in, by how the names of its regions begin; every
#: other region is under `amazonaws.com`.
_PARTITIONS: tuple[tuple[str, str], ...] = (
    ("cn-", "amazonaws.com.cn"),
    ("us-iso-", "c2s.ic.gov"),
    ("us-isob-", "sc2s.sgov.gov"),
    ("us-isof-", "csp.hci.ic.gov"),
    ("eu-isoe-", "cloud.adc-e.uk"),
)

#: Any of what an AWS profile holds that has boto3 sign in as it, or fail, and look no further.
_SIGNS = frozenset(
    {
        "aws_access_key_id",
        "credential_process",
        "login_session",
        "role_arn",
        "sso_account_id",
        "sso_role_name",
        "web_identity_token_file",
    }
)

#: The file of Amazon's older libraries, which other programs keep their own things in too.
_BOTO = "BOTO_CONFIG"

#: What boto3 signs in by where a profile holds none of those, the first of them first, if it is
#: set at all.
_BEYOND = (
    "AWS_CREDENTIAL_FILE",
    _BOTO,
    "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
    "AWS_CONTAINER_CREDENTIALS_FULL_URI",
)

#: Where boto3 asks for the role of the machine it is on, last of all, if that says anything: it
#: may be a server anywhere. And what has it ask for none.
_METADATA = "AWS_EC2_METADATA_SERVICE_ENDPOINT"
_NO_METADATA = "AWS_EC2_METADATA_DISABLED"

#: What a vendor's key way is called after the vendor, which is the provider litellm names.
_KEYED = "-key"


def prefix(provider: Provider | None) -> str:
    """The provider litellm sends this account's turns to, as it is written in front of an id.

    Args:
      provider: The account, or None for the variables this machine already has.

    Returns:
      `openai` for an OpenAI key, `bedrock` for Bedrock, the protocol a gateway account said
      for that gateway -- and "" for no account, or one that says nothing litellm can place.
    """
    if provider is None:
        return ""
    if api := provider.env.get(_API, ""):
        return api
    way = provider.way
    if way in _CLOUDS:
        return _CLOUDS[way][0]
    return way.removesuffix(_KEYED) if way.endswith(_KEYED) else ""


def spelled(model: str, provider: Provider | None) -> str:
    """The litellm model string a turn naming `model` is sent to, under this account.

    A bare id under an account is the account's provider's: `gpt-5` under an OpenAI key is
    `openai/gpt-5`, and under a gateway account the id that gateway serves, prefixed with the
    protocol it speaks. An id already written with that provider in front is left as it is.

    Args:
      model: The model as a turn names it.
      provider: The account the turn runs under, or None for none.

    Returns:
      The model string.
    """
    said = prefix(provider)
    if said and not model.startswith(f"{said}/"):
        return f"{said}/{model}"
    return model


def outranking(
    provider: Provider | None,
    model: str,
    environ: Mapping[str, str],
    *,
    responses: bool = False,
    profile: Collection[str] | None = None,
    boto: bool = False,
) -> str:
    """The variable litellm puts before the sign-in of an account, which no call sets aside.

    Args:
      provider: The account the turn runs under, or None for none.
      model: The model the turn is sent to, as :func:`spelled` writes it.
      environ: The environment litellm reads.
      responses: Whether litellm calls this model through OpenAI's Responses API, where an
        empty key does not stop it from looking for one of Bedrock's.
      profile: What the AWS profile of the account holds, by name, or None where that is not
        known.
      boto: Whether the file `BOTO_CONFIG` names holds keys of Amazon's, without which boto3
        passes over it.

    Returns:
      Its name, where one is set: the turn would be somebody else's. Empty where none is.
    """
    if provider is None or provider.env.get(_URL):
        return ""
    names: tuple[str, ...] = ()
    if provider.way == "vertex":
        names = ("VERTEXAI_CREDENTIALS",)
    elif provider.way == "bedrock":
        # A role of no name is one litellm takes on all the same, and fails at.
        if "AWS_ROLE_NAME" in environ:
            return "AWS_ROLE_NAME"
        if "/claude_platform/" in model:
            names = ("ANTHROPIC_AWS_API_KEY", "AWS_BEARER_TOKEN_BEDROCK")
        elif responses:
            names = ("AWS_BEARER_TOKEN_BEDROCK",)
    if name := next((name for name in names if environ.get(name)), ""):
        return name
    if provider.way == "bedrock" and profile is not None and _SIGNS.isdisjoint(profile):
        names = tuple(name for name in _BEYOND if name != _BOTO or boto)
        if name := next((name for name in names if name in environ), ""):
            return name
        if environ.get(_METADATA) and environ.get(_NO_METADATA, "").lower() != "true":
            return _METADATA
    return ""


def _gemini(model: str) -> str:
    """Where a Gemini model is called, in the version of the API litellm calls it by."""
    version = "v1beta" if _BETA.match(model.rsplit("/", 1)[-1].lower()) else "v1alpha"
    return f"{_VENDORS['gemini']}/{version}"


def _bedrock(model: str, region: str) -> dict[str, str]:
    """Where a model of Amazon Bedrock is called, under the parameter litellm reads for it.

    A word in front of the id picks another of Amazon's services than Bedrock's runtime.
    """

    def by(route: str) -> bool:
        return f"/{route}/" in f"/{model}"

    if by("agentcore"):
        return {}  # litellm reads the region out of the ARN, and no address from a variable
    if by("claude_platform"):
        return {"api_base": f"https://aws-external-anthropic.{region}.api.aws"}
    if by("mantle"):
        return {"api_base": f"https://bedrock-mantle.{region}.api.aws"}
    ends = next(
        (ends for begins, ends in _PARTITIONS if region.startswith(begins)),
        "amazonaws.com",
    )
    if by("agent"):
        return {"api_base": f"https://bedrock-agent-runtime.{region}.{ends}"}
    # Not `api_base`, before which litellm puts the endpoint a variable names.
    return {"aws_bedrock_runtime_endpoint": f"https://bedrock-runtime.{region}.{ends}"}


def _vertex(
    model: str, project: str, location: str, regions: Sequence[str]
) -> dict[str, str]:
    """Where a model of Vertex AI is called, which is where its location is served from.

    A model Google serves in some locations alone is called in the first of them where the
    account's is not among them, as litellm does.
    """
    maker, _, served = model.partition("/")
    if maker == "xai" or (maker == "openai" and not served.startswith("gpt-oss-")):
        # Of the Model Garden, whose address litellm takes whole: one endpoint for all that
        # have a publisher, and one apiece for those somebody deployed, by its id.
        named = model if maker == "xai" else served
        version, at = ("v1", "openapi") if "/" in named else ("v1beta1", named)
        path = f"{version}/projects/{project}/locations/{location}/endpoints/{at}"
        return {"api_base": f"{_google(location)}/{path}"}
    if regions and location not in regions:
        location = regions[0]
    return {"api_base": _google(location)}


def _google(location: str) -> str:
    """The host a location of Vertex AI is served from."""
    if location == "global":
        return "https://aiplatform.googleapis.com"
    if "-" not in location:
        return f"https://aiplatform.{location}.rep.googleapis.com"
    return f"https://{location}-aiplatform.googleapis.com"


def _held(provider: Provider, way: Way, variable: str) -> str:
    """What an account answers to one question of its way, or what it is when nobody is asked.

    Raises:
      ValueError: For one with no answer, which litellm would look for in the environment.
    """
    asked = next(one for one in way.asks if one.env == variable)
    if said := provider.env.get(variable) or asked.fixed:
        return said
    raise ValueError(
        f"The account {provider.name!r} does not say {asked.about} ({variable}); make it again"
    )


def credentials(
    provider: Provider | None, model: str = "", regions: Sequence[str] = ()
) -> dict[str, str]:
    """What the account a turn runs under is, as litellm's own parameters.

    Args:
      provider: The account, or None for none -- litellm then reads the variables of this
        machine's own, as it always does, for the key and for where it is sent.
      model: The model the turn is sent to, as :func:`spelled` writes it: a cloud serves its
        models from several addresses.
      regions: For a model of Vertex AI, the only locations it is served in; empty for one
        served in all of them.

    Returns:
      The parameters, by litellm's names: the credentials, and the address of the account's
      own provider, so that no variable names another.

    Raises:
      ValueError: For an account made some way litellm does not offer, or one that lacks an
        answer its way asks for.
    """
    if provider is None:
        return {}
    way = provider.way
    if provider.env.get(_URL):
        # Before the ways: whichever way it names, an account that has an address goes there.
        if key := provider.env.get(_KEY):
            return {"api_base": provider.env[_URL], "api_key": key}
        raise ValueError(
            f"The account {provider.name!r} does not say the key it takes ({_KEY}); "
            "make it again"
        )
    held = next((one for one in LITELLM_WAYS if one.name == way), None)
    if held is None:
        raise ValueError(
            f"The account {provider.name!r} was made by {provider.way!r}, which litellm "
            "does not offer; make it again by one of its own ways"
        )
    if way in _CLOUDS:
        named = {
            name: _held(provider, held, variable) for variable, name in _CLOUDS[way][1]
        }
        if way == "bedrock":
            # An empty key, for litellm to look for none in `AWS_BEARER_TOKEN_BEDROCK`.
            return (
                named
                | {"api_key": ""}
                | _bedrock(model.removeprefix("bedrock/"), named["aws_region_name"])
            )
        if way == "vertex":
            project, location = named["vertex_project"], named["vertex_location"]
            return named | _vertex(
                model.removeprefix("vertex_ai/"), project, location, regions
            )
        return named
    answers = [_held(provider, held, asked.env) for asked in held.asks]
    vendor = prefix(provider)
    return {
        "api_base": _gemini(model) if vendor == "gemini" else _VENDORS[vendor],
        "api_key": answers[0],
    }
