"""What is Grok Build's whichever command started it: `grok`, or a `cursor-agent` it installed."""

from __future__ import annotations

import os
from pathlib import Path

__all__ = ["AMBIENT", "CREDS", "HOME_DIR", "HOME_VAR", "HOSTS", "installed"]

#: Where it keeps itself: the variable that says so, and where it is where none does.
HOME_VAR = "GROK_HOME"
HOME_DIR = ".grok"

#: The OIDC issuer a sign-in is refreshed at, the chat proxy every turn goes to, and the API,
#: which is the key way's.
HOSTS = ("cli-chat-proxy.grok.com", "auth.x.ai", "api.x.ai")

#: The accounts it has signed into, keyed by the way each was signed in, and the tokens its MCP
#: servers handed back.
CREDS = ("auth.json", "mcp_credentials.json")

#: Every variable it takes an account from.
AMBIENT = (
    "GROK_AUTH",
    "GROK_AUTH_PATH",
    "GROK_AUTH_PROVIDER_COMMAND",
    "GROK_CLI_CHAT_PROXY_BASE_URL",
    "GROK_CODE_XAI_API_KEY",
    "GROK_DEFAULT_MODEL",
    "GROK_MODELS_BASE_URL",
    "GROK_MODELS_LIST_URL",
    "GROK_OAUTH2_CLIENT_ID",
    "GROK_OAUTH2_ISSUER",
    "GROK_OIDC_CLIENT_ID",
    "GROK_OIDC_ISSUER",
    # And the rest of what 1.0.46 takes an account from. The overlay pair is a config
    # layer rather than a credential, but it carries `[models] extra_headers`, which is
    # every request's headers -- a token in one is an account like any other. The OIDC
    # pair narrow the sign-in the issuer and client id above start, and the label and
    # the lifetime belong to the provider command. The protocol the gateways ask about
    # is Humanize's own rather than Grok Build's, and is here so that one exported in a
    # shell is not read as the answer an account gave.
    "GROK_AUTH_PROVIDER_LABEL",
    "GROK_AUTH_TOKEN_TTL",
    "GROK_CONFIG",
    "GROK_CONFIG_PATH",
    "GROK_GATEWAY_API_BACKEND",
    "GROK_OIDC_AUDIENCE",
    "GROK_OIDC_SCOPES",
    "GROK_XAI_API_BASE_URL",
    "XAI_API_KEY",
)

#: What of Grok Build's home is Grok Build itself: the native binary its npm launcher re-runs,
#: and the builds its own installer downloads and links its commands to.
_INSTALLED = ("bin", "downloads")


def installed(program: str, shebang: tuple[str, ...]) -> list[str]:
    """Where Grok Build keeps itself under its home, whichever program was started.

    Named whether or not it is there yet: its npm launcher fills `bin` on its first run.

    Args:
      program: The program started: its npm launcher, or a link into its home.
      shebang: The command its `#!` line names.

    Returns:
      Both directories, under `~/.grok` and under the home `GROK_HOME` names instead.
    """
    del program, shebang
    moved = Path(os.environ.get(HOME_VAR) or Path.home() / HOME_DIR)
    homes = (os.path.expanduser(f"~/{HOME_DIR}"), str(moved))  # noqa: PTH111
    return [
        os.path.join(home, one)  # noqa: PTH118
        for home in dict.fromkeys(homes)
        for one in _INSTALLED
    ]
