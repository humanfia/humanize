//! Kills whoever is in a process group, for good.

use std::sync::{Mutex, PoisonError};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

/// How long a group is killed again, until there is nobody in it.
const KILLING: Duration = Duration::from_secs(5);
/// How long after it was killed it is killed again.
const BETWEEN: Duration = Duration::from_millis(5);

/// The threads that kill a group again.
static AGAIN: Mutex<Vec<JoinHandle<()>>> = Mutex::new(Vec::new());

/// Kills the process group `group`, without waiting for it to end. False where there is nobody
/// in it to kill, or it is no group of its own.
///
/// Linux lets nobody come to a group as it is signaled. macOS looks up who is in one before it
/// signals each of them, and says nothing to one that another of them was just starting. There it
/// is killed again until there is nobody in it, by a thread of its own, since who asks may hold a
/// lock or be a runtime's thread; [`finish`] waits for that. The number is no other group's by
/// then: it stays taken while there is anybody in the group, and macOS gives all the others out
/// before it gives one again.
pub(crate) fn kill_group(group: i32) -> bool {
    let there = killed(group);
    if there && !cfg!(target_os = "linux") {
        let mut again = AGAIN.lock().unwrap_or_else(PoisonError::into_inner);
        again.retain(|one| !one.is_finished());
        let kills = move || kills_all(|| killed(group));
        match std::thread::Builder::new()
            .name("killing".into())
            .spawn(kills)
        {
            Ok(one) => again.push(one),
            Err(_) => {
                drop(again);
                kills();
            }
        }
    }
    there
}

/// Waits until every group killed here has nobody left in it: before this process ends, which
/// would leave what was started meanwhile. No longer than a group is killed for.
pub fn finish() {
    let again = std::mem::take(&mut *AGAIN.lock().unwrap_or_else(PoisonError::into_inner));
    for one in again {
        let _ = one.join();
    }
}

/// Kills a group once, and says whether there was anybody in it to kill. One that ended and that
/// nobody has reaped is there on Linux, and not on macOS.
fn killed(group: i32) -> bool {
    // 0 and 1 would be this process's own group, and everybody.
    // SAFETY: killpg takes no pointers.
    group > 1 && unsafe { libc::killpg(group, libc::SIGKILL) } == 0
}

/// Calls `kills` until it says that nobody was there, waiting in between.
fn kills_all(kills: impl Fn() -> bool) {
    let until = Instant::now() + KILLING;
    loop {
        std::thread::sleep(BETWEEN);
        if !kills() {
            return;
        }
        if Instant::now() > until {
            return tracing::warn!("something of a group that was killed goes on");
        }
    }
}

#[cfg(test)]
mod tests {
    use std::cell::Cell;
    use std::os::unix::process::CommandExt as _;
    use std::process::Command;

    use super::*;

    #[test]
    fn a_group_is_killed_until_there_is_nobody_in_it_and_not_forever() {
        for comes in [0, 1, 7] {
            let times = Cell::new(0);
            kills_all(|| {
                times.set(times.get() + 1);
                times.get() <= comes
            });
            assert_eq!(times.get(), comes + 1);
        }
        let began = Instant::now();
        kills_all(|| true);
        assert!(began.elapsed() < KILLING * 2);
    }

    #[test]
    fn no_group_of_its_own_is_not_killed() {
        for group in [i32::MIN, -1, 0, 1] {
            assert!(!kill_group(group), "{group}");
        }
    }

    /// Waited for in vain, one that ended and is not reaped would keep whoever ends for long.
    #[test]
    fn one_that_nobody_reaps_is_not_waited_for() {
        let mut child = Command::new("sleep")
            .arg("60")
            .process_group(0)
            .spawn()
            .unwrap();
        let began = Instant::now();
        assert!(kill_group(child.id() as i32));
        finish();
        assert!(began.elapsed() < KILLING / 2, "{:?}", began.elapsed());
        assert!(!child.wait().unwrap().success());
        assert!(!kill_group(child.id() as i32));
    }
}
