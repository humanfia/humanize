"""Runs a command in a sandbox of `env_driver.py`: `env_exec.py within <handle> -- <argv...>`."""

import os
import sys

if __name__ == "__main__":
    os.environ["SANDBOX"] = sys.argv[2]
    os.execvp(sys.argv[4], sys.argv[4:])  # noqa: S606 -- what it is for
