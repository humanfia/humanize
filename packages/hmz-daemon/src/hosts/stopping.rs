//! A runner told to close, ended by force where it does not go by itself.

use std::time::Duration;

use tokio::time::Instant;

/// How long a runner is given to close before it is terminated, and then before it is killed.
const FORCING: Duration = Duration::from_secs(20);
const LOOKING: Duration = Duration::from_millis(200);

/// Ends a runner told to close, whether its link has closed or not: `gone` says whether it has
/// ended, and `signals` signals it and all it started.
pub(super) async fn forces(gone: impl Fn() -> bool, signals: impl Fn(i32)) {
    ends(&gone, FORCING).await;
    for how in [libc::SIGTERM, libc::SIGKILL] {
        if gone() {
            return;
        }
        signals(how);
        ends(&gone, FORCING).await;
    }
}

/// Waits for the runner to have ended, for so long at most.
async fn ends(gone: &impl Fn() -> bool, most: Duration) {
    let until = Instant::now() + most;
    while !gone() && Instant::now() < until {
        tokio::time::sleep(LOOKING).await;
    }
}

#[cfg(test)]
mod tests {
    use std::cell::RefCell;

    use super::*;

    /// What a runner is sent, and after how many seconds, where it ends after so many, or at such
    /// a signal.
    async fn forced(ends: Option<u64>, falls: Option<i32>) -> Vec<(i32, u64)> {
        let began = Instant::now();
        let sent = RefCell::new(Vec::new());
        let gone = || {
            ends.is_some_and(|after| began.elapsed() >= Duration::from_secs(after))
                || sent
                    .borrow()
                    .iter()
                    .any(|one: &(i32, u64)| Some(one.0) == falls)
        };
        let signals = |how| {
            let after = began.elapsed().as_secs_f64().round() as u64;
            sent.borrow_mut().push((how, after));
        };
        forces(gone, signals).await;
        sent.into_inner()
    }

    /// REQ-DAEMON-026: twenty seconds for a runner to close, then SIGTERM, and twenty more later
    /// SIGKILL.
    #[tokio::test(start_paused = true)]
    async fn req_daemon_026_a_runner_that_does_not_close_is_ended() {
        let (term, kill) = (libc::SIGTERM, libc::SIGKILL);
        assert_eq!(forced(Some(1), None).await, []);
        assert_eq!(forced(Some(19), None).await, []);
        assert_eq!(forced(None, Some(term)).await, [(term, 20)]);
        assert_eq!(forced(Some(30), None).await, [(term, 20)]);
        assert_eq!(forced(None, Some(kill)).await, [(term, 20), (kill, 40)]);
    }
}
