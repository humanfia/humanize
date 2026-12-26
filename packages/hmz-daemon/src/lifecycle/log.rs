//! What the daemon writes to its log without waiting for it.
//!
//! A line is kept for a thread to write; where there is no room for it, it is dropped, and how
//! many were is written. Refused connections are written at most a line a second, however many
//! there are.

use std::collections::VecDeque;
use std::fmt::Display;
use std::fs::OpenOptions;
use std::io::Write;
use std::os::unix::fs::OpenOptionsExt;
use std::path::Path;
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

use crate::api::{DaemonApp, Part};
use crate::session::lock;
use crate::store::secrets::utc_stamp;

/// Writes a line to this process's log, its standard error, from wherever something went wrong
/// that whoever asked is not told of. One that cannot be written, as on a full disk, is lost:
/// nothing that serves may fail for its log, as `eprintln!` has it.
pub fn logs(said: impl Display) {
    let _ = std::io::stderr().write_all(format!("hmz-daemon: {said}\n").as_bytes());
}

/// Puts text at the end of a log file, made where there is none. What cannot be written is lost.
pub fn adds(log: &Path, said: &[u8]) {
    let mut open = OpenOptions::new();
    let open = open.append(true).create(true).mode(0o600).open(log);
    let _ = open.and_then(|mut log| log.write_all(said));
}

/// How many lines wait to be written, the latest.
const WAITING: usize = 1024;
/// How often a line about refused connections is written.
const REFUSALS: Duration = Duration::from_secs(1);
/// How long the daemon waits, as it goes, for the last lines to be written.
const LAST: Duration = Duration::from_secs(1);

#[derive(Default)]
struct Kept {
    lines: VecDeque<String>,
    dropped: u64,
    refused: u64,
    why: String,
    /// Whether another user's connection was ever closed.
    strangers: bool,
    /// When refusals were last written.
    said: Option<Instant>,
    /// Nothing more is taken: what is here is the last.
    closing: bool,
    over: bool,
}

/// The daemon's log.
pub struct Log(Arc<(Mutex<Kept>, Condvar)>);

impl Part for Log {
    fn new(_app: &DaemonApp) -> Self {
        Self::to(std::io::stderr())
    }
}

impl Log {
    pub(crate) fn to(mut out: impl Write + Send + 'static) -> Self {
        let held = Arc::new((Mutex::new(Kept::default()), Condvar::new()));
        let mine = held.clone();
        let writes = move || writes(&mine, &mut out);
        // With no thread to be had nothing is written, and the daemon serves all the same.
        let started = std::thread::Builder::new().name("log".into()).spawn(writes);
        if started.is_err() {
            let mut kept = lock(&held.0);
            (kept.closing, kept.over) = (true, true);
        }
        Self(held)
    }

    /// Has a line written.
    pub fn says(&self, line: impl Into<String>) {
        let mut kept = lock(&self.0.0);
        if kept.closing {
            return;
        }
        if kept.lines.len() == WAITING {
            kept.lines.pop_front();
            kept.dropped += 1;
        }
        kept.lines.push_back(line.into());
        self.0.1.notify_all();
    }

    /// Has it written that another user's connection was closed: of the first alone, so that
    /// whoever goes on connecting does not fill the log.
    pub fn turns_away(&self) {
        if !std::mem::replace(&mut lock(&self.0.0).strangers, true) {
            self.says("closed a connection from another user");
        }
    }

    /// Counts a connection of an untrusted carrier refused, and why.
    pub fn refuses(&self, why: impl Into<String>) {
        let mut kept = lock(&self.0.0);
        if kept.closing {
            return;
        }
        kept.refused += 1;
        kept.why = why.into();
        self.0.1.notify_all();
    }

    /// Writes what it has left, waiting a moment for that, and takes nothing more.
    pub fn closes(&self) {
        let mut kept = lock(&self.0.0);
        kept.closing = true;
        self.0.1.notify_all();
        let waits = self.0.1.wait_timeout_while(kept, LAST, |kept| !kept.over);
        drop(waits);
    }
}

fn writes((held, told): &(Mutex<Kept>, Condvar), out: &mut impl Write) {
    let mut kept = lock(held);
    loop {
        let due = kept.said.map(|at| REFUSALS.saturating_sub(at.elapsed()));
        let due = due.filter(|due| !due.is_zero() && !kept.closing);
        let mut text = String::new();
        let mut line = |said: &str| {
            text += &format!("{} hmz-daemon: {}\n", utc_stamp(), said.replace('\n', " "));
        };
        if kept.dropped > 0 {
            line(&format!(
                "{} lines were not logged, its writing too slow for them",
                std::mem::take(&mut kept.dropped)
            ));
        }
        for one in std::mem::take(&mut kept.lines) {
            line(&one);
        }
        let refused = kept.refused;
        if refused > 0 && due.is_none() {
            kept.refused = 0;
            line(&match refused {
                1 => format!("a client of an untrusted carrier was refused: {}", kept.why),
                many => format!(
                    "{many} clients of untrusted carriers were refused, the last: {}",
                    kept.why
                ),
            });
        }
        let closing = kept.closing;
        if !text.is_empty() {
            drop(kept);
            let _ = out.write_all(text.as_bytes());
            let _ = out.flush();
            kept = lock(held);
            if refused > 0 && due.is_none() {
                kept.said = Some(Instant::now());
            }
            if !closing {
                continue;
            }
        }
        if closing {
            kept.over = true;
            return told.notify_all();
        }
        let nobody = |poisoned: std::sync::PoisonError<_>| poisoned.into_inner();
        kept = match due.filter(|_| refused > 0) {
            Some(due) => {
                let waited = told.wait_timeout(kept, due);
                waited.unwrap_or_else(std::sync::PoisonError::into_inner).0
            }
            None => told.wait(kept).unwrap_or_else(nobody),
        };
    }
}

#[cfg(test)]
mod tests {
    use std::sync::mpsc;

    use super::*;

    /// A log whose every write waits until it is let go on.
    struct Slow(mpsc::Receiver<()>, Arc<Mutex<String>>);

    impl Write for Slow {
        fn write(&mut self, some: &[u8]) -> std::io::Result<usize> {
            let _ = self.0.recv();
            *lock(&self.1) += &String::from_utf8_lossy(some);
            Ok(some.len())
        }
        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }

    fn slow() -> (Log, mpsc::Sender<()>, Arc<Mutex<String>>) {
        let (goes_on, waits) = mpsc::channel();
        let written = Arc::new(Mutex::new(String::new()));
        (Log::to(Slow(waits, written.clone())), goes_on, written)
    }

    /// Whoever goes on connecting as another user does not fill the log.
    #[test]
    fn that_another_user_was_turned_away_is_written_once() {
        let (log, goes_on, written) = slow();
        drop(goes_on);
        for _ in 0..3 {
            log.turns_away();
        }
        log.closes();
        let written = lock(&written).clone();
        assert_eq!(written.lines().count(), 1, "{written}");
        assert!(written.ends_with(" hmz-daemon: closed a connection from another user\n"));
    }

    /// asyncapi.yaml, server `ingress`: whoever logs never waits on the log, and how many lines
    /// it was too slow to take is written.
    #[test]
    fn a_slow_log_holds_nobody_up() {
        let (log, goes_on, written) = slow();
        log.says("first");
        while !lock(&log.0.0).lines.is_empty() {
            std::thread::yield_now();
        }
        let began = Instant::now();
        for one in 0..WAITING + 3 {
            log.says(format!("line {one}."));
        }
        assert!(began.elapsed() < Duration::from_secs(1));
        drop(goes_on);
        log.closes();
        let written = lock(&written);
        assert!(written.contains("3 lines were not logged, its writing too slow for them"));
        assert!(!written.contains("line 2.") && written.contains("line 3."));
        assert!(written.contains(&format!("line {}.", WAITING + 2)));
        assert!(written.lines().all(|one| one.contains("Z hmz-daemon: ")));
    }

    /// asyncapi.yaml, server `ingress`: refusals are at most a line a second, with how many since
    /// the last line and why the last was.
    #[test]
    fn refusals_are_a_line_a_second() {
        let (log, goes_on, written) = slow();
        drop(goes_on);
        let began = Instant::now();
        let mut count = 0;
        while began.elapsed() < Duration::from_millis(1500) {
            count += 1;
            log.refuses(format!("number {count}"));
            std::thread::sleep(Duration::from_millis(1));
        }
        log.closes();
        let written = lock(&written);
        let lines = written.lines().count();
        assert!((2..=4).contains(&lines), "{written}");
        assert!(written.ends_with(&format!("number {count}\n")), "{written}");
        let said = written.lines().map(|one| {
            let words: Vec<_> = one.split(' ').collect();
            words[2].parse().unwrap_or(1)
        });
        assert_eq!(said.sum::<i32>(), count);
    }
}
