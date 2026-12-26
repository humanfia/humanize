//! The calls being carried out, whoever asked for them and whether or not they still wait.

use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use tokio::sync::watch;

use crate::session::lock;

/// How many calls are being carried out, and when the last of them was over.
pub struct Going(Arc<Count>);

struct Count {
    calls: watch::Sender<usize>,
    since: Mutex<Instant>,
}

/// One call being carried out, for as long as this is held.
pub struct Held(Arc<Count>);

impl Default for Going {
    fn default() -> Self {
        Self(Arc::new(Count {
            calls: watch::Sender::new(0),
            since: Mutex::new(Instant::now()),
        }))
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
        none.then(|| lock(&self.0.since).elapsed())
    }

    /// Waits until none is.
    pub async fn ended(&self) {
        let mut calls = self.0.calls.subscribe();
        let _ = calls.wait_for(|count| *count == 0).await;
    }
}

impl Drop for Held {
    fn drop(&mut self) {
        *lock(&self.0.since) = Instant::now();
        self.0.calls.send_modify(|count| *count -= 1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn it_is_over_since_the_last_of_them_was() {
        let going = Going::default();
        std::thread::sleep(Duration::from_millis(50));
        let (one, other) = (going.hold(), going.hold());
        drop(one);
        assert_eq!(going.over(), None);
        let waits = Duration::from_millis(20);
        assert!(tokio::time::timeout(waits, going.ended()).await.is_err());
        drop(other);
        going.ended().await;
        assert!(going.over().unwrap() < Duration::from_millis(50));
    }
}
