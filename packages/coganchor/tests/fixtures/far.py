"""Stands in for `ssh`, `docker`, `container` and `srun`: what is sent "over there" runs here.

`common/controlled.rs` writes this into a directory on the front of `PATH`, once under each name.
Each writes its argv to `$FAKE_LOG`, a JSON object a line. Then a command for the host behind
`ssh` runs with `$FAKE_HOME` as its home, and one for a container or a job runs with its
`/tmp/hmz...` in `$FAKE_ROOT`, so that what is shipped and served there is real. `$FAKE_FAIL_SSH`,
say, has `ssh` refuse, saying that. `ssh -G`, which tells how ssh is configured, is answered by
the real ssh where `$FAKE_SSH_CONFIG_READER` names one, and is not written down.
"""

import json
import os
import sys
from pathlib import Path

TOOL = Path(sys.argv[0]).name
#: ssh's options that take a value; every other `-x` is a switch.
VALUED = set("BbcDEeFIiJLlmOoPpQRSWw")


def note() -> None:
    line = json.dumps({"tool": TOOL, "argv": sys.argv[1:]}) + "\n"
    with Path(os.environ["FAKE_LOG"]).open("a", encoding="utf-8") as log:
        log.write(line)
    if said := os.environ.get(f"FAKE_FAIL_{TOOL.upper()}"):
        sys.stderr.write(said + "\n")
        sys.exit(255)


def rooted(words: list[str]) -> list[str]:
    root = os.environ["FAKE_ROOT"]
    return [one.replace("/tmp/hmz", f"{root}/tmp/hmz") for one in words]


def ssh(args: list[str]) -> None:
    dump = False
    while args and args[0].startswith("-") and len(args[0]) > 1:
        flag = args.pop(0)
        dump = dump or flag == "-G"
        if flag[1] in VALUED and len(flag) == 2:
            args.pop(0)
    if dump:
        if real := os.environ.get("FAKE_SSH_CONFIG_READER"):
            os.execv(real, [real, *sys.argv[1:]])  # noqa: S606
        sys.stdout.write(f"hostname {args[0]}\ncontrolmaster false\n")
        return
    note()
    # The far side's own environment: its home, and none of this side's XDG directories.
    env = dict(os.environ, HOME=os.environ["FAKE_HOME"])
    for one in ("XDG_CACHE_HOME", "XDG_STATE_HOME"):
        env.pop(one, None)
    shell = env["SHELL"] = env.get("FAKE_SSH_SHELL", "/bin/sh")
    os.execve(shell, [shell, "-c", " ".join(args[1:])], env)  # noqa: S606


def contained(args: list[str]) -> None:
    note()
    if args.pop(0) != "exec":
        return
    env = dict(os.environ)
    while args[0].startswith("-"):
        flag = args.pop(0)
        if flag in ("-e", "--env"):
            name, _, value = args.pop(0).partition("=")
            env[name] = value
        elif flag in ("-w", "--workdir", "-u", "--user"):
            args.pop(0)
    argv = rooted(args[1:])
    if not argv[0].startswith("/"):
        argv.insert(0, "/usr/bin/env")
    os.execve(argv[0], argv, env)  # noqa: S606


def srun(args: list[str]) -> None:
    note()
    while args[0].startswith("--"):
        args.pop(0)
    # What `--export=HOME,USER` lets through, and where the test's own machine directory is.
    kept = ("TMPDIR", "XDG_RUNTIME_DIR", "HMZ_TESTS_ALONE")
    env = {one: os.environ[one] for one in kept if one in os.environ}
    env |= {"HOME": os.environ["FAKE_HOME"], "USER": "me"}
    argv = rooted(args)
    os.execve(argv[0], argv, env)  # noqa: S606


{"ssh": ssh, "srun": srun}.get(TOOL, contained)(sys.argv[1:])
