# A script beside the crate's tests, not a module of any package.
"""Writes unit07_targets.json: what Python's transport makes of many target spellings.

Run from the repository root, and commit what it writes beside it:

    uv run python coganchor/tests/unit07_targets.py

`tests/unit07_targets.rs` reads the file and checks the Rust port makes the same of each:
the same spelling back, the same fields, the same road and the same refusals. Where coganchor
and the mirrors are kept on a target, and whether the cache is checked to be its user's
alone, is the Rust side's alone -- Python's road no longer ships anything -- so :func:`kept`
writes down what it is to answer.
"""

import json
import pathlib

from hmz.coganchor._internal.reach import ssh
from hmz.coganchor.transport import APPLE, EXEC, SLURM, Road, Target

# As the Rust side reads them: no connection reuse, whose control path is this machine's.
ssh.reused = lambda: False

SPELLINGS = [
    "local",
    "local:",
    "local:/w/real",
    "local:rel dir",
    "ssh://box",
    "ssh://box:2201",
    "ssh://me@box",
    "ssh://me@box:22",
    "ssh://me@jump@box:22",
    "ssh://@box",
    "ssh://box:0",
    "ssh://[::1]:22",
    "ssh://[::1]",
    "ssh://box:port",
    "ssh://",
    "ssh://:22",
    "ssh://box?F=/etc/ssh/cfg",
    "ssh://box?IdentityFile=~/.ssh/id_x&ProxyJump=me@jump:2222",
    "ssh://box?User=a%20b",
    "ssh://box?User=a+b",
    "ssh://box?ProxyCommand=ssh%20-W%20%25h:%25p%20jump",
    "ssh://box?IdentityFile=/a/id%20two&certificatefile=/a/id%20two&SendEnv=A%20B",
    "ssh://box?Opt=caf%C3%A9",
    "ssh://box?Opt=%C3",
    "ssh://box?Opt=x%zz",
    "ssh://box?Opt=a&b=c",
    "ssh://box?Opt=a&&b=c",
    "ssh://box?Opt=",
    "ssh://box?1Opt=x",
    "ssh://box?Op_t=x",
    "ssh://box?Opt=a%22b",
    "ssh://box?Opt=a%0Ab",
    "ssh://box?Opt=a=b",
    "ssh://box?Opt=x#frag",
    "ssh://box?",
    "ssh://-oProxyCommand=id",
    "ssh://-oProxyCommand=id:22",
    "ssh://-l@box",
    "ssh://me@-box",
    "ssh://box -v",
    "ssh://box\t:22",
    "ssh://box\0",
    "docker://--privileged",
    "docker://-u?user=0",
    "docker://c1 c2",
    "docker://c1@ssh://-oProxyCommand=id",
    "docker://c1@ssh://me@-oProxyCommand=id",
    "docker://c1@ssh://box -v",
    "apple-container://-u",
    "apple-container://c1 c2",
    "docker://c1",
    "docker://c1@local",
    "docker://c1@",
    "docker://@local",
    "docker://",
    "docker://c1@unix:///var/run/docker.sock",
    "docker://c1@unix://rel",
    "docker://c1@tcp://10.0.0.1:2375",
    "docker://c1@tcp://10.0.0.1:2376?tls=/certs",
    "docker://c1@tcp://10.0.0.1:2376?tls=certs",
    "docker://c1@tcp://10.0.0.1",
    "docker://c1@tcp://[::1]:2375",
    "docker://c1@ssh://me@daemon",
    "docker://c1@ssh://me@daemon:2222",
    "docker://c1@ssh://daemon/path",
    "docker://c1@ssh://@",
    "docker://c1@context:prod",
    "docker://c1@context:",
    "docker://c1@nowhere",
    "docker://c1?user=1000",
    "docker://c1?user=1000:1000",
    "docker://c1?user=me",
    "docker://c1?user=1&user=2",
    "docker://c1?env=A=1&env=B=two%20words",
    "docker://c1?env=1A=x",
    "docker://c1?env=A",
    "docker://c1?exec=tini&exec=--",
    "docker://c1?exec=",
    "docker://c1?exec=a%40b",
    "docker://c1?exec=a+b",
    "docker://c1?shell=sh",
    "docker://c1?user=1000&env=PATH=/x:/y&exec=nice@tcp://h:1",
    "docker://c1?user=1000@context:ci",
    "apple-container://box",
    "apple-container://",
    "apple-container://a/b",
    "apple-container://a@b",
    "apple-container://a?b",
    "slurm://12345",
    "slurm://12345?python=/opt/py/bin/python3",
    "slurm://12345?python=~/py/bin/python3",
    "slurm://12345?python=rel/python",
    "slurm://12345?python=/a%20b/python",
    "slurm://12345?python=/a&x=y",
    "slurm://12345?python=",
    "slurm://12x",
    "slurm://",
    "exec://t",
    "exec://t?",
    "exec://t?argv=/bin/run",
    "exec://t?argv=/bin/run&argv=--in&argv=a%20b&argv=a+b",
    "exec://t?argv=/bin/run&quote=1",
    "exec://t?argv=env&argv=A=1&argv=x%40y&cache=/c/hmz&mirrors=/c/m",
    "exec://t?argv=/bin/run&owned=1",
    "exec://t?argv=caf%C3%A9",
    "exec://host.name:1?argv=/bin/run",
    "exec://t?argv=",
    "exec://t?argv=a%0Ab",
    "exec://t?argv=a%00b",
    "exec://t?cache=rel",
    "exec://t?mirrors=~/m",
    "exec://t?cache=/a&cache=/b",
    "exec://t?quote=yes",
    "exec://t?quote=1",
    "exec://t?quote=1&argv=/x",
    "exec://t?argv=/x&cache=/a%24b",
    "exec://t?argv=/x&mirrors=/a%60b",
    "exec://t?argv=/x&cache=/a%5Cb",
    "exec://t?argv=/x&cache=/a%20b",
    "exec://t?owned=1&owned=1",
    "exec://t?shell=sh",
    "exec://t?argv",
    "exec://t?argv=a&&argv=b",
    "exec://",
    "exec://?argv=x",
    "exec://a/b",
    "exec://a@b",
    "exec://a#b",
    "tcp://127.0.0.1:7000",
    "tcp://host.example:1",
    "tcp://[::1]:7000",
    "tcp://host",
    "tcp://:7000",
    "tcp://host:",
    "http://x",
    "",
    "box",
    "SSH://box",
]


def kept(target: Target) -> dict[str, object]:
    """Where coganchor and the mirrors are kept on a target, and whether the cache is owned.

    The cache and the mirrors beside it in that user's XDG cache directory on a machine
    reached over ssh or srun, and on one reached through an `exec://` prefix unless it names
    them; under `/tmp` in a container, `-UID` after each for a docker target naming its user,
    the cache checked there as the user's alone, as `owned=1` makes an `exec://` target's;
    none on this machine.
    """
    remote = (
        "${XDG_CACHE_HOME:-$HOME/.cache}/hmz",
        "${XDG_CACHE_HOME:-$HOME/.cache}/hmz-mirrors",
    )
    said = dict(reversed(target.options))
    cache, mirrors, owned = "", "", False
    if target.scheme in ("ssh", SLURM):
        cache, mirrors = remote
    elif target.scheme == EXEC:
        cache = said.get("cache", remote[0])
        mirrors = said.get("mirrors", remote[1])
        owned = "owned" in said
    elif target.scheme in ("docker", APPLE):
        users = [value for key, value in target.options if key == "user"]
        own = f"-{users[-1].split(':')[0]}" if users else ""
        # A container's own `/tmp`, not this machine's.
        cache = f"/tmp/hmz{own}"
        mirrors = f"/tmp/hmz-mirrors{own}"
        owned = True
    return {"cache": cache, "mirrors": mirrors, "owned": owned}


def entry(spelling: str) -> dict[str, object]:
    """What Python's transport makes of one spelling, or the error it refuses it with."""
    try:
        target = Target.parse(spelling)
    except ValueError as error:
        return {"said": spelling, "error": str(error)}
    found: dict[str, object] = {
        "said": spelling,
        "describe": target.describe(),
        "scheme": target.scheme,
        "host": target.host,
        "port": target.port,
        "path": target.path,
        "options": [list(pair) for pair in target.options],
    }
    if target.scheme == "tcp":
        return found
    road = Road.to(target)
    found.update(kept(target))
    # A docker endpoint with ssh options names a shim under this machine's temporary
    # directory, which the Rust tests check on their own.
    if not (target.scheme == "docker" and target.endpoint.options):
        found["line"] = road.line(["prog", "a b", "it's"])
    return found


here = pathlib.Path(__file__).with_name("unit07_targets.json")
here.write_text(
    json.dumps([entry(one) for one in SPELLINGS], indent=1, ensure_ascii=False) + "\n"
)
