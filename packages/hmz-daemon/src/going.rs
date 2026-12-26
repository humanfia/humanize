//! The calls being carried out, whoever asked for them and whether or not they still wait.

use std::sync::{Arc, Mutex};
use std::time::Duration;

use tokio::sync::watch;
use tokio::time::Instant;
use tokio_util::sync::CancellationToken;

use crate::api::{DaemonApp, Part};
use crate::session::lock;

/// How many calls are being carried out, and when the last of them was over.
#[derive(Default)]
pub struct Going(Arc<Count>);

#[derive(Default)]
struct Count {
    calls: watch::Sender<usize>,
    stopping: CancellationToken,
    over: Mutex<Option<Instant>>,
}

/// One call being carried out, for as long as this is held.
pub struct Held(Arc<Count>);

impl Part for Going {
    fn new(_app: &DaemonApp) -> Self {
        Self::default()
    }
}

impl Going {
    pub fn hold(&self) -> Held {
        self.0.calls.send_modify(|count| *count += 1);
        Held(self.0.clone())
    }

    /// For how long none has been, or None while one is.
    pub fn over(&self) -> Option<Duration> {
        let none = *self.0.calls.borrow() == 0;
        let since = *lock(&self.0.over);
        none.then(|| since.map_or(Duration::MAX, |since| since.elapsed()))
    }

    /// Fires once the daemon stops: for what is carried out to its end whoever gave its call up.
    pub fn stopping(&self) -> CancellationToken {
        self.0.stopping.clone()
    }

    pub fn stops(&self) {
        self.0.stopping.cancel();
    }

    /// Waits until none is.
    pub async fn ended(&self) {
        let mut calls = self.0.calls.subscribe();
        let _ = calls.wait_for(|count| *count == 0).await;
    }
}

impl Drop for Held {
    fn drop(&mut self) {
        *lock(&self.0.over) = Some(Instant::now());
        self.0.calls.send_modify(|count| *count -= 1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test(start_paused = true)]
    async fn it_is_over_since_the_last_of_them_was() {
        let going = Going::default();
        assert_eq!(going.over(), Some(Duration::MAX));
        let (one, other) = (going.hold(), going.hold());
        drop(one);
        assert_eq!(going.over(), None);
        let second = Duration::from_secs(1);
        assert!(tokio::time::timeout(second, going.ended()).await.is_err());
        drop(other);
        going.ended().await;
        tokio::time::advance(second).await;
        assert_eq!(going.over(), Some(second));
    }
}
