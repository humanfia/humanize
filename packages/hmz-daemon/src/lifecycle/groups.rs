//! Process groups that are killed for good, with all that comes to them meanwhile.
//!
//! Linux lets nobody come to a group as it is signalled: a fork under way fails, or is of the
//! group before it is told. macOS looks up who is in one and signals each of them after, so that
//! whoever one of them was just starting is told nothing and goes on. A group there is told again
//! until there is nobody in it, those apart that ended and are not waited for.

use std::time::{Duration, Instant};

/// How long one is told again at most: who does not end of it by then waits for the system.
const MOST: Duration = Duration::from_secs(5);
/// How soon it is told again, at first and at last.
const SOON: Duration = Duration::from_millis(1);
const LATE: Duration = Duration::from_millis(50);

/// Kills a group whose leader this process started and has not waited for, by which its number is
/// nobody else's.
pub fn kills(group: i32) {
    for pause in Killing::new(|| tells(group), || false) {
        std::thread::sleep(pause);
    }
}

/// The same, without holding up the thread it is called on.
pub async fn kills_soon(group: i32) {
    kills_left(group, || false).await;
}

/// Kills what is left of a group whose leader may be gone, by which its number may be another's
/// once nobody is in it: `is_anothers` says whether it is, and none is told then.
pub async fn kills_left(group: i32, is_anothers: impl Fn() -> bool) {
    for pause in Killing::new(|| tells(group), is_anothers) {
        tokio::time::sleep(pause).await;
    }
}

/// Kills by `tells`, which answers whether there was anybody to tell, for as long as there is and
/// it `is_anothers` not. On Linux as well: it may tell several groups, and whoever goes from one to
/// another meanwhile is told nothing.
pub fn kills_by(tells: impl FnMut() -> bool, is_anothers: impl Fn() -> bool) {
    let mut killing = Killing::new(tells, is_anothers);
    killing.is_whole = false;
    for pause in killing {
        std::thread::sleep(pause);
    }
}

/// Whether a number is that of one group: to `killpg`, 0 is the group of whoever calls it, and 1
/// may be everybody this user can signal.
pub fn is_one(group: i32) -> bool {
    group > 1
}

/// Kills those who are in a group now, and answers whether there was anybody. macOS refuses to
/// signal one of which all have ended. A number that is not that of one group is told nothing.
pub fn tells(group: i32) -> bool {
    // SAFETY: a plain system call.
    is_one(group) && unsafe { libc::killpg(group, libc::SIGKILL) } == 0
}

/// Tells a group each time it is asked for the next pause, after which there is more to tell.
struct Killing<T, A> {
    tells: T,
    is_anothers: A,
    pause: Option<Duration>,
    until: Instant,
    /// Whether all of it are told by the first.
    is_whole: bool,
}

impl<T: FnMut() -> bool, A: Fn() -> bool> Killing<T, A> {
    fn new(tells: T, is_anothers: A) -> Self {
        Self {
            tells,
            is_anothers,
            pause: None,
            until: Instant::now() + MOST,
            is_whole: cfg!(target_os = "linux"),
        }
    }
}

impl<T: FnMut() -> bool, A: Fn() -> bool> Iterator for Killing<T, A> {
    type Item = Duration;

    fn next(&mut self) -> Option<Duration> {
        // The first is told whatever number it has: whoever asks for that knows whose it is.
        if self.pause.is_some() && (self.is_anothers)() {
            return None;
        }
        if !(self.tells)() || self.is_whole || Instant::now() >= self.until {
            return None;
        }
        let pause = self.pause.map_or(SOON, |last| (last * 2).min(LATE));
        self.pause = Some(pause);
        self.pause
    }
}

/// Who of a group has not ended, by what the system says of each.
#[cfg(test)]
pub fn those_left(group: i32) -> Vec<String> {
    let said = std::process::Command::new("ps")
        .args(["-axo", "pgid=,pid=,ppid=,stat="])
        .output();
    let said = String::from_utf8_lossy(&said.unwrap().stdout).into_owned();
    let its = said.lines().filter(|one| {
        let mut one = one.split_whitespace();
        let is_its = one.next() == Some(&group.to_string());
        is_its && !one.nth(2).is_some_and(|how| how.starts_with('Z'))
    });
    its.map(str::to_owned).collect()
}

#[cfg(test)]
mod tests {
    use std::cell::Cell;
    use std::io::{BufRead, BufReader, Read};
    use std::process::{Command, Stdio};

    use super::*;

    /// REQ-DAEMON-026: who comes to a group as it is killed is killed after, however many come so
    /// one after another; and what is told is never another's group.
    #[test]
    fn who_comes_to_a_group_as_it_is_killed_is_killed_too() {
        // How many times somebody is there, at which the number is another's, whether each is told
        // whoever comes, and how often it is told then.
        for (comes, anothers, is_whole, told) in [
            (0, 100, false, 1),
            (1, 100, false, 2),
            (7, 100, false, 8),
            (7, 3, false, 3),
            (7, 0, false, 1),
            (7, 100, true, 1),
        ] {
            let times = Cell::new(0);
            let tells = || {
                times.set(times.get() + 1);
                times.get() <= comes
            };
            let mut killing = Killing::new(tells, || times.get() >= anothers);
            killing.is_whole = is_whole;
            let pauses: Vec<_> = killing.collect();
            assert_eq!(times.get(), told, "{comes} {anothers} {is_whole}");
            // One after each that found somebody, for whom it is told again.
            let found = if is_whole { 0 } else { told.min(comes) };
            assert_eq!(pauses.len(), found, "{comes} {anothers} {is_whole}");
            assert!(pauses.iter().all(|one| (SOON..=LATE).contains(one)));
        }
    }

    /// REQ-DAEMON-026: a number that stands for more than one group is never told anything. Asked
    /// of the number alone: told by mistake, it would end whoever runs this.
    #[test]
    fn a_number_that_stands_for_more_than_a_group_is_none() {
        assert!(is_one(2));
        assert!(is_one(i32::MAX));
        for never in [1, 0, -1, -2, i32::MIN] {
            assert!(!is_one(never), "{never}");
        }
    }

    /// One that does not end is not told for good.
    #[test]
    fn a_group_that_does_not_end_is_let_be() {
        let mut killing = Killing::new(|| true, || false);
        killing.is_whole = false;
        assert!(killing.next().is_some());
        killing.until = Instant::now();
        assert_eq!(killing.next(), None);
    }

    /// REQ-DAEMON-016: nothing is left of a group of which one starts others as it is killed.
    #[test]
    fn a_group_that_goes_on_starting_others_is_killed_whole() {
        // So many at most that a machine bears them, if nothing ever ends them.
        const BREEDS: &str = "
import os, signal
os.setpgid(0, 0)
print(flush=True)
for _ in range(400):
    if not os.fork():
        break
while True:
    signal.pause()
";
        for round in 0..10 {
            let mut leader = Command::new("python3")
                .args(["-c", BREEDS])
                .stdout(Stdio::piped())
                .spawn()
                .unwrap();
            let group = leader.id() as i32;
            let mut says = BufReader::new(leader.stdout.take().unwrap());
            says.read_line(&mut String::new()).unwrap();
            std::thread::sleep(Duration::from_millis(round));
            kills(group);
            // Each of them holds this open, so that its end is that of the last. One that was told
            // nothing never ends, and a machine with much to do may take a while to end the rest.
            let (tells, ended) = std::sync::mpsc::channel();
            std::thread::spawn(move || tells.send(says.read_to_end(&mut Vec::new())));
            let ended = ended.recv_timeout(Duration::from_secs(30));
            let left = those_left(group);
            leader.wait().unwrap();
            // Whoever was left has the number for as long as it goes on.
            while ended.is_err() && self::tells(group) {
                std::thread::sleep(Duration::from_millis(20));
            }
            assert!(ended.is_ok(), "left in round {round}: {left:?}");
        }
    }
}
