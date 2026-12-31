"""The `hmz-daemon` of this release, as :mod:`hmz.cli.programs` looks for it: the SDK's."""

from __future__ import annotations

from hmz.sdk.frontend import daemon as found
from hmz.sdk.frontend import daemon_hint as hint
from hmz.sdk.frontend import programs

__all__ = ["BINARY", "found", "hint", "programs"]

#: The program's name.
BINARY = "hmz-daemon"
