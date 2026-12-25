"""Remote `flow_env` worker entry point (`python -m hmz.flows.worker --flow <ref>`)."""

from __future__ import annotations

import argparse
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the remote flow worker."""
    parser = argparse.ArgumentParser(
        prog="python -m hmz.flows.worker",
        description="Remote flow worker launched via coganchor node --cap flow.",
    )
    parser.add_argument(
        "--flow",
        required=True,
        help="Flow reference to execute in this remote worker.",
    )
    return parser.parse_args(list(argv) if argv is not None else None)


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for `python -m hmz.flows.worker`."""
    parse_args(argv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
