"""What a container does while the work comes and goes."""

from __future__ import annotations

__all__ = ["idling"]


def idling() -> list[str]:
    """What a container does while the turns come and go: nothing, for as long as it is let.

    The image needs no interpreter, `coganchor` being all that is shipped to it, so a `sleep`
    is all it does.

    Returns:
      The container's command.
    """
    return ["/bin/sh", "-c", "exec sleep 2147483647"]
