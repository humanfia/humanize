"""Puts the defects back that the tests of what git fetches are to show."""

import sys
from pathlib import Path

SRC = Path("packages/hmz-daemon/src")
GIT, SOURCE = "catalog/git.rs", "catalog/source.rs"
DEFECTS = [
    (GIT, "how == TAKEN", "how.is_empty()"),
    (GIT, '"--no-show-signature"', '"--show-signature"'),
    (GIT, '.env("GIT_ALLOW_PROTOCOL", ROADS)', '.env("GIT_ALLOWED", ROADS)'),
    (SOURCE, 'rest.starts_with("::") =>', 'rest.starts_with(":::") =>'),
    (SOURCE, '["https", "ssh", "file"]', '["https", "ssh", "file", "http", "git", "ftp"]'),
    ("catalog/placing.rs", "Self::waits(place, None, true)", "Self::waits(place, None, false)"),
    ("flow/skills.rs", "let _gives_up = given_up.clone().drop_guard();", ""),
    ("backup/git.rs", "ConnectTimeout=20", "ConnectTimeout=10"),
]
for file, was, now in DEFECTS:
    at = SRC / file
    text = at.read_text()
    assert text.count(was) == 1, (file, was, text.count(was))
    at.write_text(text.replace(was, now))
