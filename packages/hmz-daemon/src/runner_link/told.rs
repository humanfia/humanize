//! What a frontend is told, sent up the link, and how much of it may wait there.

use std::collections::VecDeque;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, OnceLock};

use crate::wire::Peer;
use serde_json::{Value, json};

use crate::host::{Heard, Host};
use crate::session::lock;

/// How much may wait on the link for one frontend before it is too far behind.
const BEHIND: u64 = 64 << 20;

/// What of one frontend's is on its way: up to which byte of the link each message is, and how
/// many of those bytes are its own.
#[derive(Default)]
struct Outgoing {
    sent: VecDeque<(u64, u64)>,
    waiting: u64,
}

impl Outgoing {
    /// Counts a message sent just now, the link having been given bytes from `before` up to
    /// `queued`, and written `written` of all: whether the frontend is too far behind.
    fn sends(&mut self, before: u64, queued: u64, written: u64) -> bool {
        let size = queued - before;
        self.sent.push_back((queued, size));
        self.waiting += size;
        while let Some((_, size)) = self.sent.pop_front_if(|one| one.0 <= written) {
            self.waiting -= size;
        }
        self.waiting > BEHIND
    }
}

/// What a host tells the frontend of a tag with, and where the client id it is given is put. One
/// told more than the link takes is let go of, once it has a client id: of what it is told as it
/// attaches, by the first message after.
pub fn told(link: &Peer, host: &Arc<Host>, tag: &str) -> (Heard, Arc<OnceLock<String>>) {
    let client: Arc<OnceLock<String>> = Arc::default();
    let (link, tag, named) = (link.clone(), tag.to_owned(), client.clone());
    let (host, outgoing) = (Arc::downgrade(host), Mutex::new(Outgoing::default()));
    let let_go = AtomicBool::new(false);
    let heard = move |message: Value| {
        let before = link.traffic().0;
        let _ = link.notify("told", json!({"tag": tag, "message": message}));
        let (queued, written) = link.traffic();
        if lock(&outgoing).sends(before, queued, written)
            && let Some((host, client)) = host.upgrade().zip(named.get().cloned())
            && !let_go.swap(true, Ordering::Relaxed)
        {
            // Apart, since the host tells this under its lock.
            tokio::spawn(async move { host.falls_behind(&client) });
        }
    };
    (Arc::new(heard), client)
}

#[cfg(test)]
mod tests {
    use crate::wire::{Call, PeerConfig, Serve};
    use proptest::prelude::*;

    use super::*;
    use crate::host::tests::idle;

    struct Nothing;

    impl Serve for Nothing {
        fn serve(&self, _: Call) {}
    }

    /// REQ-DAEMON-020: one that fell behind while it was told what it missed is let go of too.
    #[tokio::test]
    async fn req_daemon_020_one_behind_as_it_attaches_is_let_go_of() {
        let held = idle();
        let (near, _far) = tokio::io::duplex(1024);
        let (from, to) = tokio::io::split(near);
        let link = Peer::new(from, to, PeerConfig::SESSION, Arc::new(Nothing));
        let (heard, client) = told(&link, &held.host, "t1");
        for _ in 0..65 {
            heard(json!({"type": "printed", "text": "x".repeat(1 << 20)}));
        }
        let attached = held.host.attach("one", "cli", heard.clone(), false, None);
        client.set(attached.unwrap()).unwrap();
        assert_eq!(held.host.status()["attached"], json!(1));
        heard(json!({"type": "printed", "text": ""}));
        for _ in 0..100 {
            tokio::task::yield_now().await;
        }
        assert_eq!(held.host.status()["attached"], json!(0));
    }

    proptest! {
        /// However much others are sent between, one is behind for as long as more than its bound
        /// of its own waits.
        #[test]
        fn only_what_waits_of_its_own_counts(
            steps in proptest::collection::vec((0_u64..20, 0_u64..40, 0_u64..60), 1..60),
        ) {
            let unit = 1 << 20;
            let (mut queued, mut written) = (0, 0);
            let mut own: Vec<(u64, u64)> = Vec::new();
            let mut outgoing = Outgoing::default();
            for (others, size, takes) in steps {
                queued += others * unit;
                written = queued.min(written + takes * unit);
                let before = queued;
                queued += size * unit;
                own.push((queued, size * unit));
                let waits: u64 = own.iter().filter(|one| one.0 > written).map(|one| one.1).sum();
                let behind = outgoing.sends(before, queued, written);
                prop_assert_eq!(outgoing.waiting, waits);
                prop_assert_eq!(behind, waits > BEHIND);
            }
        }
    }
}
