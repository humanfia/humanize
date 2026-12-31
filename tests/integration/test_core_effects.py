"""What each program does outside itself, read from its source, against its unit's manifest.

A variable of the environment is written down with its name, in the source of a program or in a
shell script it holds, so that every name one asks for is one that
`protocol/<unit>/effects.yaml` declares, and every one it sets is one declared as written. So is a
program the daemon starts, where its name is written out as it is started. What a run does is held
where each unit runs.
"""

from __future__ import annotations

import ast
import re
from functools import cache
from pathlib import Path

import pytest
import yaml

from tests.support.core.constants import Source, read
from tests.support.core.variables import (
    REFUSED,
    built,
    named,
    named_in_node,
    named_in_python,
    named_in_rust,
    named_in_shell,
    sources,
)

ROOT = Path(__file__).resolve().parents[2]

#: The packages, with the units whose manifests they are held to.
PACKAGES = {
    "coganchor": ("coganchor",),
    "hmz": ("cli", "tui"),
    "hmz-connector": ("connector",),
    "hmz-daemon": ("daemon",),
    "hmz-desktop": ("desktop",),
    "hmz-drivers": ("envdriver", "harnessdriver"),
    "hmz-flowrt": ("flow",),
    "hmz-sdk-python": ("sdk",),
    "hmz-web": ("web",),
}

#: The parts of a package held to other units than the rest of it: `hmz.coganchor` starts the
#: program `coganchor` and speaks to it, and `hmz.tui` is what `hmz tui` opens.
PARTS = {
    "packages/hmz-drivers/_kit/hmz/coganchor/": ("coganchor",),
    "packages/hmz/src/hmz/tui/": ("tui",),
}

#: The modules of a package that run in a program of another's, by the units that judge them.
#: `hmz.coganchor.litellm_params` answers for the litellm harness driver, in its process; nothing
#: of `hmz.coganchor` itself imports it.
ELSEWHERE = {
    "packages/hmz-drivers/_kit/hmz/coganchor/litellm_params.py": ("harnessdriver",),
}

#: The functions that ask an environment that is no process's own, but what a turn of an account
#: is to run under, handed in. What they ask it for are the account's variables, which
#: `protocol/harnessdriver/effects.yaml` gives as `{account:variables}`.
HANDED = {
    "packages/hmz-drivers/_kit/hmz/coganchor/backends.py": ("reachable",),
    "packages/hmz-drivers/_kit/hmz/coganchor/homes.py": ("real",),
    "packages/hmz-drivers/_kit/hmz/coganchor/models.py": ("_pointed", "_secret"),
}

#: The variables that only some functions of a module read, which the packages hold a copy of
#: each: where nothing in a package calls those, its programs do not read them.
COPIED = {
    "places": {
        "HUMANIZE_HOME": ("former_homes", "location_environment"),
        "XDG_CACHE_HOME": ("cache", "location_environment"),
    },
    "unix": {"HUMANIZE_AICHAN_LINK": ("linked",)},
}

#: What a key that its source does not tell may be, all of it: each is judged by its name.
TOLD = {
    "packages/hmz-drivers/dsh/dsh_driver/skilling.py": {
        "<key>": ("DSH_HOME", "DSH_AGENTS_HOME", "DSH_BUNDLED_SKILL_DIR"),
    },
    "packages/hmz-drivers/_kit/hmz/harnessdrivers/_shared/opencode/opencode_agent.py": {
        "<named>": ("OPENCODE_CONFIG_CONTENT", "MIMOCODE_CONFIG_CONTENT"),
        "<type(self).configures>": (
            "OPENCODE_CONFIG_CONTENT",
            "MIMOCODE_CONFIG_CONTENT",
        ),
        "<type(self).permits>": ("OPENCODE_PERMISSION", "MIMOCODE_PERMISSION"),
        "<type(self).stores>": ("OPENCODE_DB", "MIMOCODE_DB"),
        "<f'{variable}_CONFIG'>": ("OPENCODE_CONFIG", "MIMOCODE_CONFIG"),
        "<f'{variable}_CONFIG_CONTENT'>": (
            "OPENCODE_CONFIG_CONTENT",
            "MIMOCODE_CONFIG_CONTENT",
        ),
    },
}

#: What a Rust source starts by a name written out there: with `Command` of the standard library or
#: of tokio, or with the daemon's own `Program`, which wraps one.
STARTED = re.compile(r"\b(?:Command|Program)::new\(\s*\"([^\"]*)\"")

_SUITES = "the names of two TLS suites"
_DROPPED = "left out of what is handed on, by its name, and neither read nor set"

#: What no manifest declares by its name, and why that is so. An entry that is so no more fails.
KNOWN = {
    "packages/hmz/src/hmz/cli/commands/account.py": {
        "<held>": "the variable `--env` names: `{arg:var}` of protocol/cli/effects.yaml",
    },
    "packages/hmz-drivers/grok/grok_driver/agent.py": {
        "XAI_API_KEY": "an account's own: `{account:variables}` of protocol/harnessdriver",
    },
    "packages/hmz-drivers/_kit/hmz/harnessdrivers/_shared/opencode/opencode_agent.py": {
        "<m[1]>": "what the configuration names: `{opencode:env}` of protocol/harnessdriver",
    },
    "packages/coganchor/src/anchor/sessions.rs": dict.fromkeys(
        (
            "DISPLAY", "HOSTNAME", "HOSTTYPE", "LOGNAME", "MACHTYPE", "MAIL", "OLDPWD",
            "OSTYPE", "SECURITYSESSIONID", "SHLVL", "USER", "WAYLAND_DISPLAY",
        ),
        _DROPPED,
    ),
    "packages/coganchor/src/cog/callbacks.rs": {
        "XXXXXX": "the end of a template of mkdtemp's",
    },
    "packages/coganchor/src/cog/said.cjs": {
        "NODE_OPTIONS": "what loads it: `{client:preload}` of protocol/coganchor",
    },
    "packages/coganchor/src/fence/bubblewrap.rs": {
        "ALL": "what `--cap-drop` is given",
    },
    "packages/coganchor/src/net/psk.rs": dict.fromkeys(
        ("TLS_AES_128_GCM_SHA256", "TLS_CHACHA20_POLY1305_SHA256"), _SUITES
    ),
    "packages/hmz-connector/src/net/psk.rs": dict.fromkeys(
        ("TLS_AES_128_GCM_SHA256", "TLS_CHACHA20_POLY1305_SHA256"), _SUITES
    ),
    "packages/hmz-daemon/src/catalogue/figures.rs": {
        "CLI": "a word at the end of a harness's name",
    },
    "packages/hmz-daemon/src/desk/each.sh": {"GREP_OPTIONS": _DROPPED},
    "packages/hmz-daemon/src/flow/worker.rs": {"HMZ_FLOW_CALLBACK": _DROPPED},
    "packages/hmz-daemon/src/harness/composing/hosts.rs": dict.fromkeys(
        (
            "KIMI_SEARCH_BASE_URL", "MOONSHOT_SEARCH_BASE_URL", "STENCIL_SEARCH_URL",
            "STENCIL_SPOTLIGHT_URL",
        ),
        "of a CLI's own environment: the host it names is left out of those the CLI may reach",
    ),
    "packages/hmz-daemon/src/harness/programs/starting.rs": {
        "HMZ_FLOW_CALLBACK": _DROPPED
    },
    "packages/hmz-daemon/src/hosts/outlasting.rs": {
        "HMZ_FLOW_CALLBACK": "of the flow workers left by a runner: `/proc/*/environ`",
    },
    "packages/hmz-daemon/src/plugins/python.rs": dict.fromkeys(
        ("PYTHONHOME", "PYTHONPATH"), _DROPPED
    ),
    "packages/hmz-daemon/src/reach/login.rs": dict.fromkeys(
        ("PWD", "OLDPWD", "SHLVL"), _DROPPED
    ),
    "packages/hmz-desktop/src-tauri/src/shell_env.rs": dict.fromkeys(
        ("PWD", "OLDPWD", "SHLVL"), _DROPPED
    ),
}  # fmt: skip


def test_the_names_a_source_holds_are_found() -> None:
    rust = """
        // std::env::var("TOLD") is not one.
        #[cfg(test)]
        mod tests;
        #[cfg(test)]
        pub(super) mod doubles;
        const LINK: &str = "HMZ_LINK";
        std::env::var_os("ASKED"); command.env(
            "GIVEN", "1").env_remove("TAKEN");
        #[cfg(test)]
        #[derive(Default)]
        struct Tested {
            held: bool,
        }
        const SCRIPT: &str = "export HELD=1 \\
            KEPT; A_FOR=$x git status; expected [B_NAME=]CLI";
        EnvFilter::try_from_default_env();
        #[cfg(test)] std::env::var("TESTED");
        #[cfg(all(test, unix))]
        fn tried(
            one: &str,
        ) {
            std::env::var("TRIED");
        }
        #[cfg(test)]
        use a::b; // for a test
        environment.insert("PUT".into(), one);
    """
    changed = {"GIVEN", "TAKEN", "HELD", "KEPT", "A_FOR", "PUT"}
    assert named_in_rust(rust) == (
        changed,
        {*changed, "HMZ_LINK", "ASKED", "RUST_LOG"},
    )
    assert built(rust)[1] == {"tests", "doubles"}
    python = """
import os
os.environ["A"], os.environ.get("B"), os.getenv("C"), "D" in os.environ
{}.get("E"), {}["F"], "G" in {}
os.environ["H"] = os.environ.pop("I")
del os.environ["J"]
env = {**os.environ, "K": "1"}
env["L"] = env.get("M")
other, third = dict(os.environ), {**env}
other = os.environ.copy()
other.setdefault("N", "1")
typed: dict[str, str] = dict(os.environ, O="1")
again = dict(typed)
again["P"] = "1"
os.environ.update({"Q": "1"}, R="1")
os.environ |= {"S": "1"}
start(env=os.environ | {"T": "1"} | {"U": "1"})
none = {"V": "1"} | {"W": "1"}
none["X"] = "1"
"""
    changed = {*"HIJKLNOPQRSTU"}
    assert named_in_python(Source(python)) == (
        changed,
        {*changed, "A", "B", "C", "D", "M"},
    )
    shell = """
# export TOLD=1
q=$1; export LC_ALL=C one GIT_PAGER='a b' two
( export RIPGREP_CONFIG_PATH=/dev/stdin; rg )
GIT_DIR="$q" git status; shut='GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL='
while IFS= read -r f; do echo "$TMPDIR/${TMPDIR#/}"; done
TZ=UTC date; at=1 PATH=/x:$q HOME=/ cmd && LANG=C sort --key=KEY=1
unset GIT_OBJECT_DIRECTORY EDITOR
"""
    changed = {
        "LC_ALL", "one", "GIT_PAGER", "two", "RIPGREP_CONFIG_PATH", "GIT_DIR",
        "GIT_NO_LAZY_FETCH", "GIT_ALLOW_PROTOCOL", "TZ", "PATH", "LANG", "HOME",
        "GIT_OBJECT_DIRECTORY", "EDITOR",
    }  # fmt: skip
    assert named_in_shell(shell) == (changed, {*changed, "TMPDIR"})


def test_a_name_a_rust_source_lists_is_found() -> None:
    rust = """
        const ONE: &'static str = "ONE";
        static TWO: &str =
            "TWO";
        const SOME: [&str; 3] = [
            "THREE", // and a remark
            "BEGINS_", "small",
        ];
        for name in ["FOUR", "FIVE"] { command.env(name, "1"); }
        command.envs([("SIX", one), ("SEVEN", "NO")]);
        sh.arg("-c").arg("cd ${EIGHT:-/}; $1 $small $PWD");
        let none = ["NONE"];
    """
    changed = {"SIX", "SEVEN"}
    listed = {"ONE", "TWO", "THREE", "FOUR", "FIVE", "EIGHT"}
    assert named_in_rust(rust) == (changed | {"NO"}, {*changed, *listed, "NO"})


def test_a_name_python_reads_by_another_name_is_found() -> None:
    python = """
import os
from hmz.sdk._internal.reach.unix import LINK
_ONE = "ONE"
_SOME = ("TWO", _THREE)
_THREE = "THREE"
_KINDS = {"a": ("FOUR", 1), "b": ("FIVE", 2)}
_SET: str = "SIX"

def _made():
    return {"SEVEN": 1, **{f"{one}_X": 1 for one in ("EIGHT", "NINE")}}

def reads(kind, given, environ):
    os.environ.get(_ONE), os.environ[LINK]
    for name in _SOME:
        os.environ.pop(name)
    held, at = _KINDS[kind]
    environ.get(held)
    copy = {name: os.environ.get(name) for name in (*_made(), "TEN")}
    {**os.environ, _SET: "1"}
    own = {name: said for name, said in os.environ.items() if name != "UNSEEN"}
    own["ELEVEN"] = own.get(given)
    os.environ[given.name] = environ.get(f"{given}_X")

def other(own, copies: dict[str, Any]):
    own["TWELVE"]
    copies = dict(copies)
    copies["NONE"]

def another():
    own = {}
    own["NONE"]
"""
    changed = {"TWO", "THREE", "SIX", "ELEVEN", "<given.name>"}
    asked = {
        "ONE", "HUMANIZE_AICHAN_LINK", "FOUR", "FIVE", "SEVEN", "EIGHT_X", "NINE_X",
        "TEN", "TWELVE", "<given>", "<f'{given}_X'>",
    }  # fmt: skip
    assert named_in_python(Source(python)) == (changed, changed | asked)


def test_a_name_handed_to_what_asks_for_it_is_found() -> None:
    """In Rust: to a function or a closure, itself or through another, one or several at once."""
    rust = """
fn full(name: &str) -> Option<PathBuf> {
    env::var_os(name).filter(|one| !one.is_empty())
}
pub fn based(name: &str, under: &str) -> PathBuf {
    full(name).unwrap_or_else(|| home().join(under))
}
fn told(name: &str) {
    println!("{name}");
}
fn asks(env: &Env) {
    let held = |name| std::env::var_os(name).is_some();
    held("ONE"), full("TWO"), based(
        "THREE", "NONE"), told("NONE"), elsewhere("NONE");
    ["FOUR", "FIVE"].map(full);
    ["SIX", "SEVEN"]
        .iter()
        .find_map(|name| env.get(OsStr::new(name)));
    ["MB", "GB"].into_iter().peekable(); full("EIGHT");
}
"""
    asked = {"ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT"}
    assert named_in_rust(rust) == (set(), asked)
    assert named_in_rust('based("ONE", "");') == (set(), set())
    assert named_in_rust('based("ONE", "");', {"based"}) == (set(), {"ONE"})
    connector = {
        name for _, held in named([*sources("hmz-connector")]) for name in held.all
    }
    assert {"HOME", "XDG_CONFIG_HOME", "PATH"} <= connector


def test_a_name_is_found_by_whatever_way_it_is_said() -> None:
    rust = """
command.envs(HashMap::from([("ONE", one), ("TWO", two)]));
command.envs(std::collections::BTreeMap::from([("THREE", one)]));
let said = held.get("FOUR").or(held.get("small"));
"""
    given = {"ONE", "TWO", "THREE"}
    assert named_in_rust(rust) == (given, {*given, "FOUR"})
    python = """
from os import environ as e, getenv as g, putenv as p
e["ONE"], e.get("TWO"), g("THREE")
e["FOUR"] = "1"
p("FIVE", "1")
os.putenv("SIX", "1"), os.unsetenv("SEVEN")
os.environb.get(name)
subprocess.run(["x"], env={"EIGHT": "1"})
run(other={"NONE": "1"})
"""
    given = {"FOUR", "FIVE", "SIX", "SEVEN", "EIGHT"}
    assert named_in_python(Source(python)) == (
        given,
        {*given, "ONE", "TWO", "THREE", "<name>"},
    )


def test_a_name_in_a_script_python_holds_is_found() -> None:
    python = '''
"""Of `$NONE`,

and more."""
_ASKED = """
shell=${ONE:-/bin/sh}; one=1; echo $one $small
"""
start(["sh", "-c", "echo $TWO; THREE_X=1 cmd"], "say $NONE")
'''
    asked = {"ONE", "TWO", "THREE_X"}
    assert named_in_python(Source(python)) == (set(), asked)


def test_a_name_put_into_the_environment_of_a_turn_is_found() -> None:
    python = """
class One(Agent):
    def _environment(self):
        environment = dict(super()._environment())
        environment["ONE"] = "1"
        return environment

class Two(Agent):
    def _environment(self):
        return {**super()._environment(), "TWO": "1"}

    def environment(self):
        if bare:
            return {"THREE": "1"}
        held: dict[str, str] = {"FOUR": "1"}
        held["FIVE"] = "1"
        return held

    def other(self):
        held = {"NONE": "1"}
        held["NONE"] = "1"
        return held
"""
    changed = {"ONE", "TWO", "THREE", "FOUR", "FIVE"}
    assert named_in_python(Source(python)) == (changed, changed)


def test_a_name_a_program_of_node_s_uses_is_found() -> None:
    node = """
// process.env.NONE
const AT = "ONE";
const NONE = "NONE";
const held = process.env[AT] || process.env.TWO || process.env["THREE"];
if (process.env.FOUR === "1") {
  process.env[AT] = "1";
  delete process.env.FIVE;
}
process.env[given];
"""
    changed = {"ONE", "FIVE"}
    assert named_in_node(node) == (
        changed,
        {*changed, "TWO", "THREE", "FOUR", "<given>"},
    )


def test_a_script_is_let_off_its_own_names_and_what_a_shell_writes() -> None:
    """And no others.

    A small name goes from a script to its own shells, and no manifest has a form for it, but only
    where the script sets it first. `PWD` is the shell's own once the script has gone to a
    directory, but not before, nor where only a subshell or a function goes.
    """
    nothing: tuple[set[str], set[str]] = (set(), set())
    for script in (
        REFUSED,
        "one=1; export one; sh -c 'echo $one'",
        "read -r _ one two <x; export one two=2",
        "for one in a b; do export one; done",
        "for one do echo ${one%/} $1 $#; done",
        'cd -- "$1"\nat=$PWD/$OLDPWD',
    ):
        assert named_in_shell(script) == nothing, script
    for script, exported, used in (
        ("export one", {"one"}, set[str]()),
        ("export one; one=1", {"one"}, set[str]()),
        ("one_more=1; export one", {"one"}, set[str]()),
        ('echo "$one"', set[str](), {"one"}),
        ("echo ${one:-}\n# one=1", set[str](), {"one"}),
        ("awk -v one=1 '{}'; echo $one", set[str](), {"one"}),
        ("at=$PWD\ncd /", set[str](), {"PWD"}),
        ('echo "$PWD is not in a git worktree"', set[str](), {"PWD"}),
        (f"{REFUSED}; at=$PWD", set[str](), {"PWD"}),
        ("at=$(cd / && pwd)/$PWD", set[str](), {"PWD"}),
        ("goes() {\n  cd /\n}\necho $OLDPWD", set[str](), {"OLDPWD"}),
        ("cd /\nPWD_TOO=1; echo $HOME", {"PWD_TOO"}, {"HOME"}),
    ):
        assert named_in_shell(script) == (exported, exported | used), script


def test_a_script_is_read_in_each_string_it_is_put_into(tmp_path: Path) -> None:
    one, two = tmp_path / "one.sh", tmp_path / "two.sh"
    one.write_text("echo $PWD $its $no $two\nexport its\n")
    two.write_text("two=1\n")
    source = tmp_path / "source.rs"
    goes = """
macro_rules! goes {
    () => {
        concat!("its=1", r#"
cd /
"#)
    };
}
"""
    whole = 'const WHOLE: &str = concat!(goes!(), include_str!("one.sh"), "own");\n'
    bare = 'const BARE: &str = include_str!("one.sh");\n'
    tested = "#[cfg(test)]\n" + bare
    paths = [one, source, two]
    for text, found in (
        (goes + whole, {"no"}),
        (goes + whole + tested, {"no"}),
        (goes + whole + bare, {"PWD", "its", "no"}),
        (goes + bare, {"PWD", "its", "no"}),
        ("", {"PWD", "its", "no"}),
    ):
        source.write_text(text)
        seen = {name for path, held in named(paths) for name in held.all if path == one}
        assert seen == found, text


def test_a_script_may_use_what_those_of_the_module_above_it_set(tmp_path: Path) -> None:
    said = {
        "over.sh": "far=1\n",
        "desk/git.sh": "root=1\n",
        "desk/discarding/looks.sh": 'echo "$root" "$far" "$beside"\n',
        "envs/other.sh": "beside=1\n",
    }
    for name, text in said.items():
        at = tmp_path / name
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(text)
    looks = tmp_path / "desk/discarding/looks.sh"
    seen = {
        name
        for path, held in named([tmp_path / one for one in said])
        for name in held.all
        if path == looks
    }
    assert seen == {"far", "beside"}


@cache
def _undeclared(package: str, *, handed: bool = False) -> frozenset[tuple[str, str]]:
    """What the sources of a package name and their manifests do not, each with its file.

    Args:
      package: The package.
      handed: Whether with what the functions of `HANDED` ask for.
    """
    declared: dict[str, set[str]] = {}
    written: dict[str, set[str]] = {}
    for unit in {
        *PACKAGES[package],
        *(one for units in PARTS.values() for one in units),
        *(one for units in ELSEWHERE.values() for one in units),
    }:
        manifest = yaml.safe_load(
            (ROOT / "protocol" / unit / "effects.yaml").read_text()
        )
        written[unit] = {*manifest["env"]["write"]}
        declared[unit] = {*manifest["env"]["read"]} | written[unit]
    found: set[tuple[str, str]] = set()
    passed = {} if handed else {ROOT / at: one for at, one in HANDED.items()}
    for path, held in named([*sources(package)], passed):
        at = path.relative_to(ROOT).as_posix()
        part = (units for under, units in PARTS.items() if at.startswith(under))
        units = ELSEWHERE.get(at) or next(part, PACKAGES[package])
        told = TOLD.get(at, {})
        reads, sets = (
            {name for one in names for name in told.get(one, (one,))}
            for names in (held.all, held.set)
        )
        known = {name for unit in units for name in declared[unit]}
        writes = {name for unit in units for name in written[unit]}
        found |= {(name, at) for name in reads - known - {"CARGO_PKG_VERSION"}}
        found |= {
            (f"{name}, set and declared as read alone", at)
            for name in sets & known - writes
        }
    return frozenset(found)


def _calls(package: str, module: str, functions: tuple[str, ...]) -> set[str]:
    """The sources of a package that name one of those functions of a module of its own."""
    found: set[str] = set()
    for path in sources(package):
        if path.suffix != ".py":
            continue
        for node in read(path).nodes:
            match node:
                case ast.ImportFrom(module=of, names=names):
                    named = (of or "").split(".")[-1] == module and {
                        one.name for one in names
                    } & {*functions, "*"}
                case ast.Attribute(value=of, attr=name):
                    named = (
                        ast.unparse(of).split(".")[-1] == module and name in functions
                    )
                case ast.Name(id=name):
                    named = path.stem == module and name in functions
                case _:
                    continue
            if named:
                found.add(path.relative_to(ROOT).as_posix())
    return found


def _let_off(package: str) -> set[tuple[str, str]]:
    """What a package's copies of a module name in functions that nothing in it calls."""
    return {
        (name, path.relative_to(ROOT).as_posix())
        for path in sources(package)
        if path.suffix == ".py" and "_internal" in path.parts
        for name, functions in COPIED.get(path.stem, {}).items()
        if not _calls(package, path.stem, functions)
    }


@pytest.mark.parametrize("package", PACKAGES)
def test_a_program_names_no_variable_its_manifest_does_not(package: str) -> None:
    """INV-DAEMON-001 and INV-SDK-001, of the environment."""
    known = {(name, at) for at, names in KNOWN.items() for name in names}
    left = _undeclared(package) - known - _let_off(package)
    said = "\n".join(f"{name}: {at}" for name, at in sorted(left))
    assert not left, (
        f"the source of {package} (the programs of protocol/"
        f"{', protocol/'.join(PACKAGES[package])}) reads or sets what none of their "
        f"effects.yaml declares, or by a key its source does not tell:\n{said}"
    )


def test_what_a_program_is_let_off_is_still_so() -> None:
    """Each entry of the tables above is of something a source holds and no manifest declares."""
    found = {one for package in PACKAGES for one in _undeclared(package)}
    known = {(name, at) for at, names in KNOWN.items() for name in names}
    assert known <= found
    assert not {name for name, _ in found} & {
        name for told in TOLD.values() for name in told
    }
    packages = {Path(at).parts[1] for at in HANDED}
    within = {
        one for package in packages for one in _undeclared(package, handed=True)
    } - found
    assert {at for _, at in within} == {*HANDED}
    for at, told in TOLD.items():
        path = ROOT / at
        assert {*told} <= named_in_python(read(path)).all, at


def test_a_module_that_runs_in_a_program_of_another_package_runs_in_none_of_its_own() -> (
    None
):
    for at in ELSEWHERE:
        path = ROOT / at
        package = path.relative_to(ROOT / "packages").parts[0]
        # Of the part that it is in, where that is held apart from the package's others.
        within = next((ROOT / under for under in PARTS if at.startswith(under)), ROOT)
        beside = [one for one in sources(package) if one.is_relative_to(within)]
        assert path in beside
        for one in beside:
            assert one == path or path.stem not in one.read_text(), one


def test_a_function_of_a_copied_module_is_seen_where_it_is_called() -> None:
    former = COPIED["places"]["HUMANIZE_HOME"]
    assert _calls("hmz", "places", former) == {
        "packages/hmz/src/hmz/cli/_internal/migration/__init__.py"
    }
    assert _calls("hmz-sdk-python", "unix", COPIED["unix"]["HUMANIZE_AICHAN_LINK"]) == {
        "packages/hmz-sdk-python/src/hmz/sdk/client.py"
    }


def _started(source: str) -> set[str]:
    """The programs Rust source starts by a name written out, those of tests left out."""
    return {*STARTED.findall(built(source)[0])}


def test_a_program_a_rust_source_starts_is_found() -> None:
    rust = """
        // Command::new("told") is not one.
        let mut one = Command::new("one");
        let two = std::process::Command::new(
            "/usr/bin/two",
        );
        Program::new("three").args(["four"]).runs(PATIENCE);
        Command::new(program); Command::new(&argv[0]);
        #[cfg(test)]
        mod tests {
            fn runs() {
                Command::new("tested");
            }
        }
    """
    assert _started(rust) == {"one", "/usr/bin/two", "three"}


def test_the_daemon_starts_no_program_its_manifest_does_not_name() -> None:
    """INV-DAEMON-001, of the programs its Rust source starts by a name written out.

    One started by what a variable or a constant holds is not seen here. What the daemon's shell
    scripts start is held in `test_core_scripts.py`.
    """
    manifest = yaml.safe_load((ROOT / "protocol/daemon/effects.yaml").read_text())
    started = {
        (program, path.relative_to(ROOT).as_posix())
        for path in sources("hmz-daemon")
        if path.suffix == ".rs"
        for program in _started(path.read_text())
    }
    left = {one for one in started if one[0] not in manifest["subprocess"]["exec"]}

    assert {"git", "getent", "wslpath"} <= {program for program, _ in started}
    assert not left, "\n".join(f"{program}: {at}" for program, at in sorted(left))
