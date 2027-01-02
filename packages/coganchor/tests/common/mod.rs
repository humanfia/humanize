//! What several integration tests share. Each test that names this module compiles it whole
//! and uses only some of it.
#![allow(dead_code)]

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;

/// Writes an executable file at `path`, from a process of its own.
///
/// A test that writes a program here and runs it at once, while other tests start processes,
/// can fail with ETXTBSY ("Text file busy"): a child forked by another thread between the
/// write and the close holds the file open for writing until it execs. The write is made by a
/// shell that has exited when this returns, so no such descriptor is ever in this process. The
/// shell is named in full and writes with a builtin, so it needs nothing of the test's `PATH`.
pub fn write_executable(path: &Path, content: &str) {
    let written = Command::new("/bin/sh")
        .args(["-c", "printf %s \"$2\" > \"$1\"", "sh"])
        .arg(path)
        .arg(content)
        .status()
        .unwrap();
    assert!(written.success());
    fs::set_permissions(path, fs::Permissions::from_mode(0o755)).unwrap();
}

/// Copies the executable `from` to `to`, by a process of its own, for the reason
/// [`write_executable`] gives: the copy's descriptor for writing is never in this process, so
/// no child forked by another thread of it holds the copy while it is run.
pub fn copy_executable(from: &str, to: &Path) {
    let copied = Command::new("/bin/cp").arg(from).arg(to).status().unwrap();
    assert!(copied.success());
}

/// A new directory in `under` where the `hmz/harness.sock` of a machine directory has a path too
/// long for a Unix socket address: an `XDG_RUNTIME_DIR` whose shared cog is reached only the long way.
pub fn deep(under: &Path) -> PathBuf {
    let under = fs::canonicalize(under).unwrap();
    let taken = under.as_os_str().len() + "/hmz/harness.sock".len() + 1;
    let deep = under.join("r".repeat(110usize.saturating_sub(taken).max(1)));
    fs::create_dir(&deep).unwrap();
    assert!(deep.join("hmz/harness.sock").as_os_str().len() >= 108);
    deep
}

/// The pseudo-terminals a Landlock fence must get on this machine, as `HMZ_LANDLOCK_TERMINALS`
/// says: a variable these tests alone read, which CI sets to the mode each of its runs gives.
#[cfg(target_os = "linux")]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LandlockTerminals {
    /// `own`: a devpts of the fence's own, in a user and mount namespace of its own.
    Own,
    /// `withheld`: none of its own, this machine's `/dev/pts` carved out of its grants.
    Withheld,
}

/// What `HMZ_LANDLOCK_TERMINALS` requires, or None where it is not set, so that nothing is.
#[cfg(target_os = "linux")]
pub fn required_terminals() -> Option<LandlockTerminals> {
    match std::env::var("HMZ_LANDLOCK_TERMINALS").ok()?.as_str() {
        "own" => Some(LandlockTerminals::Own),
        "withheld" => Some(LandlockTerminals::Withheld),
        other => panic!("HMZ_LANDLOCK_TERMINALS is `own` or `withheld`, not {other:?}"),
    }
}

/// Whether a test that checks a fence's pseudo-terminals runs, `holds_paths` being whether
/// Landlock holds paths here: where it does not, the test returns early, unless
/// `HMZ_LANDLOCK_TERMINALS` requires a mode, which then fails it.
#[cfg(target_os = "linux")]
pub fn landlock_runs(holds_paths: bool) -> bool {
    if holds_paths {
        return true;
    }
    if let Some(required) = required_terminals() {
        panic!("HMZ_LANDLOCK_TERMINALS requires {required:?}, but Landlock cannot hold paths here");
    }
    eprintln!("skipped: Landlock cannot hold paths here");
    false
}

/// Checks the devpts a fenced program found at `/dev/pts`, by the device `found` it is on, as
/// `HMZ_LANDLOCK_TERMINALS` requires: another than this machine's for `own`, this machine's for
/// `withheld`. Nothing where it is not set.
#[cfg(target_os = "linux")]
pub fn check_terminals(found: u64) {
    use std::os::unix::fs::MetadataExt;

    let Some(required) = required_terminals() else {
        return;
    };
    let machine = fs::metadata("/dev/pts")
        .expect("this machine's /dev/pts")
        .dev();
    match required {
        LandlockTerminals::Own => assert_ne!(
            found, machine,
            "the fence's program found this machine's devpts at /dev/pts, not one of its own"
        ),
        LandlockTerminals::Withheld => assert_eq!(
            found, machine,
            "the fence's program found a devpts of its own at /dev/pts, where it was to have none"
        ),
    }
}

/// What runs a program -- named after what this returns, with its arguments -- as root of a user
/// and mount namespace of its own, with every capability there, where `/usr/bin/bwrap` is a
/// script of `body` written into `dir`: the one bubblewrap such a root runs without asking who
/// could replace it (`fence::bubblewrap::program`). The script finds `real`, this machine's own
/// bubblewrap, at `$REAL`, and passes on as they are the calls it does not mean to change, such
/// as the one asking whether bubblewrap holds a fence at all. Its `PATH` is `/usr/bin:/bin`.
/// `None` where bubblewrap holds no fence on paths there, as `coganchor` says.
#[cfg(target_os = "linux")]
pub fn bwrap_stood_in(dir: &Path, body: &str, real: &Path, coganchor: &Path) -> Option<Command> {
    let at = dir.join("real-bwrap");
    fs::write(&at, "").unwrap();
    let script = dir.join("bwrap");
    write_executable(
        &script,
        &format!("#!/bin/sh\nREAL={}\n{body}", at.display()),
    );
    let wrapped = || {
        let mut command = Command::new(real);
        command
            .args([
                "--unshare-user",
                "--uid",
                "0",
                "--gid",
                "0",
                "--cap-add",
                "ALL",
            ])
            .args(["--dev-bind", "/", "/", "--ro-bind"])
            .args([real.as_os_str(), at.as_os_str()])
            .args([
                "--ro-bind".as_ref(),
                script.as_os_str(),
                "/usr/bin/bwrap".as_ref(),
            ])
            .args(["--setenv", "PATH", "/usr/bin:/bin", "--"]);
        command
    };
    let able = wrapped()
        .arg(coganchor)
        .args(["internal", "able", "--sandbox=bwrap"])
        .output()
        .ok()?;
    let able: serde_json::Value = serde_json::from_slice(&able.stdout).ok()?;
    (able["fs"] == true).then(wrapped)
}

/// A program that goes on starting others of its process group (`fixtures/breeds.sh`), and
/// whether any of them still runs.
pub struct Breeding {
    fifo: PathBuf,
    /// Open for reading: at its end once nobody holds it for writing.
    held: fs::File,
}

impl Breeding {
    /// One whose pipe is made in `dir`.
    pub fn new(dir: &Path, name: &str) -> Self {
        use std::os::unix::fs::OpenOptionsExt as _;

        let fifo = dir.join(name);
        nix::unistd::mkfifo(&fifo, nix::sys::stat::Mode::S_IRWXU).unwrap();
        let mut how = fs::OpenOptions::new();
        let held = how.read(true).custom_flags(libc::O_NONBLOCK);
        let held = held.open(&fifo).unwrap();
        Self { fifo, held }
    }

    /// Its command line, `program` its own once it has begun starting the others.
    pub fn argv<'a>(&'a self, program: &[&'a str]) -> Vec<&'a str> {
        let breeds = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/fixtures/breeds.sh");
        // Linux lets nobody come to a group as it is signaled: a few show that all are told.
        let others = if cfg!(target_os = "linux") {
            "20"
        } else {
            "2000"
        };
        let mut argv = vec!["/bin/sh", breeds, self.fifo.to_str().unwrap(), others];
        argv.extend(program);
        argv
    }

    /// Waits until it has begun starting the others.
    pub fn up(&mut self) {
        assert!(self.reads(|said| said.ends_with(b"up\n")), "it never began");
    }

    /// Whether it and all it started end in a while.
    pub fn ended(&mut self) -> bool {
        self.reads(<[u8]>::is_empty)
    }

    /// Reads until `done` says so of what one read gave, nothing where nobody writes any more.
    fn reads(&mut self, mut done: impl FnMut(&[u8]) -> bool) -> bool {
        use std::io::Read as _;

        let until = std::time::Instant::now() + std::time::Duration::from_secs(20);
        while std::time::Instant::now() < until {
            let mut said = [0; 64];
            match self.held.read(&mut said) {
                Ok(read) if done(&said[..read]) => return true,
                _ => std::thread::sleep(std::time::Duration::from_millis(10)),
            }
        }
        false
    }
}
