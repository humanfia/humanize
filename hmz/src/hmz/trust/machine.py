"""Which machine this is, among the machines that mount one home."""

from __future__ import annotations

import contextlib
import re
import socket
import subprocess
import sys

__all__ = ["host", "machine_id"]

#: Where Linux keeps the id of the machine, written once when it was installed.
_MACHINE_ID = "/etc/machine-id"

#: The line of `ioreg` that holds a Mac's own id.
_PLATFORM_UUID = re.compile(r'"IOPlatformUUID"\s*=\s*"([^"]+)"')


def host() -> str:
    """This machine's host name, up to its first `.`."""
    return socket.gethostname().split(".")[0]


def machine_id() -> str:
    """What this machine is called among the machines that mount one home.

    Returns:
      The content of `/etc/machine-id` on Linux and the `IOPlatformUUID` on macOS, and the
      host name up to its first `.` elsewhere -- and where either cannot be read, as in a
      container that was given no machine id.
    """
    if sys.platform == "linux":
        with contextlib.suppress(OSError, UnicodeDecodeError):
            with open(_MACHINE_ID, encoding="ascii") as reading:  # noqa: PTH123
                said = reading.read().strip()
            if said:
                return said
    elif sys.platform == "darwin":
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            ran = subprocess.run(
                ["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                capture_output=True,
                text=True,
                check=True,
                timeout=10,
            )
            found = _PLATFORM_UUID.search(ran.stdout)
            if found:
                return found.group(1)
    return host()
