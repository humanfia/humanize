//! Black-box tests of the daemon's own life: its commands, its files, its signals, the
//! environment `run` takes and when a detached one goes. Derived from
//! `protocol/daemon/{hmz-daemon.1.scd,behavior.md,schemas}`.

mod common;

use std::io::{BufRead, BufReader, Read, Write};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{MetadataExt, PermissionsExt};
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, ExitStatus, Stdio};
use std::time::{Duration, Instant};

use serde_json::{Value, json};
use time::OffsetDateTime;
use time::format_description::well_known::Rfc3339;

use common::flows::{offered, tasked};
use common::pythons::{python_with, script};
use common::{DaemonGuard, IsolatedEnv, RpcClient, processes};

fn local(env: &IsolatedEnv) -> RpcClient {
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());
    client
}

fn eventually(what: &str, seconds: u64, mut holds: impl FnMut() -> bool) {
    let until = Instant::now() + Duration::from_secs(seconds);
    while !holds() {
        assert!(Instant::now() < until, "never: {what}");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// A home of these tests goes once nothing of it runs, not even what was only starting: that would
/// have no runtime directory left, and make the one that every Humanize without one shares.
#[test]
fn nothing_outlives_a_home_of_these_tests() {
    let env = IsolatedEnv::new();
    let home = env.tmp.path().to_string_lossy().into_owned();
    // Each starts the next in a session of its own, and ends; the tenth starts none.
    let again = "import subprocess, sys, time\n\
                 time.sleep(0.4)\n\
                 left = int(sys.argv[1])\n\
                 again = [*sys.orig_argv[:-1], str(left - 1)]\n\
                 left and subprocess.Popen(again, start_new_session=True)\n\
                 time.sleep(0.4)";
    let mut first = Command::new("python3");
    first
        .args(["-c", again, "9"])
        .env("XDG_RUNTIME_DIR", env.runtime());
    let mut first = first.spawn().unwrap();
    assert!(first.wait().unwrap().success());
    eventually("the next one runs", 10, || {
        !processes::those_of(&home).is_empty()
    });
    drop(env);
    let left = processes::those_of(&home);
    processes::ends_those_of(&home);
    assert_eq!(left, []);
    assert!(!Path::new(&home).exists());
}

fn signals(pid: i64, how: i32) {
    // SAFETY: a plain system call; the pid is of a daemon this test started.
    unsafe { libc::kill(pid as i32, how) };
}

fn runs(pid: i64) -> bool {
    // SAFETY: as above, and nothing is sent.
    unsafe { libc::kill(pid as i32, 0) == 0 }
}

/// Waits for a child for so long, and no longer.
fn ended(child: &mut Child, within: Duration) -> ExitStatus {
    let until = Instant::now() + within;
    loop {
        if let Some(status) = child.try_wait().unwrap() {
            return status;
        }
        assert!(Instant::now() < until, "it is still there");
        std::thread::sleep(Duration::from_millis(10));
    }
}

/// `run` where it is not to start: how it ended, and why it said it did.
fn refused(env: &IsolatedEnv) -> (Option<i32>, String) {
    let mut command = env.cmd();
    command.arg("run").stdout(Stdio::piped());
    let mut daemon = DaemonGuard(command.stderr(Stdio::piped()).spawn().unwrap());
    let status = ended(&mut daemon.0, HELD * 5);
    let mut why = String::new();
    let mut said = daemon.0.stdout.take().unwrap();
    said.read_to_string(&mut why).unwrap();
    assert_eq!(why, "", "what is wrong is said on stderr alone");
    let mut said = daemon.0.stderr.take().unwrap();
    said.read_to_string(&mut why).unwrap();
    (status.code(), why)
}

/// Whom the record of a home names; 0 where there is none.
fn recorded(env: &IsolatedEnv) -> i64 {
    let record = std::fs::read_to_string(env.daemon_json()).unwrap_or_default();
    let record: Value = serde_json::from_str(&record).unwrap_or_default();
    record["pid"].as_i64().unwrap_or(0)
}

/// A detached daemon, ended with its home.
struct Detached {
    pid: i64,
    /// What it said on its descriptor, until it closed that.
    said: String,
    started: Instant,
}

impl Detached {
    fn start(env: &IsolatedEnv, change: impl FnOnce(&mut Command)) -> Self {
        let mut command = env.cmd();
        change(&mut command);
        let (status, said) = readied(command);
        assert_eq!(status.code(), Some(0));
        Self {
            pid: recorded(env),
            said,
            started: Instant::now(),
        }
    }
}

impl Drop for Detached {
    fn drop(&mut self) {
        if self.pid > 1 {
            signals(self.pid, libc::SIGTERM);
        }
    }
}

/// `daemon --ready-fd N`: how the parent ended, and all that was written to the descriptor.
fn readied(mut command: Command) -> (ExitStatus, String) {
    // Closed in what other tests start meanwhile, which would hold it open.
    let (mut reading, writing) = std::io::pipe().unwrap();
    let fd = writing.as_raw_fd();
    command.args(["daemon", "--ready-fd", &fd.to_string()]);
    command.stdin(Stdio::null()).stdout(Stdio::null());
    // SAFETY: one async-signal-safe call between the fork and the exec.
    unsafe {
        command.pre_exec(move || match libc::fcntl(fd, libc::F_SETFD, 0) {
            0 => Ok(()),
            _ => Err(std::io::Error::last_os_error()),
        });
    }
    let status = command.stderr(Stdio::null()).status().unwrap();
    drop(writing);
    let mut said = String::new();
    reading.read_to_string(&mut said).unwrap();
    (status, said)
}

/// REQ-DAEMON-015: what `daemon` says and leaves: one line on its descriptor, its record and its
/// sockets, in a session it does not lead and out of the directory it was started in.
#[test]
fn req_daemon_015_daemon_detaches_and_says_it_listens() {
    let env = IsolatedEnv::new();
    let since = OffsetDateTime::now_utc().replace_nanosecond(0).unwrap();
    let daemon = Detached::start(&env, |command| {
        command.current_dir(&env.workspace).env("TZ", "AWAY-9");
    });
    assert_eq!(daemon.said, "listening\n");
    // SAFETY: plain queries.
    let (session, own) = unsafe { (libc::getsid(daemon.pid as i32), libc::getsid(0)) };
    assert!(session != own && i64::from(session) != daemon.pid);
    let stands = processes::directory(daemon.pid as i32).unwrap();
    assert_eq!(stands, env.tmp.path().canonicalize().unwrap());

    let text = std::fs::read_to_string(env.daemon_json()).unwrap();
    let record: Value = serde_json::from_str(&text).unwrap();
    let schema = include_str!("../../../protocol/daemon/schemas/daemon-record.schema.json");
    let schema: Value = serde_json::from_str(schema).unwrap();
    let schema = jsonschema::validator_for(&schema).unwrap();
    assert!(schema.is_valid(&record), "{text}");
    // In UTC and to the second, wherever the daemon is.
    let started = &record["started"];
    let at = started.as_str().unwrap();
    assert_eq!(at.len(), "2026-01-02T03:04:05Z".len(), "{at}");
    let at = OffsetDateTime::parse(at, &Rfc3339).unwrap();
    assert!((since..=OffsetDateTime::now_utc()).contains(&at), "{at}");
    let whole =
        json!({"pid": daemon.pid, "started": started, "kind": "daemon", "protocol": "4.16.0"});
    assert_eq!(text, serde_json::to_string_pretty(&whole).unwrap() + "\n");
    for one in [env.sock(), env.ingress_sock(), env.daemon_json()] {
        let mode = std::fs::metadata(&one).unwrap().permissions().mode();
        assert_eq!(mode & 0o777, 0o600, "{}", one.display());
    }

    // A second one says why it does not start, at once where a lock tells whose it is, and
    // leaves the first alone.
    let since = Instant::now();
    let (status, said) = {
        let mut command = env.cmd();
        command.current_dir(&env.workspace);
        readied(command)
    };
    let since = since.elapsed();
    assert!(since < HELD || !cfg!(target_os = "linux"), "{since:?}");
    assert_eq!(status.code(), Some(0));
    let why = format!("a daemon is already running (pid {})\n", daemon.pid);
    assert_eq!(said, why);
    let (second, told) = refused(&env);
    assert_eq!(second, Some(1));
    assert!(told.contains(&daemon.pid.to_string()), "{told}");
    local(&env).does("hosts.list", json!({}));
}

/// REQ-DAEMON-015: started at once by several, one runs, and each other names it or says so.
#[test]
fn req_daemon_015_one_daemon_a_machine() {
    let env = IsolatedEnv::new();
    let mut all: Vec<_> = (0..8)
        .map(|_| {
            let mut command = env.cmd();
            command
                .arg("run")
                .stdout(Stdio::null())
                .stderr(Stdio::null());
            DaemonGuard(command.spawn().unwrap())
        })
        .collect();
    eventually("all but one have gone", 20, || {
        let gone = all.iter_mut().filter_map(|one| one.0.try_wait().unwrap());
        gone.count() == 7
    });
    let left: Vec<_> = all
        .iter_mut()
        .filter_map(|one| one.0.try_wait().unwrap())
        .collect();
    assert!(left.iter().all(|one| one.code() == Some(1)), "{left:?}");
    eventually("the one listens", 5, || {
        all.iter().any(|one| one.listens(&env.sock()))
    });
    local(&env).does("hosts.list", json!({}));
}

/// REQ-DAEMON-015: a daemon serves nobody before `daemon.json` is there and names it, however
/// soon after its socket is bound a client says hello.
#[test]
fn req_daemon_015_its_record_is_there_before_it_serves() {
    let env = IsolatedEnv::new();
    for _ in 0..10 {
        let mut command = env.cmd();
        command.arg("run").stdout(Stdio::null());
        let mut daemon = DaemonGuard(command.stderr(Stdio::null()).spawn().unwrap());
        let until = Instant::now() + Duration::from_secs(10);
        while !daemon.listens(&env.sock()) {
            assert!(Instant::now() < until, "it does not listen");
            std::thread::yield_now();
        }
        drop(local(&env));
        let record = std::fs::read_to_string(env.daemon_json()).unwrap();
        let record: Value = serde_json::from_str(&record).unwrap();
        assert_eq!(record["pid"], daemon.0.id());
        // Leaves its files, which the next one is not to be taken for.
        daemon.kill();
    }
}

/// REQ-DAEMON-015, daemon-record.schema.json: whoever connects finds the daemon by its record,
/// however soon after. Stopped as it is first connected to, it stays as that client found it.
#[test]
fn req_daemon_015_whoever_connects_finds_its_record() {
    let env = IsolatedEnv::new();
    for _ in 0..20 {
        let mut command = env.cmd();
        command.arg("run").stdout(Stdio::null());
        let mut daemon = DaemonGuard(command.stderr(Stdio::null()).spawn().unwrap());
        let until = Instant::now() + Duration::from_secs(60);
        while !daemon.listens(&env.sock()) {
            assert!(Instant::now() < until, "it does not listen");
            std::hint::spin_loop();
        }
        let pid = i64::from(daemon.0.id());
        signals(pid, libc::SIGSTOP);
        assert_eq!(recorded(&env), pid);
        // Leaves its files, which the next one is not to be taken for.
        daemon.kill();
    }
}

/// REQ-DAEMON-015: a daemon takes the place of a listener that a killed one left behind, where a
/// connection is taken and answered by nobody. No test is to take that one for the daemon's own.
#[test]
fn req_daemon_015_one_left_behind_is_not_taken_for_it() {
    let env = IsolatedEnv::new();
    let machine = env.runtime().join("hmz");
    std::fs::create_dir(&machine).unwrap();
    std::fs::set_permissions(machine, std::fs::Permissions::from_mode(0o700)).unwrap();
    let left = std::os::unix::net::UnixListener::bind(env.sock()).unwrap();
    let _daemon = env.spawn_foreground();
    let served = std::thread::spawn({
        let sock = env.sock();
        move || RpcClient::connect(&sock).hello()
    });
    std::thread::sleep(Duration::from_millis(100));
    drop(left);
    assert!(served.join().unwrap().get("result").is_some());
}

/// How long a daemon waits for a lock that no daemon is there to hold.
const HELD: Duration = Duration::from_secs(2);

/// Waits until a daemon starting has found the lock of a home held, and has tried it again: it
/// sees to the mode of the file each time.
fn tries_again(env: &IsolatedEnv) {
    let at = env.runtime().join("hmz/daemon.lock");
    let changed = || {
        let about = std::fs::metadata(&at).unwrap();
        (about.ctime(), about.ctime_nsec())
    };
    for _ in 0..2 {
        let was = changed();
        eventually("it tries the lock", 10, || changed() != was);
    }
}

/// The lock of a home, held as a program does that a killed daemon was just starting, beside the
/// record of that daemon, whose pid is another's by now: this one's.
fn held(env: &IsolatedEnv) -> nix::fcntl::Flock<std::fs::File> {
    let machine = env.runtime().join("hmz");
    std::fs::create_dir(&machine).unwrap();
    std::fs::set_permissions(&machine, std::fs::Permissions::from_mode(0o700)).unwrap();
    let record =
        json!({"pid": std::process::id(), "started": "2026-01-02T03:04:05Z", "kind": "daemon"});
    std::fs::write(env.daemon_json(), record.to_string()).unwrap();
    let lock = std::fs::File::create(machine.join("daemon.lock")).unwrap();
    let how = nix::fcntl::FlockArg::LockExclusiveNonblock;
    nix::fcntl::Flock::lock(lock, how).unwrap()
}

/// hmz-daemon(1), `run`: it is a daemon that runs that keeps another from starting. The lock of
/// one that was killed may be held for a moment more, by what it was starting.
#[test]
fn req_daemon_015_a_killed_one_does_not_keep_the_next_from_starting() {
    let env = IsolatedEnv::new();
    let lock = held(&env);
    let mut command = env.cmd();
    command.arg("run").stdout(Stdio::null());
    let mut daemon = DaemonGuard(command.spawn().unwrap());
    tries_again(&env);
    drop(lock);
    daemon.comes_up(&env.sock());
    local(&env).does("hosts.list", json!({}));
}

/// hmz-daemon(1), `run`: a lock that stays held is not waited for for ever, and a signal is not
/// kept waiting meanwhile.
#[test]
fn req_daemon_015_a_lock_that_stays_held() {
    let env = IsolatedEnv::new();
    let _lock = held(&env);
    let since = Instant::now();
    let (code, why) = refused(&env);
    let since = since.elapsed();
    assert!(since >= HELD && since < HELD * 5, "{since:?}");
    assert_eq!(code, Some(1));
    let named = match cfg!(target_os = "linux") {
        true => "None".to_owned(),
        false => std::process::id().to_string(),
    };
    let said = format!("hmz-daemon: a daemon is already running (pid {named})\n");
    assert_eq!(why, said);
    let mut command = env.cmd();
    command.arg("run").stdout(Stdio::null());
    let mut daemon = DaemonGuard(command.stderr(Stdio::null()).spawn().unwrap());
    tries_again(&env);
    signals(i64::from(daemon.0.id()), libc::SIGTERM);
    let status = ended(&mut daemon.0, Duration::from_secs(1));
    assert_eq!(status.code(), Some(0));
}

/// Says the lock of a home to be this program's own, as a daemon does that has it, or no longer.
#[cfg(target_os = "linux")]
fn owns(lock: &std::fs::File, how: libc::c_int) {
    let whole = libc::flock {
        l_type: how as libc::c_short,
        l_whence: libc::SEEK_SET as libc::c_short,
        l_start: 0,
        l_len: 0,
        l_pid: 0,
    };
    nix::fcntl::fcntl(lock, nix::fcntl::FcntlArg::F_SETLK(&whole)).unwrap();
}

/// REQ-DAEMON-015: a daemon that has bound its socket and not written its record yet is one that
/// is still starting. Whoever starts another meanwhile looks for that record as soon as it is
/// told so, and would take the machine to have none.
#[test]
#[cfg(target_os = "linux")]
fn req_daemon_015_one_that_starts_is_waited_for_until_its_record_is_there() {
    let env = IsolatedEnv::new();
    let lock = held(&env);
    owns(&lock, libc::F_WRLCK);
    let record = std::fs::read(env.daemon_json()).unwrap();
    std::fs::remove_file(env.daemon_json()).unwrap();
    let _listener = std::os::unix::net::UnixListener::bind(env.sock()).unwrap();
    let mut command = env.cmd();
    command.arg("run").stdout(Stdio::null());
    let mut daemon = DaemonGuard(command.stderr(Stdio::piped()).spawn().unwrap());
    tries_again(&env);
    // One that went before left its own, which says nothing of who listens now.
    let left = json!({"pid": 1, "started": "2026-01-02T03:04:05Z", "kind": "daemon"});
    std::fs::write(env.daemon_json(), left.to_string()).unwrap();
    tries_again(&env);
    assert_eq!(daemon.0.try_wait().unwrap(), None);
    std::fs::write(env.daemon_json(), record).unwrap();
    let status = ended(&mut daemon.0, HELD);
    assert_eq!(status.code(), Some(1));
    let mut why = String::new();
    let mut said = daemon.0.stderr.take().unwrap();
    said.read_to_string(&mut why).unwrap();
    let pid = std::process::id();
    let said = format!("hmz-daemon: a daemon is already running (pid {pid})\n");
    assert_eq!(why, said);
}

/// REQ-DAEMON-015: of several started at the same moment, each finds the record of the one that
/// serves as soon as it has been told that there is one.
#[test]
fn req_daemon_015_all_started_at_once_find_the_one() {
    for _ in 0..5 {
        let env = IsolatedEnv::new();
        let gate = std::sync::Barrier::new(8);
        let found: Vec<_> = std::thread::scope(|scope| {
            let one = || {
                gate.wait();
                let (status, said) = readied(env.cmd());
                (status.code(), recorded(&env), said)
            };
            let all: Vec<_> = (0..8).map(|_| scope.spawn(one)).collect();
            all.into_iter().map(|one| one.join().unwrap()).collect()
        });
        let daemon = Detached {
            pid: recorded(&env),
            said: String::new(),
            started: Instant::now(),
        };
        let pid = daemon.pid;
        let found_it = |one: &(_, i64, _)| one.0 == Some(0) && one.1 == pid;
        assert!(pid > 1 && found.iter().all(found_it), "{found:?}");
        let is_said = |said: &str| found.iter().filter(|one| one.2 == said).count();
        assert_eq!(is_said("listening\n"), 1, "{found:?}");
        let running = format!("a daemon is already running (pid {pid})\n");
        assert_eq!(is_said(&running), 7);
    }
}

/// REQ-DAEMON-015: the lock of a daemon that went only after a while may stay held for a moment
/// too, by what it was starting, and is waited for as long as that of one that went at once.
#[test]
#[cfg(target_os = "linux")]
fn req_daemon_015_one_that_was_slow_to_go_does_not_keep_the_next_from_starting() {
    let env = IsolatedEnv::new();
    let lock = held(&env);
    let owns = |how| owns(&lock, how);
    owns(libc::F_WRLCK);
    let mut command = env.cmd();
    command.arg("run").stdout(Stdio::null());
    let mut daemon = DaemonGuard(command.spawn().unwrap());
    tries_again(&env);
    // Longer than a lock is waited for that nobody says is theirs.
    std::thread::sleep(HELD + HELD / 4);
    tries_again(&env);
    owns(libc::F_UNLCK);
    tries_again(&env);
    drop(lock);
    daemon.comes_up(&env.sock());
    local(&env).does("hosts.list", json!({}));
}

/// Who has said the lock of a home to be its own.
#[cfg(target_os = "linux")]
fn owner(env: &IsolatedEnv) -> Option<i32> {
    let lock = std::fs::File::open(env.runtime().join("hmz/daemon.lock")).unwrap();
    let mut held = libc::flock {
        l_type: libc::F_WRLCK as libc::c_short,
        l_whence: libc::SEEK_SET as libc::c_short,
        l_start: 0,
        l_len: 0,
        l_pid: 0,
    };
    nix::fcntl::fcntl(&lock, nix::fcntl::FcntlArg::F_GETLK(&mut held)).unwrap();
    (held.l_type != libc::F_UNLCK as libc::c_short).then_some(held.l_pid)
}

/// hmz-daemon(1), `run`: a daemon is known to have the lock for as long as it runs. It would no
/// longer be once it had closed the file a second time, whatever it did that for. On Linux alone
/// the lock says whose it is, its two kinds not excluding each other there.
#[test]
#[cfg(target_os = "linux")]
fn req_daemon_015_its_lock_stays_its_own() {
    let env = IsolatedEnv::new();
    let daemon = env.spawn_foreground();
    let own = Some(daemon.0.id() as i32);
    assert_eq!(owner(&env), own);
    let mut client = local(&env);
    let workspace = env.workspace.to_string_lossy().into_owned();
    let sub = client.does("epic.attach", json!({"workspace": workspace}))["sub"].clone();
    client.does("epic.status", json!({"sub": sub}));
    let methods = client.does("rpc.discover", json!({}))["methods"].clone();
    let names = methods.as_array().unwrap().iter();
    let names = names.map(|one| one["name"].as_str().unwrap());
    for name in names.filter(|name| name.ends_with(".list")) {
        client.call(name, json!({}));
        assert_eq!(owner(&env), own, "{name}");
    }
    assert_eq!(refused(&env).0, Some(1));
    assert_eq!(owner(&env), own);
    drop(daemon);
    assert_eq!(owner(&env), None);
}

/// REQ-DAEMON-015: `run` ends on either signal with status 0, takes its files with it, and does
/// not hear a hangup; an interrupt it was started ignoring stays ignored.
#[test]
fn req_daemon_015_signals_end_it_cleanly() {
    let env = IsolatedEnv::new();
    for how in [libc::SIGINT, libc::SIGTERM] {
        let mut daemon = env.spawn_foreground();
        let pid = i64::from(daemon.0.id());
        let mut client = local(&env);
        signals(pid, libc::SIGHUP);
        client.does("hosts.list", json!({}));
        signals(pid, how);
        assert_eq!(ended(&mut daemon.0, Duration::from_secs(5)).code(), Some(0));
        for one in [env.sock(), env.ingress_sock(), env.daemon_json()] {
            assert!(!one.exists(), "{} is left", one.display());
        }
        let mut line = String::new();
        assert_eq!(client.reader.read_line(&mut line).unwrap_or(0), 0);
    }
    let mut command = env.cmd();
    command
        .arg("run")
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    // SAFETY: one async-signal-safe call between the fork and the exec.
    unsafe {
        command.pre_exec(|| {
            libc::signal(libc::SIGINT, libc::SIG_IGN);
            Ok(())
        });
    }
    let mut daemon = DaemonGuard(command.spawn().unwrap());
    daemon.comes_up(&env.sock());
    let pid = i64::from(daemon.0.id());
    signals(pid, libc::SIGINT);
    std::thread::sleep(Duration::from_millis(300));
    local(&env).does("hosts.list", json!({}));
    signals(pid, libc::SIGTERM);
    assert_eq!(ended(&mut daemon.0, Duration::from_secs(5)).code(), Some(0));
}

/// A daemon told to stop with `how`, which waits for a log nobody reads, and that log.
fn stopping(env: &IsolatedEnv, how: i32) -> (DaemonGuard, std::io::PipeReader) {
    // Full, and writing the last of it is what the daemon waits for.
    let (unread, mut full) = std::io::pipe().unwrap();
    let flags = nix::fcntl::OFlag::O_NONBLOCK;
    nix::fcntl::fcntl(&full, nix::fcntl::FcntlArg::F_SETFL(flags)).unwrap();
    while full.write(&[b'.'; 512]).is_ok() {}
    while full.write(b".").is_ok() {}
    let flags = nix::fcntl::OFlag::empty();
    nix::fcntl::fcntl(&full, nix::fcntl::FcntlArg::F_SETFL(flags)).unwrap();
    let mut command = env.cmd();
    command.arg("run").stdout(Stdio::null()).stderr(full);
    let mut daemon = DaemonGuard(command.spawn().unwrap());
    drop(command);
    daemon.comes_up(&env.sock());
    local(env).does("hosts.list", json!({}));
    let mut refused = RpcClient::connect(&env.ingress_sock());
    refused.send_unless_closed("no preamble");
    assert!(refused.is_closed_unanswered());
    let mut client = local(env);
    signals(i64::from(daemon.0.id()), how);
    // Which it is carrying out once it has closed its sessions.
    assert!(client.is_closed_unanswered());
    assert!(daemon.0.try_wait().unwrap().is_none(), "it did not wait");
    (daemon, unread)
}

/// hmz-daemon(1), `run`: it is a second interrupt that ends it at once, and one that comes while
/// a terminate is carried out, or another terminate, leaves nothing behind.
#[test]
fn req_daemon_015_a_signal_after_a_terminate_is_let_be() {
    let env = IsolatedEnv::new();
    for again in [libc::SIGINT, libc::SIGTERM] {
        let (mut daemon, unread) = stopping(&env, libc::SIGTERM);
        signals(i64::from(daemon.0.id()), again);
        assert_eq!(ended(&mut daemon.0, Duration::from_secs(5)).code(), Some(0));
        for one in [env.sock(), env.ingress_sock(), env.daemon_json()] {
            assert!(!one.exists(), "{} is left", one.display());
        }
        drop(unread);
    }
}

/// REQ-DAEMON-015: a daemon that is going serves nobody, and keeps none from starting: the next
/// waits for it, and takes its place.
#[test]
fn req_daemon_015_one_started_as_another_goes_takes_its_place() {
    let env = IsolatedEnv::new();
    let (mut daemon, unread) = stopping(&env, libc::SIGTERM);
    let next = Detached::start(&env, |_| ());
    assert_eq!(next.said, "listening\n");
    assert_eq!(ended(&mut daemon.0, HELD).code(), Some(0));
    local(&env).does("hosts.list", json!({}));
    drop(unread);
}

/// hmz-daemon(1), `run`: a second interrupt ends it there and then, whatever it still waits for:
/// its files are not taken away, which the next daemon does.
#[test]
fn req_daemon_015_a_second_interrupt_waits_for_nothing() {
    let env = IsolatedEnv::new();
    let (mut daemon, unread) = stopping(&env, libc::SIGINT);
    signals(i64::from(daemon.0.id()), libc::SIGINT);
    assert_eq!(ended(&mut daemon.0, Duration::from_secs(5)).code(), Some(0));
    assert!(env.daemon_json().exists(), "it went on stopping");
    drop(unread);
}

/// REQ-DAEMON-015: what a daemon that was killed left is taken over; what cannot be is said, with
/// nothing left behind.
#[test]
fn req_daemon_015_what_a_dead_daemon_left_is_taken_over() {
    let env = IsolatedEnv::new();
    let mut daemon = env.spawn_foreground();
    drop(local(&env));
    daemon.kill();
    assert!(env.sock().exists() && env.daemon_json().exists());
    let mut daemon = env.spawn_foreground();
    local(&env).does("hosts.list", json!({}));
    let record = std::fs::read_to_string(env.daemon_json()).unwrap();
    let record: Value = serde_json::from_str(&record).unwrap();
    assert_eq!(record["pid"], daemon.0.id());
    daemon.kill();
    std::fs::remove_file(env.ingress_sock()).unwrap();
    std::fs::create_dir(env.ingress_sock()).unwrap();
    let (code, why) = refused(&env);
    assert_eq!(code, Some(1));
    assert!(why.contains("ingress.sock"), "{why}");
    assert!(!env.sock().exists() && !env.daemon_json().exists());
}

/// What the daemon starts leaves no core file either: it has the limit the daemon set itself.
#[test]
fn what_a_daemon_starts_leaves_no_core_file() {
    let env = IsolatedEnv::new();
    let (shell, limits) = (env.tmp.path().join("shell"), env.tmp.path().join("limits"));
    let text = format!(
        "{{ ulimit -Sc; ulimit -Hc; }} > '{}'\nexit 1\n",
        limits.display()
    );
    script(&shell, &text);
    let mut command = env.cmd();
    command.arg("run").env("SHELL", &shell);
    command.stdout(Stdio::null()).stderr(Stdio::null());
    away_from_a_terminal(&mut command);
    let mut daemon = DaemonGuard(command.spawn().unwrap());
    daemon.comes_up(&env.sock());
    // Said in blocks, of which a byte is none.
    assert_eq!(std::fs::read_to_string(limits).unwrap(), "0\n0\n");
}

/// Neither the daemon nor what it starts leaves a core file, which would hold what it does. Only
/// Linux says the limits of a process that is another.
#[test]
#[cfg(target_os = "linux")]
fn a_daemon_leaves_no_core_file() {
    let env = IsolatedEnv::new();
    let daemon = env.spawn_foreground();
    let limits = std::fs::read_to_string(format!("/proc/{}/limits", daemon.0.id())).unwrap();
    let core = limits
        .lines()
        .find(|one| one.starts_with("Max core file size"));
    let core: Vec<_> = core.unwrap().split_whitespace().skip(4).take(2).collect();
    assert!(core == ["1", "1"] || core == ["0", "0"], "{core:?}");
}

/// hmz-daemon(1), FILES: a machine directory somebody else could have put there is not used.
#[test]
fn req_daemon_015_a_directory_others_can_write_is_refused() {
    let env = IsolatedEnv::new();
    let at = env.runtime().join("hmz");
    std::fs::create_dir(&at).unwrap();
    std::fs::set_permissions(&at, std::fs::Permissions::from_mode(0o777)).unwrap();
    let (code, why) = refused(&env);
    assert_eq!(code, Some(1));
    assert!(why.contains("only this user can write"), "{why}");
    std::fs::remove_dir(&at).unwrap();
    std::os::unix::fs::symlink(&env.workspace, &at).unwrap();
    assert_eq!(refused(&env).0, Some(1));
    assert_eq!(std::fs::read_dir(&env.workspace).unwrap().count(), 0);
}

/// hmz-daemon(1), FILES: nor does a runner use such a directory, whether another can write it or
/// it is a link to somewhere else.
#[test]
fn a_runner_refuses_a_directory_others_can_write() {
    let env = IsolatedEnv::new();
    let at = env.runtime().join("hmz");
    let refused = || {
        let mut command = env.cmd();
        command.args(["runner", "--workspace"]).arg(&env.workspace);
        let command = command.stdout(Stdio::null()).stderr(Stdio::piped());
        let mut runner = DaemonGuard(command.spawn().unwrap());
        assert_eq!(ended(&mut runner.0, Duration::from_secs(5)).code(), Some(1));
        let mut why = String::new();
        let mut said = runner.0.stderr.take().unwrap();
        said.read_to_string(&mut why).unwrap();
        assert!(why.contains("only this user can write"), "{why}");
    };
    std::fs::create_dir(&at).unwrap();
    std::fs::set_permissions(&at, std::fs::Permissions::from_mode(0o777)).unwrap();
    refused();
    assert_eq!(std::fs::read_dir(&at).unwrap().count(), 0);
    std::fs::remove_dir(&at).unwrap();
    let elsewhere = env.tmp.path().join("elsewhere");
    std::fs::create_dir(&elsewhere).unwrap();
    std::os::unix::fs::symlink(&elsewhere, &at).unwrap();
    refused();
    assert_eq!(std::fs::read_dir(&elsewhere).unwrap().count(), 0);
}

/// asyncapi.yaml, server `socket`: the sockets are where they are said to be however long the
/// way there is, and a runner reaches it there as well.
#[test]
fn req_daemon_015_a_long_way_to_its_sockets() {
    let env = IsolatedEnv::new();
    let runtime = env.tmp.path().join("deep".repeat(30));
    std::fs::create_dir(&runtime).unwrap();
    let mut command = env.cmd();
    command.arg("run").env("XDG_RUNTIME_DIR", &runtime);
    let mut daemon = DaemonGuard(command.stderr(Stdio::piped()).spawn().unwrap());
    let link = env.tmp.path().join("m");
    std::os::unix::fs::symlink(runtime.join("hmz"), &link).unwrap();
    let sock = link.join("daemon.sock");
    daemon.comes_up(&sock);
    let mut client = RpcClient::connect(&sock);
    client.hello();
    let workspace = env.workspace.to_string_lossy().into_owned();
    client.does("hosts.open", json!({"workspace": workspace}));
    let held = client.does("hosts.list", json!({}));
    let runner = held["held"][0]["pid"].as_i64().unwrap();
    client.does("hosts.stop", json!({"workspace": workspace}));
    eventually("the runner goes", 10, || !runs(runner));
}

/// REQ-DAEMON-027: 2 seconds after its last session went it goes, its files with it.
#[test]
fn req_daemon_027_it_goes_once_the_last_client_left() {
    let env = IsolatedEnv::new();
    let daemon = Detached::start(&env, |_| ());
    let first = local(&env);
    let mut second = local(&env);
    drop(first);
    std::thread::sleep(Duration::from_secs(3));
    second.does("hosts.list", json!({}));
    let left = Instant::now();
    drop(second);
    eventually("it goes", 10, || !runs(daemon.pid));
    assert!(left.elapsed() >= Duration::from_secs(2));
    for one in [env.sock(), env.ingress_sock(), env.daemon_json()] {
        assert!(!one.exists(), "{} is left", one.display());
    }
}

/// REQ-DAEMON-073 (The last client leaves), REQ-DAEMON-027: a flow worker started ahead keeps no
/// daemon, which ends it as it goes: whether or not it is up yet.
#[test]
fn req_daemon_073_a_worker_started_ahead_keeps_no_daemon() {
    for goes_on in [true, false] {
        let env = IsolatedEnv::new();
        tasked(&env, &json!(null), "return");
        let at = offered(&env);
        let manifest = std::fs::read_to_string(at.join("hmz.toml")).unwrap();
        let own = "[\"python3\", \"flow_worker.py\"]";
        assert!(manifest.contains(own));
        let manifest = manifest.replace(own, "[\"hmz-flowrt-worker\"]");
        std::fs::write(at.join("hmz.toml"), manifest).unwrap();
        let bin = env.tmp.path().join("bin");
        python_with(&bin, &env.tmp.path().join("site"));
        let python = bin.join("python3");
        let daemon = Detached::start(&env, |command| {
            command.env("HMZ_PYTHON", &python);
        });
        let mut client = local(&env);
        let asked = json!({"workspace": env.workspace, "name": "@local/tasked"});
        client.does("flows.get", asked.clone());
        let started = || {
            let all = std::fs::read_to_string(at.join("workers")).unwrap_or_default();
            all.lines()
                .map(|one| one.parse().unwrap())
                .collect::<Vec<i64>>()
        };
        eventually("one is started ahead", 30, || started().len() == 2);
        if !goes_on {
            // The one started after this never gets as far as asking for a call.
            std::fs::write(at.join("hangs"), "").unwrap();
            client.does("flows.get", asked);
            eventually("another is started ahead", 30, || started().len() == 3);
        }
        let waits = *started().last().unwrap();
        assert!(runs(waits));
        let left = Instant::now();
        drop(client);
        eventually("it goes", 10, || !runs(daemon.pid));
        assert!(left.elapsed() >= Duration::from_secs(2));
        assert!(!runs(waits));
        assert!(!env.sock().exists() && !env.daemon_json().exists());
    }
}

/// REQ-DAEMON-027: with nobody ever come it stays longer than that, and `run` stays for good.
#[test]
fn req_daemon_027_it_waits_for_its_first_client() {
    let (env, other) = (IsolatedEnv::new(), IsolatedEnv::new());
    let daemon = Detached::start(&env, |_| ());
    let kept = other.spawn_foreground();
    drop(local(&other));
    std::thread::sleep(Duration::from_secs(4));
    assert!(runs(daemon.pid) && daemon.started.elapsed() < Duration::from_secs(60));
    assert!(runs(i64::from(kept.0.id())));
    local(&other).does("hosts.list", json!({}));
}

/// A Python that has both packages.
fn python(env: &IsolatedEnv) -> PathBuf {
    let at = env.tmp.path().join("python3");
    let answer = json!({
        "hmz.flows": "/x", "hmz.drivers": "/x", "hmz.harnessdrivers": "/x", "hmz.envdrivers": "/x",
        "version": "3.12.0", "implementation": "cpython", "platform": "linux-x86_64",
    });
    script(&at, &format!("echo '{answer}'"));
    at
}

/// REQ-DAEMON-027: with a runner it stays, until there is an `hmz-daemon` of a later release than its
/// own among the programs; then it goes and leaves the runner, which the next daemon takes on.
#[test]
fn req_daemon_027_it_makes_way_for_a_later_release() {
    let workspace = |env: &IsolatedEnv| json!({"workspace": env.workspace.to_string_lossy()});
    let (daemon, other) = ("hmz-daemon", "hmz-connector");
    for (release, program, goes) in [
        ("0.0.0", daemon, false),
        ("0.0.1rc1", daemon, true),
        ("0.0.1", other, false),
        ("no", daemon, false),
    ] {
        let env = IsolatedEnv::new();
        let programs = env.data.join("hmz/programs");
        script(&programs.join(release).join(program), "exit 1");
        // What is no program is none, whatever it is called.
        std::fs::create_dir_all(programs.join("0.0.2").join(daemon)).unwrap();
        std::fs::write(programs.join("0.0.3"), "").unwrap();
        let daemon = Detached::start(&env, |_| ());
        let mut client = local(&env);
        client.does("hosts.open", workspace(&env));
        let held = client.does("hosts.list", json!({}));
        let runner = held["held"][0]["pid"].as_i64().unwrap();
        drop(client);
        if goes {
            eventually("it makes way", 30, || !runs(daemon.pid));
        } else {
            std::thread::sleep(Duration::from_secs(4));
            assert!(runs(daemon.pid), "{release} {program}");
        }
        assert!(runs(runner), "its runner went with it");
        // The next one, or the same, holds it.
        let _next = goes.then(|| Detached::start(&env, |_| ()));
        let mut client = local(&env);
        let held = client.does("hosts.list", json!({}));
        assert_eq!(held["held"][0]["pid"], runner, "{held}");
        client.does("hosts.stop", workspace(&env));
        eventually("the runner goes", 10, || !runs(runner));
    }
}

/// REQ-DAEMON-018: with none named, a runner is given the Python beside the `hmz` on `PATH`, the
/// links to it followed; and with none to be had the daemon serves all the same.
#[test]
fn req_daemon_018_the_python_beside_the_hmz_on_path() {
    let env = IsolatedEnv::new();
    let at = |name: &str| env.tmp.path().join(name);
    std::fs::create_dir_all(at("tool/bin")).unwrap();
    std::fs::create_dir(at("bin")).unwrap();
    let stub = python(&env);
    std::fs::rename(stub, at("tool/bin/python3")).unwrap();
    script(&at("tool/bin/hmz"), "");
    std::os::unix::fs::symlink(at("tool/bin/hmz"), at("bin/hmz")).unwrap();
    let path = format!("{}:/usr/bin:/bin", at("bin").display());
    let all = taken(&env, Path::new("/usr/bin/false"), |command| {
        command.env("PATH", path).env_remove("HMZ_PYTHON");
    });
    let python = at("tool/bin/python3");
    assert_eq!(value(&all, "HMZ_PYTHON_FOUND"), python.to_str());
    assert_eq!(value(&all, "HMZ_PYTHON"), None);

    let mut command = env.cmd();
    command.arg("run").env("HMZ_PYTHON", "/usr/bin/false");
    command.stdout(Stdio::null()).stderr(Stdio::null());
    let mut daemon = DaemonGuard(command.spawn().unwrap());
    daemon.comes_up(&env.sock());
    local(&env).does("hosts.list", json!({}));
}

/// REQ-DAEMON-057, REQ-DAEMON-018: a runner is told which Python is gone by as one that was filled
/// in, and has `HMZ_PYTHON` as whoever started the daemon set it, or not at all.
#[test]
fn req_daemon_057_a_runner_is_told_of_a_python_as_one_filled_in() {
    let env = IsolatedEnv::new();
    let stub = python(&env);
    let (named, found) = (env.tmp.path().join("named"), env.tmp.path().join("found"));
    for one in [&named, &found] {
        common::pythons::copied(&stub, one);
    }
    let (named, found) = (named.to_str().unwrap(), found.to_str().unwrap());
    for (user, filled, gone_by) in [
        (None, Some(found), found),
        (Some(""), Some(found), found),
        (Some(named), None, named),
        (Some(named), Some(found), named),
        // One that does not answer is still the one: the runner looks for no other.
        (None, Some("/usr/bin/false"), "/usr/bin/false"),
    ] {
        let all = taken(&env, Path::new("/usr/bin/false"), |command| {
            for (name, value) in [("HMZ_PYTHON", user), ("HMZ_PYTHON_FOUND", filled)] {
                match value {
                    Some(value) => command.env(name, value),
                    None => command.env_remove(name),
                };
            }
        });
        assert_eq!(value(&all, "HMZ_PYTHON"), user, "{filled:?}");
        assert_eq!(value(&all, "HMZ_PYTHON_FOUND"), Some(gone_by), "{user:?}");
    }
}

/// Has a program started in a session of its own, which has no terminal.
fn away_from_a_terminal(command: &mut Command) {
    // SAFETY: one async-signal-safe call between the fork and the exec.
    unsafe {
        command.pre_exec(|| {
            libc::setsid();
            Ok(())
        });
    }
}

/// The environment `run` goes by, as whatever it starts is given it: of `run` under a login
/// shell, with no terminal.
fn taken(env: &IsolatedEnv, shell: &Path, change: impl FnOnce(&mut Command)) -> Vec<String> {
    let mut command = env.cmd();
    command.arg("run").env("SHELL", shell).env("FROM", "caller");
    command.env("PATH", "relative:/usr/bin::/bin");
    command.stdin(Stdio::null()).stdout(Stdio::null());
    command.stderr(Stdio::null());
    change(&mut command);
    away_from_a_terminal(&mut command);
    let mut daemon = DaemonGuard(command.spawn().unwrap());
    daemon.comes_up(&env.sock());
    let mut client = local(env);
    let workspace = env.workspace.to_string_lossy().into_owned();
    client.does("hosts.open", json!({"workspace": workspace}));
    let held = client.does("hosts.list", json!({}));
    let runner = held["held"][0]["pid"].as_i64().unwrap();
    let all = processes::environ(runner as i32);
    client.does("hosts.stop", json!({"workspace": workspace}));
    eventually("the runner goes", 10, || !runs(runner));
    all
}

fn value<'a>(all: &'a [String], name: &str) -> Option<&'a str> {
    all.iter()
        .find_map(|one| one.strip_prefix(name)?.strip_prefix('='))
}

/// hmz-daemon(1), *run*: with no terminal it takes what the login shell exports, all but its own
/// locations, and completes and cleans `PATH`.
#[test]
fn req_daemon_015_run_takes_the_login_environment() {
    let env = IsolatedEnv::new();
    let profile = "echo noise\nexport FROM='the profile' MANY='a\nb=c'\n\
        export PATH=/of/the/profile:beside:/usr/bin\nexport XDG_CONFIG_HOME=/elsewhere HMZ_PYTHON=/no HMZ_PYTHON_FOUND=/no\n\
        export HUMANIZE_HOME=/elsewhere XDG_RUNTIME_DIR=/elsewhere TMPDIR=/tmp\n";
    std::fs::write(env.tmp.path().join(".bash_profile"), profile).unwrap();
    let python = "/usr/bin/true";
    let all = taken(&env, Path::new("/bin/bash"), |command| {
        command
            .env("HMZ_PYTHON", python)
            .env("UV_TOOL_BIN_DIR", "/of/uv");
    });
    assert_eq!(value(&all, "FROM"), Some("the profile"));
    assert_eq!(value(&all, "MANY"), Some("a\nb=c"));
    let home = env.tmp.path().to_string_lossy().into_owned();
    let path = format!(
        "/of/the/profile:/usr/bin:{home}/.local/bin:/of/uv:/opt/homebrew/bin:/usr/local/bin:/bin"
    );
    assert_eq!(value(&all, "PATH"), Some(path.as_str()));
    let config = env.config.to_string_lossy();
    assert_eq!(value(&all, "XDG_CONFIG_HOME"), Some(&*config));
    let runtime = env.runtime().to_string_lossy();
    assert_eq!(value(&all, "XDG_RUNTIME_DIR"), Some(&*runtime));
    assert_eq!(value(&all, "HMZ_PYTHON"), Some(python));
    // Its own of that too, which was none, and the one named has no package of Humanize's.
    assert_eq!(value(&all, "HMZ_PYTHON_FOUND"), None);
    for one in ["HUMANIZE_HOME", "PWD", "OLDPWD", "SHLVL", "_"] {
        assert_eq!(value(&all, one), None, "{one}");
    }
}

/// hmz-daemon(1), *run*: a csh is a login shell without a command, and is given one to run.
#[test]
fn req_daemon_015_run_asks_a_csh_its_own_way() {
    let env = IsolatedEnv::new();
    let shell = env.tmp.path().join("tcsh");
    let text = "[ \"$#\" = 1 ] && [ \"$1\" = -l ] || exit 1\n\
        export FROM=csh\necho noise\nread -r line\neval \"$line\"\n";
    script(&shell, text);
    let all = taken(&env, &shell, |_| ());
    assert_eq!(value(&all, "FROM"), Some("csh"));
}

/// hmz-daemon(1), *run*: a shell that fails, or has not answered within 5 seconds, leaves the
/// daemon its own environment.
#[test]
fn req_daemon_015_run_goes_by_its_own_where_the_shell_does_not_answer() {
    for text in ["exit 3\n", "sleep 600\n"] {
        let env = IsolatedEnv::new();
        let shell = env.tmp.path().join("shell");
        script(&shell, text);
        let began = Instant::now();
        let all = taken(&env, &shell, |_| ());
        assert!(began.elapsed() < Duration::from_secs(12));
        assert_eq!(value(&all, "FROM"), Some("caller"), "{text}");
        let path = value(&all, "PATH").unwrap();
        assert!(path.starts_with("/usr/bin:/bin:"), "{path}");
    }
}

/// hmz-daemon(1), EXIT STATUS: an interrupt before it serves ends it with 130, a terminate with
/// 0, and neither leaves anything of it.
#[test]
fn req_daemon_015_a_signal_as_it_starts() {
    for (how, code) in [(libc::SIGINT, 130), (libc::SIGTERM, 0)] {
        let env = IsolatedEnv::new();
        let (shell, asked) = (env.tmp.path().join("shell"), env.tmp.path().join("asked"));
        let text = format!("echo $$ > {}\nexec sleep 600\n", asked.display());
        script(&shell, &text);
        let mut command = env.cmd();
        command.arg("run").env("SHELL", &shell);
        command.stdout(Stdio::null()).stderr(Stdio::null());
        away_from_a_terminal(&mut command);
        let mut daemon = DaemonGuard(command.spawn().unwrap());
        let mut asks = 0;
        eventually("the shell is asked", 5, || {
            let said = std::fs::read_to_string(&asked).unwrap_or_default();
            asks = said.trim().parse().unwrap_or(0);
            asks > 0
        });
        let pid = i64::from(daemon.0.id());
        signals(pid, libc::SIGHUP);
        std::thread::sleep(Duration::from_millis(100));
        assert!(daemon.0.try_wait().unwrap().is_none(), "a hangup ended it");
        signals(pid, how);
        let status = ended(&mut daemon.0, Duration::from_secs(3));
        assert_eq!(status.code(), Some(code));
        assert!(!env.daemon_json().exists() && !env.sock().exists());
        eventually("the shell is gone with it", 3, || !runs(asks));
    }
}

/// hmz-daemon(1), FILES: what a detached daemon writes is appended to `daemon.log`.
#[test]
fn req_daemon_015_a_detached_daemon_writes_to_its_log() {
    let env = IsolatedEnv::new();
    let at = env.runtime().join("hmz").join("daemon.log");
    let _daemon = Detached::start(&env, |_| ());
    local(&env).does("secrets.generate", json!({"name": "phone"}));
    let mut phone = RpcClient::connect(&env.ingress_sock());
    phone.send_raw(r#"{"trusted":false,"device":"phone"}"#);
    phone.hello();
    eventually("the admission is in it", 5, || {
        let log = std::fs::read_to_string(&at).unwrap_or_default();
        log.contains("phone was admitted over ingress.sock")
    });
    let mode = std::fs::metadata(&at).unwrap().permissions().mode();
    assert_eq!(mode & 0o777, 0o600);
}

/// hmz-daemon(1), EXIT STATUS: usage errors are 2 and touch nothing.
#[test]
fn req_daemon_015_usage_errors_touch_nothing() {
    let env = IsolatedEnv::new();
    let bad: &[&[&str]] = &[
        &[],
        &["--unknown-flag"],
        &["serve", "--listen", "tcp://127.0.0.1"],
        &["run", "--listen", "tcp://127.0.0.1:1"],
        &["daemon", "--ready-fd", "x"],
        &["daemon", "--ready-fd", "99"],
        &["daemon", "--ready-fd", "1"],
        &["runner"],
        &["runner", "--workspace", "relative"],
        &["runner", "--workspace", "/", "--slot", "chat:"],
        &["runner", "--workspace", "/", "--slot", "ai:XY"],
    ];
    for args in bad {
        let said = env.cmd().args(*args).output().unwrap();
        assert_eq!(said.status.code(), Some(2), "{args:?}");
        assert!(!env.runtime().join("hmz").exists(), "{args:?}");
    }
    let said = env.cmd().arg("-V").output().unwrap();
    let version = BufReader::new(&said.stdout[..])
        .lines()
        .next()
        .unwrap()
        .unwrap();
    assert_eq!(version, "hmz-daemon 0.0.0 (protocol 4.16.0)");
    assert_eq!(env.cmd().arg("--help").status().unwrap().code(), Some(0));
}
