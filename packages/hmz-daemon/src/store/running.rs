//! Programs run to their end, for so long at most.

use std::ffi::{OsStr, OsString};
use std::io::{self, ErrorKind, Read};
use std::os::unix::process::CommandExt;
use std::process::{Command, Stdio};
use std::sync::mpsc::{RecvTimeoutError, channel};
use std::time::{Duration, Instant};

/// How often a program that said all it had to is asked whether it ended.
const ASKED: Duration = Duration::from_millis(5);

/// One program to run, told nothing on its input.
pub struct Program(Command);

/// How a program ended, and what it wrote: to its output, then to its errors.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Ended {
    Done(Vec<u8>, Vec<u8>),
    Failed(Vec<u8>, Vec<u8>),
}

impl Program {
    pub fn new(program: impl AsRef<OsStr>) -> Self {
        let mut command = Command::new(program);
        // A group of its own, so that what it started goes with it.
        command.process_group(0).stdin(Stdio::null());
        command.stdout(Stdio::piped()).stderr(Stdio::piped());
        Self(command)
    }

    pub fn args(mut self, args: impl IntoIterator<Item = impl AsRef<OsStr>>) -> Self {
        self.0.args(args);
        self
    }

    pub fn env(mut self, name: &str, value: impl Into<OsString>) -> Self {
        self.0.env(name, value.into());
        self
    }

    /// Runs it without some of the variables this process has.
    pub fn without(mut self, names: &[&str]) -> Self {
        for name in names {
            self.0.env_remove(name);
        }
        self
    }

    /// Runs it, and kills it with all it started once `most` has passed.
    pub fn runs(mut self, most: Duration) -> io::Result<Ended> {
        let until = Instant::now() + most;
        let mut child = self.0.spawn()?;
        let group = nix::unistd::Pid::from_raw(child.id().cast_signed());
        let (told, tells) = channel();
        let pipes: [Option<Box<dyn Read + Send>>; 2] = [
            child.stdout.take().map(|one| Box::new(one) as _),
            child.stderr.take().map(|one| Box::new(one) as _),
        ];
        for (at, pipe) in pipes.into_iter().enumerate() {
            let told = told.clone();
            std::thread::spawn(move || {
                let mut said = Vec::new();
                let _ = pipe.map(|mut pipe| pipe.read_to_end(&mut said));
                let _ = told.send((at, said));
            });
        }
        drop(told);
        let mut held = [Vec::new(), Vec::new()];
        let left = || until.saturating_duration_since(Instant::now());
        let ended = loop {
            match tells.recv_timeout(left()) {
                Ok((at, said)) => held[at] = said,
                Err(RecvTimeoutError::Timeout) => break None,
                Err(RecvTimeoutError::Disconnected) => match child.try_wait()? {
                    Some(ended) => break Some(ended),
                    None if left().is_zero() => break None,
                    None => std::thread::sleep(ASKED),
                },
            }
        };
        let Some(ended) = ended else {
            let _ = nix::sys::signal::killpg(group, nix::sys::signal::Signal::SIGKILL);
            let _ = child.wait();
            let why = format!("it took more than {} seconds", most.as_secs());
            return Err(io::Error::new(ErrorKind::TimedOut, why));
        };
        let [output, errors] = held;
        Ok(if ended.success() {
            Ended::Done(output, errors)
        } else {
            Ended::Failed(output, errors)
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sh(said: &str) -> Program {
        Program::new("/bin/sh").args(["-c", said])
    }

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
    }
}
