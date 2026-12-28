//! Clients that come as the daemon goes, each as the SDK does: whoever listens is asked, and where
//! nobody does a daemon is started and asked.

mod common;

use std::io::Read;
use std::os::fd::AsRawFd;
use std::os::unix::process::CommandExt;
use std::path::PathBuf;
use std::process::Stdio;
use std::time::{Duration, Instant};

use serde_json::json;

use common::{IsolatedEnv, RpcClient, double, limits};

/// How long the driver goes on after its input has ended: longer than the daemon waits for it.
const LINGERS: &str = "6";

fn pid(env: &IsolatedEnv) -> i64 {
    let record = std::fs::read(env.daemon_json()).unwrap_or_default();
    let record: serde_json::Value = serde_json::from_slice(&record).unwrap_or_default();
    record["pid"].as_i64().unwrap_or(0)
}

/// `daemon --ready-fd N`, and what it says.
fn starts(env: &IsolatedEnv) -> String {
    let (mut reading, writing) = std::io::pipe().unwrap();
    let fd = writing.as_raw_fd();
    let mut command = env.cmd();
    command.args(["daemon", "--ready-fd", &fd.to_string()]);
    command.stdin(Stdio::null()).stdout(Stdio::null());
    // SAFETY: one async-signal-safe call between the fork and the exec.
    unsafe {
        command.pre_exec(move || match libc::fcntl(fd, libc::F_SETFD, 0) {
            0 => Ok(()),
            _ => Err(std::io::Error::last_os_error()),
        });
    }
    command.stderr(Stdio::null()).status().unwrap();
    drop(writing);
    let mut said = String::new();
    reading.read_to_string(&mut said).unwrap();
    said
}

/// Whether whoever listens there answers.
fn is_answered(env: &IsolatedEnv) -> bool {
    use std::io::{BufRead, Write};
    let Ok(mut client) = std::os::unix::net::UnixStream::connect(env.sock()) else {
        return false;
    };
    let hello = json!({
        "jsonrpc": "2.0", "id": 1, "method": "session.hello",
        "params": {"protocol": "4.16.0", "client": {"name": "x", "kind": "cli"}},
    });
    let _ = client.write_all(format!("{hello}\n").as_bytes());
    let mut said = String::new();
    let patience = Some(Duration::from_secs(20));
    // Of one that was closed already nothing is read, which is no answer.
    limits(&client, patience);
    let _ = std::io::BufReader::new(client).read_line(&mut said);
    said.contains("\"result\"")
}

/// Who has the lock of the daemon open, where a program says so.
fn holders(env: &IsolatedEnv) -> String {
    let lock = env.runtime().join("hmz/daemon.lock");
    let mut asked = std::process::Command::new("lsof");
    let said = asked.arg(lock).output().map(|said| said.stdout);
    String::from_utf8_lossy(&said.unwrap_or_default()).into_owned()
}

/// A client that comes: why it was not answered, or by which daemon it was.
fn comes(env: &IsolatedEnv) -> Result<i64, String> {
    if !is_answered(env) {
        let said = starts(env);
        if !is_answered(env) {
            return Err(format!("{said}{}", holders(env)));
        }
    }
    Ok(pid(env))
}

/// A home whose detached daemon asked a driver something, one that is slow to go.
struct Home {
    env: IsolatedEnv,
    was: i64,
    client: Option<RpcClient>,
    at: PathBuf,
}

impl Home {
    fn new(asks: bool) -> Self {
        let env = IsolatedEnv::new();
        let settings = "prices = \"\"\nreleases = \"\"\n";
        std::fs::write(env.settings_toml(), settings).unwrap();
        let at = env.data.join("hmz/harnessdrivers/slow");
        std::fs::create_dir_all(&at).unwrap();
        let program = double("driver").join("driver.py");
        let program = program.display();
        let script = format!("echo $$ > pid; python3 {program}; sleep {LINGERS}");
        let manifest = format!(
            "format = \"1\"\ntype = \"harness-driver\"\nid = \"slow\"\nname = \"Slow\"\n\
             description = \"Slow.\"\n[exec]\ncommand = {}\n",
            json!(["sh", "-c", script])
        );
        std::fs::write(at.join("hmz.toml"), manifest).unwrap();
        assert_eq!(starts(&env), "listening\n");
        let mut client = RpcClient::connect(&env.sock());
        client.hello();
        if asks {
            client.does("harnessdrivers.get", json!({"id": "slow"}));
        }
        let was = pid(&env);
        let client = Some(client);
        Self {
            env,
            was,
            client,
            at,
        }
    }
}

impl Drop for Home {
    fn drop(&mut self) {
        for pid in [self.was, pid(&self.env)] {
            if pid > 1 {
                // SAFETY: a plain system call, on a daemon this test started.
                unsafe { libc::kill(pid as i32, libc::SIGTERM) };
            }
        }
        let driver = std::fs::read_to_string(self.at.join("pid")).unwrap_or_default();
        if let Ok(pid) = driver.trim().parse() {
            // SAFETY: a plain system call, on the group of the driver of this test's daemon.
            unsafe { libc::killpg(pid, libc::SIGKILL) };
        }
    }
}

/// Has a client come to a home of its own so many milliseconds after `goes`, for each of `after`.
/// Those that were not answered, or not by the daemon there was where it is to serve `still`.
fn each(
    after: impl IntoIterator<Item = u64>,
    asks: bool,
    goes: impl Fn(&mut Home) + Sync,
    still: impl Fn(u64) -> bool + Sync,
) -> Vec<String> {
    let one = |after: u64| {
        let mut home = Home::new(asks);
        goes(&mut home);
        let since = Instant::now();
        std::thread::sleep(Duration::from_millis(after));
        let late = since.elapsed().as_millis() as u64;
        match comes(&home.env) {
            Err(why) => Some(format!("{after} ms: {why}")),
            Ok(pid) if pid != home.was && still(late) => Some(format!("{after} ms: by another")),
            Ok(_) => None,
        }
    };
    let after: Vec<u64> = after.into_iter().collect();
    let mut failed = Vec::new();
    for some in after.chunks(8) {
        std::thread::scope(|scope| {
            let all: Vec<_> = some.iter().map(|at| scope.spawn(|| one(*at))).collect();
            failed.extend(all.into_iter().filter_map(|one| one.join().unwrap()));
        });
    }
    failed
}

const NONE: [&str; 0] = [];

/// REQ-DAEMON-027: whoever comes as an idle daemon goes is answered, whenever that is.
#[test]
fn req_daemon_027_whoever_comes_as_it_goes_is_answered() {
    let left = |home: &mut Home| drop(home.client.take());
    let failed = each((2000..2240).step_by(10), false, left, |_| false);
    assert_eq!(failed, NONE);
}

/// REQ-DAEMON-027: and by the daemon there is, for as long as it waits for a driver it asked.
#[test]
fn req_daemon_027_it_serves_while_a_driver_goes() {
    let left = |home: &mut Home| drop(home.client.take());
    let serves = |after| after < 6500;
    let after = [2300, 2600, 3500, 5000, 6400, 7000, 7100, 7200, 7400];
    let failed = each(after, true, left, serves);
    assert_eq!(failed, NONE);
}

/// REQ-DAEMON-015: whoever comes as a daemon that was told to stop goes is answered by the next.
#[test]
fn req_daemon_015_whoever_comes_as_it_stops_is_answered() {
    let stops = |home: &mut Home| {
        // SAFETY: a plain system call, on the daemon this test started.
        unsafe { libc::kill(home.was as i32, libc::SIGTERM) };
    };
    for asks in [false, true] {
        let failed = each([0, 2, 5, 10, 20, 50, 100, 1000], asks, stops, |_| false);
        assert_eq!(failed, NONE, "{asks}");
    }
}
