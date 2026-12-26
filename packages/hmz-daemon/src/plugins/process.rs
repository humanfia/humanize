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

use super::{DiscoveredPlugin, descent, launch};
use crate::lifecycle::outliving;

/// How long a process whose standard input ended is given to end what it runs and go.
const ENDING: Duration = Duration::from_secs(20);
/// How long what one that ended still had to say is waited for.
const DRAINING: Duration = Duration::from_secs(1);

/// What becomes of a process that has not gone in [`ENDING`] after its standard input ended.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Overdue {
    /// It is killed, with all it started.
    Killed,
    /// It is waited for no longer, and goes on by itself, in the session it has of its own: what
    /// it still takes down is another's machine or container, which nobody else would.
    Left,
}

/// A driver's process. It ends once this end of the conversation closes, which it does as well
/// when the process dies.
pub struct Process {
    /// The id of the package it serves.
    pub id: String,
    pub peer: Peer,
    ended: watch::Receiver<Option<String>>,
    pid: i32,
}

impl Process {
    /// Starts the process of a driver, `serve` carrying out what it asks. Nothing is said yet.
    pub fn start(
        plugin: &DiscoveredPlugin,
        serve: Arc<dyn Serve>,
        overdue: Overdue,
    ) -> Result<Self, String> {
        let id = plugin.manifest.id.clone();
        let launch = launch(plugin)?;
        let mut command = Command::new(&launch.program);
        command
            .args(&launch.args)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(outliving());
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
        let mut child = command.spawn().map_err(|why| {
            let program = launch.program.display();
            format!("The driver {id} cannot be started: {program}: {why}")
        })?;
        let pid = child.id().and_then(|one| i32::try_from(one).ok());
        let pid = pid.ok_or_else(|| format!("The driver {id} ended as it was started."))?;
        let to = child.stdin.take().expect("piped");
        let from = child.stdout.take().expect("piped");
        let peer = Peer::new(from, to, PeerConfig::DRIVER, serve);
        let (tells, ended) = watch::channel(None);
        tokio::spawn(attended(child, pid, peer.clone(), tells, overdue));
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

    /// Ends it as [`Process::close`] does, and as [`Process::kill`] once `patience` is over.
    pub async fn close_within(&self, patience: Duration) {
        if tokio::time::timeout(patience, self.close()).await.is_err() {
            self.kill();
            let _ = self.ended.clone().wait_for(Option::is_some).await;
        }
    }

    /// Ends it now, with every process it started, those in a session of their own among them.
    pub fn kill(&self) {
        if self.ended.borrow().is_none() {
            descent::kills_all(self.pid);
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

/// Waits for a process to end, however that comes about, and says how it did.
async fn attended(
    mut child: Child,
    pid: i32,
    peer: Peer,
    tells: watch::Sender<Option<String>>,
    overdue: Overdue,
) {
    let how = tokio::select! {
        how = child.wait() => how,
        () = peer.closed() => match tokio::time::timeout(ENDING, child.wait()).await {
            Ok(how) => how,
            Err(_) if overdue == Overdue::Killed => {
                descent::kills_all(pid);
                child.wait().await
            }
            // Let go of here, `child` neither kills it nor leaves it unreaped.
            Err(_) => {
                let _ = tells.send(Some("it still ends what it opened".to_owned()));
                return;
            }
        },
    };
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
    fn driver(at: &Path, script: &str, overdue: Overdue) -> Process {
        std::fs::write(at.join("driver.sh"), script).unwrap();
        let said = "format = \"1\"\ntype = \"env-driver\"\nid = \"double\"\nname = \"Double\"\n\
                    description = \"A script.\"\n[exec]\ncommand = [\"/bin/sh\", \"driver.sh\"]\n";
        std::fs::write(at.join("hmz.toml"), said).unwrap();
        let plugin = DiscoveredPlugin {
            manifest: load_manifest(at, Kind::Env).unwrap(),
            origin: String::new(),
            root: at.to_owned(),
        };
        Process::start(&plugin, Arc::new(Nothing), overdue).unwrap()
    }

    fn waits(until: impl Fn() -> bool) -> bool {
        (0..400).any(|_| {
            std::thread::sleep(Duration::from_millis(20));
            until()
        })
    }

    /// REQ-DAEMON-026, REQ-ENVDRV-020: a driver that still takes down what it opened when it has
    /// waited long enough for it is let be, where that is what is asked, and else ended.
    #[tokio::test(start_paused = true)]
    async fn req_daemon_026_an_env_driver_ends_what_it_opened_in_its_own_time() {
        for (overdue, ends) in [(Overdue::Left, true), (Overdue::Killed, false)] {
            let at = tempfile::tempdir().unwrap();
            let slow = "cat > /dev/null; sleep 1; touch done";
            let process = driver(at.path(), slow, overdue);
            // Its time is over at once, on the clock of this test.
            process.close().await;
            assert!(!at.path().join("done").exists());
            std::thread::sleep(Duration::from_millis(1500));
            assert!(waits(|| at.path().join("done").exists() == ends));
        }
    }

    /// REQ-DAEMON-016: a driver that is killed leaves nothing it started, in a session of its own
    /// or not: another would take up the same conversation beside it.
    #[tokio::test]
    async fn req_daemon_016_what_a_killed_driver_started_goes_with_it() {
        let at = tempfile::tempdir().unwrap();
        let script = "setsid sh -c 'sleep 600 & echo $! > child; echo $$ > cli; wait' &\ncat";
        let process = driver(at.path(), script, Overdue::Killed);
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
}
