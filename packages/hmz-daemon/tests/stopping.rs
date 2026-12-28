//! Black-box tests of what a daemon that stops leaves behind, and of one started meanwhile.
//! Derived from `protocol/daemon/{hmz-daemon.1.scd,behavior.md,effects.yaml}`.

mod common;

use std::io::Read;
use std::os::fd::AsRawFd;
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::drivers::{Driver, daemon, settings};
use common::processes::runs;
use common::{DaemonGuard, IsolatedEnv, RpcClient};

/// How long a daemon waits for one that is there and takes no connection.
const GOING: Duration = Duration::from_secs(if cfg!(target_os = "linux") { 30 } else { 8 });

fn eventually(what: &str, mut holds: impl FnMut() -> bool) {
    let until = Instant::now() + Duration::from_secs(60);
    while !holds() {
        assert!(Instant::now() < until, "never: {what}");
        std::thread::sleep(Duration::from_millis(10));
    }
}

fn client(env: &IsolatedEnv) -> RpcClient {
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());
    client
}

fn terminates(daemon: &DaemonGuard) {
    let pid = nix::unistd::Pid::from_raw(daemon.0.id().try_into().unwrap());
    nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGTERM).unwrap();
}

/// Has a driver that ignores `SIGTERM` run `command`, then `after` once that ended, and write down
/// its own number and that of a program it started.
fn runs_on(root: &Path, command: &str, after: &str) {
    let at = root.join("hmz.toml");
    let said = std::fs::read_to_string(&at).unwrap();
    let script = format!(
        "trap '' TERM; sleep 600 & echo $! > child; echo $$ > new; mv new driver; {command}; {after}"
    );
    let program = command.split(' ').next_back().unwrap();
    let was = format!("command = [\"python3\", \"{program}\"]");
    assert!(said.contains(&was), "{said}");
    let now = format!("command = {}", json!(["sh", "-c", script]));
    std::fs::write(at, said.replace(&was, &now)).unwrap();
}

/// The number a driver wrote down, of itself or of what it started.
fn pid(root: &Path, name: &str) -> i32 {
    let said = std::fs::read_to_string(root.join(name)).unwrap();
    said.trim().parse().unwrap()
}

/// A home whose only harness driver has an account, and goes on once its standard input ended.
fn hanging() -> (IsolatedEnv, Driver) {
    let env = IsolatedEnv::new();
    settings(&env, "");
    let ways = json!([{"name": "key", "about": "a key",
                       "asks": [{"env": "ONE_KEY", "about": "it", "secret": true}]}]);
    let one = Driver::install(&env, "one", 10, &[], json!({"profile": {"ways": ways}}));
    runs_on(&one.0, "python3 harness_driver.py", "exec sleep 600");
    let models = json!([{"name": "m", "efforts": ["high"]}]);
    one.says("models.json", &json!({"work": models}));
    (env, one)
}

fn has_an_account(client: &mut RpcClient) {
    let made = json!({"cli": "one", "name": "work", "way": "key", "answers": {"ONE_KEY": "x"}});
    client.does("accounts.create", made);
}

/// That a daemon that was terminated has ended by itself, and left nothing of a driver.
fn leaves_none(mut daemon: DaemonGuard, driver: &Driver) {
    let all = ["driver", "child"].map(|one| pid(&driver.0, one));
    assert!(all.iter().all(|one| runs(*one)), "it had ended before");
    terminates(&daemon);
    assert_eq!(daemon.ends().code(), Some(0));
    none_is_left(all);
}

/// That none of them goes on, now that the daemon has ended. One that was killed may take a moment
/// to be gone where much else runs; one that was not goes on for ten minutes, and nobody is there
/// any more to end it.
fn none_is_left(all: [i32; 2]) {
    eventually(&format!("the last of {all:?} goes"), || {
        !all.iter().any(|one| runs(*one))
    });
}

/// REQ-DAEMON-056 (A driver that hangs as it ends).
#[test]
fn req_daemon_056_a_driver_that_hangs_as_it_ends_is_not_left() {
    let (env, one) = hanging();
    let daemon = daemon(&env);
    let mut client = client(&env);
    has_an_account(&mut client);
    client.does("accounts.models", json!({"cli": "one", "name": "work"}));
    assert_eq!(one.asked("models.list").len(), 1);
    leaves_none(daemon, &one);
}

/// REQ-DAEMON-056 (A driver that is still answering).
#[test]
fn req_daemon_056_a_driver_that_never_answers_is_not_left() {
    let (env, one) = hanging();
    std::fs::write(one.0.join("work.wait"), "").unwrap();
    let daemon = daemon(&env);
    let mut client = client(&env);
    has_an_account(&mut client);
    let asks = json!({"jsonrpc": "2.0", "id": 9, "method": "accounts.models",
                      "params": {"cli": "one", "name": "work"}});
    client.send_raw(&asks.to_string());
    eventually("it is asked", || !one.asked("models.list").is_empty());
    leaves_none(daemon, &one);
}

/// REQ-DAEMON-056: nor is one left by a daemon that goes because nobody is there any more, which
/// had it end before.
#[test]
fn req_daemon_056_one_that_goes_once_it_is_alone_leaves_no_driver() {
    let (env, one) = hanging();
    let (status, said) = readied(env.cmd());
    assert_eq!((status, said.as_str()), (Some(0), "listening\n"));
    let record = std::fs::read(env.daemon_json()).unwrap();
    let record: Value = serde_json::from_slice(&record).unwrap();
    let daemon: i32 = record["pid"].as_i64().unwrap().try_into().unwrap();
    let mut client = client(&env);
    has_an_account(&mut client);
    client.does("accounts.models", json!({"cli": "one", "name": "work"}));
    let all = ["driver", "child"].map(|name| pid(&one.0, name));
    drop(client);
    eventually("the daemon goes", || !runs(daemon));
    none_is_left(all);
}

/// REQ-DAEMON-056 (An env driver that takes its time): it is let be however long it takes, which
/// is until this test lets it.
#[test]
fn req_daemon_056_an_env_driver_takes_down_what_it_opened() {
    let env = IsolatedEnv::new();
    settings(&env, "");
    let at = env.env_driver("slow");
    std::fs::write(at.join("open"), "").unwrap();
    let after = "touch ending; while [ -e open ]; do sleep 0.02; done; touch closed";
    runs_on(&at, "python3 env_driver.py", after);
    let mut daemon = daemon(&env);
    let check = json!({"driver": "slow", "name": "box", "config": {"host": "h"}});
    let said = client(&env).does("machines.check", check);
    assert_eq!(said["reached"], true, "{said}");
    eventually("its input ends", || at.join("ending").exists());
    let driver = pid(&at, "driver");
    terminates(&daemon);
    assert_eq!(daemon.ends().code(), Some(0));
    assert!(runs(driver) && !at.join("closed").exists());
    std::fs::remove_file(at.join("open")).unwrap();
    eventually("it takes it down", || at.join("closed").exists());
}

/// `daemon --ready-fd N`: how the parent ended, and all that was written to the descriptor.
fn readied(mut command: Command) -> (Option<i32>, String) {
    let (mut reading, writing) = std::io::pipe().unwrap();
    let fd = writing.as_raw_fd();
    command
        .args(["daemon", "--ready-fd", &fd.to_string()])
        .env("HMZ_PYTHON", "/nonexistent/python3")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    // SAFETY: one async-signal-safe call between the fork and the exec.
    unsafe {
        command.pre_exec(move || match libc::fcntl(fd, libc::F_SETFD, 0) {
            0 => Ok(()),
            _ => Err(std::io::Error::last_os_error()),
        });
    }
    let status = command.status().unwrap();
    drop(writing);
    let mut said = String::new();
    reading.read_to_string(&mut said).unwrap();
    (status.code(), said)
}

/// `run` where it is not to start: how it ended, why it said it did, and how long that took.
fn refused(env: &IsolatedEnv) -> (Option<i32>, String, Duration) {
    let since = Instant::now();
    let mut command = env.cmd();
    command.arg("run").stdout(Stdio::null());
    let mut daemon = DaemonGuard(command.stderr(Stdio::piped()).spawn().unwrap());
    let status = daemon.ends();
    let took = since.elapsed();
    let mut why = String::new();
    let mut said = daemon.0.stderr.take().unwrap();
    said.read_to_string(&mut why).unwrap();
    (status.code(), why, took)
}

fn named(pid: u32) -> String {
    format!("hmz-daemon: a daemon is already running (pid {pid})\n")
}

/// REQ-DAEMON-064 (The other one goes).
#[test]
fn req_daemon_064_one_that_is_going_is_waited_for() {
    let (env, _one) = hanging();
    let mut first = daemon(&env);
    let mut there = client(&env);
    has_an_account(&mut there);
    there.does("accounts.models", json!({"cli": "one", "name": "work"}));
    terminates(&first);
    // From then on it takes no connection, and waits for its driver.
    assert!(there.is_closed_unanswered());
    eventually("it takes none", || common::listener(&env.sock()).is_none());
    assert_eq!(first.0.try_wait().unwrap(), None);
    let (status, said) = readied(env.cmd());
    assert_eq!((status, said.as_str()), (Some(0), "listening\n"));
    // Its lock is the last that it lets go of: what is left is the end of its process.
    let since = Instant::now();
    assert_eq!(first.ends().code(), Some(0));
    let took = since.elapsed();
    assert!(took < Duration::from_secs(5), "{took:?}");
    client(&env).does("hosts.list", json!({}));
}

/// REQ-DAEMON-064 (The other one takes connections).
#[test]
fn req_daemon_064_one_that_takes_connections_is_not_waited_for() {
    let env = IsolatedEnv::new();
    settings(&env, "");
    let first = daemon(&env);
    let mut there = client(&env);
    let (code, why, took) = refused(&env);
    assert_eq!((code, why), (Some(1), named(first.0.id())));
    assert!(took < GOING, "{took:?}");
    there.does("hosts.list", json!({}));
    client(&env).does("hosts.list", json!({}));
}

/// REQ-DAEMON-064 (The other one stays): its lock says whose it is on Linux, and its record does
/// elsewhere.
#[test]
fn req_daemon_064_one_that_stays_is_named_once_the_time_is_over() {
    let env = IsolatedEnv::new();
    let machine = env.daemon_json().parent().unwrap().to_owned();
    let made = std::os::unix::fs::DirBuilderExt::mode(&mut std::fs::DirBuilder::new(), 0o700)
        .create(&machine);
    made.unwrap();
    let pid = std::process::id();
    let record = json!({"pid": pid, "started": "2026-01-02T03:04:05Z", "kind": "daemon"});
    std::fs::write(env.daemon_json(), record.to_string()).unwrap();
    let lock = std::fs::File::create(machine.join("daemon.lock")).unwrap();
    let how = nix::fcntl::FlockArg::LockExclusiveNonblock;
    let lock = nix::fcntl::Flock::lock(lock, how).unwrap();
    #[cfg(target_os = "linux")]
    {
        let whole = libc::flock {
            l_type: libc::F_WRLCK as libc::c_short,
            l_whence: libc::SEEK_SET as libc::c_short,
            l_start: 0,
            l_len: 0,
            l_pid: 0,
        };
        nix::fcntl::fcntl(&*lock, nix::fcntl::FcntlArg::F_SETLK(&whole)).unwrap();
    }
    let (code, why, took) = refused(&env);
    assert_eq!((code, why), (Some(1), named(pid)));
    assert!(took >= GOING && took < GOING * 2, "{took:?}");
    drop(lock);
}
