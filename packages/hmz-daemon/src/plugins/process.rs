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

use super::{DiscoveredPlugin, Kind, descent, launch};
use crate::trace::own::{self, Own};

/// How long what one that ended still had to say is waited for.
const DRAINING: Duration = Duration::from_secs(1);

/// A driver's process. It ends once this end of the conversation closes, which it does as well
/// when the process dies.
pub struct Process {
    /// The id of the package it serves.
    pub id: String,
    pub peer: Peer,
    running: Running,
}

/// A process there is, or was, for whoever may have to kill it once nobody holds it any more.
#[derive(Clone)]
pub struct Running {
    pid: i32,
    ended: watch::Receiver<Option<String>>,
}

impl Running {
    pub fn is_over(&self) -> bool {
        self.ended.borrow().is_some()
    }

    /// Waits until it has ended.
    pub async fn over(&self) {
        let _ = self.ended.clone().wait_for(Option::is_some).await;
    }

    /// Ends it now, with every process it started, those in a session of their own among them.
    pub fn kill(&self) {
        if !self.is_over() {
            descent::kills_all(self.pid);
        }
    }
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
            running: Running { pid, ended },
        })
    }

    /// Says why a call has no answer: `Err` for an error the driver itself answered.
    pub async fn lost(&self, why: CallError) -> Result<String, hmz_wire::Fault> {
        if let CallError::Refused(fault) = why {
            return Err(fault);
        }
        let mut ended = self.running.ended.clone();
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
        self.running.over().await;
    }

    /// Ends it as [`Process::close`] does, and as [`Process::kill`] once `patience` is over. That is
    /// for a harness driver, and for one that never said hello.
    pub async fn close_within(&self, patience: Duration) {
        if tokio::time::timeout(patience, self.close()).await.is_err() {
            self.kill();
            self.running.over().await;
        }
    }

    /// Ends it now, with every process it started, those in a session of their own among them.
    pub fn kill(&self) {
        self.running.kill();
    }

    /// The process, for whoever may have to kill it once nobody holds this any more.
    pub fn running(&self) -> Running {
        self.running.clone()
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
            descent::kills_all(pid);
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
    use std::path::Path;

    use super::super::{Kind, load_manifest};
    use super::*;

    struct Nothing;

    impl Serve for Nothing {
        fn serve(&self, _: hmz_wire::Call) {}
    }

    /// A driver that is a script, which starts in the directory it is in.
    fn driver(at: &Path, kind: Kind, script: &str) -> Process {
        std::fs::write(at.join("driver.sh"), script).unwrap();
        let said = format!(
            "format = \"1\"\ntype = \"{}\"\nid = \"double\"\nname = \"Double\"\n\
             description = \"A script.\"\n[exec]\ncommand = [\"/bin/sh\", \"driver.sh\"]\n",
            kind.as_str()
        );
        std::fs::write(at.join("hmz.toml"), said).unwrap();
        let plugin = DiscoveredPlugin {
            manifest: load_manifest(at, kind).unwrap(),
            origin: String::new(),
            root: at.to_owned(),
        };
        Process::start(&plugin, Arc::new(Nothing)).unwrap()
    }

    fn waits(until: impl Fn() -> bool) -> bool {
        (0..400).any(|_| {
            std::thread::sleep(Duration::from_millis(20));
            until()
        })
    }

    /// REQ-DAEMON-026, REQ-ENVDRV-020: a driver that still takes down what it opened when others
    /// have been given long enough for it has the time it takes, where that is machines, and is
    /// ended where it is a harness.
    #[tokio::test(start_paused = true)]
    async fn req_daemon_026_an_env_driver_ends_what_it_opened_in_its_own_time() {
        for (kind, ends) in [(Kind::Env, true), (Kind::Harness, false)] {
            let at = tempfile::tempdir().unwrap();
            let slow = "cat > /dev/null; sleep 1; touch done";
            let process = driver(at.path(), kind, slow);
            // Its time is over at once, on the clock of this test.
            process.close().await;
            assert_eq!(at.path().join("done").exists(), ends);
            std::thread::sleep(Duration::from_millis(1500));
            assert_eq!(at.path().join("done").exists(), ends);
        }
    }

    /// REQ-DAEMON-016: a driver that is killed leaves nothing it started, in a session of its own
    /// or not: another would take up the same conversation beside it.
    #[tokio::test]
    async fn req_daemon_016_what_a_killed_driver_started_goes_with_it() {
        let at = tempfile::tempdir().unwrap();
        let script = "setsid sh -c 'sleep 600 & echo $! > child; echo $$ > cli; wait' &\ncat";
        let process = driver(at.path(), Kind::Harness, script);
        let pid = |name: &str| std::fs::read_to_string(at.path().join(name)).unwrap_or_default();
        assert!(waits(|| pid("cli").ends_with('\n')));
        let started = ["child", "cli"].map(|one| pid(one).trim().parse::<i32>().unwrap());
        process.kill();
        // SAFETY: a plain system call that sends nothing.
        let gone = |one: &i32| unsafe { libc::kill(*one, 0) } != 0;
        let went = waits(|| started.iter().all(gone));
        for one in started {
            // SAFETY: a plain system call on a process of this test's.
            unsafe { libc::kill(one, libc::SIGKILL) };
        }
        assert!(went, "what it started goes on");
    }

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
