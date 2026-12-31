//! An `exec://` target, reached through a prefix of somebody else's. The prefix is a script that
//! stands in for whatever a driver would hand over -- a platform's own CLI, a bridge -- and runs
//! the words it is handed on this machine under a home of its own. Through it the controller asks
//! the far side what it is, ships `coganchor` into that home's cache, and opens an anchor.

use std::fs;
use std::os::unix::fs::PermissionsExt as _;
use std::path::{Path, PathBuf};

use controlled::{Machine, packed, unpacked};
use serde_json::{Value, json};

#[path = "common/alone.rs"]
mod alone;
mod common;
#[path = "common/controlled.rs"]
mod controlled;
#[path = "common/fenced.rs"]
mod fenced;

/// The directory a client names, which the anchor answers from a real one.
const VIRTUAL: &str = "/project";

/// The far side of a prefix: its home, what the prefix was called with, and a target there.
struct Prefixed {
    machine: Machine,
    home: PathBuf,
    log: PathBuf,
    target: String,
}

impl Prefixed {
    fn new() -> Self {
        let machine = Machine::new();
        let (home, log) = (machine.directory("far-home"), machine.dir.join("log"));
        let prefix = machine.dir.join("prefix.sh");
        common::write_executable(
            &prefix,
            &format!(
                "#!/bin/sh\necho \"$1\" >> '{}'\nexec env HOME='{}' \"$@\"\n",
                log.display(),
                home.display()
            ),
        );
        Self {
            target: format!("exec://t?argv={}", prefix.display()),
            machine,
            home,
            log,
        }
    }
}

/// The builds of `coganchor` in `cache`.
fn builds(cache: &Path) -> Vec<PathBuf> {
    let each = fs::read_dir(cache).unwrap().map(|one| one.unwrap().path());
    each.filter(|one| {
        let name = one.file_name().unwrap().to_str().unwrap();
        name.starts_with("coganchor-")
    })
    .collect()
}

fn exec(anchor: &Value, argv: &[&str], fence: Value) -> Value {
    let mut asked =
        json!({"anchor": anchor, "argv": argv, "cwd": VIRTUAL, "env": {}, "tty": false});
    if !fence.is_null() {
        asked["fence"] = fence;
    }
    asked
}

#[test]
fn an_anchor_opened_through_an_exec_prefix_serves_files_and_commands() {
    let there = Prefixed::new();
    let real = there.machine.directory("target");
    let mut control = there.machine.controlled();
    let anchor = control.anchor(&there.target, VIRTUAL, &real);

    let script = r#"uname -s; echo "$HOME""#;
    let ran = control
        .ran(exec(&anchor, &["/bin/sh", "-c", script], Value::Null), b"")
        .unwrap();
    let note = format!("{VIRTUAL}/note.txt");
    let said = b"through the prefix\n";
    control.call(
        "fs.write",
        json!({"anchor": anchor, "path": note, "offset": 0, "data": packed(said)}),
    );
    let read = control.call(
        "fs.read",
        json!({"anchor": anchor, "path": note, "offset": 0}),
    );

    // The anchor runs where the prefix put it, and its commands under its environment.
    let system = if cfg!(target_os = "macos") {
        "Darwin"
    } else {
        "Linux"
    };
    assert_eq!(ran.well(), format!("{system}\n{}\n", there.home.display()));
    assert_eq!(unpacked(&read["data"]), said);
    assert_eq!(fs::read(real.join("note.txt")).unwrap(), said);
    let landed = there.home.join(".cache/hmz");
    assert_eq!(fs::read_dir(&landed).unwrap().count(), 1);
    let [build] = &builds(&landed)[..] else {
        panic!("not one build in {}", landed.display())
    };
    assert!(fs::read(build).unwrap() == fs::read(controlled::BIN).unwrap());
    // Probed, shipped to, then started: everything reached it through the prefix.
    let calls = fs::read_to_string(&there.log).unwrap().lines().count();
    assert!(calls >= 3, "{calls}");
}

/// A fenced command of a target runs the build shipped there, and is kept from the cache it is in
/// unless that is one the target's user shares: the usual cache, another private one, a shared one.
#[test]
fn a_fenced_target_runs_its_build_and_hides_only_a_private_cache() {
    for (custom, shared) in [(false, false), (true, false), (true, true)] {
        let mut there = Prefixed::new();
        let cache = there
            .home
            .join(if custom { "tools/builds" } else { ".cache/hmz" });
        if custom {
            there.target += &format!("&cache={}", cache.display());
        }
        fs::create_dir_all(&cache).unwrap();
        let mode = if shared { 0o770 } else { 0o700 };
        fs::set_permissions(&cache, fs::Permissions::from_mode(mode)).unwrap();
        let note = cache.join("note");
        fs::write(&note, "original\n").unwrap();
        // Grant a shared directory itself, or a directory that holds the private store.
        let work = if shared {
            cache.clone()
        } else {
            cache.parent().unwrap().to_owned()
        };
        let mut control = there.machine.controlled();
        let checked = control.call("targets.check", json!({"target": there.target}));
        if checked["fence"]["fs"] == false {
            return fenced::unfenced("auto", "this target cannot fence a command");
        }
        let anchor = control.anchor(&there.target, VIRTUAL, &work);
        let [build] = &builds(&cache)[..] else {
            panic!("not one build in {}", cache.display())
        };
        let script =
            r#""$1" --version || exit 1; cat "$2" || echo hidden; echo changed > "$2" || :"#;
        let (build, at) = (build.to_str().unwrap(), note.to_str().unwrap());
        let argv = ["/bin/sh", "-c", script, "check", build, at];
        let rules = json!({"rules": [["/", "read"], [".", "write"]], "online": true});

        let said = control.ran(exec(&anchor, &argv, rules), b"").unwrap();

        let (contents, left) = if shared {
            ("original", "changed\n")
        } else {
            ("hidden", "original\n")
        };
        let said = said.well();
        let (version, rest) = said.split_once('\n').unwrap();
        assert!(version.starts_with("coganchor "), "{said}");
        assert_eq!(rest.trim_end(), contents, "{}", cache.display());
        assert_eq!(fs::read_to_string(&note).unwrap(), left);
    }
}
