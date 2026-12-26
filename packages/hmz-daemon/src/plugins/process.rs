//! One driver process: started, spoken to over its standard input and output, and ended.

use std::io;
use std::process::{ExitStatus, Stdio};
use std::sync::Arc;
use std::time::Duration;

use hmz_wire::peer::CallError;
use hmz_wire::{Peer, PeerConfig, Serve};
use serde_json::Value;
use tokio::process::{Child, Command};
use tokio::sync::watch;

use super::{DiscoveredPlugin, Kind, launch};
use crate::trace::own::{self, Own};

/// How long what one that ended still had to say is waited for.
const DRAINING: Duration = Duration::from_secs(1);

/// A driver's process. It ends once this end of the conversation closes, which it does as well
/// when the process dies.
pub struct Process {
    /// The id of the package it serves.
    pub id: String,
    pub peer: Peer,
    ended: watch::Receiver<Option<String>>,
    pid: i32,
}

/// Why a process was not started.
#[derive(Debug)]
pub struct Unstarted {
    pub why: String,
    /// Whether it may be the next time: the machine was short of something.
    pub passes: bool,
}

impl From<String> for Unstarted {
    fn from(why: String) -> Self {
        Self { why, passes: false }
    }
}

impl From<Unstarted> for String {
    fn from(one: Unstarted) -> Self {
        one.why
    }
}

/// Whether a program that was not started is not there, or is none that this machine runs.
fn is_none_to_run(why: &io::Error) -> bool {
    let Some(code) = why.raw_os_error() else {
        return true;
    };
    [
        libc::ENOENT,
        libc::EACCES,
        libc::EPERM,
        libc::ENOEXEC,
        libc::ENOTDIR,
        libc::EISDIR,
        libc::ELOOP,
        libc::ENAMETOOLONG,
        libc::EINVAL,
        libc::E2BIG,
    ]
    .contains(&code)
}

impl Process {
    /// How long the process of a harness driver whose standard input ended is given to end what it
    /// runs and go. That of an env driver has as long as it takes: ended before, it would leave the
    /// machines it opened running.
    pub const ENDING: Duration = Duration::from_secs(20);

    /// Starts the process of a driver, `serve` carrying out what it asks. Nothing is said yet.
    pub fn start(plugin: &DiscoveredPlugin, serve: Arc<dyn Serve>) -> Result<Self, Unstarted> {
        let id = plugin.manifest.id.clone();
        let launch = launch(plugin)?;
        let mut command = Command::new(&launch.program);
        command
            .args(&launch.args)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit());
        if let Some(cwd) = &launch.cwd {
            command.current_dir(cwd);
        }
        // SAFETY: one async-signal-safe call between the fork and the exec. In a session of its
        // own no signal to this process's group cuts its ending short.
        unsafe {
            command.pre_exec(|| match libc::setsid() {
                -1 => Err(io::Error::last_os_error()),
                _ => Ok(()),
            });
        }
        let (mut child, own) = own::starts(&mut command).map_err(|why| {
            let program = launch.program.display();
            Unstarted {
                passes: !is_none_to_run(&why),
                why: format!("The driver {id} cannot be started: {program}: {why}"),
            }
        })?;
        let pid = child.id().and_then(|one| i32::try_from(one).ok());
        let pid = pid.ok_or_else(|| Unstarted {
            why: format!("The driver {id} ended as it was started."),
            passes: true,
        })?;
        let to = child.stdin.take().expect("piped");
        let from = child.stdout.take().expect("piped");
        let peer = Peer::new(from, to, PeerConfig::DRIVER, serve);
        let (tells, ended) = watch::channel(None);
        let lasts = plugin.manifest.kind == Kind::Env.as_str();
        let patience = (!lasts).then_some(Self::ENDING);
        tokio::spawn(attended((child, own), pid, peer.clone(), patience, tells));
        Ok(Self {
            id,
            peer,
            ended,
            pid,
        })
    }

    /// Says why a call has no answer: `Err` for an error the driver itself answered.
    pub async fn lost(&self, why: CallError) -> Result<String, hmz_wire::Fault> {
        if let CallError::Refused(fault) = why {
            return Err(fault);
        }
        let mut ended = self.ended.clone();
        let how = tokio::time::timeout(DRAINING, ended.wait_for(Option::is_some)).await;
        let how = match how {
            Ok(Ok(how)) => how.clone().unwrap_or_default(),
            _ => "it closed its standard output".to_owned(),
        };
        Ok(format!("The driver process of {} is gone: {how}.", self.id))
    }

    /// Ends it as the contract does, by the end of its standard input, and waits for that.
    pub async fn close(&self) {
        self.peer.flush_then_close();
        let _ = self.ended.clone().wait_for(Option::is_some).await;
    }

    /// Ends it as [`Process::close`] does, and as [`Process::kill`] once `patience` is over. That is
    /// for a harness driver, and for one that never said hello.
    pub async fn close_within(&self, patience: Duration) {
        if tokio::time::timeout(patience, self.close()).await.is_err() {
            self.kill();
            let _ = self.ended.clone().wait_for(Option::is_some).await;
        }
    }

    /// Ends it now, with every process it started in its session.
    pub fn kill(&self) {
        if self.ended.borrow().is_none() {
            kills(self.pid);
        }
    }

    /// The member of a hello's `plugin` that names its package.
    pub fn plugin(of: &DiscoveredPlugin) -> Value {
        let mut said = serde_json::json!({
            "id": of.manifest.id, "root": of.root, "format": of.manifest.format,
        });
        if of.manifest.format == "0" {
            said["object"] = of.manifest.object().into();
        }
        said
    }
}

fn kills(pid: i32) {
    // SAFETY: a plain system call on a group whose leader has not been waited for.
    unsafe { libc::killpg(pid, libc::SIGKILL) };
}

/// Waits for a process to end, however that comes about, and says how it did. It is killed where
/// it has not within its `patience` once its standard input ended.
async fn attended(
    (mut child, own): (Child, Option<Own>),
    pid: i32,
    peer: Peer,
    patience: Option<Duration>,
    tells: watch::Sender<Option<String>>,
) {
    let overdue = async {
        peer.closed().await;
        match patience {
            Some(patience) => tokio::time::sleep(patience).await,
            None => std::future::pending().await,
        }
    };
    let how = tokio::select! {
        how = child.wait() => Some(how),
        () = overdue => None,
    };
    let how = match how {
        Some(how) => how,
        None => {
            kills(pid);
            child.wait().await
        }
    };
    drop(own);
    // Said before the conversation closes, so that whoever that fails can say why.
    let _ = tells.send(Some(ends(how)));
    // What it wrote last is still in the pipe, which a program it left behind may hold open.
    let _ = tokio::time::timeout(DRAINING, peer.closed()).await;
    peer.close();
}

fn ends(how: io::Result<ExitStatus>) -> String {
    match how {
        Ok(status) => status.to_string(),
        Err(why) => why.to_string(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A machine short of something may start the program the next time.
    #[test]
    fn a_program_that_is_there_may_be_started_later() {
        for code in [
            libc::EAGAIN,
            libc::ENOMEM,
            libc::EMFILE,
            libc::ENFILE,
            libc::ETXTBSY,
        ] {
            assert!(
                !is_none_to_run(&io::Error::from_raw_os_error(code)),
                "{code}"
            );
        }
        for code in [libc::ENOENT, libc::EACCES, libc::ENOEXEC] {
            assert!(
                is_none_to_run(&io::Error::from_raw_os_error(code)),
                "{code}"
            );
        }
    }
}
