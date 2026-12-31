"""What litellm can call: the catalogue it ships, read as the models a turn may name.

What a turn of the `litellm` harness may name: :mod:`hmz.coganchor.models` asks this
harness's listing (:class:`~hmz.harnessdrivers.Listing`) for it.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from hmz.drivers._internal.model.accounts import Model

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.harnessdrivers import Profile

__all__ = ["LITELLM_SDK", "catalogue"]

#: The litellm the `[litellm]` extra installs, written the way somebody installing it by hand
#: has to write it. It MUST be kept in step with the `dependencies` of this driver's `hmz.toml`,
#: and with the `litellm` extra of `hmz-drivers`.
LITELLM_SDK = "litellm>=1.105"

#: The providers litellm's own catalogue is read for: the ones its ways in give an account of.
_LITELLM_PROVIDERS = frozenset(
    {
        "openai",
        "anthropic",
        "gemini",
        "xai",
        "openrouter",
        "deepseek",
        "groq",
        "mistral",
        "bedrock",
        "vertex_ai",
        "azure",
    }
)


#: The catalogue of models and prices litellm ships, beside its own package.
_LITELLM_CATALOGUE = "model_prices_and_context_window_backup.json"


def catalogue(profile: Profile, _run: Callable[..., str]) -> list[Model]:
    """The chat models litellm knows how to call, as a turn names them: `provider/id`.

    Read off the catalogue litellm itself ships rather than asked of anybody: it is a library,
    not a CLI, and what it can call is what it knows the price and the shape of. Read as the
    file it ships, without importing litellm, which is seconds of an interface opening spent
    loading a library nothing is about to call. A gateway account is answered by its endpoint
    instead and never reaches this.

    Args:
      profile: litellm's own.
      _run: Unused, there being no command to run.

    Returns:
      Every chat model of a provider litellm has a way in for, at the whole ladder where
      litellm says the model reasons and at none where it says it does not.

    Raises:
      ValueError: If litellm is not installed here.
    """
    found_at = importlib.util.find_spec("litellm")
    if found_at is None or found_at.origin is None:
        raise ValueError(f"litellm is not installed here: {profile.installs}")
    shipped = Path(found_at.origin).parent / _LITELLM_CATALOGUE
    try:
        read: object = json.loads(shipped.read_text(encoding="utf-8"))
    except (OSError, ValueError) as why:
        raise ValueError(f"litellm's own catalogue could not be read: {why}") from why
    listed = cast("dict[str, Any]", read) if isinstance(read, dict) else {}
    found: list[Model] = []
    for name, raw in listed.items():
        if not isinstance(raw, dict):
            continue
        said = cast("dict[str, Any]", raw)
        listed_as = str(said.get("litellm_provider") or "")
        # By family rather than exactly: litellm files Vertex's models under
        # `vertex_ai-language-models` and the like, and Bedrock's newer ones under
        # `bedrock_converse`, and a turn names every one of them by the family.
        provider = next(
            (
                one
                for one in _LITELLM_PROVIDERS
                if listed_as == one or listed_as.startswith((f"{one}-", f"{one}_"))
            ),
            None,
        )
        if said.get("mode") != "chat" or provider is None:
            continue
        spelled = name if name.startswith(f"{provider}/") else f"{provider}/{name}"
        efforts = profile.efforts if said.get("supports_reasoning") else ()
        found.append(Model(spelled, efforts, profile.swarms))
    return found
