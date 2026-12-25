//! The runner of a host: started apart from this daemon, found again, and settled once ended.

use std::fs::{self, File, OpenOptions};
use std::io::ErrorKind;
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::os::unix::fs::OpenOptionsExt;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::Arc;
use std::time::Duration;

use anyhow::{Context, bail};
use serde_json::Value;
use tokio::io::{AsyncBufReadExt, BufReader};
use tokio::net::unix::pipe::Receiver;
use tokio::sync::oneshot;
use tokio::time::Instant;

use super::{Hosted, Hosts, REDIALLING};
use crate::places::ensure_private_dir;
use crate::plugins;
use crate::session::lock;

/// How long a host is given to come up, and how long one that went may still hold its record
/// while it backs its epics up.
const PATIENCE: Duration = Duration::from_secs(10);
const BACKING: Duration = Duration::from_secs(15);
/// How long a runner whose link closed is given to end, after which it is let be.
const ENDING: Duration = Duration::from_secs(60);

/// What a runner's record says, or nothing where it cannot be read.
pub fn recorded(record: &Path) -> Value {
    fs::read(record)
        .ok()
        .and_then(|said| serde_json::from_slice(&said).ok())
        .unwrap_or(Value::Null)
}

fn beside(record: &Path) -> PathBuf {
    let mut lock = record.as_os_str().to_owned();
    lock.push(".lock");
    lock.into()
}

/// Takes a lock without waiting: whether it was to be had.
fn locks(file: &File, how: i32) -> std::io::Result<bool> {
    // SAFETY: the descriptor is this file's, open for as long as the call.
    if unsafe { libc::flock(file.as_raw_fd(), how | libc::LOCK_NB) } == 0 {
        return Ok(true);
    }
    match std::io::Error::last_os_error() {
        why if why.kind() == ErrorKind::WouldBlock => Ok(false),
        why => Err(why),
    }
}

/// Whether the runner a record is of still runs: whether it holds that record's lock.
pub fn running(record: &Path) -> bool {
    let Ok(held) = File::open(beside(record)) else {
        return false;
    };
    matches!(locks(&held, libc::LOCK_SH), Ok(false))
}

/// Takes the lock of a runner's record for as long as the file is held, or None where another
/// runner holds it. One only being looked at, for a moment, is tried for again.
pub fn holding(record: &Path) -> std::io::Result<Option<File>> {
    let held = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .mode(0o600)
        .open(beside(record))?;
    let until = Instant::now() + Duration::from_millis(500);
    loop {
        if locks(&held, libc::LOCK_EX)? {
            return Ok(Some(held));
        }
        if Instant::now() > until {
            return Ok(None);
        }
        std::thread::sleep(Duration::from_millis(5));
    }
}

/// Signals a runner's process group, which it leads: it, and every program it started.
pub fn signal(pid: i32, how: i32) {
    if pid <= 1 {
        return;
    }
    // SAFETY: plain system calls on numbers.
    unsafe {
        let group = libc::getpgid(pid);
        if group < 0 {
            return;
        }
        if group == libc::getpgid(0) {
            libc::kill(pid, how);
        } else {
            libc::killpg(group, how);
        }
    }
}

impl Hosts {
    /// Starts the runner of a host apart from this daemon, and waits for it to dial in.
    ///
    /// One already running there dials by itself, and is waited for as it is; one still on its
    /// way out is waited out, and another started after it.
    pub(super) async fn starts(&self, workspace: &str, slot: &str) -> anyhow::Result<Arc<Hosted>> {
        let record = self.places.host_record(workspace, slot);
        let (sends, mut waiting) = oneshot::channel();
        lock(&self.state).waiting.insert(record.clone(), sends);
        let until = Instant::now() + PATIENCE + BACKING;
        let mut started = false;
        let said = loop {
            let tried = tokio::time::timeout(Duration::from_millis(100), &mut waiting).await;
            match tried {
                Ok(Ok(hosted)) => break Ok(hosted),
                Ok(Err(_)) => break Err(anyhow::anyhow!("another start took its place")),
                Err(_) => {}
            }
            if !running(&record) {
                if started {
                    break Err(anyhow::anyhow!(
                        "the runner ended before it came up; daemon.log says why"
                    ));
                }
                match self.detaches(workspace, slot).await {
                    Ok(took) => started = took,
                    Err(why) => break Err(why),
                }
            }
            if Instant::now() > until {
                break Err(anyhow::anyhow!("the runner did not come up in time"));
            }
        };
        if said.is_err() {
            lock(&self.state).waiting.remove(&record);
        }
        said
    }

    /// Starts one runner, and answers whether it took its record: another may hold it.
    async fn detaches(&self, workspace: &str, slot: &str) -> anyhow::Result<bool> {
        ensure_private_dir(&self.places.machine.join("hosts"))?;
        let log = OpenOptions::new()
            .create(true)
            .append(true)
            .mode(0o600)
            .open(self.places.machine.join("daemon.log"))?;
        let (reading, telling) = pipe()?;
        let fd = telling.as_raw_fd();
        // Found once, here: a runner started for a chat need not look for it again. Where there is
        // none, whatever needs one says so.
        let python = tokio::task::spawn_blocking(plugins::python).await?;
        let mut command = Command::new(std::env::current_exe()?);
        if let Ok(python) = python {
            command.env("HMZ_PYTHON", python.program);
        }
        command
            .args(["runner", "--workspace", workspace, "--slot", slot])
            .args(["--ready-fd", &fd.to_string()])
            .stdin(Stdio::null())
            .stdout(log.try_clone()?)
            .stderr(log);
        // SAFETY: only async-signal-safe calls between the fork and the exec.
        unsafe {
            command.pre_exec(move || {
                // A session and a process group of its own, which outlive this daemon's.
                if libc::setsid() < 0 || libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }
        let mut child = tokio::process::Command::from(command)
            .spawn()
            .context("hmz-daemon runner")?;
        drop(telling);
        tokio::spawn(async move { child.wait().await });
        let said = tokio::time::timeout(PATIENCE, line(reading)).await;
        let said = said.unwrap_or_else(|_| Ok(String::new()))?;
        match said.trim() {
            "listening" => Ok(true),
            said if said.contains(" is held by pid ") => Ok(false),
            "" => bail!("it ended before it came up; daemon.log says why"),
            said => bail!("{said}"),
        }
    }

    /// Takes in hand every runner a daemon before this one left: each still running dials by
    /// itself, and is waited for a few seconds; what one that ended left is settled.
    pub async fn adopted(self: &Arc<Self>) {
        let hosts = self.places.machine.join("hosts");
        let records = fs::read_dir(&hosts).into_iter().flatten().flatten();
        let (expected, ended): (Vec<_>, Vec<_>) = records
            .map(|one| one.path())
            .filter(|one| one.extension().is_some_and(|kind| kind == "json"))
            .partition(|one| running(one));
        for record in ended {
            settle(&record);
        }
        let until = Instant::now() + REDIALLING;
        while Instant::now() < until {
            let held = self.listed();
            let here = |record: &PathBuf| held.iter().any(|one| one.record == *record);
            if expected.iter().all(|one| here(one) || !running(one)) {
                break;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
        lock(&self.state).since = Some(Instant::now());
    }

    /// Waits for a runner whose link closed to end, and settles what it left. One that dials
    /// again is let be.
    pub(super) async fn outlasts(&self, hosted: &Arc<Hosted>) {
        let until = Instant::now() + ENDING;
        while running(&hosted.record) {
            if Instant::now() > until || self.get(&hosted.workspace, &hosted.slot).is_some() {
                return;
            }
            tokio::time::sleep(Duration::from_millis(200)).await;
        }
        settle(&hosted.record);
    }
}

/// Removes the record of a runner that ended well. One that died keeps its record until its
/// runs are settled, which the epics' own part does.
fn settle(record: &Path) {
    let Ok(held) = File::open(beside(record)) else {
        return;
    };
    if !matches!(locks(&held, libc::LOCK_EX), Ok(true)) {
        return;
    }
    let said = recorded(record);
    if said["state"] == "ended" && said["status"] == 0 {
        let _ = fs::remove_file(record);
        return;
    }
    // What it started outlives it in its process group, which keeps its number taken.
    if let Some(pid) = said["pid"].as_i64().filter(|pid| *pid > 1) {
        // SAFETY: a plain system call; a group of nobody's is refused.
        unsafe { libc::killpg(pid as i32, libc::SIGKILL) };
    }
    eprintln!("hmz-daemon: the runner of {} died", said["workspace"]);
}

/// A pipe that no program started is handed, but by its number.
fn pipe() -> std::io::Result<(OwnedFd, OwnedFd)> {
    let mut ends = [0; 2];
    // SAFETY: `ends` holds two descriptors, each owned once from here.
    unsafe {
        if libc::pipe(ends.as_mut_ptr()) < 0 {
            return Err(std::io::Error::last_os_error());
        }
        for end in ends {
            libc::fcntl(end, libc::F_SETFD, libc::FD_CLOEXEC);
        }
        Ok((OwnedFd::from_raw_fd(ends[0]), OwnedFd::from_raw_fd(ends[1])))
    }
}

/// The first line of a pipe, or all of it where it ends without one.
async fn line(from: OwnedFd) -> std::io::Result<String> {
    let mut from = BufReader::new(Receiver::from_owned_fd(from)?);
    let mut said = Vec::new();
    from.read_until(b'\n', &mut said).await?;
    Ok(String::from_utf8_lossy(&said).into_owned())
}
