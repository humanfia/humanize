"""What DeepSeek Harness is, as everything outside its driver needs to know it.

Its :class:`~hmz.harnessdrivers.Profile` -- its home, its logs, its effort ladder, the ways an
account of it is made -- with the ladder it is read off and the SDK it is driven through.
"""

from __future__ import annotations

from hmz.harnessdrivers import Profile, Sign
from hmz.model.accounts import Asked, Way

__all__ = ["EFFORTS", "PROFILE", "SDK"]

#: What the official DeepSeek adapter in DeepSeek Harness calls its reasoning levels, hardest
#: first, as `@deepseek-ai/dsh-llm-deepseek` enumerates them in its own config schema:
#: `reasoningEffort` is a union of `off`, `low`, `high` and `max`. `off` is the model asked
#: not to reason, which is a rung like any other here rather than the absence of a setting --
#: the absence is the adapter sending no reasoning level at all, which is what an agent whose
#: effort never reaches the composition would get.
EFFORTS = ("max", "high", "low", "off")

#: The SDK dsh is driven through, written the way somebody installing it by hand has to write
#: it. Both bounds are the point of the line: the floor is the profile-and-patch surface the
#: driver is written against, which 0.1.2a3 introduced in place of the one before it, and the
#: ceiling is the release it was read against, since the SDK is pre-release and has moved
#: that surface before. Said in one place because it is said in three -- the line offered
#: when the backend is missing, the one the interface prints, and the one the driver raises
#: -- and three hand-copies of a version range are three chances to leave one of them at the
#: old bound. It MUST be kept in step with the `dependencies` of this driver's `hmz.toml`, and
#: with the `dsh` extra of `hmz/pyproject.toml`, the copy that binds.
SDK = "deepseek-harness-sdk>=0.1.5rc1,<0.1.6"

#: DeepSeek Harness: the one backend driven through an SDK rather than a command line.
PROFILE = Profile(
    name="dsh",
    # The model adapter's `PUBLIC_BASE_URL`, which its web search's endpoint is under too.
    # Its telemetry is sent only when feedback is, so nothing needs it.
    hosts=("api.deepseek.com",),
    # By composition, which is this backend's only way of saying anything: there is no
    # command line to put a flag on, and what an agent may reach for is what its profile
    # mounts. `dsh-web` and the two providers under it are what the `web_search` and
    # `web_fetch` tools of `dsh-tool-web` run on; the SDK's profile mounts all four, and
    # an agent told not to search is one whose patch unmounts them -- a tool that is not
    # in the process rather than one asked not to be reached for.
    searches=True,
    # Shorter than the rest, and for a reason of its own: this is the one backend driven
    # through an SDK rather than a command line, and the three minutes the driver gives
    # each of that SDK's requests is Humanize's own -- `request_timeout_seconds` is None
    # by default there, which is every request waiting for as long as it takes. What that
    # bounds is the acknowledgement rather than the turn, so this is what bounds the turn:
    # quiet for twice the acknowledgement is the runtime having stopped answering rather
    # than the model still thinking, and there is nothing to wait for.
    silence=360.0,
    # The whole of the `[dsh]` extra, named as its packages rather than as
    # `hmz[dsh]`: the Humanize saying this did not come from an index, so a line
    # that asks one for Humanize is a line that fails.
    installs=f"pip install '{SDK}' 'python-dotenv>=1.2.3'",
    # Its own sentence for the one credential it takes, which names neither a status nor
    # a login: an SDK rather than a CLI, so nothing about it reads like HTTP.
    signs=(Sign("refused", r"needs a DeepSeek API key"),),
    aliases=("dsh", "deepseek-harness"),
    # Its harness names a session and runs turns in it; nothing in the protocol makes a
    # second one out of the first.
    forks=False,
    home_var="DSH_HOME",
    home_dir=".dsh",
    # The Python SDK's bundled JSONL persistence groups sessions under one project
    # directory, a file per format generation, `session.v<N>.jsonl`, of which a session
    # this runtime opened has the one. `DshAgentConfig.session_compression` keeps these
    # logs uncompressed so the running tally can read complete rows as they land -- the
    # plugin's own default is `zstd`, which answers only in whole frames, so an agent set
    # to that is one this path reads nothing from until its session is over.
    logs=("sessions/*/{ident}/session.v*.jsonl",),
    # The sessions under the home the SDK is handed -- the only backend here Humanize
    # tells where to keep them.
    sessions=("sessions",),
    told=True,
    efforts=EFFORTS,
    # No skill globs: the runtime finds skills its own way -- from the project's root, the
    # project's before the user's -- which `agents/skills.py` reads it by instead, and the
    # driver hands the runtime the user's own home's when it is given the epic's.
    # `DEEPSEEK_SEARCH_BASE_URL` beside the other two because the search provider mounted
    # for an agent that may search reads it, and reads it *instead of* `DEEPSEEK_BASE_URL`:
    # search speaks the Anthropic-compatible Messages API and chat completions do not, so
    # the harness gives the two endpoints two variables. It is the same key at the other
    # end of it, so one left in a shell profile is an account's key sent somewhere the
    # account never named -- which is what listing it here stops.
    # `DSH_GATEWAY_API` beside them because it is a gateway account's answer too, and one
    # left in a shell profile would be somebody else's answer to a question an account
    # asks.
    ambient=(
        "DEEPSEEK_API_KEY",
        "DEEPSEEK_BASE_URL",
        "DEEPSEEK_SEARCH_BASE_URL",
        "DSH_GATEWAY_API",
    ),
    # Its SDK has no model-list request at all, so an endpoint that answers one is the
    # only way this backend ever says something other than the two names it ships with.
    endpoint="DEEPSEEK_BASE_URL",
    # And the first of the gateways below is how the local LiteLLM gateway is spoken to,
    # for an account made by any of litellm's ways: pi-ai's Chat Completions route to it,
    # which posts `/chat/completions` under the URL as it is handed.
    routes="openai-gateway",
    # Every gateway is somebody else's protocol, spoken by the runtime's own generic
    # adapter rather than by DeepSeek's. The stock `@deepseek-ai/dsh-llm-deepseek` does
    # post OpenAI chat completions, but in DeepSeek's dialect: put to a recording server
    # with the 0.1.1rc1 runtime, an agent nobody gave an effort still sent `thinking`,
    # `reasoning_effort` and `max_tokens: 256000`, which is a request an OpenAI-shaped
    # endpoint that is not DeepSeek's refuses. `@deepseek-ai/dsh-llm-pi-ai`, bundled in
    # the same runtime, is the harness's way of declaring a route by hand: a base URL, a
    # key variable, one of `openai-completions`, `openai-responses` or
    # `anthropic-messages`, and the models it serves -- and Gemini's own protocol through
    # pi-ai's `google` catalogue route with its base URL moved. The driver composes it
    # per way (`agent.py`), so every way below asks for the same URL and the same
    # key under the names the key way and the stock adapter already use: one URL for
    # `endpoint` to list models from and the fence to follow, one secret for the driver
    # to require. Each was put to a recording server through that runtime and seen to
    # arrive on its own path with the account's key -- `/chat/completions` and
    # `/responses` under a URL that ends in `/v1`, `/v1/messages` under one that does
    # not, `/models/{model}:streamGenerateContent` under one that ends in `/v1beta`,
    # each spelled as that vendor's own SDK takes its base URL.
    ways=(
        Way(
            name="key",
            about="a DeepSeek API key, from the platform",
            asks=(Asked(env="DEEPSEEK_API_KEY", about="the API key", secret=True),),
        ),
        Way(
            name="openai-gateway",
            about=(
                "an endpoint speaking OpenAI's API -- a proxy, a router, another vendor"
            ),
            # Chat Completions or Responses, which is one question rather than two ways:
            # the URL, the key and the models are the same either way, and the answer is
            # pi-ai's own name for the protocol, handed to the route unchanged -- so the
            # runtime refuses a third spelling when it boots rather than this guessing at
            # what one meant.
            asks=(
                Asked(env="DEEPSEEK_BASE_URL", about="where it is, as a URL"),
                Asked(env="DEEPSEEK_API_KEY", about="the key it takes", secret=True),
                Asked(
                    env="DSH_GATEWAY_API",
                    about="which API: openai-completions or openai-responses",
                    fixed="openai-completions",
                ),
            ),
        ),
        Way(
            name="anthropic-gateway",
            about=(
                "an endpoint speaking Anthropic's Messages API "
                "-- a proxy, a router, another vendor"
            ),
            asks=(
                Asked(env="DEEPSEEK_BASE_URL", about="where it is, as a URL"),
                Asked(env="DEEPSEEK_API_KEY", about="the key it takes", secret=True),
            ),
        ),
        Way(
            name="gemini-gateway",
            about=(
                "an endpoint speaking Gemini's API -- a proxy, a router, another vendor"
            ),
            asks=(
                Asked(env="DEEPSEEK_BASE_URL", about="where it is, as a URL"),
                Asked(env="DEEPSEEK_API_KEY", about="the key it takes", secret=True),
            ),
        ),
    ),
)
