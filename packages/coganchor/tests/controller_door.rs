//! A real `coganchor controller`, the one door the daemon has to cogs and anchors: programs run on
//! this machine, an anchor is opened on a target and its files and commands are reached, a
//! connection is made from the target, and turns of a stand-in agent are taken. Each test has a
//! controller of its own.

#[cfg(target_os = "linux")]
use std::collections::BTreeMap;
use std::fs;
use std::io::{Read as _, Write as _};
use std::net::TcpListener;
use std::os::unix::fs::{FileTypeExt as _, MetadataExt as _, symlink};
use std::path::{Path, PathBuf};

use controlled::{BIN, Controlled, Far, Machine, Refused, comes, packed, runs, unpacked};
#[cfg(target_os = "linux")]
use controlled::{GATED, GIVEN, found_its_own, py, starts_from_the_root};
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

/// The controller's methods, as `protocol/` states them.
fn document() -> Value {
    let at = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../protocol/coganchor/openrpc.json"
    );
    serde_json::from_slice(&fs::read(at).unwrap()).unwrap()
}

/// A controller, and an anchor of this machine's that exports a directory as [`VIRTUAL`].
struct Reached {
    control: Controlled,
    anchor: Value,
    real: PathBuf,
    /// Last: it takes away what the others are in.
    _machine: Machine,
}

impl Reached {
    fn new() -> Self {
        let machine = Machine::new();
        let real = machine.directory("target");
        let mut control = machine.controlled();
        let anchor = control.anchor(&local(&real), VIRTUAL, &real);
        Self {
            control,
            anchor,
            real,
            _machine: machine,
        }
    }

    /// Calls `fs.<what>` of a path beneath [`VIRTUAL`].
    fn fs(&mut self, what: &str, mut params: Value) -> Value {
        params["anchor"] = self.anchor.clone();
        self.control.call(&format!("fs.{what}"), params)
    }

    fn refused(&mut self, path: &str) -> Refused {
        let asked = json!({"anchor": self.anchor, "path": path});
        self.control.refused("fs.stat", asked)
    }

    /// What runs `argv` in [`VIRTUAL`], and `more`.
    fn exec(&self, argv: &[&str], more: Value) -> Value {
        exec(&self.anchor, argv, more)
    }
}

fn exec(anchor: &Value, argv: &[&str], more: Value) -> Value {
    let mut asked = json!({
        "anchor": anchor, "argv": argv, "cwd": VIRTUAL, "env": {}, "tty": false,
    });
    let asked_for = asked.as_object_mut().unwrap();
    asked_for.extend(more.as_object().unwrap().clone());
    asked
}

fn local(real: &Path) -> String {
    format!("local:{}", real.display())
}

fn mode(path: &Path) -> u32 {
    fs::symlink_metadata(path).unwrap().mode() & 0o777
}

fn names(dir: &Path) -> Vec<String> {
    let each = fs::read_dir(dir).unwrap();
    let mut found: Vec<String> = each
        .map(|one| one.unwrap().file_name().into_string().unwrap())
        .collect();
    found.sort();
    found
}

// --- the session ----------------------------------------------------------------------------

#[test]
fn a_client_is_greeted_with_the_contracts_version_and_the_controllers_pid() {
    let machine = Machine::new();
    let control = machine.controlled();

    assert_eq!(control.greeted["protocol"], document()["info"]["version"]);
    assert!(control.greeted["version"].is_string());
    assert!(runs(control.pid));
}

/// `fence.able` on this machine, held to the result its document states. On Linux, also to what
/// that result promises of itself: each backend's probes only where `sandbox` tries it --
/// Landlock's unless bubblewrap is pinned, bubblewrap's where pinned and, under `auto`, for each
/// fence Landlock cannot hold, never for a supervised agent's wall -- and a cause in `missing`
/// exactly where a capability is not there. On a Mac, none of those.
#[test]
fn what_this_machine_can_fence_is_answered_as_the_protocol_states() {
    let document = document();
    let methods = document["methods"].as_array().unwrap();
    let able = methods.iter().find(|one| one["name"] == "fence.able");
    let schema = json!({
        "allOf": [able.unwrap()["result"]["schema"]],
        "components": document["components"],
    });
    let schema = jsonschema::draft7::new(&schema).unwrap();
    let machine = Machine::new();
    let mut control = machine.controlled();
    let landlock = ["landlock", "seccomp", "loopback"];
    let capabilities = ["fs", "net"];

    for (sandbox, supervised) in [
        ("auto", false),
        ("landlock", false),
        ("bwrap", false),
        ("bwrap", true),
    ] {
        let asked = json!({"sandbox": sandbox, "supervised": supervised});
        let said = control.call("fence.able", asked);
        let what = format!("{sandbox}, supervised {supervised}: {said}");
        let wrong: Vec<String> = schema
            .iter_errors(&said)
            .map(|one| one.to_string())
            .collect();
        assert!(wrong.is_empty(), "{what}: {wrong:?}");
        let has = |one: &&str| said.get(*one).is_some();
        if !cfg!(target_os = "linux") {
            assert!(!landlock.iter().any(&has), "{what}");
            assert!(!has(&"bubblewrap") && !has(&"missing"), "{what}");
            continue;
        }
        let landlocked = sandbox != "bwrap" || supervised;
        assert!(landlock.iter().all(|one| has(one) == landlocked), "{what}");
        for one in capabilities {
            let why = &said["missing"][one];
            assert_eq!(why.is_null(), said[one] == true, "{what}");
            assert!(
                why.as_str().is_none_or(|why| !why.trim().is_empty()),
                "{what}"
            );
        }
        let tried: Vec<&str> = match (supervised, sandbox) {
            (true, _) | (_, "landlock") => Vec::new(),
            (_, "bwrap") => capabilities.to_vec(),
            _ => {
                let alone = control.call("fence.able", json!({"sandbox": "landlock"}));
                let lacks = |one: &&str| alone[*one] == false;
                capabilities.into_iter().filter(lacks).collect()
            }
        };
        // Where bubblewrap is tried for a capability, its probe is what decides it.
        let probed: serde_json::Map<String, Value> = tried
            .iter()
            .map(|one| ((*one).to_owned(), said[*one].clone()))
            .collect();
        let expected = (!probed.is_empty()).then_some(Value::Object(probed));
        assert_eq!(said.get("bubblewrap"), expected.as_ref(), "{what}");
    }
}

// --- programs on this machine ---------------------------------------------------------------

#[test]
fn a_program_run_here_gives_back_its_streams_and_status() {
    let machine = Machine::new();
    let ran = machine.controlled().run(json!({
        "argv": ["/bin/sh", "-c", "cat; echo oops >&2; exit 3"],
        "input": packed(b"fed\n"),
    }));

    assert_eq!(ran.code, Some(3));
    assert_eq!((&*ran.stdout, &*ran.stderr), ("fed\n", "oops\n"));
}

#[test]
fn a_program_run_here_out_of_time_is_ended() {
    let machine = Machine::new();
    let ran = machine.controlled().run(json!({
        "argv": ["/bin/sh", "-c", "exec sleep 30"], "timeout": 1,
    }));

    assert!(
        ran.signal.is_some() || ran.code.is_some_and(|code| code != 0),
        "{ran:?}"
    );
}

/// The cog that runs a fenced program runs outside the fence, while the program it holds finds its
/// own environment and directory.
#[cfg(target_os = "linux")]
#[test]
fn a_held_programs_cog_starts_from_the_root_with_no_environment() {
    let machine = Machine::new();
    let mut control = machine.controlled();
    if control.call("fence.able", json!({}))["fs"] == false {
        return fenced::unfenced("auto", "no program can be held here");
    }
    let (work, gate) = (machine.directory("work"), machine.directory("gate"));
    let at = gate.to_str().unwrap();
    let asked = json!({
        "argv": py(GATED, &[at]),
        "fence": {"policy": fenced::raw(&["/"], &[at])},
        "cwd": work, "env": BTreeMap::from(GIVEN), "timeout": 60,
    });
    let pid = control.pid;

    let ran = std::thread::scope(|scope| {
        let running = scope.spawn(move || control.run(asked));
        let ended = || running.is_finished();
        starts_from_the_root(pid, ("coganchor", Some("plain")), &gate, ended);
        running.join().unwrap()
    });

    found_its_own(&ran.well(), &work);
}

// --- a target --------------------------------------------------------------------------------

#[test]
fn a_local_target_is_checked_for_what_it_is() {
    let machine = Machine::new();
    let real = machine.directory("target");
    let found = machine
        .controlled()
        .call("targets.check", json!({"target": local(&real)}));

    let platform = if cfg!(target_os = "macos") {
        "darwin"
    } else {
        "linux"
    };
    assert_eq!(found["platform"], platform);
    assert!(found["pid"].is_i64(), "{found}");
    assert!(
        found["hostname"]
            .as_str()
            .is_some_and(|one| !one.is_empty()),
        "{found}"
    );
    assert!(found["fence"]["fs"].is_boolean() && found["fence"]["net"].is_boolean());
}

/// One shared anchor of this machine, which outlives each controller, whose
/// channels keep their exports to themselves.
#[test]
fn one_anchor_per_machine_is_shared_and_outlives_each_controller() {
    let machine = Machine::new();
    let real = machine.directory("target");
    fs::write(real.join("a.txt"), "a\n").unwrap();
    let asked = json!({"target": local(&real)});
    let mut one = machine.controlled();
    let pid = one.call("targets.check", asked.clone())["pid"].clone();
    let anchor = one.anchor(&local(&real), VIRTUAL, &real);
    let of = |anchor: &Value| json!({"anchor": anchor, "path": format!("{VIRTUAL}/a.txt")});
    {
        let mut two = machine.controlled();
        assert_eq!(two.call("targets.check", asked)["pid"], pid);
        let opened = two.call(
            "anchors.open",
            json!({"target": local(&real), "exports": []}),
        );
        // Its own channel, its own exports: none.
        two.refused("fs.stat", of(&opened["anchor"]));
    }
    // The other controller and its channel gone, this one's is as it was.
    assert_eq!(one.call("fs.stat", of(&anchor))["size"], 2);
    drop(one);

    // The anchor waits out its idle time.
    let pid = pid.as_i64().unwrap() as i32;
    assert!(runs(pid));
    assert_eq!(machine.node("work.json"), Some(pid));
    let socket = fs::metadata(machine.machine().join("work.sock")).unwrap();
    assert!(socket.file_type().is_socket());
}

#[test]
fn a_file_written_through_the_anchor_lands_on_the_target_and_reads_back() {
    let mut reached = Reached::new();
    let payload: Vec<u8> = (0..300_000u32)
        .flat_map(|one| one.wrapping_mul(0x9E37_79B1).to_le_bytes())
        .step_by(4)
        .collect();
    let path = format!("{VIRTUAL}/blob.bin");

    reached.fs(
        "write",
        json!({"path": path, "offset": 0, "data": packed(&payload), "mode": 0o640}),
    );
    let read = reached.fs("read", json!({"path": path, "offset": 0}));

    let landed = reached.real.join("blob.bin");
    assert!(fs::read(&landed).unwrap() == payload);
    assert!(unpacked(&read["data"]) == payload);
    assert_eq!(mode(&landed), 0o640);
    // Written aside and renamed over: nothing else is left.
    assert_eq!(names(&reached.real), ["blob.bin"]);
}

#[test]
fn a_listing_says_what_each_entry_is() {
    let mut reached = Reached::new();
    fs::create_dir(reached.real.join("dir")).unwrap();
    fs::write(reached.real.join("file"), "12345").unwrap();
    symlink("file", reached.real.join("link")).unwrap();

    let listed = reached.fs("listdir", json!({"path": VIRTUAL}));
    let mut entries = listed["entries"].as_array().unwrap().clone();
    entries.sort_by_key(|one| one["name"].to_string());

    let kinds: Vec<_> = entries
        .iter()
        .map(|one| (one["name"].as_str().unwrap(), one["kind"].as_str().unwrap()))
        .collect();
    assert_eq!(kinds, [("dir", "dir"), ("file", "file"), ("link", "link")]);
    assert_eq!(entries[1]["size"], 5);
    assert_eq!(entries[2]["target"], "file");
}

#[test]
fn mutations_through_the_anchor_are_applied_on_the_target() {
    let mut reached = Reached::new();
    let at = |path: &str| format!("{VIRTUAL}/a/{path}");

    reached.fs("mkdir", json!({"path": at("b"), "parents": true}));
    let hello = packed(b"hello");
    reached.fs(
        "write",
        json!({"path": at("b/f"), "offset": 0, "data": hello}),
    );
    reached.fs("rename", json!({"src": at("b/f"), "dst": at("g")}));
    reached.fs("symlink", json!({"path": at("l"), "target": "g"}));
    reached.fs("link", json!({"src": at("g"), "dst": at("h")}));
    reached.fs("chmod", json!({"path": at("g"), "mode": 0o600}));
    reached.fs("truncate", json!({"path": at("g"), "size": 2}));
    reached.fs(
        "utime",
        json!({"path": at("g"), "atime_ns": 1_000_000_000, "mtime_ns": 2_000_000_000}),
    );
    reached.fs("rmdir", json!({"path": at("b")}));

    let a = reached.real.join("a");
    assert_eq!(names(&a), ["g", "h", "l"]);
    assert_eq!(fs::read(a.join("g")).unwrap(), b"he");
    assert_eq!(fs::read_link(a.join("l")).unwrap(), Path::new("g"));
    let link = reached.fs("readlink", json!({"path": at("l")}));
    assert_eq!(link["target"], "g");
    assert_eq!(reached.fs("stat", json!({"path": at("l")}))["kind"], "link");
    let said = reached.fs("stat", json!({"path": at("g")}));
    assert_eq!(
        [&said["kind"], &said["size"], &said["mtime_ns"]],
        [&json!("file"), &json!(2), &json!(2_000_000_000)]
    );
    assert_eq!(said["mode"].as_u64().unwrap() & 0o777, 0o600);
    let inode = |name: &str| fs::metadata(a.join(name)).unwrap().ino();
    assert_eq!(inode("g"), inode("h"));

    reached.fs("unlink", json!({"path": at("h")}));
    assert!(!a.join("h").exists());
}

#[test]
fn a_path_missing_outside_every_export_or_of_a_closed_anchor_is_refused() {
    let mut reached = Reached::new();

    let missing = reached.refused(&format!("{VIRTUAL}/nope"));
    assert_eq!(missing.errno(), libc::ENOENT, "{missing:?}");
    for path in ["/etc/hosts", "/project/../../etc/hosts"] {
        let refused = reached.refused(path);
        let errno = refused.errno();
        assert!(
            [libc::EACCES, libc::EPERM, libc::ENOENT].contains(&errno),
            "{path}: {refused:?}"
        );
    }

    let anchor = json!({"anchor": reached.anchor});
    reached.control.call("anchors.close", anchor);
    reached.refused(VIRTUAL);
}

// --- commands on the target -----------------------------------------------------------------

#[test]
fn a_command_runs_in_the_targets_directory_with_its_own_streams() {
    let mut reached = Reached::new();
    fs::write(reached.real.join("note"), "on the target\n").unwrap();
    let script = format!("pwd; cat note; cat; echo oops >&2; exit 4 # {VIRTUAL}");
    let asked = reached.exec(&["/bin/sh", "-c", &script], json!({}));

    let ran = reached.control.ran(asked, b"from stdin\n").unwrap();

    assert_eq!(ran.code, Some(4));
    let expected = format!("{}\non the target\nfrom stdin\n", reached.real.display());
    assert_eq!((&*ran.stdout, &*ran.stderr), (&*expected, "oops\n"));
}

#[test]
fn a_program_the_target_has_not_got_fails_as_missing() {
    let mut reached = Reached::new();
    let asked = reached.exec(&["/no/such/program"], json!({}));

    let refused = reached.control.refused("exec.start", asked);

    assert_eq!(refused.errno(), libc::ENOENT, "{refused:?}");
}

#[test]
fn a_signal_sent_through_the_controller_reaches_the_command() {
    let mut reached = Reached::new();
    let asked = reached.exec(&["/bin/sh", "-c", "echo up; exec sleep 30"], json!({}));
    let control = &mut reached.control;
    let started = control.call("exec.start", asked);
    control.until("exec.output", &started);

    control.call(
        "exec.signal",
        json!({"exec": started["exec"], "sig": libc::SIGTERM}),
    );

    let ran = control.ended("exec", &started);
    assert_eq!(ran.signal, Some(libc::SIGTERM.into()), "{ran:?}");
}

#[test]
fn a_command_given_a_terminal_sees_one_and_its_window_resized() {
    let mut reached = Reached::new();
    let script = "test -t 1 && echo tty; stty size; read x; stty size";
    let asked = reached.exec(
        &["/bin/sh", "-c", script],
        json!({"tty": true, "winsize": [24, 80]}),
    );
    let control = &mut reached.control;
    let started = control.call("exec.start", asked);
    let has = |said: &[u8], what: &str| String::from_utf8_lossy(said).contains(what);
    let before = control.until_said("exec.output", &started, |said| has(said, "24 80"));
    assert!(has(&before, "tty"));

    control.call(
        "exec.resize",
        json!({"exec": started["exec"], "rows": 40, "cols": 100}),
    );
    control.call(
        "exec.stdin",
        json!({"exec": started["exec"], "data": packed(b"\n")}),
    );

    let ran = control.ended("exec", &started);
    assert!(ran.stdout.contains("40 100"), "{ran:?}");
}

/// The workspace is read and not written: the wall is the target's own, around its paths. Without
/// one the command writes beside the workspace, and rules that are no fence run nothing.
#[test]
fn a_commands_fence_is_the_targets_own() {
    let mut reached = Reached::new();
    let outside = reached.real.with_file_name("outside");
    fs::create_dir(&outside).unwrap();
    let touch = format!("touch {}/reached", outside.display());
    let asked = reached.exec(&["/bin/sh", "-c", &touch], json!({}));
    reached.control.ran(asked, b"").unwrap().well();
    assert!(outside.join("reached").exists());

    let ran = reached.real.join("ran");
    let touch = format!("touch {}", ran.display());
    let no_fence = json!({"fence": {"rules": [["/", "most"]], "online": true}});
    let asked = reached.exec(&["/bin/sh", "-c", &touch], no_fence);
    reached.control.refused("exec.start", asked);
    assert!(!ran.exists());

    let target = json!({"target": local(&reached.real)});
    if reached.control.call("targets.check", target)["fence"]["fs"] == false {
        return fenced::unfenced("auto", "no command can be fenced here");
    }
    fs::write(reached.real.join("note"), "on the target\n").unwrap();
    let rules = json!([["/", "read"], ["~", "read"], [".", "read"]]);
    let asked = reached.exec(
        &["/bin/sh", "-c", "cat note; touch written"],
        json!({"fence": {"rules": rules, "online": true}}),
    );
    let ran = reached.control.ran(asked, b"").unwrap();
    assert_eq!(ran.stdout, "on the target\n", "{ran:?}");
    assert_ne!(ran.code, Some(0), "{ran:?}");
    assert!(!reached.real.join("written").exists());
}

// --- connections from the target ------------------------------------------------------------

#[test]
fn a_tunnel_opened_from_the_target_carries_bytes_both_ways() {
    let mut reached = Reached::new();
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    let echo = std::thread::spawn(move || {
        let (mut stream, _) = listener.accept().unwrap();
        let mut said = Vec::new();
        stream.read_to_end(&mut said).unwrap();
        stream.write_all(&[b"echo:", &said[..]].concat()).unwrap();
    });
    let to = |port: u16| json!({"anchor": reached.anchor, "host": "127.0.0.1", "port": port});
    let control = &mut reached.control;
    let opened = control.call("tunnel.open", to(port));

    let tunnel = &opened["tunnel"];
    control.call(
        "tunnel.send",
        json!({"tunnel": tunnel, "data": packed(b"ping")}),
    );
    control.call(
        "tunnel.send",
        json!({"tunnel": tunnel, "data": "", "eof": true}),
    );

    let said = control.until_said("tunnel.data", &opened, |said| said.len() >= 9);
    assert_eq!(said, b"echo:ping");
    echo.join().unwrap();
    // Nobody listens there any more.
    let refused = control.refused("tunnel.open", to(port));
    assert_eq!(refused.0["code"], 409, "{refused:?}");
    assert_eq!(refused.errno(), libc::ECONNREFUSED, "{refused:?}");
}

// --- turns ----------------------------------------------------------------------------------

/// The cog of a turn whose agent sees the target's directory as `/w`, mirrored here.
#[cfg(target_os = "linux")]
fn mirrored(real: &Path) -> Value {
    let mirror = real.with_file_name("mirror");
    json!({"target": local(real), "workspace": "/w", "shadow": mirror})
}

#[cfg(target_os = "linux")]
#[test]
fn a_turn_of_a_stand_in_agent_carries_its_streams_and_its_end() {
    let machine = Machine::new();
    let real = machine.directory("target");
    let mut control = machine.controlled();
    let script = "echo agent; read line; echo \"got:$line\"; exit 5";
    let started = control.call(
        "turns.start",
        json!({"cog": mirrored(&real), "argv": ["/bin/sh", "-c", script]}),
    );
    control.until("turns.output", &started);
    control.call(
        "turns.stdin",
        json!({"turn": started["turn"], "data": packed(b"hi\n"), "eof": true}),
    );
    let ran = control.ended("turns", &started);
    assert_eq!((ran.code, &*ran.stdout), (Some(5), "agent\ngot:hi\n"));

    // And one that is signalled ends by that signal.
    let started = control.call(
        "turns.start",
        json!({"cog": mirrored(&real), "argv": ["/bin/sh", "-c", "echo up; exec sleep 30"]}),
    );
    control.until("turns.output", &started);
    control.call(
        "turns.signal",
        json!({"turn": started["turn"], "sig": libc::SIGTERM}),
    );
    let ran = control.ended("turns", &started);
    let term = i64::from(libc::SIGTERM);
    assert!(
        ran.signal == Some(term) || ran.code == Some(128 + term),
        "{ran:?}"
    );
}

/// A mirror that is the target's own directory is refused, and nothing in it changed: a mirror's
/// files are made anew of what the target lists, over what they held.
#[cfg(target_os = "linux")]
#[test]
fn a_mirror_that_is_the_targets_own_directory_is_refused() {
    let machine = Machine::new();
    let real = machine.directory("target");
    let mut control = machine.controlled();
    let turn = |script: &str| {
        json!({
            "cog": {"target": local(&real), "workspace": real, "shadow": real},
            "argv": ["/bin/sh", "-c", script],
        })
    };
    // Empty, there is nothing in it to lose, and it is a mirror's from then on.
    let ran = control.turn(turn("for one in *; do :; done"), b"").unwrap();
    assert_eq!(ran.code, Some(0), "{ran:?}");
    fs::create_dir(real.join("sub")).unwrap();
    for (name, held) in [("one", "the user's\n"), ("sub/two", "as well\n")] {
        fs::write(real.join(name), held).unwrap();
    }

    let ran = control
        .turn(turn("read a < one; read b < sub/two; echo $a $b"), b"")
        .unwrap();

    assert_eq!(fs::read(real.join("one")).unwrap(), b"the user's\n");
    assert_eq!(fs::read(real.join("sub/two")).unwrap(), b"as well\n");
    assert_eq!(names(&real), ["one", "sub"]);
    assert_ne!(ran.code, Some(0), "{ran:?}");
    let why = "cannot keep the local copy of the work at";
    let why = format!("hmz: {why} {}: ", real.display());
    assert!(ran.stderr.contains(&why), "{ran:?}");
}

/// Nor is what comes to be there only as the turn goes on.
#[cfg(target_os = "linux")]
#[test]
fn a_directory_of_a_mirror_that_is_the_targets_own_is_left_as_it_is() {
    let machine = Machine::new();
    let real = machine.directory("target");
    let makes = "/bin/mkdir sub; /bin/cp /bin/sh sub/two; for one in *; do :; done; \
                 read a < sub/two; exit 0";
    let ran = machine.controlled().turn(
        json!({
            "cog": {"target": local(&real), "workspace": real, "shadow": real},
            "argv": ["/bin/sh", "-c", makes],
        }),
        b"",
    );

    ran.unwrap();
    let (is, was) = (fs::read(real.join("sub/two")), fs::read("/bin/sh"));
    assert!(is.unwrap() == was.unwrap(), "it holds what was put there");
}

#[test]
fn a_native_turn_runs_the_targets_program_over_the_cogs_edge() {
    let machine = Machine::new();
    let real = machine.directory("target");
    fs::write(real.join("said.txt"), "from the target\n").unwrap();
    let script = "cat said.txt; read line; echo got:$line; exit 5";

    let ran = machine.controlled().turn(
        json!({
            "cog": {"target": local(&real), "workspace": real, "native": true},
            "argv": ["/bin/sh", "-c", script],
        }),
        b"hi\n",
    );

    let ran = ran.unwrap();
    assert_eq!(
        (ran.code, &*ran.stdout),
        (Some(5), "from the target\ngot:hi\n")
    );
}

#[test]
fn a_turn_with_no_cog_is_a_program_of_this_machine() {
    let machine = Machine::new();
    let real = machine.directory("target");

    let ran = machine.controlled().turn(
        json!({"argv": ["/bin/sh", "-c", "pwd -P; exit 4"], "cwd": real}),
        b"",
    );

    let ran = ran.unwrap();
    assert_eq!(
        (ran.code, ran.stdout),
        (Some(4), format!("{}\n", real.display()))
    );
}

#[test]
fn turns_of_every_controller_run_side_by_side_on_one_cog_that_outlives_them() {
    let machine = Machine::new();
    let real = machine.directory("target");
    let (mut one, mut two) = (machine.controlled(), machine.controlled());
    let long = one.call(
        "turns.start",
        json!({"argv": ["/bin/sh", "-c", "echo up; exec sleep 60"]}),
    );
    one.until("turns.output", &long);
    let short = two.turn(
        json!({"argv": ["/bin/sh", "-c", "exit 6"], "cwd": real}),
        b"",
    );
    assert_eq!(short.unwrap().code, Some(6));
    let cog = machine.node("harness.json").unwrap();
    // The program is the cog's child, never a process of the controller's own.
    let pid = long["pid"].as_i64().unwrap() as i32;
    assert_ne!(pid, cog);
    assert!(runs(pid));

    one.call(
        "turns.signal",
        json!({"turn": long["turn"], "sig": libc::SIGKILL}),
    );
    let ran = one.ended("turns", &long);
    assert_eq!(ran.signal, Some(libc::SIGKILL.into()), "{ran:?}");
    drop((one, two));

    // The cog waits out its idle time.
    assert!(runs(cog));
    let socket = fs::metadata(machine.machine().join("harness.sock")).unwrap();
    assert!(socket.file_type().is_socket());
}

#[test]
fn closing_a_session_ends_its_turns_and_not_another_sessions() {
    let machine = Machine::new();
    let mut keeping = machine.controlled();
    let kept = keeping.call(
        "turns.start",
        json!({"argv": ["/bin/sh", "-c", "sleep 2; echo kept"]}),
    );
    let ended = {
        let mut closing = machine.controlled();
        closing.call(
            "turns.start",
            json!({"argv": ["/bin/sh", "-c", "exec sleep 60"]}),
        )
    };

    assert_eq!(keeping.ended("turns", &kept).well(), "kept\n");
    let pid = ended["pid"].as_i64().unwrap() as i32;
    assert!(comes(|| !runs(pid)), "a turn outlived its session");
}

// --- nodes on other machines ----------------------------------------------------------------

/// What `coganchor` is shipped as, by its digest.
fn shipped() -> String {
    use sha2::Digest as _;
    let digest = sha2::Sha256::digest(fs::read(BIN).unwrap());
    let digest: String = digest.iter().map(|byte| format!("{byte:02x}")).collect();
    format!("coganchor-{}", &digest[..16])
}

#[test]
fn coganchor_is_shipped_over_ssh_once_and_serves_the_anchor() {
    let mut machine = Machine::new();
    let far = Far::new(&mut machine);
    let real = machine.directory("target");
    fs::write(real.join("a.txt"), "a\n").unwrap();
    let mut control = machine.controlled();

    for _ in 0..2 {
        let anchor = control.anchor("ssh://ship", VIRTUAL, &real);
        let listed = control.call("fs.listdir", json!({"anchor": anchor, "path": VIRTUAL}));
        let entries = listed["entries"].as_array().unwrap();
        assert_eq!(entries.len(), 1);
        assert_eq!(entries[0]["name"], "a.txt");
        control.call("anchors.close", json!({"anchor": anchor}));
    }

    let landed = far.home.join(".cache/hmz");
    assert_eq!(names(&landed), [shipped()]);
    assert_eq!(mode(&landed.join(shipped())), 0o700);
    let calls = far.calls("ssh");
    assert!(!calls.is_empty());
    assert!(
        calls.iter().all(|argv| argv.iter().any(|one| one == "-T")),
        "{calls:?}"
    );
}

/// Root's in `/tmp/hmz`, another user's in a directory of that user's own.
#[test]
fn a_docker_container_is_reached_through_docker_exec_in_its_own_temporary_directory() {
    let uid = nix::unistd::getuid().to_string();
    for (query, words, cache) in [
        (String::new(), vec!["exec", "-i", "box"], "hmz".to_owned()),
        (
            format!("?user={uid}"),
            vec!["exec", "-i", "-u", &uid, "box"],
            format!("hmz-{uid}"),
        ),
    ] {
        let mut machine = Machine::new();
        let far = Far::new(&mut machine);
        let real = machine.directory("target");
        fs::write(real.join("a.txt"), "a\n").unwrap();
        let mut control = machine.controlled();

        let anchor = control.anchor(&format!("docker://box{query}"), VIRTUAL, &real);
        let asked = exec(&anchor, &["/bin/sh", "-c", "cat a.txt"], json!({}));
        assert_eq!(control.ran(asked, b"").unwrap().well(), "a\n");

        let cache = far.root.join("tmp").join(cache);
        assert!(cache.join(shipped()).exists(), "{:?}", names(&cache));
        assert_eq!(mode(&cache) & 0o077, 0, "{}", cache.display());
        let calls = far.calls("docker");
        assert!(!calls.is_empty());
        assert!(
            calls.iter().all(|argv| argv.starts_with(
                &words
                    .iter()
                    .map(|one| (*one).to_owned())
                    .collect::<Vec<_>>()
            )),
            "{calls:?}"
        );
    }
}

/// What a CLI kept under a home that its account moved, in a directory of the turn's own, is
/// brought here before that directory goes; and nothing else of the home is.
#[test]
fn what_a_turn_keeps_under_a_moved_home_is_brought_here_before_it_goes() {
    let machine = Machine::new();
    let (target, creds) = (machine.directory("target"), machine.directory("creds"));
    let brought = machine.dir.join("brought");
    fs::write(creds.join(".credentials.json"), "a token\n").unwrap();
    let script = r#"
        mkdir -p "$CLAUDE_CONFIG_DIR/projects/-w"
        echo kept > "$CLAUDE_CONFIG_DIR/projects/-w/s1.jsonl"; echo "$CLAUDE_CONFIG_DIR"; exit 3
    "#;
    let cog = json!({
        "target": format!("local:{}", target.display()), "workspace": "/w", "native": true,
        "project": [format!("CLAUDE_CONFIG_DIR={}", creds.display())],
        "bring": [format!("CLAUDE_CONFIG_DIR/projects={}", brought.display())],
    });
    let asked = json!({
        "cog": cog, "argv": ["/bin/sh", "-c", script], "env": machine.environment(),
    });

    let said = machine.controlled().turn(asked, b"").unwrap();

    // However the turn ended.
    assert_eq!(said.code, Some(3), "{said:?}");
    let log = fs::read_to_string(brought.join("projects/-w/s1.jsonl"));
    assert_eq!(log.unwrap(), "kept\n");
    assert!(!brought.join(".credentials.json").exists());
    assert!(!Path::new(said.stdout.trim()).exists());
}
