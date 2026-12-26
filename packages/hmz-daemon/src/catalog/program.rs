//! A program run to its end, within a time and with everything it says read.

use std::io::{self, Read};
use std::os::unix::process::CommandExt;
use std::process::{Child, Command, Stdio};
use std::sync::mpsc::{Receiver, channel};
use std::sync::{Arc, Mutex};
use std::thread::{sleep, spawn};
use std::time::{Duration, Instant};

use crate::session::lock;

/// How long what is left to be read of one that ended is waited for: what it leaves behind, as ssh
/// does the connection it shares, may hold its output open for good.
const LEFT: Duration = Duration::from_secs(2);

/// What one that ended said.
pub struct Ran {
    pub out: String,
    pub err: String,
    /// Whether it ended well, or None for one ended for taking too long.
    pub well: Option<bool>,
}

/// Runs a program that reads nothing. One that takes longer than `patience` is ended with every
/// program it started.
pub fn run(command: &mut Command, patience: Duration) -> io::Result<Ran> {
    let mut child = command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .process_group(0)
        .spawn()?;
    let (out, err) = (drained(child.stdout.take()), drained(child.stderr.take()));
    let well = waited(&mut child, patience);
    let until = Instant::now() + LEFT;
    Ok(Ran {
        out: out.said(until),
        err: err.said(until),
        well,
    })
}

/// What is read of a program as it says it.
struct Drained {
    held: Arc<Mutex<Vec<u8>>>,
    /// Closed once there is no more.
    ended: Receiver<()>,
}

fn drained(from: Option<impl Read + Send + 'static>) -> Drained {
    let held = Arc::new(Mutex::new(Vec::new()));
    let (ends, ended) = channel::<()>();
    let into = held.clone();
    spawn(move || {
        let _ends = ends;
        let mut some = [0; 8192];
        let Some(mut from) = from else { return };
        loop {
            match from.read(&mut some) {
                Ok(count) if count > 0 => lock(&into).extend_from_slice(&some[..count]),
                Err(why) if why.kind() == io::ErrorKind::Interrupted => {}
                _ => return,
            }
        }
    });
    Drained { held, ended }
}

impl Drained {
    /// All of it, or what there is by `until`.
    fn said(self, until: Instant) -> String {
        let left = until.saturating_duration_since(Instant::now());
        let _ = self.ended.recv_timeout(left);
        String::from_utf8_lossy(&lock(&self.held)).into_owned()
    }
}

fn waited(child: &mut Child, patience: Duration) -> Option<bool> {
    let until = Instant::now() + patience;
    loop {
        match child.try_wait() {
            Ok(Some(status)) => return Some(status.success()),
            Ok(None) if Instant::now() < until => sleep(Duration::from_millis(5)),
            _ => break,
        }
    }
    // SAFETY: a plain system call on a group whose leader has not been waited for.
    unsafe { libc::killpg(child.id() as i32, libc::SIGKILL) };
    let _ = child.wait();
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn one_that_never_ends_is_ended_with_what_it_started() {
        let since = Instant::now();
        let mut command = Command::new("/bin/sh");
        command.args(["-c", "echo said; sleep 60 & sleep 60"]);
        let ran = run(&mut command, Duration::from_millis(200)).unwrap();
        assert_eq!((ran.well, ran.out.as_str()), (None, "said\n"));
        assert!(since.elapsed() < Duration::from_secs(30));
    }

    #[test]
    fn what_one_leaves_running_is_not_waited_for() {
        let since = Instant::now();
        let mut command = Command::new("/bin/sh");
        command.args(["-c", "sleep 40 & echo said; echo $! >&2"]);
        let ran = run(&mut command, Duration::from_secs(60)).unwrap();
        let left: i32 = ran.err.trim().parse().unwrap();
        // SAFETY: a plain system call, on what this test left running.
        unsafe { libc::kill(left, libc::SIGKILL) };
        assert_eq!((ran.well, ran.out.as_str()), (Some(true), "said\n"));
        assert!(since.elapsed() < Duration::from_secs(30));
    }
}
