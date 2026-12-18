"""What every test of the repository starts from, `hmz/tests` and `e2e` alike.

`hmz/tests/homes.py` keeps a test's home, daemon, temp dir and sign-ins its own. It is a
plugin rather than a conftest of either tree, so that one run of both loads it once.
"""

import os

# Before the plugin, and so before anything it or a test module imports, collects or
# starts: the login session's runtime directory is the one every `hmz` of this user shares,
# its controller and daemon in it, and nothing of a run may reach it. The suite's fixtures
# then give each test a machine directory of its own, under a temporary directory.
os.environ.pop("XDG_RUNTIME_DIR", None)

pytest_plugins = ["tests.homes"]
