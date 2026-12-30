//! What a runner waits for as it goes: its runs, their workers and their drivers, and for how long.

use std::sync::Arc;
use std::time::Duration;

use crate::wire::{Call, Peer, PeerConfig, Serve};
use serde_json::json;
use tokio::time::{Instant, sleep};

use super::tests::{flow, held};
use crate::flow::Workers;
use crate::runner::lets_go;
use crate::runner_link::Carrier;

const fn secs(many: u64) -> Duration {
    Duration::from_secs(many)
}

/// REQ-DAEMON-028: a run that ends only a while after its worker, as one that closes what it made
/// first, is waited for, though every driver is gone before.
#[tokio::test(start_paused = true)]
async fn a_run_that_ends_after_its_worker_and_every_driver_is_waited_for() {
    let one = flow("attempt-1", false);
    let held = held("", [one.clone()]);
    let (client, _) = held.attach(None);
    held.starts(&client, "attempt-1").await;
    let workers = Workers::default();
    let worker = workers.hold().unwrap();
    let began = Instant::now();
    tokio::spawn(async move {
        sleep(secs(20)).await;
        drop(worker);
        sleep(secs(3)).await;
        one.ends.notify_one();
    });
    lets_go(&held.host, &workers, sleep(secs(1))).await;
    assert_eq!(began.elapsed().as_secs(), 23);
}

/// REQ-DAEMON-026: a chat, which has no worker, that waits for a driver that hangs has the driver
/// ended meanwhile, in time for the runner to go by itself.
#[tokio::test(start_paused = true)]
async fn a_chat_that_waits_for_a_driver_that_hangs_holds_nothing_up() {
    let one = flow("attempt-1", false);
    let held = held("", [one.clone()]);
    let (client, _) = held.attach(None);
    held.starts(&client, "attempt-1").await;
    let began = Instant::now();
    let drivers = async {
        assert_eq!(began.elapsed().as_secs(), 15);
        sleep(secs(20)).await;
        one.ends.notify_one();
    };
    lets_go(&held.host, &Workers::default(), drivers).await;
    assert_eq!(began.elapsed().as_secs(), 35);
}

/// REQ-DAEMON-026, REQ-DAEMON-028: a run that never ends is given up in time for the runner to go
/// by itself, however often it was told to close; and it has a while to say how it ended, however
/// late its worker went.
#[tokio::test(start_paused = true)]
async fn a_run_that_never_ends_is_given_up_in_time() {
    for (late, over) in [(0, 35), (20, 35), (34, 39), (60, 65)] {
        let held = held("", [flow("attempt-1", false)]);
        let (client, _) = held.attach(None);
        held.starts(&client, "attempt-1").await;
        let workers = Workers::default();
        let worker = workers.hold().unwrap();
        let began = Instant::now();
        tokio::spawn(async move {
            sleep(secs(late)).await;
            drop(worker);
        });
        held.host.close().await;
        lets_go(&held.host, &workers, sleep(secs(1))).await;
        assert_eq!(began.elapsed().as_secs(), over, "{late}");
    }
}

/// REQ-DAEMON-019: whoever has a host closed is answered that it has, though its runner knows that
/// first and closes the link: what is still being answered then is answered, for a moment.
#[tokio::test(start_paused = true)]
async fn req_daemon_019_who_closes_a_host_is_answered_before_its_runner_goes() {
    struct Nothing;
    impl Serve for Nothing {
        fn serve(&self, _: Call) {}
    }
    for (late, answered) in [(1, true), (10, false)] {
        let one = flow("attempt-1", false);
        let held = held("", [one.clone()]);
        let (client, _) = held.attach(None);
        held.starts(&client, "attempt-1").await;
        let carrier = Carrier::new(held.host.clone(), json!({}));
        let (near, far) = tokio::io::duplex(1 << 16);
        let (from, to) = tokio::io::split(near);
        let link = carrier.over(from, to);
        let (from, to) = tokio::io::split(far);
        let daemon = Peer::new(from, to, PeerConfig::SESSION, Arc::new(Nothing));

        let quits = json!({"client": client, "said": {"do": "quit"}});
        let mut asked = daemon.request("ask", quits).unwrap();
        while !held.host.is_closed() {
            sleep(Duration::from_millis(1)).await;
        }
        // Its run lets go only now, which whoever asked for the end waits for.
        tokio::spawn(async move {
            sleep(secs(late)).await;
            one.ends.notify_one();
        });
        let began = Instant::now();
        let (said, ()) = tokio::join!(asked.wait(), carrier.leaves(&link));
        assert_eq!(said.is_ok(), answered, "{late}: {said:?}");
        if answered {
            assert_eq!(said.unwrap()["ok"], json!(true));
        }
        assert!(began.elapsed() < secs(3));
    }
}
