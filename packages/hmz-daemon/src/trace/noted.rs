//! Which processes on this machine a runner had others start for it: the workers of its flows, by
//! the coganchor controller, and the CLIs of its turns, by their drivers. None is of its process
//! group, and whoever settles what it left waits for them (REQ-DAEMON-026).
//!
//! They are noted, a line each, in the file whose lock says that the runner runs: that is there for
//! whichever daemon settles it, and is held for as long as anybody may note anything in it. A worker
//! is known by its number only once it runs, so that one is to be started is noted before.

use std::fs::File;
use std::io::{self, Read, Seek, Write};
use std::sync::{Mutex, OnceLock};
use std::time::SystemTime;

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
    writes(&format!("{} {}\n", one.pid, one.started));
}

fn writes(line: &str) {
    if let Some(file) = NOTED.get() {
        let _ = lock(file).write_all(line.as_bytes());
    }
}

/// What a line says before when a worker was to be started, and what one says once that is over. No
/// line of a process reads so, nor does one of an earlier release know either.
const STARTS: &str = "starts";
const STARTED: &str = "started";

/// That a worker is being started, until this is dropped: once it is noted, or came to nothing.
pub struct Starting(());

pub fn starts() -> Starting {
    let now = SystemTime::now().duration_since(SystemTime::UNIX_EPOCH);
    let now = now.map_or(0.0, |one| one.as_secs_f64());
    writes(&format!("{STARTS} {now}\n"));
    Starting(())
}

impl Drop for Starting {
    fn drop(&mut self) {
        writes(&format!("{STARTED}\n"));
    }
}

/// Those noted in a file that are there yet.
pub struct Noted {
    all: Vec<Running>,
    /// Since when, in epoch seconds, a worker was being started of which nothing more is noted.
    pub starting: Option<f64>,
}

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
        let (mut under_way, mut since) = (0_usize, 0.0);
        for line in said.lines() {
            let started = line
                .strip_prefix(STARTS)
                .and_then(|one| one.trim().parse().ok());
            if let Some(started) = started {
                since = if under_way == 0 { started } else { since };
                under_way += 1;
            } else if line == STARTED {
                under_way = under_way.saturating_sub(1);
            }
        }
        Ok(Self {
            all: said.lines().filter_map(read).collect(),
            starting: (under_way > 0).then_some(since),
        })
    }

    /// How many are there still.
    pub fn left(&mut self) -> usize {
        let mut machine = Machine::default();
        let mut is_there = |one: &Running| machine.about(one).is_some_and(|about| !about.ended);
        self.all.retain(|one| is_there(one));
        self.all.len()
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

    /// REQ-DAEMON-026: a worker that was being started is told of until that was over, by when the
    /// first of those that were still began.
    #[test]
    fn one_that_is_being_started_is_told_of_until_it_is_over() {
        for (said, since) in [
            ("", None),
            ("7 9\nstarts 5.5\n", Some(5.5)),
            ("starts 5.5\n7 9\nstarted\n", None),
            (
                "starts 1\nstarted\nstarts 5.5\nstarts 6\nstarted\n",
                Some(5.5),
            ),
            ("starts 5.5\nstarts 6\nstarted\nstarted\n", None),
            // Cut off as its runner was killed.
            ("starts 5.5\nstar", Some(5.5)),
            ("started\nstarts 6\n", Some(6.0)),
        ] {
            let mut file = tempfile::tempfile().unwrap();
            file.write_all(said.as_bytes()).unwrap();
            assert_eq!(Noted::read(&file).unwrap().starting, since, "{said:?}");
        }
    }
}
