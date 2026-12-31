//! Which processes on this machine a runner had others start for it: the workers of its flows, by
//! the coganchor controller, and the CLIs of its turns, by their drivers. None is of its process
//! group, and whoever settles what it left waits for them (REQ-DAEMON-026).
//!
//! They are noted, a line each, in the file whose lock says that the runner runs: that is there for
//! whichever daemon settles it, and is held for as long as anybody may note anything in it.

use std::fs::File;
use std::io::{self, Read, Seek, Write};
use std::sync::{Mutex, OnceLock};

use super::processes::{Machine, Running, Table as _};
use crate::session::lock;

static NOTED: OnceLock<Mutex<File>> = OnceLock::new();

/// Has all that is started for this process noted in a file, which stays open as long as this
/// process lasts, in place of what a process before it noted there.
pub fn goes_in(mut file: File) -> io::Result<()> {
    let emptied = file.set_len(0).and_then(|()| file.rewind());
    let _ = NOTED.set(Mutex::new(file));
    emptied
}

/// Notes one. One that cannot be is not waited for.
pub(super) fn notes(one: &Running) {
    if let Some(file) = NOTED.get() {
        let line = format!("{} {}\n", one.pid, one.started);
        let _ = lock(file).write_all(line.as_bytes());
    }
}

/// Those noted in a file that are there yet.
pub struct Noted(Vec<Running>);

impl Noted {
    pub fn read(mut file: &File) -> io::Result<Self> {
        let mut said = String::new();
        file.rewind()?;
        file.read_to_string(&mut said)?;
        let read = |line: &str| {
            let (pid, started) = line.split_once(' ')?;
            Some(Running {
                pid: pid.parse().ok()?,
                ppid: 0,
                started: started.parse().ok()?,
            })
        };
        Ok(Self(said.lines().filter_map(read).collect()))
    }

    /// How many are there still.
    pub fn left(&mut self) -> usize {
        let mut machine = Machine::default();
        let mut is_there = |one: &Running| machine.about(one).is_some_and(|about| !about.ended);
        self.0.retain(|one| is_there(one));
        self.0.len()
    }
}

#[cfg(test)]
mod tests {
    use std::process::Command;

    use super::*;

    /// REQ-DAEMON-026: one is told by its number and its start, and is not there once it ended,
    /// waited for or not. What is no line of one says nothing.
    #[test]
    fn one_is_there_until_it_ended() {
        let mut sleeps = Command::new("sleep").arg("30").spawn().unwrap();
        let one = Machine::default().one(sleeps.id() as i32).unwrap();
        let mut file = tempfile::tempfile().unwrap();
        let (pid, started) = (one.pid, one.started);
        write!(file, "{pid} {started}\n{pid} {}\nno\n{pid} ", started + 1).unwrap();
        let mut noted = Noted::read(&file).unwrap();
        assert_eq!(noted.left(), 1);
        sleeps.kill().unwrap();
        while noted.left() > 0 {
            std::thread::sleep(std::time::Duration::from_millis(5));
        }
        sleeps.wait().unwrap();
        assert_eq!(Noted::read(&file).unwrap().left(), 0);
    }
}
