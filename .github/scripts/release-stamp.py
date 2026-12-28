#!/usr/bin/env python3
"""Gives every Python package the version `PEP440`, and pins each to the others at that version."""

import os
import re
from pathlib import Path

pep440 = os.environ["PEP440"]
first_party = {
    "hmz-flowrt",
    "hmz-coganchor",
    "hmz-drivers",
    "hmz-daemon",
    "hmz-cli",
    "hmz-tui",
    "hmz-sdk",
    "hmz-web",
}
for toml in sorted(Path("packages").glob("hmz*/pyproject.toml")):
    text = toml.read_text()
    updated, count = re.subn(
        r'^version = "0\.0\.0"$',
        f'version = "{pep440}"',
        text,
        count=1,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise SystemExit(f'{toml}: expected version = "0.0.0"')
    lines = []
    for written in updated.splitlines(keepends=True):
        line = written
        if not line.lstrip().startswith("name = "):
            for dep in first_party:
                line = re.sub(
                    rf'"{re.escape(dep)}(\[[^\]]+\])?"',
                    lambda m, d=dep: f'"{d}{m.group(1) or ""}=={pep440}"',
                    line,
                )
        lines.append(line)
    toml.write_text("".join(lines))
