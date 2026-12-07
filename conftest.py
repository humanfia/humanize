"""What every test of the repository starts from, `hmz/tests` and `e2e` alike.

`hmz/tests/homes.py` keeps a test's home, daemon, temp dir and sign-ins its own. It is a
plugin rather than a conftest of either tree, so that one run of both loads it once.
"""

pytest_plugins = ["tests.homes"]
