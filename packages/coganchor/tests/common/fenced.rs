//! Fences drawn for one test, and `coganchor internal fence` putting them up around a program.
//!
//! What a test cannot do on a machine it returns from early, saying why; where CI sets a variable
//! that requires it (`HMZ_BUBBLEWRAP_REQUIRED`, `HMZ_LANDLOCK_TERMINALS`), it fails instead.
#![allow(dead_code)]

#[cfg(target_os = "linux")]
use std::os::unix::process::CommandExt as _;
use std::path::Path;
use std::process::{Command, Output, Stdio};

use coganchor::fence::Fence;
use serde_json::{Value, json};

const BIN: &str = env!("CARGO_BIN_EXE_coganchor");

/// Says why a test holds no fence here, and fails it where CI requires `sandbox`: either of the
/// two that Linux has, or `auto` for whichever holds one.
pub fn unfenced(sandbox: &str, why: &str) {
    let required = |name: &str| std::env::var_os(name).is_some_and(|one| !one.is_empty());
    let bubblewrap = sandbox != "landlock" && required("HMZ_BUBBLEWRAP_REQUIRED");
    let landlock = sandbox != "bwrap" && required("HMZ_LANDLOCK_TERMINALS");
    assert!(!(bubblewrap || landlock), "{why}");
    eprintln!("skipped: {why}");
}

/// A fence of these paths and no rules, online.
pub fn raw(read: &[&str], write: &[&str]) -> Value {
    json!({
        "read": read, "write": write, "online": true, "hosts": [], "tmp": "", "drawn": [],
        "listen": [],
    })
}

/// A fence drawn from rules for a program in `work`, whose home is nobody's.
pub fn drawn(rules: &[(&str, &str)], online: bool, work: &Path, hosts: &[&str]) -> Fence {
    let rules: Vec<(String, String)> = rules
        .iter()
        .map(|(path, access)| ((*path).to_owned(), (*access).to_owned()))
        .collect();
    let hosts: Vec<String> = hosts.iter().map(|one| (*one).to_owned()).collect();
    let home = work.with_file_name("nobody");
    Fence::of(
        &rules,
        online,
        work.to_str().unwrap(),
        home.to_str().unwrap(),
        "",
        &hosts,
        &[],
        &[],
    )
    .unwrap()
}

/// `argv` inside `policy`, put up with `sandbox`, by a wrapper `command` starts.
pub fn wraps<S: AsRef<std::ffi::OsStr>>(
    mut command: Command,
    policy: &str,
    sandbox: &str,
    argv: &[S],
) -> Command {
    command
        .args(["internal", "fence"])
        .arg(format!("--policy={policy}"))
        .arg(format!("--sandbox={sandbox}"))
        .arg("--")
        .args(argv)
        .stdin(Stdio::null());
    command
}

/// What `coganchor internal able`, run by `command`, says of a policy, or of any fence, put up
/// with `sandbox`.
pub fn able(mut command: Command, sandbox: &str, policy: Option<&str>) -> Value {
    command
        .args(["internal", "able"])
        .arg(format!("--sandbox={sandbox}"));
    if let Some(policy) = policy {
        command.arg(format!("--policy={policy}"));
    }
    let said = command.output().unwrap();
    assert!(said.status.success(), "{}", stderr(&said));
    serde_json::from_slice(&said.stdout).unwrap()
}

pub fn stdout(done: &Output) -> String {
    String::from_utf8_lossy(&done.stdout).into_owned()
}

pub fn stderr(done: &Output) -> String {
    String::from_utf8_lossy(&done.stderr).into_owned()
}

/// What a program that ended well wrote.
pub fn well(done: &Output) -> String {
    assert!(done.status.success(), "{}: {}", done.status, stderr(done));
    stdout(done)
}

/// What `command` ends with and writes; it is killed where it takes longer than two minutes.
pub fn done(command: &mut Command) -> Output {
    let held = command
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let pid = nix::unistd::Pid::from_raw(held.id() as i32);
    let (ended, ends) = std::sync::mpsc::channel::<()>();
    std::thread::scope(|scope| {
        scope.spawn(move || {
            let waited = ends.recv_timeout(std::time::Duration::from_secs(120));
            if waited == Err(std::sync::mpsc::RecvTimeoutError::Timeout) {
                let _ = nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGKILL);
            }
        });
        let done = held.wait_with_output().unwrap();
        drop(ended);
        done
    })
}

/// A process that is killed where the test leaves it running.
pub struct Held(pub std::process::Child);

impl Drop for Held {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

impl Held {
    /// Its status, once it has ended, within `within`.
    pub fn ends(&mut self, within: std::time::Duration) -> Option<std::process::ExitStatus> {
        let until = std::time::Instant::now() + within;
        loop {
            let ended = self.0.try_wait().unwrap();
            if ended.is_some() || std::time::Instant::now() > until {
                return ended;
            }
            std::thread::sleep(std::time::Duration::from_millis(20));
        }
    }

    /// What it wrote to its standard error, having ended.
    pub fn why(&mut self) -> String {
        let mut said = String::new();
        if let Some(stderr) = &mut self.0.stderr {
            use std::io::Read as _;
            let _ = stderr.read_to_string(&mut said);
        }
        said
    }
}

/// Whether bubblewrap puts up a fence here, run as `coganchor` probes it (`bubblewrap::probe`):
/// one that cuts the network too, where `net`.
///
/// Bubblewrap is asked itself rather than `internal able`, which answers by putting up a fence
/// around coganchor's own relay: a fault there then fails the tests rather than skipping them.
/// Where bubblewrap does put one up, coganchor has to say that it can.
#[cfg(target_os = "linux")]
pub fn bubblewrapped(net: bool) -> bool {
    let what = if net {
        "cut the network"
    } else {
        "fence paths"
    };
    if !starts(Command::new("bwrap").args(probed(net)).arg("true")) {
        unfenced("bwrap", &format!("bubblewrap cannot {what} here"));
        return false;
    }
    let said = able(Command::new(BIN), "bwrap", None);
    assert_eq!(said[if net { "net" } else { "fs" }], true, "{said}");
    true
}

/// The arguments of a bubblewrap that is probed, before its program.
#[cfg(target_os = "linux")]
pub fn probed(net: bool) -> Vec<&'static str> {
    let mut line = vec!["--ro-bind", "/", "/", "--die-with-parent", "--unshare-pid"];
    line.extend(["--as-pid-1", "--proc", "/proc", "--cap-drop", "ALL"]);
    line.extend(net.then_some("--unshare-net"));
    line.push("--");
    line
}

/// Whether `command` ends well; what it leaves in its process group ends with it.
///
/// A bubblewrap that dies putting a fence up can leave the namespace it was making behind, blocked
/// for good: its group is ended before it is collected, while the number is its own.
#[cfg(target_os = "linux")]
pub fn starts(command: &mut Command) -> bool {
    use nix::sys::signal::{Signal, killpg};
    use nix::sys::wait::{Id, WaitPidFlag, waitid};
    use nix::unistd::Pid;

    let null = [Stdio::null(), Stdio::null(), Stdio::null()];
    let [stdin, stdout, stderr] = null;
    command.stdin(stdin).stdout(stdout).stderr(stderr);
    let Ok(mut held) = command.process_group(0).spawn() else {
        return false;
    };
    let pid = Pid::from_raw(held.id() as i32);
    waitid(Id::Pid(pid), WaitPidFlag::WEXITED | WaitPidFlag::WNOWAIT).unwrap();
    let _ = killpg(pid, Signal::SIGKILL);
    held.wait().unwrap().success()
}

/// What a program inside a fence does with pseudo-terminals: opens the one it is given the name
/// of, then one of its own, carrying a line across it. Each says what came of it, or the error it
/// met.
pub const TERMINALS: &str = r#"
import errno, os, sys
def tried(act):
    try:
        return act()
    except OSError as e:
        return errno.errorcode[e.errno]
def named():
    os.close(os.open(sys.argv[1], os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK))
    return "opened"
def own():
    master, slave = os.openpty()
    os.write(slave, b"carried\n")
    return "carried" if b"carried" in os.read(master, 64) else "lost"
print(tried(named), tried(own))
"#;
