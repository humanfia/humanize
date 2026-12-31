"""What every test of the repository starts from: package-local, integration, and e2e alike.

`addopts` of the root `pyproject.toml` loads it, by `-p`, for every pytest started in the
repository and each of its workers. Nothing else keeps a test off the real home and runtime
directory of whoever runs it, which `tests/integration/test_core_suite.py` holds.

`tests/support/daemons.py` says which daemon is run; `tests/support/homes.py` keeps a test's
home, temp dir and sign-ins its own;
`tests/support/unit.py` applies offline stand-ins to every `tests/unit/` tree; and
`tests/support/integration.py` provides integration fixtures and process cleanup for every
`tests/integration/` tree. `packages/hmz-drivers/tests/support/client.py` keeps the Python client
of `coganchor`, which every package starts agents through, from what is outside a test.
"""

import os

# Before any plugin, and so before anything it or a test module imports, collects or
# starts: the login session's runtime directory is the one every `hmz` of this user shares,
# its controller and daemon in it, and nothing of a run may reach it. The suite's fixtures
# then give each test a machine directory of its own, under a temporary directory.
os.environ.pop("XDG_RUNTIME_DIR", None)

pytest_plugins = [
    "tests.support.daemons",
    "tests.support.homes",
    "tests.support.unit",
    "tests.support.integration",
    "packages.hmz-drivers.tests.support.client",
]
