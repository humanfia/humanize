"""What a litellm account comes to as litellm's own parameters, for a turn of the `litellm` backend.

litellm speaks every vendor's API, gateways and clouds alike, so a turn of the `litellm`
backend is one SDK call in this process, under whichever account it runs as: an OpenAI key,
somebody's OpenAI-compatible router, a model on Bedrock, Vertex or Azure. Which model string
that call is sent to, and which credentials go with it, is said here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.coganchor import backends

if TYPE_CHECKING:
    from hmz.coganchor._internal.model.accounts import Provider

__all__ = ["credentials", "prefix", "spelled"]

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


def credentials(provider: Provider | None) -> dict[str, str]:
    """What the account a turn runs under is, as litellm's own parameters.

    Args:
      provider: The account, or None for none -- litellm then reads the variables of this
        machine's own, as it always does.

    Returns:
      The parameters, by litellm's names.

    Raises:
      ValueError: For an account made some way litellm does not offer.
    """
    if provider is None:
        return {}
    env = provider.env
    way = provider.way
    if way in _CLOUDS:
        return {
            name: env[variable]
            for variable, name in _CLOUDS[way][1]
            if env.get(variable)
        }
    if env.get(_URL):
        return {"api_base": env[_URL], "api_key": env.get(_KEY, "")}
    held = next((one for one in backends.LITELLM_WAYS if one.name == way), None)
    secret = (
        next((asked.env for asked in held.asks if asked.secret), None)
        if held is not None
        else None
    )
    if secret is None:
        raise ValueError(
            f"The account {provider.name!r} was made by {provider.way!r}, which litellm "
            "does not offer; make it again by one of its own ways"
        )
    return {"api_key": env.get(secret, "")}
