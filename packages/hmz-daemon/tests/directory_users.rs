//! Black-box tests of the users that `/etc/passwd` does not have, whom a directory service knows:
//! their homes, names and login shells, as `getent` says them. Derived from `protocol/daemon/`.
//!
//! No directory service is here: a `getent` of each test's own stands in for the system's, and a
//! daemon that such a user starts runs under a number that `/etc/passwd` has no user of.
#![cfg(target_os = "linux")]

mod common;

use std::fs;
use std::io::Read;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::flows::{hears, leaves, tasked};
use common::pythons::script;
use common::{DaemonGuard, IsolatedEnv, RpcClient, double, processes};

const NUMBER: u32 = 20500;
const NO_HOME: &str = "Could not determine home directory.";
const BASES: [&str; 5] = [
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "XDG_CACHE_HOME",
    "XDG_RUNTIME_DIR",
];

fn eventually(what: &str, mut holds: impl FnMut() -> bool) {
    let until = Instant::now() + Duration::from_secs(30);
    while !holds() {
        assert!(Instant::now() < until, "never: {what}");
        std::thread::sleep(Duration::from_millis(10));
    }
}

/// Has a program run as the user of [`NUMBER`], in a session that has no terminal.
fn as_dana(command: &mut Command) {
    // SAFETY: plain queries.
    let (user, group) = unsafe { (libc::geteuid(), libc::getegid()) };
    let writes = [
        (c"/proc/self/setgroups", "deny".to_owned()),
        (c"/proc/self/uid_map", format!("{NUMBER} {user} 1")),
        (c"/proc/self/gid_map", format!("{NUMBER} {group} 1")),
    ];
    // SAFETY: async-signal-safe calls alone, on memory made before.
    unsafe {
        command.pre_exec(move || {
            let done = |said: libc::c_int| match said {
                0.. => Ok(said),
                _ => Err(std::io::Error::last_os_error()),
            };
            done(libc::setsid())?;
            done(libc::unshare(libc::CLONE_NEWUSER))?;
            for (at, said) in &writes {
                let to = done(libc::open(at.as_ptr(), libc::O_WRONLY | libc::O_CLOEXEC))?;
                done(libc::write(to, said.as_ptr().cast(), said.len()) as libc::c_int)?;
            }
            Ok(())
        });
    }
}

/// A system whose directory service knows dana.
struct System {
    env: IsolatedEnv,
}

impl System {
    /// One whose `getent` does this once it has noted what it was asked.
    fn answering(does: &str) -> Self {
        let env = IsolatedEnv::new();
        let system = Self { env };
        for one in ["bin", "dana/project"] {
            fs::create_dir_all(system.at(one)).unwrap();
        }
        let asked = system.at("asked");
        let text = format!("echo \"$*\" >> '{}'\n{does}", asked.display());
        script(&system.at("bin/getent"), &text);
        system
    }

    /// One whose `getent` knows her as the system's would: by her name and by her number.
    fn new() -> Self {
        let system = Self::answering("");
        let asked = system.at("asked").display().to_string();
        let entry = system.entry();
        let text = format!(
            "echo \"$*\" >> '{asked}'\n\
             case \"$*\" in 'passwd dana'|'passwd {NUMBER}') echo '{entry}' ;; *) exit 2 ;; esac"
        );
        script(&system.at("bin/getent"), &text);
        system
    }

    fn at(&self, name: &str) -> PathBuf {
        self.env.tmp.path().join(name)
    }

    fn home(&self) -> String {
        self.at("dana").display().to_string()
    }

    fn entry(&self) -> String {
        let shell = self.at("bin/bash");
        let home = self.home();
        format!("dana:x:{NUMBER}:{NUMBER}:Dana:{home}:{}", shell.display())
    }

    /// What `getent` was asked, each time it was started.
    fn asked(&self) -> Vec<String> {
        let all = fs::read_to_string(self.at("asked")).unwrap_or_default();
        all.lines().map(ToOwned::to_owned).collect()
    }

    /// A daemon of the user of these tests, all of whose environment is set.
    fn cmd(&self) -> Command {
        let mut command = self.env.cmd();
        let path = std::env::var("PATH").unwrap();
        command.env("PATH", format!("{}:{path}", self.at("bin").display()));
        command.env("USER", "me").env("LOGNAME", "me");
        command
    }

    /// One that dana started, with these variables unset.
    fn hers(&self, unset: &[&str]) -> Command {
        let mut command = self.cmd();
        as_dana(&mut command);
        for one in unset {
            command.env_remove(one);
        }
        command
    }

    /// A client that gives no name.
    fn client(&self) -> RpcClient {
        let mut client = RpcClient::connect(&self.env.sock());
        let hers = json!({"protocol": "4.16.0", "client": {"name": "", "kind": "cli"}});
        client.does("session.hello", hers);
        client
    }

    /// Has the home of dana be where everything of this test is, for a daemon told of no other.
    fn moves_in(&self) {
        let home = self.at("dana");
        fs::create_dir(home.join(".local")).unwrap();
        for (to, at) in [
            (&self.env.config, ".config"),
            (&self.env.data, ".local/share"),
            (&self.env.state, ".local/state"),
        ] {
            std::os::unix::fs::symlink(to, home.join(at)).unwrap();
        }
    }

    /// `HOME` in the environment of the runner of a host.
    fn runners_home(&self, client: &mut RpcClient) -> Option<String> {
        let workspace = json!({"workspace": self.env.workspace, "slot": ""});
        let pid = client.does("hosts.open", workspace)["pid"].clone();
        let all = processes::environ(pid.as_i64().unwrap() as i32);
        leaves(&self.env, client);
        let mut said = all.iter().filter_map(|one| one.strip_prefix("HOME="));
        said.next().map(ToOwned::to_owned)
    }
}

/// The code and the words of a refusal.
fn refused(said: &Value) -> (i64, &str) {
    let error = &said["error"];
    let why = error["message"].as_str();
    (error["code"].as_i64().unwrap_or(0), why.unwrap_or_default())
}

fn lists(client: &mut RpcClient, at: &str) -> Value {
    client.call("paths.list", json!({ "at": at }))
}

fn unknown(at: &str) -> String {
    format!("{at} cannot be read: {NO_HOME}")
}

/// The name that a client which gives none is known by as it attaches: the last of those there.
fn called(client: &mut RpcClient, env: &IsolatedEnv) -> String {
    let given = json!({"workspace": env.workspace});
    client.does("epic.attach", given);
    let told = hears(client, "clients");
    let last = told["clients"].as_array().unwrap().last();
    last.unwrap()["name"].as_str().unwrap().to_owned()
}

/// REQ-DAEMON-067: a home by a user's name.
#[test]
fn req_daemon_067_a_home_by_a_users_name() {
    let system = System::new();
    let _daemon = system.env.spawns(system.cmd());
    let said = lists(&mut system.client(), "~dana/project");
    let whole = format!("{}/project", system.home());
    assert_eq!(said["result"]["whole"], whole, "{said}");
    assert_eq!(system.asked(), ["passwd dana"]);
}

/// REQ-DAEMON-067: a workspace by a user's name.
#[test]
fn req_daemon_067_a_workspace_by_a_users_name() {
    let system = System::new();
    let _daemon = system.env.spawns(system.cmd());
    let mut client = system.client();
    let opened = client.call("hosts.open", json!({"workspace": "~dana/project"}));
    assert!(opened.get("result").is_some(), "{opened}");
    let whole = json!(format!("{}/project", system.home()));
    let held = client.does("hosts.list", json!({}));
    assert_eq!(held["held"][0]["workspace"], whole, "{held}");
    client.does("hosts.stop", json!({"workspace": whole}));
}

/// REQ-DAEMON-067: with no `HOME`, or an empty one, the daemon's own home is the entry's, and what
/// it keeps is there.
#[test]
fn req_daemon_067_no_home_in_the_environment() {
    for home in [None, Some("")] {
        let system = System::new();
        system.moves_in();
        let mut command = system.hers(&["HOME"]);
        for one in BASES {
            command.env_remove(one);
        }
        command.envs(home.map(|home| ("HOME", home)));
        command.arg("run").stderr(Stdio::piped());
        let mut daemon = DaemonGuard(command.spawn().unwrap());
        let sock = system.at(&format!("hmz-{NUMBER}/daemon.sock"));
        let until = Instant::now() + Duration::from_secs(60);
        while !daemon.listens(&sock) {
            if let Some(ended) = daemon.0.try_wait().unwrap() {
                let mut why = String::new();
                let mut from = daemon.0.stderr.take().unwrap();
                from.read_to_string(&mut why).unwrap();
                panic!("HOME {home:?}: {ended}, {why}");
            }
            assert!(Instant::now() < until);
            std::thread::sleep(Duration::from_millis(10));
        }
        let mut client = RpcClient::connect(&sock);
        client.hello();
        let said = lists(&mut client, "~");
        assert_eq!(said["result"]["whole"], system.home(), "{said}");
        assert_eq!(system.asked(), [format!("passwd {NUMBER}")]);
    }
}

/// REQ-DAEMON-067: with no `SHELL`, the login shell asked is the entry's.
#[test]
fn req_daemon_067_no_shell_in_the_environment() {
    let system = System::new();
    let shell = format!(
        "echo \"$1\" >> '{}'\nexec '{}' \"$@\"",
        system.at("shelled").display(),
        double("login-shell").display()
    );
    script(&system.at("bin/bash"), &shell);
    for empty in [false, true] {
        let mut command = system.hers(&["SHELL"]);
        if empty {
            command.env("SHELL", "");
        }
        drop(system.env.spawns(command));
    }
    let shelled = fs::read_to_string(system.at("shelled")).unwrap_or_default();
    assert_eq!(shelled, "-ilc\n-ilc\n");
}

/// REQ-DAEMON-067: with no name in the environment, a client is called by the entry's.
#[test]
fn req_daemon_067_no_name_in_the_environment() {
    let system = System::new();
    for empty in [false, true] {
        let mut command = system.hers(&["LOGNAME", "USER"]);
        if empty {
            command.env("LOGNAME", "").env("USER", "");
        }
        let _daemon = system.env.spawns(command);
        let mut client = system.client();
        assert_eq!(called(&mut client, &system.env), "dana@cli");
        leaves(&system.env, &mut client);
    }
}

/// REQ-DAEMON-067: the home, the shell and the name of the daemon's own user are one question.
#[test]
fn req_daemon_067_all_of_ones_own_is_asked_once() {
    let system = System::new();
    script(
        &system.at("bin/bash"),
        &format!("exec '{}' \"$@\"", double("login-shell").display()),
    );
    let command = system.hers(&["HOME", "SHELL", "LOGNAME", "USER"]);
    let _daemon = system.env.spawns(command);
    let mut client = system.client();
    assert_eq!(called(&mut client, &system.env), "dana@cli");
    assert_eq!(lists(&mut client, "~")["result"]["whole"], system.home());
    assert_eq!(system.asked(), [format!("passwd {NUMBER}")]);
    leaves(&system.env, &mut client);
}

/// REQ-DAEMON-067: a user of `/etc/passwd` has the home it says, and `getent` is not asked.
#[test]
fn req_daemon_067_a_user_of_etc_passwd() {
    let all = fs::read_to_string("/etc/passwd").unwrap();
    let mut all = all.lines().map(|line| line.split(':').collect::<Vec<_>>());
    let readable = |home: &str| home.len() > 1 && fs::read_dir(home).is_ok();
    let user = all.find(|one| one.len() == 7 && one[2] != "0" && readable(one[5]));
    let user = user.expect("a user of the system's with a home");
    let system = System::new();
    let _daemon = system.env.spawns(system.cmd());
    let said = lists(&mut system.client(), &format!("~{}", user[0]));
    let whole = fs::canonicalize(user[5]).unwrap();
    assert_eq!(said["result"]["whole"], json!(whole), "{said}");
    assert!(system.asked().is_empty(), "{:?}", system.asked());
}

/// REQ-DAEMON-067: `getent` is not asked where the environment says it all.
#[test]
fn req_daemon_067_everything_set() {
    let system = System::new();
    let _daemon = system.env.spawns(system.hers(&[]));
    let mut client = system.client();
    let home = json!(system.env.tmp.path());
    assert_eq!(lists(&mut client, "~")["result"]["whole"], home);
    assert_eq!(called(&mut client, &system.env), "me@cli");
    leaves(&system.env, &mut client);
    assert!(system.asked().is_empty(), "{:?}", system.asked());
}

/// REQ-DAEMON-068: a system without `getent`.
#[test]
fn req_daemon_068_no_getent() {
    let system = System::new();
    fs::remove_file(system.at("bin/getent")).unwrap();
    // As `daemon` it has the `PATH` it was given, and no directory of the system's beside it.
    let mut command = system.cmd();
    command.env("PATH", system.at("bin"));
    command.arg("daemon").stdin(Stdio::null());
    command.stdout(Stdio::null()).stderr(Stdio::null());
    assert!(command.status().unwrap().success());
    eventually("it listens", || system.env.is_up());
    let mut client = system.client();
    let said = lists(&mut client, "~dana");
    assert_eq!(refused(&said), (404, unknown("~dana").as_str()));
}

/// REQ-DAEMON-068: a name nobody has, and an entry that a `getent` which fails says all the same.
#[test]
fn req_daemon_068_a_getent_that_fails() {
    for fails in ["", "echo \"$2:x:7:7::/tmp:/bin/sh\"; "] {
        let system = System::answering(&format!("{fails}exit 2"));
        let _daemon = system.env.spawns(system.cmd());
        let mut client = system.client();
        let given = json!({"workspace": "~nobodyknown/project"});
        let said = client.call("hosts.open", given);
        assert_eq!(refused(&said), (400, NO_HOME));
        assert_eq!(system.asked(), ["passwd nobodyknown"]);
    }
}

/// REQ-DAEMON-067: a service may know a user by more names than the one of the entry, as one does
/// that passes over capitals, or takes a domain with the name: the entry it gives is theirs.
#[test]
fn req_daemon_067_a_user_by_another_of_their_names() {
    let system = System::new();
    let answers = format!("echo \"$*\" >> '{}'\n", system.at("asked").display());
    let answers = format!("{answers}echo '{}'", system.entry());
    script(&system.at("bin/getent"), &answers);
    let _daemon = system.env.spawns(system.cmd());
    let mut client = system.client();
    let home = system.home();
    for name in ["Dana", "dana@corp.example", "CORP\\dana", "20500a"] {
        let said = lists(&mut client, &format!("~{name}"));
        assert_eq!(said["result"]["whole"], home, "{name}: {said}");
    }
    assert_eq!(system.asked().len(), 4);
}

/// REQ-DAEMON-068: what is no entry, or one among others that are not of the name asked for, is
/// none.
#[test]
fn req_daemon_068_an_answer_that_is_no_entry_of_hers() {
    let system = System::answering(". \"${0%/*}/answer\"");
    let _daemon = system.env.spawns(system.cmd());
    let mut client = system.client();
    let home = system.home();
    let others = format!("echo 'erin:x:{NUMBER}:{NUMBER}::{home}:/bin/sh'");
    for answer in [
        "",
        "echo dana",
        "echo 'usage: getent database [key ...]'",
        &format!("echo 'dana:x:{NUMBER}'"),
        &format!("echo 'dana:x:{NUMBER}:{NUMBER}::{home}'"),
        &format!("echo 'dana:x:{NUMBER}:{NUMBER}::{home}:/bin/sh:more'"),
        &format!("echo 'dana:x:many:{NUMBER}::{home}:/bin/sh'"),
        &format!("echo ':x:{NUMBER}:{NUMBER}::{home}:/bin/sh'"),
        &format!("{others}\n{others}"),
        &format!("{others}\necho more"),
        r"printf '\377\376\0:\0:::::\n'",
        "while :; do echo dana:dana:dana:dana; done",
    ] {
        fs::write(system.at("bin/answer"), answer).unwrap();
        let said = lists(&mut client, "~dana");
        assert_eq!(refused(&said), (404, unknown("~dana").as_str()), "{answer}");
    }
    // Hers among others is hers.
    let hers = format!("{others}\necho '{}'", system.entry());
    fs::write(system.at("bin/answer"), hers).unwrap();
    assert_eq!(lists(&mut client, "~dana")["result"]["whole"], home);
}

/// What a client asks while another's question waits for a `getent` that never ends: whether that
/// was answered meanwhile, and the question itself in time, with what it was answered and who asked.
fn meanwhile(system: &System, method: &str, params: &Value) -> (bool, Value, RpcClient) {
    let (mut first, mut second) = (system.client(), system.client());
    let _ = fs::remove_file(system.at("pids"));
    let asked = json!({"jsonrpc": "2.0", "id": 999, "method": method, "params": params});
    let began = Instant::now();
    first.send_raw(&asked.to_string());
    let pids = || {
        let all = fs::read_to_string(system.at("pids")).unwrap_or_default();
        all.lines()
            .filter_map(|one| one.parse().ok())
            .collect::<Vec<i32>>()
    };
    eventually("getent is asked", || pids().len() == 2);
    let pids = pids();
    second.does("runs.list", json!({}));
    let waited = processes::runs(pids[0]);
    let said = loop {
        let said = first.read_json();
        if said["id"] == 999 {
            break said;
        }
    };
    let in_time = began.elapsed() < Duration::from_secs(6);
    eventually("getent and what it started are ended", || {
        !pids.iter().any(|one| processes::runs(*one))
    });
    (waited && in_time, said, first)
}

/// REQ-DAEMON-068: a directory service that does not answer holds up whoever asked for a user of
/// it, for 5 seconds, and nobody else, even where the daemon works on one processor.
#[test]
fn req_daemon_068_a_service_that_does_not_answer() {
    // It lets a request to end be, as does what it started.
    let system = System::answering(
        "trap '' TERM INT HUP\nsleep 1000 &\n\
         printf '%s\\n' $$ $! > \"${0%/*}/../pids\"\nwait\nsleep 1000",
    );
    let mut command = system.hers(&["LOGNAME", "USER"]);
    processes::on_one_processor(&mut command);
    let _daemon = system.env.spawns(command);
    let gone = unknown("~dana");
    for (method, params, refusal) in [
        ("paths.list", json!({"at": "~dana"}), (404, &*gone)),
        ("hosts.open", json!({"workspace": "~dana"}), (400, NO_HOME)),
    ] {
        // A machine with much else to do may take longer over either than the daemon does.
        let held = (0..3).any(|_| {
            let (held, said, _) = meanwhile(&system, method, &params);
            assert_eq!(refused(&said), refusal);
            held
        });
        assert!(held, "{method}");
    }
    // Her own name is asked for once.
    let given = json!({"workspace": system.env.workspace});
    let (held, said, first) = meanwhile(&system, "epic.attach", &given);
    assert!(said.get("result").is_some(), "{said}");
    assert!(held);
    let mut client = system.client();
    assert_eq!(called(&mut client, &system.env), "somebody@cli#2");
    drop(first);
    let own = format!("passwd {NUMBER}");
    let asked = system.asked().into_iter().filter(|one| *one == own);
    assert_eq!(asked.count(), 1, "whoever attaches next does not wait too");
    leaves(&system.env, &mut client);
}

/// REQ-DAEMON-068: a number is no name, though `getent` finds its user, and a name that reads as
/// an option is not asked for at all.
#[test]
fn req_daemon_068_what_is_no_name() {
    let system = System::new();
    let _daemon = system.env.spawns(system.cmd());
    let mut client = system.client();
    // As the system's `getent` takes them for its number, whatever stands before it.
    let entry = system.entry();
    let answers = format!(
        "echo \"$*\" >> '{}'\necho '{entry}'",
        system.at("asked").display()
    );
    script(&system.at("bin/getent"), &answers);
    for number in ["", "+", " ", "\t +", " -"].map(|one| format!("~{one}{NUMBER}")) {
        let said = lists(&mut client, &number);
        assert_eq!(refused(&said), (404, unknown(&number).as_str()));
    }
    let before = system.asked();
    for one in ["~--help", "~-s", "~-"] {
        let said = lists(&mut client, one);
        assert_eq!(refused(&said), (404, unknown(one).as_str()));
    }
    assert_eq!(system.asked(), before);
}

/// REQ-DAEMON-068: with no home at all `run` does not start, and leaves nothing behind.
#[test]
fn req_daemon_068_no_home_at_all() {
    let system = System::new();
    let home = system.home();
    let erins = format!("echo 'erin:x:7:7::{home}:/bin/sh'");
    for (does, home) in [("exit 2", None), ("exit 2", Some("")), (&erins, None)] {
        script(&system.at("bin/getent"), does);
        let empty = tempfile::tempdir_in(system.env.tmp.path()).unwrap();
        for one in ["here", "tmp"] {
            fs::create_dir(empty.path().join(one)).unwrap();
        }
        let mut command = system.hers(&["HOME"]);
        for one in BASES {
            command.env_remove(one);
        }
        command.envs(home.map(|home| ("HOME", home)));
        command.current_dir(empty.path().join("here"));
        command.env("TMPDIR", empty.path().join("tmp"));
        command.arg("run").stdin(Stdio::null());
        command.stdout(Stdio::null()).stderr(Stdio::piped());
        let mut daemon = DaemonGuard(command.spawn().unwrap());
        let status = daemon.ends();
        let mut why = String::new();
        let mut from = daemon.0.stderr.take().unwrap();
        from.read_to_string(&mut why).unwrap();
        assert!(!status.success(), "{does}: {why}");
        assert!(why.lines().any(|line| line.ends_with(NO_HOME)), "{why}");
        for one in ["here", "tmp"] {
            let mut made = fs::read_dir(empty.path().join(one)).unwrap();
            assert!(made.next().is_none(), "{does}: {one}");
        }
    }
}

/// REQ-DAEMON-069: what the daemon starts has the home it found, where it was told none, coganchor
/// and an agent's own processes among it.
#[test]
fn req_daemon_069_everything_started_has_the_home_that_was_found() {
    // Each in a machine of its own: the controller of the one would be there for the other.
    for home in [None, Some("")] {
        let system = System::new();
        let env = &system.env;
        let said = system.at("coganchor.home");
        let program = system.at("bin/coganchor");
        let built = Path::new(common::daemon_bin()).with_file_name("coganchor");
        let notes = format!(
            "echo \"$1 HOME=$HOME\" >> '{}'\nexec '{}' \"$@\"",
            said.display(),
            built.display()
        );
        script(&program, &notes);
        let mut settings = fs::read_to_string(env.settings_toml()).unwrap();
        settings += &format!("coganchor = {program:?}\n[machines.double.one]\n");
        fs::write(env.settings_toml(), settings).unwrap();
        // A profile may take away what the shell was given.
        script(&system.at("bin/bash"), "shift; unset HOME\neval \"$@\"");
        let mut command = system.hers(&["HOME", "SHELL"]);
        command.envs(home.map(|home| ("HOME", home)));
        let _daemon = env.spawns(command);
        let mut client = system.client();
        let found = Some(system.home());
        assert_eq!(system.runners_home(&mut client), found);

        let attached = client.does("epic.attach", json!({"workspace": env.workspace}));
        let epic = tasked(env, &attached["sub"], "wait");
        // Of a harness that keeps its sessions at home unless it is supervised: whether this
        // machine can is asked of coganchor.
        let double = env.data.join("hmz/harnessdrivers/double");
        fs::write(double.join("profile.json"), r#"{"told": false}"#).unwrap();
        client.does("epic.start", epic);
        common::flows::waits(env);
        let all = processes::those_of(&env.tmp.path().to_string_lossy());
        let of = |what: &str| {
            let one = all.iter().find(|(_, line)| line.contains(what));
            let (pid, _) = one.unwrap_or_else(|| panic!("no {what}: {all:?}"));
            let environ = processes::environ(*pid);
            let mut home = environ.iter().filter_map(|one| one.strip_prefix("HOME="));
            home.next().map(ToOwned::to_owned)
        };
        for one in [" runner ", "flow_worker.py"] {
            assert_eq!(of(one), found, "{one}");
        }
        let home = system.home();
        eventually("coganchor is started", || said.exists());
        let told = fs::read_to_string(&said).unwrap();
        for line in told.lines() {
            assert!(line.ends_with(&format!("HOME={home}")), "{line}");
        }
        leaves(env, &mut client);
    }
}

/// REQ-DAEMON-069: a `HOME` that is set is handed on as it is.
#[test]
fn req_daemon_069_home_set() {
    let system = System::new();
    let other = system.at("other").display().to_string();
    let mut command = system.hers(&[]);
    command.env("HOME", &other);
    let _daemon = system.env.spawns(command);
    let said = system.runners_home(&mut system.client());
    assert_eq!(said, Some(other));
}
