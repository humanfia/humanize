//! What of this machine stays with the program a turn starts here: Humanize's own paths, the
//! program, what runs it and what its package brings, whatever the program is. Each case sets
//! `HOME` and `PATH`, which are the process's, so the cases take turns.

use std::ffi::OsString;
use std::fs;
use std::os::unix::fs::{PermissionsExt, symlink};
use std::path::{Path, PathBuf};
use std::sync::{Mutex, MutexGuard};

use coganchor::cog::program::{OWN, Resolved, XDG_HOMES, resolve as resolved};

#[path = "common/alone.rs"]
mod alone;

static ENV: Mutex<()> = Mutex::new(());

/// A resolved scratch root with its own `HOME` and an empty `PATH`, held for the case.
struct Root {
    _dir: tempfile::TempDir,
    at: PathBuf,
    _turn: MutexGuard<'static, ()>,
}

impl Root {
    fn new() -> Root {
        let turn = ENV.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        let dir = tempfile::tempdir().unwrap();
        let at = fs::canonicalize(dir.path()).unwrap();
        fs::create_dir(at.join("home")).unwrap();
        set("HOME", &at.join("home"));
        set("PATH", &at.join("empty"));
        for one in XDG_HOMES {
            // SAFETY: as in `set`.
            unsafe { std::env::remove_var(one) };
        }
        Root {
            _dir: dir,
            at,
            _turn: turn,
        }
    }

    fn path(&self, below: &str) -> PathBuf {
        self.at.join(below)
    }

    fn s(&self, below: &str) -> String {
        self.path(below).to_str().unwrap().to_owned()
    }
}

fn set(name: &str, value: &Path) {
    // SAFETY: every case that reads or writes the environment holds `ENV`.
    unsafe { std::env::set_var(name, value) };
}

fn set_path(directories: &[PathBuf]) {
    let joined = std::env::join_paths(directories).unwrap();
    set("PATH", Path::new(&joined));
}

fn program(at: &Path, first: &str) -> PathBuf {
    fs::create_dir_all(at.parent().unwrap()).unwrap();
    fs::write(at, format!("{first}exit 0\n")).unwrap();
    fs::set_permissions(at, fs::Permissions::from_mode(0o755)).unwrap();
    at.to_owned()
}

fn argv(all: &[&str]) -> Vec<OsString> {
    all.iter().map(OsString::from).collect()
}

/// A program whose work is nowhere near it.
fn resolve(argv: &[OsString]) -> std::io::Result<Resolved> {
    resolved(argv, &["/srv/work"])
}

fn has(found: &Resolved, path: &Path) -> bool {
    found.programs.iter().any(|one| Path::new(one) == path)
}

#[test]
fn resolve_refuses_no_command_and_an_agent_that_is_not_there() {
    let root = Root::new();
    let none = resolve(&[]).unwrap_err();
    assert_eq!(none.kind(), std::io::ErrorKind::InvalidInput);
    assert!(none.to_string().contains("no agent command"));
    for command in ["claude", "/nowhere/claude"] {
        let error = resolve(&argv(&[command])).unwrap_err();
        assert_eq!(error.kind(), std::io::ErrorKind::NotFound);
        assert_eq!(error.to_string(), format!("{command}: not found on PATH"));
    }
    drop(root);
}

/// What a harness keeps is for whoever starts the turn to name: a program's name says nothing.
#[test]
fn resolve_keeps_humanizes_own_here_and_no_state_of_any_harness() {
    let root = Root::new();
    let program = program(&root.path("bin/claude"), "#!/bin/sh\n");
    set_path(&[root.path("bin")]);

    let found = resolve(&argv(&["claude", "-p", "hi"])).unwrap();

    assert_eq!(found.program, program);
    assert_eq!(found.argv, argv(&[program.to_str().unwrap(), "-p", "hi"]));
    let own = [
        ".cache/hmz",
        ".cache/humanize",
        ".config/hmz",
        ".hmz",
        ".local/share/hmz",
        ".local/state/hmz",
    ];
    assert_eq!(own.len(), OWN.len());
    assert_eq!(found.own, own.map(|one| root.s(&format!("home/{one}"))));
    // And the interpreter it names outright.
    assert_eq!(found.programs, ["/bin/sh", program.to_str().unwrap()]);
}

#[test]
fn resolve_keeps_humanizes_own_wherever_xdg_moves_it() {
    let root = Root::new();
    program(&root.path("bin/claude"), "#!/bin/sh\n");
    set_path(&[root.path("bin")]);
    for (one, under) in XDG_HOMES.iter().zip(["conf", "data", "state", "cache"]) {
        set(one, &root.path(under));
    }
    // A relative one is no XDG directory at all.
    set("XDG_STATE_HOME", Path::new("relative/state"));

    let found = resolve(&argv(&["claude"])).unwrap();

    for under in ["conf", "data", "cache"] {
        assert!(
            found.own.contains(&root.s(&format!("{under}/hmz"))),
            "{under}"
        );
    }
    assert!(!found.own.iter().any(|one| one.contains("relative")));
    // And the defaults still, where an earlier process may have left something.
    assert!(found.own.contains(&root.s("home/.local/state/hmz")));
    for one in XDG_HOMES {
        // SAFETY: as in `set`.
        unsafe { std::env::remove_var(one) };
    }
}

#[test]
fn resolve_follows_a_link_to_the_real_program() {
    let root = Root::new();
    let real = program(&root.path("real/grok"), "#!/bin/sh\n");
    fs::create_dir(root.path("bin")).unwrap();
    symlink(&real, root.path("bin/grok")).unwrap();
    set_path(&[root.path("bin")]);

    let found = resolve(&argv(&["grok"])).unwrap();

    assert_eq!(found.program, real);
    assert_eq!(found.argv, argv(&[&root.s("bin/grok")]));
    assert!(has(&found, &real));
    assert!(has(&found, &root.path("bin/grok")));
}

#[test]
fn resolve_takes_a_path_as_it_is_written() {
    let root = Root::new();
    let program = program(&root.path("elsewhere/kimi"), "#!/bin/sh\n");
    let found = resolve(&argv(&[program.to_str().unwrap(), "--yolo"])).unwrap();
    assert_eq!(found.argv, argv(&[program.to_str().unwrap(), "--yolo"]));
}

#[test]
fn an_env_shebang_claims_every_place_the_interpreter_could_be() {
    let root = Root::new();
    program(&root.path("bin/qwen"), "#!/usr/bin/env node\n");
    let node = program(&root.path("tools/node"), "#!/bin/sh\n");
    set_path(&[root.path("bin"), root.path("tools")]);

    let found = resolve(&argv(&["qwen"])).unwrap();

    assert!(has(&found, Path::new("/usr/bin/env")));
    assert!(has(&found, &root.path("bin/node"))); // a miss, kept here too
    assert!(has(&found, &node));
}

#[test]
fn an_env_shebang_reads_past_flags_and_variables() {
    for shebang in [
        "#!/usr/bin/env -S node --flag\n",
        "#!/usr/bin/env FOO=1 node\n",
    ] {
        let root = Root::new();
        program(&root.path("bin/pi"), shebang);
        set_path(&[root.path("bin")]);
        assert!(has(
            &resolve(&argv(&["pi"])).unwrap(),
            &root.path("bin/node")
        ));
    }
}

#[test]
fn an_env_shebang_naming_a_path_keeps_that_path() {
    let root = Root::new();
    program(
        &root.path("bin/pi"),
        &format!("#!/usr/bin/env {}/opt/node\n", root.at.display()),
    );
    set_path(&[root.path("bin")]);
    assert!(has(
        &resolve(&argv(&["pi"])).unwrap(),
        &root.path("opt/node")
    ));
}

#[test]
fn an_npm_package_keeps_the_programs_beside_its_own() {
    let root = Root::new();
    let package = root.path("lib/node_modules/@x/mimo/bin");
    let launcher = program(&package.join("mimo"), "#!/bin/sh\n");
    let native = program(&package.join(".mimocode"), "#!/bin/sh\n");
    fs::write(package.join("README"), "not a program").unwrap();
    let shims = root.path("lib/node_modules/.bin");
    fs::create_dir(&shims).unwrap();
    symlink(&launcher, shims.join("mimo")).unwrap();
    set_path(std::slice::from_ref(&shims));

    let found = resolve(&argv(&["mimo"])).unwrap();

    assert!(has(&found, &launcher));
    assert!(has(&found, &native));
    assert!(!has(&found, &package.join("README")));
}

#[test]
fn a_program_outside_a_package_keeps_no_neighbours() {
    let root = Root::new();
    program(&root.path("bin/pi"), "#!/bin/sh\n");
    let neighbour = program(&root.path("bin/other"), "#!/bin/sh\n");
    set_path(&[root.path("bin")]);
    assert!(!has(&resolve(&argv(&["pi"])).unwrap(), &neighbour));
}

/// An npm package of the launcher `name`, started by a link to it, as npm installs one.
fn installed(root: &Root, package: &str, launcher: &str, name: &str) -> PathBuf {
    let modules = root.path("lib/node_modules");
    let launcher = program(
        &modules.join(package).join(launcher),
        "#!/usr/bin/env node\n",
    );
    fs::create_dir(root.path("bin")).unwrap();
    symlink(launcher, root.path("bin").join(name)).unwrap();
    set_path(&[root.path("bin")]);
    modules
}

/// The program that a launcher starts is in its package, or in one of the machine's own kind
/// that is installed beside the package or under it, with the helpers that go by its name.
#[test]
fn a_package_keeps_the_programs_that_go_by_the_commands_name() {
    for (package, launcher, native) in [
        ("@mimo-ai/cli", "mimo.js", "@mimo-ai/cli/vendor/mimo"),
        ("plain", "bin/mimo.js", "plain-linux-x64/bin/mimo"),
        (
            "plain",
            "bin/mimo.js",
            "plain/node_modules/plain-linux-x64/mimo",
        ),
        (
            "@x/mimo",
            "bin/mimo.js",
            "@x/mimo-linux-arm64/vendor/arm/bin/mimo",
        ),
        (
            "@x/mimo",
            "bin/mimo.js",
            "@x/mimo/node_modules/@x/mimo-linux-x64/mimo",
        ),
    ] {
        let root = Root::new();
        let modules = installed(&root, package, launcher, "mimo");
        let native = program(&modules.join(native), "");
        let helper = program(&native.with_file_name("mimo-code-host"), "");
        let windows = program(&native.with_file_name("mimo.exe"), "");
        let other = program(&native.with_file_name("rg"), "");
        let alike = program(&native.with_file_name("mimosa"), "");
        let text = native.with_file_name("mimo.md");
        fs::write(&text, "not a program").unwrap();

        let found = resolve(&argv(&["mimo"])).unwrap();

        for one in [&native, &helper, &windows] {
            assert!(has(&found, one), "{one:?}: {found:?}");
        }
        for one in [&other, &alike, &text] {
            assert!(!has(&found, one), "{one:?}: {found:?}");
        }
        let mut sorted = found.programs.clone();
        sorted.sort();
        sorted.dedup();
        assert_eq!(found.programs, sorted);
    }
}

#[test]
fn what_is_in_no_package_of_the_program_goes_to_the_work() {
    let root = Root::new();
    let modules = installed(&root, "@x/mimo", "bin/mimo.js", "mimo");
    let elsewhere = program(&root.path("elsewhere/mimo"), "");
    let linked = modules.join("@x/mimo/vendor/mimo");
    fs::create_dir(linked.parent().unwrap()).unwrap();
    symlink(&elsewhere, &linked).unwrap();
    let others = [
        "@x/mimos/mimo",
        "@x/other/mimo",
        "@y/mimo-linux-x64/mimo",
        "mimo-linux-x64/mimo",
        "@x/mimo/node_modules/other/mimo",
        "@x/mimo/node_modules/mimo-linux-x64/mimo",
    ];
    let others = others.map(|one| program(&modules.join(one), ""));

    let found = resolve(&argv(&["mimo"])).unwrap();

    for one in others.iter().chain([&linked, &elsewhere]) {
        assert!(!has(&found, one), "{one:?}: {found:?}");
    }
}

/// As pnpm has it: a link to where the package is kept.
#[test]
fn a_package_that_is_linked_beside_the_programs_is_followed() {
    let root = Root::new();
    let modules = installed(&root, "@x/mimo", "bin/mimo.js", "mimo");
    let native = program(&root.path("store/mimo-linux-x64/bin/mimo"), "");
    let kind = modules.join("@x/mimo-linux-x64");
    symlink(root.path("store/mimo-linux-x64"), &kind).unwrap();

    let found = resolve(&argv(&["mimo"])).unwrap();

    assert!(has(&found, &native), "{found:?}");
    assert!(has(&found, &kind.join("bin/mimo")), "{found:?}");
}

/// What the work may have written says nothing of what is kept from it, but for a program that is
/// of the work itself.
#[test]
fn a_package_in_the_work_counts_only_for_a_program_of_the_work() {
    let root = Root::new();
    let modules = installed(&root, "@x/mimo", "bin/mimo.js", "mimo");
    let native = program(&root.path("work/mimo-linux-x64/mimo"), "");
    symlink(native.parent().unwrap(), modules.join("@x/mimo-linux-x64")).unwrap();
    let work = root.s("work");

    let found = resolved(&argv(&["mimo"]), &["/srv/work", &work]).unwrap();
    assert!(!has(&found, &native), "{found:?}");

    // Nor where it is within the package, by whatever path it is named.
    let native = program(&modules.join("@x/mimo/work/mimo"), "");
    let within = native.parent().unwrap();
    let linked = root.path("linked");
    symlink(within, &linked).unwrap();
    for work in [within, &linked] {
        let found = resolved(&argv(&["mimo"]), &[work.to_str().unwrap()]).unwrap();
        assert!(!has(&found, &native), "{work:?}: {found:?}");
    }

    let here = root.s("lib");
    let inside = program(&modules.join("@x/mimo/vendor/mimo"), "");
    let found = resolved(&argv(&["mimo"]), &[&here]).unwrap();
    assert!(has(&found, &inside), "{found:?}");
}
