//! The order calls naming one subscription are carried out in: as they were sent.

use std::collections::HashMap;
use std::sync::Mutex;

use tokio::sync::oneshot;

use super::lock;

/// Of each `sub` a call of a session names, when the last one naming it is over.
#[derive(Default)]
pub struct Lanes(Mutex<HashMap<String, oneshot::Receiver<()>>>);

/// One call's place behind those sent before it. It is over once it is dropped, by
/// [`Lanes::leave`] for the last of a lane to take that with it.
pub struct Lane {
    sub: String,
    before: Option<oneshot::Receiver<()>>,
    over: oneshot::Sender<()>,
}

impl Lane {
    /// Waits until every call sent before this one is over. May be given up and waited for again.
    pub async fn comes(&mut self) {
        if let Some(before) = &mut self.before {
            let _ = before.await;
            self.before = None;
        }
    }
}

impl Lanes {
    /// Takes the next place of a lane, which the caller does in the order the calls came.
    pub fn enter(&self, sub: &str) -> Lane {
        let (over, next) = oneshot::channel();
        let before = lock(&self.0).insert(sub.to_owned(), next);
        Lane {
            sub: sub.to_owned(),
            before,
            over,
        }
    }

    pub fn leave(&self, lane: Lane) {
        // Closed under the lock, so that nobody enters between.
        let mut lanes = lock(&self.0);
        drop(lane.over);
        if let Some(next) = lanes.get_mut(&lane.sub)
            && next.try_recv() == Err(oneshot::error::TryRecvError::Closed)
        {
            lanes.remove(&lane.sub);
        }
    }
}

#[cfg(test)]
mod tests {
    use std::time::Duration;

    use super::*;

    /// asyncapi.yaml, JSON-RPC: calls naming one subscription go in the order sent, those of
    /// another beside them, and one given up as it waited lets nothing by.
    #[tokio::test(start_paused = true)]
    async fn a_lane_is_carried_out_in_order() {
        let lanes = Lanes::default();
        let (mut first, mut second) = (lanes.enter("s1"), lanes.enter("s1"));
        let mut third = lanes.enter("s1");
        let quick = Duration::from_millis(1);
        first.comes().await;
        lanes.enter("s2").comes().await;
        assert!(tokio::time::timeout(quick, second.comes()).await.is_err());
        lanes.leave(first);
        second.comes().await;
        assert!(tokio::time::timeout(quick, third.comes()).await.is_err());
        lanes.leave(second);
        third.comes().await;
        lanes.leave(third);
        assert!(!lock(&lanes.0).contains_key("s1"));
    }
}
