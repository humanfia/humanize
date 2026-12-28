//! Commands of this machine, each in a session of its own, so that what kills one kills
//! everything it started that did not leave it.

use std::io;
use std::pin::pin;
use std::process::{ExitStatus, Stdio};
use std::sync::Arc;
use std::time::Duration;

use async_trait::async_trait;
use nix::errno::Errno;
use nix::sys::signal::{Signal, killpg};
use nix::unistd::Pid;
use tokio::io::{AsyncRead, AsyncReadExt};
use tokio::process::Child;
use tokio::sync::watch;
use tokio::time::{Instant, sleep_until, timeout};
use tokio_util::sync::CancellationToken;

use super::program::{command, unstarted};
use crate::envs::machine::{Ended, Env, Running};
use crate::envs::trouble::error;
use crate::lifecycle::groups;
use crate::seam::Failure;

/// How long a command that was killed is given to be gone.
pub const KILLED_WITHIN: Duration = Duration::from_secs(10);
/// How long what a killed command wrote last is still read.
const READING: Duration = Duration::from_millis(100);

/// 128 + N for a death by signal N, as a shell reports one.
pub fn status(how: io::Result<ExitStatus>) -> i32 {
    use std::os::unix::process::ExitStatusExt;
    let how = how.ok().map(|how| (how.code(), how.signal()));
    match how {
        Some((Some(code), _)) => code,
        Some((None, Some(signal))) => 128 + signal,
        _ => 1,
    }
}

/// Has this process lead a session of its own.
fn leads() -> io::Result<()> {
    nix::unistd::setsid()?;
    Ok(())
}

/// One command running here.
pub struct LocalRun {
    pid: Pid,
    asked: CancellationToken,
    killed: CancellationToken,
    /// None once it was killed and not seen to end.
    ended: watch::Receiver<Option<Option<Arc<Ended>>>>,
}

impl LocalRun {
    pub fn start(argv: &[String], cwd: &str, env: &Env) -> Result<Self, Failure> {
        let refused = |why| unstarted(why, argv, cwd);
        // SAFETY: one async-signal-safe call.
        let command = unsafe { command(argv, cwd, env, leads) };
        let mut command = command.map_err(refused)?;
        command
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        let child = command.spawn().map_err(refused)?;
        let pid = child.id().and_then(|one| i32::try_from(one).ok());
        let pid = Pid::from_raw(pid.ok_or_else(|| error("a command had no process"))?);
        let (asked, killed) = (CancellationToken::new(), CancellationToken::new());
        let (tells, ended) = watch::channel(None);
        let told = (asked.clone(), killed.clone());
        tokio::spawn(attended(child, pid, told, tells));
        Ok(Self {
            pid,
            asked,
            killed,
            ended,
        })
    }
}

#[async_trait]
impl Running for LocalRun {
    async fn finished(&self) -> Result<Arc<Ended>, Failure> {
        let mut ended = self.ended.clone();
        let said = ended.wait_for(Option::is_some).await;
        let said = said.ok().and_then(|one| one.clone()).flatten();
        said.ok_or_else(|| {
            let (pid, within) = (self.pid, 2 * KILLED_WITHIN.as_secs());
            error(format!(
                "process {pid} was killed, and was not seen to end within {within}s"
            ))
        })
    }

    fn asks(&self) {
        self.asked.cancel();
    }

    fn kills(&self) {
        self.killed.cancel();
    }

    async fn kill(&self) {
        self.kills();
        let _ = self.ended.clone().wait_for(Option::is_some).await;
    }
}

/// Reads what a command writes and waits for it to end, which it has once both its pipes are
/// closed too: what it left running holds them open. Killed, the pipes are let go of, which a
/// process that left its session holds as well.
async fn attended(
    mut child: Child,
    pid: Pid,
    (asked, killed): (CancellationToken, CancellationToken),
    tells: watch::Sender<Option<Option<Arc<Ended>>>>,
) {
    let (out, err) = (child.stdout.take(), child.stderr.take());
    let mut wrote = Ended::default();
    let mut how = None;
    {
        let reading =
            async { tokio::join!(drains(out, &mut wrote.out), drains(err, &mut wrote.err)) };
        let mut reading = pin!(reading);
        let (mut read, mut deadline, mut is_asked) = (false, None, false);
        while how.is_none() || !read {
            tokio::select! {
                // Before the wait, whose end frees the number the group is known by.
                biased;
                () = killed.cancelled(), if deadline.is_none() => {
                    // A group of a number no process has is of what the command left behind.
                    let is_waited_for = how.is_some();
                    let is_anothers = || is_waited_for && is_taken(pid);
                    if !is_anothers() {
                        groups::kills_left(pid.as_raw(), is_anothers).await;
                    }
                    deadline = Some(Instant::now() + KILLED_WITHIN);
                }
                () = asked.cancelled(), if !is_asked => {
                    if how.is_none() {
                        let _ = killpg(pid, Signal::SIGTERM);
                    }
                    is_asked = true;
                }
                ended = child.wait(), if how.is_none() => how = Some(status(ended)),
                _ = &mut reading, if !read => read = true,
                () = sleep_until(deadline.unwrap_or_else(Instant::now)), if deadline.is_some() => break,
            }
            if deadline.is_some() && how.is_some() && !read {
                let _ = timeout(READING, &mut reading).await;
                break;
            }
        }
    }
    wrote.status = how.unwrap_or_default();
    let ended = how.map(|_| Arc::new(wrote));
    let _ = tells.send(Some(ended));
    if how.is_none() {
        let _ = child.wait().await;
    }
}

async fn drains(from: Option<impl AsyncRead + Unpin>, into: &mut Vec<u8>) {
    if let Some(mut from) = from {
        // Read as it comes, so that what was read is kept where the rest never does.
        while let Ok(1..) = from.read_buf(into).await {}
    }
}

/// Whether a process has this number now, whoever's it is.
pub(super) fn is_taken(pid: Pid) -> bool {
    nix::sys::signal::kill(pid, None) != Err(Errno::ESRCH)
}
