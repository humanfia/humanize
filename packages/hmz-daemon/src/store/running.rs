//! Programs run to their end, for so long at most.

use std::ffi::{OsStr, OsString};
use std::io::{self, ErrorKind, Read};
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use crate::catalog::git::git_told;
use crate::flow::descent;
use crate::lifecycle::{apart, groups};
use crate::session::lock;

/// How often a program is asked whether it ended.
const ASKED: Duration = Duration::from_millis(5);

/// How long what a program that ended wrote is waited for: something it left running may hold
/// its output open for good.
const TRAILING: Duration = Duration::from_secs(1);

/// One program to run, told nothing on its input.
pub struct Program {
    command: Command,
    /// Set where it is in the group of this process, and is ended once this is true.
    within: Option<Arc<AtomicBool>>,
}

/// How a program ended, and what it wrote: to its output, then to its errors.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Ended {
    Done(Vec<u8>, Vec<u8>),
    Failed(Vec<u8>, Vec<u8>),
}

impl Program {
    pub fn new(program: impl AsRef<OsStr>) -> Self {
        Self::of(Command::new(program))
    }

    fn of(mut command: Command) -> Self {
        apart(&mut command);
        // A group of its own, so that what it started goes with it.
        command.process_group(0).stdin(Stdio::null());
        command.stdout(Stdio::piped()).stderr(Stdio::piped());
        Self {
            command,
            within: None,
        }
    }

    /// Runs it in the group of this process, which it is killed with, and only until `left` is
    /// set.
    pub fn within(mut self, left: &Arc<AtomicBool>) -> Self {
        // SAFETY: a plain system call, which cannot fail.
        self.command.process_group(unsafe { libc::getpgrp() });
        self.within = Some(left.clone());
        self
    }

    /// Git, run in a directory, told no more of this process's environment than any other is:
    /// not of the repository a hook this process was started in is of, among the rest.
    pub fn git(at: &Path) -> Self {
        Self::of(git_told()).args([Path::new("-C"), at])
    }

    pub fn args(mut self, args: impl IntoIterator<Item = impl AsRef<OsStr>>) -> Self {
        self.command.args(args);
        self
    }

    /// Tells it these of this process's variables as well.
    pub fn told(mut self, names: &[&str]) -> Self {
        let said = names.iter();
        let said = said.filter_map(|name| Some((name, std::env::var_os(name)?)));
        self.command.envs(said);
        self
    }

    pub fn env(mut self, name: &str, value: impl Into<OsString>) -> Self {
        self.command.env(name, value.into());
        self
    }

    /// Runs it, and kills it with all it started once `most` has passed.
    pub fn runs(mut self, most: Duration) -> io::Result<Ended> {
        let until = Instant::now() + most;
        let mut child = self.command.spawn()?;
        let group = child.id().cast_signed();
        let reads = [reads(child.stdout.take()), reads(child.stderr.take())];
        let mut ended = child.try_wait()?;
        let left = self.within;
        let is_left = || left.as_ref().is_some_and(|one| one.load(Ordering::Relaxed));
        while ended.is_none() && Instant::now() < until && !is_left() {
            std::thread::sleep(ASKED);
            ended = child.try_wait()?;
        }
        let Some(ended) = ended else {
            if left.is_some() {
                descent::kills(group);
            } else {
                groups::kills(group);
            }
            // It is not waited for in vain, should all else have failed.
            let _ = child.kill();
            let _ = child.wait();
            let why = format!("it took more than {} seconds", most.as_secs());
            return Err(io::Error::new(ErrorKind::TimedOut, why));
        };
        let trails = Instant::now() + TRAILING;
        while reads.iter().any(|(_, one)| !one.is_finished()) && Instant::now() < trails {
            std::thread::sleep(ASKED);
        }
        let [output, errors] = reads.map(|(said, _)| std::mem::take(&mut *lock(&said)));
        Ok(if ended.success() {
            Ended::Done(output, errors)
        } else {
            Ended::Failed(output, errors)
        })
    }
}

/// Reads a pipe to its end, or for as long as somebody holds it open.
fn reads(pipe: Option<impl Read + Send + 'static>) -> (Arc<Mutex<Vec<u8>>>, JoinHandle<()>) {
    let said = Arc::new(Mutex::new(Vec::new()));
    let kept = said.clone();
    let reading = std::thread::spawn(move || {
        let Some(mut pipe) = pipe else { return };
        let mut some = [0; 64 * 1024];
        loop {
            match pipe.read(&mut some) {
                Ok(0) => return,
                Ok(many) => lock(&kept).extend_from_slice(&some[..many]),
                Err(why) if why.kind() == ErrorKind::Interrupted => {}
                Err(_) => return,
            }
        }
    });
    (said, reading)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sh(said: &str) -> Program {
        Program::new("/bin/sh").args(["-c", said])
    }

    /// REQ-DAEMON-050: one out of time is killed with all it started, whichever group it is in.
    #[test]
    fn a_program_is_run_for_so_long_at_most() {
        let long = Duration::from_secs(30);
        let said = sh("echo $A; echo no >&2").env("A", "yes").runs(long);
        let expected = Ended::Done(b"yes\n".to_vec(), b"no\n".to_vec());
        assert_eq!(said.unwrap(), expected);
        let failed = sh("exit 3").runs(long).unwrap();
        assert_eq!(failed, Ended::Failed(Vec::new(), Vec::new()));
        assert!(Program::new("/no/such").runs(long).is_err());
        let began = Instant::now();
        // What it started holds its output open, and goes with it.
        let late = sh("sleep 60 & sleep 60").runs(Duration::from_millis(100));
        assert_eq!(late.unwrap_err().kind(), ErrorKind::TimedOut);
        assert!(began.elapsed() < Duration::from_secs(20));
        // Nor does one in the group of this process leave anything there.
        let left = Arc::new(AtomicBool::new(false));
        let within = |said: &str| sh(said).within(&left);
        let own = tempfile::tempdir().unwrap();
        let grows = |at: &Path| {
            let written = || std::fs::metadata(at).unwrap().len();
            let before = written();
            std::thread::sleep(Duration::from_millis(300));
            written() != before
        };
        let late = own.path().join("late");
        let writes = "while echo x; do sleep 0.01; done";
        let told = format!("({writes}) >{} & wait", late.display());
        let ran = within(&told).runs(Duration::from_millis(300));
        assert_eq!(ran.unwrap_err().kind(), ErrorKind::TimedOut);
        assert!(!late.exists() || !grows(&late), "it went on");
        // Nor one that goes on starting others until its time is over, however long it takes to look
        // for them all on a machine with too much to do.
        let said = own.path().join("said");
        let told = format!(
            "n=0; while [ $n -lt 600 ]; do (while echo x >>{}; do sleep 0.01; done) & \
             n=$((n + 1)); done; wait",
            said.display()
        );
        let ran = std::thread::scope(|scope| {
            scope.spawn(|| {
                while !said.exists() && began.elapsed() < long {
                    std::thread::sleep(Duration::from_millis(1));
                }
                left.store(true, Ordering::Relaxed);
            });
            within(&told).runs(long)
        });
        assert_eq!(ran.unwrap_err().kind(), ErrorKind::TimedOut);
        assert!(!grows(&said), "some of them go on");
        // One that ended is not waited for by what it left running.
        let began = Instant::now();
        let pid = own.path().join("pid");
        let left = sh(&format!("echo yes; sleep 60 & echo $! >{}", pid.display())).runs(long);
        assert_eq!(left.unwrap(), Ended::Done(b"yes\n".to_vec(), Vec::new()));
        assert!(began.elapsed() < Duration::from_secs(20));
        let ends = format!("kill $(cat {})", pid.display());
        assert!(matches!(sh(&ends).runs(long).unwrap(), Ended::Done(..)));
    }
}
