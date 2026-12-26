use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};

use async_trait::async_trait;
use futures_util::FutureExt;
use serde_json::json;
use tokio_util::sync::CancellationToken;

use super::super::{By, Host, members};
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::run::{ChatSpec, Chatting, EpicSpec, Outworlder, Person, Running, Runs};
use crate::session::lock;

/// Admits no epic, and holds what gives up the one asked for last.
#[derive(Default)]
struct Undecided(Mutex<Option<CancellationToken>>);

#[async_trait]
impl Runs for Undecided {
    fn chat(&self, _: ChatSpec, _: Arc<dyn Person>) -> Result<Arc<dyn Chatting>, Failure> {
        unreachable!("no chat is started")
    }

    async fn epic(
        &self,
        spec: EpicSpec,
        _: Arc<dyn Outworlder>,
    ) -> Result<Arc<dyn Running>, Failure> {
        *lock(&self.0) = Some(spec.left);
        std::future::pending().await
    }
}

/// openrpc.json, `epic.start`: a host takes no start from a frontend let go of meanwhile. Whichever
/// comes first as it goes, its start is refused or given up. Nothing holds the two in a set order,
/// so they meet often, one or the other a little later each time.
#[tokio::test]
async fn a_start_is_refused_or_given_up_of_a_frontend_that_goes() {
    let root = tempfile::tempdir().unwrap();
    let runs = Arc::new(Undecided::default());
    let host = Host::new(Places::under(root.path()), "/work", "", runs.clone());
    let here = tokio::runtime::Handle::current();
    for at in 0..5_000 {
        let client = host.attach("", "cli", Arc::new(|_| ()), false, None);
        let client = client.unwrap();
        let id = *lock(&host.state).frontends.keys().next().unwrap();
        let by = By {
            id,
            client: client.clone(),
            name: String::new(),
        };
        let there = AtomicUsize::new(0);
        // Both wait awake, for neither to be late by being woken.
        let meets = |late: usize| {
            there.fetch_add(1, Ordering::SeqCst);
            while there.load(Ordering::SeqCst) < 2 {
                std::hint::spin_loop();
            }
            (0..late).for_each(|_| std::hint::spin_loop());
        };
        let late = at % 100;
        let said = members(json!({"flow": "a-flow", "attempt": "a"}));
        let mut start = Box::pin(host.start(&by, said));
        let said = std::thread::scope(|scope| {
            scope.spawn(|| {
                let _here = here.enter();
                meets(99 - late);
                host.detach(&client);
            });
            meets(late);
            start.as_mut().now_or_never()
        });
        match said {
            Some(said) => {
                assert_eq!(said.unwrap_err().why, "this frontend is not attached");
            }
            None => {
                let left = lock(&runs.0).take().unwrap();
                assert!(left.is_cancelled(), "start {at} goes on with nobody there");
            }
        }
    }
}
